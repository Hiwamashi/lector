"""Ändernde MCP-Werkzeuge (Change agenten-mcp-zugang, Aufgaben 3.3 und 3.4)."""

from __future__ import annotations

import datetime

import pytest

import app.mcp.tools_write  # noqa: F401  (registriert die Werkzeuge)
from app.config import Settings
from app.mcp import tokens
from app.mcp.registry import REGISTRY, ToolContext, call_tool, list_tools
from app.models import (
    InvoiceEventType,
    InvoiceVoucherMatch,
    MatchKind,
    SevdeskStatus,
    SevdeskVoucher,
)
from app.paperless import SelectField
from app.paperless_sync import PaperlessSync
from app.repository import Repository
from app.sevdesk import VoucherResult
from app.zahlart import PAYMENT_LABELS

FIELD = SelectField(
    field_id=5,
    label_to_id={"IT-Consulting": "opt-it", "Familie": "opt-fam"},
    id_to_label={"opt-it": "IT-Consulting", "opt-fam": "Familie"},
)
OPTIONS = {
    "ueberweisung": "o-ue",
    "lastschrift": "o-ls",
    "karte_paypal": "o-kp",
    "bezahlt": "o-bz",
    "unbekannt": "o-un",
}
IDS = {
    "doctype": 1, "sevdesk_tag": 3, "tag_sevdesk_done": 4, "cf_sevdesk_id": 7,
    "cf_exported_at": 8, "cf_paid": 9, "tag_paid": 10, "cf_due_date": 21,
}  # fmt: skip


class Fake:
    """Fake für Paperless- und SevDesk-Client; zählt jeden Zugriff."""

    def __init__(self):
        self.calls = 0
        self.field_writes: list[tuple[int, dict]] = []
        self.notes: list[str] = []
        self.tags: list[list[int]] = []
        self.saved: list[dict] = []

    async def __aenter__(self):
        self.calls += 1
        return self

    async def __aexit__(self, *exc):
        return False

    async def set_custom_fields(self, pid, values):
        self.field_writes.append((pid, dict(values)))

    async def add_tags(self, pid, tag_ids):
        self.tags.append(list(tag_ids))

    async def add_note(self, pid, note):
        self.notes.append(note)

    async def get_notes(self, pid):
        return list(self.notes)

    async def download_original(self, pid):
        return (b"%PDF-1.4", "x.pdf")

    async def upload_temp_file(self, *a, **k):
        return "temp.pdf"

    async def save_voucher_from_temp(self, *a, **k):
        self.saved.append(k)
        return VoucherResult(voucher_id="V-1", link="http://sev/x")


@pytest.fixture
def env(tmp_path):
    repo = Repository(tmp_path / "w.db")
    settings = Settings(
        _env_file=None,
        FEATURE_SEVDESK_EXPORT="true",
        SEVDESK_API_TOKEN="t",
        FEATURE_PAPERLESS_SYNC="true",
        PAPERLESS_URL="http://p",
        PAPERLESS_TOKEN="t",
        LECTOR_PUBLIC_URL="https://lector.example",
    )
    sync = PaperlessSync(settings, repo)
    fake = Fake()
    sync._paperless = lambda: fake  # type: ignore[method-assign]
    sync._sevdesk = lambda: fake  # type: ignore[method-assign]
    sync._ids = dict(IDS)
    sync._recipient_field = FIELD
    sync._recipient_field_resolved = True
    sync._payment_field = SelectField(
        field_id=20,
        label_to_id={PAYMENT_LABELS[k]: v for k, v in OPTIONS.items()},
        id_to_label={v: PAYMENT_LABELS[k] for k, v in OPTIONS.items()},
    )
    sync._payment_option_by_key = dict(OPTIONS)

    async def resolve(client):
        return dict(IDS)

    sync._resolve = resolve  # type: ignore[method-assign]
    yield repo, sync, settings, fake
    repo.close()


def _invoice(repo, pid=1):
    return repo.upsert_invoice(paperless_id=pid, title=f"R{pid}", correspondent=None)


