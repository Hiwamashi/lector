"""Rechnungs-Endpunkte der App-Schnittstelle (Change app-schnittstelle-alltag, Gruppe 3):
Liste/Detail mit EPC-Text, Zahldaten, „überwiesen“, SevDesk-Angaben, Export, Belegabgleich,
Belegabzug sowie die unveränderte Web-Route des Belegabgleichs."""

from __future__ import annotations

import pytest
from test_web_auth import _make_client

from app.invoice_overview import overview_context
from app.models import (
    GiroStatus,
    InvoiceEventType,
    InvoiceVoucherMatch,
    MatchKind,
    SevdeskStatus,
    SevdeskVoucher,
)
from app.paperless_sync import PaperlessSync
from app.sevdesk_export_checks import ExportOutcome, ExportStatus

IBAN = "DE89370400440532013000"


@pytest.fixture
def plain(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch, mode="none") as pair:
        yield pair


def _flags(monkeypatch, *, invoices=True, sevdesk=True) -> None:
    monkeypatch.setattr(PaperlessSync, "enabled", property(lambda self: invoices))
    monkeypatch.setattr(PaperlessSync, "sevdesk_enabled", property(lambda self: sevdesk))


@pytest.fixture
def api(plain, monkeypatch):
    """Rechnungen und SevDesk aktiv; Rückschrieb nach Paperless scheitert sofort (kein Netz)."""
    c, application = plain
    _flags(monkeypatch)

    def kein_paperless():
        raise RuntimeError("kein Paperless im Test")

    application.state.sync._paperless = kein_paperless
    return c, application


def _inv(repo, pid, title, *, amount=None, iban=None, name=None, date="2026-03-01", corr="Firma"):
    inv_id = repo.upsert_invoice(
        paperless_id=pid, title=title, correspondent=corr, document_date=date
    )
    if amount is not None or iban is not None:
        repo.set_giro_data(
            inv_id, creditor_name=name, iban=iban, bic=None, amount=amount, currency="EUR",
            purpose="RE-1", source="manual", giro_status=GiroStatus.READY,
        )  # fmt: skip
    return inv_id


def _similar(repo, inv_id, voucher_id="V1", score=0.8):
    repo.upsert_voucher(
        SevdeskVoucher(voucher_id=voucher_id, voucher_date="2026-03-02", supplier_name="Firma",
                       sum_gross=12.5, currency="EUR")
    )  # fmt: skip
    repo.set_sevdesk_sync_success()
    repo.replace_auto_matches(
        [InvoiceVoucherMatch(invoice_id=inv_id, voucher_id=voucher_id, kind=MatchKind.SIMILAR,
                             score=score)]
    )  # fmt: skip


# ---- Liste und Detail ----------------------------------------------------------------


def test_liste_hat_gleiche_treffer_wie_web_uebersicht(api):
    c, application = api
    repo = application.state.repo
    _inv(repo, 1, "Telekom Januar", amount=30.0, date="2026-01-01")
    _inv(repo, 2, "Telekom Februar", amount=10.0, date="2026-02-01")
    _inv(repo, 3, "Strom", amount=20.0, date="2026-03-01")
    faelle = [(None, None, None), ("Telekom", "amount", "asc"), ("Telekom", "amount", "desc"),
              ("Strom", "title", None)]  # fmt: skip
    for q, sort, direction in faelle:
        ctx = overview_context(
            repo, application.state.settings, application.state.sync,
            sevdesk=None, q=q, ctx=None, open_=None, dup=None, review=None,
            sort=sort, dir=direction,
        )  # fmt: skip
        params = {k: v for k, v in (("q", q), ("sort", sort), ("dir", direction)) if v}
        body = c.get("/api/v1/invoices", params=params).json()
        assert [i["id"] for i in body["invoices"]] == [r.inv.id for r in ctx["rows"]]
    erste = c.get("/api/v1/invoices").json()["invoices"][0]
    assert erste["sevdesk"]["blockers"] == {"hard": None, "reasons": []}
    assert erste["sevdesk"]["match"]["state"] == "unavailable"
    assert set(erste) >= {"id", "paperless_id", "title", "correspondent", "amount", "currency",
                          "document_date", "giro_status", "sevdesk_status", "paid"}  # fmt: skip


