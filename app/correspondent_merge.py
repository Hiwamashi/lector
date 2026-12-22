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
from dataclasses import asdict, dataclass, field

import httpx

from .config import Settings
from .correspondent_candidates import CandidateGroup
from .paperless import (
    PaperlessClient,
    PaperlessError,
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


class CorrespondentMergeService:
    def __init__(
        self,
        repo: Repository,
        client_factory: Callable[[], PaperlessClient],
        *,
        on_names_changed: Callable[[], None] | None = None,
    ) -> None:
        self.repo = repo
        self._client_factory = client_factory
        self._on_names_changed = on_names_changed
        self._lock = asyncio.Lock()

    @classmethod
    def from_sync(cls, sync) -> CorrespondentMergeService:  # noqa: ANN001 (PaperlessSync)
        """Baut den Dienst aus einer ``PaperlessSync``-Instanz (Repository, Client, Namenscache)."""
        return cls(
            sync.repo,
            lambda: sync._paperless(),  # späte Auflösung: Tests ersetzen ``_paperless``
            on_names_changed=sync.clear_correspondent_names,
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

    async def preview(self, target_id: int, source_ids: list[int]) -> MergePreview:
        """Frische Vorschau für die Rückfrage; ändert nichts."""
        sources = self._check_selection(target_id, source_ids)
        async with self._client_factory() as client:
            current = await self._read_all(client)
        self._require(current, target_id, sources)
        target = self._entry(current[target_id])
        entries = [self._entry(current[i]) for i in sources]
        move = sum(e.document_count for e in entries)
        return MergePreview(
            target=target,
            sources=entries,
            documents_to_move=move,
            target_total_after=target.document_count + move,
        )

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
            # Lectors Daten und Cache auch nach Teilerfolg nachziehen (D5).
            done = [i for i in infos if i["deleted"]]
            if done:
                self.repo.rename_invoice_correspondents(
                    [doc for i in done for doc in moved.get(str(i["id"]), [])],
                    target_name,
                    old_names=[i["name"] for i in done],
                )
            self._names_changed()
            self.repo.update_correspondent_merge(
                merge_id,
                sources=infos,
                moved=moved,
                status="teilweise" if error else "fertig",
                error=error.message if error else None,
            )
            if error:
                log.warning("Zusammenführung #%d unvollständig: %s", merge_id, error.message)
                raise error
            log.info("Zusammenführung #%d: %d Einträge in #%d", merge_id, len(infos), target_id)
            record = self.repo.get_correspondent_merge(merge_id)
            assert record is not None
            return record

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
        by_name = {str(i.get("name") or "").casefold(): int(k) for k, i in current.items()}
        result = UndoResult()
        for info in record.sources:
            name = info["name"]
            existing = by_name.get(name.casefold())
            if existing is not None:
                new_id, created = existing, False
                if info.get("deleted"):
                    result.notes.append(
                        f"„{name}“ gibt es in Paperless wieder; dieser Eintrag wurde verwendet "
                        "und behielt seine Einstellungen."
                    )
            else:
                new_id = await client.create_correspondent_full(info["settings"])
                created = True
                by_name[name.casefold()] = new_id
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

    def last_run(self) -> CandidateRun | None:
        """Die letzte Suche ohne Gruppen, die Teilmenge einer abgelehnten Gruppe sind (D7)."""
        row = self.repo.get_candidate_run()
        if row is None:
            return None
        rejected = [set(r["ids"]) for r in self.repo.list_not_duplicates()]
        groups = [CandidateGroup.from_dict(d) for d in json.loads(row["groups_json"])]
        visible = [g for g in groups if not any(set(g.ids) <= r for r in rejected)]
        return CandidateRun(row["created_at"], visible, row["ai_status"], row["ai_error"])


__all__ = [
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
