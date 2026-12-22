# Rechnungen und SevDesk — iOS-App

**Zweck:** Der Reiter Rechnungen listet die Rechnungen aus Lector. Im Detail erzeugt die App den GiroCode aus dem EPC-Text, zeigt die Zahldaten zum Kopieren und erlaubt Korrektur, „überwiesen“ und den SevDesk-Export mit Belegabgleich. Gehört zum Change `openspec/changes/ios-alltag/` (Gruppen 4.1 bis 4.4; D3, D6 in `design.md`; Requirements „Rechnungen sind in der App mit GiroCode bezahlbar“ und „SevDesk-Export und Belegabgleich sind in der App möglich“ in `specs/ios-alltag/spec.md`).

Der Reiter gehört zu den Bereichen in [bereiche.md](bereiche.md). Die Schnittstelle dahinter steht in [../app-schnittstelle.md](../app-schnittstelle.md) und, für den Export, in [../paperless-integration/](../paperless-integration/README.md).

## Dateien

| Datei | Inhalt |
|---|---|
| `ios/Lector/UI/Rechnungen/RechnungsListenModell.swift` | Listenmodell: Suche, Filter „offen“, Sortierung, Blättern mit `offset`, Live-Ersatz einer Zeile |
| `ios/Lector/UI/Rechnungen/RechnungsListenAnsicht.swift` | Listenansicht mit Suche, Filter und Nachladen |
| `ios/Lector/UI/Rechnungen/RechnungsModell.swift` | Detailmodell: Zahldaten, „überwiesen“, SevDesk-Stand, Export, Belegabgleich, Live |
| `ios/Lector/UI/Rechnungen/RechnungsDetailAnsicht.swift` | Detailansicht: GiroCode, Zahldaten-Formular, Verweis auf das Dokument |
| `ios/Lector/UI/Rechnungen/SevdeskAbschnitt.swift` | SevDesk-Abschnitt (nur mit Bereich `sevdesk`): Stand, Einstufung, Abgleich, Sperren, Export |
| `ios/Lector/UI/Rechnungen/RechnungsDarstellung.swift` | Beträge, Datum, Bezeichnungen wie im Web und `enum GiroCode` (QR-Erzeugung, Hinweise) |
| `ios/Lector/Netz/APIClient+Alltag.swift` | `rechnungen(_:)`, `rechnung(id:)`, `zahldatenSpeichern`, `ueberwiesen`, `exportieren`, `belegEntscheiden`, `sevdeskStand`, `sevdeskAbrufen` |

## Liste

`RechnungsAbfrage` sendet `GET /api/v1/invoices` mit diesen Parametern:

| Parameter | Wert in der App |
|---|---|
| `q` | Suchtext |
| `open` | `true` (Voreinstellung: nur nicht überwiesene) oder `false` |
| `sort` | `date` (Voreinstellung), `title`, `correspondent`, `amount`, `giro`, `sevdesk`, `paid` |
| `dir` | `desc` (Voreinstellung) oder `asc` |
| `limit` | 100 (`RechnungsAbfrage.seitengroesse`) |
| `offset` | Anzahl bereits geladener Rechnungen |

Blättern:

- Die erste Seite hat 100 Zeilen. Weitere Seiten holt `weitereLaden()` mit `offset` = bisher geladene Anzahl, bis die Antwort `truncated: false` meldet.
- Doppelte Rechnungen (durch neu hinzugekommene Einträge zwischen zwei Seiten) hängt die App nicht noch einmal an.
- Nach einem Wiederaufbau der Live-Verbindung oder bei der Rückkehr lädt `laden(umfang: .behalten)` alle bisher geladenen Zeilen in einer Anfrage, höchstens 200.

Live: `RechnungsListenModell.betreiben()` abonniert `.rechnung` und `.wiederaufgebaut`. Eine `inv:`-Meldung lädt genau diese Rechnung neu und ersetzt ihre Zeile an derselben Stelle (ohne neu zu sortieren). Bei „offen“ verschwindet eine als überwiesen markierte Rechnung. Eine lokale `.geloescht`-Meldung (Dokument wurde gelöscht) entfernt die Zeile mit dieser `paperless_id` (`entfernen(paperlessId:)`).

Verschwundene Rechnung: Meldet der Dienst beim Laden des Details 404 `not_found`, oder wird das Paperless-Dokument der Rechnung über die Dokumentansicht gelöscht (lokale `.geloescht`-Meldung), setzt `RechnungsModell` `verschwunden`. `RechnungsDetailAnsicht` zeigt dann „Die Rechnung gibt es nicht mehr.“ ohne „Erneut versuchen“ und kehrt zurück (`dismiss`).

