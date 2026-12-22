"""Kandidaten und KI-Bewertung je Art (app/masterdata_candidates.py, app/masterdata_llm.py)."""

import json

import httpx
import pytest

from app import correspondent_candidates, correspondent_llm
from app.masterdata_candidates import CorrEntry, find_groups, normalize_name
from app.masterdata_llm import MasterdataRater, MasterdataRaterError


def _e(*names: str) -> list[CorrEntry]:
    return [CorrEntry(id=i, name=n, document_count=i * 10) for i, n in enumerate(names, start=1)]


def test_tag_mit_begruendungstext_bildet_namensgruppe():
    assert find_groups(_e("rewe", "rewe\n\nWait", "lebensmittel"), kind="tag") == [[1, 2]]


def test_zeilenumbruch_zaehlt_wie_leerraum():
    assert normalize_name("rewe\n\nWait", "tag") == "rewe wait"
    assert normalize_name("Stadtwerke\r\n Kiel\tAG") == "stadtwerke kiel"


def test_rechtsform_regel_nur_bei_korrespondenten():
    entries = _e("Stadtwerke Kiel", "Stadtwerke Kiel AG")
    assert find_groups(entries) == [[1, 2]]
    assert find_groups(entries, kind="correspondent") == [[1, 2]]
    assert normalize_name("Müller GmbH", "correspondent") == "müller"
    assert normalize_name("Müller GmbH", "tag") == "müller gmbh"
    assert normalize_name("Müller GmbH", "document_type") == "müller gmbh"
    # Ohne Rechtsform-Regel unterscheiden sich "AG" und "GmbH" als Wörter: keine Gruppe.
    assert find_groups(_e("Ab", "Ab GmbH"), kind="tag") == []
    assert find_groups(_e("Ab", "Ab GmbH")) == [[1, 2]]


def test_weiterleitungen_liefern_dieselben_objekte():
    from app import masterdata_candidates, masterdata_llm

    assert correspondent_candidates.find_groups is masterdata_candidates.find_groups
    assert correspondent_candidates.CorrEntry is masterdata_candidates.CorrEntry
    assert correspondent_llm.CorrespondentRaterError is masterdata_llm.MasterdataRaterError
    assert issubclass(correspondent_llm.CorrespondentRater, masterdata_llm.MasterdataRater)


# --- KI-Prompt je Art ---

ENTRIES = [CorrEntry(1, "rewe", 12), CorrEntry(2, "rewe\n\nWait | Grund", 3), CorrEntry(3, "x", 1)]


def _rater(kind):
    sent: list[dict] = []

    def handler(request):
        sent.append(json.loads(request.content))
        block = {"type": "tool_use", "name": "report_groups", "input": {"groups": []}}
        return httpx.Response(200, json={"content": [block]})

    return MasterdataRater("key", "model", httpx.MockTransport(handler), kind=kind), sent


@pytest.mark.parametrize(
    ("kind", "label", "marker"),
    [
        ("correspondent", "Korrespondenten", "Absender"),
        ("document_type", "Dokumenttypen", "Art von Dokument"),
        ("tag", "Tags", "Begründungstext"),
    ],
)
async def test_prompt_nennt_die_art(kind, label, marker):
    rater, sent = _rater(kind)
    async with rater:
        await rater.rate(ENTRIES, [[1, 2]])
    body = sent[0]
    assert body["messages"][0]["content"].startswith(f"{label} (id | Name | Dokumente):")
    assert marker in body["system"][0]["text"]
    assert label in body["tools"][0]["description"]
    assert body["tool_choice"] == {"type": "tool", "name": "report_groups"}


async def test_tag_prompt_grenzt_ab_und_nennt_keep_id():
    rater, sent = _rater("tag")
    async with rater:
        await rater.rate(ENTRIES, [])
    text = sent[0]["system"][0]["text"]
    assert "verschieden" in text and "lebensmittel" in text
    assert "keep_id" in text and "sauberen Namen" in text


async def test_nur_namen_ids_und_zahlen_und_zeilen_bleiben_einzeilig():
    rater, sent = _rater("tag")
    async with rater:
        await rater.rate(ENTRIES, [[1, 2]])
    body = sent[0]
    assert set(body) == {"model", "max_tokens", "system", "tools", "tool_choice", "messages"}
    content = body["messages"][0]["content"]
    zeilen = [z for z in content.split("\n") if " | " in z and z[0].isdigit()]
    assert zeilen == [
        '1 | "rewe" | 12',
        '2 | "rewe\\n\\nWait / Grund" | 3',
        '3 | "x" | 1',
    ]
    assert "1, 2" in content


async def test_korrespondent_prompt_bleibt_wie_bisher():
    rater, sent = _rater("correspondent")
    async with rater:
        await rater.rate(ENTRIES, [])
    assert "2 | rewe Wait / Grund | 3" in sent[0]["messages"][0]["content"]


def test_unbekannte_art_ist_fehler():
    with pytest.raises(MasterdataRaterError):
        MasterdataRater("key", "model", kind="speicherpfad")
