# Zahlart und Fälligkeit

**Module:** `app/zahlart.py` (Erkennung, rein und ohne Netzwerk), `app/paperless_sync.py` (Felder auflösen, Erkennung, Nachlauf, Korrektur), `app/repository.py` (Spalten, Vergleich, Filter), `app/main.py` (Korrektur-Route, Filter, Anzeige), `app/config.py` (Feldnamen, Portionsgröße).
Tests: `tests/test_zahlart.py`, `tests/test_zahlart_sync.py`.

## Zweck

Lector bestimmt je Rechnung, wie sie bezahlt wird, und bis wann. Die Zahlart ist eine von fünf Stufen: Überweisung, Lastschrift, Karte/PayPal, bereits bezahlt oder unbekannt. Beides landet als Feld in Paperless (siehe unten). So sieht man ohne Blick ins Dokument, welche Rechnungen noch überwiesen werden müssen.

Die Erkennung ist deterministisch. Es gibt keinen KI-Aufruf und keine neue externe Anbindung. Ein Fälligkeitsdatum wird nie erfunden.

## Erkennung

Einstieg ist `detect(text, *, einvoice_xml=None, document_date=None)` in `app/zahlart.py`. Ergebnis ist ein `PaymentMethodResult` mit diesen Feldern:

- `method`: `ueberweisung`, `lastschrift`, `karte_paypal`, `bezahlt` oder `unbekannt`. Die Beschriftungen stehen in `PAYMENT_LABELS`: „Überweisung“, „Lastschrift“, „Karte/PayPal“, „Bereits bezahlt“, „Unbekannt“.
- `due_date`: Fälligkeitsdatum oder `None`.
- `source`: `einvoice` (aus der E-Rechnung) oder `text`. Die Herkunft `manual` setzt erst die Korrektur von Hand.
- `hint`: der begründende Satz aus dem Text, auf 200 Zeichen gekürzt. Bei E-Rechnungen steht hier `E-Rechnung: Zahlungsmittelcode <Code>`.

### E-Rechnung zuerst

Eine E-Rechnung gewinnt vor dem Text. Der Zahlungsmittelcode (UNTDID 4461) bestimmt die Zahlart:

| Code | Zahlart |
|---|---|
| 30, 31, 42, 58 | Überweisung |
| 49, 59 | Lastschrift |
| 48, 54, 55 | Karte/PayPal |

UBL liest das Element `PaymentMeansCode`, CII den `TypeCode` in `SpecifiedTradeSettlementPaymentMeans`. Steht kein bekannter Code im XML, entscheidet der Text.

### Textregeln

Ohne Zahlungsmittel aus der E-Rechnung prüft Lector die Regeln in dieser Rangfolge. Der erste Treffer gewinnt:

| Rang | Zahlart | Signale (Auszug) |
|---|---|---|
| 1 | Bereits bezahlt | „bereits bezahlt“, „beglichen“, „dankend erhalten“, „Zahlung eingegangen“, „bezahlt am“, „already paid“, „paid in full“, „amount paid“, „Zahlungsmittel: Onlinezahlung“ (Kaufbeleg) |
| 2 | Lastschrift | „Lastschrift“, „Einzugsermächtigung“, „Bankeinzug“, „SEPA-Mandat“, „Mandatsreferenz“, „Gläubiger-ID“, „direct debit“ |
| 3 | Lastschrift (schwach) | „eingezogen“, „abgebucht“, „abbuchen“, „einziehen“. Zählt nur, wenn im selben Satz kein Kartenwort steht |
| 4 | Karte/PayPal | „PayPal“, „Kreditkarte“, „Visa“, „Mastercard“, „American Express“, „Girocard“, „EC-Karte“, „Kartenzahlung“. Schwach: „online bezahlen“, „Standardzahlungsmittel“, „hinterlegtes Zahlungsmittel“, „Apple Pay“, „Google Pay“. Automatische Abrechnung über das hinterlegte Zahlungsmittel („Bitte nicht bezahlen“, „wird automatisch belastet“, „automatically charged“), siehe unten |
| 5 | Überweisung | „überweisen“, „Überweisung“, „Bankverbindung“, „bank transfer“, „wire transfer“, „please transfer“ |

