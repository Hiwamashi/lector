"""Web-Tests für Zahlart und Fälligkeit (Change zahlart-erkennen, Gruppe 4.1 und 4.2):
Spalten, Schnellfilter „Zu überweisen“ mit Sortierung, Anzeige und Korrektur in der
Dokumentansicht. Paperless selbst ist durch den Stub aus
``test_web._fake_document_view`` ersetzt."""

from __future__ import annotations

import importlib
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_web import _fake_document_view, _invoice, _rechnungsbereich_an, _setup_test_environment

import app.config
import app.main
from app.paperless_sync import PaperlessSync


@pytest.fixture
def client(tmp_path, monkeypatch):
    _setup_test_environment(monkeypatch, tmp_path)
    app.config.get_settings.cache_clear()
    importlib.reload(app.main)
    _fake_document_view(monkeypatch)
    with TestClient(app.main.app) as c:
        yield c, app.main.app


def _set(repo, inv_id, method, due=None, source="text", hint=None):
    repo.set_payment_info(inv_id, method, due, source, hint)


def _titel_reihenfolge(html: str, *titles: str) -> list[str]:
    return sorted((t for t in titles if t in html), key=html.index)


def _seed(repo):
    """Vier offene Fälle und drei Ausschlüsse."""
    spaet = _invoice(repo, 1, "Rg-spaet")
    frueh = _invoice(repo, 2, "Rg-frueh")
    ohne = _invoice(repo, 3, "Rg-ohne-Datum")
    unbekannt = _invoice(repo, 4, "Rg-unbekannt")
    lastschrift = _invoice(repo, 5, "Rg-lastschrift")
    bezahlt = _invoice(repo, 6, "Rg-bezahlt")
    ueberwiesen = _invoice(repo, 7, "Rg-ueberwiesen")
    _set(repo, spaet, "ueberweisung", date(2030, 5, 1))
    _set(repo, frueh, "ueberweisung", date(2030, 1, 1))
    _set(repo, ohne, "ueberweisung")
    _set(repo, unbekannt, "unbekannt", date(2030, 3, 1))
    _set(repo, lastschrift, "lastschrift", date(2030, 2, 1))
    _set(repo, bezahlt, "bezahlt")
    _set(repo, ueberwiesen, "ueberweisung", date(2030, 1, 5))
    repo.update_invoice(ueberwiesen, paid=1)


ALLE = (
    "Rg-spaet", "Rg-frueh", "Rg-ohne-Datum", "Rg-unbekannt", "Rg-lastschrift", "Rg-bezahlt",
    "Rg-ueberwiesen",
)  # fmt: skip


def test_uebersicht_zeigt_spalten_zahlart_und_faelligkeit(client):
    c, application = client
    repo = application.state.repo
    _seed(repo)
    html = c.get("/invoices").text
    assert "Zahlart" in html and "Fälligkeit" in html
    assert "due_date" in html  # sortierbare Spalte
    assert "Lastschrift" in html and "Bereits bezahlt" in html
    assert "01.05.2030" in html


def test_filter_zu_ueberweisen_nur_ueberweisung_und_unbekannt_nicht_ueberwiesen(client):
    c, application = client
    _seed(application.state.repo)
    html = c.get("/fragment/invoices", params={"zahlart": "offen"}).text
    # Standard: Fälligkeit aufsteigend, leere Fälligkeit zuletzt.
    assert _titel_reihenfolge(html, *ALLE) == [
        "Rg-frueh", "Rg-unbekannt", "Rg-spaet", "Rg-ohne-Datum"  # fmt: skip
    ]
    # Der Chip steht auf der Seite und ist angehakt.
    page = c.get("/invoices", params={"zahlart": "offen"}).text
    assert re.search(r'name="zahlart" value="offen" checked', page)
    assert 'name="sort"' not in page  # kein Standard-Sort als versteckte Vorgabe


def test_filter_zu_ueberweisen_eigene_sortierung_gewinnt(client):
    c, application = client
    _seed(application.state.repo)
    html = c.get(
        "/fragment/invoices", params={"zahlart": "offen", "sort": "due_date", "dir": "desc"}
    ).text
    # Absteigend, leere Fälligkeit bleibt zuletzt.
    assert _titel_reihenfolge(html, *ALLE) == [
        "Rg-spaet", "Rg-unbekannt", "Rg-frueh", "Rg-ohne-Datum"  # fmt: skip
    ]
    titel = c.get("/fragment/invoices", params={"zahlart": "offen", "sort": "title", "dir": "asc"})
    assert _titel_reihenfolge(titel.text, *ALLE) == [
        "Rg-frueh", "Rg-ohne-Datum", "Rg-spaet", "Rg-unbekannt"  # fmt: skip
    ]


def test_ohne_filter_bleibt_alles_sichtbar_und_datum_sortierung(client):
    c, application = client
    _seed(application.state.repo)
    html = c.get("/fragment/invoices").text
    assert len(_titel_reihenfolge(html, *ALLE)) == 7


