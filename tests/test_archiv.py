"""Tests des Archivs (Change dokument-archiv): Client-Filter, Archivseite mit Namen und Herkunft,
Routen, Seitenleiste und Navigation. Paperless ist durch ``httpx.MockTransport`` bzw. einen
Stub von ``PaperlessSync.list_archive`` ersetzt."""

from __future__ import annotations

import importlib
import re
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from test_web import _fake_document_view, _setup_test_environment

import app.config
import app.main
from app import paperless_sync as ps
from app.config import Settings
from app.models import ArchivePage, ArchiveRow, PaperlessLink
from app.paperless import PaperlessClient
from app.paperless_sync import PaperlessSync
from app.repository import Repository

BASE = "http://paperless.invalid"


def _client(handler) -> PaperlessClient:
    client = PaperlessClient(BASE, "token")
    client._client = httpx.AsyncClient(base_url=BASE, transport=httpx.MockTransport(handler))
    return client


def _page(items, count=None):
    return httpx.Response(
        200, json={"count": len(items) if count is None else count, "next": None, "results": items}
    )


def _item(doc_id, **extra):
    return {
        "id": doc_id,
        "title": f"Beleg {doc_id}",
        "content": "",
        "correspondent": None,
        "document_type": None,
        "tags": [],
        "custom_fields": [],
        "created": "2026-03-04",
        **extra,
    }


# ---- 1.1 Client: Filter und Sortierung ------------------------------------------------


async def _query_params(**kwargs) -> dict[str, str]:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return _page([])

    async with _client(handler) as client:
        await client.search_documents(**kwargs)
    return seen


async def test_search_without_filters_keeps_previous_params():
    params = await _query_params(page=2, page_size=50, query="x")
    assert params == {"page": "2", "page_size": "50", "ordering": "-created", "query": "x"}


async def test_search_passes_every_filter_through():
    params = await _query_params(
        correspondent_id=4,
        document_type_id=3,
        tag_ids=[1, 2],
        created_from="2026-01-01",
        created_to="2026-02-28",
        ordering="title",
    )
    assert params["correspondent__id__in"] == "4"
    assert params["document_type__id__in"] == "3"
    assert params["tags__id__all"] == "1,2"
    assert params["created__date__gte"] == "2026-01-01"
    assert params["created__date__lte"] == "2026-02-28"
    assert params["ordering"] == "title"


@pytest.mark.parametrize("ordering", ps.ARCHIVE_SORTS)
async def test_search_allows_archive_orderings(ordering):
    assert (await _query_params(ordering=ordering))["ordering"] == ordering


async def test_search_single_filters_do_not_leak_into_each_other():
    params = await _query_params(correspondent_id=4)
    assert "document_type__id__in" not in params and "tags__id__all" not in params
    assert "created__date__gte" not in params and "created__date__lte" not in params


# ---- 1.2 Archivseite laden --------------------------------------------------------------


def _sync(tmp_path, handler) -> PaperlessSync:
    sync = PaperlessSync(
        Settings(PAPERLESS_URL=BASE, PAPERLESS_TOKEN="token"), Repository(tmp_path / "t.db")
    )
    sync._paperless = lambda: _client(handler)  # type: ignore[method-assign]
    return sync