Die vollständigen Muster stehen in `app/zahlart.py` (`_PAID_RE`, `_DEBIT_RE`, `_DEBIT_WEAK_RE`, `_CARD_RE`, `_TRANSFER_RE`).

Besonderheiten:

- **Eigene IBAN im Fuß:** Findet sich kein Signal, aber eine gültige IBAN im Text, gilt Überweisung. Die IBAN darf Leerzeichen enthalten, auch nach dem Ländercode (etwa „DE 89 3704 …“). Der Hinweis zeigt den Ausschnitt um die IBAN. Eine Lastschrift mit eigener IBAN im Fuß bleibt Lastschrift, weil die Lastschrift-Signale vorher greifen.
- **Konditional vor „bereits bezahlt“:** Steht kurz vor dem Treffer ein Wort wie „falls“, „sofern“, „wenn“ oder „if“ im selben Satz, zählt das Signal „bereits bezahlt“ nicht. Das trifft etwa Mahnungen.
- **Schwaches Lastschrift-Signal:** Steht im selben Satz ein Kartenwort, wird das schwache Signal übergangen. Dann kann Karte/PayPal greifen.
- **Automatische Abrechnung:** „Bitte nicht bezahlen“ und „über die ausgewählte Zahlungsmethode abgerechnet“ zählen für sich. „Automatisch“ zählt mit „belastet“ oder „abgerechnet“ im selben Satz, ebenso „automatically charged“, „automatically billed“ und „will be charged automatically“. Ein bloßes „belastet“ ist kein Signal. Die Abrechnung löst das hinterlegte Zahlungsmittel aus, daher ergibt sie Karte/PayPal. Steht im selben Satz ein Bankbezug („Bankkonto“, „SEPA“, „Lastschrift“, „bank account“), wird daraus Lastschrift. Der Hinweis ist dann dieser Satz. Der Text sagt nicht, welches Zahlungsmittel tatsächlich hinterlegt ist.
- **Onlinezahlung:** „Zahlungsmittel: Onlinezahlung“ bzw. „Zahlungsart: Onlinezahlung“ auf Kaufbelegen gilt als bereits bezahlt. „Onlinezahlung möglich“ ist kein Signal. Auch eine Zeile „Bestelldatum … Zahlungsmittel … Onlinezahlung“ zählt.
- **Datumsformate:** Zusätzlich erkennt Lector `15/01/2027` (immer Tag/Monat/Jahr, nie Monat/Tag) und `Jun4, 2026` (Monatsname ohne Leerzeichen zur Zahl). Ein deutscher Wochentag direkt vor dem Datum, etwa „Freitag, 15. Januar 2027“, stört die Erkennung nicht.

### Fälligkeit

Das Fälligkeitsdatum übernimmt der erste Treffer dieser Reihenfolge:

1. **E-Rechnung:** `DueDate` (UBL), `PaymentDueDate` oder `DueDateDateTime` (CII). Dieser Wert wird nicht auf Plausibilität geprüft.
2. **Datum nach Schlüsselwort im Text:** „zahlbar bis“, „zahlbar am“, „fällig am“, „fällig bis“, „Zahlungsziel“, „zu zahlen bis“, „bis zum“, „spätestens bis“, „Zahlungsfrist“, „due date“, „due by“, „due on“, „due“ (auch ohne „date“), „payable by“, „payment due“, „pay by“ sowie „überweisen/zahlen/begleichen Sie … bis“. Akzeptierte Formate: `15.01.2027`, `15.01.27`, `2027-01-15`, `15/01/2027`, `15. Januar 2027`, `Jun4, 2026`, `January 15, 2027`.
   Treffer werden übergangen, wenn 40 Zeichen davor Begriffe wie „Leistung“, „Zeitraum“, „Lieferung“, „geliefert“, „period“ oder „Abrechnung“ stehen. „Bis zum“ bei einem Leistungszeitraum ist damit keine Frist.
3. **Frist in Tagen ab dem Rechnungsdatum:** etwa „innerhalb von 14 Tagen“, „binnen 14 Tagen“, „within 14 days“, „zahlbar in 14 Tagen“, „net 14 days“ oder „14 Tage nach Rechnungsdatum“ (auch Erhalt oder Eingang). Ergebnis ist das Dokumentdatum plus die Tage. Ohne Dokumentdatum gibt es keine Frist.

