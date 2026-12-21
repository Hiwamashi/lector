"""Tests der Schreibaufrufe des Paperless-Clients (Change metadaten-pflege): PATCH,
Stammdaten anlegen, Notiz und Dokument löschen, Feldfehler. Paperless ist durch
``httpx.MockTransport`` ersetzt."""

from __future__ import annotations

import json

import httpx
import pytest

from app.paperless import PaperlessClient, PaperlessFieldError

BASE = "http://paperless.invalid"


def _client(handler) -> PaperlessClient:
    client = PaperlessClient(BASE, "token")
    client._client = httpx.AsyncClient(base_url=BASE, transport=httpx.MockTransport(handler))
    return client


def _doc_json(**extra) -> dict:
    return {"id": 7, "title": "Beleg", "modified": "2026-03-05T10:00:00+01:00", **extra}


async def test_patch_document_sendet_payload_und_liest_modified():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_doc_json(title="Neu"))

    doc = await _client(handler).patch_document(7, {"title": "Neu", "correspondent": None})
    assert seen["method"] == "PATCH"
    assert seen["path"] == "/api/documents/7/"
    assert seen["body"] == {"title": "Neu", "correspondent": None}
    assert doc.title == "Neu"
    assert doc.modified == "2026-03-05T10:00:00+01:00"


async def test_patch_document_400_wird_feldfehler():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "archive_serial_number": ["Dieser Wert ist bereits vergeben.", "zweite"],
                "non_field_errors": ["Allgemein"],
            },
        )

    with pytest.raises(PaperlessFieldError) as exc:
        await _client(handler).patch_document(7, {"archive_serial_number": 5})
    assert exc.value.errors == {
        "archive_serial_number": "Dieser Wert ist bereits vergeben.",
        "non_field_errors": "Allgemein",
    }


async def test_feldfehler_ohne_json_landet_unter_all():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="x" * 500)

    with pytest.raises(PaperlessFieldError) as exc:
        await _client(handler).patch_document(7, {"title": "a"})
    assert exc.value.errors == {"__all__": "x" * 200}


@pytest.mark.parametrize("status", [403, 404, 500])
async def test_patch_document_andere_fehler_sind_http_fehler(status):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"detail": "nein"})

    with pytest.raises(httpx.HTTPStatusError):
        await _client(handler).patch_document(7, {"title": "a"})


@pytest.mark.parametrize(
    ("methode", "pfad"),
    [
        ("create_correspondent", "/api/correspondents/"),
        ("create_document_type", "/api/document_types/"),
        ("create_tag", "/api/tags/"),
    ],
)
async def test_stammdaten_anlegen_ohne_automatik(methode, pfad):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": 42, "name": "Neu"})

    new_id = await getattr(_client(handler), methode)("Neu")
    assert new_id == 42
    assert seen["method"] == "POST"
    assert seen["path"] == pfad
    assert seen["body"] == {"name": "Neu", "matching_algorithm": 0}


async def test_anlegen_400_wird_feldfehler():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"name": ["Name existiert bereits."]})

    with pytest.raises(PaperlessFieldError) as exc:
        await _client(handler).create_tag("Doppelt")
    assert exc.value.errors == {"name": "Name existiert bereits."}


async def test_delete_note_nutzt_id_als_query():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["query"] = dict(request.url.params)
        return httpx.Response(200, json=[])

    await _client(handler).delete_note(7, 13)
    assert seen == {"method": "DELETE", "path": "/api/documents/7/notes/", "query": {"id": "13"}}


async def test_delete_document():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        return httpx.Response(204)

    await _client(handler).delete_document(7)
    assert seen == {"method": "DELETE", "path": "/api/documents/7/"}


async def test_delete_document_403_ist_http_fehler():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "verboten"})

    with pytest.raises(httpx.HTTPStatusError):
        await _client(handler).delete_document(7)


async def test_get_document_liest_modified():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_doc_json())

    doc = await _client(handler).get_document(7)
    assert doc.modified == "2026-03-05T10:00:00+01:00"


async def test_note_entries_tragen_id():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {"id": 3, "note": "mit", "created": "2026-03-01", "user": None},
                {"note": "ohne", "created": None},
            ],
        )

    notes = await _client(handler).get_note_entries(7)
    assert [n.id for n in notes] == [3, None]
    assert notes[0].text == "mit"
