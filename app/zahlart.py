"""Zahlart und Fälligkeit einer Rechnung erkennen.

Dieses Modul ist bewusst rein (kein Netzwerk, kein IO) und deterministisch:

- Bei E-Rechnungen (XRechnung/UBL, ZUGFeRD/Factur-X/CII) gilt das angegebene Zahlungsmittel
  (Code laut UNTDID 4461) samt Fälligkeitsdatum.
- Sonst entscheiden Signalwörter im Rechnungstext (deutsch und englisch). Rangfolge bei
  widersprüchlichen Signalen: bezahlt > Lastschrift > Karte/PayPal > Überweisung.
- Automatische Abrechnung über ein hinterlegtes Zahlungsmittel („BITTE NICHT BEZAHLEN“, „wird
  automatisch belastet“, „automatically charged“) zählt als Karte/PayPal; ein bloßes „belastet“
  ohne „automatisch“ ist kein Signal. Steht im selben Satz Bankkonto/SEPA, bleibt es Lastschrift.
- „Zahlungsmittel/Zahlungsart: Onlinezahlung“ auf Kaufbelegen gilt als bezahlt.
- Überweisung gilt auch ohne Signalwort, wenn eine gültige IBAN im Text steht (auch mit
  Leerzeichen nach dem Ländercode: „DE 89 3704 …“).
- Ohne jedes Signal ist die Zahlart `unbekannt`; ein Fälligkeitsdatum wird nie erfunden.
"""

from __future__ import annotations

import datetime
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from .girocode import _find_first, _find_within, _local, _text, valid_iban

PAYMENT_METHODS = ("ueberweisung", "lastschrift", "karte_paypal", "bezahlt", "unbekannt")
PAYMENT_LABELS = {
    "ueberweisung": "Überweisung",
    "lastschrift": "Lastschrift",
    "karte_paypal": "Karte/PayPal",
    "bezahlt": "Bereits bezahlt",
    "unbekannt": "Unbekannt",
}

# Stand der Erkennungsregeln. Bei jeder Änderung der Regeln, die frühere Ergebnisse ändern kann,
# um eins erhöhen: Lector bewertet dann seine eigenen (nicht manuellen) Werte einmal neu.
DETECTOR_VERSION = 2

_HINT_MAX = 200
# Plausibles Fenster für ein Fälligkeitsdatum relativ zum Dokumentdatum.
_DUE_DAYS_BEFORE = 7
_DUE_DAYS_AFTER = 180


@dataclass(frozen=True)
class PaymentMethodResult:
    method: str
    due_date: datetime.date | None
    source: str  # "einvoice" | "text"
    hint: str | None


# ---------------------------------------------------------------------------
# Signalwörter (Text)
# ---------------------------------------------------------------------------

def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), re.IGNORECASE)


_PAID_RE = _rx(
    r"betrag\s+dankend\s+erhalten",
    r"dankend\s+erhalten",
    r"bereits\s+(?:bezahlt|beglichen|überwiesen|ueberwiesen)",
    r"(?:wurde|ist|wurden|sind)\s+(?:bereits\s+)?(?:bezahlt|beglichen)",
    r"(?:zahlung|betrag)\s+(?:ist\s+)?(?:bei\s+uns\s+)?(?:eingegangen|erhalten)",
    r"vielen\s+dank\s+für\s+ihre\s+zahlung",
    r"bezahlt\s+am\b",
    r"already\s+paid",
    r"paid\s+in\s+full",
    r"payment\s+(?:has\s+been\s+)?received",
    r"thank\s+you\s+for\s+your\s+payment",
    r"amount\s+paid\b",
    r"\bpaid\s+on\b",
    r"(?<!un)bezahlt\s+(?:per|mit|via)\b",
    r"\breceipt\s*:?\s*paid\b",
    r"\bstatus:?\s*paid\b",
    r"payment\s+will\s+appear\s+on",
    # Kaufbeleg: Onlinezahlung als Zahlungsmittel (nicht: „Onlinezahlung möglich“).
    # Gilt nur ohne Zahlungsaufforderung/Fälligkeit im Text (siehe _paid_signal_valid).
    r"zahlungs(?:mittel|art)\s*:\s*onlinezahlung(?!\s*(?:möglich|verfügbar))",
    r"bestelldatum\s+zahlungsmittel\b.{0,80}?\d{4}\s+onlinezahlung(?!\s*(?:möglich|verfügbar))",
)
# Zahlungsaufforderung, Fälligkeit oder Mahnung: dann ist „Onlinezahlung“ keine erfolgte Zahlung.
_OPEN_PAYMENT_RE = _rx(
    r"zahlbar\s+(?:bis|am|innerhalb|sofort|nach)",
    r"bitte\s+überweis",
    r"überweisen\s+sie",
    r"zahlungsfrist",
    r"zahlungsziel",
    r"fällig\s+(?:am|bis)",
    r"mahnung",
    r"zahlungserinnerung",
    r"zahlungsaufforderung",
)
# Vorbehalt vor „bereits bezahlt“ (Mahnung: „falls bereits bezahlt, ...“) hebt das Signal auf.
_PAID_CONDITIONAL_RE = re.compile(
    r"(?:falls|sofern|wenn|soweit|sollten?|if|should|in\s+case)\b[^.!?]{0,40}$", re.IGNORECASE
)
# Mahnungsmarker direkt hinter dem Treffer („…, betrachten Sie dieses Schreiben als …“).
_PAID_DISMISSAL_RE = re.compile(
    r"gegenstandslos|betrachten\s+sie\s+(?:dieses|diese)|disregard", re.IGNORECASE
)
_ZERO_AMOUNT_RE = re.compile(
    r"\s*:?\s*(?:[$€]|eur|usd)?\s*0+(?:[.,]0+)?(?![\d.,]*[1-9])", re.IGNORECASE
)
_AMOUNT_DUE_RE = re.compile(
    r"amount\s+due\s*:?\s*(?:[$€]|eur|usd)?\s*(\d[\d.,]*)", re.IGNORECASE
)