Plausibilität: Ein Datum aus dem Text zählt nur, wenn es von 7 Tage vor bis 180 Tage nach dem Dokumentdatum liegt. Sonst sucht Lector weiter; findet sich nichts, bleibt die Fälligkeit leer. Ohne Dokumentdatum entfällt die Prüfung. Das Dokumentdatum ist das Erstellungsdatum des Dokuments in Paperless (`created`).

Bei der Zahlart „bereits bezahlt“ bleibt die Fälligkeit leer.

## Paperless-Felder

| Feld | ENV | Standard | Typ | Werte |
|---|---|---|---|---|
| Zahlart | `CF_PAYMENT_METHOD` | `Zahlart` | Auswahl | Überweisung, Lastschrift, Karte/PayPal, Bereits bezahlt, Unbekannt |
| Fälligkeit | `CF_DUE_DATE` | `Fällig am` | Datum | Fälligkeitsdatum |

- Lector gleicht die Optionen über die Beschriftung ab, ohne Groß- und Kleinschreibung. Lokal speichert es den Schlüssel (`ueberweisung`, `lastschrift`, `karte_paypal`, `bezahlt`, `unbekannt`).
- Fehlt das Feld oder eine Option, legt Lector beides nur bei `PAPERLESS_AUTO_CREATE_FIELDS=true` an. Ohne Auto-Anlage schreibt Lector dann nichts nach Paperless. Die Erkennung wird trotzdem lokal gespeichert, und das Log nennt die fehlende Option.
- Ist das Auswahlfeld nicht auflösbar, gilt dasselbe: nur lokal, mit Warnung im Log.

## Vorrang (D7)

Ein Wert in Paperless gewinnt. Die Erkennung schreibt nur in ein Feld, das lokal leer ist.

| In Paperless | Lokal | Ergebnis |
|---|---|---|
| leer | leer | Erkennung, Rückschrieb nach Paperless. Herkunft `einvoice` oder `text` |
| leer | gesetzt | lokaler Wert bleibt stehen |
| gesetzt, wie lokal | gesetzt | Herkunft und Hinweis bleiben, auch `manual` |
| gesetzt, abweichend | gesetzt | Paperless-Wert übernommen, Herkunft `paperless`, Hinweis verworfen |
| gesetzt, nicht auflösbar | beliebig | lokal unverändert, Warnung im Log |

Die Fälligkeit folgt derselben Logik: Ein Datum in Paperless wird übernommen. Ist das Feld in Paperless leer, bleibt der lokale Wert.

Die Erkennung überschreibt nie eine vorhandene lokale Zahlart, auch keine von Hand gesetzte. Weicht der Paperless-Wert ab, gewinnt beim nächsten Sync Paperless.

## Nachlauf (D8)

Zwei Wege füllen die Zahlart:

1. **Neue Rechnung:** Ist die Rechnung im Lauf neu und hat Paperless keine Zahlart, erkennt Lector sie sofort und schreibt zurück (in `_sync_invoices`).
2. **Bestand:** `_backfill_payment_methods` läuft in `sync_once()` nach `_sync_invoices`. Er nimmt bis zu `PAYMENT_BACKFILL_BATCH` Rechnungen ohne lokale Zahlart, älteste zuerst. Standard sind 50 je Lauf; bei 800 offenen Rechnungen sind das 16 Läufe.

Regeln des Nachlaufs:

- Nur Dokumente des laufenden Abrufs zählen. Der Text kommt aus der Dokumentenliste des Laufs, ohne Extra-Abruf.
- Eine E-Rechnung lädt Lector je Rechnung und Prozess nur einmal. Scheitert der Abruf, wird er für diese Rechnung im selben Prozess nicht wiederholt; die Erkennung läuft dann über den Text.
- Dokumente, an denen in Paperless schon eine Zahlart steht, übergeht der Nachlauf. Ihren Wert übernimmt der Abgleich.
- Scheitert eine Rechnung (Erkennung oder Rückschrieb), kommt sie im nächsten Lauf ans Ende der Portion. Diese Merkliste liegt nur im Speicher; nach einem Neustart beginnt die Reihenfolge wieder bei der ältesten Rechnung.
- Der Rückschrieb prüft das Dokument vor dem Schreiben frisch. Steht dort inzwischen eine Zahlart, übernimmt Lector sie mit Herkunft „paperless“ und schreibt nichts.
- Schlägt die Auflösung der Zahlart-Felder fehl, erkennt der Lauf lokal nichts. Der nächste Lauf löst die Felder erneut auf.
- Fehlt das Feld zunächst und wird es später angelegt, trägt der Nachtrag die lokal erkannten Werte nach, in derselben Portion wie der Nachlauf. Nachgetragen werden nur die Herkunften `text` und `einvoice`, nie `manual`.
- Grenze: Wird das Feld in Paperless geleert, schreibt Lector einen erkannten Wert beim nächsten Lauf wieder hinein.
- Ist die Zahlart in Paperless gesetzt und „Fällig am“ leer, leert der Sync die lokale Fälligkeit.
- Der Rückschrieb erfolgt je Rechnung. Scheitert er mit einem Fehler, bleibt die lokale Zahlart leer; der nächste Lauf versucht es erneut. Ein Verbindungsfehler bricht den Sync-Lauf ab.
- Bei Kandidaten protokolliert der Lauf `Zahlart nachgetragen: <n> von <m> Rechnungen` auf INFO-Ebene.
## Regelstand und Neubewertung

Die Erkennungsregeln ändern sich. Damit Ergebnisse früherer Regeln nicht stehen bleiben, trägt jede Erkennung ihren Regelstand.

- **Regelstand:** `DETECTOR_VERSION` in `app/zahlart.py` (aktuell `2`). Die Erkennung schreibt ihn bei Herkunft `text` oder `einvoice` in die Spalte `payment_detector_version` (Migration in `app/db.py`). Werte aus Paperless setzen die Spalte auf `NULL`; bei Herkunft `manual` bleibt der gespeicherte Stand unverändert. `NULL` heißt: vor Einführung der Spalte erkannt oder nicht von Lector erkannt. Der Code behandelt `NULL` wie einen älteren Stand.
- **Wann erhöhen:** Wenn eine Änderung in `app/zahlart.py` das Ergebnis früherer Erkennungen ändern kann, also Signalwörter, Rangfolge, Datumsmuster, Fälligkeitsschlüssel oder Plausibilität. Der Code verlangt dies bei jeder Regeländerung, die frühere Ergebnisse ändern kann. Reine Umstrukturierungen ohne Wirkung auf das Ergebnis brauchen keine Erhöhung.
- **Was neu bewertet wird:** Rechnungen mit Zahlart, Herkunft `text` oder `einvoice` und Regelstand `NULL` oder kleiner als `DETECTOR_VERSION`. Die Auswahl macht `Repository.invoices_needing_redetection`. Das ist die Stale-Prüfung: Sie vergleicht den gespeicherten Stand mit `DETECTOR_VERSION`.
- **Was nicht neu bewertet wird:** Herkunft `manual` und `paperless`, Rechnungen ohne Zahlart (die holt der Nachlauf nach) und Rechnungen mit aktuellem Stand.
- **Ablauf:** `_redetect_payments` in `app/paperless_sync.py` läuft in `_backfill_payment_methods` nach dem Nachlauf und nach dem Nachtrag. Er hat eine eigene Auswahl mit derselben Obergrenze `PAYMENT_BACKFILL_BATCH`; die Portion des Nachlaufs teilt er sich nicht. Er arbeitet mit den Dokumenten des laufenden Abrufs. Gescheiterte Rechnungen kommen ans Ende, über dieselbe Merkliste wie beim Nachlauf. Solange `_payment_error` gesetzt ist, läuft die Neubewertung nicht.
- **Gleiches Ergebnis:** Es wird nur der Regelstand auf den aktuellen Stand gesetzt. Nichts wird geschrieben.
- **Anderes Ergebnis:** Lector liest das Dokument in Paperless frisch.
  - Steht dort noch der von Lector geschriebene Wert oder ist das Feld leer, schreibt Lector Zahlart und Fälligkeit nach Paperless und speichert sie lokal mit aktuellem Regelstand.
  - Steht dort ein anderer, auflösbarer Wert, gilt er. Lector speichert ihn lokal mit Herkunft `paperless` und ohne Regelstand. Nach Paperless wird nichts geschrieben, und für diese Rechnung endet die Neubewertung.
  - Ist die neue Zahlart in Paperless keine Option, schreibt Lector nichts, protokolliert eine Warnung und versucht die Rechnung im nächsten Lauf erneut.
  - Ist das Zahlart-Feld in Paperless nicht aufgelöst, speichert Lector das neue Ergebnis nur lokal.