def test_filter_open_blendet_ueberwiesene_aus(api):
    c, application = api
    repo = application.state.repo
    a = _inv(repo, 1, "A")
    b = _inv(repo, 2, "B")
    assert {i["id"] for i in c.get("/api/v1/invoices?open=true").json()["invoices"]} == {a, b}
    resp = c.put(f"/api/v1/invoices/{a}/paid", json={"paid": True})
    assert resp.status_code == 200 and resp.json()["paid"] is True
    assert [i["id"] for i in c.get("/api/v1/invoices?open=true").json()["invoices"]] == [b]
    assert len(c.get("/api/v1/invoices").json()["invoices"]) == 2
    assert c.put(f"/api/v1/invoices/{a}/paid", json={"paid": False}).json()["paid"] is False
    assert len(c.get("/api/v1/invoices?open=true").json()["invoices"]) == 2


def test_filter_open_greift_vor_der_obergrenze(api, monkeypatch):
    c, application = api
    repo = application.state.repo
    monkeypatch.setattr("app.invoice_overview.UNFILTERED_LIMIT", 3)
    bezahlt = [_inv(repo, i, f"Bezahlt {i}", date=f"2026-05-0{i}") for i in range(1, 4)]
    for inv_id in bezahlt:
        repo.set_paid(inv_id, True)
    offen = _inv(repo, 9, "Offen", date="2026-01-01")  # älter: läge hinter der Obergrenze
    alle = c.get("/api/v1/invoices").json()
    assert alle["limit"] == 3 and alle["truncated"] is True
    assert offen not in {i["id"] for i in alle["invoices"]}
    body = c.get("/api/v1/invoices?open=true").json()
    assert [i["id"] for i in body["invoices"]] == [offen]
    assert body["truncated"] is False


def test_liste_zweite_seite_und_exaktes_truncated(api):
    c, application = api
    repo = application.state.repo
    ids = [_inv(repo, i, f"R{i}", date=f"2026-01-0{i}") for i in range(1, 6)]
    neueste_zuerst = list(reversed(ids))
    erste = c.get("/api/v1/invoices", params={"limit": 2}).json()
    assert [i["id"] for i in erste["invoices"]] == neueste_zuerst[:2]
    assert (erste["limit"], erste["offset"], erste["truncated"]) == (2, 0, True)
    zweite = c.get("/api/v1/invoices", params={"limit": 2, "offset": 2}).json()
    assert [i["id"] for i in zweite["invoices"]] == neueste_zuerst[2:4]
    assert (zweite["offset"], zweite["truncated"]) == (2, True)
    letzte = c.get("/api/v1/invoices", params={"limit": 2, "offset": 4}).json()
    assert [i["id"] for i in letzte["invoices"]] == neueste_zuerst[4:]
    assert letzte["truncated"] is False
    # Genau eine volle Seite: nichts folgt, also nicht abgeschnitten.
    genau = c.get("/api/v1/invoices", params={"limit": 5}).json()
    assert len(genau["invoices"]) == 5 and genau["truncated"] is False
    leer = c.get("/api/v1/invoices", params={"limit": 2, "offset": 50}).json()
    assert leer["invoices"] == [] and leer["truncated"] is False


def test_liste_limit_und_offset_werden_begrenzt(api):
    c, application = api
    repo = application.state.repo
    for i in range(1, 4):
        _inv(repo, i, f"R{i}")
    zu_gross = c.get("/api/v1/invoices", params={"limit": 5000}).json()
    assert zu_gross["limit"] == 200 and len(zu_gross["invoices"]) == 3
    zu_klein = c.get("/api/v1/invoices", params={"limit": 0}).json()
    assert zu_klein["limit"] == 1 and len(zu_klein["invoices"]) == 1
    assert zu_klein["truncated"] is True
    negativ = c.get("/api/v1/invoices", params={"limit": -4, "offset": -9}).json()
    assert negativ["limit"] == 1 and negativ["offset"] == 0
    assert c.get("/api/v1/invoices", params={"offset": 2**70}).status_code == 200


