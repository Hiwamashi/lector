"""Kandidaten für das Zusammenführen von Stammdaten (Namensvergleich, rein lokal).

Gilt für Korrespondenten, Dokumenttypen und Tags. Der Namensvergleich kommt ohne externe Dienste
aus. Die KI-Bewertung (`masterdata_llm.py`) liefert zusätzlich bewertete Gruppen; `combine()`
führt beide Quellen zusammen. Rechtsformen (GmbH, AG, ...) werden nur bei Korrespondenten
entfernt; bei Dokumenttypen und Tags sind es normale Wörter.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

# Ähnlichkeitsschwelle (difflib) für Namen ohne gleichen Wortanfang.
SIMILARITY_MIN = 0.88
# Unter dieser Länge (vereinheitlicht) gilt ein Name als zu kurz für den Ähnlichkeitsvergleich.
_MIN_LEN_SIMILARITY = 5
# Ein Wort dieser Länge muss in der Präfix-Regel vorkommen (sonst zu allgemein).
_MIN_WORD_LEN_PREFIX = 4

# Rechtsformen als einzelne Wörter (nach Satzzeichen-Bereinigung, Kleinschreibung).
_LEGAL_WORDS = frozenset(
    {
        "gmbh", "mbh", "ag", "kg", "ohg", "ug", "se", "gbr", "co", "ltd", "inc", "ek",
        "haftungsbeschränkt", "haftungsbeschraenkt", "kgaa",
    }
)  # fmt: skip
# Zu allgemeine Wörter: Besteht der kürzere Name nur daraus, gilt die Präfix-Regel nicht.
_GENERIC_WORDS = frozenset(
    {
        "deutsche", "deutscher", "deutsches", "stadt", "stadtwerke", "bank", "versicherung",
        "verein", "hotel", "restaurant", "praxis", "dr", "herr", "frau", "der", "die", "das",
        "und", "the", "service", "services", "gmbh",
    }
)  # fmt: skip

# Zeilenumbrüche und Tabs zählen wie Leerraum (kein Wortzeichen), `_` ebenfalls.
_PUNCT = re.compile(r"[^\w]+|_", re.UNICODE)


@dataclass(frozen=True)
class CorrEntry:
    id: int
    name: str
    document_count: int


@dataclass
class CandidateGroup:
    ids: list[int]  # aufsteigend sortiert
    source: str  # "name" | "llm" | "both"
    verdict: str | None = None  # "gleich" | "verschieden" | "unsicher" | None
    confidence: float | None = None
    reason: str | None = None
    keep_id: int | None = None

    def to_dict(self) -> dict:
        return {
            "ids": list(self.ids),
            "source": self.source,
            "verdict": self.verdict,
            "confidence": self.confidence,
            "reason": self.reason,
            "keep_id": self.keep_id,
        }

    @classmethod
    def from_dict(cls, d: dict) -> CandidateGroup:
        return cls(
            ids=sorted(int(i) for i in d.get("ids", [])),
            source=str(d.get("source") or "name"),
            verdict=d.get("verdict"),
            confidence=d.get("confidence"),
            reason=d.get("reason"),
            keep_id=d.get("keep_id"),
        )


def _words(name: str) -> list[str]:
    return [w for w in _PUNCT.sub(" ", name.lower()).split() if w]


def normalize_name(name: str, kind: str = "correspondent") -> str:
    """Kleinschreibung, Satzzeichen und Zeilenumbrüche zu Leerzeichen (Umlaute bleiben).

    Rechtsformen entfernt nur die Art `correspondent`.
    """
    words = _words(name)
    if kind != "correspondent":
        return " ".join(words)
    kept: list[str] = []
    i = 0
    while i < len(words):
        # "e. V." wird zu den Wörtern "e", "v".
        if words[i] == "e" and i + 1 < len(words) and words[i + 1] == "v":
            i += 2
            continue
        if words[i] not in _LEGAL_WORDS:
            kept.append(words[i])
        i += 1
    if not kept:
        # Der Name bestand nur aus Rechtsformen: lieber unverändert vergleichen als leer.
        kept = words
    return " ".join(kept)


def _prefix_match(a: str, b: str) -> bool:
    """Die Wörter des kürzeren Namens stehen als ganze Wörter am Anfang des längeren."""
    wa, wb = a.split(), b.split()
    short, long_ = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    if not short or len(short) == len(long_):
        return False
    if long_[: len(short)] != short:
        return False
    if not any(len(w) >= _MIN_WORD_LEN_PREFIX for w in short):
        return False
    return not all(w in _GENERIC_WORDS for w in short)


def _similar(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    if _prefix_match(a, b):
        return True
    if len(a) < _MIN_LEN_SIMILARITY or len(b) < _MIN_LEN_SIMILARITY:
        return False
    return SequenceMatcher(None, a, b).ratio() >= SIMILARITY_MIN


def find_groups(entries: Sequence[CorrEntry], kind: str = "correspondent") -> list[list[int]]:
    """Gruppen (mindestens zwei Einträge, IDs aufsteigend, Gruppen nach kleinster ID).

    `kind` ist `correspondent`, `document_type` oder `tag`; Rechtsformen zählen nur bei der ersten.
    """
    unique: dict[int, CorrEntry] = {}
    for e in entries:
        unique.setdefault(e.id, e)
    ids = sorted(unique)
    norm = {i: normalize_name(unique[i].name, kind) for i in ids}
    parent = {i: i for i in ids}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for pos, i in enumerate(ids):
        for j in ids[pos + 1 :]:
            if find(i) != find(j) and _similar(norm[i], norm[j]):
                parent[find(j)] = find(i)

    buckets: dict[int, list[int]] = {}
    for i in ids:
        buckets.setdefault(find(i), []).append(i)
    groups = [sorted(g) for g in buckets.values() if len(g) >= 2]
    return sorted(groups, key=lambda g: g[0])


def combine(name_groups: list[list[int]], rated: list[CandidateGroup]) -> list[CandidateGroup]:
    """Führt Namensgruppen und KI-Gruppen zusammen.

    Gleiche ID-Menge: eine Gruppe mit source "both" und der KI-Bewertung. KI-Gruppen, die eine
    Namensgruppe nur teilweise überlappen oder neu sind, bleiben eigene Gruppen (source "llm").
    Namensgruppen ohne KI-Urteil bleiben mit verdict None.
    """
    rated_by_key: dict[frozenset[int], CandidateGroup] = {}
    for g in rated:
        rated_by_key.setdefault(frozenset(g.ids), g)
    result: list[CandidateGroup] = []
    used: set[frozenset[int]] = set()
    for ng in name_groups:
        key = frozenset(ng)
        hit = rated_by_key.get(key)
        if hit is None:
            result.append(CandidateGroup(ids=sorted(ng), source="name"))
        else:
            used.add(key)
            result.append(
                CandidateGroup(
                    ids=sorted(ng),
                    source="both",
                    verdict=hit.verdict,
                    confidence=hit.confidence,
                    reason=hit.reason,
                    keep_id=hit.keep_id,
                )
            )
    for key, g in rated_by_key.items():
        if key in used:
            continue
        result.append(
            CandidateGroup(
                ids=sorted(g.ids),
                source="llm",
                verdict=g.verdict,
                confidence=g.confidence,
                reason=g.reason,
                keep_id=g.keep_id,
            )
        )
    return result


_VERDICT_RANK = {"gleich": 0, "unsicher": 1, None: 2, "verschieden": 3}


def sort_groups(
    groups: list[CandidateGroup], entries: Mapping[int, CorrEntry]
) -> list[CandidateGroup]:
    """gleich, unsicher, ohne Urteil, verschieden; innerhalb nach Dokumentsumme absteigend."""

    def docs(g: CandidateGroup) -> int:
        return sum(entries[i].document_count for i in g.ids if i in entries)

    return sorted(
        groups,
        key=lambda g: (_VERDICT_RANK.get(g.verdict, 2), -docs(g), g.ids),
    )
