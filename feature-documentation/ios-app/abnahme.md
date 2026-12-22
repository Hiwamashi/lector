# Abnahme — Manuelle Prüfung gegen die echte Instanz

Diese Checkliste dient der manuellen Abnahme der iOS-App gegen eine echte Lector-Instanz im TestFlight-Build auf einem echten iPhone. Jeder Punkt wird gegen die live laufende Instanz (nicht Emulator/Simulator) durchlaufen.

**Testgerät:** iPhone (nicht iPad, da nur Hochformat unterstützt)  
**Build:** TestFlight-Build  
**Serveradresse:** Live-Produktivinstanz (z. B. `https://lector.nerd-wg.eu`)  
**Netzwerk:** echte Verbindung (nicht Simulator/Mock)

---

## Stand der Abnahme (2026-10-13)

Build 0.1.0 (1) aus TestFlight auf dem iPhone, Server-Image `git-1979ddd` auf dem NAS.

**Bestätigt:**

- `GET /api/info` liefert `{"service":"lector","api_version":1,"auth_mode":"paperless"}`,
  geschützte Routen antworten ohne Schlüssel mit 401 als JSON.
- Einrichtung mit der Produktivadresse und Anmeldung in der App.
- Teilen-Menü: zwei PDFs aus der Mail-App übergeben, beide in der Historie bis „Fertig“
  verarbeitet.

**Zurückgestellt:** Alle übrigen Punkte dieser Liste wurden auf Wunsch nicht gezielt geprüft.
Die App ist im Alltag im Einsatz; auftretende Fehler werden gemeldet und dann behoben. Die
Checkliste bleibt als Referenz für eine spätere vollständige Abnahme (z. B. vor einer
Veröffentlichung über TestFlight hinaus).

## Stand der Abnahme (2026-12-20): Anmeldung über die KIT-Plattform

Build 0.1.0 (3) aus TestFlight, Server-Image `git-cdfdeb7` mit `AUTH_MODE=oidc`. Von Sascha
bestätigt: Einrichtung, Anmeldung über das Anmeldefenster der Plattform, Historie live, Scan
übergeben, Teilen-Menü, Abmelden und erneute Anmeldung. Die Anmeldung über Paperless gibt es seit
dem Change `paperless-anmeldung-entfernen` nicht mehr; der Stand vom 2026-10-13 oben ist historisch.

## Stand der Abnahme (2026-12-22): Alltagsbereiche (ios-alltag)

