"""Tests für die Zahlart-Erkennung (reine Funktionen, ohne Netzwerk)."""

from __future__ import annotations

import datetime

import pytest

from app.zahlart import PAYMENT_LABELS, PAYMENT_METHODS, detect

IBAN = "DE89 3704 0044 0532 0130 00"
D = datetime.date

UBL = b"""<?xml version="1.0"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
         xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">
  <cbc:ID>R-1</cbc:ID>
  <cbc:DueDate>2027-01-31</cbc:DueDate>
  <cac:PaymentMeans><cbc:PaymentMeansCode>{code}</cbc:PaymentMeansCode></cac:PaymentMeans>
</Invoice>"""

CII = b"""<?xml version="1.0"?>
<rsm:CrossIndustryInvoice
  xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
  xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
  xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
  <rsm:ExchangedDocument><ram:ID>R-2</ram:ID><ram:TypeCode>380</ram:TypeCode></rsm:ExchangedDocument>
  <rsm:SupplyChainTradeTransaction><ram:ApplicableHeaderTradeSettlement>
    <ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>58</ram:TypeCode>
    </ram:SpecifiedTradeSettlementPaymentMeans>
    <ram:SpecifiedTradePaymentTerms><ram:DueDateDateTime>
      <udt:DateTimeString format="102">20270131</udt:DateTimeString>
    </ram:DueDateDateTime></ram:SpecifiedTradePaymentTerms>
  </ram:ApplicableHeaderTradeSettlement></rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>"""


def _ubl(code: str) -> bytes:
    return UBL.replace(b"{code}", code.encode())


def test_konstanten():
    assert set(PAYMENT_LABELS) == set(PAYMENT_METHODS)


def test_lastschrift_im_text():
    satz = "Der Betrag wird per SEPA-Lastschrift von Ihrem Konto eingezogen"
    r = detect(f"Rechnung 123. {satz}. Mit freundlichen Grüßen")
    assert r.method == "lastschrift"
    assert r.source == "text"
    assert satz in (r.hint or "")


def test_bezahlt_schlaegt_ueberweisung():
    r = detect(f"Bankverbindung IBAN {IBAN}. Zahlbar bis 31.01.2027. Betrag dankend erhalten.")
    assert r.method == "bezahlt"
    assert r.due_date is None


def test_bezahlt_unter_vorbehalt_zaehlt_nicht():
    text = "Falls Sie bereits bezahlt haben, betrachten Sie dies als gegenstandslos."
    r = detect(text)
    assert r.method != "bezahlt"


def test_einvoice_lastschrift_unabhaengig_vom_text():
    r = detect("Bitte überweisen Sie den Betrag.", einvoice_xml=_ubl("59"))
    assert (r.method, r.source) == ("lastschrift", "einvoice")
    assert r.due_date == D(2027, 1, 31)
    assert "59" in (r.hint or "")


def test_einvoice_cii_ueberweisung_mit_faelligkeit():
    r = detect("", einvoice_xml=CII)
    assert (r.method, r.source) == ("ueberweisung", "einvoice")
    assert r.due_date == D(2027, 1, 31)


def test_einvoice_karte():
    assert detect("", einvoice_xml=_ubl("54")).method == "karte_paypal"


def test_einvoice_unbekannter_code_faellt_auf_text_zurueck():
    r = detect("Zahlung per Lastschrift.", einvoice_xml=_ubl("10"))
    assert (r.method, r.source) == ("lastschrift", "text")
    assert r.due_date == D(2027, 1, 31)


def test_kaputtes_xml_wird_ignoriert():
    r = detect("Zahlung per Lastschrift.", einvoice_xml=b"<nicht-xml")
    assert r.method == "lastschrift"


def test_kein_signal():
    r = detect("Vielen Dank für Ihren Auftrag. Es grüßt Sie das Team.")
    assert (r.method, r.due_date, r.hint) == ("unbekannt", None, None)


def test_leerer_text():
    assert detect("").method == "unbekannt"


def test_frist_in_tagen():
    text = "Rechnung vom 02.01.2027. Zahlbar innerhalb von 14 Tagen."
    r = detect(text, document_date=D(2027, 1, 2))
    assert r.due_date == D(2027, 1, 16)


def test_frist_in_tagen_ohne_dokumentdatum():
    assert detect("Zahlbar innerhalb von 14 Tagen.").due_date is None


def test_kein_hinweis_auf_faelligkeit():
    assert detect("Bitte überweisen Sie den Betrag.", document_date=D(2027, 1, 2)).due_date is None


