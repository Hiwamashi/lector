"""SQLite-Anbindung im WAL-Modus inkl. Schema-Initialisierung (siehe PRD §4.3)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    original_filename TEXT    NOT NULL,
    source_path       TEXT    NOT NULL,
    file_hash         TEXT,
    status            TEXT    NOT NULL,
    doc_type          TEXT,
    ocr_engine        TEXT,
    total_pages       INTEGER,
    processed_pages   INTEGER NOT NULL DEFAULT 0,
    attempt_count     INTEGER NOT NULL DEFAULT 0,
    next_retry_at     TEXT,
    error_message     TEXT,
    output_path       TEXT,
    page_limit_approved INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    started_at        TEXT,
    finished_at       TEXT,
    output_hash       TEXT,
    original_path     TEXT,
    consumed_at       TEXT,
    paperless_id      INTEGER,
    paperless_link    TEXT,
    paperless_checked_at TEXT,
    paperless_deleted_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_documents_next_retry ON documents(next_retry_at);

CREATE TABLE IF NOT EXISTS document_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    timestamp   TEXT    NOT NULL DEFAULT (datetime('now')),
    event_type  TEXT    NOT NULL,
    message     TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_document ON document_events(document_id);

-- ----------------------------------------------------------------------------
-- Entkoppeltes Zusatz-Feature: aus Paperless gelesene Rechnungen (Dokumententyp),
-- daraus erzeugte GiroCode-Zahldaten und SevDesk-Export-Status.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS paperless_invoices (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    paperless_id      INTEGER NOT NULL UNIQUE,
    title             TEXT,
    correspondent     TEXT,
    creditor_name     TEXT,
    iban              TEXT,
    bic               TEXT,
    amount            REAL,
    currency          TEXT    NOT NULL DEFAULT 'EUR',
    purpose           TEXT,
    source            TEXT,
    giro_status       TEXT    NOT NULL DEFAULT 'none',
    sevdesk_status    TEXT    NOT NULL DEFAULT 'none',
    sevdesk_voucher_id TEXT,
    paid              INTEGER NOT NULL DEFAULT 0,
    exported_at       TEXT,
    written_back_at   TEXT,
    last_synced_at    TEXT,
    error_message     TEXT,
    document_date     TEXT,
    recipient_label   TEXT,
    paperless_voucher_ref TEXT,
    review_reason     TEXT,
    payment_method    TEXT,
    payment_source    TEXT,
    payment_hint      TEXT,
    due_date          TEXT,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_invoices_paperless ON paperless_invoices(paperless_id);
CREATE INDEX IF NOT EXISTS idx_invoices_sevdesk ON paperless_invoices(sevdesk_status);

CREATE TABLE IF NOT EXISTS invoice_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id  INTEGER NOT NULL REFERENCES paperless_invoices(id) ON DELETE CASCADE,
    timestamp   TEXT    NOT NULL DEFAULT (datetime('now')),
    event_type  TEXT    NOT NULL,
    message     TEXT
);

CREATE INDEX IF NOT EXISTS idx_invoice_events_invoice ON invoice_events(invoice_id);

-- ----------------------------------------------------------------------------
-- Bewahrte Teilergebnisse der Texterkennung, ein Datensatz je Block. Sie dienen
-- ausschließlich dem Wiederholversuch: Scheitert ein Lauf an einem späteren Block,
-- müssen die früheren nicht erneut (und erneut kostenpflichtig) erkannt werden.
-- `fingerprint` bindet den Eintrag an Inhalt und Bedingungen des Laufs; weicht er ab,
-- wird der Eintrag nicht verwendet, sondern beim nächsten Lauf überschrieben.
-- Wird beim Erreichen eines Endzustands geleert und verfällt sonst nach einer Frist.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ocr_chunk_cache (
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    fingerprint TEXT    NOT NULL,
    page_count  INTEGER NOT NULL,
    payload     TEXT    NOT NULL,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_chunk_cache_created ON ocr_chunk_cache(created_at);

-- ----------------------------------------------------------------------------
-- Empfänger-Zuordnung: Cache des KI-Vorschlags je Paperless-Dokument. Der
-- maßgebliche Empfänger-Wert lebt im Paperless-Custom-Field; hier liegt nur der
-- Vorschlag + Review-Status, damit die Übersicht ohne erneuten LLM-Aufruf lädt.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS document_recipients (
    paperless_id    INTEGER PRIMARY KEY,
    suggested_label TEXT,
    confidence      REAL,
    reasoning       TEXT,
    status          TEXT    NOT NULL DEFAULT 'none',
    it_probability  REAL,
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- ----------------------------------------------------------------------------
-- SevDesk-Abgleich: lokaler Abzug der SevDesk-Belege (Vollabruf), die Zuordnung
-- Rechnung <-> Beleg und der Zustand des Belegabrufs.
-- `sevdesk_vouchers` hat bewusst keine Beziehung zu Rechnungen: Der Abzug gehört dem
-- Abruf und wird als Ganzes ersetzt. `invoice_voucher_matches.voucher_id` hat bewusst
-- keinen Fremdschlüssel auf den Abzug: Ein `id`-Treffer darf auf einen Beleg zeigen,
-- der (noch/nicht mehr) im Abzug steht ("Beleg in SevDesk nicht gefunden").
-- kind: id | similar | confirmed | rejected. Zeitstempel UTC 'YYYY-MM-DD HH:MM:SS'.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sevdesk_vouchers (
    voucher_id    TEXT PRIMARY KEY,
    voucher_date  TEXT,
    supplier_name TEXT,
    sum_gross     REAL,
    currency      TEXT,
    description   TEXT,
    status        TEXT,
    last_seen_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_sevdesk_vouchers_sum ON sevdesk_vouchers(sum_gross);

CREATE TABLE IF NOT EXISTS invoice_voucher_matches (
    invoice_id INTEGER NOT NULL REFERENCES paperless_invoices(id) ON DELETE CASCADE,
    voucher_id TEXT    NOT NULL,
    kind       TEXT    NOT NULL,
    score      REAL,
    decided_at TEXT,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (invoice_id, voucher_id)
);

CREATE INDEX IF NOT EXISTS idx_matches_voucher ON invoice_voucher_matches(voucher_id);
CREATE INDEX IF NOT EXISTS idx_matches_kind ON invoice_voucher_matches(kind);

-- Genau eine Zeile (id = 1): Stand des letzten Belegabrufs.
CREATE TABLE IF NOT EXISTS sevdesk_sync_state (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    last_success_at TEXT,
    last_error      TEXT,
    last_error_at   TEXT
);

-- ----------------------------------------------------------------------------
-- Web-Anmeldung (AUTH_MODE=oidc): serverseitige Sitzungsliste. Das signierte Cookie
-- trägt nur die `id`; gültig ist eine Sitzung, solange sie hier steht und weder 30 Tage
-- Leerlauf (last_seen_at) noch 90 Tage seit der Anmeldung (created_at) überschritten sind.
-- Zeitstempel UTC im Format 'YYYY-MM-DD HH:MM:SS'.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS web_sessions (
    id           TEXT PRIMARY KEY,
    username     TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    auth_source  TEXT NOT NULL DEFAULT 'paperless'
);

CREATE INDEX IF NOT EXISTS idx_web_sessions_last_seen ON web_sessions(last_seen_at);

-- ----------------------------------------------------------------------------
-- Korrespondenten zusammenführen (Change korrespondenten-zusammenfuehren, D7).
-- Genau eine Zeile (id = 1): Ergebnis der letzten Kandidatensuche.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS correspondent_candidate_runs (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    groups_json TEXT NOT NULL,
    ai_status   TEXT,
    ai_error    TEXT
);

-- Protokoll je Zusammenführung. status: laeuft | fertig | teilweise | rueckgaengig.
-- sources_json: Einstellungen der wegfallenden Einträge; moved_json: {quell_id: [doc_ids]}.
CREATE TABLE IF NOT EXISTS correspondent_merges (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at       TEXT    NOT NULL DEFAULT (datetime('now')),
    user             TEXT,
    target_id        INTEGER NOT NULL,
    target_name      TEXT    NOT NULL,
    sources_json     TEXT    NOT NULL,
    moved_json       TEXT    NOT NULL DEFAULT '{}',
    status           TEXT    NOT NULL,
    error            TEXT,
    undone_at        TEXT,
    undo_result_json TEXT
);

-- Als „kein Duplikat“ abgelehnte Gruppen; key = aufsteigend sortierte IDs, kommagetrennt. Bei
-- Dokumenttypen und Tags steht der Art-Schlüssel davor („tag:3,5“), weil key allein der
-- Primärschlüssel ist; Korrespondenten behalten den Schlüssel ohne Präfix. Spalte kind: siehe
-- _MIGRATIONS (Change stammdaten-zusammenfuehren, D7).
CREATE TABLE IF NOT EXISTS correspondent_not_duplicates (
    key        TEXT PRIMARY KEY,
    names_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    user       TEXT
);

-- Ergebnis der letzten Kandidatensuche je Stammdatenart (Change stammdaten-zusammenfuehren, D7);
-- löst correspondent_candidate_runs ab, dessen Zeile beim Start als kind = 'correspondent'
-- übernommen wird.
CREATE TABLE IF NOT EXISTS masterdata_candidate_runs (
    kind        TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    groups_json TEXT NOT NULL,
    ai_status   TEXT,
    ai_error    TEXT
);

-- ----------------------------------------------------------------------------
-- Agenten-Zugang über MCP (Change agenten-mcp-zugang, D4/D6). Gespeichert wird nur der
-- SHA-256-Hash des Token-Werts (token_hash) und die ersten 8 Zeichen nach dem Präfix
-- (token_prefix) zur Wiedererkennung. expires_at NULL = unbegrenzt gültig. Zeitstempel UTC im
-- Format 'YYYY-MM-DD HH:MM:SS'. tier: 0 = lesen, 1 = ändern, 2 = einschneidend.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agent_tokens (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    tier          INTEGER NOT NULL CHECK (tier BETWEEN 0 AND 2),
    token_hash    TEXT    NOT NULL UNIQUE,
    token_prefix  TEXT    NOT NULL,
    created_by    TEXT,
    created_at    TEXT    NOT NULL,
    expires_at    TEXT,
    revoked_at    TEXT,
    revoked_by    TEXT,
    last_used_at  TEXT
);

-- Protokoll jedes ändernden oder einschneidenden Werkzeugaufrufs (auch abgelehnter).
-- outcome: ok | abgelehnt | fehler.
CREATE TABLE IF NOT EXISTS agent_calls (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    token_id    INTEGER NOT NULL REFERENCES agent_tokens(id),
    actor       TEXT    NOT NULL,
    tool        TEXT    NOT NULL,
    target      TEXT,
    outcome     TEXT    NOT NULL CHECK (outcome IN ('ok', 'abgelehnt', 'fehler')),
    message     TEXT,
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_agent_calls_created ON agent_calls(created_at DESC, id DESC);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    """Öffnet eine Verbindung mit aktiviertem WAL-Modus und Foreign-Keys."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