def _ctx(repo, sync, settings, tier, name="frieda-finanzen"):
    record, _ = tokens.create_token(repo, name=name, tier=tier, created_by="sascha", valid_days=90)
    return ToolContext(repo=repo, sync=sync, settings=settings, token=record)


def _events(repo, invoice_id, kind):
    return [e for e in repo.list_invoice_events(invoice_id) if e["event_type"] == kind.value]


async def _call(ctx, name, **args):
    return await call_tool(REGISTRY, name, args, ctx)


def _text(res):
    return res.content[0].text


# ---- Sichtbarkeit -----------------------------------------------------------------


def test_stufen_und_features(env):
    repo, sync, settings, _ = env
    def namen(token):
        return {t.name for t in list_tools(REGISTRY, token, sync).tools}

    stufe1 = namen(_ctx(repo, sync, settings, 1, "eins").token)
    stufe2 = namen(_ctx(repo, sync, settings, 2, "zwei").token)
    assert {"set_paid", "set_payment_method", "set_recipient", "queue_sevdesk_export"} <= stufe1
    assert "export_to_sevdesk" not in stufe1
    assert "export_to_sevdesk" in stufe2
    assert REGISTRY.get("export_to_sevdesk").annotations().destructive_hint is True


# ---- set_paid ----------------------------------------------------------------------


async def test_set_paid_markieren_und_aufheben(env):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    ctx = _ctx(repo, sync, settings, 1)

    res = await _call(ctx, "set_paid", invoice_id=inv)
    assert not res.is_error
    assert "https://lector.example/invoices/" in _text(res)
    assert repo.get_invoice(inv).paid is True
    assert fake.field_writes == [(1, {9: True})]
    assert fake.tags == [[10]]
    assert fake.notes == ["Als überwiesen markiert (Lector) (agent:frieda-finanzen)"]
    (ev,) = _events(repo, inv, InvoiceEventType.MARKED_PAID)
    assert ev["message"] == "überwiesen (agent:frieda-finanzen)"

    res = await _call(ctx, "set_paid", invoice_id=inv, paid=False)
    assert not res.is_error and repo.get_invoice(inv).paid is False
    eintrag, eintrag2 = sorted(repo.list_agent_calls(), key=lambda c: c.id)
    assert (eintrag.actor, eintrag.tool, eintrag.outcome, eintrag.target) == (
        "agent:frieda-finanzen", "set_paid", "ok", str(inv),
    )
    assert eintrag2.outcome == "ok"


async def test_set_paid_ohne_actor_bleibt_wie_bisher(env):
    repo, sync, _, fake = env
    inv = _invoice(repo)
    await sync.set_paid(inv, True)
    assert fake.notes == ["Als überwiesen markiert (Lector)"]
    (ev,) = _events(repo, inv, InvoiceEventType.MARKED_PAID)
    assert ev["message"] == "überwiesen"


# ---- set_payment_method -------------------------------------------------------------


async def test_set_payment_method_wirkt_wie_oberflaeche(env):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    ctx = _ctx(repo, sync, settings, 1)

    res = await _call(
        ctx,
        "set_payment_method",
        invoice_id=inv,
        payment_method="lastschrift",
        due_date="2026-12-31",
    )
    assert not res.is_error, _text(res)
    assert "Lastschrift" in _text(res) and "31.12.2026" in _text(res)
    row = repo.get_invoice(inv)
    assert (row.payment_method, row.payment_source, row.due_date) == (
        "lastschrift", "manual", datetime.date(2026, 12, 31),
    )
    assert fake.field_writes == [(1, {20: "o-ls", 21: "2026-12-31"})]
    (eintrag,) = repo.list_agent_calls()
    assert (eintrag.tool, eintrag.outcome) == ("set_payment_method", "ok")


