"""Auslieferung von Dateien (Vorschau und Original), geteilt von Web und App-Schnittstelle.

Die Schutzlogik für eingebettete Vorschauen (Typ-Whitelist, Header) und das Auffinden des
lokalen Originals eines Vorgangs. Aus `main` herausgelöst (Change app-schnittstelle-alltag D7),
damit `api_paperless` nicht `main` importieren muss; das Verhalten ist unverändert.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import quote

from .config import Settings
from .models import DocStatus
from .recovery import _find_in_processed
from .repository import Repository

# Schutz- und Cache-Header jeder eingebetteten Vorschau (Paperless und lokales Original).
_PREVIEW_HEADERS = {
    "X-Frame-Options": "SAMEORIGIN",
    # Skripte aus, sonst nur eigene Ressourcen. Bewusst `default-src 'self'` statt
    # `'none'`: Der PDF-Viewer des Browsers lädt eigene Ressourcen nach, und ein
    # strengeres CSP ließ sich hier nicht im Browser verifizieren.
    "Content-Security-Policy": "default-src 'self'; script-src 'none'; frame-ancestors 'self'",
    # Kurz zwischenspeichern: Hin- und Herblättern in der Seitenleiste lädt sonst
    # jedes Mal neu. `private`, weil die Antwort hinter der Anmeldung liegt.
    "Cache-Control": "private, max-age=300",
}

_PREVIEW_TYPE_RE = re.compile(r"application/pdf|image/(?:png|jpeg|gif|webp|tiff)")


# Endungen, die als Vorschau ausgeliefert werden (Content-Type aus der Endung, nie aus dem
# Dateiinhalt); alles andere — insbesondere XML-E-Rechnungen — ist ein Download.
_ORIGINAL_PREVIEW_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}
_ORIGINAL_DOWNLOAD_TYPES = {".xml": "application/xml"}
# Nur abgeschlossene Vorgänge haben ein Original in `processed`/`error`; vorher liegt es noch
# im Eingang, den die Ansicht bewusst nicht ausliefert.
_ORIGINAL_STATUSES = (DocStatus.DONE, DocStatus.SKIPPED_ERECHNUNG, DocStatus.FAILED)


# Fehlgeschlagene Lazy-Suchen (Dokument-ID -> Zeitpunkt): Die Suche hasht Dateien und liefe
# sonst bei jedem Refresh der Ansicht erneut. Nur im Speicher; ein Neustart sucht neu.
_ORIGINAL_MISS_TTL_SECONDS = 600.0
_ORIGINAL_MISS_MAX = 2000
_ORIGINAL_MISS: dict[int, float] = {}
_miss_clock = time.monotonic


def _inside_original_roots(path: Path, settings: Settings) -> Path | None:
    """Der aufgelöste Pfad, wenn er unter ``processed_dir`` oder ``error_dir`` liegt (Design D7)."""
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        return None
    for root in (settings.processed_dir, settings.error_dir):
        try:
            if resolved.is_relative_to(root.resolve()):
                return resolved
        except (OSError, RuntimeError):
            continue
    return None


def _locate_original_sync(repo: Repository, settings: Settings, doc) -> Path | None:
    """Ermittelt das lokale Original eines Vorgangs; ``None``, wenn es nicht auslieferbar ist.

    Der Pfad kommt ausschließlich aus der Datenbank (``original_path``), nie aus der
    Anfrage. Beim Altbestand ohne gespeicherten Pfad wird er einmal über Name und Prüfsumme
    gesucht (wie die Recovery, Design D2) und gespeichert. Gesucht wird auch im Fehlerordner:
    Fehler-Originale sind byte-identisch zum Eingang, ``file_hash`` passt dort ebenso.
    Blockierend (Dateisystem, Hash) — Aufrufer nutzen ``asyncio.to_thread``.
    """
    if doc.original_path:
        safe = _inside_original_roots(Path(doc.original_path), settings)
        return safe if safe is not None and safe.is_file() else None
    if doc.status not in _ORIGINAL_STATUSES:
        return None
    now = _miss_clock()
    missed = _ORIGINAL_MISS.get(doc.id)
    if missed is not None and now - missed < _ORIGINAL_MISS_TTL_SECONDS:
        return None
    for folder in (settings.processed_dir, settings.error_dir):
        found = _find_in_processed(folder, doc.original_filename, doc.file_hash)
        if found is None:
            continue
        safe = _inside_original_roots(found, settings)
        if safe is not None:
            repo.update_document(doc.id, original_path=str(found))
            _ORIGINAL_MISS.pop(doc.id, None)
            return safe
    if len(_ORIGINAL_MISS) >= _ORIGINAL_MISS_MAX:
        for key, stamp in list(_ORIGINAL_MISS.items()):
            if now - stamp >= _ORIGINAL_MISS_TTL_SECONDS:
                del _ORIGINAL_MISS[key]
        if len(_ORIGINAL_MISS) >= _ORIGINAL_MISS_MAX:
            _ORIGINAL_MISS.clear()
    _ORIGINAL_MISS[doc.id] = now
    return None


def _attachment_disposition(filename: str) -> str:
    """``Content-Disposition: attachment`` mit ASCII-Rückfall und RFC-5987-Name (UTF-8)."""
    fallback = re.sub(r"[^A-Za-z0-9._-]+", "_", filename.encode("ascii", "ignore").decode())
    fallback = fallback.strip("._") or "download"
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"