def test_neue_rechnung_ueberweisung_mit_datum():
    r = detect("Bitte überweisen Sie bis 31.01.2027 auf unser Konto.", document_date=D(2027, 1, 2))
    assert (r.method, r.due_date) == ("ueberweisung", D(2027, 1, 31))


def test_fuss_iban_mit_lastschrift():
    text = f"Der Betrag wird abgebucht. Gläubiger-ID DE98ZZZ09999999999. Konto: IBAN {IBAN}"
    r = detect(text)
    assert r.method == "lastschrift"


def test_nur_iban_ist_ueberweisung():
    r = detect(f"Konto {IBAN} Sparkasse")
    assert r.method == "ueberweisung"
    assert "DE89" in (r.hint or "")


def test_ungueltige_iban_ist_kein_signal():
    assert detect("IBAN DE00 1234 5678 9012 3456 78").method == "unbekannt"


def test_paypal_und_kreditkarte():
    assert detect("Zahlung erfolgte über PayPal.").method == "karte_paypal"
    assert detect("Bitte bezahlen Sie mit Kreditkarte Visa.").method == "karte_paypal"


def test_karte_schlaegt_ueberweisung():
    assert detect(f"IBAN {IBAN}. Sie können auch per Kreditkarte zahlen.").method == "karte_paypal"


def test_englische_varianten():
    assert detect("Payment by SEPA direct debit.").method == "lastschrift"
    assert detect("Invoice paid in full. Thank you.").method == "bezahlt"
    text = "Please pay by bank transfer. Due date: 31 January 2027"
    r = detect(text, document_date=D(2027, 1, 2))
    assert (r.method, r.due_date) == ("ueberweisung", D(2027, 1, 31))
    assert detect("Pay by credit card.").method == "karte_paypal"


def test_datumsformate():
    d = D(2027, 1, 2)
    assert detect("Fällig am 15.01.27", document_date=d).due_date == D(2027, 1, 15)
    assert detect("Fällig am: 2027-01-15", document_date=d).due_date == D(2027, 1, 15)
    assert detect("zahlbar bis 15. Januar 2027", document_date=d).due_date == D(2027, 1, 15)
    assert detect("Zahlungsziel: 15.01.2027", document_date=d).due_date == D(2027, 1, 15)
    assert detect("fällig am\n15.01.2027").due_date == D(2027, 1, 15)


def test_unplausibles_datum_wird_verworfen():
    d = D(2027, 1, 2)
    assert detect("Fällig am 01.01.2020", document_date=d).due_date is None
    assert detect("Fällig am 01.01.2029", document_date=d).due_date is None
    # ohne Dokumentdatum keine Prüfung
    assert detect("Fällig am 01.01.2029").due_date == D(2029, 1, 1)


def test_ungueltiges_datum_wird_verworfen():
    assert detect("Fällig am 31.02.2027").due_date is None


def test_bis_zum_im_leistungszeitraum_ist_keine_frist():
    assert detect("Leistungszeitraum vom 01.12.2026 bis zum 31.12.2026").due_date is None


def test_hint_maximal_200_zeichen():
    lang = "Der Betrag wird per Lastschrift eingezogen " + "und so weiter " * 60
    r = detect(lang)
    assert r.method == "lastschrift"
    assert r.hint is not None and len(r.hint) <= 200 and "Lastschrift" in r.hint


def test_mahnung_mit_sollten_ist_nicht_bezahlt():
    text = (
        "Sollten Sie den Betrag bereits überwiesen haben, betrachten Sie dieses Schreiben "
        "als gegenstandslos. Bitte überweisen Sie bis 15.12.2026."
    )
    r = detect(text, document_date=D(2026, 12, 1))
    assert (r.method, r.due_date) == ("ueberweisung", D(2026, 12, 15))
    assert detect("If you have already paid, please disregard this notice.").method != "bezahlt"


def test_amount_paid_null_ist_nicht_bezahlt():
    text = "Amount paid: 0,00 EUR Amount due 50 EUR. Zahlbar bis 15.12.2026"
    r = detect(text, document_date=D(2026, 12, 1))
    assert (r.method, r.due_date) == ("unbekannt", D(2026, 12, 15))
    r = detect(f"{text} IBAN DE89370400440532013000", document_date=D(2026, 12, 1))
    assert r.method == "ueberweisung"
    assert detect("Amount paid: $0.00").method != "bezahlt"
    assert detect("Amount paid: 50,00 EUR").method == "bezahlt"
    assert detect("Amount paid 50,00 EUR Amount due 0,00 EUR").method == "bezahlt"


