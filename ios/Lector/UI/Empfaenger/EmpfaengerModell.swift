import Foundation
import Observation

/// Listenmodell des Reiters Empfänger (`ios-alltag` 5.1, D3, D7): Dokumente mit aktuellem
/// Empfänger und zwischengespeichertem KI-Vorschlag, Suche, „ohne Empfänger“, Blättern (`page`),
/// Setzen und Entfernen des Empfängers, KI-Vorschlag anfordern und übernehmen.
///
/// Antworten veralteter Anfragen verwirft der Generationszähler wie beim `HistorieModell`. Bei einer
/// `rec:`-Meldung lädt die Liste still die geladenen Seiten neu, höchstens alle zwei Sekunden.
@MainActor
@Observable
final class EmpfaengerModell {
    enum Umfang {
        /// Erste Seite; setzt die Liste zurück (Filterwechsel, Herunterziehen).
        case ersteSeite
        /// So viele Seiten, wie schon geladen sind (Live, Wiederaufbau, nach einer Änderung).
        case behalten
    }

    /// Obergrenze der Seiten beim stillen Neuladen.
    private static let hoechstSeiten = 10

    private(set) var abfrage = EmpfaengerAbfrage()
    private(set) var zeilen: [EmpfaengerZeileDTO] = []
    /// Wählbare Bezeichnungen aus Paperless.
    private(set) var optionen: [String] = []
    /// `false`: Das Empfängerfeld fehlt in Paperless (Hinweis statt Auswahl).
    private(set) var feldVorhanden = true
    private(set) var anzahl = 0
    private(set) var ladezustand: Ladezustand = .unbekannt
    private(set) var weitereVerfuegbar = false
    private(set) var laedtWeitere = false
    /// Meldung zum Nachladen weiterer Seiten; die Liste bleibt stehen.
    private(set) var weitereFehler: String?
    /// Zeilen mit laufender Anfrage (Setzen, Vorschlag).
    private(set) var beschaeftigt: Set<Int> = []
    private(set) var zeilenFehler: [Int: String] = [:]
    private(set) var zeilenHinweis: [Int: String] = [:]
    /// Frisch angeforderte Vorschläge, solange die Liste sie noch nicht kennt.
    private var frischeVorschlaege: [Int: EmpfaengerVorschlagDTO] = [:]

    private let client: APIClient
    private let bereiche: BereichsModell
    private let live: LiveZentrale
    private let drossel: Duration
    private var generation = 0
    private var geladeneSeiten = 0
    private var letzterLiveLauf: ContinuousClock.Instant?
    private var drosselAufgabe: Task<Void, Never>?

    /// `drossel` ist für Tests austauschbar.
    init(client: APIClient, bereiche: BereichsModell, live: LiveZentrale, drossel: Duration = .seconds(2)) {
        self.client = client
        self.bereiche = bereiche
        self.live = live
        self.drossel = drossel
    }

    var filterAktiv: Bool { abfrage.nurOhneEmpfaenger || !abfrage.suche.isEmpty }

    /// KI-Vorschlag nur, wenn der Dienst ihn anbietet.
    var vorschlaegeMoeglich: Bool { bereiche.vorschlaegeAktiv }

    /// Der anzuzeigende Vorschlag einer Zeile: der zwischengespeicherte, sonst der frisch angeforderte.
    func vorschlag(fuer zeile: EmpfaengerZeileDTO) -> EmpfaengerVorschlagDTO? {
        zeile.suggestion ?? frischeVorschlaege[zeile.paperlessId]
    }

    // MARK: Filter

    func sucheSetzen(_ text: String) async {
        let neu = text.trimmingCharacters(in: .whitespaces)
        guard neu != abfrage.suche else { return }
        abfrage.suche = neu
        await laden()
    }

    func nurOhneSetzen(_ an: Bool) async {
        guard an != abfrage.nurOhneEmpfaenger else { return }
        abfrage.nurOhneEmpfaenger = an
        await laden()
    }

    func filterZuruecksetzen() async {
        abfrage.suche = ""
        abfrage.nurOhneEmpfaenger = false
        await laden()
    }

    // MARK: Laden