async def test_set_payment_method_nur_faelligkeit_behaelt_zahlart(env):
    repo, sync, settings, _ = env
    inv = _invoice(repo)
    repo.set_payment_info(inv, "ueberweisung", None, "text")
    ctx = _ctx(repo, sync, settings, 1)
    res = await _call(ctx, "set_payment_method", invoice_id=inv, due_date="2026-11-05")
    assert not res.is_error
    row = repo.get_invoice(inv)
    assert (row.payment_method, row.due_date) == ("ueberweisung", datetime.date(2026, 11, 5))


async def test_set_payment_method_ohne_zahlart_abgelehnt(env):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    res = await _call(_ctx(repo, sync, settings, 1), "set_payment_method", invoice_id=inv)
    assert res.is_error and "Zahlart" in _text(res)
    assert fake.field_writes == []
    assert [c.outcome for c in repo.list_agent_calls()] == ["abgelehnt"]


async def test_set_payment_method_ohne_angaben_ruft_sync_nicht_auf(env, monkeypatch):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    aufrufe = []

    async def _spy(*args, **kwargs):
        aufrufe.append(args)
        return True

    monkeypatch.setattr(sync, "set_payment_method", _spy)
    res = await _call(_ctx(repo, sync, settings, 1), "set_payment_method", invoice_id=inv)
    assert res.is_error and "Bitte Zahlart oder Fälligkeit angeben" in _text(res)
    assert aufrufe == [] and fake.field_writes == []


async def test_set_payment_method_ungueltige_zahlart(env):
    repo, sync, settings, _ = env
    inv = _invoice(repo)
    res = await _call(
        _ctx(repo, sync, settings, 1), "set_payment_method", invoice_id=inv, payment_method="bar"
    )
    assert res.is_error and "Ungültige Eingabe" in _text(res)


# ---- set_recipient ------------------------------------------------------------------


async def test_set_recipient_setzen_und_entfernen(env):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    ctx = _ctx(repo, sync, settings, 1)

    res = await _call(ctx, "set_recipient", invoice_id=inv, recipient="IT-Consulting")
    assert not res.is_error and "IT-Consulting" in _text(res)
    assert fake.field_writes == [(1, {5: "opt-it"})]

    res = await _call(ctx, "set_recipient", invoice_id=inv)
    assert not res.is_error and "entfernt" in _text(res)
    assert fake.field_writes[-1] == (1, {5: None})


async def test_set_recipient_unbekannte_auswahl_abgelehnt_und_protokolliert(env):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    ctx = _ctx(repo, sync, settings, 1)
    res = await _call(ctx, "set_recipient", invoice_id=inv, recipient="Gibts nicht")
    assert res.is_error and "nicht als Auswahl" in _text(res)
    assert fake.field_writes == []
    (eintrag,) = repo.list_agent_calls()
    assert (eintrag.outcome, eintrag.target) == ("abgelehnt", str(inv))


# ---- queue_sevdesk_export -----------------------------------------------------------


async def test_vormerken_exportiert_nicht(env):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    res = await _call(_ctx(repo, sync, settings, 1), "queue_sevdesk_export", invoice_id=inv)
    assert not res.is_error and "vorgemerkt" in _text(res)
    assert repo.get_invoice(inv).sevdesk_status == SevdeskStatus.QUEUED
    assert fake.saved == [] and fake.calls == 0
    (ev,) = _events(repo, inv, InvoiceEventType.SEVDESK_QUEUED)
    assert "agent:frieda-finanzen" in ev["message"]
    (eintrag,) = repo.list_agent_calls()
    assert (eintrag.tool, eintrag.outcome) == ("queue_sevdesk_export", "ok")


async def test_vormerken_mit_moeglicher_dublette_wird_review_mit_grund(env):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    repo.replace_vouchers([SevdeskVoucher(voucher_id="V9", sum_gross=5.0)])
    repo.replace_auto_matches(
        [InvoiceVoucherMatch(invoice_id=inv, voucher_id="V9", kind=MatchKind.SIMILAR, score=0.8)]
    )
    res = await _call(_ctx(repo, sync, settings, 1), "queue_sevdesk_export", invoice_id=inv)
    assert not res.is_error
    assert "V9" in _text(res) and "Mensch" in _text(res)
    row = repo.get_invoice(inv)
    assert row.sevdesk_status == SevdeskStatus.REVIEW and "V9" in row.review_reason
    assert fake.saved == []
    (ev,) = _events(repo, inv, InvoiceEventType.SEVDESK_REVIEW)
    assert "agent:frieda-finanzen" in ev["message"]