Build 0.1.0 (5) aus TestFlight, Server-Image aus Merge `fe1180b` (PR #46). Von Sascha bestätigt:
Abschnitt 11 vollständig, darunter GiroCode mit einer Banking-App, Bearbeiten mit Konflikt und
SevDesk-Export mit Rückfrage.

---

## 1. Einrichtung und Anmeldung

- [ ] **App startet und zeigt Einrichtungsformular**  
  Erwartung: Nach dem ersten Start erscheint ein Feld zur Eingabe der Serveradresse.

- [ ] **Produktivadresse eingeben, `/api/info` prüft die Version**  
  Eingabe: `lector.nerd-wg.eu`  
  Erwartung: App prüft `GET /api/info`, zeigt kurz „Verbindung wird geprüft", speichert die Adresse.

- [ ] **Anmeldung über die Plattform (mit zweitem Faktor)**  
  Ablauf: „Mit KIT-Plattform anmelden“ → Anmeldefenster des Systems → Anmeldung bei der Plattform, ggf. mit zweitem Faktor  
  Erwartung: Die App zeigt keine Felder für Nutzername, Passwort oder MFA-Code; nach der Anmeldung im Fenster ist sie angemeldet und zeigt die Historie.

- [ ] **Nach Abmelden → Anmeldung bleibt möglich, Adresse erhalten**  
  Ablauf: Anmelden → Menü Abmelden → App zeigt die Anmeldung  
  Erwartung: Serveradresse ist noch vorausgefüllt, „Mit KIT-Plattform anmelden“ startet eine neue Anmeldung.

---

## 2. Live-Aktualisierung und Historie

- [ ] **Live-Aktualisierung durch den Reverse Proxy**  
  Ablauf: Scan hochladen vom iPhone, während die Historie auf der App offen ist  
  Erwartung: Neuer Vorgang erscheint **sofort** in der Liste (nicht erst nach Neustart oder manuellem Refresh). Der Proxy darf den SSE-Stream `/events` nicht puffern.

- [ ] **Zustandswechsel von `processing` zu `done` ist sichtbar**  
  Ablauf: Mehrere Seiten scanen und beobachten  
  Erwartung: Bei jeder Seitenverarbeitung wechselt der Seitenfortschritt (z. B. „1 / 3" → „2 / 3" → „3 / 3"), am Ende wechselt der Zustand von `processing` zu `done`.

---

## 3. Scan eines mehrseitigen Belegs

> **Hinweis (Change `fix-scan-uebergabe`, 2026-10-16):** Der Fehler „Senden fehlgeschlagen.“ nach einem Kamera-Scan ist behoben. Ursache war, dass das Übergabeblatt während des Schließens des Scanners erschien und das vorbereitete PDF danach gelöscht wurde. Die Übergabe startet jetzt erst nach dem Schließen des Scanners. Auf dem iPhone bestätigt (Build 0.1.0 (2), 2026-10-16): mehrseitiger Scan sowie Fehlschlag im Flugmodus mit anschließendem „Erneut senden“.

- [x] **Mehrseitiger Scan (mindestens 3 Seiten)**  
  Ablauf: Menü + → Beleg scannen → 3 Seiten scannen → Speichern → „An Lector übergeben"  
  Erwartung: Ein einzelner Vorgang entsteht mit der richtigen Seitenzahl (z. B. `total_pages: 3`).

- [ ] **Scan ist durchsuchbar**  
  Ablauf: Scan mit erkennbarem Text (z. B. Betrag, Datum) hochladen → Nach Verarbeitung → Detail öffnen  
  Erwartung: Text ist in der PDF sichtbar und durchsuchbar (mit Strg+F im Browser auffindbar). Kein `OCR_MODE: skip` auf dem Paperless-Container; Dokumentation einhalten.

- [ ] **Seite bleibt gerade**  
  Ablauf: Scan absichtlich schief aufnehmen (ca. 15° Neigung) → Speichern → Verarbeitung beobachten  
  Erwartung: Das finale Scan-PDF zeigt die Seite so, wie die App sie hochlädt, ohne zusätzliche Drehung durch Lector und ohne Qualitätsverlust. Die Textmarkierung sitzt auf dem Text.

---

## 4. Fotoauswahl

- [ ] **HEIC-Foto wird akzeptiert und konvertiert**  
  Ablauf: Aus Mediathek ein modernes iPhone-Foto (HEIC-Format) auswählen → Hochladen  
  Erwartung: Datei wird als PDF hochgeladen, nicht als HEIC. Der Vorgang verarbeitet korrekt.

- [ ] **Mehrere Fotos → Ein PDF mit mehreren Seiten**  
  Ablauf: 2–3 verschiedene Fotos auswählen → Hochladen  
  Erwartung: Ein einzelner Vorgang mit der Seitenanzahl der ausgewählten Fotos (z. B. `total_pages: 3`).

---

## 5. Flugmodus und Offline-Szenarien

- [x] **Upload ohne Netz → Fehler mit „Erneut senden"**  
  Ablauf: Flugmodus einschalten → Scan hochladen → Upload-Fehler  
  Erwartung: Button „Erneut senden" wird angezeigt, Datei bleibt in der Upload-Ansicht.

- [x] **„Erneut senden" funktioniert nach Flugmodus-Aus**  
  Ablauf: Nach Fehler (Flugmodus) → Flugmodus ausschalten (Netzwerk zurück) → „Erneut senden"  
  Erwartung: Upload erfolgreich. **Kein automatisches Nachholen** (die App wartet, bis die Person „Erneut senden" tippt).

- [ ] **Kein Nachholen nach App-Neustart**  
  Ablauf: Upload fehlgeschlagen → App beenden (nicht nur in den Hintergrund) → App neu starten  
  Erwartung: Die Upload-Ansicht ist leer. Keine Warteschlange. Die gescheiterte Datei ist weg.

---

## 6. E-Rechnung aus Mail

- [ ] **ZUGFeRD-PDF aus Mail teilen**  
  Ablauf: Mail-App → ZUGFeRD-rechnung.pdf → Teilen → Lector  
  Erwartung: Datei wird byte-genau unverändert hochgeladen. In der Historia wird der Vorgang mit `status: skipped_erechnung` und `doc_type: erechnung_pdf` angezeigt (nicht `done`).

- [ ] **E-Rechnung landet unverändert in Paperless**  
  Überprüfung: Paperless-Weboberfläche bzw. `consume`/`processed` auf dem NAS  
  Erwartung: Die Datei wird byte-identisch nach `consume` kopiert (ohne OCR, ohne Umbenennung) und von Paperless importiert; das Original liegt in `processed`. In Paperless erscheint genau ein Dokument mit der eingebetteten XML.

---

## 7. Teilen-Menü mit mehreren Dateitypen

- [ ] **Mehrere Dateien gleichzeitig teilen (PDF, XML, TIFF, Bild)**  
  Ablauf: Dateien-App oder Mail → PDF + XML + Bild auswählen (max. 20) → Lector teilen  
  Erwartung: Jede Datei wird einzeln hochgeladen, Ergebnisse werden einzeln angezeigt.

- [ ] **TIFF wird byte-genau hochgeladen**  
  Ablauf: Mehrseitiges TIFF (z. B. von Scanner) teilen  
  Erwartung: TIFF wird unverändert übergeben (nicht zu PDF konvertiert).

- [ ] **Textdatei wird abgewiesen**  
  Ablauf: `.txt`-Datei teilen  
  Erwartung: Hinweis „Datei ‚Beispiel.txt' wird nicht unterstützt", keine Hochladung.

- [ ] **Dateinamen mit Punkten funktionieren**  
  Ablauf: Datei wie `Rechnung 12.03.2025.pdf` oder `Beleg v2.1.pdf` teilen  
  Erwartung: Dateiname wird korrekt übergeben und im Server gespeichert.

---

## 8. Teilen vor der Anmeldung

- [ ] **Teilen-Menü zeigt Hinweis, wenn nicht angemeldet**  
  Ablauf: App installieren → Noch nicht konfiguriert → Datei teilen  
  Erwartung: Hinweis „Bitte zuerst in der Lector-App anmelden" (oder ähnlich), keine Hochladung.

- [ ] **Nach Anmeldung funktioniert Teilen sofort**  
  Ablauf: App konfigurieren und anmelden → Datei teilen (ohne App-Neustart)  
  Erwartung: Teilen funktioniert sofort, kein Neustart erforderlich.

---

## 9. Speicherlimit der Extension

- [ ] **Großes PDF > 100 MB wird erkannt**  
  Ablauf: PDF > 100 MB teilen  
  Erwartung: Extension zeigt Hinweis wie „Datei zu groß für die Extension" (nicht Crash, sondern klare Fehlermeldung).

---

## 10. Angehaltener Vorgang und Freigabe

- [ ] **Angehaltener Vorgang wird in der Historia angezeigt**  
  Ablauf: Scan mit Seitenzahl > Grenzwert hochladen → Status `blocked` beobachten  
  Erwartung: Vorgang zeigt `status: blocked`, Seitenzahl und Grenzwert sind sichtbar.

- [ ] **Detail öffnen und Freigabe bestätigen**  
  Ablauf: Detail-Ansicht → Button „Freigeben" → Bestätigungs-Alert → Bestätigen  
  Erwartung: Vorgang wird freigegeben, Status wechselt zu `done` (oder `failed` mit dem Fehler).

- [ ] **409-Szenario: Anderweitig entschieden**  
  Ablauf: Vorgang in der App als `blocked` zeigen → In Weboberfläche (gleichzeitig) freigeben → In App „Freigeben" versuchen  
  Erwartung: App zeigt Hinweis „Dieser Vorgang wurde inzwischen anders entschieden", lädt das Detail neu.

---

## 11. Alltagsbereiche (ios-alltag, ab Build 0.1.0 (5))

- [ ] **Reiter nach Funktionsauskunft**  
  Erwartung: Neben „Eingang“ erscheinen „Archiv“, „Rechnungen“ und „Empfänger“, sofern der Dienst die Funktion meldet. Ist nur der Eingang aktiv, bleibt die Reiterleiste verborgen.

- [ ] **Archiv: Suche und Filter**  
  Ablauf: Suchbegriff eingeben, nach Zeitraum, Korrespondent oder Tag filtern, bis ans Listenende scrollen  
  Erwartung: Treffer wie in der Web-Oberfläche, beim Scrollen werden weitere Dokumente nachgeladen.

- [ ] **Dokument bearbeiten mit Konflikt**  
  Ablauf: Dokument in der App öffnen → „Bearbeiten“ → gleichzeitig im Web den Titel ändern → in der App speichern  
  Erwartung: Die App meldet, dass das Dokument inzwischen geändert wurde, und bietet an, den neuen Stand zu laden; nichts wird still überschrieben.

- [ ] **Neuen Korrespondenten oder Tag beim Bearbeiten anlegen**  
  Erwartung: Der neue Eintrag steht danach in der Auswahl und am Dokument, auch im Web.

- [ ] **Notiz anlegen und Dokument löschen**  
  Erwartung: Die Notiz erscheint sofort; Löschen fragt nach und entfernt das Dokument aus Archiv und Listen.

- [ ] **Rechnung: GiroCode mit einer Banking-App einlesen**  
  Ablauf: offene Rechnung öffnen → GiroCode auf dem Bildschirm mit einer Banking-App (zweites Gerät) scannen  
  Erwartung: Empfänger, IBAN, Betrag und Verwendungszweck stimmen mit der Rechnung überein.

- [ ] **„Überwiesen“ setzen und Blättern**  
  Erwartung: Die Rechnung verschwindet aus „offen“; bei mehr als 100 offenen Rechnungen lädt die Liste beim Scrollen die nächste Seite.

- [ ] **SevDesk-Export mit Rückfrage und Belegabgleich**  
  Ablauf: Rechnung → „An SevDesk übergeben“  
  Erwartung: Vor dem Export erscheint eine Rückfrage; nach Bestätigung zeigt der Abschnitt den SevDesk-Stand. Der Belegabgleich meldet den Ausgang.

- [ ] **Empfänger mit KI-Vorschlag**  
  Erwartung: Dokumente ohne Empfänger werden gelistet, der Vorschlag lässt sich übernehmen oder verwerfen.

- [ ] **Vorgang → Paperless-Dokument und Original**  
  Ablauf: Historie → verarbeiteten Vorgang öffnen → „In Paperless ansehen“, dann „Original ansehen“  
  Erwartung: Die Dokumentansicht öffnet sich in der App; das Original wird angezeigt.

- [ ] **Live-Aktualisierung über alle Reiter**  
  Ablauf: im Web eine Rechnung als überwiesen markieren oder ein Dokument umbenennen, während die App offen ist  
  Erwartung: Die betroffene Liste in der App aktualisiert sich ohne Ziehen zum Aktualisieren.

---

## Bewertung

**Platz für Datum, Build-Nummer und Gesamtergebnis:**

```
Datum:              _______________
Build-Nummer:       _______________
Gerät/iOS-Version:  _______________
Tester:             _______________

Gesamtergebnis:
  [ ] Bestanden (alle Punkte erfolgreich)
  [ ] Mit Vorbehalt (kleine Mängel, dokumentiert)
  [ ] Nicht bestanden (kritische Ausfälle)

Besonderheiten / Erkannte Mängel:
_________________________________________
_________________________________________
_________________________________________
```

---

## Hinweise zum Testen

- **Reverse Proxy:** Der SSE-Stream `/events` muss durch den Proxy fließen ohne Pufferung. Nginx-Beispiel: `proxy_buffering off;`. Siehe `feature-documentation/web-zugang.md` Abschnitt „SSE-Pufferung".
- **Testflight vs. Release:** Der TestFlight-Build kann Unterschiede zu einer Release-Version haben. Im Zweifelsfall nochmals testen, bevor auf den App Store geht.
- **Paperless-Integration:** Stellen Sie sicher, dass `PAPERLESS_OCR_MODE: skip` auf dem Webserver-Service gesetzt ist (sonst überschreibt Tesseract den Textlayer).
- **Zeitzone:** Uhrzeiten sollten in der Geräte-Zeitzone angezeigt werden. Verifizieren Sie durch Änderung der Systemzeit.
