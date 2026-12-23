# stammdaten-zusammenfuehren Specification

## Purpose
Lector führt doppelte Korrespondenten, Dokumenttypen und Tags aus Paperless zusammen: Kandidaten per Namensvergleich und optionaler KI-Bewertung, Zusammenführen erst nach Rückfrage, Protokoll und Rückgängig, mit eigenen Regeln für Tags (Unter-Tags, Posteingang, Ober-Tags) und geschützten Einträgen, die Lector selbst verwendet.

## Requirements

### Requirement: Gemeinsame Seite für Stammdaten

Ist das Archiv aktiv, MUSS Lector eine Seite „Stammdaten zusammenführen“ mit den Bereichen
Korrespondenten, Dokumenttypen und Tags anbieten. Jeder Bereich MUSS eigene Kandidaten, ein eigenes
Protokoll und eine eigene Merkliste zeigen. Ohne Paperless-Anbindung DARF die Seite NICHT erreichbar
sein.

#### Scenario: Bereich wechseln

- **WHEN** der Nutzer auf der Seite den Bereich „Tags“ wählt
- **THEN** zeigt Lector die Kandidaten, das Protokoll und die Merkliste der Tags

#### Scenario: Ohne Anbindung

- **WHEN** keine Paperless-Anbindung konfiguriert ist und jemand einen Bereich direkt aufruft
- **THEN** antwortet Lector wie bei anderen Archivseiten ohne Anbindung

### Requirement: Dokumenttypen und Tags wie Korrespondenten zusammenführen

Für Dokumenttypen und Tags MUSS Lector dieselben Abläufe anbieten wie für Korrespondenten:
Kandidaten per Namensvergleich und, wenn eingeschaltet, KI-Bewertung, Rückfrage vor dem
Zusammenführen, Umhängen vor dem Löschen, Protokoll mit Rückgängig, Merkliste abgelehnter Gruppen
und die Vorbedingung, dass Lectors Paperless-Nutzer Superuser ist.

#### Scenario: Zwei Dokumenttypen zusammenführen

- **WHEN** der Nutzer „Vertrag“ (4 Dokumente) in „Verträge“ (20 Dokumente) zusammenführt und
  bestätigt
- **THEN** tragen die 4 Dokumente den Dokumenttyp „Verträge“, und „Vertrag“ ist in Paperless gelöscht

#### Scenario: Tag mit KI-Begründungstext im Namen

- **WHEN** es die Tags „rewe“ und „rewe\n\nWait“ gibt und der Nutzer das zweite in „rewe“
  zusammenführt
- **THEN** tragen dessen Dokumente das Tag „rewe“, und das Tag „rewe\n\nWait“ ist gelöscht

### Requirement: Geschützte Einträge

Einträge, die Lector selbst verwendet, DÜRFEN NICHT wegfallen. Das sind der Dokumenttyp für
Rechnungen sowie die Tags für den SevDesk-Export, für „exportiert“ und für „überwiesen“, jeweils mit
den konfigurierten Namen. Sie MÜSSEN als bleibender Eintrag wählbar sein. Die Seite MUSS geschützte
Einträge kennzeichnen.

#### Scenario: Geschütztes Tag als wegfallender Eintrag

- **WHEN** der Nutzer das Tag „überwiesen“ in „bezahlt“ zusammenführen will
- **THEN** lehnt Lector ab und nennt den Grund

#### Scenario: Geschütztes Tag bleibt

- **WHEN** der Nutzer „bezahlt“ in „überwiesen“ zusammenführt
- **THEN** führt Lector zusammen, und „überwiesen“ bleibt bestehen

### Requirement: Tag-Hierarchie beim Zusammenführen

Ein Tag mit Unter-Tags DARF NICHT wegfallen, weil Paperless beim Löschen die Unter-Tags mitlöscht;
Lector MUSS das begründet ablehnen. Hat der bleibende Tag Ober-Tags, MUSS die Rückfrage sie nennen,
weil Paperless sie den umgehängten Dokumenten mit anhängt. Trägt ein Dokument beide Tags, MUSS es
danach den bleibenden Tag genau einmal tragen.

#### Scenario: Wegfallendes Tag mit Unter-Tags

- **WHEN** das Tag „Versicherung“ die Unter-Tags „KFZ“ und „Haftpflicht“ hat und wegfallen soll
- **THEN** lehnt Lector ab und erklärt, dass die Unter-Tags sonst mitgelöscht würden

#### Scenario: Bleibendes Tag mit Ober-Tag

- **WHEN** der bleibende Tag „KFZ“ das Ober-Tag „Versicherung“ hat
- **THEN** nennt die Rückfrage, dass die umgehängten Dokumente auch „Versicherung“ erhalten

### Requirement: Posteingangs-Tags

Ein Posteingangs-Tag DARF nur in ein anderes Posteingangs-Tag aufgehen. Sonst MUSS Lector das
begründet ablehnen.

#### Scenario: Posteingang in normales Tag

- **WHEN** der Nutzer das Posteingangs-Tag „Eingang“ in das normale Tag „neu“ zusammenführen will
- **THEN** lehnt Lector ab, weil neue Dokumente sonst kein Posteingangs-Tag mehr bekämen

### Requirement: Rückgängig für Tags

Rückgängig MUSS ein wegfallendes Tag mit Name, Farbe, Ober-Tag, Posteingangs-Kennzeichen, Zuordnung
und Berechtigungen neu anlegen und es den damals betroffenen Dokumenten wieder anhängen. Den
bleibenden Tag MUSS Lector nur bei Dokumenten wieder abnehmen, die ihn vor dem Zusammenführen nicht
trugen und ihn noch tragen. Ober-Tags, die Paperless beim Zusammenführen mit angehängt hat, DARF
Lector NICHT abnehmen; das Ergebnis MUSS das nennen.

#### Scenario: Dokument trug beide Tags

- **WHEN** ein Dokument vor dem Zusammenführen „rewe“ und „rewe\n\nWait“ trug und der Nutzer
  rückgängig macht
- **THEN** trägt es wieder beide Tags

#### Scenario: Dokument trug nur das wegfallende Tag

- **WHEN** ein Dokument vor dem Zusammenführen nur „rewe\n\nWait“ trug
- **THEN** trägt es nach Rückgängig wieder nur das neu angelegte Tag und nicht mehr „rewe“