def _paid_signal_valid(text: str, m: re.Match[str]) -> bool:
    """Prüft einen „bezahlt“-Treffer auf Vorbehalt (Mahnung) und Betrag 0 bzw. offenen Betrag."""
    if _PAID_CONDITIONAL_RE.search(text[max(0, m.start() - 50) : m.start()]):
        return False
    if "onlinezahlung" in m.group(0).lower() and (
        _OPEN_PAYMENT_RE.search(text) or _DUE_DATE_RE.search(text) or _DUE_DAYS_RE.search(text)
    ):
        return False
    if _PAID_DISMISSAL_RE.search(text[m.end() : m.end() + 100]):
        return False
    if re.match(r"amount\s+paid", m.group(0), re.IGNORECASE):
        if _ZERO_AMOUNT_RE.match(text, m.end()):
            return False
        due = _AMOUNT_DUE_RE.search(text)
        if due and re.search(r"[1-9]", due.group(1)):
            return False
    return True

_DEBIT_RE = _rx(
    r"lastschrift",
    r"einzugs?ermächtigung",
    r"bankeinzug",
    r"sepa[\s-]*mandat",
    r"mandatsreferenz",
    r"gläubiger[\s-]*(?:id\b|identifikation|identifier)",
    r"direct\s+debit",
    r"mandate\s+reference",
    r"creditor\s+identifier",
)
# Automatische Abrechnung über ein hinterlegtes Zahlungsmittel. „belastet“ allein ist kein Signal.
_AUTO_RE = _rx(
    r"bitte\s+nicht\s+bezahlen",
    r"über\s+die\s+ausgewählte\s+zahlungsmethode\s+abgerechnet",
    r"automatisch\b[^.!?]{0,40}?\bbelastet",
    r"belastet\b[^.!?]{0,20}?\bautomatisch",
    r"automatisch\s+abgerechnet",
    r"automatically\s+(?:be\s+)?(?:charged|billed)",
    r"will\s+be\s+charged\s+automatically",
)
# Bankbezug im selben Satz macht aus der automatischen Abrechnung eine Lastschrift.
# „Konto“ allein ist kein Bankbezug (Kundenkonto bei Online-Diensten).
_AUTO_BANK_RE = _rx(
    r"bankkonto",
    r"girokonto",
    r"bankverbindung",
    r"konto\s+bei\s+[^.!?]{0,40}bank",
    r"\bsepa\b",
    r"lastschrift",
    r"bank\s+account",
)
_AUTO_NEGATION_RE = re.compile(r"\b(?:nicht|not|kein\w*|never)\b", re.IGNORECASE)
_AUTO_CONTEXT_RE = re.compile(
    r"zahlungsmethode|zahlungsmittel|abgerechnet|belastet", re.IGNORECASE
)