def test_ueberfaellige_ueberweisung_ist_markiert_andere_nicht(client):
    c, application = client
    repo = application.state.repo
    alt = _invoice(repo, 1, "Rg-alt")
    zukunft = _invoice(repo, 2, "Rg-zukunft")
    lastschrift = _invoice(repo, 3, "Rg-ls-alt")
    gestern = date.today() - timedelta(days=3)
    _set(repo, alt, "ueberweisung", gestern)
    _set(repo, zukunft, "ueberweisung", date.today() + timedelta(days=30))
    _set(repo, lastschrift, "lastschrift", gestern)
    html = c.get("/fragment/invoices").text
    assert html.count("due-overdue") == 1
    rows = re.findall(r"<tr data-row-id=.*?</tr>", html, re.S)
    markiert = [r for r in rows if "due-overdue" in r]
    assert len(markiert) == 1 and "Rg-alt" in markiert[0]
    # Überwiesen: nicht mehr hervorgehoben.
    repo.update_invoice(alt, paid=1)
    assert "due-overdue" not in c.get("/fragment/invoices").text


def test_dokumentansicht_zeigt_zahlart_herkunft_und_escaped_hinweis(client, monkeypatch):
    _rechnungsbereich_an(monkeypatch)
    c, application = client
    repo = application.state.repo
    inv = _invoice(repo, 5, "Strom")
    _set(repo, inv, "lastschrift", date(2030, 4, 2), "text", "Wir buchen <b>ab</b>")
    html = c.get("/paperless/5").text
    assert 'id="payment-method-section"' in html
    assert "Lastschrift" in html and "aus dem Text erkannt" in html
    assert "02.04.2030" in html
    assert "Wir buchen &lt;b&gt;ab&lt;/b&gt;" in html and "<b>ab</b>" not in html
    assert f'action="/invoices/{inv}/payment-method"' in html
    assert '<option value="lastschrift" selected>' in html
    assert 'value="2030-04-02"' in html
    for herkunft, text in (
        ("einvoice", "aus E-Rechnung"), ("manual", "von Hand"), ("paperless", "aus Paperless"),
    ):  # fmt: skip
        repo.set_payment_info(inv, "lastschrift", None, herkunft)
        assert text in c.get("/paperless/5").text


def test_korrektur_ueberweisung_zu_lastschrift_von_hand(client, monkeypatch):
    c, application = client
    repo = application.state.repo
    inv = _invoice(repo, 5, "Strom")
    _set(repo, inv, "ueberweisung", date(2030, 4, 2), "text")
    assert "Strom" in c.get("/fragment/invoices", params={"zahlart": "offen"}).text

    resp = c.post(
        f"/invoices/{inv}/payment-method",
        data={"payment_method": "lastschrift", "due_date": "2030-04-10"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    gespeichert = repo.get_invoice(inv)
    assert gespeichert.payment_method == "lastschrift"
    assert gespeichert.payment_source == "manual"
    assert gespeichert.due_date == date(2030, 4, 10)
    # Fällt aus „Zu überweisen“.
    assert "Strom" not in c.get("/fragment/invoices", params={"zahlart": "offen"}).text

    # Leeres Datum löscht die Fälligkeit.
    c.post(f"/invoices/{inv}/payment-method", data={"payment_method": "ueberweisung"})
    assert repo.get_invoice(inv).due_date is None
    _rechnungsbereich_an(monkeypatch)
    assert "von Hand" in c.get("/paperless/5").text


def test_korrektur_ungueltige_eingaben_und_unbekannte_rechnung(client):
    c, application = client
    inv = _invoice(application.state.repo, 5, "Strom")
    url = f"/invoices/{inv}/payment-method"
    assert c.post(url, data={"payment_method": "bitcoin"}).status_code == 400
    kaputt = {"payment_method": "lastschrift", "due_date": "gestern"}
    assert c.post(url, data=kaputt).status_code == 400
    unbekannt = c.post("/invoices/9999/payment-method", data={"payment_method": "bezahlt"})
    assert unbekannt.status_code == 404
    assert application.state.repo.get_invoice(inv).payment_method is None


def test_korrektur_feld_fehlt_ist_meldung_und_aendert_lokal_nichts(client, monkeypatch):
    c, application = client
    repo = application.state.repo
    inv = _invoice(repo, 5, "Strom")

    async def fehlt(self, invoice_id, method, due_date):
        raise ValueError("Option ‚Lastschrift‘ fehlt im Paperless-Feld ‚Zahlart‘")

    monkeypatch.setattr(PaperlessSync, "set_payment_method", fehlt)
    resp = c.post(f"/invoices/{inv}/payment-method", data={"payment_method": "lastschrift"})
    assert resp.status_code == 409 and "fehlt im Paperless-Feld" in resp.text
    assert repo.get_invoice(inv).payment_method is None


def test_korrektur_paperless_fehler_ist_meldung_und_aendert_lokal_nichts(client, monkeypatch):
    import httpx

    c, application = client
    repo = application.state.repo
    inv = _invoice(repo, 5, "Strom")
    _set(repo, inv, "ueberweisung", None, "text")

    async def kaputt(self, invoice_id, method, due_date):
        raise httpx.ConnectError("weg")

    monkeypatch.setattr(PaperlessSync, "set_payment_method", kaputt)
    resp = c.post(
        f"/invoices/{inv}/payment-method", data={"payment_method": "lastschrift"}
    )
    assert resp.status_code == 503 and "Paperless" in resp.text
    assert repo.get_invoice(inv).payment_method == "ueberweisung"
