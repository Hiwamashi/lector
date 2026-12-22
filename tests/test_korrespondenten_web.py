"""Web-Tests zum Zusammenführen von Korrespondenten (Change korrespondenten-zusammenfuehren,
Gruppe 4): Suche (mit/ohne KI, KI-Fehler), Rückfrage, Ausführen, Ablehnen, Rückgängig, 404 ohne
Archiv, Zugang, Sortierung und Vorbelegung im HTML sowie Suche und hängender Protokolleintrag im
Dienst. Paperless ist der ``FakePaperless`` aus test_korrespondenten_zusammenfuehren; die KI ist
durch ``httpx.MockTransport`` bzw. kleine Ersatzklassen ersetzt."""

from __future__ import annotations

import asyncio
import importlib
import re

import httpx
import pytest
from fastapi.testclient import TestClient
from test_archiv import _stub_archive
from test_korrespondenten_zusammenfuehren import FakePaperless, make_client, make_service
from test_web import _setup_test_environment
from test_web_auth import HTML, _login, _make_client

import app.config
import app.main
from app.correspondent_llm import CorrespondentRater, CorrespondentRaterError
from app.correspondent_merge import STALE_ERROR, MergeError
from app.paperless_sync import PaperlessSync

BASE = "http://paperless.invalid"
PAGE = "/archiv/stammdaten/korrespondenten"
LEGACY = "/archiv/korrespondenten"


def _bestand() -> FakePaperless:
    """Telekom (KI: gleich), Müller (KI: verschieden), Stadtwerke (nur Namensvergleich) und
    eine Dublette ohne gemeinsamen Wortlaut, die nur die KI findet."""
    fake = FakePaperless()
    fake.add(1, "Telekom", docs=2, matching_algorithm=3, match="Telekom")
    fake.add(2, "Telekom Deutschland GmbH", docs=3)
    fake.add(3, "Müller GmbH", docs=1)
    fake.add(4, "Müller & Söhne KG", docs=1)
    fake.add(5, "Stadtwerke Kiel", docs=2)
    fake.add(6, "Stadtwerke Kiel AG", docs=4)
    fake.add(7, "DB Fernverkehr", docs=1)
    fake.add(8, "Deutsche Bahn AG", docs=5)
    return fake


def _tool_response(groups):
    block = {"type": "tool_use", "name": "report_groups", "input": {"groups": groups}}
    return httpx.Response(200, json={"content": [block]})


def _ki_antwort() -> httpx.Response:
    return _tool_response(
        [
            {"ids": [1, 2], "verdict": "gleich", "confidence": 0.95, "keep_id": 2,
             "reason": "Telekom ist die Kurzform von Telekom Deutschland."},
            {"ids": [3, 4], "verdict": "verschieden", "confidence": 0.7, "keep_id": 3,
             "reason": "Zwei Firmen mit gleichem Anfang."},
            {"ids": [7, 8], "verdict": "unsicher", "confidence": 0.5, "keep_id": 8,
             "reason": "DB ist vermutlich die Deutsche Bahn."},
        ]
    )  # fmt: skip


def _rater_mit(response: httpx.Response):
    return lambda: CorrespondentRater(
        "key", "model", transport=httpx.MockTransport(lambda request: response)
    )


class _Defekt:
    """Ersatz-Bewerter: wirft den Fehler bzw. hängt (Zeitüberschreitung)."""

    def __init__(self, error: Exception | None = None, hang: bool = False) -> None:
        self.error, self.hang = error, hang

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def rate(self, entries, name_groups):
        if self.hang:
            await asyncio.sleep(5)
        raise self.error


@pytest.fixture
def env(tmp_path, monkeypatch):
    _setup_test_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("PAPERLESS_URL", BASE)
    monkeypatch.setenv("PAPERLESS_TOKEN", "token")
    monkeypatch.setenv("FEATURE_CORRESPONDENT_LLM", "false")
    fake = _bestand()
    monkeypatch.setattr(PaperlessSync, "_paperless", lambda self: make_client(fake))
    app.config.get_settings.cache_clear()
    importlib.reload(app.main)
    with TestClient(app.main.app, follow_redirects=False) as c:
        yield c, app.main.app.state.correspondent_merge, fake


def _suche(c) -> None:
    resp = c.post(f"{PAGE}/suchen")
    assert resp.status_code == 303 and resp.headers["location"] == f"{PAGE}?ergebnis=suche"


