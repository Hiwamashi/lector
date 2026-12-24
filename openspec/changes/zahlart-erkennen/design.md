# Design

## Context

Der Rechnungs-Sync (`app/paperless_sync.py`) liest Rechnungen aus Paperless und zieht bei `giro_status == none` die Zahldaten aus E-Rechnung oder OCR-Text (`app/girocode.py`). IBAN und Betrag schreibt er als Custom Fields zurück; Empfänger und Beleg-Vermerk spiegelt er aus Paperless (`_mirrored_fields`). `_resolve` legt Felder bei `PAPERLESS_AUTO_CREATE_FIELDS=true` an; für Auswahlfelder gibt es schon das Muster des Empfänger-Feldes (Option-IDs über `label_to_id`). „Überwiesen“ ist ein eigenes Feld (`CF_PAID`, boolesch) und das Tag `überwiesen`; der Schnellfilter „offen“ nutzt `paid=False`. `PaperlessDocument.content` liefert den OCR-Text. PRODUCT.md verlangt „deterministisch vor clever“.

## Goals / Non-Goals

**Goals:**
- Nachvollziehbare Erkennung mit gespeichertem Hinweis (welcher Satz, welche Regel).
- Paperless als Quelle der Wahrheit, sobald ein Wert dort steht.
- Kein spürbarer Mehraufwand im Sync bei unveränderten Rechnungen.

**Non-Goals:**
- Kein KI-Aufruf, keine neue externe Anbindung.
- `paid` wird nicht automatisch gesetzt, auch nicht bei Zahlart `bezahlt`. „Überwiesen“ bleibt eine Handlung des Nutzers.

## Decisions

**D1 – Eigenes, reines Modul `app/zahlart.py`.** `detect(text, *, einvoice_xml=None, document_date=None) -> PaymentMethodResult(method, due_date, source, hint)`. Kein Netzwerk, voll unit-testbar wie `girocode.py`. Alternative: Erweiterung von `girocode.py`, verworfen, weil GiroCode ein Ausgabeformat ist und die Zahlart auch ohne IBAN gilt.

**D2 – Regeln mit Rangfolge.** Signalwort-Listen je Zahlart (deutsch und englisch, Groß-/Kleinschreibung egal, Zeilenumbrüche als Leerraum). Rangfolge bezahlt > Lastschrift > Karte/PayPal > Überweisung. Überweisung gilt auch ohne Signalwort, wenn eine gültige IBAN im Text steht, die nicht als Lastschrift-Mandat (Gläubiger-ID, Mandatsreferenz) markiert ist. Fallstrick: Viele Rechnungen nennen die eigene IBAN im Fuß, auch bei Lastschrift; deshalb hat Lastschrift Vorrang vor einer bloßen IBAN. Der Hinweis speichert den gefundenen Satz (gekürzt auf 200 Zeichen).

**D3 – E-Rechnung zuerst.** UBL `PaymentMeansCode`, CII `SpecifiedTradeSettlementPaymentMeans/TypeCode`: 30, 31, 42, 58 → Überweisung; 49, 59 → Lastschrift; 48, 54, 55 → Karte. Fälligkeit aus UBL `DueDate` bzw. `PaymentDueDate`, CII `SpecifiedTradePaymentTerms/DueDateDateTime`. Unbekannter Code → Textregeln. Namespace-agnostisch wie in `girocode.py`, mit expliziten `is None`-Prüfungen.

**D4 – Fälligkeit.** Reihenfolge: E-Rechnung, Datum nach „zahlbar bis / fällig am / Zahlungsziel / bis zum / due date“, Frist „innerhalb (von) N Tagen“ plus Dokumentdatum. Plausibilität: Datum zwischen Dokumentdatum minus 7 Tage und plus 180 Tage, sonst verworfen. Bei `bezahlt` bleibt die Fälligkeit leer.

**D5 – Paperless-Felder.** `CF_PAYMENT_METHOD` (Standard „Zahlart“, Typ `select`, Optionen „Überweisung“, „Lastschrift“, „Karte/PayPal“, „Bereits bezahlt“, „Unbekannt“) und `CF_DUE_DATE` (Standard „Fällig am“, Typ `date`). Fehlende Optionen ergänzt Lector beim Auflösen nur bei Auto-Anlage. Lokal stehen die Schlüssel (`ueberweisung` …), nicht die Beschriftungen.

