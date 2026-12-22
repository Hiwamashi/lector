"""Web-Tests zum Zusammenführen von Stammdaten (Change stammdaten-zusammenfuehren, Aufgabe 4.1
und 4.2): Routen je Art, Weiterleitungen, 404-Fälle, Reiter, Kennzeichnung und Vorbelegung
geschützter Einträge, Tag-Details, Hinweise in der Rückfrage, Rückgängig-Ergebnis bei Tags und
sichere Darstellung von Namen mit Zeilenumbrüchen. Paperless ist der FakeStammdaten aus
test_stammdaten_zusammenfuehren (alle drei Arten); die KI ist aus."""

from __future__ import annotations

import importlib
import re

import httpx
import pytest
from fastapi.testclient import TestClient
from test_stammdaten_zusammenfuehren import FakeStammdaten, make_client, make_service
from test_web import _setup_test_environment

import app.config
import app.main
from app.masterdata_candidates import CandidateGroup
from app.masterdata_kinds import TAG
from app.paperless_sync import PaperlessSync

BASE = "http://paperless.invalid"
ROOT = "/archiv/stammdaten"
SLUGS = ("korrespondenten", "dokumenttypen", "tags")


class _Bestand(FakeStammdaten):
    """FakeStammdaten mit abschaltbarem Lesen der Tags (Paperless-Fehler 500)."""

    def __init__(self) -> None:
        super().__init__()
        self.broken_tags = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.broken_tags and request.url.path == "/api/tags/" and request.method == "GET":
            return httpx.Response(500)
        return super().__call__(request)


def _bestand() -> _Bestand:
    fake = _Bestand()
    fake.add("correspondent", 1, "Telekom")
    fake.add("correspondent", 2, "Telekom Deutschland GmbH")
    fake.add("document_type", 1, "Rechnung")
    fake.add("document_type", 2, "Rechnungen")
    fake.add("document_type", 3, "Vertrag")
    fake.add("document_type", 4, "Verträge")
    fake.add("tag", 1, "rewe", color="#ff0000")
    fake.add("tag", 2, "rewe\n\nWait", color="#00ff00")
    fake.add("tag", 3, "Eingang", is_inbox_tag=True, color="rot; x")
    fake.add("tag", 4, "Eingang neu", is_inbox_tag=True)
    fake.add("tag", 5, "Versicherung")
    fake.add("tag", 6, "KFZ", parent=5)
    fake.add("tag", 7, "Auto")
    fake.doc(1, document_type=1, tags=[2])  # nur das wegfallende Tag
    fake.doc(2, document_type=2, tags=[1, 2])  # beide Tags
    fake.doc(3, document_type=2, tags=[1])
    fake.doc(4, document_type=3, tags=[7])
    return fake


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


def _main(html: str) -> str:
    """Nur der Inhalt der Seite, ohne Navigation."""
    return html[html.index('class="merge-page"'):]


def _gruppen(html: str) -> list[str]:
    return re.findall(r'<section class="merge-group" data-group="([\d,]+)"', html)


def _gruppe(html: str, key: str) -> str:
    return re.search(rf'<section class="merge-group" data-group="{key}".*?</section>', html, re.S).group(0)  # noqa: E501


# ---- Routen je Art, Weiterleitungen, 404 --------------------------------------------------


def test_wurzel_leitet_auf_korrespondenten_und_jede_art_hat_eine_seite_mit_reitern(env):
    c, _, _ = env
    resp = c.get(ROOT)
    assert resp.status_code in (301, 302, 307) and resp.headers["location"] == f"{ROOT}/korrespondenten"  # noqa: E501
    for slug in SLUGS:
        html = c.get(f"{ROOT}/{slug}").text
        for other in SLUGS:
            assert f'href="{ROOT}/{other}"' in html
        assert f'href="{ROOT}/{slug}" aria-current="page"' in html
        assert f'action="{ROOT}/{slug}/suchen"' in html
        assert "Noch keine Suche" in html and "Noch keine Zusammenführung" in html


def test_unbekannte_art_ergibt_404_bei_allen_routen(env):
    c, _, _ = env
    assert c.get(f"{ROOT}/farben").status_code == 404
    assert c.get(f"{ROOT}/farben/zusammenfuehren?target=1&source=2").status_code == 404
    for path in ("suchen", "zusammenfuehren", "ablehnen", "ablehnungen/1,2/zuruecknehmen",
                 "protokoll/1/rueckgaengig"):  # fmt: skip
        resp = c.post(f"{ROOT}/farben/{path}", data={"target": "1", "bestaetigt": "1"})
        assert resp.status_code == 404, path


