"""Stammdaten zusammenführen, protokollieren und rückgängig machen (Changes
korrespondenten-zusammenfuehren und stammdaten-zusammenfuehren, Design D1, D2, D5, D7).

MasterdataMergeService kapselt Paperless-Aufrufe und Lectors SQLite-Protokoll für Korrespondenten,
Dokumenttypen und Tags (Beschreibung je Art: masterdata_kinds.MasterKind). Die Art wird je
Aufruf als Schlüsselwort kind übergeben (Vorgabe: correspondent, damit der bisherige Aufruf
unverändert bleibt):

- preview liest frische Daten und zeigt, was ein Zusammenführen ändern würde;
- merge hängt die Dokumente der wegfallenden Einträge um und löscht die Einträge erst, wenn
  ihnen nachweislich nichts mehr zugeordnet ist (Protokoll und Dokument-IDs vorher gespeichert);
- undo liest die Art aus dem Protokoll, legt die Einträge neu an und hängt zurück, was noch
  beim bleibenden Eintrag liegt (für Tags mit eigenen Regeln, Design D4);
- search, Merkliste abgelehnter Gruppen und das gespeicherte Ergebnis der letzten Suche je Art.

Geschützte Einträge (D5): Namen, die Lector selbst verwendet (Rechnungs-Dokumenttyp, SevDesk-Tag,
Tag "exportiert", Tag "überwiesen"), dürfen nicht wegfallen; als bleibender Eintrag sind sie
erlaubt. Der Vergleich ignoriert Groß- und Kleinschreibung. Ohne settings gibt es keine
geschützten Einträge.

Aufbau durch die Web-Schicht aus vorhandenen Objekten:

    service = MasterdataMergeService.from_sync(paperless_sync)
    # oder, ohne PaperlessSync:
    service = MasterdataMergeService.from_settings(settings, repo, on_names_changed=...)

from_sync nutzt sync.repo, den Client-Weg von PaperlessSync (sync._paperless(), je Aufruf ein
frischer Client) und sync.clear_names als Cache-Leerung je Art. Den Dienst pro Prozess nur einmal
anlegen, weil die Sperre gegen parallele Läufe an der Instanz hängt.

Fehler zeigen sich als MergeError mit kind: rechte (Paperless 403), paperless (sonstiger
Paperless-Fehler), nicht_gefunden, konflikt, geschuetzt (geschützter Eintrag als Quelle). Scheitert
ein Lauf nach Beginn, steht der Protokolleintrag (Status teilweise) in MergeError.merge_id.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace

import httpx

from .config import Settings
from .masterdata_candidates import (
    CandidateGroup,
    CorrEntry,
    combine,
    find_groups,
    sort_groups,
)
from .masterdata_kinds import CORRESPONDENT, TAG, MasterKind, get_kind
from .masterdata_llm import MasterdataRater
from .paperless import (
    PaperlessClient,
    PaperlessError,
    PaperlessFieldError,
    PaperlessPermissionError,
)
from .repository import CorrespondentMerge, Repository, correspondent_group_key

log = logging.getLogger("lector.masterdata_merge")

# Lesbare Namen der Paperless-Zuordnungsalgorithmen (matching_algorithm).
_ALGORITHMS = {
    1: "enthält eines der Wörter",
    2: "enthält alle Wörter",
    3: "enthält die genaue Wortfolge",
    4: "passt auf den regulären Ausdruck",
    5: "ähnliche Schreibweise (unscharf)",
    6: "automatisch gelernt",
}


def superuser_message(kind: MasterKind | str = CORRESPONDENT) -> str:
    k = get_kind(kind)
    return (
        "Zusammenführen braucht einen Paperless-Superuser: Lectors Paperless-Konto ist keiner. "
        "Sonst verlören Dokumente, die das Konto nicht sehen darf, beim Löschen des Eintrags "
        f"ihre Zuordnung ({k.plural})."
        if k.key != "correspondent"
        else "Zusammenführen braucht einen Paperless-Superuser: Lectors Paperless-Konto ist "
        "keiner. Sonst verlören Dokumente, die das Konto nicht sehen darf, beim Löschen des "
        "Eintrags ihren Korrespondenten."
    )


SUPERUSER_MESSAGE = superuser_message(CORRESPONDENT)

STALE_ERROR = "Unterbrochen (z. B. durch einen Neustart); Ergebnis unvollständig."


class MergeError(Exception):
    """Fehler beim Zusammenführen oder Rückgängigmachen.

    kind: rechte, paperless, nicht_gefunden, konflikt oder geschuetzt. merge_id ist gesetzt,
    wenn schon ein Protokolleintrag besteht.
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
    # Zuordnung als lesbarer Text; has_rule ist False bei "keine automatische Zuordnung".
    rule_text: str
    has_rule: bool
    # Von Lector selbst verwendet (D5); protected_reason nennt wofür.
    protected: bool = False
    protected_reason: str | None = None
    # Weitere Angaben je Art (z. B. bei Tags Farbe, Ober-Tag, Posteingang), für die Anzeige.
    details: dict = field(default_factory=dict)