def test_liste_ohne_parameter_unveraendert(api):
    c, application = api
    repo = application.state.repo
    for i in range(1, 4):
        _inv(repo, i, f"R{i}", date=f"2026-02-0{i}")
    body = c.get("/api/v1/invoices").json()
    assert (body["limit"], body["offset"], body["truncated"]) == (200, 0, False)
    ctx = overview_context(
        repo, application.state.settings, application.state.sync,
        sevdesk=None, q=None, ctx=None, open_=None, dup=None, review=None, sort=None, dir=None,
    )  # fmt: skip
    assert [i["id"] for i in body["invoices"]] == [r.inv.id for r in ctx["rows"]]
    assert ctx["limit"] == 200 and ctx["offset"] == 0 and ctx["truncated"] is False


def test_seiten_bei_gleichem_datum_ueberschneiden_sich_nicht(api):
    c, application = api
    repo = application.state.repo
    ids = {_inv(repo, i, f"Gleich {i}", date="2026-04-01") for i in range(1, 8)}
    gesehen: list[int] = []
    for offset in range(0, 8, 3):
        gesehen += [
            i["id"]
            for i in c.get("/api/v1/invoices", params={"limit": 3, "offset": offset}).json()[
                "invoices"
            ]
        ]
    assert len(gesehen) == 7 and set(gesehen) == ids


def test_epc_nur_bei_gueltigen_daten(api):
    c, application = api
    repo = application.state.repo
    ok = _inv(repo, 1, "Gültig", amount=12.5, iban=IBAN, name="Stadtwerke")
    ohne_betrag = _inv(repo, 2, "Ohne Betrag", iban=IBAN, name="Stadtwerke")
    repo.set_giro_data(ohne_betrag, creditor_name="Stadtwerke", iban=IBAN, bic=None, amount=None,
                       currency="EUR", purpose=None, source="manual",
                       giro_status=GiroStatus.READY)  # fmt: skip
    falsch = _inv(repo, 3, "Falsche IBAN", amount=5.0, iban="DE00123", name="X")
    detail = c.get(f"/api/v1/invoices/{ok}").json()
    assert detail["epc_payload"].startswith("BCD\n002\n1\nSCT\n")
    assert "EUR12.50" in detail["epc_payload"] and IBAN in detail["epc_payload"]
    assert c.get(f"/api/v1/invoices/{ohne_betrag}").json()["epc_payload"] is None
    assert c.get(f"/api/v1/invoices/{falsch}").json()["epc_payload"] is None


def test_epc_nur_bei_zulaessigem_betrag_und_euro(api):
    c, application = api
    repo = application.state.repo
    ids = {}
    for pid, (betrag, waehrung) in enumerate(
        [(0.0, "EUR"), (1e9, "EUR"), (12.5, "USD"), (0.01, "EUR"), (999999999.99, "EUR")], 1
    ):
        inv_id = _inv(repo, pid, f"R{pid}")
        repo.set_giro_data(inv_id, creditor_name="X", iban=IBAN, bic=None, amount=betrag,
                           currency=waehrung, purpose=None, source="manual",
                           giro_status=GiroStatus.READY)  # fmt: skip
        ids[pid] = inv_id
    epc = {p: c.get(f"/api/v1/invoices/{i}").json()["epc_payload"] for p, i in ids.items()}
    assert epc[1] is None and epc[2] is None and epc[3] is None
    assert epc[4] is not None and epc[5] is not None


def test_unbekannte_rechnung_ist_404(api):
    c, _ = api
    for resp in (
        c.get("/api/v1/invoices/999"),
        c.get(f"/api/v1/invoices/{2**63}"),
        c.put("/api/v1/invoices/999/paid", json={"paid": True}),
        c.put("/api/v1/invoices/999/payment", json={}),
        c.post("/api/v1/invoices/999/export", json={}),
        c.put("/api/v1/invoices/999/matches/V1", json={"decision": "confirm"}),
    ):
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "not_found"