def test_ohne_archiv_alle_neuen_routen_404(tmp_path, monkeypatch):
    _setup_test_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("PAPERLESS_URL", "")
    monkeypatch.setenv("PAPERLESS_TOKEN", "")
    app.config.get_settings.cache_clear()
    importlib.reload(app.main)
    with TestClient(app.main.app, follow_redirects=False) as c:
        assert c.get(ROOT).status_code == 404
        for slug in SLUGS:
            assert c.get(f"{ROOT}/{slug}").status_code == 404
            assert c.get(f"{ROOT}/{slug}/zusammenfuehren?target=1&source=2").status_code == 404
            for path in ("suchen", "zusammenfuehren", "ablehnen", "protokoll/1/rueckgaengig"):
                assert c.post(f"{ROOT}/{slug}/{path}", data={"target": "1"}).status_code == 404


def test_archiv_verlinkt_stammdaten(env, monkeypatch):
    from test_archiv import _stub_archive

    c, _, _ = env
    _stub_archive(monkeypatch)
    html = c.get("/archiv").text
    assert 'href="/archiv/stammdaten"' in html and "Stammdaten zusammenführen" in html


# ---- Suche und Protokoll je Art ----------------------------------------------------------


def test_jede_art_sucht_und_zeigt_nur_eigene_kandidaten(env):
    c, _, _ = env
    for slug in SLUGS:
        resp = c.post(f"{ROOT}/{slug}/suchen")
        assert resp.status_code == 303 and resp.headers["location"] == f"{ROOT}/{slug}?ergebnis=suche"  # noqa: E501
    korr = _main(c.get(f"{ROOT}/korrespondenten").text)
    dok = _main(c.get(f"{ROOT}/dokumenttypen").text)
    tags = _main(c.get(f"{ROOT}/tags").text)
    assert "Telekom Deutschland GmbH" in korr and "Rechnungen" not in korr and "rewe" not in korr
    assert "Rechnungen" in dok and "Telekom" not in dok and "rewe" not in dok
    assert "rewe" in tags and "Telekom" not in tags and "Rechnungen" not in tags


def test_tag_suche_findet_namen_mit_zeilenumbruch_und_zeigt_ihn_sicher(env):
    c, service, fake = env
    fake.add("tag", 8, "<b>x</b>")
    fake.add("tag", 9, "<i>y</i>")
    c.post(f"{ROOT}/tags/suchen")
    run = service.last_run(kind="tag")
    service.store_run([*run.groups, CandidateGroup([8, 9], "name")], "aus", None, kind="tag")
    html = c.get(f"{ROOT}/tags").text
    assert "1,2" in _gruppen(html)
    gruppe = _gruppe(html, "1,2")
    assert "rewe ⏎ Wait" in gruppe and "rewe\n\nWait" not in gruppe
    assert "<b>x</b>" not in html and "&lt;b&gt;x&lt;/b&gt;" in html
    assert "<i>y</i>" not in html


def test_protokoll_und_merkliste_sind_je_art_getrennt(env):
    c, service, _ = env
    c.post(f"{ROOT}/dokumenttypen/zusammenfuehren", data={"target": "4", "source": "3", "bestaetigt": "1"})  # noqa: E501
    assert "Vertrag" not in c.get(f"{ROOT}/tags").text
    assert 'data-merge-id="1"' in c.get(f"{ROOT}/dokumenttypen").text
    assert 'data-merge-id="1"' not in c.get(f"{ROOT}/tags").text
    assert 'data-merge-id="1"' not in c.get(f"{ROOT}/korrespondenten").text
    c.post(f"{ROOT}/tags/ablehnen", data={"gruppe": ["1", "2"]})
    assert len(service.rejections(kind="tag")) == 1 and service.rejections() == []
    assert c.post(f"{ROOT}/dokumenttypen/ablehnungen/1,2/zuruecknehmen").status_code == 404
    assert c.post(f"{ROOT}/tags/ablehnungen/1,2/zuruecknehmen").status_code == 303