def _auto_signal_valid(text: str, m: re.Match[str]) -> bool:
    """Prüft einen Treffer der automatischen Abrechnung auf Negation bzw. fehlenden Kontext."""
    if m.group(0).lower().startswith("bitte"):
        # „Bitte nicht bezahlen“ gilt nur zusammen mit Hinweis auf die Abrechnung (nächster Satz).
        return bool(_AUTO_CONTEXT_RE.search(text[m.end() : m.end() + 150]))
    return not _AUTO_NEGATION_RE.search(text[max(0, m.start() - 15) : m.end()])
# Schwache Signale: im selben Satz wie ein Kartenwort („per Kreditkarte abgebucht“) zählt Karte.
_DEBIT_WEAK_RE = _rx(
    r"eingezogen",
    r"einziehen",
    r"abgebucht",
    r"abbuchen",
    r"abbuchung",
    r"will\s+be\s+debited",
)

_CARD_RE = _rx(
    r"paypal",
    r"kreditkarte",
    r"credit\s+card",
    r"debit\s+card",
    r"\bvisa\b",
    r"mastercard",
    r"american\s+express",
    r"\bamex\b",
    r"girocard",
    r"\bec[\s-]*karte",
    r"ec-karte",
    r"kartenzahlung",
    # Schwache Signale: Online-Zahlung und hinterlegtes Zahlungsmittel ohne IBAN.
    r"online\s+bezahlen",
    r"pay\s+online",
    r"auto[\s-]*recharge",
    r"standardzahlungsmittel",
    r"hinterlegte[nrms]?\s+zahlungs(?:mittel|methode)",
    r"payment\s+method\s+on\s+file",
    r"apple\s+pay",
    r"google\s+pay",
)

_TRANSFER_RE = _rx(
    r"überweis\w*",
    r"ueberweis\w*",
    r"bank\s*transfer",
    r"wire\s+transfer",
    r"bankverbindung",
    r"bank\s+details",
    r"please\s+transfer",
)

_IBAN_CAND_RE = re.compile(r"\b[A-Z]{2} ?\d{2}(?: ?[A-Z0-9]){11,34}")

# Rangfolge: erster Treffer in dieser Reihenfolge gewinnt.
_RULES = (
    ("bezahlt", _PAID_RE),
    ("lastschrift", _DEBIT_RE),
    ("lastschrift", _DEBIT_WEAK_RE),
    ("karte_paypal", _AUTO_RE),
    ("karte_paypal", _CARD_RE),
    ("ueberweisung", _TRANSFER_RE),
)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _clip(value: str) -> str:
    value = value.strip()
    return value if len(value) <= _HINT_MAX else value[:_HINT_MAX].rstrip()


def _sentence_hint(text: str, start: int, end: int) -> str:
    """Satz um den Treffer (auf 200 Zeichen gekürzt, bei langen Sätzen um den Treffer zentriert)."""
    prev = max(text.rfind(". ", 0, start), text.rfind("! ", 0, start), text.rfind("? ", 0, start))
    s = prev + 2 if prev != -1 else 0
    candidates = [i for i in (text.find(sep, end) for sep in (". ", "! ", "? ")) if i != -1]
    e = min(candidates) + 1 if candidates else len(text)
    sentence = text[s:e].strip()
    if len(sentence) <= _HINT_MAX:
        return sentence
    s2 = max(s, start - 80)
    return _clip(text[s2 : s2 + _HINT_MAX])


def _first_iban(text: str) -> tuple[int, int] | None:
    """Position der ersten gültigen IBAN im Text (Leerzeichen in 4er-Gruppen erlaubt)."""
    for m in _IBAN_CAND_RE.finditer(text):
        tokens = m.group(0).split(" ")
        acc = ""
        for tok in tokens:
            acc = f"{acc} {tok}" if acc else tok
            if valid_iban(acc):
                return m.start(), m.start() + len(acc)
    return None


def _method_from_text(text: str) -> tuple[str, str | None]:
    for method, pattern in _RULES:
        for m in pattern.finditer(text):
            if pattern is _DEBIT_WEAK_RE and _CARD_RE.search(
                _sentence_hint(text, m.start(), m.end())
            ):
                continue
            if method == "bezahlt" and not _paid_signal_valid(text, m):
                continue
            if pattern is _AUTO_RE:
                if not _auto_signal_valid(text, m):
                    continue
                sentence = _sentence_hint(text, m.start(), m.end())
                if _AUTO_BANK_RE.search(sentence):
                    return "lastschrift", sentence
            return method, _sentence_hint(text, m.start(), m.end())
    iban = _first_iban(text)
    if iban is not None:
        s, e = iban
        return "ueberweisung", _clip(text[max(0, s - 40) : e + 20])
    return "unbekannt", None


