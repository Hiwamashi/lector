"""Repository: Aufräumen nach dem Löschen eines Dokuments in Paperless (metadaten-pflege)."""

import sqlite3

from app.models import (
    DocStatus,
    EventType,
    InvoiceEventType,
    InvoiceVoucherMatch,
    MatchKind,
    RecipientStatus,
)
from app.repository import Repository


def make_repo(tmp_path):
    return Repository(tmp_path / "lector.db")


def _count(repo, sql, *params):
    return repo._conn.execute(sql, params).fetchone()[0]


def _vorgang(repo, name="scan.pdf", file_hash="h1", paperless_id=None):
    doc_id = repo.create_document(
        original_filename=name, source_path=f"/in/{name}", file_hash=file_hash
    )
    if paperless_id is not None:
        repo.update_document(doc_id, paperless_id=paperless_id)
    return doc_id


def test_forget_raeumt_rechnung_und_cache_auf(tmp_path):
    repo = make_repo(tmp_path)
    inv_id = repo.upsert_invoice(paperless_id=42, title="Rechnung", correspondent="Acme")
    other_id = repo.upsert_invoice(paperless_id=43, title="Andere", correspondent=None)
    repo.add_invoice_event(inv_id, InvoiceEventType.SYNCED, "x")
    repo.add_invoice_event(other_id, InvoiceEventType.SYNCED, "y")
    repo.replace_auto_matches(
        [
            InvoiceVoucherMatch(invoice_id=inv_id, voucher_id="V1", kind=MatchKind.ID),
            InvoiceVoucherMatch(invoice_id=other_id, voucher_id="V2", kind=MatchKind.ID),
        ]
    )
    for pid in (42, 43):
        repo.set_recipient_cache(
            pid, suggested_label="Familie", confidence=0.9, reasoning="r",
            status=RecipientStatus.SUGGESTED,
        )

    assert repo.forget_paperless_document(42) == 0

    assert repo.get_invoice_by_paperless(42) is None
    assert repo.get_recipient_cache(42) is None
    assert _count(repo, "SELECT COUNT(*) FROM invoice_events WHERE invoice_id = ?", inv_id) == 0
    assert (
        _count(repo, "SELECT COUNT(*) FROM invoice_voucher_matches WHERE invoice_id = ?", inv_id)
        == 0
    )
    # Fremde Dokumente bleiben unberührt.
    assert repo.get_invoice_by_paperless(43) is not None
    assert repo.get_recipient_cache(43) is not None
    assert _count(repo, "SELECT COUNT(*) FROM invoice_events WHERE invoice_id = ?", other_id) == 1
    assert (
        _count(repo, "SELECT COUNT(*) FROM invoice_voucher_matches WHERE invoice_id = ?", other_id)
        == 1
    )


def test_forget_markiert_vorgaenge_und_schreibt_event(tmp_path):
    repo = make_repo(tmp_path)
    a = _vorgang(repo, "a.pdf", "ha", paperless_id=7)
    b = _vorgang(repo, "b.pdf", "hb", paperless_id=7)
    fremd = _vorgang(repo, "c.pdf", "hc", paperless_id=8)
    ohne = _vorgang(repo, "d.pdf", "hd")

    assert repo.forget_paperless_document(7) == 2

    for doc_id in (a, b):
        doc = repo.get_document(doc_id)
        assert doc.paperless_deleted_at is not None
        assert doc.paperless_id == 7  # bleibt zur Nachvollziehbarkeit stehen
        events = [e for e in repo.list_events(doc_id) if e["event_type"] == "paperless_deleted"]
        assert len(events) == 1
        assert events[0]["message"] == "In Paperless gelöscht (Paperless-ID 7)"
    for doc_id in (fremd, ohne):
        assert repo.get_document(doc_id).paperless_deleted_at is None
        assert not [
            e for e in repo.list_events(doc_id) if e["event_type"] == EventType.PAPERLESS_DELETED
        ]


def test_forget_ohne_bezuege_ist_harmlos(tmp_path):
    repo = make_repo(tmp_path)
    assert repo.forget_paperless_document(999) == 0


def test_find_by_hash_active_ignoriert_geloeschte(tmp_path):
    repo = make_repo(tmp_path)
    doc_id = _vorgang(repo, "x.pdf", "samehash", paperless_id=5)
    repo.set_status(doc_id, DocStatus.DONE)
    assert repo.find_by_hash_active("samehash").id == doc_id

    repo.forget_paperless_document(5)
    assert repo.find_by_hash_active("samehash") is None

    # Ein neuer Vorgang derselben Datei wird wieder gefunden, der gelöschte nicht.
    neu = _vorgang(repo, "x.pdf", "samehash")
    assert repo.find_by_hash_active("samehash").id == neu


def test_migration_ergaenzt_spalte_in_bestehender_db(tmp_path):
    db = tmp_path / "alt.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            original_filename TEXT NOT NULL,
            source_path TEXT NOT NULL,
            file_hash TEXT,
            status TEXT NOT NULL,
            doc_type TEXT, ocr_engine TEXT, total_pages INTEGER,
            processed_pages INTEGER NOT NULL DEFAULT 0,
            attempt_count INTEGER NOT NULL DEFAULT 0,
            next_retry_at TEXT, error_message TEXT, output_path TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            started_at TEXT, finished_at TEXT
        );
        INSERT INTO documents (original_filename, source_path, file_hash, status)
        VALUES ('alt.pdf', '/in/alt.pdf', 'oldhash', 'done');
        """
    )
    conn.commit()
    conn.close()

    repo = Repository(db)  # init_db migriert
    cols = {r["name"] for r in repo._conn.execute("PRAGMA table_info(documents)")}
    assert "paperless_deleted_at" in cols
    doc = repo.get_document(1)
    assert doc.paperless_deleted_at is None
    assert repo.find_by_hash_active("oldhash").id == 1
    # Zweiter Start ist idempotent.
    Repository(db)
