## MODIFIED Requirements

### Requirement: Fehler führen zu begrenzten Wiederholversuchen

Der Dienst MUSS einen fehlgeschlagenen Vorgang erneut einplanen, solange die Zahl der
Versuche unter `RETRY_MAX` liegt (Standard 3). Der nächste Versuch wird um
`RETRY_DELAY_MINUTES` (Standard 15) in die Zukunft gelegt und der Vorgang geht zurück nach
`pending`. Ein manuelles Auslösen eines Wiederholversuchs ist nicht vorgesehen. Lehnt die
Texterkennung den Inhalt eines Dokuments dauerhaft ab (z. B. als ungültige oder nicht
verarbeitbare Eingabe), DARF der Dienst KEINEN weiteren Versuch einplanen. Der Vorgang MUSS dann
sofort wie bei erreichter Versuchsgrenze enden, und die Fehlermeldung MUSS erkennen lassen, dass
ein Wiederholen nicht hilft. Vorübergehende Fehler (Netz, Zeitüberschreitung, Kontingent,
Serverfehler) bleiben Fälle für Wiederholversuche.

#### Scenario: Erster Fehlschlag

- **WHEN** die Verarbeitung eines Dokuments fehlschlägt und die Versuchsgrenze noch nicht
  erreicht ist
- **THEN** steht der Vorgang wieder auf `pending`, trägt einen Zeitpunkt für den nächsten
  Versuch, und ein Verlaufseintrag vom Typ `retry_scheduled` nennt Versuchszähler und Grund

#### Scenario: Versuchsgrenze erreicht

- **WHEN** die Verarbeitung im letzten zulässigen Versuch fehlschlägt
- **THEN** wird das Original in den Fehlerordner (`ERROR_DIR`) verschoben, der Vorgang steht
  auf `failed` mit hinterlegter Fehlermeldung, und ein Verlaufseintrag vom Typ `failed` hält
  das fest

#### Scenario: Endgültig fehlgeschlagene Datei bleibt erhalten

- **WHEN** ein Vorgang endgültig fehlgeschlagen ist
- **THEN** bleibt das Original im Fehlerordner liegen und wird nicht automatisch gelöscht

#### Scenario: Texterkennung lehnt den Inhalt dauerhaft ab

- **WHEN** die Texterkennung ein Dokument im ersten Versuch als ungültige Eingabe ablehnt
- **THEN** plant der Dienst keinen weiteren Versuch, das Original kommt in den Fehlerordner, der
  Vorgang steht auf `failed`, und die Fehlermeldung sagt, dass ein Wiederholen nicht hilft

#### Scenario: Vorübergehender Fehler der Texterkennung

- **WHEN** die Texterkennung wegen einer Zeitüberschreitung oder eines Serverfehlers scheitert
- **THEN** plant der Dienst wie bisher einen weiteren Versuch ein