# ---------------------------------------------------------------------------
# Datum
# ---------------------------------------------------------------------------

_MONTHS = {
    "januar": 1, "jan": 1, "january": 1,
    "februar": 2, "feb": 2, "february": 2,
    "märz": 3, "maerz": 3, "mär": 3, "mar": 3, "march": 3,
    "april": 4, "apr": 4,
    "mai": 5, "may": 5,
    "juni": 6, "jun": 6, "june": 6,
    "juli": 7, "jul": 7, "july": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "oct": 10, "october": 10,
    "november": 11, "nov": 11,
    "dezember": 12, "dez": 12, "dec": 12, "december": 12,
}
_MONTH_NAMES = "|".join(sorted(_MONTHS, key=len, reverse=True))

_DATE_PATTERN = (
    r"(?P<num>\d{1,2}\.\d{1,2}\.(?:\d{4}|\d{2})\b)"
    r"|(?P<iso>\d{4}-\d{2}-\d{2})"
    r"|(?P<slash>\d{1,2}/\d{1,2}/\d{4})"  # TT/MM/JJJJ
    rf"|(?P<dmy>\d{{1,2}}\.?\s+(?:{_MONTH_NAMES})\.?,?\s+\d{{4}})"
    rf"|(?P<mdy>\b(?:{_MONTH_NAMES})\.?\s*\d{{1,2}},?\s+\d{{4}})"  # auch „Jun4, 2026“
)
_WEEKDAY = r"(?:(?:montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag),?\s+)?"

_DUE_KEY = (
    r"(?:zahlbar\s+(?:bis|am)"
    r"|fällig(?:keit(?:sdatum)?)?\s*(?:am|bis)?"
    r"|zahlungsziel"
    r"|zahlungsfrist"
    r"|zu\s+zahlen\s+bis"
    r"|zahlung\s+bis"
    r"|bis\s+zum"
    r"|spätestens\s+(?:bis|am)"
    r"|\bdue\s*(?:date|by|on)?"
    r"|payable\s+(?:by|until)"
    r"|payment\s+due"
    r"|pay\s+by"
    r"|(?:überweis|ueberweis|zahl|begleich)\w*\s+sie[^.!?\d]{0,40}?\bbis"
    r"|please\s+(?:pay|transfer)[^.!?\d]{0,40}?\bby)"
)
_DUE_DATE_RE = re.compile(
    rf"{_DUE_KEY}\s*:?\s*(?:zum\s+|spätestens\s+|am\s+|den\s+)?{_WEEKDAY}(?:{_DATE_PATTERN})",
    re.IGNORECASE,
)
_DUE_DAYS_RE = re.compile(
    r"(?:innerhalb(?:\s+von)?|binnen|within|zahlungsziel(?:\s*:|\s+auf)?|zahlbar\s+in|net)\s+"
    r"(\d{1,3})\s*(?:tage|tagen|tag|days|day)\b"
    r"|(\d{1,3})\s*(?:tage|tagen|tag|days|day)\s+(?:nach|ab)\s+"
    r"(?:rechnungs|erhalt|eingang|datum|invoice)",
    re.IGNORECASE,
)
# Kontext, in dem „bis zum <Datum>“ keine Zahlungsfrist ist (Leistungszeitraum u. Ä.).
_NOT_DUE_CONTEXT_RE = re.compile(
    r"leistung|zeitraum|lieferung|geliefert|period|abrechnung", re.IGNORECASE
)


def _parse_date(match: re.Match[str]) -> datetime.date | None:
    try:
        if match.group("num"):
            d, m, y = match.group("num").split(".")
            year = int(y) + 2000 if len(y) == 2 else int(y)
            return datetime.date(year, int(m), int(d))
        if match.group("iso"):
            return datetime.date.fromisoformat(match.group("iso"))
        if match.group("slash"):
            d, m, y = match.group("slash").split("/")
            return datetime.date(int(y), int(m), int(d))
        raw = match.group("dmy") or match.group("mdy")
        words = re.findall(r"[A-Za-zäöüÄÖÜ]+|\d+", raw)
        nums = [int(w) for w in words if w.isdigit()]
        name = next(w.lower() for w in words if not w.isdigit())
        month = _MONTHS[name]
        # dmy: „15. Januar 2027“, mdy: „January 15, 2027“ – Zahlen stehen jeweils als Tag, Jahr.
        return datetime.date(nums[1], month, nums[0])
    except (ValueError, KeyError, StopIteration, IndexError):
        return None