def test_rueckgaengig_nur_unter_der_eigenen_art(env):
    c, _, fake = env
    c.post(f"{ROOT}/dokumenttypen/zusammenfuehren", data={"target": "4", "source": "3", "bestaetigt": "1"})  # noqa: E501
    for slug in ("korrespondenten", "tags"):
        assert c.post(f"{ROOT}/{slug}/protokoll/1/rueckgaengig").status_code == 404, slug
    assert 3 not in fake.items["document_type"]  # nichts wurde angefasst
    resp = c.post(f"{ROOT}/dokumenttypen/protokoll/1/rueckgaengig")
    assert resp.status_code == 303
    assert resp.headers["location"] == f"{ROOT}/dokumenttypen?ergebnis=rueckgaengig&id=1"
    assert "Rückgängig gemacht: 1 Einträge" in c.get(resp.headers["location"]).text
    # Die Meldung nennt nichts, wenn die ID zu einer anderen Art gehört.
    assert "Rückgängig gemacht" not in c.get(f"{ROOT}/tags?ergebnis=rueckgaengig&id=1").text


# ---- Geschützte Einträge ------------------------------------------------------------------


def test_geschuetzter_dokumenttyp_ist_gekennzeichnet_und_bleibt_vorbelegt(env):
    c, service, _ = env
    # "Rechnung" ist von Lector verwendet; der KI-Vorschlag will "Rechnungen" behalten.
    service.store_run(
        [CandidateGroup([1, 2], "both", verdict="gleich", confidence=0.9, keep_id=2)],
        "ok", None, kind="document_type",
    )  # fmt: skip
    html = c.get(f"{ROOT}/dokumenttypen").text
    assert 'id="merge-lector-entries"' in html and "„Rechnung“ (Dokumenttyp für Rechnungen)" in html
    gruppe = _gruppe(html, "1,2")
    assert gruppe.count("von Lector verwendet") == 1
    assert 'name="target" value="1" checked' in gruppe  # geschützt: bleibt
    assert 'name="target" value="2" checked' not in gruppe
    assert not re.search(r'name="source" value="1" checked', gruppe)  # nicht vorausgewählt
    assert re.search(r'name="source" value="2" checked', gruppe)  # der andere schon (gleich)


def test_geschuetztes_tag_wird_bleibender_eintrag_und_als_quelle_abgelehnt(env):
    c, service, fake = env
    fake.add("tag", 10, "überwiesen")
    fake.add("tag", 11, "Ueberwiesen")
    service.store_run(
        [CandidateGroup([10, 11], "name", verdict="gleich", keep_id=11)], "aus", None, kind="tag"
    )
    gruppe = _gruppe(c.get(f"{ROOT}/tags").text, "10,11")
    assert 'name="target" value="10" checked' in gruppe and "von Lector verwendet" in gruppe
    assert "Wahrscheinlich dasselbe" in gruppe and "Organisation" not in gruppe
    resp = c.post(f"{ROOT}/tags/zusammenfuehren", data={"target": "11", "source": "10", "bestaetigt": "1"})  # noqa: E501
    assert resp.status_code == 409 and "wird von Lector verwendet" in resp.text
    resp = c.get(f"{ROOT}/tags/zusammenfuehren?target=11&source=10")
    assert resp.status_code == 409 and "Tag für überwiesene Rechnungen" in resp.text
    assert 10 in fake.items["tag"] and fake.writes() == []


# ---- Tags: Details, Rückfrage, Hinweise ---------------------------------------------------


def test_tag_zeilen_zeigen_farbe_ober_tag_und_posteingang(env):
    c, service, _ = env
    service.store_run(
        [CandidateGroup([1, 2], "name"), CandidateGroup([3, 4], "name"), CandidateGroup([6, 7], "name")],  # noqa: E501
        "aus", None, kind="tag",
    )  # fmt: skip
    html = c.get(f"{ROOT}/tags").text
    assert 'style="background-color: #ff0000"' in _gruppe(html, "1,2")
    assert 'style="background-color: #00ff00"' in _gruppe(html, "1,2")
    posteingang = _gruppe(html, "3,4")
    assert posteingang.count("Posteingang</span>") == 2
    assert "style=" not in posteingang  # "rot; x" ist keine gültige Farbe und entfällt
    assert "Ober-Tag „Versicherung“" in _gruppe(html, "6,7")
    assert "merge-dot" not in _gruppe(html, "6,7")


def test_rueckfrage_tags_zeigt_details_hinweise_und_richtige_zahl_danach(env):
    c, _, fake = env
    # Ziel "rewe" (Dok. 2, 3), Quelle "rewe\n\nWait" (Dok. 1, 2): Dokument 2 trägt beide.
    html = c.get(f"{ROOT}/tags/zusammenfuehren?target=1&source=2").text
    flat = re.sub(r"\s+", " ", html)
    assert "hat dieser Eintrag 3 Dokumente" in flat  # nicht 4
    assert "<strong>1</strong> Dokument auf" in flat
    assert "rewe ⏎ Wait" in html and "rewe\n\nWait" not in html
    assert 'style="background-color: #00ff00"' in html
    # Ziel mit Ober-Tag: Hinweis, dass Paperless die Ober-Tags mit anhängt.
    html = c.get(f"{ROOT}/tags/zusammenfuehren?target=6&source=7").text
    assert 'id="merge-notes"' in html and "„Versicherung“" in html and "mit an" in html
    assert "Ober-Tag „Versicherung“" in html
    html = c.get(f"{ROOT}/tags/zusammenfuehren?target=3&source=4").text
    assert "Posteingang</span>" in html
    assert fake.writes() == []


