"""Lesende MCP-Werkzeuge der Stufe 0 (Change agenten-mcp-zugang, Aufgabe 3.2)."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from types import SimpleNamespace

import pytest

from app.mcp import (
    tokens,
    tools_read,  # noqa: F401  (registriert die Werkzeuge)
)
from app.mcp.registry import REGISTRY, ToolContext, call_tool, list_tools
from app.models import GiroStatus, SevdeskStatus
from app.repository import Repository


class _Sync:
    enabled = True
    sevdesk_enabled = True
    view_enabled = True

    def __init__(self):
        self.archive_calls = []

    def recipient_option_available(self, label):
        return None

    async def list_archive(self, **kwargs):
        self.archive_calls.append(kwargs)
        row = SimpleNamespace(
            paperless_id=5, title="Vertrag", correspondent="Firma", document_type="Vertrag",
            tags=["a"], document_date=None, lector_document_id=None,
        )  # fmt: skip
        return SimpleNamespace(rows=[row], count=1, page=1, total_pages=1)


SETTINGS = SimpleNamespace(
    sevdesk_context_label="IT-Consulting",
    sevdesk_context_min_confidence=0.7,
    lector_public_url="https://lector.example.org",
    feature_paperless_sync=True,
    feature_sevdesk_export=True,
    watch_dir="/scan-in",
    consume_dir="/consume",
    processed_dir="/processed",
    error_dir="/error",
    db_path="/data/lector.db",
)


@pytest.fixture
def repo(tmp_path):
    r = Repository(tmp_path / "lector.db")
    yield r
    r.close()


@pytest.fixture
def ctx(repo):
    token = tokens.create_token(repo, name="Frieda", tier=0, created_by="sascha", valid_days=90)[0]
    return ToolContext(repo=repo, sync=_Sync(), settings=SETTINGS, token=token)


def _inv(
    repo, pid, title, *, datum="2026-03-01", method=None, due=None, recipient=None, corr="Firma"
):
    inv_id = repo.upsert_invoice(
        paperless_id=pid, title=title, correspondent=corr, document_date=datum,
        recipient_label=recipient,
    )  # fmt: skip
    if method:
        repo.set_payment_info(inv_id, method, due, "manual")
    return inv_id


def _call(ctx, name, **arguments):
    result = asyncio.run(call_tool(REGISTRY, name, arguments, ctx))
    data = result.structured_content
    return result, data


def test_zu_ueberweisen_und_it_consulting_mit_sortierung(repo, ctx):
    it = "IT-Consulting"
    spaet = _inv(repo, 1, "Spät", method="ueberweisung", due=date(2026, 5, 1), recipient=it)
    frueh = _inv(repo, 2, "Früh", method="unbekannt", due=date(2026, 4, 1), recipient=it)
    ohne = _inv(repo, 3, "OhneFrist", method="ueberweisung", recipient=it)
    privat = _inv(
        repo, 4, "Privat", method="ueberweisung", due=date(2026, 3, 1), recipient="Privat",
        corr="Andere",
    )  # fmt: skip
    bezahlt = _inv(repo, 5, "Bezahlt", method="ueberweisung", due=date(2026, 3, 2), corr="Andere")
    repo.set_paid(bezahlt, True)
    _inv(repo, 6, "Lastschrift", method="lastschrift", due=date(2026, 3, 3))

    result, data = _call(ctx, "list_invoices", to_pay=True)
    assert not result.is_error
    assert [i["id"] for i in data["invoices"]] == [privat, frueh, spaet, ohne]
    erste = data["invoices"][1]
    assert erste["recipient"] == "IT-Consulting"
    assert erste["due_date"] == "2026-04-01"
    assert erste["link"] == f"https://lector.example.org/invoices/{frueh}"
    assert erste["paid"] is False

    result, data = _call(ctx, "list_invoices", to_pay=True, it_consulting=True)
    assert [i["id"] for i in data["invoices"]] == [frueh, spaet, ohne]


def test_zeitraum_export_stand_und_blaettern(repo, ctx):
    a = _inv(repo, 1, "Jan", datum="2026-01-10")
    b = _inv(repo, 2, "Feb", datum="2026-02-10")
    c = _inv(repo, 3, "Mär", datum="2026-03-10")
    repo.update_invoice(c, sevdesk_status=SevdeskStatus.EXPORTED.value)

    _, data = _call(ctx, "list_invoices", date_from="2026-02-01", date_to="2026-03-31")
    assert [i["id"] for i in data["invoices"]] == [c, b]

    _, data = _call(ctx, "list_invoices", export_status="exported")
    assert [i["id"] for i in data["invoices"]] == [c]

    _, data = _call(ctx, "list_invoices", limit=2)
    assert [i["id"] for i in data["invoices"]] == [c, b]
    assert data["truncated"] is True
    _, data = _call(ctx, "list_invoices", limit=2, offset=2)
    assert [i["id"] for i in data["invoices"]] == [a]
    assert data["truncated"] is False


def test_relativer_link_ohne_oeffentliche_adresse(repo, ctx):
    ctx.settings = SimpleNamespace(**{**vars(SETTINGS), "lector_public_url": ""})
    inv = _inv(repo, 1, "A")
    _, data = _call(ctx, "list_invoices")
    assert data["invoices"][0]["link"] == f"/invoices/{inv}"


def test_grenzen_der_eingabe(ctx):
    result, _ = _call(ctx, "list_invoices", limit=201)
    assert result.is_error
    result, _ = _call(ctx, "list_invoices", export_status="gibtsnicht")
    assert result.is_error


def test_detail_ohne_ocr_text(repo, ctx):
    inv = _inv(repo, 7, "Rechnung Sieben", method="ueberweisung", due=date(2026, 4, 1))
    repo.set_giro_data(
        inv, creditor_name="Firma GmbH", iban="DE89370400440532013000", bic=None,
        amount=12.5, currency="EUR", purpose="RE-7", source="manual", giro_status=GiroStatus.READY,
    )  # fmt: skip
    repo.set_payment_info(
        inv, "ueberweisung", date(2026, 4, 1), "text", hint="OCR-GEHEIMTEXT zahlbar binnen 14 Tagen"
    )
    result, data = _call(ctx, "get_invoice", invoice_id=inv)
    assert not result.is_error
    assert data["iban"] == "DE89370400440532013000"
    assert data["purpose"] == "RE-7"
    assert data["amount"] == 12.5
    assert any(e["event_type"] for e in data["events"]) or data["events"] == []
    assert data["link"].endswith(f"/invoices/{inv}")
    assert "candidates" in data
    blob = json.dumps(data) + result.content[0].text
    assert "OCR-GEHEIMTEXT" not in blob
    assert "payment_hint" not in data
    assert "epc_payload" not in data


def test_unbekannte_rechnung_ohne_paperless_aufruf(ctx):
    ctx.sync.list_archive = None  # jeder Zugriff auf Paperless würde scheitern
    result, _ = _call(ctx, "get_invoice", invoice_id=999)
    assert result.is_error
    assert "nicht gefunden" in result.content[0].text
    result, _ = _call(ctx, "get_invoice", invoice_id=0)
    assert result.is_error


def test_lesende_aufrufe_schreiben_nichts_ins_protokoll(repo, ctx):
    inv = _inv(repo, 1, "A", method="ueberweisung")
    repo.create_document(original_filename="scan.pdf", source_path="/scan-in/scan.pdf")
    for name, args in [
        ("get_overview", {}),
        ("list_invoices", {}),
        ("get_invoice", {"invoice_id": inv}),
        ("get_invoice", {"invoice_id": 999}),
        ("list_processing", {}),
        ("search_archive", {"q": "x"}),
    ]:
        _call(ctx, name, **args)
    assert repo.list_agent_calls() == []


def test_uebersicht_zaehlt(repo, ctx):
    _inv(repo, 1, "A", method="ueberweisung")
    paid = _inv(repo, 2, "B", method="ueberweisung")
    repo.set_paid(paid, True)
    _inv(repo, 3, "C", method="lastschrift")
    result, data = _call(ctx, "get_overview")
    assert data["open_invoices"] == 2
    assert data["to_pay"] == 1
    assert data["export_status"]["none"] == 3
    assert data["last_sync"] is None


def test_vorgaenge_maskieren_pfade(repo, ctx):
    doc = repo.create_document(original_filename="scan.pdf", source_path="/scan-in/scan.pdf")
    repo.update_document(doc, error_message="Fehler in /scan-in/scan.pdf")
    _, data = _call(ctx, "list_processing", status="pending")
    assert data["counts"]["pending"] == 1
    d = data["documents"][0]
    assert d["original_filename"] == "scan.pdf"
    assert d["error_message"] == "Fehler in scan.pdf"
    assert d["link"] == f"https://lector.example.org/documents/{doc}"
    assert "source_path" not in d


def test_archivsuche_nur_metadaten(ctx):
    result, data = _call(ctx, "search_archive", q=" Vertrag ", date_from="2026-01-01")
    assert not result.is_error
    assert data["rows"][0]["link"] == "https://lector.example.org/paperless/5"
    assert "content" not in data["rows"][0]
    assert ctx.sync.archive_calls[0]["query"] == "Vertrag"
    assert ctx.sync.archive_calls[0]["created_from"] == "2026-01-01"


def test_liste_und_kennzeichnung(ctx):
    names = {t.name: t for t in list_tools(REGISTRY, ctx.token, ctx.sync).tools}
    lesend = ("get_overview", "list_invoices", "get_invoice", "list_processing", "search_archive")
    assert set(lesend) <= set(names)
    for name in lesend:
        assert names[name].annotations.read_only_hint is True
    assert "Fremdtext" in names["list_invoices"].description
    # Feature aus: Rechnungs- und Archivwerkzeuge verschwinden.
    aus = SimpleNamespace(enabled=False, sevdesk_enabled=False, view_enabled=False)
    sichtbar = {t.name for t in list_tools(REGISTRY, ctx.token, aus).tools}
    assert "list_invoices" not in sichtbar and "search_archive" not in sichtbar
    assert "list_processing" in sichtbar