# --- Nachschärfung aus der Abnahme ------------------------------------------


def test_nicht_bezahlen_ist_automatische_abrechnung():
    text = (
        "Zahlungsanweisungen: BITTE NICHT BEZAHLEN . Der fällige Betrag wird über die "
        "ausgewählte Zahlungsmethode abgerechnet. Fälligkeitsdatum: 17/05/2026"
    )
    r = detect(text, document_date=D(2026, 5, 10))
    assert (r.method, r.due_date) == ("karte_paypal", D(2026, 5, 17))


def test_datum_mit_schraegstrich_nur_in_fenster():
    r = detect("Fälligkeitsdatum: 17/05/2027", document_date=D(2026, 5, 10))
    assert r.due_date is None


def test_automatisch_belastet_ist_karte():
    r = detect("Dein Konto wird automatisch mit dem fälligen Betrag belastet .")
    assert r.method == "karte_paypal"
    assert detect("We will be automatically charged on the due date.").method == "karte_paypal"
    assert detect("Der Betrag wird automatisch abgerechnet.").method == "karte_paypal"


def test_automatisch_belastet_mit_bankbezug_bleibt_lastschrift():
    r = detect("Ihr Bankkonto wird automatisch mit dem Betrag belastet.")
    assert r.method == "lastschrift"
    r = detect("Ihr Konto wird automatisch per SEPA-Lastschrift belastet.")
    assert r.method == "lastschrift"


def test_belastet_ohne_automatisch_ist_kein_signal():
    r = detect("Ihr Konto wurde am 05.05.2026 mit 12,00 EUR belastet. Kontoauszug Nr. 5")
    assert r.method == "unbekannt"
    assert detect("Das Konto wird belastet, sobald Sie zustimmen.").method == "unbekannt"


@pytest.mark.parametrize(
    "text",
    [
        "Bestellnummer Bestelldatum Zahlungsmittel 08.04.2026 307328990 08.04.2026 Onlinezahlung",
        "Zahlungsmittel: Onlinezahlung",
        "Zahlungsart: Onlinezahlung",
    ],
)
def test_onlinezahlung_ist_bezahlt(text):
    assert detect(text, document_date=D(2026, 4, 8)).method == "bezahlt"


def test_onlinezahlung_moeglich_ist_nicht_bezahlt():
    r = detect("Zahlungsbedingungen: Onlinezahlung möglich. Zahlbar innerhalb 14 Tagen.")
    assert r.method != "bezahlt"
    r = detect("Falls Zahlungsart: Onlinezahlung gewählt wurde, buchen wir den Betrag später.")
    assert r.method != "bezahlt"


def test_iban_mit_leerzeichen_nach_laendercode():
    r = detect("IBAN-Nr.:DE 89 3704 0044 0532 0130 00 Zahlbar sofort rein netto, ohne Abzug .")
    assert r.method == "ueberweisung"
    assert "DE 89 3704" in (r.hint or "")


def test_iban_mit_leerzeichen_ungueltige_pruefsumme():
    assert detect("IBAN-Nr.:DE 12 3704 0044 0532 0130 00").method == "unbekannt"


@pytest.mark.parametrize(
    "text",
    ["Duedate Jun4, 2026", "Due date Jun 4, 2026", "Due Jun 4, 2026"],
)
def test_englische_faelligkeit_zusammengeschrieben(text):
    assert detect(text, document_date=D(2026, 5, 20)).due_date == D(2026, 6, 4)


def test_zahlungsfrist_mit_wochentag():
    r = detect("Zahlungsfrist: Samstag, 23. Mai 2026", document_date=D(2026, 5, 10))
    assert r.due_date == D(2026, 5, 23)


def test_monatsname_im_wort_ist_kein_datum():
    r = detect("Due grammar 4, 2026", document_date=D(2026, 5, 20))
    assert r.due_date is None


# --- Nachbesserung nach Review ---------------------------------------------


def test_auto_mit_girokonto_ist_lastschrift():
    r = detect("Der Betrag wird automatisch von Ihrem Girokonto belastet.")
    assert r.method == "lastschrift"
    r = detect("Der Betrag wird automatisch von Ihrem Konto bei der Beispiel-Bank belastet.")
    assert r.method == "lastschrift"