def _gruppen(html: str) -> list[str]:
    """Die Gruppen-Schlüssel in Anzeigereihenfolge."""
    return re.findall(r'<section class="merge-group" data-group="([\d,]+)"', html)


def _gruppe(html: str, key: str) -> str:
    pattern = rf'<section class="merge-group" data-group="{key}".*?</section>'
    return re.search(pattern, html, re.S).group(0)


# ---- Seite, Link und Zugang -----------------------------------------------------------


def test_seite_ohne_suche_zeigt_hinweis_und_leeres_protokoll(env):
    c, _, _ = env
    html = c.get(PAGE).text
    assert "Noch keine Suche" in html and "Noch keine Zusammenführung" in html
    assert 'action="/archiv/stammdaten/korrespondenten/suchen"' in html
    assert 'data-busy="Suche läuft …"' in html


def test_archivseite_verlinkt_die_seite(env, monkeypatch):
    c, _, _ = env
    _stub_archive(monkeypatch)
    html = c.get("/archiv").text
    assert 'href="/archiv/stammdaten"' in html and "Stammdaten zusammenführen" in html


def test_ohne_archiv_alle_routen_404(tmp_path, monkeypatch):
    _setup_test_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("PAPERLESS_URL", "")
    monkeypatch.setenv("PAPERLESS_TOKEN", "")
    app.config.get_settings.cache_clear()
    importlib.reload(app.main)
    with TestClient(app.main.app, follow_redirects=False) as c:
        for path in (PAGE, f"{PAGE}/zusammenfuehren?target=1&source=2"):
            assert c.get(path).status_code == 404, path
        for path in (
            f"{PAGE}/suchen", f"{PAGE}/zusammenfuehren", f"{PAGE}/ablehnen",
            f"{PAGE}/ablehnungen/1,2/zuruecknehmen", f"{PAGE}/protokoll/1/rueckgaengig",
        ):  # fmt: skip
            assert c.post(path, data={"target": "1", "bestaetigt": "1"}).status_code == 404, path
        assert "/archiv/stammdaten" not in c.get("/").text
        # Auch die alten Adressen und weitere Arten: 404 ohne Archiv.
        for path in (LEGACY, f"{LEGACY}/zusammenfuehren", "/archiv/stammdaten",
                     "/archiv/stammdaten/tags"):  # fmt: skip
            assert c.get(path).status_code == 404, path


