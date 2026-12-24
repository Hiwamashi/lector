# Tasks

## 1. Erkennung

- [x] 1.1 `app/zahlart.py` mit `detect()` und `PaymentMethodResult` nach D1–D4 anlegen; Prüfung: `tests/test_zahlart.py` deckt alle Spec-Szenarien zu Zahlart und Fälligkeit ab
- [x] 1.2 E-Rechnungs-Pfad (UBL und CII) mit Zahlungsmittel-Codes und Fälligkeit; Prüfung: Tests mit je einer UBL- und CII-Beispieldatei
- [x] 1.3 Signalwörter an 20–30 echten Rechnungstexten aus dem Bestand schärfen (anonymisierte Ausschnitte als Testfälle); Prüfung: Trefferquote im Test dokumentiert, keine Lastschrift als Überweisung

## 2. Daten und Paperless

- [x] 2.1 Spalten `payment_method`, `payment_source`, `payment_hint`, `due_date` per Migration, Repository-Methoden zum Lesen und Schreiben; Prüfung: Migrationstest auf bestehender Datenbank
- [x] 2.2 Einstellungen `CF_PAYMENT_METHOD`, `CF_DUE_DATE`, `PAYMENT_BACKFILL_BATCH` in `app/config.py` und `.env.example`; Prüfung: `tests/test_config.py`
- [x] 2.3 Felder in `_resolve` auflösen und anlegen (Auswahlfeld mit Optionen, D5); Prüfung: Test mit Fake-Paperless, auch ohne Auto-Anlage (Warnung, nichts geschrieben)

## 3. Sync

- [x] 3.1 Erkennung bei neuen Rechnungen, Rückschreiben nur bei leerem Feld, Spiegeln aus Paperless mit Vorrang (D7); Prüfung: Tests zu „Wert in Paperless gesetzt“ und „Neue Rechnung“
- [x] 3.2 Zahlart und Fälligkeit in die Änderungserkennung aufnehmen; Prüfung: Test „Zahlart in Paperless geändert“ erzeugt genau ein Live-Signal, „Nichts geändert“ keins
- [x] 3.3 Nachlauf `_backfill_payment_methods` in Portionen (D8); Prüfung: Test mit 120 offenen Rechnungen und Portion 50 braucht drei Läufe; bestehender Bedienbarkeitstest des Syncs bleibt grün

## 4. Oberfläche und Schnittstelle

- [x] 4.1 Spalten Zahlart und Fälligkeit in der Rechnungsübersicht, Schnellfilter „Zu überweisen“ mit Sortierung (D9); Prüfung: Web-Test für Filter und Sortierung
- [x] 4.2 Dokumentansicht: Zahlart, Fälligkeit, Herkunft, Hinweis; Formular zur Korrektur, schreibt nach Paperless; Prüfung: Web-Test „Korrektur“
- [x] 4.3 `/api/v1/invoices`: Felder `payment_method`, `due_date`, `payment_source` und Filter `zahlart=offen`; Prüfung: API-Test, bestehende API-Tests unverändert grün
- [x] 4.4 Sichtprüfung bei 1440 und 390 px, hell und dunkel; Prüfung: Screenshots ohne Befund

## 5. Doku und Abschluss

- [x] 5.1 `feature-documentation/paperless-integration/zahlart.md` neu; `girocode.md`, `rechnungs-ui.md`, `sync-und-aktionen.md`, `konfiguration.md`, `PRODUCT.md`, `CLAUDE.md`, `prd/PROGRESS.md` nachziehen; Prüfung: Querverweise stimmen
- [x] 5.2 Ganze Testsuite und ruff; Prüfung: alles grün
- [ ] 5.3 Rollout (PR, Image, Komodo) und Abnahme mit dem Nutzer: Stichprobe von 20 Rechnungen, Filter „Zu überweisen“, Feld in Paperless für den Agenten-Benutzer sichtbar; Prüfung: Abnahme in `PROGRESS.md` vermerkt

## 6. Nachbesserung nach der Abnahme

- [x] 6.1 Regeln nachschärfen: automatische Abrechnung über hinterlegtes Zahlungsmittel, „Onlinezahlung“ als Zahlungsmittel, IBAN mit Leerzeichen nach dem Ländercode, Datumsformate TT/MM/JJJJ, „Jun4, 2026“ und Wochentag; Prüfung: anonymisierte Tests je Fall plus Negativtests
- [x] 6.2 Neubewertung eigener Werte nach D10 (Spalte `payment_detector_version`, Portion wie der Nachlauf, Stale-Prüfung); Prüfung: Sync-Tests für geändert, gleich, manuell/Paperless ausgenommen, inzwischen von Hand geändert, Portionsgröße, Migration
- [x] 6.3 Doku (`zahlart.md`, `sync-und-aktionen.md`, `prd/PROGRESS.md`) nachziehen, Review, ganze Testsuite und ruff; Prüfung: alles grün

## Workflow follow-up

- Nach der Abnahme archivieren (`openspec archive zahlart-erkennen -y`) und den Purpose der neuen Spec prüfen.
- Dem Plattform-Agenten melden, dass Frieda die Felder „Zahlart“ und „Fällig am“ lesen kann.
