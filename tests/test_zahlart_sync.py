"""Tests für Zahlart und Fälligkeit im Paperless-Sync (Change zahlart-erkennen, 2.1 bis 3.3)."""

from __future__ import annotations

import datetime
import sqlite3
from contextlib import asynccontextmanager

import httpx
import pytest

from app import paperless_sync
from app.config import Settings
from app.db import init_db
from app.paperless import CF_TYPE_SELECT, PaperlessClient, PaperlessDocument, SelectField
from app.paperless_sync import PaperlessSync
from app.repository import Repository
from app.zahlart import PAYMENT_LABELS, PaymentMethodResult

OPT = {
    "ueberweisung": "o-ue",
    "lastschrift": "o-ls",
    "karte_paypal": "o-kp",
    "bezahlt": "o-bz",
    "unbekannt": "o-un",
}
PAY_FIELD = 20
DUE_FIELD = 21


def _settings(**extra) -> Settings:
    values = {
        "FEATURE_PAPERLESS_SYNC": "true",
        "PAPERLESS_URL": "http://x",
        "PAPERLESS_TOKEN": "t",
        **extra,
    }
    return Settings(_env_file=None, **values)


def _select_field() -> SelectField:
    return SelectField(
        field_id=PAY_FIELD,
        label_to_id={PAYMENT_LABELS[k]: v for k, v in OPT.items()},
        id_to_label={v: PAYMENT_LABELS[k] for k, v in OPT.items()},
    )


def _doc(doc_id: int, content: str = "", fields: list[dict] | None = None) -> PaperlessDocument:
    return PaperlessDocument(
        id=doc_id, title=f"R{doc_id}", content=content, correspondent_id=None,
        document_type_id=1, tag_ids=[], custom_fields=list(fields or []),
        original_file_name=None, created="2026-12-01T00:00:00Z",
    )


class FakePaperless:
    """In-Memory-Paperless: Dokumente mit Custom Fields, Schreibzugriffe werden mitgezählt."""

    def __init__(self, docs, *, select_field: SelectField | None = None):
        self.docs = {d.id: d for d in docs}
        self.select_field = select_field if select_field is not None else _select_field()
        self.writes: list[tuple[int, dict]] = []
        self.ensure_calls: list[tuple[str, list[str], bool]] = []

    async def resolve_document_type_id(self, name):
        return 1

    async def list_tags(self):
        return []

    async def ensure_tag(self, name):
        return 99

    async def ensure_custom_field(self, name, data_type):
        return DUE_FIELD

    async def list_custom_fields(self):
        return []

    async def ensure_select_field(self, name, labels, *, create):
        self.ensure_calls.append((name, labels, create))
        return self.select_field

    async def resolve_select_field(self, name):
        return None

    async def correspondent_map(self):
        return {}

    async def list_documents(self, *, document_type_id=None, tag_ids=None):
        if tag_ids:
            return []
        return list(self.docs.values())

    @staticmethod
    def select_value(doc, field_id):
        return PaperlessClient.select_value(doc, field_id)

    async def get_document(self, doc_id):
        return self.docs[doc_id]

    async def set_custom_fields(self, doc_id, values):
        self.writes.append((doc_id, dict(values)))
        doc = self.docs[doc_id]
        current = {int(cf["field"]): cf.get("value") for cf in doc.custom_fields}
        current.update(values)
        doc.custom_fields = [{"field": f, "value": v} for f, v in current.items()]


def _fake_detect(monkeypatch, mapping: dict[str, PaymentMethodResult]):
    """Ersetzt detect durch eine Zuordnung Text -> Ergebnis und zählt die Aufrufe."""
    calls: list[str] = []

    def fake(text, *, einvoice_xml=None, document_date=None):
        calls.append(text)
        return mapping[text]

    monkeypatch.setattr(paperless_sync, "detect", fake)
    return calls


def _res(method, due=None, source="text", hint="Satz"):
    return PaymentMethodResult(method=method, due_date=due, source=source, hint=hint)


async def _noop(*_a, **_k):
    return None


def _setup(tmp_path, monkeypatch, docs, *, select_field=None, **settings):
    tokens: list[str] = []
    repo = Repository(tmp_path / "z.db", notifier=tokens.append)
    sync = PaperlessSync(_settings(**settings), repo)
    client = FakePaperless(docs, select_field=select_field)

    @asynccontextmanager
    async def fake_paperless():
        yield client

    monkeypatch.setattr(sync, "_paperless", fake_paperless)
    monkeypatch.setattr(sync, "_extract_and_store", _noop)
    return sync, repo, client, tokens


# ---- 2.1 Migration und Repository -------------------------------------------