@dataclass
class MergePreview:
    target: PreviewEntry
    sources: list[PreviewEntry]
    # Summe der umzuhängenden Dokumente und erwartete Zahl beim bleibenden Eintrag.
    documents_to_move: int
    target_total_after: int
    # False, wenn Lectors Paperless-Konto kein Superuser ist: Ausführen ist dann gesperrt.
    superuser: bool = True
    kind: str = "correspondent"
    # Hinweise für die Rückfrage (z. B. Ober-Tags des bleibenden Tags).
    notes: list[str] = field(default_factory=list)


@dataclass
class UndoResult:
    # Je wieder hergestellter Eintrag: {name, id, created, documents_back}.
    restored: list[dict] = field(default_factory=list)
    documents_back: int = 0
    # Paperless-Dokument-IDs, die inzwischen anders zugeordnet sind (oder nicht mehr existieren)
    # und unverändert blieben.
    skipped: list[int] = field(default_factory=list)
    # Tags: Dokumente, bei denen der bleibende Tag nicht abgenommen wurde, weil er inzwischen
    # Unter-Tags hat (Paperless würde sie mit abnehmen).
    not_removed: list[int] = field(default_factory=list)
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
    """Beschreibt die automatische Zuordnung eines Eintrags als Text."""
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
    """Übersetzt Fehler aus dem Paperless-Client in MergeError."""
    if isinstance(exc, PaperlessPermissionError) or (
        isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 403
    ):
        return MergeError("rechte", f"{what}: In Paperless fehlt die Berechtigung (403).", merge_id)
    return MergeError("paperless", f"{what}: {exc}", merge_id)


_PAPERLESS_ERRORS = (PaperlessError, httpx.HTTPError)


def protected_names(kind: MasterKind | str, settings: Settings | None) -> dict[str, str]:
    """Von Lector verwendete Namen der Art: {Name in casefold: Verwendungszweck} (D5)."""
    k = get_kind(kind)
    if settings is None:
        return {}
    if k.key == "document_type":
        pairs = [(settings.paperless_invoice_doctype, "Dokumenttyp für Rechnungen")]
    elif k.key == "tag":
        pairs = [
            (settings.sevdesk_tag, "Tag für den SevDesk-Export"),
            (settings.tag_sevdesk_done, "Tag für exportierte Rechnungen"),
            (settings.tag_paid, "Tag für überwiesene Rechnungen"),
        ]
    else:
        pairs = []
    return {name.strip().casefold(): why for name, why in pairs if name and name.strip()}


def _tag_children(current: dict[int, dict], tag_id: int) -> set[int]:
    """IDs der Unter-Tags eines Tags (aus parent der anderen Tags und aus children)."""
    found = {i for i, t in current.items() if t.get("parent") == tag_id}
    for child in current.get(tag_id, {}).get("children") or []:
        cid = child.get("id") if isinstance(child, dict) else child
        if isinstance(cid, int):
            found.add(cid)
    return found


def _tag_ancestors(current: dict[int, dict], tag_id: int) -> list[int]:
    """Ober-Tags eines Tags, nächster zuerst (die ganze Kette)."""
    chain: list[int] = []
    parent = current.get(tag_id, {}).get("parent")
    while isinstance(parent, int) and parent in current and parent not in chain:
        chain.append(parent)
        parent = current[parent].get("parent")
    return chain


def _rater_factory(settings: Settings) -> Callable[[], MasterdataRater] | None:
    """Fabrik des KI-Bewerters für Korrespondenten, nur wenn die KI-Bewertung eingeschaltet ist."""
    if not settings.correspondent_llm_enabled:
        return None
    return lambda: MasterdataRater(
        settings.anthropic_api_key, settings.correspondent_llm_model, kind="correspondent"
    )


def _rater_factory_for_kind(settings: Settings) -> Callable[[str], MasterdataRater] | None:
    """Fabrik des KI-Bewerters je Art (Schlüssel der Art als Argument)."""
    if not settings.correspondent_llm_enabled:
        return None
    return lambda kind: MasterdataRater(
        settings.anthropic_api_key, settings.correspondent_llm_model, kind=kind
    )