def _names_handler(documents, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/correspondents/":
            return _page([{"id": 4, "name": "Telekom"}, {"id": 5, "name": "Allianz"}])
        if path == "/api/document_types/":
            return _page([{"id": 3, "name": "Rechnung"}])
        if path == "/api/tags/":
            return _page([{"id": 1, "name": "Auto"}, {"id": 2, "name": "Versicherung"}])
        if path == "/api/documents/":
            if seen is not None:
                seen.append(dict(request.url.params))
            return _page(documents)
        return httpx.Response(404)

    return handler


async def test_archive_page_resolves_names_and_origin(tmp_path):
    docs = [
        _item(10, correspondent=4, document_type=3, tags=[1, 2]),
        _item(11),
        _item(12, correspondent=5),
    ]
    sync = _sync(tmp_path, _names_handler(docs))
    # Dokument 10 lief durch Lector (zweimal: der jüngere Vorgang zählt), 11 und 12 nicht.
    older = sync.repo.create_document(original_filename="a.pdf", source_path="/a.pdf")
    newer = sync.repo.create_document(original_filename="b.pdf", source_path="/b.pdf")
    for doc_id in (older, newer):
        sync.repo.set_paperless_link(doc_id, PaperlessLink.LINKED, paperless_id=10)
    result = await sync.list_archive()
    by_id = {r.paperless_id: r for r in result.rows}
    assert by_id[10].correspondent == "Telekom"
    assert by_id[10].document_type == "Rechnung"
    assert by_id[10].tags == ["Auto", "Versicherung"]
    assert by_id[10].lector_document_id == newer
    assert by_id[11].lector_document_id is None
    assert by_id[12].correspondent == "Allianz" and by_id[12].tags == []
    # Auswahllisten nach Namen sortiert, mit IDs.
    assert result.correspondents == [(5, "Allianz"), (4, "Telekom")]
    assert result.tags == [(1, "Auto"), (2, "Versicherung")]


async def test_archive_drops_unknown_ids_and_sort(tmp_path):
    seen: list[dict] = []
    sync = _sync(tmp_path, _names_handler([], seen))
    result = await sync.list_archive(
        correspondent=999, document_type=999, tag_ids=[1, 999], sort="kaputt"
    )
    params = seen[-1]
    assert "correspondent__id__in" not in params and "document_type__id__in" not in params
    assert params["tags__id__all"] == "1"
    assert params["ordering"] == "-created"
    assert (result.correspondent, result.document_type, result.tag_ids, result.sort) == (
        None,
        None,
        [1],
        "-created",
    )


async def test_unknown_filter_ids_do_not_reload_name_lists(tmp_path):
    """Erfundene IDs aus der Adresse dürfen keinen Abruf bei Paperless erzwingen."""
    calls: list[str] = []
    base_handler = _names_handler([])

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return base_handler(request)

    sync = _sync(tmp_path, handler)
    await sync.list_archive()
    before = calls.count("/api/correspondents/")
    for fake in (1001, 1002, 1003):
        await sync.list_archive(correspondent=fake, document_type=fake, tag_ids=[fake])
    assert calls.count("/api/correspondents/") == before
    assert calls.count("/api/tags/") == before
    assert not sync._name_misses


async def test_archive_falls_back_to_first_page_beyond_the_end(tmp_path):
    pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/documents/":
            pages.append(request.url.params["page"])
            if request.url.params["page"] != "1":
                return httpx.Response(404, json={"detail": "Ungültige Seite."})
            return _page([_item(1)], count=1)
        return _page([])

    sync = _sync(tmp_path, handler)
    result = await sync.list_archive(page=7)
    assert pages == ["7", "1"] and result.page == 1 and len(result.rows) == 1


# ---- 2.x Web ----------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    _setup_test_environment(monkeypatch, tmp_path)
    app.config.get_settings.cache_clear()
    importlib.reload(app.main)
    _fake_document_view(monkeypatch)
    with TestClient(app.main.app) as c:
        yield c, app.main.app


def _stub_archive(monkeypatch, rows=None, *, count=None, total_pages=1, page=1):
    calls: list[dict] = []
    rows = (
        [
            ArchiveRow(31, "Kündigung Telekom", "Telekom", "Brief", ["Auto", "Vertrag"],
                       datetime(2026, 3, 4, tzinfo=UTC), lector_document_id=9),
            ArchiveRow(32, "Mail-Rechnung", None, None, [], datetime(2026, 3, 5, tzinfo=UTC)),
        ]
        if rows is None
        else rows
    )  # fmt: skip

    async def fake(self, **kwargs):
        calls.append(kwargs)
        corr = kwargs["correspondent"] if kwargs["correspondent"] in (4,) else None
        return ArchivePage(
            rows=rows,
            count=len(rows) if count is None else count,
            page=page,
            total_pages=total_pages,
            correspondents=[(4, "Telekom")],
            document_types=[(3, "Brief")],
            tags=[(1, "Auto"), (2, "Vertrag")],
            correspondent=corr,
            document_type=kwargs["document_type"] if kwargs["document_type"] == 3 else None,
            tag_ids=[t for t in kwargs["tag_ids"] if t in (1, 2)],
            sort=kwargs["sort"] if kwargs["sort"] in ps.ARCHIVE_SORTS else "-created",
        )

    monkeypatch.setattr(PaperlessSync, "list_archive", fake)
    return calls


def _row(html: str, row_id: int) -> str:
    return re.search(rf'<tr data-row-id="{row_id}"[^>]*>', html).group(0)


def _panel(html: str) -> str:
    m = re.search(r'<aside id="panel".*?</aside>', html, re.S)
    return m.group(0) if m else ""


def test_archive_lists_documents_with_names_origin_and_panel_attributes(client, monkeypatch):
    c, _ = client
    _stub_archive(monkeypatch)
    resp = c.get("/archiv")
    assert resp.status_code == 200
    html = resp.text
    assert "2 Dokumente" in html
    row = _row(html, 31)
    assert 'data-panel-url="/fragment/paperless/31"' in row
    assert 'data-page-url="/paperless/31"' in row
    assert '<a href="/paperless/31">Kündigung Telekom</a>' in html  # ohne JavaScript
    assert "Telekom" in html and "Vertrag" in html
    assert 'href="/documents/9"' in html and html.count("Aus Lector") == 1
    assert "has-panel" not in html and " hidden>" in html


def test_archive_passes_search_and_filters_and_ignores_invalid_values(client, monkeypatch):
    c, _ = client
    calls = _stub_archive(monkeypatch)
    c.get(
        "/archiv",
        params=[
            ("q", " Kündigung "), ("korrespondent", "4"), ("typ", "abc"), ("tag", "1"),
            ("tag", "2"), ("tag", "x"), ("von", "2026-01-01"), ("bis", "31.12.2026"),
            ("sort", "title"), ("page", "kaputt"),
        ],
    )  # fmt: skip
    call = calls[-1]
    assert call["query"] == "Kündigung"
    assert call["correspondent"] == 4 and call["document_type"] is None
    assert call["tag_ids"] == [1, 2]
    assert call["created_from"] == "2026-01-01" and call["created_to"] is None
    assert call["sort"] == "title" and call["page"] == 1


def test_archive_filter_form_keeps_state_and_offers_reset(client, monkeypatch):
    c, _ = client
    _stub_archive(monkeypatch)
    html = c.get("/archiv", params=[("q", "Kündigung"), ("korrespondent", "4"),
                                    ("tag", "1"), ("tag", "2")]).text  # fmt: skip
    assert 'value="Kündigung"' in html
    assert re.search(r'<option value="4"\s+selected>', html)
    assert html.count("checked") == 2
    assert 'href="/archiv">Filter zurücksetzen' in html
    unfiltered = c.get("/archiv").text
    assert "Filter zurücksetzen" not in unfiltered


def test_archive_empty_result_shows_hint_with_reset(client, monkeypatch):
    c, _ = client
    _stub_archive(monkeypatch, rows=[], count=0)
    html = c.get("/archiv", params={"q": "zzz"}).text
    assert "Keine Dokumente gefunden." in html
    assert html.count('href="/archiv">Filter zurücksetzen') == 2  # Formular und Leerhinweis
    plain = c.get("/archiv").text
    assert "Keine Dokumente gefunden." in plain and "Filter zurücksetzen" not in plain


def test_archive_paging_keeps_filters_in_links(client, monkeypatch):
    c, _ = client
    _stub_archive(monkeypatch, count=120, total_pages=3, page=2)
    html = c.get("/archiv", params=[("q", "a b"), ("tag", "1"), ("tag", "2"), ("page", "2")]).text
    assert "Seite 2 / 3" in html and "120 Dokumente" in html
    nav = re.search(r'<nav class="pager">.*?</nav>', html, re.S).group(0)
    assert "q=a+b&amp;tag=1&amp;tag=2&amp;page=1" in nav
    assert "q=a+b&amp;tag=1&amp;tag=2&amp;page=3" in nav
    frag = re.search(r'data-fragment="([^"]+)"', html).group(1)
    assert frag.startswith("/fragment/archiv?q=a+b&amp;tag=1&amp;tag=2") and frag.endswith("page=2")


def test_archive_opens_panel_from_doc_and_keeps_filters(client, monkeypatch):
    c, _ = client
    _stub_archive(monkeypatch)
    html = c.get("/archiv", params={"q": "Kündigung", "doc": 32}).text
    assert 'class="container has-panel"' in html
    assert "Dokument 32" in _panel(html)
    assert 'aria-current="true"' in _row(html, 32)
    assert "aria-current" not in _row(html, 31)
    assert 'value="Kündigung"' in html
    # Ohne Leiste: unbekannte ID lässt sie zu, die Liste bleibt.
    unknown = c.get("/archiv", params={"doc": 404404}).text
    assert "has-panel" not in unknown and "Kündigung Telekom" in unknown


def test_archive_fragment_returns_only_rows(client, monkeypatch):
    c, _ = client
    _stub_archive(monkeypatch)
    resp = c.get("/fragment/archiv", params={"doc": 31})
    assert resp.status_code == 200
    assert "<html" not in resp.text and _row(resp.text, 31) and "Mail-Rechnung" in resp.text
    assert 'aria-current="true"' in _row(resp.text, 31)


def test_archive_is_not_found_without_paperless(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(PaperlessSync, "view_enabled", property(lambda self: False))
    assert c.get("/archiv").status_code == 404
    assert c.get("/fragment/archiv").status_code == 404


def test_archive_reports_unreachable_paperless(client, monkeypatch):
    c, _ = client

    async def boom(self, **kwargs):
        raise httpx.ConnectError("nein")

    monkeypatch.setattr(PaperlessSync, "list_archive", boom)
    resp = c.get("/archiv")
    assert resp.status_code == 503 and "Paperless ist derzeit nicht erreichbar" in resp.text
    assert c.get("/").status_code == 200  # der Eingang bleibt nutzbar
    frag = c.get("/fragment/archiv")
    assert frag.status_code == 503 and 'class="alert"' in frag.text


def test_navigation_shows_eingang_and_archiv_only_with_paperless(client, monkeypatch):
    c, _ = client
    html = c.get("/").text
    nav = re.search(r'<nav class="topnav">.*?</nav>', html, re.S).group(0)
    assert ">Eingang</a>" in nav and ">Archiv</a>" in nav and ">Dokumente</a>" not in nav
    assert "<title>Eingang — Lector</title>" in html
    monkeypatch.setattr(PaperlessSync, "view_enabled", property(lambda self: False))
    nav_off = re.search(r'<nav class="topnav">.*?</nav>', c.get("/").text, re.S).group(0)
    assert ">Eingang</a>" in nav_off and "Archiv" not in nav_off


def test_fragment_carries_count_for_the_counter(client, monkeypatch):
    """Nach Löschen oder Bearbeiten lädt app.js nur die Zeilen nach; der Zähler darüber liest
    die Trefferzahl aus dem Fragment (metadaten-pflege, Abnahme)."""
    c, _ = client
    _stub_archive(monkeypatch, count=5)
    assert "<!-- archive-count:5 -->" in c.get("/fragment/archiv").text
    assert 'id="archive-count"' in c.get("/archiv").text
