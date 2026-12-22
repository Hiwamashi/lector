## ADDED Requirements

### Requirement: Die Rechnungsliste der Schnittstelle ist blätterbar

Die Rechnungsliste MUSS die Parameter `limit` (1 bis 200, Standard 200) und `offset` (ab 0,
Standard 0) annehmen und begrenzen statt abweisen. Sie MUSS beide tatsächlich verwendeten Werte in
der Antwort nennen. Filter, Suche und Sortierung MÜSSEN vor dem Ausschnitt wirken. `truncated`
MUSS `true` sein, wenn hinter dem gelieferten Ausschnitt weitere Rechnungen folgen. Anfragen
ohne die neuen Parameter MÜSSEN dieselbe Antwort wie bisher erhalten.

#### Scenario: Zweite Seite offener Rechnungen

- **WHEN** 250 Rechnungen nicht überwiesen sind und die App `open=true&limit=200&offset=200` abfragt
- **THEN** enthält die Antwort die 50 ältesten offenen Rechnungen in derselben Sortierung wie die
  erste Seite und `truncated` ist `false`

#### Scenario: Unveränderter Aufruf

- **WHEN** ein Client die Rechnungsliste ohne `limit` und `offset` abfragt
- **THEN** erhält er höchstens 200 Rechnungen mit `offset` 0, wie vor dieser Änderung

#### Scenario: Werte außerhalb des Bereichs

- **WHEN** ein Client `limit=500&offset=-3` sendet
- **THEN** verwendet die Schnittstelle `limit` 200 und `offset` 0 und nennt diese Werte in der Antwort

### Requirement: Ein Vorgang nennt seinen Paperless-Bezug

Liste und Detail der Vorgänge MÜSSEN je Vorgang die Paperless-Kennung des abgelegten Dokuments
(`paperless_id`, sonst `null`) und den Stand der Verknüpfung (`paperless_link`: `pending`,
`linked`, `linked_by_name`, `not_found`, `missing` oder `null`) liefern. Die neuen Felder
MÜSSEN die bisherigen ergänzen, ohne eines zu ändern oder zu entfernen.

#### Scenario: Verknüpfter Vorgang

- **WHEN** ein abgeschlossener Vorgang über die Prüfsumme mit Paperless-Dokument 1234 verknüpft ist
- **THEN** nennt das Detail `paperless_id` 1234 und `paperless_link` `linked`

#### Scenario: Laufender Vorgang

- **WHEN** ein Vorgang noch verarbeitet wird
- **THEN** sind `paperless_id` und `paperless_link` `null`