def test_migration_ergaenzt_spalten_in_bestehender_db(tmp_path):
    conn = sqlite3.connect(tmp_path / "alt.db")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE paperless_invoices (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "paperless_id INTEGER NOT NULL UNIQUE, title TEXT, sevdesk_status TEXT)"
    )
    conn.execute("INSERT INTO paperless_invoices (paperless_id, title) VALUES (1, 'alt')")
    conn.commit()

    init_db(conn)

    cols = {r["name"] for r in conn.execute("PRAGMA table_info(paperless_invoices)")}
    assert {
        "payment_method", "payment_source", "payment_hint", "due_date", "payment_detector_version",
    } <= cols
    row = conn.execute(
        "SELECT payment_method, due_date, payment_detector_version FROM paperless_invoices"
    ).fetchone()
    assert row["payment_method"] is None and row["due_date"] is None
    assert row["payment_detector_version"] is None


def test_datenreparatur_paperless_zu_text_genau_einmal(tmp_path):
    path = tmp_path / "rep.db"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    init_db(conn)
    conn.execute("PRAGMA user_version = 0")  # Stand vor der Reparatur
    conn.execute(
        "INSERT INTO paperless_invoices (paperless_id, payment_method, payment_source, "
        "payment_detector_version) VALUES (1, 'ueberweisung', 'paperless', 1), "
        "(2, 'bezahlt', 'manual', NULL), (3, 'lastschrift', 'einvoice', 2)"
    )
    conn.commit()

    init_db(conn)
    rows = {
        r["paperless_id"]: (r["payment_source"], r["payment_detector_version"])
        for r in conn.execute("SELECT * FROM paperless_invoices")
    }
    assert rows == {1: ("text", None), 2: ("manual", None), 3: ("einvoice", 2)}

    # Ein danach in Paperless von Hand gesetzter Wert bleibt beim nächsten Start stehen.
    conn.execute(
        "UPDATE paperless_invoices SET payment_source = 'paperless' WHERE paperless_id = 1"
    )
    conn.commit()
    init_db(conn)
    src = conn.execute("SELECT payment_source FROM paperless_invoices WHERE paperless_id = 1")
    assert src.fetchone()[0] == "paperless"


def test_repository_zahlart_lesen_schreiben(tmp_path):
    repo = Repository(tmp_path / "r.db")
    inv_id = repo.upsert_invoice(paperless_id=1, title="R", correspondent=None)
    inv = repo.get_invoice(inv_id)
    assert inv.payment_method is None and inv.due_date is None

    repo.set_payment_info(inv_id, "lastschrift", datetime.date(2026, 12, 31), "text", "Satz")
    inv = repo.get_invoice(inv_id)
    assert (inv.payment_method, inv.payment_source, inv.payment_hint) == (
        "lastschrift", "text", "Satz",
    )
    assert inv.due_date == datetime.date(2026, 12, 31)

    # Ohne hint bleibt der Hinweis stehen.
    repo.set_payment_info(inv_id, "ueberweisung", None, "manual")
    inv = repo.get_invoice(inv_id)
    assert (inv.payment_method, inv.payment_source, inv.payment_hint) == (
        "ueberweisung", "manual", "Satz",
    )
    assert inv.due_date is None


def test_invoices_without_payment_method_begrenzt_und_filtert(tmp_path):
    repo = Repository(tmp_path / "r.db")
    ids = [repo.upsert_invoice(paperless_id=i, title="R", correspondent=None) for i in range(1, 8)]
    repo.set_payment_info(ids[0], "bezahlt", None, "text")

    offen = repo.invoices_without_payment_method(3)
    assert [i.paperless_id for i in offen] == [2, 3, 4]
    nur = repo.invoices_without_payment_method(10, paperless_ids={5, 6, 1})
    assert [i.paperless_id for i in nur] == [5, 6]
    assert repo.invoices_without_payment_method(0) == []


# ---- 2.3 Feld-Auflösung im Client ---------------------------------------------


def _client_with(handler) -> PaperlessClient:
    client = PaperlessClient("http://paperless.test", "t")
    client._client = httpx.AsyncClient(
        base_url="http://paperless.test", transport=httpx.MockTransport(handler)
    )
    return client


def _handler(fields: list[dict], seen: list[tuple[str, str, dict | None]]):
    import json

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.method == "GET":
            return httpx.Response(200, json={"results": fields, "next": None})
        if request.method == "POST":
            created = {
                "id": 50,
                "name": body["name"],
                "data_type": body["data_type"],
                "extra_data": {
                    "select_options": [
                        {"id": f"n{i}", "label": o["label"]}
                        for i, o in enumerate(body["extra_data"]["select_options"])
                    ]
                },
            }
            return httpx.Response(201, json=created)
        field = fields[0]
        opts = []
        for i, o in enumerate(body["extra_data"]["select_options"]):
            opts.append({"id": o.get("id", f"new{i}"), "label": o["label"]})
        return httpx.Response(200, json={**field, "extra_data": {"select_options": opts}})

    return handle


