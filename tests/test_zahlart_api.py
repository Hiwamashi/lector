"""API-Tests für Zahlart und Fälligkeit (Change zahlart-erkennen, Gruppe 4.3)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date

import httpx
import pytest
from test_api_invoices import _flags, _inv
from test_web_auth import _make_client

from app.paperless import SelectField
from app.paperless_sync import PaperlessSync
from app.zahlart import PAYMENT_METHODS


@pytest.fixture
def api(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch, mode="none") as (c, application):
        _flags(monkeypatch, sevdesk=False)

        def kein_paperless():
            raise RuntimeError("kein Paperless im Test")

        application.state.sync._paperless = kein_paperless
        yield c, application


def _paperless_stumm(application, monkeypatch, mit_feld: bool = True) -> None:
    """Paperless-Attrappe (kein Netz): mit auflösbarem Zahlart-Feld oder ganz ohne."""

    class Client:
        async def set_custom_fields(self, doc_id, values):
            pass

    @asynccontextmanager
    async def fake():
        yield Client()

    async def resolve(self, client):
        return {}

    sync = application.state.sync
    sync._paperless = fake
    monkeypatch.setattr(PaperlessSync, "_resolve", resolve)
    if mit_feld:
        sync._payment_field = SelectField(field_id=20, label_to_id={}, id_to_label={})
        sync._payment_option_by_key = {k: f"o-{k}" for k in PAYMENT_METHODS}
    else:
        sync._payment_field = None


def _ids(c, query="") -> list[int]:
    return [i["id"] for i in c.get(f"/api/v1/invoices{query}").json()["invoices"]]


def test_felder_in_liste_und_detail(api):
    c, application = api
    repo = application.state.repo
    inv = _inv(repo, 1, "Strom")
    leer = c.get(f"/api/v1/invoices/{inv}").json()
    assert leer["payment_method"] is None and leer["due_date"] is None
    assert leer["payment_source"] is None and leer["payment_hint"] is None
    repo.set_payment_info(inv, "lastschrift", date(2030, 4, 2), "text", "Wir buchen ab")
    detail = c.get(f"/api/v1/invoices/{inv}").json()
    assert detail["payment_method"] == "lastschrift"
    assert detail["due_date"] == "2030-04-02"
    assert detail["payment_source"] == "text"
    assert detail["payment_hint"] == "Wir buchen ab"
    eintrag = c.get("/api/v1/invoices").json()["invoices"][0]
    assert eintrag["payment_method"] == "lastschrift" and eintrag["due_date"] == "2030-04-02"
    assert "payment_hint" not in eintrag


def test_filter_zahlart_offen_sortiert_nach_faelligkeit(api):
    c, application = api
    repo = application.state.repo
    spaet = _inv(repo, 1, "spaet")
    frueh = _inv(repo, 2, "frueh")
    ohne = _inv(repo, 3, "ohne")
    unbek = _inv(repo, 4, "unbek")
    lastschrift = _inv(repo, 5, "ls")
    ueberwiesen = _inv(repo, 6, "ueberwiesen")
    nichts = _inv(repo, 7, "nichts")  # NULL: nicht erkannt, gehört nicht dazu
    repo.set_payment_info(spaet, "ueberweisung", date(2030, 5, 1), "text")
    repo.set_payment_info(frueh, "ueberweisung", date(2030, 1, 1), "text")
    repo.set_payment_info(ohne, "ueberweisung", None, "text")
    repo.set_payment_info(unbek, "unbekannt", date(2030, 3, 1), "text")
    repo.set_payment_info(lastschrift, "lastschrift", date(2030, 2, 1), "text")
    repo.set_payment_info(ueberwiesen, "ueberweisung", date(2029, 1, 1), "text")
    repo.update_invoice(ueberwiesen, paid=1)
    assert nichts
    assert _ids(c, "?zahlart=offen") == [frueh, unbek, spaet, ohne]
    # Eigene Sortierung gewinnt; leere Fälligkeit bleibt zuletzt.
    assert _ids(c, "?zahlart=offen&sort=due_date&dir=desc") == [spaet, unbek, frueh, ohne]
    assert len(_ids(c)) == 7


def test_put_payment_method_setzt_von_hand(api, monkeypatch):
    c, application = api
    _paperless_stumm(application, monkeypatch)
    repo = application.state.repo
    inv = _inv(repo, 1, "Strom")
    repo.set_payment_info(inv, "ueberweisung", date(2030, 4, 2), "text")
    resp = c.put(
        f"/api/v1/invoices/{inv}/payment-method",
        json={"payment_method": "lastschrift", "due_date": "2030-04-10"},
    )
    body = resp.json()
    assert resp.status_code == 200
    assert body["payment_method"] == "lastschrift" and body["due_date"] == "2030-04-10"
    assert body["payment_source"] == "manual"
    assert inv not in _ids(c, "?zahlart=offen")
    ohne = c.put(f"/api/v1/invoices/{inv}/payment-method", json={"payment_method": "bezahlt"})
    assert ohne.json()["due_date"] is None


def test_put_payment_method_feld_fehlt_ist_409_und_aendert_nichts(api, monkeypatch):
    c, application = api
    repo = application.state.repo
    inv = _inv(repo, 1, "Strom")
    _paperless_stumm(application, monkeypatch, mit_feld=False)
    resp = c.put(f"/api/v1/invoices/{inv}/payment-method", json={"payment_method": "lastschrift"})
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "payment_field_missing"
    assert repo.get_invoice(inv).payment_method is None


def test_put_payment_method_fehlerfaelle(api, monkeypatch):
    c, application = api
    repo = application.state.repo
    inv = _inv(repo, 1, "Strom")
    url = f"/api/v1/invoices/{inv}/payment-method"
    assert c.put(url, json={"payment_method": "bitcoin"}).status_code == 422
    assert c.put(url, json={"payment_method": "bezahlt", "due_date": "gestern"}).status_code == 422
    assert c.put(url, json={}).status_code == 422
    unbekannt = c.put("/api/v1/invoices/9999/payment-method", json={"payment_method": "bezahlt"})
    assert unbekannt.status_code == 404 and unbekannt.json()["error"]["code"] == "not_found"

    async def kaputt(self, invoice_id, method, due_date):
        raise httpx.ConnectError("weg")

    monkeypatch.setattr(PaperlessSync, "set_payment_method", kaputt)
    resp = c.put(url, json={"payment_method": "lastschrift"})
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "paperless_unavailable"
    assert repo.get_invoice(inv).payment_method is None