def test_zahldaten_speichern_und_ungueltige_iban(api):
    c, application = api
    repo = application.state.repo
    inv = _inv(repo, 1, "R")
    resp = c.put(
        f"/api/v1/invoices/{inv}/payment",
        json={"creditor_name": " Stadtwerke ", "iban": IBAN, "bic": "", "amount": 12.345,
              "purpose": "RE-7"},
    )  # fmt: skip
    body = resp.json()
    assert resp.status_code == 200
    assert (body["creditor_name"], body["iban"], body["bic"], body["amount"]) == (
        "Stadtwerke", IBAN, None, 12.35  # fmt: skip
    )
    assert body["giro_status"] == "edited" and body["epc_payload"] is not None
    assert [e for e in repo.list_invoice_events(inv) if e["event_type"] == "giro_edited"]
    bad = c.put(
        f"/api/v1/invoices/{inv}/payment",
        json={"creditor_name": "Stadtwerke", "iban": "DE00123", "amount": 5},
    ).json()
    assert bad["iban"] == "DE00123"
    assert bad["giro_status"] == "failed" and bad["epc_payload"] is None


def test_ungueltiger_koerper_ist_422(api):
    c, application = api
    inv = _inv(application.state.repo, 1, "R")
    resp = c.put(f"/api/v1/invoices/{inv}/payment", json={"amount": "viel"})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "invalid_request"
    resp = c.put(f"/api/v1/invoices/{inv}/matches/V1", json={"decision": "vielleicht"})
    assert resp.status_code == 422


# ---- SevDesk-Angaben, Export ---------------------------------------------------------


def test_detail_nennt_einstufung_abgleich_und_kandidaten(api):
    c, application = api
    repo = application.state.repo
    inv = _inv(repo, 1, "R", amount=12.5)
    _similar(repo, inv, "V1", 0.8)
    body = c.get(f"/api/v1/invoices/{inv}").json()
    assert body["sevdesk"]["context"]["bucket"] in {"it", "unsure", "not_it", "unknown"}
    assert body["sevdesk"]["match"]["state"] == "possible_duplicate"
    assert body["sevdesk"]["blockers"]["hard"] is None
    assert body["sevdesk"]["blockers"]["reasons"]
    assert body["candidates"] == [{
        "voucher_id": "V1", "date": "2026-03-02", "supplier": "Firma", "amount": 12.5,
        "currency": "EUR", "score": 0.8, "url": "https://my.sevdesk.de/fi/edit/type/VOU/id/V1",
    }]  # fmt: skip


def test_ohne_sevdesk_keine_sevdesk_angaben_und_404(plain, monkeypatch):
    c, application = plain
    _flags(monkeypatch, invoices=True, sevdesk=False)
    inv = _inv(application.state.repo, 1, "R")
    assert c.get("/api/v1/invoices").json()["invoices"][0]["sevdesk"] is None
    detail = c.get(f"/api/v1/invoices/{inv}").json()
    assert detail["sevdesk"] is None and detail["candidates"] is None
    for resp in (
        c.post(f"/api/v1/invoices/{inv}/export", json={}),
        c.put(f"/api/v1/invoices/{inv}/matches/V1", json={"decision": "confirm"}),
        c.get("/api/v1/sevdesk/status"),
        c.post("/api/v1/sevdesk/refresh"),
    ):
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "feature_disabled"


def test_ohne_rechnungsfunktion_feature_disabled(plain, monkeypatch):
    c, _ = plain
    _flags(monkeypatch, invoices=False, sevdesk=True)
    for resp in (
        c.get("/api/v1/invoices"),
        c.get("/api/v1/invoices/1"),
        c.put("/api/v1/invoices/1/paid", json={"paid": True}),
        c.put("/api/v1/invoices/1/payment", json={}),
    ):
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "feature_disabled"