def test_zugang_wie_uebrige_seiten(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPERLESS_TOKEN", "token")
    monkeypatch.setenv("FEATURE_CORRESPONDENT_LLM", "false")
    monkeypatch.setattr(PaperlessSync, "_paperless", lambda self: make_client(_bestand()))
    with _make_client(tmp_path / "anon", monkeypatch) as (c, _):
        resp = c.get(PAGE, headers=HTML, follow_redirects=False)
        assert resp.status_code == 303 and resp.headers["location"].startswith("/login")
        assert c.post(f"{PAGE}/suchen", follow_redirects=False).status_code in (303, 401, 403)
    monkeypatch.setattr(PaperlessSync, "_paperless", lambda self: make_client(_bestand()))
    with _make_client(tmp_path / "auth", monkeypatch) as (c, _):
        assert _login(c).status_code == 200
        assert c.get(PAGE, headers=HTML).status_code == 200


# ---- Suche -----------------------------------------------------------------------------


def test_suche_ohne_ki_zeigt_namensgruppen_ohne_urteil(env):
    c, service, _ = env
    assert service.rater_factory is None  # FEATURE_CORRESPONDENT_LLM=false
    _suche(c)
    html = c.get(PAGE).text
    assert "nicht eingeschaltet" in html and "Nur Namensvergleich" in html
    # Sortierung ohne Urteil: nach Dokumentsumme absteigend (Stadtwerke 6, Telekom 5, Müller 2).
    assert _gruppen(html) == ["5,6", "1,2", "3,4"]
    g = _gruppe(html, "1,2")
    assert "Telekom <span" in g and "(2 Dokumente)" in g and "Telekom Deutschland GmbH" in g
    assert "(3 Dokumente)" in g and "5 Dokumente insgesamt" in g
    # Ohne Urteil ist nichts vorausgewählt; "bleibt" ist der Eintrag mit den meisten Dokumenten.
    assert " checked" not in re.sub(r'name="target"[^>]*checked', "", g)
    assert re.search(r'name="target" value="2" checked', g)
    assert 'name="target" value="1" checked' not in g
    assert "Kein Duplikat" in g and "Zusammenführen …" in g


def test_suche_mit_ki_sortiert_nach_urteil_und_belegt_vor(env):
    c, service, _ = env
    service.rater_factory = _rater_mit(_ki_antwort())
    _suche(c)
    html = c.get(PAGE).text
    assert "Die KI hat die Gruppen bewertet" in html
    # gleich, unsicher, ohne Urteil (Stadtwerke), verschieden.
    assert _gruppen(html) == ["1,2", "7,8", "5,6", "3,4"]
    gleich = _gruppe(html, "1,2")
    assert "Wahrscheinlich dieselbe Organisation" in gleich and "Sicherheit 95 %" in gleich
    assert "Kurzform von Telekom Deutschland" in gleich
    assert gleich.count('name="source"') == 2 and gleich.count('name="source" value') == 2
    assert len(re.findall(r'name="source" value="\d+" checked', gleich)) == 2  # alle vorausgewählt
    assert 'name="target" value="2" checked' in gleich  # keep_id der KI, nicht der meiste Eintrag
    # Nicht "gleich": keine Vorauswahl. KI-Vorschlag ohne gemeinsamen Wortlaut ist dabei.
    for key in ("7,8", "5,6", "3,4"):
        assert not re.search(r'name="source" value="\d+" checked', _gruppe(html, key)), key
    assert 'name="target" value="8" checked' in _gruppe(html, "7,8")
    assert "Wahrscheinlich verschieden" in _gruppe(html, "3,4")
    assert 'name="target" value="3" checked' in _gruppe(html, "3,4")


def test_suche_ki_fehler_zeigt_namensgruppen_und_hinweis(env):
    c, service, _ = env
    service.rater_factory = lambda: _Defekt(CorrespondentRaterError("API nicht erreichbar"))
    _suche(c)
    html = c.get(PAGE).text
    assert "KI-Bewertung ist fehlgeschlagen" in html and "API nicht erreichbar" in html
    assert _gruppen(html) == ["5,6", "1,2", "3,4"]
    assert service.last_run().ai_status == "fehler"


def test_suche_ki_zeitueberschreitung_wie_fehler(env):
    c, service, _ = env
    service.ai_timeout = 0.05
    service.rater_factory = lambda: _Defekt(hang=True)
    _suche(c)
    html = c.get(PAGE).text
    assert "KI-Bewertung ist fehlgeschlagen" in html and "Zeitüberschreitung" in html
    assert len(_gruppen(html)) == 3


def test_suche_paperless_nicht_lesbar_meldet_fehler(env):
    c, _, fake = env
    fake.fail[("GET", "/api/correspondents/")] = httpx.Response(500)
    resp = c.post(f"{PAGE}/suchen")
    assert resp.status_code == 502 and "Korrespondenten lesen" in resp.text


def test_gruppen_zeigen_frische_zahlen_und_blenden_verschwundene_aus(env):
    c, _, fake = env
    _suche(c)
    fake.docs[999] = 1  # neues Dokument bei Telekom nach der Suche
    del fake.corr[4]  # "Müller & Söhne KG" gibt es nicht mehr
    html = c.get(PAGE).text
    telekom = _gruppe(html, "1,2")
    assert "(3 Dokumente)" in telekom and "6 Dokumente insgesamt" in telekom
    assert "3,4" not in _gruppen(html)


# ---- Rückfrage und Ausführen -----------------------------------------------------------


def test_rueckfrage_mit_frischen_zahlen_regeln_und_hinweisen_ohne_aenderung(env):
    c, _, fake = env
    fake.docs[999] = 1
    html = c.get(f"{PAGE}/zusammenfuehren?target=2&source=1").text
    assert "Zusammenführen bestätigen" in html and "„Telekom Deutschland GmbH“" in html
    assert "3 Dokumente" in html  # bleibender Eintrag
    flat = re.sub(r"\s+", " ", html)
    assert "<strong>3</strong> Dokumente" in flat and "hat dieser Eintrag 6 Dokumente" in flat
    assert "enthält die genaue Wortfolge" in html and "„Telekom“" in html
    assert "in Paperless <strong>gelöscht</strong>" in html
    assert "automatische Zuordnung entfällt" in html
    assert "Regeln, Workflows" in html and "Protokoll rückgängig" in html
    assert 'name="bestaetigt" value="1"' in html and "Abbrechen" in html
    assert fake.writes() == [] and 1 in fake.corr  # Abbruch/Ansehen ändert nichts


def test_rueckfrage_ohne_regel_nennt_keine_zuordnung(env):
    c, _, _ = env
    html = c.get(f"{PAGE}/zusammenfuehren?target=1&source=2").text
    assert "automatische Zuordnung entfällt" not in html


def test_rueckfrage_ohne_quelle_oder_mit_unbekanntem_eintrag(env):
    c, _, _ = env
    resp = c.get(f"{PAGE}/zusammenfuehren?target=2")
    assert resp.status_code == 409 and "kein Eintrag" in resp.text
    resp = c.get(f"{PAGE}/zusammenfuehren?target=2&source=77")
    assert resp.status_code == 409 and "#77" in resp.text


def test_ausfuehren_ohne_bestaetigung_fuehrt_zur_rueckfrage(env):
    c, _, fake = env
    resp = c.post(f"{PAGE}/zusammenfuehren", data={"target": "2", "source": "1"})
    assert resp.status_code == 303
    assert resp.headers["location"] == f"{PAGE}/zusammenfuehren?target=2&source=1"
    assert fake.writes() == [] and 1 in fake.corr


def test_ausfuehren_mit_bestaetigung_fuehrt_zusammen(env, monkeypatch):
    c, service, fake = env
    monkeypatch.setattr(app.main, "_acting_user", lambda request: "sascha")
    resp = c.post(
        f"{PAGE}/zusammenfuehren", data={"target": "2", "source": ["1", "2"], "bestaetigt": "1"}
    )  # der bleibende Eintrag darf angehakt sein
    assert resp.status_code == 303
    assert resp.headers["location"] == f"{PAGE}?ergebnis=zusammengefuehrt&id=1"
    assert 1 not in fake.corr and len(fake.docs_of(2)) == 5
    html = c.get(resp.headers["location"]).text
    assert "Zusammengeführt: „Telekom“ in „Telekom Deutschland GmbH“" in html
    assert "(2 Dokumente umgehängt)" in html
    row = re.search(r'<tr data-merge-id="1">.*?</tr>', html, re.S).group(0)
    assert "sascha" in row and "Fertig" in row and "/protokoll/1/rueckgaengig" in row
    assert service.repo.get_correspondent_merge(1).user == "sascha"
    # Ein Reload der Ergebnisseite führt nichts erneut aus.
    assert c.get(resp.headers["location"]).status_code == 200 and len(fake.bulk_calls) == 1


def test_ausfuehren_fehlende_rechte_meldet_berechtigung_und_zeigt_teilergebnis(env):
    c, _, fake = env
    fake.fail[("DELETE", "/api/correspondents/1/")] = httpx.Response(403)
    resp = c.post(f"{PAGE}/zusammenfuehren", data={"target": "2", "source": "1", "bestaetigt": "1"})
    assert resp.status_code == 403
    assert "Berechtigung" in resp.text and "Teilergebnis" in resp.text
    row = re.search(r'<tr data-merge-id="1">.*?</tr>', resp.text, re.S).group(0)
    assert "Teilweise" in row and "/protokoll/1/rueckgaengig" in row
    assert len(fake.docs_of(2)) == 5  # umgehängt, aber nicht gelöscht


def test_ausfuehren_ohne_quelle_und_paperless_fehler(env):
    c, _, fake = env
    resp = c.post(f"{PAGE}/zusammenfuehren", data={"target": "2", "bestaetigt": "1"})
    assert resp.status_code == 409 and "kein Eintrag" in resp.text
    fake.fail[("POST", "/api/documents/bulk_edit/")] = httpx.Response(500)
    resp = c.post(f"{PAGE}/zusammenfuehren", data={"target": "2", "source": "1", "bestaetigt": "1"})
    assert resp.status_code == 502 and "Zusammenführen von „Telekom“" in resp.text
    assert 1 in fake.corr  # Umhängen scheiterte: nichts gelöscht


# ---- Kein Duplikat und Rückgängig --------------------------------------------------------


def test_ablehnen_blendet_aus_und_zuruecknehmen_zeigt_wieder(env):
    c, service, _ = env
    _suche(c)
    resp = c.post(f"{PAGE}/ablehnen", data={"gruppe": ["3", "4"]})
    assert resp.status_code == 303 and resp.headers["location"] == f"{PAGE}?ergebnis=abgelehnt"
    html = c.get(resp.headers["location"]).text
    assert "3,4" not in _gruppen(html) and "nicht mehr vorgeschlagen" in html
    rejected = re.search(r'id="merge-rejections".*?</ul>', html, re.S).group(0)
    assert "Müller &amp; Söhne KG" in rejected
    _suche(c)  # auch nach neuer Suche bleibt sie ausgeblendet
    assert "3,4" not in _gruppen(c.get(PAGE).text)
    resp = c.post(f"{PAGE}/ablehnungen/3,4/zuruecknehmen")
    assert resp.status_code == 303
    assert resp.headers["location"] == f"{PAGE}?ergebnis=zurueckgenommen"
    assert service.rejections() == []
    _suche(c)
    assert "3,4" in _gruppen(c.get(PAGE).text)
    assert c.post(f"{PAGE}/ablehnungen/3,4/zuruecknehmen").status_code == 404


def test_ablehnen_braucht_zwei_eintraege(env):
    c, service, _ = env
    assert c.post(f"{PAGE}/ablehnen", data={"gruppe": ["3"]}).status_code == 422
    assert service.rejections() == []


def test_rueckgaengig_stellt_wieder_her_und_bietet_nichts_doppelt_an(env):
    c, _, fake = env
    c.post(f"{PAGE}/zusammenfuehren", data={"target": "2", "source": "1", "bestaetigt": "1"})
    resp = c.post(f"{PAGE}/protokoll/1/rueckgaengig")
    assert resp.status_code == 303
    assert resp.headers["location"] == f"{PAGE}?ergebnis=rueckgaengig&id=1"
    assert "Telekom" in {v["name"] for v in fake.corr.values()}
    html = c.get(resp.headers["location"]).text
    assert "Rückgängig gemacht: 1 Einträge wiederhergestellt, 2 Dokumente zurückgehängt" in html
    row = re.search(r'<tr data-merge-id="1">.*?</tr>', html, re.S).group(0)
    assert "badge--merge-rueckgaengig" in row and "/rueckgaengig" not in row
    resp = c.post(f"{PAGE}/protokoll/1/rueckgaengig")
    assert resp.status_code == 409 and "schon rückgängig" in resp.text
    assert c.post(f"{PAGE}/protokoll/99/rueckgaengig").status_code == 409


def test_rueckgaengig_fehlende_rechte(env):
    c, _, fake = env
    c.post(f"{PAGE}/zusammenfuehren", data={"target": "2", "source": "1", "bestaetigt": "1"})
    fake.fail[("POST", "/api/correspondents/")] = httpx.Response(403)
    resp = c.post(f"{PAGE}/protokoll/1/rueckgaengig")
    assert resp.status_code == 403 and "Berechtigung" in resp.text


def test_ergebnismeldung_nimmt_keinen_freien_text_aus_der_adresse(env):
    c, _, _ = env
    html = c.get(f"{PAGE}?ergebnis=<b>x</b>&id=1").text
    assert "<b>x</b>" not in html and 'class="notice notice--success"' not in html


# ---- Dienst: Suche und hängender Protokolleintrag -----------------------------------------


async def test_service_search_speichert_ergebnis_je_ki_status(tmp_path):
    service, repo, _ = make_service(tmp_path, _bestand())
    run = await service.search("sascha")
    assert run.ai_status == "aus" and run.ai_error is None
    assert [g.ids for g in run.groups] == [[5, 6], [1, 2], [3, 4]]
    assert service.last_run().groups == run.groups

    service.rater_factory = _rater_mit(_ki_antwort())
    run = await service.search()
    assert run.ai_status == "ok" and run.groups[0].verdict == "gleich"
    assert [g.ids for g in run.groups] == [[1, 2], [7, 8], [5, 6], [3, 4]]

    service.rater_factory = lambda: _Defekt(RuntimeError("kaputt"))
    run = await service.search()
    assert run.ai_status == "fehler" and run.ai_error == "kaputt" and len(run.groups) == 3

    service.ai_timeout = 0.05
    service.rater_factory = lambda: _Defekt(hang=True)
    run = await service.search()
    assert run.ai_status == "fehler" and "Zeitüberschreitung" in run.ai_error


async def test_service_search_liest_frisch_und_wirft_paperless_fehler(tmp_path):
    fake = _bestand()
    service, _, _ = make_service(tmp_path, fake)
    fake.fail[("GET", "/api/correspondents/")] = httpx.Response(500)
    with pytest.raises(MergeError) as exc:
        await service.search()
    assert exc.value.kind == "paperless" and service.last_run() is None


async def test_haengender_laeuft_eintrag_gilt_als_teilweise_und_ist_rueckgaengig(tmp_path):
    fake = _bestand()
    service, repo, _ = make_service(tmp_path, fake)
    rec = await service.merge(2, [1], "sascha")
    repo.update_correspondent_merge(rec.id, status="laeuft")  # Neustart mitten im Lauf
    entry = (await service.merges_overview())[0]
    assert entry.merge.status == "teilweise" and entry.merge.error == STALE_ERROR
    assert entry.undo_possible is True
    result = await service.undo(rec.id, "sascha")
    assert result.documents_back == 2
    assert repo.get_correspondent_merge(rec.id).status == "rueckgaengig"


async def test_laeuft_bei_aktivem_lauf_bleibt_laeuft(tmp_path):
    service, repo, _ = make_service(tmp_path, _bestand())
    rec = await service.merge(2, [1], "sascha")
    repo.update_correspondent_merge(rec.id, status="laeuft")
    async with service._lock:  # ein Lauf ist aktiv
        entry = (await service.merges_overview())[0]
    assert entry.merge.status == "laeuft" and entry.undo_possible is False
    with pytest.raises(MergeError) as exc:
        async with service._lock:
            await service.undo(rec.id, None)
    assert exc.value.kind == "konflikt"


# ---- Review-Befunde: Superuser, veraltete IDs ----------------------------------------------


def test_rueckfrage_ohne_superuser_warnt_und_bietet_kein_ausfuehren(env):
    c, _, fake = env
    fake.superuser = False
    resp = c.get(f"{PAGE}/zusammenfuehren?target=2&source=1")
    assert resp.status_code == 200
    assert "Zusammenführen ist gesperrt" in resp.text and "Paperless-Superuser" in resp.text
    assert "Jetzt zusammenführen" not in resp.text and 'name="bestaetigt"' not in resp.text
    assert fake.writes() == []


def test_ausfuehren_ohne_superuser_meldet_klare_ursache_ohne_aenderung(env):
    c, _, fake = env
    fake.superuser = False
    resp = c.post(f"{PAGE}/zusammenfuehren", data={"target": "2", "source": "1", "bestaetigt": "1"})
    assert resp.status_code == 403 and "Paperless-Superuser" in resp.text
    assert fake.writes() == [] and 1 in fake.corr


def test_kein_duplikat_haelt_auch_bei_veralteten_ids_in_der_gespeicherten_suche(env):
    from app.correspondent_candidates import CandidateGroup

    c, service, _ = env
    service.store_run([CandidateGroup([5, 6, 99], "name")], "aus", None)  # 99 gibt es nicht
    assert "5,6" in _gruppen(c.get(PAGE).text)
    assert c.post(f"{PAGE}/ablehnen", data={"gruppe": ["5", "6"]}).status_code == 303
    assert "5,6" not in _gruppen(c.get(PAGE).text)


# ---- Alte Adressen (Change stammdaten-zusammenfuehren, D8) --------------------------------


def test_alte_adressen_leiten_dauerhaft_um_und_behalten_die_query(env):
    c, _, _ = env
    resp = c.get(LEGACY)
    assert resp.status_code == 301 and resp.headers["location"] == PAGE
    resp = c.get(f"{LEGACY}?ergebnis=suche")
    assert resp.status_code == 301 and resp.headers["location"] == f"{PAGE}?ergebnis=suche"
    resp = c.get(f"{LEGACY}/zusammenfuehren?target=2&source=1&source=3")
    assert resp.status_code == 301
    assert resp.headers["location"] == f"{PAGE}/zusammenfuehren?target=2&source=1&source=3"
    # Die alten POST-Routen gibt es nicht mehr.
    assert c.post(f"{LEGACY}/suchen").status_code in (404, 405)
    assert c.post(f"{LEGACY}/zusammenfuehren", data={"target": "2"}).status_code in (404, 405)