LABELS = list(PAYMENT_LABELS.values())


async def test_ensure_select_field_legt_feld_mit_optionen_an():
    seen: list = []
    client = _client_with(_handler([], seen))
    field = await client.ensure_select_field("Zahlart", LABELS, create=True)
    assert field is not None and field.field_id == 50
    assert set(field.label_to_id) == set(LABELS)
    post = [s for s in seen if s[0] == "POST"][0]
    assert post[2]["data_type"] == CF_TYPE_SELECT


async def test_ensure_select_field_ergaenzt_nur_fehlende_optionen_ohne_ids_zu_aendern():
    seen: list = []
    existing = {
        "id": 20, "name": "zahlart", "data_type": "select",
        "extra_data": {"select_options": [{"id": "a1", "label": "ÜBERWEISUNG"}]},
    }
    client = _client_with(_handler([existing], seen))
    field = await client.ensure_select_field("Zahlart", LABELS, create=True)
    patch = [s for s in seen if s[0] == "PATCH"][0]
    assert patch[1] == "/api/custom_fields/20/"
    sent = patch[2]["extra_data"]["select_options"]
    assert sent[0] == {"id": "a1", "label": "ÜBERWEISUNG"}
    assert [o["label"] for o in sent[1:]] == [x for x in LABELS if x != "Überweisung"]
    assert all("id" not in o for o in sent[1:])
    assert field.label_to_id["ÜBERWEISUNG"] == "a1"


async def test_ensure_select_field_ohne_create_schreibt_nichts():
    seen: list = []
    client = _client_with(_handler([], seen))
    assert await client.ensure_select_field("Zahlart", LABELS, create=False) is None
    existing = {
        "id": 20, "name": "Zahlart", "data_type": "select",
        "extra_data": {"select_options": [{"id": "a1", "label": "Überweisung"}]},
    }
    seen.clear()
    client = _client_with(_handler([existing], seen))
    field = await client.ensure_select_field("Zahlart", LABELS, create=False)
    assert field is not None and list(field.label_to_id) == ["Überweisung"]
    assert [s[0] for s in seen] == ["GET"]


# ---- 2.3 Auflösung im Sync ---------------------------------------------------


async def test_resolve_uebergibt_optionen_und_auto_anlage(tmp_path, monkeypatch):
    sync, _, client, _ = _setup(tmp_path, monkeypatch, [], PAPERLESS_AUTO_CREATE_FIELDS="false")
    async with sync._paperless() as c:
        ids = await sync._resolve(c)
    assert client.ensure_calls == [("Zahlart", LABELS, False)]
    assert ids["cf_payment_method"] == PAY_FIELD
    assert sync._payment_option_by_key == OPT


async def test_ohne_feld_warnung_nichts_geschrieben_aber_lokal_gespeichert(
    tmp_path, monkeypatch, caplog
):
    class NoField(FakePaperless):
        async def ensure_select_field(self, name, labels, *, create):
            return None

    sync, repo, _, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    client = NoField([_doc(1, "txt")])

    @asynccontextmanager
    async def fake_paperless():
        yield client

    monkeypatch.setattr(sync, "_paperless", fake_paperless)
    _fake_detect(monkeypatch, {"txt": _res("lastschrift")})
    await sync.sync_once()

    assert client.writes == []
    inv = repo.get_invoice_by_paperless(1)
    assert (inv.payment_method, inv.payment_source) == ("lastschrift", "text")


# ---- 3.1 Erkennung, Spiegeln, Vorrang ----------------------------------------


async def test_neue_rechnung_wird_erkannt_und_nach_paperless_geschrieben(tmp_path, monkeypatch):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    _fake_detect(
        monkeypatch, {"txt": _res("lastschrift", datetime.date(2026, 12, 20), hint="Einzug")}
    )

    await sync.sync_once()

    assert client.writes == [(1, {PAY_FIELD: "o-ls", DUE_FIELD: "2026-12-20"})]
    inv = repo.get_invoice_by_paperless(1)
    assert (inv.payment_method, inv.payment_source, inv.payment_hint) == (
        "lastschrift", "text", "Einzug",
    )
    assert inv.due_date == datetime.date(2026, 12, 20)


