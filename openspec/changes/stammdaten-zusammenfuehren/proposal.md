# Proposal

## Why

Mit `korrespondenten-zusammenfuehren` lassen sich Korrespondenten-Dubletten in Lector bereinigen.
Bei Tags und Dokumenttypen fehlt das noch. In Paperless haben 8 von 85 Tags Begründungstext eines
KI-Werkzeugs im Namen (etwa „rewe\n\nWait“ oder „software-abonnement\n\nNew tag suggestion: hetzner“).
Daneben gibt es Schreibvarianten desselben Schlagworts. Weil man im Alltag nur Lector nutzt, soll
die Bereinigung auch für Tags und Dokumenttypen dort möglich sein, mit demselben Ablauf.

## What Changes

- **Eine Seite für alle Stammdaten:** Aus „Korrespondenten zusammenführen“ wird „Stammdaten
  zusammenführen“ mit den Bereichen Korrespondenten, Dokumenttypen und Tags. Die bisherige Adresse
  leitet auf den Bereich Korrespondenten weiter.
- **Gleicher Ablauf für Dokumenttypen und Tags:**
  - Kandidatensuche per Namensvergleich und KI-Bewertung.
  - Rückfrage mit frischen Zahlen.
  - Zusammenführen, Protokoll und Rückgängig.
  - Merkliste „kein Duplikat“.
- **Geschützte Einträge:** Was Lector selbst verwendet, kann nicht wegfallen. Das ist der
  Rechnungs-Dokumenttyp, dazu die Tags für SevDesk-Export, „exportiert“ und „überwiesen“. Diese
  Einträge können aber der bleibende Eintrag sein.
- **Tags:**
  - Ein Tag mit Unter-Tags kann nicht wegfallen, weil Paperless beim Löschen die Unter-Tags
    mitlöscht.
  - Ein Posteingangs-Tag kann nur in ein anderes Posteingangs-Tag aufgehen.
  - Hat der bleibende Tag Ober-Tags, nennt die Rückfrage sie, weil Paperless sie den umgehängten
    Dokumenten mit anhängt.
  - Dokumente, die schon beide Tags tragen, behalten den bleibenden Tag einmal.
- **Rückgängig für Tags:** Lector legt das Tag mit Farbe, Ober-Tag, Posteingangs-Kennzeichen und
  Zuordnung neu an und hängt es den damals betroffenen Dokumenten wieder an. Den bleibenden Tag nimmt
  es nur dort wieder ab, wo er vorher nicht war.
- **Grenze verschiebt sich:** `metadaten-pflege` schließt das Zusammenführen von Tags und
  Dokumenttypen nicht mehr aus. Umbenennen und Löschen bleiben in Paperless.

Nicht Teil dieses Changes: Umbenennen, Speicherpfade und Custom Fields zusammenführen, das Verschieben
von Tags in der Hierarchie, die App-Schnittstelle und die iOS-App (bewusst nicht vorgesehen).

## Capabilities

### New Capabilities

- `stammdaten-zusammenfuehren`: Zusammenführen von Dokumenttypen und Tags, gemeinsame Seite,
  geschützte Einträge, Besonderheiten der Tag-Hierarchie und des Posteingangs.

### Modified Capabilities

- `korrespondenten-zusammenfuehren`: Die Seite wird zum Bereich der gemeinsamen Stammdaten-Seite;
  die alte Adresse leitet weiter.
- `metadaten-pflege`: Die Grenze nennt das Zusammenführen aller drei Stammdatenarten.

## Impact

- **Code:**
  - `app/paperless.py`: Dokumenttypen und Tags vollständig lesen, Sammeländerungen
    `set_document_type` und `modify_tags`, Anlegen und Löschen.
  - `app/correspondent_merge.py` und `app/correspondent_candidates.py`: verallgemeinert auf eine
    Stammdatenart.
  - `app/correspondent_llm.py`: Prompt je Art.
  - `app/db.py`: Spalte für die Art in Protokoll, Merkliste und Suchlauf.
  - Routen und Templates.
- **Konfiguration:** keine neue Variable. Der KI-Schalter gilt für alle Arten.
- **Paperless:** wie bisher Superuser nötig.
- **Doku:** `feature-documentation/paperless-integration/`, `PRODUCT.md`, `CLAUDE.md`,
  `prd/PROGRESS.md`.
