import Foundation
import Observation

/// Listenmodell des Archivs (`ios-alltag` Gruppe 3, D3): Suche, Filter, Sortierung, Blättern mit
/// `page` und die Stammdaten für die Filterauswahl.
///
/// Jede Änderung an Suche, Filter oder Sortierung lädt die erste Seite neu. Antworten veralteter
/// Anfragen verwirft der Generationszähler (wie im `HistorieModell`).
@MainActor
@Observable
final class ArchivModell {
    private(set) var abfrage = ArchivAbfrage()
    private(set) var zeilen: [ArchivZeileDTO] = []
    /// Trefferzahl des Dienstes für die gesamte Suche, nicht nur der geladenen Seiten.
    private(set) var anzahl = 0
    /// Zuletzt geladene Seite (ab 1; 0 vor dem ersten Laden).
    private(set) var seite = 0
    private(set) var gesamtSeiten = 0
    private(set) var ladezustand: Ladezustand = .unbekannt
    private(set) var laedtWeitere = false
    /// Meldung zum Nachladen weiterer Seiten; die Liste selbst bleibt stehen.
    private(set) var weitereFehler: String?
    private(set) var stammdaten: StammdatenDTO?
    private(set) var stammdatenFehler: String?

    private let client: APIClient
    private let bereiche: BereichsModell
    private let live: LiveZentrale?
    private var generation = 0

    /// `live` ist nur für das Entfernen gelöschter Dokumente nötig (`geloeschtBeobachten()`).
    init(client: APIClient, bereiche: BereichsModell, live: LiveZentrale? = nil) {
        self.client = client
        self.bereiche = bereiche
        self.live = live
    }

    var weitereVerfuegbar: Bool { seite < gesamtSeiten }

    /// Suche, Korrespondent, Dokumenttyp, Tags oder Zeitraum gesetzt (die Sortierung zählt nicht).
    var filterAktiv: Bool {
        !abfrage.suche.isEmpty || abfrage.korrespondent != nil || abfrage.dokumenttyp != nil
            || !abfrage.tags.isEmpty || abfrage.von != nil || abfrage.bis != nil
    }

    /// Nur die Filter der Auswahl (ohne Suchtext), für die Anzeige als Marken und das Filterblatt.
    var auswahlFilterAktiv: Bool {
        abfrage.korrespondent != nil || abfrage.dokumenttyp != nil || !abfrage.tags.isEmpty
            || abfrage.von != nil || abfrage.bis != nil
    }

    // MARK: - Abfrage ändern

    func sucheSetzen(_ text: String) async {
        let neu = text.trimmingCharacters(in: .whitespaces)
        guard neu != abfrage.suche else { return }
        abfrage.suche = neu
        await laden()
    }

    func sortierungWaehlen(_ neu: ArchivSortierung) async {
        guard neu != abfrage.sortierung else { return }
        abfrage.sortierung = neu
        await laden()
    }

    func filterSetzen(
        korrespondent: Int?, dokumenttyp: Int?, tags: [Int], von: Kalendertag?, bis: Kalendertag?
    ) async {
        guard korrespondent != abfrage.korrespondent || dokumenttyp != abfrage.dokumenttyp || tags != abfrage.tags
            || von != abfrage.von || bis != abfrage.bis
        else { return }
        abfrage.korrespondent = korrespondent
        abfrage.dokumenttyp = dokumenttyp
        abfrage.tags = tags
        abfrage.von = von
        abfrage.bis = bis
        await laden()
    }

    /// Setzt Suche und Filter zurück; die Sortierung bleibt.
    func zuruecksetzen() async {
        abfrage.suche = ""
        abfrage.korrespondent = nil
        abfrage.dokumenttyp = nil
        abfrage.tags = []
        abfrage.von = nil
        abfrage.bis = nil
        await laden()
    }

    // MARK: - Laden