def test_auto_mit_kundenkonto_bleibt_karte():
    r = detect("Dein Konto wird automatisch mit dem fälligen Betrag belastet.")
    assert r.method == "karte_paypal"


def test_auto_negiert_ist_kein_signal():
    text = "Ihr Konto wird nicht automatisch belastet. Bitte überweisen Sie bis 15.01.2027."
    r = detect(text, document_date=D(2027, 1, 5))
    assert (r.method, r.due_date) == ("ueberweisung", D(2027, 1, 15))
    assert detect("Your account will not be automatically charged.").method == "unbekannt"


def test_bitte_nicht_bezahlen_allein_ist_kein_signal():
    assert detect("Gutschrift Nr. 5. Bitte nicht bezahlen.").method == "unbekannt"
    r = detect("Angebot, bitte nicht bezahlen. Gültig bis Ende des Monats.")
    assert r.method == "unbekannt"


def test_onlinezahlung_mit_zahlungsaufforderung_ist_nicht_bezahlt():
    text = (
        "Zahlungsart: Onlinezahlung. Zahlbar bis 15.01.2027. "
        "IBAN: DE89370400440532013000"
    )
    r = detect(text, document_date=D(2027, 1, 5))
    assert (r.method, r.due_date) == ("ueberweisung", D(2027, 1, 15))
    r = detect("Zahlungsmittel: Onlinezahlung. Bitte überweisen Sie den Betrag.")
    assert r.method != "bezahlt"
    r = detect("Mahnung. Zahlungsmittel: Onlinezahlung")
    assert r.method != "bezahlt"


def test_onlinezahlung_tabelle_moeglich_ist_nicht_bezahlt():
    r = detect("Bestelldatum Zahlungsmittel 08.04.2026 Onlinezahlung möglich")
    assert r.method != "bezahlt"


def test_slash_datum_englisch_nur_wenn_eindeutig():
    d = D(2026, 5, 10)
    assert detect("Payment due 17/05/2026", document_date=d).due_date == D(2026, 5, 17)
    assert detect("Due 12/12/2026", document_date=D(2026, 12, 1)).due_date == D(2026, 12, 12)
    assert detect("Payment due 05/06/2026", document_date=D(2026, 5, 10)).due_date is None
    # Deutscher Kontext bleibt Tag/Monat.
    r = detect("Fälligkeitsdatum: 05/06/2026", document_date=D(2026, 5, 10))
    assert r.due_date == D(2026, 6, 5)


# --- Bestandstexte ---------------------------------------------------------
# Anonymisierte Ausschnitte aus dem Bestand (16 Fälle, Task 1.3 plus Nachträge).
# Trefferquote auf diesen Fällen: 16 von 16 (Zahlart und Fälligkeit). Die Stichprobe ist klein und
# wurde zum Schärfen genutzt, sagt also wenig über die Quote auf ungesehenen Rechnungen.

