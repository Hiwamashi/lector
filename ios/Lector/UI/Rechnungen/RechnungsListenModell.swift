import Foundation
import Observation

/// Modell der Rechnungsliste (`ios-alltag` D3, 4.1): Suche, „offen“ (vorausgewählt), Sortierung und
/// Blättern mit `offset` in Seiten zu 100, bis der Dienst `truncated: false` meldet. Live ersetzt eine
/// `inv:`-Meldung die Zeile, ohne neu zu sortieren; eine als überwiesen markierte Rechnung verschwindet
/// bei „offen“; eine lokale `.geloescht`-Meldung (Dokument gelöscht) entfernt die Zeile. Antworten veralteter Anfragen verwirft der Generationszähler (wie `HistorieModell`).
@MainActor
@Observable
final class RechnungsListenModell {
    private static let hoechstzahl = 200

    private(set) var rechnungen: [RechnungDTO] = []
    private(set) var abfrage = RechnungsAbfrage()
    private(set) var ladezustand: Ladezustand = .unbekannt
    private(set) var weitereVerfuegbar = false
    private(set) var laedtWeitere = false
    /// Meldung zum Nachladen weiterer Seiten; die Liste selbst bleibt stehen.
    private(set) var weitereFehler: String?

    private let client: APIClient
    private let live: LiveZentrale
    private let bereiche: BereichsModell?
    private var generation = 0
    /// Stelle der Liste auf dem Dienst, ab der die nächste Seite beginnt.
    private var naechsterOffset = 0
    private var laufendeLadungen = 0
    /// Während einer Ladung gemeldete Rechnungen; nach dem Setzen der Antwort gezielt neu geholt.
    private var vorgemerkt: Set<Int> = []

    init(client: APIClient, live: LiveZentrale, bereiche: BereichsModell? = nil) {
        self.client = client
        self.live = live
        self.bereiche = bereiche
    }

    var suche: String { abfrage.suche }
    var nurOffene: Bool { abfrage.nurOffene }
    /// Weicht ein Filter von der Voreinstellung (nur offene, ohne Suche) ab?
    var filterAktiv: Bool { !abfrage.suche.isEmpty || !abfrage.nurOffene }

    // MARK: Filter

    func sucheSetzen(_ text: String) async {
        let neu = text.trimmingCharacters(in: .whitespaces)
        guard neu != abfrage.suche else { return }
        abfrage.suche = neu
        await laden()
    }

    func nurOffeneSetzen(_ wert: Bool) async {
        guard wert != abfrage.nurOffene else { return }
        abfrage.nurOffene = wert
        await laden()
    }

    func sortierungWaehlen(_ sortierung: RechnungsSortierung) async {
        guard sortierung != abfrage.sortierung else { return }
        abfrage.sortierung = sortierung
        await laden()
    }

    func richtungSetzen(aufsteigend: Bool) async {
        guard aufsteigend != abfrage.aufsteigend else { return }
        abfrage.aufsteigend = aufsteigend
        await laden()
    }

    func filterZuruecksetzen() async {
        abfrage.suche = ""
        abfrage.nurOffene = true
        await laden()
    }

    // MARK: Laden

    enum Umfang {
        /// Erste Seite; setzt die Liste zurück (Filterwechsel, Herunterziehen).
        case ersteSeite
        /// So viele Rechnungen, wie schon geladen sind (Wiederaufbau, Rückkehr).
        case behalten
    }

    /// Lädt die Liste neu. `still`: keine Ladeanzeige, wenn schon etwas zu sehen ist.
    func laden(umfang: Umfang = .ersteSeite, still: Bool = false) async {
        laufendeLadungen += 1
        let angewendet = await ladenKern(umfang: umfang, still: still)
        laufendeLadungen -= 1
        guard angewendet else { return }
        let ids = vorgemerkt.sorted()
        vorgemerkt = []
        for id in ids { await nachladen(id) }
    }

