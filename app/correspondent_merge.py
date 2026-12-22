"""Korrespondenten zusammenführen, protokollieren und rückgängig machen
(Change korrespondenten-zusammenfuehren, Design D2, D5, D7, D8).

``CorrespondentMergeService`` kapselt Paperless-Aufrufe und Lectors SQLite-Protokoll:

- ``preview`` liest frische Daten und zeigt, was ein Zusammenführen ändern würde;
- ``merge`` hängt die Dokumente der wegfallenden Einträge um und löscht die Einträge erst, wenn
  ihnen nachweislich nichts mehr zugeordnet ist (Protokoll und Dokument-IDs vorher gespeichert);
- ``undo`` legt die Einträge neu an und hängt zurück, was noch beim bleibenden Eintrag liegt;
- Merkliste abgelehnter Gruppen und das gespeicherte Ergebnis der letzten Kandidatensuche.

Aufbau durch die Web-Schicht aus vorhandenen Objekten::

    service = CorrespondentMergeService.from_sync(paperless_sync)
    # oder, ohne PaperlessSync:
    service = CorrespondentMergeService.from_settings(settings, repo, on_names_changed=...)

``from_sync`` nutzt ``sync.repo``, den Client-Weg von ``PaperlessSync`` (``sync._paperless()``,
je Aufruf ein frischer Client) und ``sync.clear_correspondent_names`` als Cache-Leerung. Den Dienst
pro Prozess nur einmal anlegen, weil die Sperre gegen parallele Läufe an der Instanz
hängt.

Fehler zeigen sich als ``MergeError`` mit ``kind``: ``rechte`` (Paperless 403),
``paperless`` (sonstiger Paperless-Fehler), ``nicht_gefunden``, ``konflikt``. Scheitert ein
Lauf nach Beginn, steht der Protokolleintrag (Status ``teilweise``) in ``MergeError.merge_id``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace

import httpx

from .config import Settings
from .correspondent_candidates import (
    CandidateGroup,
    CorrEntry,
    combine,
    find_groups,
    sort_groups,
)
from .correspondent_llm import CorrespondentRater
from .paperless import (
    PaperlessClient,
    PaperlessError,
    PaperlessFieldError,
    PaperlessPermissionError,
    correspondent_snapshot,
)
from .repository import CorrespondentMerge, Repository, correspondent_group_key

log = logging.getLogger("lector.correspondent_merge")

# Lesbare Namen der Paperless-Zuordnungsalgorithmen (``matching_algorithm``).
_ALGORITHMS = {
    1: "enthält eines der Wörter",
    2: "enthält alle Wörter",
    3: "enthält die genaue Wortfolge",
    4: "passt auf den regulären Ausdruck",
    5: "ähnliche Schreibweise (unscharf)",
    6: "automatisch gelernt",
}


SUPERUSER_MESSAGE = (
    "Zusammenführen braucht einen Paperless-Superuser: Lectors Paperless-Konto ist keiner. "
    "Sonst verlören Dokumente, die das Konto nicht sehen darf, beim Löschen des Eintrags "
    "ihren Korrespondenten."
)

STALE_ERROR = "Unterbrochen (z. B. durch einen Neustart); Ergebnis unvollständig."


class MergeError(Exception):
    """Fehler beim Zusammenführen oder Rückgängigmachen.

    ``kind``: ``rechte``, ``paperless``, ``nicht_gefunden`` oder ``konflikt``. ``merge_id`` ist
    gesetzt, wenn schon ein Protokolleintrag besteht.
    """

    def __init__(self, kind: str, message: str, merge_id: int | None = None) -> None:
        self.kind = kind
        self.message = message
        self.merge_id = merge_id
        super().__init__(message)


@dataclass
class PreviewEntry:
    id: int
    name: str
    document_count: int
    # Zuordnung als lesbarer Text; ``has_rule`` ist False bei „keine automatische Zuordnung“.
    rule_text: str
    has_rule: bool


@dataclass
class MergePreview:
    target: PreviewEntry
    sources: list[PreviewEntry]
    # Summe der umzuhängenden Dokumente und erwartete Zahl beim bleibenden Eintrag.
    documents_to_move: int
    target_total_after: int
    # False, wenn Lectors Paperless-Konto kein Superuser ist: Ausführen ist dann gesperrt.
    superuser: bool = True


@dataclass
class UndoResult:
    # Je wieder hergestellter Eintrag: {name, id, created, documents_back}.
    restored: list[dict] = field(default_factory=list)
    documents_back: int = 0
    # Paperless-Dokument-IDs, die inzwischen anders zugeordnet sind und unverändert blieben.
    skipped: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MergeEntry:
    """Zeile der Protokollübersicht."""

    merge: CorrespondentMerge
    undo_possible: bool
    document_count: int


@dataclass
class CandidateRun:
    created_at: str
    groups: list[CandidateGroup]
    ai_status: str | None
    ai_error: str | None


def rule_text(settings: dict) -> tuple[str, bool]:
    """Beschreibt die automatische Zuordnung eines Korrespondenten als Text."""
    algorithm = int(settings.get("matching_algorithm") or 0)
    if algorithm == 0:
        return "keine automatische Zuordnung", False
    label = _ALGORITHMS.get(algorithm, f"Algorithmus {algorithm}")
    match = str(settings.get("match") or "").strip()
    text = f"Zuordnung: {label}"
    if match:
        text += f" „{match}“"
    return text, True


def _fail(exc: Exception, what: str, merge_id: int | None = None) -> MergeError:
    """Übersetzt Fehler aus dem Paperless-Client in ``MergeError``."""
    if isinstance(exc, PaperlessPermissionError) or (
        isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 403
    ):
        return MergeError("rechte", f"{what}: In Paperless fehlt die Berechtigung (403).", merge_id)
    return MergeError("paperless", f"{what}: {exc}", merge_id)


_PAPERLESS_ERRORS = (PaperlessError, httpx.HTTPError)


def _rater_factory(settings: Settings) -> Callable[[], CorrespondentRater] | None:
    """Fabrik des KI-Bewerters, nur wenn die KI-Bewertung eingeschaltet ist."""
    if not settings.correspondent_llm_enabled:
        return None
    return lambda: CorrespondentRater(settings.anthropic_api_key, settings.correspondent_llm_model)


class CorrespondentMergeService:
    def __init__(
        self,
        repo: Repository,
        client_factory: Callable[[], PaperlessClient],
        *,
        on_names_changed: Callable[[], None] | None = None,
        rater_factory: Callable[[], CorrespondentRater] | None = None,
        ai_timeout: float = 60.0,
    ) -> None:
        self.repo = repo
        self._client_factory = client_factory
        self._on_names_changed = on_names_changed
        # Ohne Fabrik ist die KI-Bewertung aus (Suche nur per Namensvergleich).
        self.rater_factory = rater_factory
        self.ai_timeout = ai_timeout
        self._lock = asyncio.Lock()

    @classmethod
    def from_sync(cls, sync) -> CorrespondentMergeService:  # noqa: ANN001 (PaperlessSync)
        """Baut den Dienst aus einer ``PaperlessSync``-Instanz (Repository, Client, Namenscache)."""
        settings: Settings = sync.settings
        return cls(
            sync.repo,
            lambda: sync._paperless(),  # späte Auflösung: Tests ersetzen ``_paperless``
            on_names_changed=sync.clear_correspondent_names,
            rater_factory=_rater_factory(settings),
        )

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        repo: Repository,
        *,
        on_names_changed: Callable[[], None] | None = None,
    ) -> CorrespondentMergeService:
        return cls(
            repo,
            lambda: PaperlessClient(settings.paperless_url, settings.paperless_token),
            on_names_changed=on_names_changed,
            rater_factory=_rater_factory(settings),
        )

    def _names_changed(self) -> None:
        if self._on_names_changed:
            self._on_names_changed()

    # ---- Vorschau -------------------------------------------------------

    @staticmethod
    def _entry(item: dict) -> PreviewEntry:
        text, has_rule = rule_text(item)
        return PreviewEntry(
            id=int(item["id"]),
            name=str(item.get("name") or ""),
            document_count=int(item.get("document_count") or 0),
            rule_text=text,
            has_rule=has_rule,
        )

    @staticmethod
    def _check_selection(target_id: int, source_ids: list[int]) -> list[int]:
        sources = list(dict.fromkeys(source_ids))
        if not sources:
            raise MergeError("konflikt", "Es ist kein Eintrag zum Zusammenführen gewählt.")
        if target_id in sources:
            raise MergeError("konflikt", "Der bleibende Eintrag darf nicht zugleich wegfallen.")
        return sources

    async def _read_all(self, client: PaperlessClient) -> dict[int, dict]:
        try:
            items = await client.list_correspondents_full()
        except _PAPERLESS_ERRORS as exc:
            raise _fail(exc, "Korrespondenten lesen") from exc
        return {int(i["id"]): i for i in items if i.get("id") is not None}

    @staticmethod
    def _require(current: dict[int, dict], target_id: int, sources: list[int]) -> None:
        missing = [i for i in [target_id, *sources] if i not in current]
        if missing:
            raise MergeError(
                "nicht_gefunden",
                "In Paperless gibt es nicht mehr: "
                + ", ".join(f"#{i}" for i in missing)
                + ". Bitte die Suche neu starten.",
            )

    async def _is_superuser(self, client: PaperlessClient) -> bool:
        try:
            return await client.is_superuser()
        except _PAPERLESS_ERRORS as exc:
            raise _fail(exc, "Paperless-Rechte prüfen") from exc

    async def preview(self, target_id: int, source_ids: list[int]) -> MergePreview:
        """Frische Vorschau für die Rückfrage; ändert nichts."""
        sources = self._check_selection(target_id, source_ids)
        async with self._client_factory() as client:
            current = await self._read_all(client)
            superuser = await self._is_superuser(client)
        self._require(current, target_id, sources)
        target = self._entry(current[target_id])
        entries = [self._entry(current[i]) for i in sources]
        move = sum(e.document_count for e in entries)
        return MergePreview(
            target=target,
            sources=entries,
            documents_to_move=move,
            target_total_after=target.document_count + move,
            superuser=superuser,
        )

    async def entries(self) -> dict[int, CorrEntry]:
        """Alle Korrespondenten frisch aus Paperless (ID -> Name und Dokumentzahl)."""
        async with self._client_factory() as client:
            current = await self._read_all(client)
        return {
            i: CorrEntry(i, str(item.get("name") or ""), int(item.get("document_count") or 0))
            for i, item in current.items()
        }

    # ---- Suche -----------------------------------------------------------

    async def search(self, user: str | None = None) -> CandidateRun:
        """Kandidatensuche (Design D6): frisch lesen, Namensvergleich, bei eingeschalteter
        KI-Bewertung deren Urteil dazu, sortieren und als letzte Suche speichern.

        ``ai_status``: ``ok``, ``aus`` (nicht eingerichtet, es ging nichts nach außen) oder
        ``fehler`` (KI-Aufruf gescheitert oder nach ``ai_timeout`` Sekunden abgebrochen; das
        Ergebnis stammt dann nur aus dem Namensvergleich, ``ai_error`` nennt den Grund).
        Paperless-Fehler beim Lesen werden als ``MergeError`` geworfen.
        """
        by_id = await self.entries()
        entries = list(by_id.values())
        name_groups = find_groups(entries)
        rated: list[CandidateGroup] = []
        ai_status, ai_error = "aus", None
        if self.rater_factory is not None:
            try:
                async with self.rater_factory() as rater:
                    rated = await asyncio.wait_for(
                        rater.rate(entries, name_groups), timeout=self.ai_timeout
                    )
                ai_status = "ok"
            except TimeoutError:
                ai_status, ai_error = "fehler", f"Zeitüberschreitung nach {self.ai_timeout:g} s"
            except Exception as exc:  # die KI darf die Suche nie verhindern
                log.warning("KI-Bewertung der Korrespondenten fehlgeschlagen: %s", exc)
                ai_status, ai_error = "fehler", str(exc) or exc.__class__.__name__
        groups = sort_groups(combine(name_groups, rated), by_id)
        self.store_run(groups, ai_status, ai_error)
        log.info(
            "Kandidatensuche (%s): %d Gruppen, KI %s", user or "-", len(groups), ai_status
        )
        run = self.last_run()
        assert run is not None
        return run

    # ---- Zusammenführen --------------------------------------------------

    async def merge(
        self, target_id: int, source_ids: list[int], user: str | None
    ) -> CorrespondentMerge:
        """Führt die Quellen in den bleibenden Eintrag zusammen (Design D2).

        Nur ein Lauf gleichzeitig (sonst ``MergeError('konflikt')``). Schlägt etwas nach dem
        Anlegen des Protokolls fehl, bleibt der Eintrag mit Status ``teilweise`` stehen und der
        Fehler wird als ``MergeError`` mit ``merge_id`` geworfen; der Eintrag wird nur gelöscht,
        wenn ihm danach kein Dokument mehr zugeordnet ist.
        """
        sources = self._check_selection(target_id, source_ids)
        if self._lock.locked():
            raise MergeError("konflikt", "Es läuft bereits eine Zusammenführung.")
        async with self._lock, self._client_factory() as client:
            current = await self._read_all(client)
            self._require(current, target_id, sources)
            # Vor dem ersten Schreiben: Ohne Superuser verlören unsichtbare Dokumente beim
            # Löschen des Eintrags ihren Korrespondenten (SET_NULL).
            if not await self._is_superuser(client):
                raise MergeError("rechte", SUPERUSER_MESSAGE)
            target_name = str(current[target_id].get("name") or "")
            infos: list[dict] = [
                {
                    "id": i,
                    "name": str(current[i].get("name") or ""),
                    "settings": correspondent_snapshot(current[i]),
                    "deleted": False,
                }
                for i in sources
            ]
            merge_id = self.repo.create_correspondent_merge(user, target_id, target_name, infos)
            moved: dict[str, list[int]] = {}
            error: MergeError | None = None
            try:
                for info in infos:
                    await self._merge_one(client, merge_id, target_id, info, moved)
                    self.repo.update_correspondent_merge(merge_id, sources=infos, moved=moved)
            except _PAPERLESS_ERRORS as exc:
                error = _fail(exc, f"Zusammenführen von „{info['name']}“", merge_id)
            except MergeError as exc:
                exc.merge_id = merge_id
                error = exc
            except BaseException as exc:
                # Unerwartet (auch Abbruch): Nachziehen und Status laufen trotzdem, dann weiter.
                await self._finish(
                    client, merge_id, target_id, target_name, infos, moved,
                    f"Unerwarteter Fehler beim Zusammenführen: {exc.__class__.__name__}: {exc}",
                )  # fmt: skip
                raise
            await self._finish(
                client, merge_id, target_id, target_name, infos, moved,
                error.message if error else None,
            )  # fmt: skip
            if error:
                log.warning("Zusammenführung #%d unvollständig: %s", merge_id, error.message)
                raise error
            log.info("Zusammenführung #%d: %d Einträge in #%d", merge_id, len(infos), target_id)
            record = self.repo.get_correspondent_merge(merge_id)
            assert record is not None
            return record

    async def _finish(
        self,
        client: PaperlessClient,
        merge_id: int,
        target_id: int,
        target_name: str,
        infos: list[dict],
        moved: dict[str, list[int]],
        error: str | None,
    ) -> None:
        """Zieht Lectors Daten und Cache nach (D5) und setzt den Abschlussstatus; läuft auch
        nach unerwarteten Fehlern. Der Status wird in jedem Fall geschrieben."""
        try:
            try:
                docs: list[int] = []
                old_names: list[str] = []
                for info in infos:
                    ids = moved.get(str(info["id"]))
                    if not ids:
                        continue
                    if info["deleted"]:
                        docs += ids
                        old_names.append(info["name"])
                        continue
                    # Teilergebnis: umgehängt ist, was beim Quelleintrag nicht mehr liegt.
                    # Lässt sich das nicht bestimmen, bleibt der Name unverändert.
                    try:
                        remaining = set(await client.document_ids_for_correspondent(info["id"]))
                    except _PAPERLESS_ERRORS as exc:
                        log.warning("Nachzählen für „%s“ gescheitert: %s", info["name"], exc)
                        continue
                    docs += [d for d in ids if d not in remaining]
                if docs or old_names:
                    self.repo.rename_invoice_correspondents(
                        docs, target_name, old_names=old_names
                    )
            except Exception:
                log.exception("Rechnungsnamen nach Zusammenführung #%d nicht nachgezogen", merge_id)
            try:
                self._names_changed()
            except Exception:
                log.exception("Namenscache nach Zusammenführung #%d nicht geleert", merge_id)
        finally:
            self.repo.update_correspondent_merge(
                merge_id,
                sources=infos,
                moved=moved,
                status="teilweise" if error else "fertig",
                error=error,
            )

    async def _merge_one(
        self,
        client: PaperlessClient,
        merge_id: int,
        target_id: int,
        info: dict,
        moved: dict[str, list[int]],
    ) -> None:
        src_id = info["id"]
        doc_ids = await client.document_ids_for_correspondent(src_id)
        # Zuerst festhalten, dann ändern: So findet Rückgängig die Dokumente auch nach Abbruch.
        moved[str(src_id)] = doc_ids
        self.repo.update_correspondent_merge(merge_id, moved=moved)
        if doc_ids:
            await client.set_correspondent(doc_ids, target_id)
        remaining = await client.document_ids_for_correspondent(src_id)
        if remaining:
            raise MergeError(
                "paperless",
                f"„{info['name']}“ hat nach dem Umhängen noch {len(remaining)} Dokumente; "
                "der Eintrag wurde nicht gelöscht.",
            )
        await client.delete_correspondent(src_id)
        info["deleted"] = True

    # ---- Rückgängig ------------------------------------------------------

    async def undo(self, merge_id: int, user: str | None) -> UndoResult:
        """Macht eine Zusammenführung rückgängig (Design D8).

        Legt die gelöschten Einträge mit ihren Einstellungen neu an (gibt es den Namen schon,
        wird dieser Eintrag verwendet) und hängt nur Dokumente zurück, die noch beim bleibenden
        Eintrag liegen. Möglich, solange der bleibende Eintrag existiert und der Eintrag nicht
        schon rückgängig gemacht wurde.
        """
        if self._lock.locked():
            raise MergeError("konflikt", "Es läuft bereits eine Zusammenführung.", merge_id)
        async with self._lock, self._client_factory() as client:
            record = self.repo.get_correspondent_merge(merge_id)
            if record is None:
                raise MergeError("nicht_gefunden", "Zusammenführung nicht gefunden.", merge_id)
            if record.status == "laeuft":
                # Wir halten die Sperre: Es läuft nichts mehr (z. B. Neustart mittendrin).
                self.repo.update_correspondent_merge(
                    merge_id, status="teilweise", error=record.error or STALE_ERROR
                )
            previous = self.repo.claim_correspondent_undo(merge_id)
            if previous is None:
                raise MergeError(
                    "konflikt",
                    "Diese Zusammenführung ist schon rückgängig gemacht oder läuft noch.",
                    merge_id,
                )
            try:
                result = await self._undo(client, record)
            except _PAPERLESS_ERRORS as exc:
                self.repo.update_correspondent_merge(merge_id, status=previous)
                raise _fail(exc, "Rückgängig", merge_id) from exc
            except MergeError as exc:
                self.repo.update_correspondent_merge(merge_id, status=previous)
                exc.merge_id = merge_id
                raise
            self._names_changed()
            self.repo.finish_correspondent_undo(merge_id, {**result.to_dict(), "user": user})
            return result

    async def _undo(self, client: PaperlessClient, record: CorrespondentMerge) -> UndoResult:
        current = await self._read_all(client)
        if record.target_id not in current:
            raise MergeError(
                "konflikt",
                f"Rückgängig ist nicht möglich: „{record.target_name}“ gibt es in Paperless "
                "nicht mehr.",
            )
        # Gleichnamige Einträge: nie der bleibende Eintrag, und nur bei genau einem Treffer.
        by_name: dict[str, list[int]] = {}
        for k, i in current.items():
            if int(k) != record.target_id:
                by_name.setdefault(str(i.get("name") or "").casefold(), []).append(int(k))
        result = UndoResult()
        for info in record.sources:
            name = info["name"]
            matches = by_name.get(name.casefold(), [])
            if len(matches) == 1:
                new_id, created = matches[0], False
                if info.get("deleted"):
                    result.notes.append(
                        f"„{name}“ gibt es in Paperless wieder; dieser Eintrag wurde verwendet "
                        "und behielt seine Einstellungen."
                    )
            else:
                try:
                    new_id = await client.create_correspondent_full(info["settings"])
                except PaperlessFieldError as exc:
                    raise MergeError(
                        "konflikt",
                        f"„{name}“ lässt sich nicht neu anlegen ({exc}): Es gibt in Paperless "
                        "schon einen gleichnamigen Eintrag, der nicht eindeutig zuzuordnen ist "
                        "(oder es ist der bleibende Eintrag). Bitte dort umbenennen und "
                        "Rückgängig erneut versuchen.",
                    ) from exc
                created = True
                by_name[name.casefold()] = [new_id]
                result.notes.append(
                    f"„{name}“ hat die neue ID {new_id} (vorher {info['id']}); Regeln, "
                    "Workflows und Ansichten in Paperless, die die alte ID nennen, dort neu setzen."
                )
            planned = record.moved.get(str(info["id"]), [])
            back = (
                await client.document_ids_with_correspondent(record.target_id, planned)
                if planned
                else []
            )
            if back:
                await client.set_correspondent(back, new_id)
                self.repo.rename_invoice_correspondents(back, name)
            back_set = set(back)
            skipped = [i for i in planned if i not in back_set]
            result.skipped.extend(skipped)
            result.documents_back += len(back)
            result.restored.append(
                {"name": name, "id": new_id, "created": created, "documents_back": len(back)}
            )
        if result.skipped:
            result.notes.append(
                f"{len(result.skipped)} Dokument(e) sind inzwischen anders zugeordnet und "
                "blieben unverändert."
            )
        return result

    async def merges_overview(self, limit: int = 50) -> list[MergeEntry]:
        """Protokoll mit Angabe, ob Rückgängig möglich ist (bleibender Eintrag existiert).

        Kann Paperless nicht gelesen werden, gilt Rückgängig vorsichtshalber als nicht möglich.
        """
        records = self.repo.list_correspondent_merges(limit)
        if not self._lock.locked():
            # Ein Eintrag ``laeuft`` ohne aktiven Lauf blieb nach Abbruch/Neustart stehen: Er gilt
            # als Teilergebnis und lässt sich rückgängig machen.
            records = [
                replace(r, status="teilweise", error=r.error or STALE_ERROR)
                if r.status == "laeuft"
                else r
                for r in records
            ]
        existing: set[int] | None = None
        if any(r.status in ("fertig", "teilweise") for r in records):
            try:
                async with self._client_factory() as client:
                    existing = set(await self._read_all(client))
            except MergeError as exc:
                log.warning("Protokoll: Korrespondenten nicht lesbar: %s", exc.message)
        return [
            MergeEntry(
                merge=r,
                undo_possible=r.status in ("fertig", "teilweise")
                and existing is not None
                and r.target_id in existing,
                document_count=sum(len(v) for v in r.moved.values()),
            )
            for r in records
        ]

    # ---- Abgelehnte Gruppen ---------------------------------------------

    def reject(self, ids: list[int], names: list[str], user: str | None) -> str:
        """Markiert eine Gruppe als „kein Duplikat“; Rückgabe: ihr Schlüssel."""
        return self.repo.add_not_duplicate(ids, names, user)

    def unreject(self, key: str) -> bool:
        return self.repo.remove_not_duplicate(key)

    def rejections(self) -> list[dict]:
        return self.repo.list_not_duplicates()

    # ---- Ergebnis der letzten Suche --------------------------------------

    def store_run(
        self, groups: list[CandidateGroup], ai_status: str | None, ai_error: str | None
    ) -> None:
        self.repo.store_candidate_run(
            json.dumps([g.to_dict() for g in groups], ensure_ascii=False), ai_status, ai_error
        )

    def last_run(self, existing_ids: set[int] | None = None) -> CandidateRun | None:
        """Die letzte Suche ohne Gruppen, die Teilmenge einer abgelehnten Gruppe sind (D7).

        Mit ``existing_ids`` (frisch gelesene Korrespondenten-IDs) werden die Gruppen zuerst auf
        existierende IDs reduziert (unter 2 entfällt die Gruppe); die Teilmengenprüfung läuft
        auf der reduzierten Menge, damit veraltete IDs eine abgelehnte Gruppe nicht wieder
        auftauchen lassen.
        """
        row = self.repo.get_candidate_run()
        if row is None:
            return None
        rejected = [set(r["ids"]) for r in self.repo.list_not_duplicates()]
        groups = [CandidateGroup.from_dict(d) for d in json.loads(row["groups_json"])]
        if existing_ids is not None:
            groups = [
                replace(g, ids=[i for i in g.ids if i in existing_ids])
                for g in groups
            ]
            groups = [g for g in groups if len(g.ids) >= 2]
        visible = [g for g in groups if not any(set(g.ids) <= r for r in rejected)]
        return CandidateRun(row["created_at"], visible, row["ai_status"], row["ai_error"])


__all__ = [
    "SUPERUSER_MESSAGE",
    "CandidateRun",
    "CorrespondentMergeService",
    "MergeEntry",
    "MergeError",
    "MergePreview",
    "PreviewEntry",
    "UndoResult",
    "correspondent_group_key",
    "rule_text",
]