# Spalten, die nach dem ersten Release ergänzt wurden und in bestehenden DBs
# per ALTER TABLE nachgezogen werden müssen (CREATE TABLE IF NOT EXISTS greift dort nicht).
_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("paperless_invoices", "document_date", "TEXT"),
    ("documents", "page_limit_approved", "INTEGER NOT NULL DEFAULT 0"),
    ("paperless_invoices", "recipient_label", "TEXT"),
    ("paperless_invoices", "paperless_voucher_ref", "TEXT"),
    ("paperless_invoices", "review_reason", "TEXT"),
    ("document_recipients", "it_probability", "REAL"),
    # Verknüpfung Vorgang -> Paperless-Dokument (Change scan-paperless-verknuepfung).
    ("documents", "output_hash", "TEXT"),
    ("documents", "original_path", "TEXT"),
    ("documents", "consumed_at", "TEXT"),
    ("documents", "paperless_id", "INTEGER"),
    ("documents", "paperless_link", "TEXT"),
    ("documents", "paperless_checked_at", "TEXT"),
    # Dokument in Paperless gelöscht (Change metadaten-pflege, D6). Der Vorgang bleibt, die
    # Paperless-ID bleibt zur Nachvollziehbarkeit stehen.
    ("documents", "paperless_deleted_at", "TEXT"),
    # Herkunft der Web-Sitzung (Change plattform-anmeldung, D6). Der Vorgabewert 'paperless' bleibt
    # für bestehende DBs; Sitzungen dieser Herkunft löscht der Start im Modus `oidc`. Das Programm
    # setzt die Herkunft immer ausdrücklich.
    ("web_sessions", "auth_source", "TEXT NOT NULL DEFAULT 'paperless'"),
    # Stammdatenart von Protokoll und Merkliste (Change stammdaten-zusammenfuehren, D7).
    ("correspondent_merges", "kind", "TEXT NOT NULL DEFAULT 'correspondent'"),
    ("correspondent_not_duplicates", "kind", "TEXT NOT NULL DEFAULT 'correspondent'"),
    # Zahlart und Fälligkeit je Rechnung (Change zahlart-erkennen, D6). NULL bei payment_method
    # heißt „noch nicht erkannt“ und steuert den Nachlauf des Syncs.
    ("paperless_invoices", "payment_method", "TEXT"),
    ("paperless_invoices", "payment_source", "TEXT"),
    ("paperless_invoices", "payment_hint", "TEXT"),
    ("paperless_invoices", "due_date", "TEXT"),
    # Regelstand, mit dem Lector Zahlart und Fälligkeit selbst erkannt hat (DETECTOR_VERSION in
    # app/zahlart.py). NULL = vor Einführung der Spalte erkannt oder nicht von Lector erkannt
    # (manuell, aus Paperless); steuert die einmalige Neubewertung nach einem Regel-Update.
    ("paperless_invoices", "payment_detector_version", "INTEGER"),
)


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, decl in _MIGRATIONS:
        cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