def test_rueckfrage_fehler_je_art_auf_status(env):
    c, _, fake = env
    # Quelle mit Unter-Tags und Posteingang in Nicht-Posteingang: Konflikt, 409.
    resp = c.get(f"{ROOT}/tags/zusammenfuehren?target=7&source=5")
    assert resp.status_code == 409 and "Unter-Tags" in resp.text
    resp = c.get(f"{ROOT}/tags/zusammenfuehren?target=7&source=3")
    assert resp.status_code == 409 and "Posteingangs-Tag" in resp.text
    # Nicht mehr vorhanden: 409. Paperless-Fehler: 502. Keine Rechte: 403.
    assert c.get(f"{ROOT}/tags/zusammenfuehren?target=7&source=99").status_code == 409
    fake.broken_tags = True
    resp = c.get(f"{ROOT}/tags/zusammenfuehren?target=7&source=1")
    assert resp.status_code == 502 and "Tags lesen" in resp.text
    fake.broken_tags = False
    fake.superuser = False
    resp = c.post(f"{ROOT}/dokumenttypen/zusammenfuehren", data={"target": "4", "source": "3", "bestaetigt": "1"})  # noqa: E501
    assert resp.status_code == 403 and "Paperless-Superuser" in resp.text


# ---- Tags: Ausführen und Rückgängig-Ergebnis ----------------------------------------------


def test_tags_zusammenfuehren_und_rueckgaengig_zeigt_hinweise(env):
    c, _, fake = env
    resp = c.post(f"{ROOT}/tags/zusammenfuehren", data={"target": "1", "source": "2", "bestaetigt": "1"})  # noqa: E501
    assert resp.status_code == 303 and resp.headers["location"] == f"{ROOT}/tags?ergebnis=zusammengefuehrt&id=1"  # noqa: E501
    html = c.get(resp.headers["location"]).text
    assert "Zusammengeführt: „rewe ⏎ Wait“ in „rewe“" in html
    assert fake.docs[1]["tags"] == {1} and 2 not in fake.items["tag"]
    # Das bleibende Tag bekommt inzwischen ein Unter-Tag: Abnehmen wird übersprungen.
    fake.add("tag", 50, "rewe-bio", parent=1)
    resp = c.post(f"{ROOT}/tags/protokoll/1/rueckgaengig")
    assert resp.status_code == 303
    html = c.get(resp.headers["location"]).text
    assert "Rückgängig gemacht: 1 Einträge wiederhergestellt, 2 Dokumente zurückgehängt." in html
    assert "Nicht abgenommen bei: #1." in html
    assert "hat inzwischen Unter-Tags" in html and "Ober-Tags, die Paperless" in html
    row = re.search(r'<tr data-merge-id="1">.*?</tr>', html, re.S).group(0)
    assert "Nicht abgenommen bei 1 Dokument: 1" in re.sub(r"\s+", " ", row)
    assert "/rueckgaengig" not in row


# ---- Dienst: Zahl "danach" bei Tags -------------------------------------------------------


async def test_vorschau_tags_zaehlt_dokumente_mit_beiden_tags_nur_einmal(tmp_path):
    fake = _bestand()
    service, _, _ = make_service(tmp_path, fake)
    prev = await service.preview(1, [2], kind="tag")
    assert prev.target.document_count == 2 and prev.sources[0].document_count == 2
    assert prev.documents_to_move == 1 and prev.target_total_after == 3
    # Zwei Quellen mit demselben Dokument zählen es einmal.
    fake.doc(5, tags=[2, 7])
    fake.doc(6, tags=[7])
    prev = await service.preview(1, [2, 7], kind="tag")
    assert prev.target_total_after == len({d for d, v in fake.docs.items() if v["tags"] & {1, 2, 7}})  # noqa: E501
    assert prev.target_total_after == 6
    # Dokumenttypen bleiben unverändert (Summe).
    prev = await service.preview(2, [3], kind="document_type")
    assert prev.target_total_after == 3 and prev.kind == "document_type"
    assert TAG.key == "tag"