async def test_wert_in_paperless_gesetzt_wird_uebernommen_ohne_erkennung(tmp_path, monkeypatch):
    doc = _doc(1, "txt", [{"field": PAY_FIELD, "value": "o-kp"},
                          {"field": DUE_FIELD, "value": "2026-12-24"}])
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [doc])
    calls = _fake_detect(monkeypatch, {})

    await sync.sync_once()

    assert calls == [] and client.writes == []
    inv = repo.get_invoice_by_paperless(1)
    assert (inv.payment_method, inv.payment_source) == ("karte_paypal", "paperless")
    assert inv.due_date == datetime.date(2026, 12, 24)


async def test_unbekannte_option_bleibt_unveraendert_mit_warnung(tmp_path, monkeypatch, caplog):
    doc = _doc(1, "txt", [{"field": PAY_FIELD, "value": "o-fremd"}])
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [doc])
    calls = _fake_detect(monkeypatch, {})

    with caplog.at_level("WARNING", logger="lector.paperless_sync"):
        await sync.sync_once()
        await sync.sync_once()

    assert calls == [] and client.writes == []
    assert repo.get_invoice_by_paperless(1).payment_method is None
    assert "nicht auflösbar" in caplog.text


async def test_manuelle_zahlart_bleibt_bei_gleichem_paperless_wert(tmp_path, monkeypatch):
    doc = _doc(1, "txt")
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [doc])
    _fake_detect(monkeypatch, {"txt": _res("ueberweisung", hint="alt")})
    await sync.sync_once()

    assert await sync.set_payment_method(repo.get_invoice_by_paperless(1).id, "lastschrift", None)
    await sync.sync_once()  # Paperless und lokal stimmen überein

    inv = repo.get_invoice_by_paperless(1)
    assert (inv.payment_method, inv.payment_source, inv.payment_hint) == (
        "lastschrift", "manual", "alt",
    )


async def test_erkennung_ueberschreibt_manuelle_zahlart_nie(tmp_path, monkeypatch):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    calls = _fake_detect(monkeypatch, {"txt": _res("ueberweisung")})
    inv_id = repo.upsert_invoice(paperless_id=1, title="R1", correspondent=None)
    repo.set_payment_info(inv_id, "bezahlt", None, "manual")

    await sync.sync_once()

    assert calls == []
    assert repo.get_invoice(inv_id).payment_method == "bezahlt"


async def test_set_payment_method_schreibt_nach_paperless_und_validiert(tmp_path, monkeypatch):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    inv_id = repo.upsert_invoice(paperless_id=1, title="R1", correspondent=None)

    with pytest.raises(ValueError):
        await sync.set_payment_method(inv_id, "bar", None)
    assert await sync.set_payment_method(999, "bezahlt", None) is False

    assert await sync.set_payment_method(inv_id, "lastschrift", datetime.date(2026, 12, 30))
    assert client.writes == [(1, {PAY_FIELD: "o-ls", DUE_FIELD: "2026-12-30"})]
    inv = repo.get_invoice(inv_id)
    assert (inv.payment_method, inv.payment_source) == ("lastschrift", "manual")
    assert inv.due_date == datetime.date(2026, 12, 30)


async def test_set_payment_method_bei_paperless_fehler_lokal_unveraendert(tmp_path, monkeypatch):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    inv_id = repo.upsert_invoice(paperless_id=1, title="R1", correspondent=None)

    async def boom(doc_id, values):
        raise RuntimeError("500")

    monkeypatch.setattr(client, "set_custom_fields", boom)
    with pytest.raises(RuntimeError):
        await sync.set_payment_method(inv_id, "bezahlt", None)
    assert repo.get_invoice(inv_id).payment_method is None


# ---- 3.2 Änderungserkennung --------------------------------------------------


async def test_zahlart_in_paperless_geaendert_gibt_genau_ein_signal(tmp_path, monkeypatch):
    docs = [_doc(1, "a"), _doc(2, "b")]
    sync, repo, client, tokens = _setup(tmp_path, monkeypatch, docs)
    _fake_detect(monkeypatch, {"a": _res("ueberweisung"), "b": _res("ueberweisung")})
    await sync.sync_once()

    # Nichts geändert: keine Signale.
    tokens.clear()
    await sync.sync_once()
    assert [t for t in tokens if t.startswith("inv:")] == []

    # Zahlart an Dokument 1 in Paperless geändert.
    client.docs[1].custom_fields = [
        {"field": PAY_FIELD, "value": "o-ls"}, {"field": DUE_FIELD, "value": None},
    ]
    tokens.clear()
    await sync.sync_once()
    inv1 = repo.get_invoice_by_paperless(1)
    assert [t for t in tokens if t.startswith("inv:")] == [f"inv:{inv1.id}"]
    assert (inv1.payment_method, inv1.payment_source) == ("lastschrift", "paperless")
    assert inv1.payment_hint is None