    /// Lädt die Liste neu. `still`: keine Ladeanzeige, wenn schon etwas zu sehen ist.
    func laden(umfang: Umfang = .ersteSeite, still: Bool = false) async {
        generation += 1
        let meine = generation
        weitereFehler = nil
        if !(still && ladezustand == .bereit) { ladezustand = .laedt }
        let seiten = umfang == .ersteSeite ? 1 : min(Self.hoechstSeiten, max(1, geladeneSeiten))
        do {
            var gesammelt: [EmpfaengerZeileDTO] = []
            var letzte: EmpfaengerListeDTO?
            for nummer in 1...seiten {
                var frage = abfrage
                frage.seite = nummer
                let antwort = try await client.empfaenger(frage)
                guard meine == generation else { return }
                gesammelt += antwort.rows
                letzte = antwort
                if antwort.page >= antwort.totalPages { break }
            }
            guard let letzte else { return }
            zeilen = Self.eindeutig(gesammelt)
            optionen = letzte.options
            feldVorhanden = letzte.fieldPresent
            anzahl = letzte.count
            geladeneSeiten = letzte.page
            weitereVerfuegbar = letzte.page < letzte.totalPages
            ladezustand = .bereit
            aufraeumen()
        } catch {
            guard meine == generation else { return }
            await bereiche.pruefen(error)
            if let text = AlltagsFehler.text(fuer: error) {
                if still && ladezustand == .bereit { weitereFehler = text } else { ladezustand = .fehler(text) }
            } else if ladezustand == .laedt {
                // Abbruch durch die Person oder abgelaufene Sitzung: nichts anzeigen.
                ladezustand = zeilen.isEmpty ? .unbekannt : .bereit
            }
        }
    }

    /// Hängt die nächste Seite an. Doppelte (durch zwischenzeitlich geänderte Seiten) bleiben draußen.
    func weitereLaden() async {
        guard weitereVerfuegbar, !laedtWeitere, ladezustand == .bereit else { return }
        laedtWeitere = true
        weitereFehler = nil
        defer { laedtWeitere = false }
        let meine = generation
        var frage = abfrage
        frage.seite = geladeneSeiten + 1
        do {
            let antwort = try await client.empfaenger(frage)
            guard meine == generation else { return }
            let bekannt = Set(zeilen.map(\.paperlessId))
            zeilen += Self.eindeutig(antwort.rows).filter { !bekannt.contains($0.paperlessId) }
            optionen = antwort.options
            feldVorhanden = antwort.fieldPresent
            anzahl = antwort.count
            geladeneSeiten = antwort.page
            weitereVerfuegbar = antwort.page < antwort.totalPages
        } catch {
            guard meine == generation else { return }
            await bereiche.pruefen(error)
            weitereFehler = AlltagsFehler.text(fuer: error)
        }
    }

    private static func eindeutig(_ liste: [EmpfaengerZeileDTO]) -> [EmpfaengerZeileDTO] {
        var gesehen = Set<Int>()
        return liste.filter { gesehen.insert($0.paperlessId).inserted }
    }

    /// Wirft Zeilenmeldungen weg, deren Zeile nicht mehr in der Liste steht.
    private func aufraeumen() {
        let ids = Set(zeilen.map(\.paperlessId))
        zeilenFehler = zeilenFehler.filter { ids.contains($0.key) }
        zeilenHinweis = zeilenHinweis.filter { ids.contains($0.key) }
        frischeVorschlaege = frischeVorschlaege.filter { ids.contains($0.key) }
    }

    // MARK: Empfänger setzen

    /// Setzt den Empfänger (`nil` entfernt ihn). `invalid_recipient` erscheint an der Zeile; die Liste
    /// wird dann still neu geladen, weil sich die Optionen in Paperless geändert haben können.
    func setzen(_ id: Int, empfaenger: String?) async {
        guard !beschaeftigt.contains(id) else { return }
        beschaeftigt.insert(id)
        zeilenFehler[id] = nil
        zeilenHinweis[id] = nil
        defer { beschaeftigt.remove(id) }
        do {
            let ergebnis = try await client.empfaengerSetzen(paperlessId: id, empfaenger)
            if let index = zeilen.firstIndex(where: { $0.paperlessId == id }) {
                zeilen[index] = zeilen[index].mit(aktuell: ergebnis.recipient)
            }
        } catch {
            guard !Task.isCancelled else { return }
            await bereiche.pruefen(error)
            zeilenFehler[id] = AlltagsFehler.text(fuer: error)
            if case APIFehler.server(_, .ungueltigerEmpfaenger, _, _) = error {
                await laden(umfang: .behalten, still: true)
            }
        }
    }