def test_export_rueckfrage_dann_bestaetigung(api, monkeypatch):
    c, application = api
    repo = application.state.repo
    inv = _inv(repo, 1, "R", amount=12.5)
    aufrufe = []

    async def export_stub(self, invoice_id, confirmed=False):
        aufrufe.append(confirmed)
        if not confirmed:
            return ExportOutcome(ExportStatus.NEEDS_CONFIRMATION, "Rückfrage nötig: ähnlich",
                                 reasons=["ähnlich"])  # fmt: skip
        repo.set_sevdesk_status(invoice_id, SevdeskStatus.EXPORTED, voucher_id="V-9")
        return ExportOutcome(ExportStatus.EXPORTED, "Beleg angelegt", voucher_id="V-9")

    monkeypatch.setattr(PaperlessSync, "export_invoice", export_stub)
    erst = c.post(f"/api/v1/invoices/{inv}/export", json={})
    assert erst.status_code == 200
    assert erst.json()["outcome"] == {
        "status": "needs_confirmation", "message": "Rückfrage nötig: ähnlich",
        "reasons": ["ähnlich"], "voucher_id": None,
    }  # fmt: skip
    assert erst.json()["invoice"]["sevdesk_status"] == "none"
    zweit = c.post(f"/api/v1/invoices/{inv}/export", json={"confirm": True}).json()
    assert aufrufe == [False, True]
    assert zweit["outcome"]["status"] == "exported" and zweit["outcome"]["voucher_id"] == "V-9"
    assert zweit["invoice"]["sevdesk_status"] == "exported"
    assert zweit["invoice"]["sevdesk_voucher_id"] == "V-9"


def test_export_echte_rueckfrage_und_harte_sperre(api):
    c, application = api
    repo = application.state.repo
    # Rückfrage: offener ähnlicher Beleg, ohne Bestätigung wird nichts exportiert.
    ask = _inv(repo, 1, "Rückfrage", amount=12.5)
    _similar(repo, ask)
    out = c.post(f"/api/v1/invoices/{ask}/export", json={}).json()["outcome"]
    assert out["status"] == "needs_confirmation" and out["reasons"]
    assert repo.get_invoice(ask).sevdesk_status == SevdeskStatus.NONE
    # Harte Sperre: schon exportiert, auch mit Bestätigung passiert nichts.
    fertig = _inv(repo, 2, "Exportiert", amount=1.0)
    repo.set_sevdesk_status(fertig, SevdeskStatus.EXPORTED, voucher_id="V-1")
    for body in ({}, {"confirm": True}):
        resp = c.post(f"/api/v1/invoices/{fertig}/export", json=body)
        assert resp.status_code == 200
        assert resp.json()["outcome"]["status"] == "blocked"
        assert resp.json()["outcome"]["message"]
        assert resp.json()["invoice"]["sevdesk"]["blockers"]["hard"]
    assert repo.get_invoice(fertig).sevdesk_voucher_id == "V-1"


# ---- Belegabgleich -------------------------------------------------------------------


def test_beleg_bestaetigen_verwerfen_und_nicht_offen(api):
    c, application = api
    repo = application.state.repo
    inv = _inv(repo, 1, "R", amount=12.5)
    _similar(repo, inv, "V1")
    resp = c.put(f"/api/v1/invoices/{inv}/matches/V1", json={"decision": "confirm"})
    assert resp.status_code == 200
    assert resp.json()["sevdesk"]["match"]["state"] == "in_sevdesk"
    assert resp.json()["candidates"] == []
    # Wiederholung: Entscheidung steht schon, kein Fehler.
    assert c.put(f"/api/v1/invoices/{inv}/matches/V1",
                 json={"decision": "confirm"}).status_code == 200  # fmt: skip
    # Kein offener Treffer: bereits bestätigter Beleg mit der Gegenentscheidung, erfundene ID.
    for voucher, decision in (("V1", "reject"), ("UNBEKANNT", "confirm")):
        resp = c.put(f"/api/v1/invoices/{inv}/matches/{voucher}", json={"decision": decision})
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "match_not_open"
    assert [m.kind for m in repo.list_matches([inv]) if m.voucher_id == "V1"] == [
        MatchKind.CONFIRMED  # fmt: skip
    ]
    # Verwerfen eines zweiten Belegs.
    _similar(repo, inv, "V2", 0.7)
    resp = c.put(f"/api/v1/invoices/{inv}/matches/V2", json={"decision": "reject"})
    assert resp.status_code == 200
    assert MatchKind.REJECTED in {m.kind for m in repo.list_matches([inv])
                                  if m.voucher_id == "V2"}  # fmt: skip


