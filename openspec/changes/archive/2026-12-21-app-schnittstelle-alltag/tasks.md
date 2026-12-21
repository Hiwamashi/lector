## 1. Grundlagen

- [x] 1.1 Fehlerformat um optionales `details` erweitern; `httpx.HTTPError` unter `/api/` als 502 `paperless_unavailable` (D5, D9); Tests für bestehende Fehlerantworten bleiben grün
- [x] 1.2 `GET /api/v1/features` und Bereichs-Abhängigkeiten mit 404 `feature_disabled` (D3)
- [x] 1.3 Datei-Hilfen aus `main.py` nach `app/dateiauslieferung.py` verschieben, Web unverändert (D7)
- [x] 1.4 `_overview_context` und `_recipient_context` als reine Funktionen auslagern, Web nutzt sie weiter (D2)
- [x] 1.5 `Repository.notify_paperless` (`pl:<id>`) und Aufrufe in den Pflege-Methoden (D8)

## 2. Paperless-Endpunkte (`app/api_paperless.py`)

- [x] 2.1 Archiv und Stammdaten
- [x] 2.2 Dokumentansicht und Datei-Endpunkte (Vorschau, Original)
- [x] 2.3 Metadaten-PATCH mit Abbildung auf `MetadataForm` und Fehlerabbildung (D5)
- [x] 2.4 Notizen anlegen/löschen, Dokument löschen
- [x] 2.5 Empfänger-Liste, Empfänger setzen, KI-Vorschlag
- [x] 2.6 Tests je Endpunkt (Erfolg, 404, 401 ohne Sitzung, `feature_disabled`, Fehlerfälle)

## 3. Rechnungs-Endpunkte (`app/api_invoices.py`)

- [x] 3.1 Liste und Detail mit `epc_payload` (D6)
- [x] 3.2 Zahldaten korrigieren, „überwiesen“ setzen/zurücknehmen
- [x] 3.3 SevDesk-Angaben in Liste und Detail (Einstufung, Abgleich, Sperren, Kandidaten) (D10)
- [x] 3.4 `decide_voucher_match` aus der Web-Route auslagern; Export, Belegabgleich, Belegabzug und Stand über die Schnittstelle (D10)
- [x] 3.5 Tests (gleiche Treffer wie die Web-Übersicht, EPC nur bei gültigen Daten, Filter „offen“, Export mit Rückfrage/Bestätigung/Sperre, Belegabgleich inkl. `match_not_open`, Web-Route unverändert)

## 4. Doku und Rollout

- [x] 4.1 `feature-documentation/app-schnittstelle.md` um alle neuen Endpunkte mit Beispielen und Fehlercodes, Ereignis `pl:<id>`; `prd/PROGRESS.md`
- [x] 4.2 Ganze Suite und ruff; Review des Diffs
- [x] 4.3 Rollout per Komodo; Stichprobe im Container: Funktionsauskunft, Archivsuche, Dokumentansicht, Rechnungsdetail und SevDesk-Stand mit einer frischen Sitzung (kein Export aus der Stichprobe), ohne Token auszugeben — 2026-12-21: Image aus Merge `9363b08` (PR #44) läuft. Stichprobe über eine angemeldete Browser-Sitzung (kein Token ausgegeben): Bereiche alle aktiv; Archivsuche „Versicherung“ bis 31.12.2023 = 180 wie im Web; Stammdaten 280/5/81; Dokumentansicht mit `modified`, `metadata`, `invoice_id`; Datei als `application/pdf`; Rechnungen „offen“ 200 (Grenze erreicht, `truncated`); Rechnungsdetail mit EPC-Text und SevDesk-Angaben; SevDesk-Stand; Empfängerliste. Kein Export ausgelöst