BESTAND = [
    pytest.param("IBAN : DE89370400440532013000 Betrag dankend erhalten Achtung, die Radbefestigungen müssen nachgezogen werden. EC-Karte 579,98 EUR *Zahnriemen Wechselintervall fällig.", "bezahlt", None, D(2026, 4, 10), id="1 EC-Karte dankend erhalten"),  # noqa: E501
    pytest.param("DerBetrag wird in den nächsten Tagen per Kreditkarte abgebucht. Der Rechnungsbetrag ist sofort fällig ohne Abzug, zahlbar nicht später als 10 Tage nach Rechnungsdatum . IBAN: DE89370400440532013000", "karte_paypal", D(2026, 11, 5), D(2026, 10, 26), id="2 Kreditkarte abgebucht"),  # noqa: E501
    pytest.param("Zahlbar rein netto innerhalb 10 Tagen bis zum 25.10.2026 Überweisen per Code Ihrer Wahl. IBAN: DE89370400440532013000", "ueberweisung", D(2026, 10, 25), D(2026, 10, 15), id="3 netto mit Datum vor Frist"),  # noqa: E501
    pytest.param("Zahlungsziel: 15.12.2026 Bitte überweisen Sie den Rechnungsbetrag auf das folgende Konto: IBAN: DE89370400440532013000, BIC/SWIFT: OLBODEH2XXX", "ueberweisung", D(2026, 12, 15), D(2026, 12, 1), id="4 Zahlungsziel Datum"),  # noqa: E501
    pytest.param("Diese Rechnung wurde bezahlt am Sonntag, 22. November 2026 mit Paypal CookiebotAbonnements fällig zwischen 22.10.2026 - 21.11.2026", "bezahlt", None, D(2026, 11, 22), id="5 bezahlt am mit Paypal"),  # noqa: E501
    pytest.param("Receipt PAID Order Number Receipt : #3026 Payment method: PayPal The US$ 128.38 payment will appear on your bank/card statement as: PAYPAL * PADDLE.NET", "bezahlt", None, D(2026, 11, 3), id="6 Receipt PAID"),  # noqa: E501
    pytest.param("IhreKreditkarte wird mit dem Zahlbetrag belastet.", "karte_paypal", None, D(2025, 12, 23), id="7 IhreKreditkarte belastet"),  # noqa: E501
    pytest.param("Bezahlt per Apple Pay 115,67 € IBAN : DE89370400440532013000", "bezahlt", None, D(2026, 12, 3), id="8 Bezahlt per Apple Pay"),  # noqa: E501
    pytest.param("DieRechnung ist sofort fällig , wir verlängern jedoch Ihr Zahlungsziel auf 30 Tage. Bitte überweisen Sie den Rechnungsbetrag ausschließlich auf unser Konto IBAN: DE89370400440532013000 Verwendungszweck: 53838154H", "ueberweisung", D(2026, 11, 26), D(2026, 10, 27), id="9 Zahlungsziel auf 30 Tage"),  # noqa: E501
    pytest.param("Bitte überweisen Sie den fälligen Betrag auf das folgende Konto : IBAN : DE89370400440532013000 , BIC : COBADEFFXXX .", "ueberweisung", None, D(2026, 11, 10), id="10 fälligen Betrag überweisen"),  # noqa: E501
    pytest.param("Ankündigung des Beitragseinzugs im SEPA- Lastschriftverfahren IhreMandatsreferenz für dieses SEPA- Mandat lautet: 6870 Wirwerden die fälligen Rundfunkbeiträge ab Mai abbuchen. IBAN: DE89370400440532013000 Sie erkennen unsere Lastschrift an der Gläubiger- Identifikationsnummer", "lastschrift", None, D(2021, 4, 20), id="11 Rundfunkbeitrag Lastschrift"),  # noqa: E501
    pytest.param("Mahnung Überweisungsbetrag: 599,77 € Wir bitten um Zahlung von 599,77 € bis zum 16.12.2026 zu überweisen. IBAN: DE89370400440532013000", "ueberweisung", D(2026, 12, 16), D(2026, 12, 2), id="12 Mahnung bis zum"),  # noqa: E501
    pytest.param("Rechnungsnummer Zahlungsziel Leistungszeitraum Kundennummer Rechnungsdatum RE-1 Betrag IBAN: DE89370400440532013000 Dein Abonnement verlängert sich automatisch um die gebuchte Laufzeit, wenn nicht rechtzeitig innerhalb der Kündigungsfrist gekündigt wird.", "ueberweisung", None, D(2026, 10, 28), id="13 Tabellenkopf nur Fuß-IBAN"),  # noqa: E501
    pytest.param("59,88 € fällig am 6. Dezember 2026 Online bezahlen", "karte_paypal", D(2026, 12, 6), D(2026, 12, 6), id="14a Stripe EUR online bezahlen"),  # noqa: E501
    pytest.param("$ 107.16 USD due December 14, 2026 View invoice online Auto- recharge credits", "karte_paypal", D(2026, 12, 14), D(2026, 12, 14), id="14b Stripe USD due Auto-recharge"),  # noqa: E501
    pytest.param("DerBetrag in Höhe von 22.98 € wird von uns abgebucht am 07-12-2026 von Ihrem Standardzahlungsmittel . Rechnung zahlbar nach Erhalt.", "karte_paypal", None, D(2026, 12, 7), id="15 Standardzahlungsmittel abgebucht"),  # noqa: E501
    pytest.param("Zahlungsbedingung : Zahlbar innerhalb von 14 Tagen. Bitte verwenden Sie NUR die o.g. Bankverbindung! IBAN: DE89370400440532013000", "ueberweisung", D(2027, 1, 5), D(2026, 12, 22), id="16 Zahlungsbedingung 14 Tage"),  # noqa: E501
]


@pytest.mark.parametrize(("text", "methode", "faellig", "dokumentdatum"), BESTAND)
def test_bestandstexte(text, methode, faellig, dokumentdatum):
    r = detect(text, document_date=dokumentdatum)
    assert (r.method, r.due_date) == (methode, faellig)
