"""Beschreibung der drei Stammdatenarten (Change stammdaten-zusammenfuehren, Design D1).

Eine MasterKind bündelt, was Paperless-Client und Zusammenführ-Dienst je Art unterscheidet:
Paperless-Pfad, Dokumentfilter, Sammeländerung samt Parameterbau, Felder für das Wiederanlegen
(Snapshot), Name des Namenscaches und die deutschen Anzeigenamen. Das Modul importiert nichts aus
dem Rest der Anwendung, damit paperless.py und der Dienst es gefahrlos nutzen können.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


def _base_snapshot(item: dict) -> dict:
    """Einstellungen, die alle drei Arten gemeinsam haben (Antwort mit full_perms)."""
    return {
        "name": str(item.get("name") or ""),
        "match": str(item.get("match") or ""),
        "matching_algorithm": int(item.get("matching_algorithm") or 0),
        "is_insensitive": bool(item.get("is_insensitive", True)),
        "owner": item.get("owner"),
        "permissions": item.get("permissions"),
    }


def _tag_snapshot(item: dict) -> dict:
    """Zusätzlich Farbe, Ober-Tag (ID) und Posteingangs-Kennzeichen."""
    return {
        **_base_snapshot(item),
        "color": item.get("color"),
        "is_inbox_tag": bool(item.get("is_inbox_tag", False)),
        "parent": item.get("parent"),
    }


def _no_extra(snapshot: dict) -> dict:
    return {}


def _tag_create_extra(snapshot: dict) -> dict:
    extra: dict[str, object] = {"is_inbox_tag": bool(snapshot.get("is_inbox_tag", False))}
    if snapshot.get("color"):
        extra["color"] = snapshot["color"]
    if snapshot.get("parent") is not None:
        extra["parent"] = snapshot["parent"]
    return extra


@dataclass(frozen=True)
class MasterKind:
    """Eine Stammdatenart.

    key: Schlüssel in Protokoll, Merkliste und Namenscache (correspondent, document_type, tag).
    slug: Pfadteil der Weboberfläche (korrespondenten, dokumenttypen, tags).
    path: Paperless-API-Pfad ohne Schrägstriche (correspondents, document_types, tags).
    doc_filter: Dokumentfilter, der die Dokumente eines Eintrags liefert.
    bulk_method: Methode der Paperless-Sammeländerung.
    snapshot: Einstellungen eines Eintrags zum Wiederanlegen.
    create_extra: Felder, die beim Anlegen zusätzlich zu den gemeinsamen gesendet werden.
    undo_supported: ob Rückgängig für diese Art umgesetzt ist.
    """

    key: str
    slug: str
    path: str
    doc_filter: str
    bulk_method: str
    snapshot: Callable[[dict], dict]
    create_extra: Callable[[dict], dict]
    singular: str
    plural: str
    undo_supported: bool = True
    # Ob das Protokoll je Quelle festhält, welche Dokumente den bleibenden Eintrag schon trugen
    # (Schlüssel had_target in den Quell-Einträgen). Nur bei Tags, wo ein Dokument mehrere trägt.
    tracks_target: bool = False

    @property
    def cache_name(self) -> str:
        """Name der Namensliste in PaperlessSync (gleich dem Schlüssel)."""
        return self.key

    def bulk_parameters(self, target_id: int, source_id: int) -> dict:
        """Parameter der Sammeländerung, die Dokumente von source_id auf target_id umhängt."""
        if self.key == "tag":
            return {"add_tags": [target_id], "remove_tags": [source_id]}
        if self.key == "document_type":
            return {"document_type": target_id}
        return {"correspondent": target_id}


CORRESPONDENT = MasterKind(
    key="correspondent",
    slug="korrespondenten",
    path="correspondents",
    doc_filter="correspondent__id",
    bulk_method="set_correspondent",
    snapshot=_base_snapshot,
    create_extra=_no_extra,
    singular="Korrespondent",
    plural="Korrespondenten",
)

DOCUMENT_TYPE = MasterKind(
    key="document_type",
    slug="dokumenttypen",
    path="document_types",
    doc_filter="document_type__id",
    bulk_method="set_document_type",
    snapshot=_base_snapshot,
    create_extra=_no_extra,
    singular="Dokumenttyp",
    plural="Dokumenttypen",
)

TAG = MasterKind(
    key="tag",
    slug="tags",
    path="tags",
    doc_filter="tags__id__all",
    bulk_method="modify_tags",
    snapshot=_tag_snapshot,
    create_extra=_tag_create_extra,
    singular="Tag",
    plural="Tags",
    # Rückgängig für Tags folgt mit Aufgabe 2.5; bis dahin lehnt der Dienst es ab.
    undo_supported=False,
    tracks_target=True,
)

KINDS: dict[str, MasterKind] = {k.key: k for k in (CORRESPONDENT, DOCUMENT_TYPE, TAG)}
KINDS_BY_SLUG: dict[str, MasterKind] = {k.slug: k for k in KINDS.values()}


def get_kind(kind: MasterKind | str) -> MasterKind:
    """Löst eine Art aus Objekt, Schlüssel oder URL-Slug auf (ValueError bei Unbekanntem)."""
    if isinstance(kind, MasterKind):
        return kind
    found = KINDS.get(kind) or KINDS_BY_SLUG.get(kind)
    if found is None:
        raise ValueError(f"Unbekannte Stammdatenart: {kind!r}")
    return found


__all__ = [
    "CORRESPONDENT",
    "DOCUMENT_TYPE",
    "KINDS",
    "KINDS_BY_SLUG",
    "TAG",
    "MasterKind",
    "get_kind",
]
