"""KI-Bewertung von Korrespondenten-Kandidaten über die Anthropic-Messages-API.

Die KI erhält ausschließlich Namen, IDs und Dokumentzahlen (keine Dokumentinhalte), bewertet die
Gruppen des Namensvergleichs und darf weitere Gruppen vorschlagen. Sie ändert nie etwas: Das
Ergebnis sind Kandidatengruppen, die der Nutzer bestätigen muss. Antworten werden streng
geprüft (unbekannte IDs, Gruppen unter zwei Einträgen, `keep_id` außerhalb der Gruppe).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import httpx

from .anthropic_http import AnthropicHttpError, make_client, post_with_retry
from .correspondent_candidates import CandidateGroup, CorrEntry

log = logging.getLogger("lector.correspondent_llm")

# Über dieser Zahl an Einträgen geht keine vollständige Liste an die API, nur die Einträge der
# Namensgruppen (Kosten, Kontextlänge).
MAX_ENTRIES = 2000
_MAX_TOKENS = 4096
_TOOL = "report_groups"
_VERDICTS = ("gleich", "verschieden", "unsicher")

_SYSTEM = (
    "Du hilfst, doppelte Korrespondenten in einem Dokumentenarchiv zu finden. Ein Korrespondent "
    "ist der Absender oder Geschäftspartner von Dokumenten (Firma, Behörde, Person). Du erhältst "
    "alle Einträge als Zeilen 'id | Name | Dokumente' und Gruppen, die ein einfacher "
    "Namensvergleich gefunden hat. Bewerte jede dieser Gruppen: 'gleich' heißt, alle Einträge "
    "meinen dieselbe Organisation oder Person; 'verschieden' heißt, es sind unterschiedliche "
    "Absender mit ähnlichem Namen; 'unsicher', wenn sich das aus den Namen nicht entscheiden "
    "lässt. Zusätzlich darfst du weitere Gruppen vorschlagen, die derselbe Absender in anderer "
    "Schreibweise sind, auch ohne gemeinsamen Wortlaut (z. B. Abkürzung und ausgeschriebener "
    "Name, Tochterfirma und Marke). Schlage nur Gruppen vor, bei denen du dir einigermaßen "
    "sicher bist. Verwende ausschließlich die gelieferten IDs. Gib je Gruppe eine kurze "
    "Begründung (ein Satz), eine Konfidenz zwischen 0 und 1 und in 'keep_id' die ID des "
    "Eintrags mit dem besten Namen an, der bleiben soll (meist der vollständige, übliche Name; "
    "bei Gleichstand der mit den meisten Dokumenten). Du führst nichts zusammen, du bewertest "
    "nur. Antworte ausschließlich über das Tool report_groups."
)

_TOOL_DEF = {
    "name": _TOOL,
    "description": "Meldet bewertete Gruppen von Korrespondenten (mögliche Dubletten).",
    "input_schema": {
        "type": "object",
        "properties": {
            "groups": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "ids": {
                            "type": "array",
                            "items": {"type": "integer"},
                            "description": "IDs der Einträge der Gruppe (mindestens zwei).",
                        },
                        "verdict": {"type": "string", "enum": list(_VERDICTS)},
                        "confidence": {
                            "type": "number",
                            "description": "Sicherheit des Urteils zwischen 0 und 1.",
                        },
                        "reason": {"type": "string", "description": "Kurze Begründung."},
                        "keep_id": {
                            "type": "integer",
                            "description": "ID des Eintrags, dessen Name bleiben soll.",
                        },
                    },
                    "required": ["ids", "verdict", "confidence", "reason", "keep_id"],
                },
            }
        },
        "required": ["groups"],
    },
}


class CorrespondentRaterError(RuntimeError):
    pass


def _clean(name: str) -> str:
    """Zeilenumbrüche und Trennstriche im Namen würden das Zeilenformat zerstören."""
    return " ".join(name.replace("|", "/").split())


class CorrespondentRater:
    def __init__(
        self,
        api_key: str,
        model: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 60.0,
    ) -> None:
        if not api_key:
            raise CorrespondentRaterError("ANTHROPIC_API_KEY ist nicht gesetzt")
        self._model = model
        self._client = make_client(api_key, timeout, transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> CorrespondentRater:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    @staticmethod
    def select_entries(
        entries: Sequence[CorrEntry], name_groups: list[list[int]]
    ) -> list[CorrEntry]:
        """Alle Einträge, bei mehr als MAX_ENTRIES nur die der Namensgruppen."""
        if len(entries) <= MAX_ENTRIES:
            return list(entries)
        in_groups = {i for g in name_groups for i in g}
        return [e for e in entries if e.id in in_groups]

    @staticmethod
    def build_prompt(entries: Sequence[CorrEntry], name_groups: list[list[int]]) -> str:
        lines = "\n".join(f"{e.id} | {_clean(e.name)} | {e.document_count}" for e in entries)
        if name_groups:
            groups = "\n".join(", ".join(str(i) for i in g) for g in name_groups)
        else:
            groups = "(keine)"
        return (
            f"Korrespondenten (id | Name | Dokumente):\n{lines}\n\n"
            f"Gruppen des Namensvergleichs (IDs):\n{groups}"
        )

    async def rate(
        self, entries: Sequence[CorrEntry], name_groups: list[list[int]]
    ) -> list[CandidateGroup]:
        sent = self.select_entries(entries, name_groups)
        if len(sent) < 2:
            return []
        payload = {
            "model": self._model,
            "max_tokens": _MAX_TOKENS,
            "system": [{"type": "text", "text": _SYSTEM, "cache_control": {"type": "ephemeral"}}],
            "tools": [_TOOL_DEF],
            "tool_choice": {"type": "tool", "name": _TOOL},
            "messages": [{"role": "user", "content": self.build_prompt(sent, name_groups)}],
        }
        try:
            resp = await post_with_retry(self._client, payload)
            data = resp.json()
        except AnthropicHttpError as exc:
            raise CorrespondentRaterError(str(exc)) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise CorrespondentRaterError(f"Anthropic-Aufruf fehlgeschlagen ({exc})") from exc
        return self._parse(data, {e.id for e in sent})

    @staticmethod
    def _parse(data: dict, known_ids: set[int]) -> list[CandidateGroup]:
        tool_input: dict | None = None
        for block in data.get("content", []):
            if block.get("type") == "tool_use" and block.get("name") == _TOOL:
                tool_input = block.get("input") or {}
                break
        if tool_input is None:
            raise CorrespondentRaterError("Modellantwort enthielt keinen report_groups-Aufruf")
        raw_groups = tool_input.get("groups")
        if not isinstance(raw_groups, list):
            raise CorrespondentRaterError("Modellantwort enthielt keine Gruppenliste")
        result: list[CandidateGroup] = []
        seen: set[frozenset[int]] = set()
        for raw in raw_groups:
            if not isinstance(raw, dict):
                continue
            ids = sorted(
                {
                    i
                    for i in (raw.get("ids") or [])
                    if isinstance(i, int) and not isinstance(i, bool) and i in known_ids
                }
            )
            if len(ids) < 2 or frozenset(ids) in seen:
                continue
            seen.add(frozenset(ids))
            verdict = raw.get("verdict")
            if verdict not in _VERDICTS:
                verdict = "unsicher"
            try:
                confidence: float | None = max(0.0, min(1.0, float(raw.get("confidence"))))
            except (TypeError, ValueError):
                confidence = None
            keep = raw.get("keep_id")
            keep_id = keep if isinstance(keep, int) and not isinstance(keep, bool) else None
            if keep_id not in ids:
                keep_id = None
            reason = raw.get("reason")
            result.append(
                CandidateGroup(
                    ids=ids,
                    source="llm",
                    verdict=verdict,
                    confidence=confidence,
                    reason=reason.strip() or None if isinstance(reason, str) else None,
                    keep_id=keep_id,
                )
            )
        return result