class MasterdataMergeService:
    def __init__(
        self,
        repo: Repository,
        client_factory: Callable[[], PaperlessClient],
        *,
        on_names_changed: Callable[[], None] | None = None,
        on_names_cleared: Callable[[str], None] | None = None,
        rater_factory: Callable[[], MasterdataRater] | None = None,
        rater_factory_for_kind: Callable[[str], MasterdataRater] | None = None,
        settings: Settings | None = None,
        ai_timeout: float = 60.0,
    ) -> None:
        self.repo = repo
        self._client_factory = client_factory
        # on_names_cleared bekommt den Schlüssel der Art; on_names_changed (ohne Argument) gilt
        # für alle Arten und bleibt für bestehende Aufrufer.
        self._on_names_changed = on_names_changed
        self._on_names_cleared = on_names_cleared
        # Ohne Fabrik ist die KI-Bewertung aus (Suche nur per Namensvergleich). rater_factory
        # bedient Korrespondenten, rater_factory_for_kind alle anderen Arten.
        self.rater_factory = rater_factory
        self.rater_factory_for_kind = rater_factory_for_kind
        self.settings = settings
        self.ai_timeout = ai_timeout
        self._lock = asyncio.Lock()

    @classmethod
    def from_sync(cls, sync) -> MasterdataMergeService:  # noqa: ANN001 (PaperlessSync)
        """Baut den Dienst aus einer PaperlessSync-Instanz (Repository, Client, Namenscache)."""
        settings: Settings = sync.settings
        return cls(
            sync.repo,
            lambda: sync._paperless(),  # späte Auflösung: Tests ersetzen _paperless
            on_names_cleared=sync.clear_names,
            rater_factory=_rater_factory(settings),
            rater_factory_for_kind=_rater_factory_for_kind(settings),
            settings=settings,
        )

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        repo: Repository,
        *,
        on_names_changed: Callable[[], None] | None = None,
        on_names_cleared: Callable[[str], None] | None = None,
    ) -> MasterdataMergeService:
        return cls(
            repo,
            lambda: PaperlessClient(settings.paperless_url, settings.paperless_token),
            on_names_changed=on_names_changed,
            on_names_cleared=on_names_cleared,
            rater_factory=_rater_factory(settings),
            rater_factory_for_kind=_rater_factory_for_kind(settings),
            settings=settings,
        )

    def _names_changed(self, kind: MasterKind) -> None:
        if self._on_names_cleared:
            self._on_names_cleared(kind.cache_name)
        if self._on_names_changed:
            self._on_names_changed()

    # ---- Geschützte Einträge (D5) -----------------------------------------

    def protection_reason(self, kind: MasterKind | str, name: str) -> str | None:
        """Wofür Lector den Eintrag verwendet, oder None, wenn er nicht geschützt ist."""
        return protected_names(kind, self.settings).get(name.strip().casefold())

    # ---- Vorschau -------------------------------------------------------

    def _entry(
        self, item: dict, kind: MasterKind, current: dict[int, dict] | None = None
    ) -> PreviewEntry:
        text, has_rule = rule_text(item)
        name = str(item.get("name") or "")
        reason = self.protection_reason(kind, name)
        details: dict = {}
        if kind.key == "tag":
            parent = item.get("parent")
            parent_name = (current or {}).get(parent, {}).get("name") if parent else None
            details = {
                "color": item.get("color"),
                "parent": parent_name,
                "inbox": bool(item.get("is_inbox_tag", False)),
            }
        return PreviewEntry(
            id=int(item["id"]),
            name=name,
            document_count=int(item.get("document_count") or 0),
            rule_text=text,
            has_rule=has_rule,
            protected=reason is not None,
            protected_reason=reason,
            details=details,
        )

    @staticmethod
    def _check_selection(target_id: int, source_ids: list[int]) -> list[int]:
        sources = list(dict.fromkeys(source_ids))
        if not sources:
            raise MergeError("konflikt", "Es ist kein Eintrag zum Zusammenführen gewählt.")
        if target_id in sources:
            raise MergeError("konflikt", "Der bleibende Eintrag darf nicht zugleich wegfallen.")
        return sources

    async def _read(self, client: PaperlessClient, kind: MasterKind) -> dict[int, dict]:
        # Korrespondenten rufen _read_all ohne Art auf: Bestehende Tests ersetzen _read_all durch
        # eine Funktion mit nur dem Client als Parameter.
        if kind.key == CORRESPONDENT.key:
            return await self._read_all(client)
        return await self._read_all(client, kind)

    async def _read_all(
        self, client: PaperlessClient, kind: MasterKind = CORRESPONDENT
    ) -> dict[int, dict]:
        try:
            items = await client.list_full(kind)
        except _PAPERLESS_ERRORS as exc:
            raise _fail(exc, f"{kind.plural} lesen") from exc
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

    def _validate(
        self, kind: MasterKind, current: dict[int, dict], target_id: int, sources: list[int]
    ) -> None:
        """Lehnt unzulässige Auswahlen vor jedem Schreiben ab (MergeError).

        Tags (D3): Eine Quelle mit Unter-Tags würde Paperless beim Löschen samt Unter-Tags
        löschen; ein Posteingangs-Tag geht nur in ein anderes Posteingangs-Tag auf.
        """
        self._check_protected(kind, current, sources)
        if kind.key == "tag":
            self._check_tags(current, target_id, sources)

    @staticmethod
    def _check_tags(current: dict[int, dict], target_id: int, sources: list[int]) -> None:
        target = current[target_id]
        for i in sources:
            name = str(current[i].get("name") or "")
            children = _tag_children(current, i)
            if children:
                names = ", ".join(
                    f"„{current[c].get('name', c) if c in current else c}“"
                    for c in sorted(children)
                )
                raise MergeError(
                    "konflikt",
                    f"„{name}“ hat Unter-Tags ({names}) und kann nicht wegfallen: Paperless "
                    "würde die Unter-Tags beim Löschen mitlöschen. Die Unter-Tags zuerst in "
                    "Paperless umhängen oder zusammenführen.",
                )
            if current[i].get("is_inbox_tag") and not target.get("is_inbox_tag"):
                raise MergeError(
                    "konflikt",
                    f"„{name}“ ist ein Posteingangs-Tag, „{target.get('name')}“ nicht: Neue "
                    "Dokumente bekämen sonst kein Posteingangs-Tag mehr. Posteingangs-Tags "
                    "gehen nur in ein anderes Posteingangs-Tag auf.",
                )

    def _check_protected(
        self, kind: MasterKind, current: dict[int, dict], sources: list[int]
    ) -> None:
        for i in sources:
            name = str(current[i].get("name") or "")
            reason = self.protection_reason(kind, name)
            if reason:
                raise MergeError(
                    "geschuetzt",
                    f"„{name}“ wird von Lector verwendet ({reason}) und kann nicht wegfallen. "
                    "Als bleibender Eintrag ist es möglich: Dafür den Eintrag als bleibenden "
                    "wählen und den anderen zusammenführen.",
                )

    async def _is_superuser(self, client: PaperlessClient) -> bool:
        try:
            return await client.is_superuser()
        except _PAPERLESS_ERRORS as exc:
            raise _fail(exc, "Paperless-Rechte prüfen") from exc

    async def preview(
        self,
        target_id: int,
        source_ids: list[int],
        *,
        kind: MasterKind | str = CORRESPONDENT,
    ) -> MergePreview:
        """Frische Vorschau für die Rückfrage; ändert nichts.

        Ein geschützter Eintrag als Quelle ergibt MergeError("geschuetzt"). Ein geschützter
        bleibender Eintrag ist erlaubt und in target.protected markiert.
        """
        k = get_kind(kind)
        sources = self._check_selection(target_id, source_ids)
        async with self._client_factory() as client:
            current = await self._read(client, k)
            superuser = await self._is_superuser(client)
            self._require(current, target_id, sources)
            self._validate(k, current, target_id, sources)
            overlap = (
                await self._tag_overlap(client, k, target_id, sources) if k.tracks_target else 0
            )
        target = self._entry(current[target_id], k, current)
        entries = [self._entry(current[i], k, current) for i in sources]
        notes: list[str] = []
        if k.key == "tag":
            chain = _tag_ancestors(current, target_id)
            if chain:
                names = ", ".join(f"„{current[c].get('name')}“" for c in chain)
                notes.append(
                    f"„{target.name}“ hat die Ober-Tags {names}: Paperless hängt sie den "
                    "umgehängten Dokumenten mit an."
                )
        move = sum(e.document_count for e in entries)
        if k.tracks_target:
            # Tags: Ein Dokument mit mehreren Quellen oder schon mit dem bleibenden Tag zählt
            # nur einmal (overlap = Doppelzählungen), sonst stimmt "danach" nicht.
            move -= overlap
        return MergePreview(
            target=target,
            sources=entries,
            documents_to_move=move,
            target_total_after=target.document_count + move,
            superuser=superuser,
            kind=k.key,
            notes=notes,
        )

    async def items(self, kind: MasterKind | str = CORRESPONDENT) -> dict[int, dict]:
        """Alle Einträge der Art frisch aus Paperless mit allen Feldern (ID -> Eintrag)."""
        k = get_kind(kind)
        async with self._client_factory() as client:
            return await self._read(client, k)

    async def _tag_overlap(
        self, client: PaperlessClient, kind: MasterKind, target_id: int, sources: list[int]
    ) -> int:
        """Anzahl der Dokumentzählungen, die bei Tags doppelt anfallen: Summe der Quell-Zähler
        minus die Dokumente, die dem bleibenden Tag tatsächlich neu zugeordnet werden."""
        try:
            union: set[int] = set()
            total = 0
            for i in sources:
                ids = await client.document_ids_for(kind, i)
                total += len(ids)
                union.update(ids)
            had = await client.document_ids_with(kind, target_id, sorted(union)) if union else []
        except _PAPERLESS_ERRORS as exc:
            raise _fail(exc, "Dokumente der Tags lesen") from exc
        return total - (len(union) - len(set(had)))

    async def entries(self, kind: MasterKind | str = CORRESPONDENT) -> dict[int, CorrEntry]:
        """Alle Einträge der Art frisch aus Paperless (ID -> Name und Dokumentzahl)."""
        k = get_kind(kind)
        async with self._client_factory() as client:
            current = await self._read(client, k)
        return {
            i: CorrEntry(i, str(item.get("name") or ""), int(item.get("document_count") or 0))
            for i, item in current.items()
        }

    # ---- Suche -----------------------------------------------------------

    def _rater_for(self, kind: MasterKind) -> Callable[[], MasterdataRater] | None:
        if kind.key == "correspondent":
            return self.rater_factory
        factory = self.rater_factory_for_kind
        return (lambda: factory(kind.key)) if factory is not None else None

    async def search(
        self, user: str | None = None, *, kind: MasterKind | str = CORRESPONDENT
    ) -> CandidateRun:
        """Kandidatensuche (Design D6): frisch lesen, Namensvergleich, bei eingeschalteter
        KI-Bewertung deren Urteil dazu, sortieren und als letzte Suche der Art speichern.

        ai_status: ok, aus (nicht eingerichtet, es ging nichts nach außen) oder fehler
        (KI-Aufruf gescheitert oder nach ai_timeout Sekunden abgebrochen; das Ergebnis stammt
        dann nur aus dem Namensvergleich, ai_error nennt den Grund). Paperless-Fehler beim
        Lesen werden als MergeError geworfen.
        """
        k = get_kind(kind)
        by_id = await self.entries(k)
        entries = list(by_id.values())
        name_groups = find_groups(entries, kind=k.key)
        rated: list[CandidateGroup] = []
        ai_status, ai_error = "aus", None
        rater_factory = self._rater_for(k)
        if rater_factory is not None:
            try:
                async with rater_factory() as rater:
                    rated = await asyncio.wait_for(
                        rater.rate(entries, name_groups), timeout=self.ai_timeout
                    )
                ai_status = "ok"
            except TimeoutError:
                ai_status, ai_error = "fehler", f"Zeitüberschreitung nach {self.ai_timeout:g} s"
            except Exception as exc:  # die KI darf die Suche nie verhindern
                log.warning("KI-Bewertung (%s) fehlgeschlagen: %s", k.plural, exc)
                ai_status, ai_error = "fehler", str(exc) or exc.__class__.__name__
        groups = sort_groups(combine(name_groups, rated), by_id)
        self.store_run(groups, ai_status, ai_error, kind=k)
        log.info(
            "Kandidatensuche %s (%s): %d Gruppen, KI %s",
            k.plural,
            user or "-",
            len(groups),
            ai_status,
        )
        run = self.last_run(kind=k)
        assert run is not None
        return run

    # ---- Zusammenführen --------------------------------------------------

    async def merge(
        self,
        target_id: int,
        source_ids: list[int],
        user: str | None,
        *,
        kind: MasterKind | str = CORRESPONDENT,
    ) -> CorrespondentMerge:
        """Führt die Quellen in den bleibenden Eintrag zusammen (Design D2).

        Nur ein Lauf gleichzeitig (sonst MergeError("konflikt")). Schlägt etwas nach dem
        Anlegen des Protokolls fehl, bleibt der Eintrag mit Status teilweise stehen und der
        Fehler wird als MergeError mit merge_id geworfen; der Eintrag wird nur gelöscht,
        wenn ihm danach kein Dokument mehr zugeordnet ist.
        """
        k = get_kind(kind)
        sources = self._check_selection(target_id, source_ids)
        if self._lock.locked():
            raise MergeError("konflikt", "Es läuft bereits eine Zusammenführung.")
        async with self._lock, self._client_factory() as client:
            current = await self._read(client, k)
            self._require(current, target_id, sources)
            self._validate(k, current, target_id, sources)
            # Vor dem ersten Schreiben: Ohne Superuser verlören unsichtbare Dokumente beim
            # Löschen des Eintrags ihre Zuordnung (SET_NULL).
            if not await self._is_superuser(client):
                raise MergeError("rechte", superuser_message(k))
            target_name = str(current[target_id].get("name") or "")
            infos: list[dict] = [
                {
                    "id": i,
                    "name": str(current[i].get("name") or ""),
                    "settings": k.snapshot(current[i]),
                    "deleted": False,
                    **({"had_target": []} if k.tracks_target else {}),
                }
                for i in sources
            ]
            merge_id = self.repo.create_correspondent_merge(
                user, target_id, target_name, infos, kind=k.key
            )
            moved: dict[str, list[int]] = {}
            error: MergeError | None = None
            try:
                for info in infos:
                    await self._merge_one(client, k, merge_id, target_id, info, infos, moved)
                    self.repo.update_correspondent_merge(merge_id, sources=infos, moved=moved)
            except _PAPERLESS_ERRORS as exc:
                error = _fail(exc, f"Zusammenführen von „{info['name']}“", merge_id)
            except MergeError as exc:
                exc.merge_id = merge_id
                error = exc
            except BaseException as exc:
                # Unerwartet (auch Abbruch): Nachziehen und Status laufen trotzdem, dann weiter.
                await self._finish(
                    client, k, merge_id, target_id, target_name, infos, moved,
                    f"Unerwarteter Fehler beim Zusammenführen: {exc.__class__.__name__}: {exc}",
                )  # fmt: skip
                raise
            await self._finish(
                client, k, merge_id, target_id, target_name, infos, moved,
                error.message if error else None,
            )  # fmt: skip
            if error:
                log.warning("Zusammenführung #%d unvollständig: %s", merge_id, error.message)
                raise error
            log.info(
                "Zusammenführung #%d (%s): %d Einträge in #%d",
                merge_id,
                k.plural,
                len(infos),
                target_id,
            )
            record = self.repo.get_correspondent_merge(merge_id)
            assert record is not None
            return record

    async def _finish(
        self,
        client: PaperlessClient,
        kind: MasterKind,
        merge_id: int,
        target_id: int,
        target_name: str,
        infos: list[dict],
        moved: dict[str, list[int]],
        error: str | None,
    ) -> None:
        """Zieht Lectors Daten und Cache nach (D5) und setzt den Abschlussstatus; läuft auch
        nach unerwarteten Fehlern. Der Status wird in jedem Fall geschrieben.

        Rechnungsnamen in Lectors Datenbank gibt es nur für Korrespondenten."""
        try:
            if kind.key == "correspondent":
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
                            remaining = set(await client.document_ids_for(kind, info["id"]))
                        except _PAPERLESS_ERRORS as exc:
                            log.warning("Nachzählen für „%s“ gescheitert: %s", info["name"], exc)
                            continue
                        docs += [d for d in ids if d not in remaining]
                    if docs or old_names:
                        self.repo.rename_invoice_correspondents(
                            docs, target_name, old_names=old_names
                        )
                except Exception:
                    log.exception(
                        "Rechnungsnamen nach Zusammenführung #%d nicht nachgezogen", merge_id
                    )
            try:
                self._names_changed(kind)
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
        kind: MasterKind,
        merge_id: int,
        target_id: int,
        info: dict,
        infos: list[dict],
        moved: dict[str, list[int]],
    ) -> None:
        src_id = info["id"]
        doc_ids = await client.document_ids_for(kind, src_id)
        # Zuerst festhalten, dann ändern: So findet Rückgängig die Dokumente auch nach Abbruch.
        moved[str(src_id)] = doc_ids
        if kind.tracks_target:
            # Dokumente, die den bleibenden Eintrag schon trugen (Tags: Rückgängig nimmt ihn
            # dort nicht ab).
            info["had_target"] = (
                await client.document_ids_with(kind, target_id, doc_ids) if doc_ids else []
            )
        self.repo.update_correspondent_merge(merge_id, sources=infos, moved=moved)
        if doc_ids:
            await client.reassign_documents(kind, doc_ids, target_id, src_id)
        remaining = await client.document_ids_for(kind, src_id)
        if remaining:
            raise MergeError(
                "paperless",
                f"„{info['name']}“ hat nach dem Umhängen noch {len(remaining)} Dokumente; "
                "der Eintrag wurde nicht gelöscht.",
            )
        await client.delete_entry(kind, src_id)
        info["deleted"] = True

    # ---- Rückgängig ------------------------------------------------------

    async def undo(self, merge_id: int, user: str | None) -> UndoResult:
        """Macht eine Zusammenführung rückgängig (Design D8); die Art steht im Protokoll.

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
            kind = get_kind(record.kind)
            if not kind.undo_supported:
                raise MergeError(
                    "konflikt",
                    f"Rückgängig ist für {kind.plural} noch nicht verfügbar.",
                    merge_id,
                )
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
                result = await self._undo(client, kind, record)
            except _PAPERLESS_ERRORS as exc:
                self.repo.update_correspondent_merge(merge_id, status=previous)
                raise _fail(exc, "Rückgängig", merge_id) from exc
            except MergeError as exc:
                self.repo.update_correspondent_merge(merge_id, status=previous)
                exc.merge_id = merge_id
                raise
            self._names_changed(kind)
            self.repo.finish_correspondent_undo(merge_id, {**result.to_dict(), "user": user})
            return result

    async def _undo(
        self, client: PaperlessClient, kind: MasterKind, record: CorrespondentMerge
    ) -> UndoResult:
        current = await self._read(client, kind)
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
        is_tag = kind.key == "tag"
        # Tags (D4): Hat der bleibende Tag Unter-Tags (auch ein neu anzulegender), würde
        # remove_tags sie mit abnehmen; dann bleibt er stehen.
        target_has_children = is_tag and (
            bool(_tag_children(current, record.target_id))
            or any(s.get("settings", {}).get("parent") == record.target_id for s in record.sources)
        )
        for info in record.sources:
            name = info["name"]
            done_before = result.documents_back
            matches = by_name.get(name.casefold(), [])
            if len(matches) == 1:
                new_id, created = matches[0], False
                if info.get("deleted"):
                    result.notes.append(
                        f"„{name}“ gibt es in Paperless wieder; dieser Eintrag wurde verwendet "
                        "und behielt seine Einstellungen."
                    )
            else:
                snapshot = info["settings"]
                if is_tag and snapshot.get("parent") is not None:
                    if snapshot["parent"] in current:
                        pass
                    else:
                        snapshot = {**snapshot, "parent": None}
                        result.notes.append(
                            f"Das Ober-Tag von „{name}“ gibt es nicht mehr; der Tag wurde ohne "
                            "Ober-Tag angelegt."
                        )
                try:
                    new_id = await client.create_full(kind, snapshot)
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
            if is_tag:
                await self._undo_tag_documents(
                    client, record, info, planned, new_id, target_has_children, result
                )
                result.restored.append(
                    {
                        "name": name,
                        "id": new_id,
                        "created": created,
                        "documents_back": result.documents_back - done_before,
                    }
                )
                continue
            back = (
                await client.document_ids_with(kind, record.target_id, planned) if planned else []
            )
            if back:
                await client.reassign_documents(kind, back, new_id, record.target_id)
                if kind.key == "correspondent":
                    self.repo.rename_invoice_correspondents(back, name)
            back_set = set(back)
            skipped = [i for i in planned if i not in back_set]
            result.skipped.extend(skipped)
            result.documents_back += len(back)
            result.restored.append(
                {"name": name, "id": new_id, "created": created, "documents_back": len(back)}
            )
        if result.skipped and not is_tag:
            result.notes.append(
                f"{len(result.skipped)} Dokument(e) sind inzwischen anders zugeordnet und "
                "blieben unverändert."
            )
        if is_tag:
            if result.skipped:
                result.notes.append(
                    f"{len(result.skipped)} Dokument(e) gibt es in Paperless nicht mehr und "
                    "blieben unverändert."
                )
            if result.not_removed:
                result.notes.append(
                    f"„{record.target_name}“ hat inzwischen Unter-Tags und wurde deshalb bei "
                    f"{len(result.not_removed)} Dokument(en) nicht abgenommen (Paperless würde "
                    "die Unter-Tags mit abnehmen)."
                )
            result.notes.append(
                "Ober-Tags, die Paperless beim Zusammenführen mit angehängt hat, bleiben an den "
                "Dokumenten und müssen bei Bedarf von Hand abgenommen werden."
            )
        return result

    async def _undo_tag_documents(
        self,
        client: PaperlessClient,
        record: CorrespondentMerge,
        info: dict,
        planned: list[int],
        new_id: int,
        target_has_children: bool,
        result: UndoResult,
    ) -> None:
        """Hängt den wiederhergestellten Tag allen noch vorhandenen Dokumenten an und nimmt den
        bleibenden Tag nur bei Dokumenten ab, die ihn nicht schon vorher trugen (D4)."""
        existing = await client.existing_document_ids(planned) if planned else []
        existing_set = set(existing)
        result.skipped.extend(i for i in planned if i not in existing_set)
        carrying = (
            set(await client.document_ids_with(TAG, record.target_id, existing))
            if existing
            else set()
        )
        had = set(info.get("had_target") or [])
        remove = [i for i in existing if i in carrying and i not in had]
        keep = [i for i in existing if i not in set(remove)]
        if remove and target_has_children:
            result.not_removed.extend(remove)
            keep, remove = existing, []
        if keep:
            await client.modify_tags(keep, [new_id], [])
        if remove:
            await client.reassign_documents(TAG, remove, new_id, record.target_id)
        result.documents_back += len(existing)

    async def merges_overview(
        self, limit: int = 50, *, kind: MasterKind | str = CORRESPONDENT
    ) -> list[MergeEntry]:
        """Protokoll der Art mit Angabe, ob Rückgängig möglich ist (bleibender Eintrag
        existiert und die Art unterstützt Rückgängig).

        Kann Paperless nicht gelesen werden, gilt Rückgängig vorsichtshalber als nicht möglich.
        """
        k = get_kind(kind)
        records = self.repo.list_correspondent_merges(limit, kind=k.key)
        if not self._lock.locked():
            # Ein Eintrag laeuft ohne aktiven Lauf blieb nach Abbruch/Neustart stehen: Er gilt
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
                    existing = set(await self._read(client, k))
            except MergeError as exc:
                log.warning("Protokoll: %s nicht lesbar: %s", k.plural, exc.message)
        return [
            MergeEntry(
                merge=r,
                undo_possible=k.undo_supported
                and r.status in ("fertig", "teilweise")
                and existing is not None
                and r.target_id in existing,
                document_count=sum(len(v) for v in r.moved.values()),
            )
            for r in records
        ]

    # ---- Abgelehnte Gruppen ---------------------------------------------

    def reject(
        self,
        ids: list[int],
        names: list[str],
        user: str | None,
        *,
        kind: MasterKind | str = CORRESPONDENT,
    ) -> str:
        """Markiert eine Gruppe als "kein Duplikat"; Rückgabe: ihr Schlüssel."""
        return self.repo.add_not_duplicate(ids, names, user, kind=get_kind(kind).key)

    def unreject(self, key: str, *, kind: MasterKind | str = CORRESPONDENT) -> bool:
        return self.repo.remove_not_duplicate(key, kind=get_kind(kind).key)

    def rejections(self, *, kind: MasterKind | str = CORRESPONDENT) -> list[dict]:
        return self.repo.list_not_duplicates(kind=get_kind(kind).key)

    # ---- Ergebnis der letzten Suche --------------------------------------

    def store_run(
        self,
        groups: list[CandidateGroup],
        ai_status: str | None,
        ai_error: str | None,
        *,
        kind: MasterKind | str = CORRESPONDENT,
    ) -> None:
        self.repo.store_candidate_run(
            json.dumps([g.to_dict() for g in groups], ensure_ascii=False),
            ai_status,
            ai_error,
            kind=get_kind(kind).key,
        )

    def last_run(
        self,
        existing_ids: set[int] | None = None,
        *,
        kind: MasterKind | str = CORRESPONDENT,
    ) -> CandidateRun | None:
        """Die letzte Suche der Art ohne Gruppen, die Teilmenge einer abgelehnten Gruppe sind (D7).

        Mit existing_ids (frisch gelesene IDs der Art) werden die Gruppen zuerst auf
        existierende IDs reduziert (unter 2 entfällt die Gruppe); die Teilmengenprüfung läuft
        auf der reduzierten Menge, damit veraltete IDs eine abgelehnte Gruppe nicht wieder
        auftauchen lassen.
        """
        k = get_kind(kind)
        row = self.repo.get_candidate_run(kind=k.key)
        if row is None:
            return None
        rejected = [set(r["ids"]) for r in self.repo.list_not_duplicates(kind=k.key)]
        groups = [CandidateGroup.from_dict(d) for d in json.loads(row["groups_json"])]
        if existing_ids is not None:
            groups = [replace(g, ids=[i for i in g.ids if i in existing_ids]) for g in groups]
            groups = [g for g in groups if len(g.ids) >= 2]
        visible = [g for g in groups if not any(set(g.ids) <= r for r in rejected)]
        return CandidateRun(row["created_at"], visible, row["ai_status"], row["ai_error"])


__all__ = [
    "SUPERUSER_MESSAGE",
    "CandidateRun",
    "MasterdataMergeService",
    "MergeEntry",
    "MergeError",
    "MergePreview",
    "PreviewEntry",
    "UndoResult",
    "correspondent_group_key",
    "protected_names",
    "rule_text",
    "superuser_message",
]