def test_unklarer_export_wird_durch_bestaetigung_aufgeloest(api):
    c, application = api
    repo = application.state.repo
    inv = _inv(repo, 1, "R", amount=12.5)
    repo.set_sevdesk_status(inv, SevdeskStatus.UNCERTAIN)
    _similar(repo, inv, "V1")
    body = c.put(f"/api/v1/invoices/{inv}/matches/V1", json={"decision": "confirm"}).json()
    assert body["sevdesk_status"] == "exported" and body["sevdesk_voucher_id"] == "V1"
    typen = {e["event_type"] for e in repo.list_invoice_events(inv)}
    erwartet = {InvoiceEventType.MATCH_CONFIRMED.value, InvoiceEventType.SEVDESK_EXPORTED.value}
    assert erwartet <= typen


def test_web_route_belegabgleich_unveraendert(api):
    c, application = api
    repo = application.state.repo
    inv = _inv(repo, 1, "R", amount=12.5)
    repo.set_sevdesk_status(inv, SevdeskStatus.UNCERTAIN)
    _similar(repo, inv, "V1")
    url = f"/invoices/{inv}/matches"
    assert c.post(f"{url}/V1", data={"decision": "egal"}).status_code == 400
    assert c.post(f"{url}/NIX", data={"decision": "confirm"}).status_code == 404
    assert c.post("/invoices/999/matches/V1", data={"decision": "confirm"}).status_code == 404
    resp = c.post(f"{url}/V1", data={"decision": "confirm"}, follow_redirects=False)
    assert resp.status_code == 303
    assert repo.get_invoice(inv).sevdesk_status == SevdeskStatus.EXPORTED
    # Doppelklick: wieder Umleitung, keine zweite Buchung.
    assert c.post(f"{url}/V1", data={"decision": "confirm"},
                  follow_redirects=False).status_code == 303  # fmt: skip
    assert len([e for e in repo.list_invoice_events(inv)
                if e["event_type"] == "match_confirmed"]) == 1  # fmt: skip
    assert c.post(f"{url}/V1", data={"decision": "reject"}).status_code == 404


# ---- Belegabzug ----------------------------------------------------------------------


def test_sevdesk_status_und_refresh(api, monkeypatch):
    c, application = api
    repo = application.state.repo
    leer = c.get("/api/v1/sevdesk/status").json()
    assert leer == {"last_success_at": None, "last_error": None, "last_error_at": None}

    async def ok(self):
        repo.set_sevdesk_sync_success()
        return True

    monkeypatch.setattr(PaperlessSync, "sync_vouchers", ok)
    body = c.post("/api/v1/sevdesk/refresh").json()
    assert body["ok"] is True and body["last_error"] is None
    assert body["last_success_at"].endswith("Z")
    assert c.get("/api/v1/sevdesk/status").json()["last_success_at"] == body["last_success_at"]

    async def fehler(self):
        repo.set_sevdesk_sync_error("ConnectError: weg")
        return False

    monkeypatch.setattr(PaperlessSync, "sync_vouchers", fehler)
    body = c.post("/api/v1/sevdesk/refresh").json()
    assert body["ok"] is False and body["last_error"] == "ConnectError: weg"
    assert body["last_success_at"] is not None


# ---- Anmeldung -----------------------------------------------------------------------


def test_ohne_sitzung_401(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch) as (c, _):
        for method, path in (
            ("get", "/api/v1/invoices"),
            ("get", "/api/v1/invoices/1"),
            ("put", "/api/v1/invoices/1/paid"),
            ("put", "/api/v1/invoices/1/payment"),
            ("post", "/api/v1/invoices/1/export"),
            ("put", "/api/v1/invoices/1/matches/V1"),
            ("get", "/api/v1/sevdesk/status"),
            ("post", "/api/v1/sevdesk/refresh"),
        ):
            assert getattr(c, method)(path).status_code == 401, path