    /// Übernimmt den Vorschlag einer Zeile als Empfänger.
    func vorschlagUebernehmen(_ id: Int) async {
        guard let zeile = zeilen.first(where: { $0.paperlessId == id }),
              let label = vorschlag(fuer: zeile)?.label, !label.isEmpty else { return }
        await setzen(id, empfaenger: label)
    }

    /// Fordert einen KI-Vorschlag an. Je nach Sicherheit wendet der Dienst ihn gleich an; die Liste
    /// wird danach still neu geladen, damit Empfänger und Vorschlag stimmen.
    func vorschlagAnfordern(_ id: Int) async {
        guard !beschaeftigt.contains(id) else { return }
        beschaeftigt.insert(id)
        zeilenFehler[id] = nil
        zeilenHinweis[id] = nil
        defer { beschaeftigt.remove(id) }
        do {
            let ergebnis = try await client.empfaengerVorschlag(paperlessId: id)
            if let neu = ergebnis.suggestion {
                frischeVorschlaege[id] = EmpfaengerVorschlagDTO(
                    label: neu.label, confidence: neu.confidence, reasoning: neu.reasoning, status: "suggested")
            } else {
                zeilenHinweis[id] = "Für dieses Dokument gibt es keinen Vorschlag."
            }
            await laden(umfang: .behalten, still: true)
        } catch {
            guard !Task.isCancelled else { return }
            await bereiche.pruefen(error)
            zeilenFehler[id] = AlltagsFehler.text(fuer: error)
        }
    }

    // MARK: Live

    /// Lädt die Liste und verarbeitet danach die Meldungen `rec:` und den Wiederaufbau, bis die
    /// Aufgabe abgebrochen wird. Abonniert vor dem Laden, damit keine Meldung aus der Ladezeit fehlt.
    func betreiben() async {
        let meldungen = live.abonnieren([.empfaenger, .wiederaufgebaut, .geloescht])
        defer {
            drosselAufgabe?.cancel()
            drosselAufgabe = nil
        }
        if ladezustand == .bereit {
            await laden(umfang: .behalten, still: true)
        } else {
            await laden()
        }
        for await meldung in meldungen {
            switch meldung {
            case .empfaenger:
                await gedrosseltNachladen()
            case .wiederaufgebaut:
                letzterLiveLauf = .now
                await laden(umfang: .behalten, still: true)
            case .geloescht(let paperlessId):
                entfernen(paperlessId: paperlessId)
            case .dokument, .paperless, .rechnung:
                break
            }
        }
    }

    /// Das Dokument wurde gelöscht (lokale Meldung): Zeile entfernen, Anzahl anpassen.
    func entfernen(paperlessId: Int) {
        guard let index = zeilen.firstIndex(where: { $0.paperlessId == paperlessId }) else { return }
        zeilen.remove(at: index)
        anzahl = max(0, anzahl - 1)
        aufraeumen()
    }

    /// Höchstens ein Neuladen je `drossel`; eine Meldung im Fenster löst genau ein Neuladen am Ende aus.
    private func gedrosseltNachladen() async {
        let jetzt = ContinuousClock.now
        if let letzter = letzterLiveLauf, jetzt - letzter < drossel {
            guard drosselAufgabe == nil else { return }
            let rest = drossel - (jetzt - letzter)
            drosselAufgabe = Task { [weak self] in
                try? await Task.sleep(for: rest)
                guard !Task.isCancelled, let self else { return }
                drosselAufgabe = nil
                await stillNachladen()
            }
            return
        }
        await stillNachladen()
    }

    private func stillNachladen() async {
        letzterLiveLauf = .now
        await laden(umfang: .behalten, still: true)
    }
}

private extension EmpfaengerZeileDTO {
    func mit(aktuell: String?) -> EmpfaengerZeileDTO {
        EmpfaengerZeileDTO(
            paperlessId: paperlessId, title: title, correspondent: correspondent, documentDate: documentDate,
            currentRecipient: aktuell, suggestion: suggestion)
    }
}