async def test_faelligkeit_in_paperless_geaendert_gibt_signal(tmp_path, monkeypatch):
    sync, repo, client, tokens = _setup(tmp_path, monkeypatch, [_doc(1, "a")])
    _fake_detect(monkeypatch, {"a": _res("ueberweisung", datetime.date(2026, 12, 20))})
    await sync.sync_once()
    client.docs[1].custom_fields = [
        {"field": PAY_FIELD, "value": "o-ue"}, {"field": DUE_FIELD, "value": "2027-01-15"},
    ]
    tokens.clear()
    await sync.sync_once()
    assert len([t for t in tokens if t.startswith("inv:")]) == 1
    assert repo.get_invoice_by_paperless(1).due_date == datetime.date(2027, 1, 15)


# ---- 3.3 Nachlauf ------------------------------------------------------------


async def test_nachlauf_arbeitet_120_offene_in_drei_laeufen_ab(tmp_path, monkeypatch):
    docs = [_doc(i, f"t{i}") for i in range(1, 121)]
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, docs)
    repo_ids = {
        d.id: repo.upsert_invoice(paperless_id=d.id, title=d.title, correspondent=None)
        for d in docs
    }
    assert len(repo_ids) == 120
    _fake_detect(monkeypatch, {f"t{i}": _res("ueberweisung") for i in range(1, 121)})

    def offen():
        return len(repo.invoices_without_payment_method(1000))

    await sync.sync_once()
    assert offen() == 70
    await sync.sync_once()
    assert offen() == 20
    await sync.sync_once()
    assert offen() == 0
    assert len(client.writes) == 120


async def test_nachlauf_portion_aus_einstellung(tmp_path, monkeypatch):
    docs = [_doc(i, "t") for i in range(1, 6)]
    sync, repo, _, _ = _setup(tmp_path, monkeypatch, docs, PAYMENT_BACKFILL_BATCH="2")
    for d in docs:
        repo.upsert_invoice(paperless_id=d.id, title=d.title, correspondent=None)
    _fake_detect(monkeypatch, {"t": _res("unbekannt", hint=None)})

    await sync.sync_once()

    assert len(repo.invoices_without_payment_method(100)) == 3


async def test_nachlauf_ignoriert_in_paperless_geloeschte_rechnungen(tmp_path, monkeypatch):
    sync, repo, _, _ = _setup(
        tmp_path, monkeypatch, [_doc(2, "t")], PAYMENT_BACKFILL_BATCH="1"
    )
    repo.upsert_invoice(paperless_id=1, title="weg", correspondent=None)
    repo.upsert_invoice(paperless_id=2, title="da", correspondent=None)
    _fake_detect(monkeypatch, {"t": _res("ueberweisung")})

    await sync.sync_once()

    assert repo.get_invoice_by_paperless(2).payment_method == "ueberweisung"
    assert repo.get_invoice_by_paperless(1).payment_method is None


# ---- Nachbesserungen aus dem Review --------------------------------------------


async def test_aufloesefehler_wird_im_naechsten_lauf_wiederholt_ohne_lokale_erkennung(
    tmp_path, monkeypatch
):
    class Flaky(FakePaperless):
        fail = True

        async def ensure_select_field(self, name, labels, *, create):
            if self.fail:
                raise RuntimeError("500")
            return await super().ensure_select_field(name, labels, create=create)

    sync, repo, _, _ = _setup(tmp_path, monkeypatch, [])
    client = Flaky([_doc(1, "txt")])

    @asynccontextmanager
    async def fake_paperless():
        yield client

    monkeypatch.setattr(sync, "_paperless", fake_paperless)
    _fake_detect(monkeypatch, {"txt": _res("lastschrift")})

    await sync.sync_once()
    assert repo.get_invoice_by_paperless(1).payment_method is None
    assert sync._ids is None  # nicht dauerhaft gecacht

    client.fail = False
    await sync.sync_once()
    assert client.writes == [(1, {PAY_FIELD: "o-ls"})]
    assert repo.get_invoice_by_paperless(1).payment_method == "lastschrift"