- **Fälligkeit:** Ändert jemand in Paperless nur „Fällig am“ eines von Lector erkannten Eintrags, setzt der nächste Upsert die Herkunft auf `paperless`; der Eintrag fällt damit aus der Neubewertung, und ein von Hand gesetztes Datum bleibt stehen. Ein von Lector geschriebenes Datum ersetzt die neue Erkennung; findet sie kein Datum, leert Lector ein von ihm geschriebenes Feld. Grenze: Setzt jemand in Paperless genau den Wert, den Lector erkannt hat, ist das nicht unterscheidbar und gilt als Lectors Wert.
- **E-Rechnungen:** Stammt der Wert aus der E-Rechnung und fehlt das XML bei der Neubewertung (Abruf gescheitert), ändert Lector nichts, hebt den Regelstand nicht an und versucht es später erneut. Eine Textvermutung ersetzt nie einen E-Rechnungs-Wert.
- **Auto-Abrechnung, Onlinezahlung, Datumsformate (Regelstand 2):** „automatisch … belastet/abgerechnet“ gilt nicht bei Verneinung; „bitte nicht bezahlen“ zählt nur zusammen mit Zahlungsmethode, Zahlungsmittel, abgerechnet oder belastet. „Onlinezahlung“ gilt nicht als bezahlt, wenn der Text eine Zahlungsaufforderung, Frist oder Mahnung enthält. Ein Slash-Datum in englischem Fälligkeitskontext zählt nur, wenn es eindeutig ist (Tag > 12 oder Tag = Monat).
- **Datenreparatur (einmalig):** `_repair_data` in `app/db.py` setzt beim ersten Start mit `PRAGMA user_version` < 1 alle Herkünfte `paperless` auf `text` (Regelstand leer) zurück. Grund: Ein Fehler im Nachtrag hatte Lectors eigene Werte als `paperless` markiert; das Feld „Zahlart“ entstand erst mit diesem Change und wurde nur von Lector befüllt. Der Nachtrag lässt einen in Paperless schon gleichen Wert jetzt unverändert.
- **Fehler:** Scheitert eine Rechnung mit einem anderen Fehler, protokolliert Lector die Ausnahme und versucht es im nächsten Lauf erneut. Ein Verbindungsfehler (`httpx.TransportError`) bricht den Sync-Lauf ab.
- **Log:** `Zahlart neu bewertet: <geprüft> von <Kandidaten> Rechnungen, <geändert> geändert` auf INFO-Ebene (Logger `lector.paperless_sync`). Die Zeile erscheint nur, wenn Kandidaten vorhanden waren. „Geprüft“ zählt die erfolgreich bewerteten Rechnungen, gescheiterte nicht. „Geändert“ zählt nur die Rechnungen, die Lector neu geschrieben hat.

## Korrektur von Hand

`PaperlessSync.set_payment_method(invoice_id, method, due_date)` speichert eine Korrektur:

1. Eine unbekannte Zahlart wirft `ValueError`. Eine unbekannte Rechnung ergibt `False`.
2. Ist der Sync aktiv (Feature-Flag, URL und Token gesetzt), schreibt Lector Zahlart und Fälligkeit zuerst nach Paperless. Ein leeres Datum leert das Feld.
3. Scheitert das Schreiben, reicht Lector die Ausnahme weiter. Lokal ändert sich nichts.
4. Danach speichert Lector Zahlart, Fälligkeit und die Herkunft `manual`. Der Hinweis bleibt unverändert.