    /// Lädt die erste Seite. `still`: keine Ladeanzeige und Zeilen bleiben bei einem Fehler stehen
    /// (Herunterziehen).
    func laden(still: Bool = false) async {
        generation += 1
        let meine = generation
        weitereFehler = nil
        laedtWeitere = false
        if !(still && ladezustand == .bereit) { ladezustand = .laedt }
        var anfrage = abfrage
        anfrage.seite = 1
        do {
            let antwort = try await client.archiv(anfrage)
            guard meine == generation else { return }
            zeilen = Self.eindeutig(antwort.rows)
            anzahl = antwort.count
            seite = antwort.page
            gesamtSeiten = antwort.totalPages
            ladezustand = .bereit
        } catch {
            guard meine == generation else { return }
            if Task.isCancelled {
                ladezustand = zeilen.isEmpty ? .unbekannt : .bereit
                return
            }
            await bereiche.pruefen(error)
            guard meine == generation else { return }
            if let text = AlltagsFehler.text(fuer: error) {
                if !still { zeilen = []; anzahl = 0; seite = 0; gesamtSeiten = 0 }
                ladezustand = .fehler(text)
            } else {
                ladezustand = zeilen.isEmpty ? .unbekannt : .bereit
            }
        }
    }

    /// Hängt die nächste Seite an; Zeilen, die schon da sind, bleiben draußen.
    func weitereLaden() async {
        guard weitereVerfuegbar, !laedtWeitere, ladezustand == .bereit else { return }
        laedtWeitere = true
        weitereFehler = nil
        let meine = generation
        var anfrage = abfrage
        anfrage.seite = seite + 1
        do {
            let antwort = try await client.archiv(anfrage)
            guard meine == generation else { return }
            let bekannt = Set(zeilen.map(\.paperlessId))
            zeilen += Self.eindeutig(antwort.rows).filter { !bekannt.contains($0.paperlessId) }
            anzahl = antwort.count
            seite = antwort.page
            gesamtSeiten = antwort.totalPages
            laedtWeitere = false
        } catch {
            guard meine == generation else { return }
            laedtWeitere = false
            guard !Task.isCancelled else { return }
            await bereiche.pruefen(error)
            weitereFehler = AlltagsFehler.text(fuer: error)
        }
    }

    private static func eindeutig(_ liste: [ArchivZeileDTO]) -> [ArchivZeileDTO] {
        var gesehen = Set<Int>()
        return liste.filter { gesehen.insert($0.paperlessId).inserted }
    }

    // MARK: - Aus der Dokumentansicht

    /// Das Dokument wurde gelöscht: Zeile entfernen, Trefferzahl anpassen.
    func entfernen(paperlessId: Int) {
        guard let index = zeilen.firstIndex(where: { $0.paperlessId == paperlessId }) else { return }
        zeilen.remove(at: index)
        anzahl = max(0, anzahl - 1)
    }

    /// Liest die lokale Meldung `.geloescht`, bis die Aufgabe endet: Ein Dokument, das in einem anderen
    /// Bereich gelöscht wurde (Rechnungsdetail, Eingang), verschwindet auch hier.
    func geloeschtBeobachten() async {
        guard let live else { return }
        for await meldung in live.abonnieren([.geloescht]) {
            if case .geloescht(let id) = meldung { entfernen(paperlessId: id) }
        }
    }

    /// Neuer Stand eines Dokuments (gespeicherte Metadaten): Zeile angleichen.
    func aktualisieren(_ dokument: PaperlessDokumentDTO) {
        guard let index = zeilen.firstIndex(where: { $0.paperlessId == dokument.paperlessId }) else { return }
        zeilen[index] = ArchivZeileDTO(
            paperlessId: dokument.paperlessId, title: dokument.title, correspondent: dokument.correspondent,
            documentType: dokument.documentType, tags: dokument.tags, documentDate: dokument.created,
            lectorDocumentId: zeilen[index].lectorDocumentId ?? dokument.lectorDocumentId)
    }

    // MARK: - Stammdaten

    /// Lädt die Auswahllisten für das Filterblatt (zehn Minuten im `BereichsModell` vorgehalten).
    func stammdatenLaden() async {
        do {
            stammdaten = try await bereiche.stammdatenLaden()
            stammdatenFehler = nil
        } catch {
            await bereiche.pruefen(error)
            if let text = AlltagsFehler.text(fuer: error) { stammdatenFehler = text }
        }
    }

    func korrespondentName(_ id: Int?) -> String? {
        guard let id else { return nil }
        return stammdaten?.correspondents.first { $0.id == id }?.name
    }

    func dokumenttypName(_ id: Int?) -> String? {
        guard let id else { return nil }
        return stammdaten?.documentTypes.first { $0.id == id }?.name
    }

    func tagName(_ id: Int) -> String? {
        stammdaten?.tags.first { $0.id == id }?.name
    }
}