async def test_feld_spaeter_angelegt_werte_werden_nachgetragen(tmp_path, monkeypatch):
    class Late(FakePaperless):
        present = False

        async def ensure_select_field(self, name, labels, *, create):
            return self.select_field if self.present else None

    sync, repo, _, _ = _setup(tmp_path, monkeypatch, [])
    client = Late([_doc(1, "txt")])

    @asynccontextmanager
    async def fake_paperless():
        yield client

    monkeypatch.setattr(sync, "_paperless", fake_paperless)
    _fake_detect(monkeypatch, {"txt": _res("lastschrift", datetime.date(2026, 12, 20))})

    await sync.sync_once()
    assert client.writes == []
    assert repo.get_invoice_by_paperless(1).payment_method == "lastschrift"

    client.present = True
    await sync.sync_once()
    assert client.writes == [(1, {PAY_FIELD: "o-ls", DUE_FIELD: "2026-12-20"})]
    inv = repo.get_invoice_by_paperless(1)
    assert (inv.payment_method, inv.payment_source) == ("lastschrift", "text")

    await sync.sync_once()  # Paperless gefüllt: kein weiterer Schreibzugriff
    assert len(client.writes) == 1


async def test_set_payment_method_fehlende_option_oder_feld_ist_fehler(tmp_path, monkeypatch):
    partial = SelectField(
        field_id=PAY_FIELD, label_to_id={"Überweisung": "o-ue"}, id_to_label={"o-ue": "Überweisung"}
    )
    sync, repo, client, _ = _setup(
        tmp_path, monkeypatch, [_doc(1)], select_field=partial, PAPERLESS_AUTO_CREATE_FIELDS="false"
    )
    inv_id = repo.upsert_invoice(paperless_id=1, title="R1", correspondent=None)

    with pytest.raises(ValueError, match="Option ‚Lastschrift‘ fehlt im Paperless-Feld ‚Zahlart‘"):
        await sync.set_payment_method(inv_id, "lastschrift", None)
    assert repo.get_invoice(inv_id).payment_method is None

    async def kein_feld(name, labels, *, create):
        return None

    monkeypatch.setattr(client, "ensure_select_field", kein_feld)
    sync._ids = None
    with pytest.raises(ValueError, match="nicht auflösbar"):
        await sync.set_payment_method(inv_id, "ueberweisung", None)
    assert client.writes == [] and repo.get_invoice(inv_id).payment_method is None


async def test_nachlauf_blockiert_nicht_durch_dauerhaft_scheiternde_rechnung(
    tmp_path, monkeypatch
):
    docs = [_doc(1, "kaputt"), _doc(2, "ok")]
    sync, repo, _, _ = _setup(tmp_path, monkeypatch, docs, PAYMENT_BACKFILL_BATCH="1")
    for d in docs:
        repo.upsert_invoice(paperless_id=d.id, title=d.title, correspondent=None)

    def fake(text, *, einvoice_xml=None, document_date=None):
        if text == "kaputt":
            raise RuntimeError("Parser")
        return _res("ueberweisung")

    monkeypatch.setattr(paperless_sync, "detect", fake)

    await sync.sync_once()  # Rechnung 1 scheitert
    assert repo.get_invoice_by_paperless(2).payment_method is None
    await sync.sync_once()  # Rechnung 2 kommt vor der gescheiterten dran
    assert repo.get_invoice_by_paperless(2).payment_method == "ueberweisung"
    assert repo.get_invoice_by_paperless(1).payment_method is None


async def test_einvoice_download_wird_je_rechnung_nur_einmal_versucht(tmp_path, monkeypatch):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "t")])
    inv_id = repo.upsert_invoice(paperless_id=1, title="R1", correspondent=None)
    repo.update_invoice(inv_id, source="einvoice")
    downloads: list[int] = []

    async def download(doc_id):
        downloads.append(doc_id)
        raise RuntimeError("404")

    client.download_original = download
    monkeypatch.setattr(
        paperless_sync, "detect", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
    )
    await sync.sync_once()
    await sync.sync_once()
    assert downloads == [1]


async def test_rueckschrieb_prueft_frisch_und_uebernimmt_neuen_paperless_wert(
    tmp_path, monkeypatch
):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    _fake_detect(monkeypatch, {"txt": _res("lastschrift")})
    original = client.get_document

    async def get_document(doc_id):
        # Zwischen Listenabruf und Rückschrieb setzt jemand die Zahlart in Paperless.
        client.docs[doc_id].custom_fields = [
            {"field": PAY_FIELD, "value": "o-kp"}, {"field": DUE_FIELD, "value": "2026-12-28"},
        ]
        return await original(doc_id)

    monkeypatch.setattr(client, "get_document", get_document)
    await sync.sync_once()

    assert client.writes == []
    inv = repo.get_invoice_by_paperless(1)
    assert (inv.payment_method, inv.payment_source) == ("karte_paypal", "paperless")
    assert inv.due_date == datetime.date(2026, 12, 28)