# Indizes auf nachgezogene Spalten: Sie dürfen erst nach `_migrate()` angelegt werden,
# sonst scheitert das Schema in einer bestehenden DB an der noch fehlenden Spalte.
_POST_MIGRATION_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_invoices_recipient ON paperless_invoices(recipient_label)",
    "CREATE INDEX IF NOT EXISTS idx_documents_paperless_link ON documents(paperless_link)",
)


def _repair_data(conn: sqlite3.Connection) -> None:
    """Einmalige Datenreparaturen, versioniert über PRAGMA user_version (läuft je DB genau einmal).

    Version 1: Das Paperless-Feld "Zahlart" entstand erst mit dem Change zahlart-erkennen und
    wurde von Lector selbst angelegt; außer Lector hat dort niemand Werte gesetzt. Ein Fehler im
    Nachtrag markierte Lectors eigene, nach Paperless geschriebene Werte als "paperless". Sie
    gelten wieder als erkannt (text) und ohne Regelstand, damit die Neubewertung sie prüft
    (sie schreibt nur, wenn der Paperless-Wert noch dem lokalen entspricht).
    """
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < 1:
        conn.execute(
            "UPDATE paperless_invoices SET payment_source = 'text', "
            "payment_detector_version = NULL WHERE payment_source = 'paperless'"
        )
        conn.execute("PRAGMA user_version = 1")


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _migrate(conn)
    _repair_data(conn)
    for statement in _POST_MIGRATION_INDEXES:
        conn.execute(statement)
    # Den bisherigen Suchlauf der Korrespondenten übernehmen (nur, wenn es noch keinen gibt).
    conn.execute(
        "INSERT OR IGNORE INTO masterdata_candidate_runs "
        "(kind, created_at, groups_json, ai_status, ai_error) "
        "SELECT 'correspondent', created_at, groups_json, ai_status, ai_error "
        "FROM correspondent_candidate_runs WHERE id = 1"
    )
    conn.commit()