    private func ladenKern(umfang: Umfang, still: Bool) async -> Bool {
        generation += 1
        let meine = generation
        weitereFehler = nil
        if !(still && ladezustand == .bereit) { ladezustand = .laedt }
        let limit = switch umfang {
        case .ersteSeite: RechnungsAbfrage.seitengroesse
        case .behalten: min(Self.hoechstzahl, max(RechnungsAbfrage.seitengroesse, rechnungen.count))
        }
        do {
            let liste = try await seite(offset: 0, limit: limit)
            guard meine == generation else { return false }
            rechnungen = Self.eindeutig(liste.invoices)
            naechsterOffset = liste.invoices.count
            weitereVerfuegbar = liste.truncated
            ladezustand = .bereit
            return true
        } catch {
            guard meine == generation, !Task.isCancelled else { return false }
            await bereiche?.pruefen(error)
            if let text = AlltagsFehler.text(fuer: error) {
                ladezustand = .fehler(text)
            } else {
                ladezustand = rechnungen.isEmpty ? .unbekannt : .bereit
            }
            return false
        }
    }

    /// Hängt die nächste Seite an. Doppelte (durch zwischenzeitlich neue Rechnungen) bleiben draußen.
    func weitereLaden() async {
        guard weitereVerfuegbar, !laedtWeitere, ladezustand == .bereit else { return }
        laedtWeitere = true
        weitereFehler = nil
        defer { laedtWeitere = false }
        let meine = generation
        do {
            let liste = try await seite(offset: naechsterOffset, limit: RechnungsAbfrage.seitengroesse)
            guard meine == generation else { return }
            let bekannt = Set(rechnungen.map(\.id))
            rechnungen += Self.eindeutig(liste.invoices).filter { !bekannt.contains($0.id) }
            naechsterOffset += liste.invoices.count
            weitereVerfuegbar = liste.truncated
        } catch {
            guard meine == generation, !Task.isCancelled else { return }
            weitereFehler = AlltagsFehler.text(fuer: error)
        }
    }

    private func seite(offset: Int, limit: Int) async throws -> RechnungListeDTO {
        var anfrage = abfrage
        anfrage.offset = offset
        anfrage.limit = limit
        return try await client.rechnungen(anfrage)
    }

    private static func eindeutig(_ liste: [RechnungDTO]) -> [RechnungDTO] {
        var gesehen = Set<Int>()
        return liste.filter { gesehen.insert($0.id).inserted }
    }

    // MARK: Live

    /// Abonniert den Strom, lädt den Stand und liest die Meldungen, bis die Aufgabe endet. Zuerst
    /// abonnieren, dann laden, damit keine Meldung aus der Ladezeit fehlt (`LiveZentrale`).
    func betreiben() async {
        let meldungen = live.abonnieren([.rechnung, .wiederaufgebaut, .geloescht])
        if ladezustand == .bereit {
            await laden(umfang: .behalten, still: true)
        } else {
            await laden()
        }
        for await meldung in meldungen {
            switch meldung {
            case .rechnung(let id): await nachladen(id)
            case .wiederaufgebaut: await laden(umfang: .behalten, still: true)
            case .geloescht(let paperlessId): entfernen(paperlessId: paperlessId)
            case .dokument, .paperless, .empfaenger: break
            }
        }
    }

    /// Das Paperless-Dokument der Rechnung wurde gelöscht: Zeile entfernen. Unbekannte bleiben draußen.
    func entfernen(paperlessId: Int) {
        guard let index = rechnungen.firstIndex(where: { $0.paperlessId == paperlessId }) else { return }
        rechnungen.remove(at: index)
        naechsterOffset = max(0, naechsterOffset - 1)
    }

    /// Holt genau eine Rechnung neu und ersetzt ihre Zeile.
    func nachladen(_ id: Int) async {
        if laufendeLadungen > 0 { vorgemerkt.insert(id) }
        guard rechnungen.contains(where: { $0.id == id }) else { return }
        do {
            uebernehmen(try await client.rechnung(id: id))
        } catch {
            // Eine verpasste Meldung holt der nächste Wiederaufbau bzw. das manuelle Laden nach.
        }
    }

    /// Übernimmt den neuen Stand einer Rechnung (auch aus dem Detail): ersetzt die Zeile an ihrer
    /// Stelle; bei „offen“ entfällt eine überwiesene Rechnung. Unbekannte Rechnungen bleiben draußen.
    func uebernehmen(_ detail: RechnungDetailDTO) {
        guard let index = rechnungen.firstIndex(where: { $0.id == detail.id }) else { return }
        if abfrage.nurOffene && detail.paid {
            rechnungen.remove(at: index)
            naechsterOffset = max(0, naechsterOffset - 1)
        } else {
            rechnungen[index] = detail.alsZeile
        }
    }
}