async def test_leeres_faellig_am_in_paperless_leert_lokale_faelligkeit(tmp_path, monkeypatch):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "a")])
    _fake_detect(monkeypatch, {"a": _res("ueberweisung", datetime.date(2026, 12, 20))})
    await sync.sync_once()
    assert repo.get_invoice_by_paperless(1).due_date == datetime.date(2026, 12, 20)

    client.docs[1].custom_fields = [
        {"field": PAY_FIELD, "value": "o-ue"}, {"field": DUE_FIELD, "value": None},
    ]
    await sync.sync_once()

    inv = repo.get_invoice_by_paperless(1)
    assert inv.due_date is None and inv.payment_method == "ueberweisung"


# ---- Neubewertung nach Regel-Update ---------------------------------------------


def _seed_eigener_wert(repo, client, doc_id, method, due=None, source="text", version=None):
    """Rechnung mit von Lector erkanntem Wert, lokal und in Paperless (Regelstand version)."""
    inv_id = repo.upsert_invoice(paperless_id=doc_id, title=f"R{doc_id}", correspondent=None)
    repo.set_payment_info(inv_id, method, due, source, "alt", detector_version=version)
    fields = [{"field": PAY_FIELD, "value": OPT[method]}]
    if due:
        fields.append({"field": DUE_FIELD, "value": due.isoformat()})
    client.docs[doc_id].custom_fields = fields
    return inv_id


async def test_neubewertung_ersetzt_eigenen_wert_in_paperless_und_lokal(tmp_path, monkeypatch):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    inv_id = _seed_eigener_wert(repo, client, 1, "ueberweisung", datetime.date(2026, 12, 20))
    _fake_detect(monkeypatch, {"txt": _res("lastschrift", None, hint="Einzug")})

    await sync.sync_once()

    assert client.writes == [(1, {PAY_FIELD: "o-ls", DUE_FIELD: None})]
    inv = repo.get_invoice(inv_id)
    assert (inv.payment_method, inv.payment_source, inv.payment_hint) == (
        "lastschrift", "text", "Einzug",
    )
    assert inv.due_date is None and inv.payment_detector_version == paperless_sync.DETECTOR_VERSION
    # Der nächste Lauf übernimmt das Ergebnis nicht als "paperless" und bewertet nicht erneut.
    await sync.sync_once()
    assert len(client.writes) == 1
    assert repo.get_invoice(inv_id).payment_source == "text"


async def test_neubewertung_gleiches_ergebnis_hebt_nur_version_an(tmp_path, monkeypatch):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    due = datetime.date(2026, 12, 20)
    inv_id = _seed_eigener_wert(repo, client, 1, "lastschrift", due)
    calls = _fake_detect(monkeypatch, {"txt": _res("lastschrift", due)})

    await sync.sync_once()
    await sync.sync_once()

    assert client.writes == [] and calls == ["txt"]
    inv = repo.get_invoice(inv_id)
    assert inv.payment_detector_version == paperless_sync.DETECTOR_VERSION
    assert inv.payment_method == "lastschrift"


async def test_neubewertung_fasst_manuelle_und_paperless_werte_nie_an(tmp_path, monkeypatch):
    docs = [_doc(1, "a"), _doc(2, "b")]
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, docs)
    manuell = _seed_eigener_wert(repo, client, 1, "bezahlt", source="manual")
    fremd = _seed_eigener_wert(repo, client, 2, "karte_paypal", source="paperless")
    calls = _fake_detect(monkeypatch, {"a": _res("ueberweisung"), "b": _res("ueberweisung")})

    await sync.sync_once()

    assert calls == [] and client.writes == []
    assert repo.get_invoice(manuell).payment_method == "bezahlt"
    assert repo.get_invoice(fremd).payment_method == "karte_paypal"
    assert repo.invoices_needing_redetection(10, version=99) == []


async def test_neubewertung_respektiert_zwischenzeitliche_aenderung_in_paperless(
    tmp_path, monkeypatch
):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    inv_id = _seed_eigener_wert(repo, client, 1, "ueberweisung")
    calls = _fake_detect(monkeypatch, {"txt": _res("lastschrift")})
    original = client.get_document

    async def get_document(doc_id):
        # Zwischen Listenabruf und Schreiben setzt jemand eine andere Zahlart.
        client.docs[doc_id].custom_fields = [{"field": PAY_FIELD, "value": "o-kp"}]
        return await original(doc_id)

    monkeypatch.setattr(client, "get_document", get_document)
    await sync.sync_once()
    await sync.sync_once()

    assert client.writes == [] and calls == ["txt"]
    inv = repo.get_invoice(inv_id)
    assert (inv.payment_method, inv.payment_source) == ("karte_paypal", "paperless")
    assert repo.invoices_needing_redetection(10, version=paperless_sync.DETECTOR_VERSION) == []