async def test_vormerken_harte_sperre_abgelehnt(env):
    repo, sync, settings, _ = env
    inv = _invoice(repo)
    repo.set_sevdesk_status(inv, SevdeskStatus.NONE, voucher_id="V1")
    res = await _call(_ctx(repo, sync, settings, 1), "queue_sevdesk_export", invoice_id=inv)
    assert res.is_error and "Mensch" in _text(res)
    assert repo.get_invoice(inv).sevdesk_status == SevdeskStatus.NONE
    assert [c.outcome for c in repo.list_agent_calls()] == ["abgelehnt"]


# ---- export_to_sevdesk --------------------------------------------------------------


async def test_export_ohne_gruende(env):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    ctx = _ctx(repo, sync, settings, 2)
    res = await _call(ctx, "export_to_sevdesk", invoice_id=inv)
    assert not res.is_error, _text(res)
    assert "V-1" in _text(res) and "https://lector.example/invoices/" in _text(res)
    assert repo.get_invoice(inv).sevdesk_status == SevdeskStatus.EXPORTED
    assert len(fake.saved) == 1
    (ev,) = _events(repo, inv, InvoiceEventType.SEVDESK_EXPORTED)
    assert ev["message"] == "Beleg V-1 (agent:frieda-finanzen)"
    (eintrag,) = repo.list_agent_calls()
    assert (eintrag.tool, eintrag.outcome, eintrag.actor) == (
        "export_to_sevdesk", "ok", "agent:frieda-finanzen",
    )


async def test_export_abbruch_bei_moeglicher_dublette(env):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    repo.replace_vouchers([SevdeskVoucher(voucher_id="V9", sum_gross=5.0)])
    repo.replace_auto_matches(
        [InvoiceVoucherMatch(invoice_id=inv, voucher_id="V9", kind=MatchKind.SIMILAR, score=0.8)]
    )
    res = await _call(_ctx(repo, sync, settings, 2), "export_to_sevdesk", invoice_id=inv)
    assert res.is_error
    assert "V9" in _text(res) and "Mensch" in _text(res)
    assert fake.saved == [] and fake.calls == 0
    assert repo.get_invoice(inv).sevdesk_status != SevdeskStatus.EXPORTED
    (eintrag,) = repo.list_agent_calls()
    assert (eintrag.tool, eintrag.outcome) == ("export_to_sevdesk", "abgelehnt")


async def test_export_ueber_stufe_1_abgelehnt_und_protokolliert(env):
    repo, sync, settings, fake = env
    inv = _invoice(repo)
    res = await _call(_ctx(repo, sync, settings, 1), "export_to_sevdesk", invoice_id=inv)
    assert res.is_error and "Stufe 2" in _text(res)
    assert fake.saved == []
    assert [c.outcome for c in repo.list_agent_calls()] == ["abgelehnt"]


# ---- unbekannte Rechnung ------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "tier", "extra"),
    [
        ("set_paid", 1, {}),
        ("set_payment_method", 1, {"payment_method": "lastschrift"}),
        ("set_recipient", 1, {"recipient": "IT-Consulting"}),
        ("queue_sevdesk_export", 1, {}),
        ("export_to_sevdesk", 2, {}),
    ],
)
async def test_unbekannte_rechnung_ohne_externen_aufruf(env, tool, tier, extra):
    repo, sync, settings, fake = env
    res = await _call(_ctx(repo, sync, settings, tier), tool, invoice_id=4711, **extra)
    assert res.is_error and "nicht gefunden" in _text(res)
    assert fake.calls == 0 and fake.field_writes == [] and fake.saved == []
    (eintrag,) = repo.list_agent_calls()
    assert (eintrag.tool, eintrag.outcome, eintrag.target) == (tool, "abgelehnt", "4711")