**D6 – Daten lokal.** Neue Spalten in `paperless_invoices`: `payment_method`, `payment_source` (`einvoice|text|manual|paperless`), `payment_hint`, `due_date`, per `_MIGRATIONS`. `NULL` bei `payment_method` heißt „noch nicht erkannt“ und steuert den Nachlauf.

**D7 – Vorrang und Spiegeln.** Steht in Paperless ein Wert, übernimmt Lector ihn mit Herkunft `paperless` (bzw. behält `manual`, wenn er gleich ist) und erkennt nicht. Nur wenn das Feld leer ist, erkennt Lector und schreibt. Eine Korrektur von Hand schreibt sofort nach Paperless; danach greift dieselbe Regel, die Erkennung überschreibt also nie. Zahlart und Fälligkeit kommen zu den verglichenen Angaben der Änderungserkennung (`rechnungs-sync`).

**D8 – Nachlauf.** Nach `_sync_invoices` ein Schritt `_backfill_payment_methods`: bis zu `PAYMENT_BACKFILL_BATCH` (Standard 50) Rechnungen mit `payment_method IS NULL`. Der Text kommt aus der bereits geladenen Dokumentenliste des Laufs, also ohne zusätzlichen Abruf; nur bei E-Rechnungen wird das Original geladen, wie heute bei der GiroCode-Auslese. Schreiben nach Paperless gesammelt über die bestehende Sammeländerung, sonst einzeln.

**D9 – Filter „Zu überweisen“.** `payment_method IN ('ueberweisung','unbekannt') AND paid = 0`, Sortierung `due_date` aufsteigend, leere Fälligkeit zuletzt. Unbekannt gehört dazu, damit nichts durchrutscht. Gleicher Parameter `zahlart=offen` in Web und `/api/v1/invoices`.

**D10 – Neubewertung eigener Werte (Nachtrag nach der Abnahme).** Die Stichprobe am Bestand zeigte Lücken (automatische Abbuchung bei SaaS, „Onlinezahlung“, IBAN mit Leerzeichen nach dem Ländercode, weitere Datumsformate). Nach D7 bliebe ein einmal geschriebenes „Unbekannt“ für immer stehen. Darum: `DETECTOR_VERSION` in `app/zahlart.py` benennt den Regelstand; die Erkennung speichert ihn in `payment_detector_version`. Rechnungen mit Herkunft `text`/`einvoice` und älterem oder leerem Regelstand werden im Nachlauf (gleiche Portion) neu erkannt. Gleiches Ergebnis: nur der Regelstand steigt. Anderes Ergebnis: Schreiben nach Paperless, aber nur, wenn dort noch der lokale Wert steht (frisch gelesen); sonst gilt der Paperless-Wert, und der Regelstand steigt trotzdem, damit es keine Endlosschleife gibt. `manual` und `paperless` sind ausgenommen. Verworfen: alle Werte ohne Herkunftsprüfung neu schreiben (überschriebe Korrekturen von Agenten).

## Risks / Trade-offs

- [Falsche Erkennung bei Rechnungen mit Fuß-IBAN und Lastschrift] → Rangfolge D2, Hinweis sichtbar, Korrektur von Hand, Tests mit echten Beispieltexten aus dem Bestand.
- [Paperless-Auswahlfeld mit abweichenden Optionen, etwa von Hand umbenannt] → Abgleich über Beschriftung ohne Groß-/Kleinschreibung; unbekannte Option gilt als „nicht auflösbar“ und bleibt unverändert, mit Warnung.
- [Nachlauf erzeugt viele Paperless-Schreibzugriffe] → Portionen je Lauf, Schreiben nur bei leerem Feld.
- [Frieda liest Paperless über den Agenten-Benutzer] → Die Felder müssen für die Gruppe `agents` sichtbar sein; Custom Fields sind in Paperless global, die Dokumentfreigabe regelt `agenten-zugang`.

## Migration Plan

Migration der Spalten beim Start. Rollout über Komodo wie gewohnt. Felder entstehen beim ersten Sync (Auto-Anlage ist produktiv an). Rollback: altes Image; die neuen Spalten und Felder stören die alte Version nicht.

## Open Questions

- Genaue Signalwort-Listen: werden mit echten Rechnungstexten aus dem Bestand geschärft (Aufgabe 1.3), ohne die Spec zu ändern.