async def test_neubewertung_haelt_portionsgroesse_ein(tmp_path, monkeypatch):
    docs = [_doc(i, f"t{i}") for i in (1, 2, 3)]
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, docs, PAYMENT_BACKFILL_BATCH="2")
    for d in docs:
        _seed_eigener_wert(repo, client, d.id, "ueberweisung")
    calls = _fake_detect(monkeypatch, {f"t{i}": _res("lastschrift") for i in (1, 2, 3)})

    await sync.sync_once()
    assert len(calls) == 2
    await sync.sync_once()
    assert len(calls) == 3
    assert {i.payment_method for i in repo.invoices_needing_redetection(
        10, version=paperless_sync.DETECTOR_VERSION)} == set()


async def test_neubewertung_laesst_handgesetzte_faelligkeit_in_paperless_stehen(
    tmp_path, monkeypatch
):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    inv_id = _seed_eigener_wert(
        repo, client, 1, "ueberweisung", datetime.date(2026, 12, 20)
    )
    # Ein Mensch ändert nur die Fälligkeit, die Zahlart bleibt.
    client.docs[1].custom_fields = [
        {"field": PAY_FIELD, "value": "o-ue"}, {"field": DUE_FIELD, "value": "2026-12-31"},
    ]
    calls = _fake_detect(monkeypatch, {"txt": _res("lastschrift", datetime.date(2026, 12, 20))})

    await sync.sync_once()

    assert calls == [] and client.writes == []
    inv = repo.get_invoice(inv_id)
    assert (inv.payment_method, inv.payment_source) == ("ueberweisung", "paperless")
    assert inv.due_date == datetime.date(2026, 12, 31)


async def test_eigener_push_loest_kein_umschalten_auf_paperless_aus(tmp_path, monkeypatch):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    _fake_detect(monkeypatch, {"txt": _res("lastschrift", datetime.date(2026, 12, 20))})

    await sync.sync_once()
    await sync.sync_once()

    inv = repo.get_invoice_by_paperless(1)
    assert (inv.payment_source, inv.due_date) == ("text", datetime.date(2026, 12, 20))
    assert len(client.writes) == 1


async def test_neubewertung_ersetzt_einvoice_wert_nicht_durch_textvermutung(
    tmp_path, monkeypatch
):
    sync, repo, client, _ = _setup(tmp_path, monkeypatch, [_doc(1, "txt")])
    inv_id = _seed_eigener_wert(repo, client, 1, "lastschrift", source="einvoice")
    # XML-Abruf gescheitert: detect liefert nur noch die Textvermutung.
    _fake_detect(monkeypatch, {"txt": _res("ueberweisung", source="text")})

    await sync.sync_once()

    assert client.writes == []
    inv = repo.get_invoice(inv_id)
    assert (inv.payment_method, inv.payment_source) == ("lastschrift", "einvoice")
    assert inv.payment_detector_version is None
    assert inv_id in sync._payment_failed


class _StaleListPaperless(FakePaperless):
    """Wie echtes Paperless: die Liste liefert Momentaufnahmen, get_document den Live-Stand."""

    async def list_documents(self, *, document_type_id=None, tag_ids=None):
        import copy

        return [copy.deepcopy(d) for d in await super().list_documents(
            document_type_id=document_type_id, tag_ids=tag_ids
        )]


async def test_mehrere_laeufe_behalten_herkunft_text_bei_veralteter_dokumentliste(
    tmp_path, monkeypatch
):
    docs = [_doc(1, "a"), _doc(2, "b"), _doc(3, "c")]
    sync, repo, _, _ = _setup(tmp_path, monkeypatch, docs)
    client = _StaleListPaperless(docs)

    @asynccontextmanager
    async def fake_paperless():
        yield client

    monkeypatch.setattr(sync, "_paperless", fake_paperless)
    # Dokument 1 und 2 sind Altbestand (Nachlauf), Dokument 3 kommt neu in _sync_invoices.
    for d in docs[:2]:
        repo.upsert_invoice(paperless_id=d.id, title=d.title, correspondent=None)
    _fake_detect(monkeypatch, {
        "a": _res("unbekannt"),
        "b": _res("ueberweisung", datetime.date(2026, 6, 13)),
        "c": _res("lastschrift"),
    })

    for _ in range(3):
        await sync.sync_once()

    for pid in (1, 2, 3):
        inv = repo.get_invoice_by_paperless(pid)
        assert inv.payment_source == "text", pid
        assert inv.payment_detector_version == paperless_sync.DETECTOR_VERSION
    assert len(client.writes) == 3
