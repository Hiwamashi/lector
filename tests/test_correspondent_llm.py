"""KI-Bewertung der Korrespondenten-Kandidaten (app/correspondent_llm.py)."""

import json

import httpx
import pytest

from app.correspondent_candidates import CorrEntry
from app.correspondent_llm import MAX_ENTRIES, CorrespondentRater, CorrespondentRaterError

ENTRIES = [
    CorrEntry(1, "Telekom", 12),
    CorrEntry(2, "Telekom Deutschland GmbH", 30),
    CorrEntry(3, "DB Fernverkehr", 4),
    CorrEntry(4, "Deutsche Bahn AG", 9),
    CorrEntry(5, "Müller GmbH", 2),
]


def _grp(ids, verdict="gleich", confidence=0.9, reason="r", keep_id=None):
    return {
        "ids": ids,
        "verdict": verdict,
        "confidence": confidence,
        "reason": reason,
        "keep_id": keep_id,
    }


def _tool_response(groups):
    block = {"type": "tool_use", "name": "report_groups", "input": {"groups": groups}}
    return httpx.Response(200, json={"content": [block]})


def _rater(responses, monkeypatch=None):
    """Transport liefert die Antworten der Reihe nach; Anfragen werden mitgeschrieben."""
    sent: list[dict] = []
    calls = {"n": 0}

    def handler(request):
        sent.append(json.loads(request.content))
        item = responses[min(calls["n"], len(responses) - 1)]
        calls["n"] += 1
        if isinstance(item, Exception):
            raise item
        return item

    if monkeypatch is not None:

        async def no_sleep(_s):
            return None

        monkeypatch.setattr("asyncio.sleep", no_sleep)
    rater = CorrespondentRater("key", "model", transport=httpx.MockTransport(handler))
    return rater, sent, calls


async def test_bewertet_gruppe_und_schlaegt_weitere_vor():
    rater, sent, _ = _rater(
        [
            _tool_response(
                [
                    _grp([2, 1], confidence=0.95, reason="Marke", keep_id=2),
                    _grp([3, 4], confidence=0.8, reason="Abkürzung", keep_id=4),
                ]
            )
        ]
    )
    async with rater:
        out = await rater.rate(ENTRIES, [[1, 2]])
    assert [(g.ids, g.verdict, g.keep_id, g.source) for g in out] == [
        ([1, 2], "gleich", 2, "llm"),
        ([3, 4], "gleich", 4, "llm"),
    ]
    assert out[0].confidence == 0.95 and out[0].reason == "Marke"
    body = sent[0]
    assert body["tool_choice"] == {"type": "tool", "name": "report_groups"}
    assert body["tools"][0]["name"] == "report_groups"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}


async def test_verwirft_unbekannte_ids_kleine_gruppen_und_fremde_keep_id():
    rater, _, _ = _rater(
        [
            _tool_response(
                [
                    _grp([1, 99], confidence=1, keep_id=1),
                    _grp([3], confidence=1, keep_id=3),
                    _grp([2, 1, 99], verdict="boese", confidence=7, keep_id=5),
                    _grp([1, 2], confidence=0.1, reason="doppelt", keep_id=1),
                ]
            )
        ]
    )
    async with rater:
        out = await rater.rate(ENTRIES, [])
    assert len(out) == 1
    g = out[0]
    assert g.ids == [1, 2]
    assert g.verdict == "unsicher"  # unbekanntes Urteil
    assert g.confidence == 1.0  # auf 0..1 begrenzt
    assert g.keep_id is None  # 5 liegt außerhalb der Gruppe


async def test_fehler_status_wird_zu_rater_error(monkeypatch):
    rater, _, calls = _rater([httpx.Response(400)], monkeypatch)
    async with rater:
        with pytest.raises(CorrespondentRaterError):
            await rater.rate(ENTRIES, [[1, 2]])
    assert calls["n"] == 1


async def test_zeitueberschreitung_wird_zu_rater_error(monkeypatch):
    rater, _, calls = _rater([httpx.TimeoutException("zu langsam")], monkeypatch)
    async with rater:
        with pytest.raises(CorrespondentRaterError, match="Zeitüberschreitung"):
            await rater.rate(ENTRIES, [[1, 2]])
    assert calls["n"] == 3


async def test_wiederholt_bei_529(monkeypatch):
    rater, _, calls = _rater([httpx.Response(529), _tool_response([])], monkeypatch)
    async with rater:
        assert await rater.rate(ENTRIES, []) == []
    assert calls["n"] == 2


async def test_antwort_ohne_tool_aufruf_ist_fehler():
    rater, _, _ = _rater([httpx.Response(200, json={"content": [{"type": "text", "text": "hm"}]})])
    async with rater:
        with pytest.raises(CorrespondentRaterError):
            await rater.rate(ENTRIES, [])


def _zeilen(content):
    return [z for z in content.split("\n") if " | " in z and z[0].isdigit()]


async def test_sendet_nur_namen_ids_und_zahlen():
    rater, sent, _ = _rater([_tool_response([])])
    async with rater:
        await rater.rate(ENTRIES, [[1, 2]])
    body = sent[0]
    assert set(body) == {"model", "max_tokens", "system", "tools", "tool_choice", "messages"}
    assert len(body["messages"]) == 1
    content = body["messages"][0]["content"]
    assert _zeilen(content) == [f"{e.id} | {e.name} | {e.document_count}" for e in ENTRIES]
    assert "1, 2" in content


async def test_obergrenze_sendet_nur_gruppenmitglieder():
    viele = [CorrEntry(i, f"Firma {i} Nummer", 1) for i in range(1, MAX_ENTRIES + 2)]
    rater, sent, _ = _rater([_tool_response([])])
    async with rater:
        await rater.rate(viele, [[10, 11]])
    zeilen = _zeilen(sent[0]["messages"][0]["content"])
    assert [z.split(" | ")[0] for z in zeilen] == ["10", "11"]


async def test_bis_zur_obergrenze_wird_alles_gesendet():
    genau = [CorrEntry(i, f"Firma {i}", 1) for i in range(1, MAX_ENTRIES + 1)]
    rater, sent, _ = _rater([_tool_response([])])
    async with rater:
        await rater.rate(genau, [])
    assert len(_zeilen(sent[0]["messages"][0]["content"])) == MAX_ENTRIES


async def test_name_mit_zeilenumbruch_und_trennstrich_bleibt_eine_zeile():
    rater, sent, _ = _rater([_tool_response([])])
    async with rater:
        await rater.rate([CorrEntry(1, "A\nB | C", 3), CorrEntry(2, "D", 1)], [])
    assert "1 | A B / C | 3" in sent[0]["messages"][0]["content"]


async def test_weniger_als_zwei_eintraege_ruft_nicht_auf():
    rater, sent, _ = _rater([_tool_response([])])
    async with rater:
        assert await rater.rate([CorrEntry(1, "Solo", 1)], []) == []
    assert sent == []


def test_ohne_schluessel_fehler():
    with pytest.raises(CorrespondentRaterError):
        CorrespondentRater("", "model")