def _plausible(due: datetime.date, document_date: datetime.date | None) -> bool:
    if document_date is None:
        return True
    delta = (due - document_date).days
    return -_DUE_DAYS_BEFORE <= delta <= _DUE_DAYS_AFTER


def _slash_ambiguous_english(key: str, m: re.Match[str]) -> bool:
    """Slash-Datum nach englischem Fälligkeitsschlüssel: nur eindeutig (TT/MM oder MM/TT)."""
    if not re.search(r"\b(?:due|pay\s+by|payable|please)\b", key, re.IGNORECASE):
        return False
    first, second, _ = (int(x) for x in m.group("slash").split("/"))
    return not (first > 12 or first == second)


def _due_from_text(text: str, document_date: datetime.date | None) -> datetime.date | None:
    for m in _DUE_DATE_RE.finditer(text):
        if _NOT_DUE_CONTEXT_RE.search(text[max(0, m.start() - 40) : m.start()]):
            continue
        if m.group("slash") and _slash_ambiguous_english(text[m.start() : m.start("slash")], m):
            continue
        due = _parse_date(m)
        if due is not None and _plausible(due, document_date):
            return due
    if document_date is not None:
        for m in _DUE_DAYS_RE.finditer(text):
            due = document_date + datetime.timedelta(days=int(m.group(1) or m.group(2)))
            if _plausible(due, document_date):
                return due
    return None


# ---------------------------------------------------------------------------
# E-Rechnung (deterministisch)
# ---------------------------------------------------------------------------

# Zahlungsmittelcodes (UNTDID 4461) -> Zahlart.
_EINVOICE_CODES = {
    "30": "ueberweisung",
    "31": "ueberweisung",
    "42": "ueberweisung",
    "58": "ueberweisung",
    "49": "lastschrift",
    "59": "lastschrift",
    "48": "karte_paypal",
    "54": "karte_paypal",
    "55": "karte_paypal",
}


def _xml_date(value: str | None) -> datetime.date | None:
    if not value:
        return None
    value = value.strip()
    try:
        if re.fullmatch(r"\d{8}", value):
            return datetime.date(int(value[:4]), int(value[4:6]), int(value[6:]))
        return datetime.date.fromisoformat(value[:10])
    except ValueError:
        return None


def _einvoice(xml: bytes) -> tuple[str | None, str | None, datetime.date | None]:
    """(Zahlart, Code, Fälligkeit) aus UBL/CII; fehlende Angaben sind `None`."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None, None, None

    codes: list[str] = []
    for elem in root.iter():
        name = _local(elem.tag)
        if name == "paymentmeanscode":
            code = _text(elem)
            if code:
                codes.append(code)
        elif name == "specifiedtradesettlementpaymentmeans":
            for child in elem.iter():
                if child is not elem and _local(child.tag) == "typecode":
                    code = _text(child)
                    if code:
                        codes.append(code)
    method = code_used = None
    for code in codes:
        if code in _EINVOICE_CODES:
            method, code_used = _EINVOICE_CODES[code], code
            break

    due = _xml_date(_text(_find_first(root, "duedate")))
    if due is None:
        due = _xml_date(_text(_find_first(root, "paymentduedate")))
    if due is None:
        due = _xml_date(_text(_find_within(root, "duedatedatetime", "datetimestring")))
    return method, code_used, due


# ---------------------------------------------------------------------------
# Öffentliche Schnittstelle
# ---------------------------------------------------------------------------

def detect(
    text: str,
    *,
    einvoice_xml: bytes | None = None,
    document_date: datetime.date | None = None,
) -> PaymentMethodResult:
    """Bestimmt Zahlart und Fälligkeit; E-Rechnung hat Vorrang vor dem Text."""
    xml_due: datetime.date | None = None
    if einvoice_xml:
        xml_method, code, xml_due = _einvoice(einvoice_xml)
        if xml_method is not None:
            return PaymentMethodResult(
                method=xml_method,
                due_date=xml_due or _due_from_text(_normalize_ws(text), document_date),
                source="einvoice",
                hint=f"E-Rechnung: Zahlungsmittelcode {code}",
            )

    flat = _normalize_ws(text)
    method, hint = _method_from_text(flat)
    due: datetime.date | None = None
    if method != "bezahlt":
        due = xml_due or _due_from_text(flat, document_date)
    return PaymentMethodResult(method=method, due_date=due, source="text", hint=hint)