Fehlt in Paperless das Feld oder die Option, wirft `set_payment_method` einen `ValueError` mit verständlicher Meldung. Lokal wird dann nichts gespeichert. Dasselbe gilt, wenn das Feld wegen eines Auflösefehlers nicht auflösbar ist.

Die Weboberfläche ruft dafür `POST /invoices/{invoice_id}/payment-method` auf (Formfelder `payment_method` und `due_date`, Route in `app/main.py`). Ungültige Zahlart oder Datum ergibt 400, eine unbekannte Rechnung 404, ein fehlendes Feld oder eine fehlende Option 409 als Meldung. Ist Paperless nicht erreichbar, antwortet die Seite mit 503. Lokal bleibt in allen Fehlerfällen alles beim Alten. Das Formular steht in `app/templates/partials/invoice_sections.html`. Die API antwortet bei fehlendem Feld mit 409 `payment_field_missing` und bei Paperless-Ausfall mit 502 `paperless_unavailable` ([app-schnittstelle.md](../app-schnittstelle.md#zahlart-korrigieren)).

Bekannte Lücke: `set_payment_method` hält den Sync-Lock nicht zwischen dem Schreiben nach Paperless und dem lokalen Speichern. Läuft in diesem Fenster ein Sync, der den alten Paperless-Wert gelesen hat, kann er die lokale Zahlart kurz auf den alten Wert zurücksetzen. Der nächste Lauf übernimmt wieder den Paperless-Wert.

## Filter „Zu überweisen“

Die Rechnungsübersicht hat die Checkbox „Zu überweisen“. Sie setzt den Parameter `zahlart=offen`. Dann gilt:

- Zahlart ist Überweisung oder unbekannt, und die Rechnung ist nicht überwiesen (`Repository.list_invoices(payment_open=True)`).
- Rechnungen ohne erkannte Zahlart fallen heraus.
- Ohne eigene Sortierung sortiert die Liste nach Fälligkeit, früheste zuerst. Leere Fälligkeit steht am Ende.
- Der Filter wirkt in SQL und gehört nicht zu den Python-Filtern der Übersicht. Die Ladegrenze ist deshalb die der ungefilterten Liste: 200 Rechnungen (`UNFILTERED_LIMIT`), nicht 5000. Liegen mehr Treffer vor, meldet der Kontext `truncated`. Die Web-Übersicht blättert nicht; die App blättert mit `limit` und `offset` ([app-schnittstelle.md](../app-schnittstelle.md)).

Überfällige Rechnungen markiert die Liste, wenn die Fälligkeit vor heute liegt, die Zahlart Überweisung oder unbekannt ist und nicht überwiesen (`_is_overdue` in `app/main.py`).

## Schnittstelle im Code

- `Repository.set_payment_info(invoice_id, method, due_date, source, hint, detector_version)`: speichert Zahlart, Fälligkeit und Herkunft. Ohne `hint` bleibt der Hinweis stehen; ohne `detector_version` bleibt der gespeicherte Regelstand stehen.
- `Repository.invoices_needing_redetection(limit, paperless_ids, prefer_last, *, version)`: Rechnungen mit älterem Regelstand (Neubewertung).
- `Repository.invoices_without_payment_method(limit, paperless_ids=None)`: Rechnungen ohne Zahlart, älteste zuerst.
- `Repository.upsert_invoices` mit `InvoiceUpsert.payment_method` und `due_date`: Werte aus Paperless. `_UNSET` lässt den lokalen Wert stehen. Zahlart und Fälligkeit zählen zu den verglichenen Angaben der Änderungserkennung; eine Änderung löst Schreiben und Live-Signal aus (siehe [sync-und-aktionen.md](sync-und-aktionen.md)).
- Spalten in `paperless_invoices`: `payment_method`, `payment_source` (`einvoice`, `text`, `manual`, `paperless`), `payment_hint`, `due_date` und `payment_detector_version` (Regelstand, siehe [Regelstand und Neubewertung](#regelstand-und-neubewertung)). Die Migration steht in `app/db.py`. NULL bei `payment_method` heißt „noch nicht erkannt“.

Die JSON-Schnittstelle liefert `payment_method`, `due_date` und `payment_source` in jeder Rechnung, `payment_hint` im Detail, filtert mit `zahlart=offen` und korrigiert mit `PUT /api/v1/invoices/{invoice_id}/payment-method`. Einzelheiten in [app-schnittstelle.md](../app-schnittstelle.md#zahlart-korrigieren).

## Konfiguration

Gilt nur mit `FEATURE_PAPERLESS_SYNC` (siehe `enabled` in `PaperlessSync`). Die Variablen stehen auch in [konfiguration.md](../konfiguration.md).

| ENV | Default | Bedeutung |
|---|---|---|
| `CF_PAYMENT_METHOD` | `Zahlart` | Name des Auswahlfeldes in Paperless |
| `CF_DUE_DATE` | `Fällig am` | Name des Datumsfeldes in Paperless |
| `PAYMENT_BACKFILL_BATCH` | `50` | Rechnungen ohne Zahlart, die ein Sync-Lauf nachträglich erkennt (mindestens 1) |

## Bekannte Grenzen

- **Kleine Stichprobe:** Die Signalwörter sind an 16 Rechnungstexten aus dem Bestand geschärft. Sie stehen als Fälle in `tests/test_zahlart.py` (`BESTAND`). Gegenprobe (2026-12-23) mit 25 ungesehenen Bestandsdokumenten, darunter 2 Gehaltsabrechnungen, die als Rechnung nicht vorkommen: ohne groben Fehler. Daraus kamen drei Nachschärfungen (Stripe-Rechnungen mit „Online bezahlen“, OVH mit „Standardzahlungsmittel“, „Zahlbar innerhalb von 14 Tagen“), dazu zwei Fehlklassifikationen aus dem Review (Mahnung mit „Sollten Sie bereits …“, „Amount paid: 0,00“). Rechnungen ohne jedes Signal (etwa reine Bestellbestätigungen) bleiben „unbekannt“ und erscheinen unter „Zu überweisen“. Abnahme am 2026-12-24 nach dem Rollout: Die Stichprobe zeigte Lücken bei automatischer Abbuchung (SaaS-Rechnungen), „Onlinezahlung“, IBAN mit Leerzeichen nach dem Ländercode und weiteren Datumsformaten. Behoben mit Regelstand 2 (siehe [Regelstand und Neubewertung](#regelstand-und-neubewertung)).
- **OVH:** OVH-Rechnungen nennen „Standardzahlungsmittel“. Das Wort zählt als schwaches Kartensignal. Fall 15 in `tests/test_zahlart.py` prüft, dass daraus `karte_paypal` wird. Ob das dem tatsächlich hinterlegten Zahlungsmittel entspricht, sagt der Text nicht.
- **Stripe:** „Online bezahlen“ zählt als schwaches Kartensignal. Stripe-Rechnungen ergeben daher Karte/PayPal. Der Text sagt damit nicht, welches Zahlungsmittel tatsächlich hinterlegt ist.
- **Fenster ohne Lock:** siehe [Korrektur von Hand](#korrektur-von-hand).
- **Fälligkeit aus der E-Rechnung:** ohne Plausibilitätsprüfung.
- **Kein Text in Paperless:** Fehlt der Text, bleibt eine Rechnung ohne E-Rechnung-Zahlungsmittel auf `unbekannt`.
- **Umbenannte Optionen:** Eine in Paperless umbenannte Option ist nicht auflösbar. Lector lässt den Wert lokal unverändert und warnt.
- **Keine automatische Zahlung:** Die Zahlart setzt nie „überwiesen“, auch nicht bei „bereits bezahlt“.

## Zusammenhänge

- [girocode.md](girocode.md): GiroCode-Zahldaten. Die Zahlart ist davon getrennt.
- [sync-und-aktionen.md](sync-und-aktionen.md): Ablauf von `sync_once()` und Änderungserkennung.
- [rechnungs-ui.md](rechnungs-ui.md): Spalten, Filter und Dokumentansicht.
- [../app-schnittstelle.md](../app-schnittstelle.md): JSON-Schnittstelle (Felder, Filter, Korrektur-Route).
- [../konfiguration.md](../konfiguration.md): ENV-Variablen.
