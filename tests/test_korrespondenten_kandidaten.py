"""Namensvergleich und Zusammenführen der Kandidatengruppen (app/correspondent_candidates.py)."""

from app.correspondent_candidates import (
    CandidateGroup,
    CorrEntry,
    combine,
    find_groups,
    normalize_name,
    sort_groups,
)


def _e(*names: str) -> list[CorrEntry]:
    return [CorrEntry(id=i, name=n, document_count=i * 10) for i, n in enumerate(names, start=1)]


def test_normalize_entfernt_rechtsform_und_satzzeichen():
    assert normalize_name("Stadtwerke Kiel AG") == "stadtwerke kiel"
    assert normalize_name("Müller & Co. KG") == "müller"
    assert normalize_name("Sportverein e. V.") == "sportverein"
    assert normalize_name("ACME GmbH & Co. KG") == "acme"
    assert normalize_name("  Über-Lecker,  Café ") == "über lecker café"


def test_normalize_nur_rechtsform_bleibt_erhalten():
    assert normalize_name("AG") == "ag"


def test_rechtsform_und_schreibweise_bilden_eine_gruppe():
    assert find_groups(_e("Stadtwerke Kiel", "Stadtwerke Kiel AG", "Müller")) == [[1, 2]]


def test_satzzeichen_und_gross_klein():
    assert find_groups(_e("E.ON Energie", "e-on energie")) == [[1, 2]]


def test_praefix_regel_ganze_woerter():
    assert find_groups(_e("Telekom", "Telekom Deutschland GmbH")) == [[1, 2]]


def test_praefix_regel_nicht_mitten_im_wort():
    assert find_groups(_e("AG", "AGB Service")) == []
    assert find_groups(_e("Tele", "Telekom Deutschland")) == []


def test_praefix_regel_braucht_ein_langes_wort():
    assert find_groups(_e("Dr", "Dr Meier")) == []
    assert find_groups(_e("AB", "AB Xy")) == []


def test_praefix_regel_nicht_bei_allgemeinem_wort():
    assert find_groups(_e("Deutsche", "Deutsche Bahn")) == []


def test_aehnlichkeitsschwelle():
    assert find_groups(_e("Versicherungskammer", "Versicherungskammmer")) == [[1, 2]]
    assert find_groups(_e("Hornbach", "Hornbusch")) == []


def test_kurze_namen_ohne_gleichheit_bilden_keine_gruppe():
    assert find_groups(_e("Aldi", "Aldo")) == []


def test_mindestgroesse_und_leere_eingabe():
    assert find_groups([]) == []
    assert find_groups(_e("Einzeln")) == []


def test_union_find_verkettet_gruppen():
    entries = _e("Telekom", "Telekom Deutschland", "Telekom Deutschland GmbH", "Vodafone")
    assert find_groups(entries) == [[1, 2, 3]]


def test_gruppen_nach_kleinster_id_sortiert():
    entries = _e("Alpha Gmbh", "Beta", "Beta AG", "Alpha")
    assert find_groups(entries) == [[1, 4], [2, 3]]


def test_combine_gleiche_menge_wird_both_mit_bewertung():
    rated = [CandidateGroup([1, 2], "llm", "gleich", 0.9, "Marke", keep_id=2)]
    out = combine([[1, 2]], rated)
    assert len(out) == 1
    g = out[0]
    assert (g.source, g.verdict, g.confidence, g.reason, g.keep_id) == (
        "both",
        "gleich",
        0.9,
        "Marke",
        2,
    )


def test_combine_namensgruppe_ohne_urteil_bleibt():
    out = combine([[1, 2]], [])
    assert out == [CandidateGroup([1, 2], "name")]
    assert out[0].verdict is None


def test_combine_ki_gruppe_ohne_namensgruppe_ist_llm():
    out = combine([], [CandidateGroup([3, 4], "llm", "unsicher", 0.4, "?", None)])
    assert [(g.ids, g.source, g.verdict) for g in out] == [([3, 4], "llm", "unsicher")]


def test_combine_teilueberlappung_bleibt_eigene_gruppe():
    rated = [CandidateGroup([1, 2, 3], "llm", "gleich", 0.8, "r", 1)]
    out = combine([[1, 2]], rated)
    by_ids = {tuple(g.ids): g for g in out}
    assert by_ids[(1, 2)].source == "name" and by_ids[(1, 2)].verdict is None
    assert by_ids[(1, 2, 3)].source == "llm" and by_ids[(1, 2, 3)].verdict == "gleich"


def test_sort_groups_urteil_dann_dokumentsumme():
    docs = {1: 5, 2: 5, 3: 100, 4: 100, 5: 1, 6: 1, 7: 50, 8: 50, 9: 20, 10: 20}
    entries = {i: CorrEntry(i, str(i), n) for i, n in docs.items()}
    groups = [
        CandidateGroup([3, 4], "both", "verschieden"),
        CandidateGroup([5, 6], "name"),
        CandidateGroup([1, 2], "both", "gleich"),
        CandidateGroup([9, 10], "llm", "gleich"),
        CandidateGroup([7, 8], "llm", "unsicher"),
    ]
    out = sort_groups(groups, entries)
    assert [g.ids for g in out] == [[9, 10], [1, 2], [7, 8], [5, 6], [3, 4]]


def test_to_dict_from_dict_rundreise():
    g = CandidateGroup([2, 1], "both", "gleich", 0.7, "grund", 1)
    back = CandidateGroup.from_dict(g.to_dict())
    assert back.ids == [1, 2]
    assert (back.source, back.verdict, back.confidence, back.reason, back.keep_id) == (
        "both",
        "gleich",
        0.7,
        "grund",
        1,
    )
    assert CandidateGroup.from_dict({"ids": [3, 4], "source": "name"}).verdict is None