## Detail und GiroCode

`RechnungsModell` lädt `GET /api/v1/invoices/{id}`. Die Ansicht zeigt:

- **GiroCode:** QR-Code aus `epc_payload` (EPC-Text), lokal erzeugt mit `CIFilter.qrCodeGenerator` (Fehlerkorrektur `M`, Skalierung ohne Glättung, weiße Ruhezone von vier Modulen). Die App prüft den Inhalt nicht; der Dienst liefert `epc_payload` nur für gültige Zahldaten.
- **Hinweis ohne Code** je `giro_status`: `failed` → „Zahldaten ungültig“; `none` → „Keine Zahldaten erkannt“.
- **Zahldaten** einzeln kopierbar: Empfänger, IBAN, BIC, Betrag, Verwendungszweck.
- **„überwiesen“** setzen oder zurücknehmen (`PUT /api/v1/invoices/{id}/paid`).
- **Verweis** auf die Dokumentansicht des Paperless-Dokuments (`NavigationLink(value: DokumentZiel(paperlessId:))` in `ios/Lector/UI/Rechnungen/RechnungsDetailAnsicht.swift`).

### Zahldaten bearbeiten

`ZahldatenEingabe` hält alle Felder als Text. Der Betrag verlangt das deutsche Dezimalkomma (`1.234,56`, `119,5`). Ohne Komma gilt ein einzelner Punkt mit höchstens zwei Nachkommastellen als Dezimalpunkt (`119.50`); sonst ist der Punkt Tausendertrennzeichen. Ein unlesbarer Betrag kommt nicht zum Dienst (`BetragEingabe.ungueltig`).

Speichern: `PUT /api/v1/invoices/{id}/payment` mit `creditor_name`, `iban`, `bic`, `amount`, `purpose`. Eine ungültige IBAN nimmt der Dienst an: Es gibt dann keinen GiroCode, und die Ansicht nennt den Grund über `giro_status`. Feldfehler (`invalid`) erscheinen am Feld (Schlüssel `creditor_name`, `iban`, `bic`, `amount`, `purpose`).

## SevDesk-Abschnitt

Der Abschnitt erscheint nur, wenn der Bereich `sevdesk` aktiv ist (zusammen mit `invoices`, siehe [bereiche.md](bereiche.md)).

- **Stand:** `GET /api/v1/sevdesk/status` (`sevdeskStandLaden`). Die Bezeichnungen folgen dem Web (`RechnungsDarstellung`): „Vorgemerkt“, „Wird exportiert“, „Exportiert“, „Fehlgeschlagen“, „Unklar – prüfen“, „Zu prüfen“, „Verworfen“. Einstufung: „IT-Consulting“, „Unsicher“, „Nicht IT-Consulting“; Quelle „Empfänger“, „Korrespondent“ oder „KI“.
- **Neu abrufen:** `POST /api/v1/sevdesk/refresh` ruft den Belegabzug neu ab. Scheitert der Abruf, kommt 200 mit `ok: false`; danach lädt die App die Rechnung neu, weil sich der Abgleich geändert haben kann.
- **Export:** `POST /api/v1/invoices/{id}/export`, mit `confirm: true` nach einer Rückfrage. Die Ausgänge, wie sie der Code behandelt:

| Ausgang (`outcome`) | Anzeige und Verhalten |
|---|---|
| `exported` | „Nach SevDesk exportiert“; Knopf gesperrt, Beschriftung „Bereits exportiert“ |
| `blocked` | „Export gesperrt“ mit der Meldung und den Gründen (harte Sperre) |
| `needs_confirmation` | Rückfrage mit den Gründen; „Trotzdem exportieren“ sendet erneut mit `confirm: true` |
| `failed` | „Export nach SevDesk fehlgeschlagen.“ mit der Meldung |
| `uncertain` | „Export unklar – in SevDesk prüfen“; Knopf gesperrt, kein erneuter Export angeboten |
| `skipped` | Hinweis mit der Meldung des Dienstes |

Der Export-Knopf ist gesperrt bei laufender Anfrage, bei unklarem Ausgang (auch aus dem Stand `uncertain`), bei harter Sperre und nach einem erfolgreichen Export.

- **Belegabgleich:** Ähnliche Belege erscheinen mit Datum, Lieferant, Betrag und Übereinstimmung. `PUT /api/v1/invoices/{id}/matches/{voucher_id}` mit `decision` `confirm` („derselbe Beleg“) oder `reject` („anderer Beleg“). Gibt es keinen offenen Treffer mehr (`match_not_open`), lädt die Ansicht neu.

## Fehlerfälle

- **Liste nachladen scheitert:** Die Liste bleibt stehen; die Fehlermeldung nennt den Grund (`AlltagsFehler`).
- **Zahldaten ungültig:** Feldfehler am Feld (`invalid`).
- **Export gesperrt, unklar oder fehlgeschlagen:** jeweils eigene Meldung im Abschnitt (siehe Tabelle).
- **Treffer nicht mehr offen** (`match_not_open`): Entscheidung wird verworfen, Ansicht lädt neu.
- **Paperless nicht erreichbar:** fester Text aus `AlltagsFehler`.

## Tests

- **Unit (Swift Testing):**
  - `ios/LectorTests/RechnungsListenModellTests.swift`: Laden mit „offen“ vorausgewählt, nach Datum absteigend, 100 je Seite; zweite Seite mit `offset` ohne Doppelte; keine weitere Anfrage bei `truncated: false`; Fehler beim Nachladen; Suche, Sortierung, „alle“ und Zurücksetzen; veraltete Antwort; Netzfehler; eine überwiesene Rechnung verschwindet bei „offen“, und die nächste Seite beginnt danach eine Stelle früher; Live ersetzt die Zeile an ihrer Stelle.
  - `ios/LectorTests/RechnungsModellTests.swift`: Laden; Zahldaten speichern mit allen fünf Schlüsseln und Betrag mit Komma; ungültiger Betrag sendet nichts; ungültige IBAN ohne GiroCode mit Grund; Feldfehler des Dienstes (`invalid`) am Feld; „überwiesen“ setzen und zurücknehmen; die Liste erfährt jeden neuen Stand. Export: erfolgreich (Knopf danach gesperrt), Rückfrage mit Gründen und Bestätigung mit `confirm`, Rückfrage verwerfen, `blocked`, `failed`, `uncertain`, `skipped`, harte Sperre, ohne `sevdesk` kein Export. Belegabgleich mit beiden Entscheidungen und `match_not_open`. SevDesk-Stand und Belegabzug (gelungen und gescheitert). Live (`inv:` mit eigener Kennung; Formular mit Eingaben bleibt, nur Hinweis). Ladefehler und `feature_disabled`.
  - `ios/LectorTests/GiroCodeTests.swift`: Der erzeugte Code liest sich mit `CIDetector` zum EPC-Text zurück; Umlaute bleiben als UTF-8 erhalten; Hinweise je `giro_status`; Beträge mit deutschem Dezimalkomma lesen und schreiben.
  - `ios/LectorTests/AlltagClientTests.swift` (Rechnungsliste mit `open`, `limit`, `offset`; Zahldaten, `paid`, Export mit `confirm`, Abgleich mit `decision` und kodierter Beleg-ID, SevDesk-Stand und -Abruf) und `ios/LectorTests/AlltagDekodierungTests.swift` (Dekodierung der DTOs).
  - Testhilfen: `ios/LectorTests/RechnungenTestHilfen.swift`.
- **UI (XCTest):** `ios/LectorUITests/RechnungenUITests.swift` mit `testListeZeigtNurOffeneUndNachUmschaltenAlle`, `testRechnungGiroCodeSichtbarUndUeberwiesen`, `testUngueltigeZahldatenZeigenHinweisStattGiroCode`, `testZahldatenKorrigierenErzeugtGiroCode`, `testSevdeskAbschnittNurMitBereichUndExportMitRueckfrage`. Antworten aus `ios/Lector/App/UITest/UITestRechnungen.swift`.

## Bekannte Grenzen

- **Keine Sammelaktionen** (Sammelexport, KI-Vorschläge im Stapel) und keine Filter für Dubletten aus der Web-Übersicht (Nicht-Ziele in `proposal.md`).
- **Keine eigene IBAN-Prüfung** in der App; die Prüfung liegt beim Dienst.
- **Inhalt des GiroCodes** wird nicht gegengeprüft. Der Rundlauf im Test prüft nur, dass der Code den EPC-Text enthält.
- **Kein Zwischenspeicher** ohne Netz.
- **Sortierung** wird bei Live-Meldungen nicht neu berechnet; eine Zeile bleibt an ihrer Stelle, bis die Liste neu lädt.
