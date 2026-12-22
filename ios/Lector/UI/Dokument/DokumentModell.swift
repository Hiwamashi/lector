import Foundation
import Observation

/// Modell der Dokumentansicht (`ios-alltag` Gruppe 3): lädt das Paperless-Dokument, hält das
/// Bearbeiten-Formular, Notizen und Löschen und folgt `pl:`-Meldungen des Ereignisstroms (D7).
///
/// Live: Bei einer Meldung zu diesem Dokument lädt das Modell neu. Steht im Formular schon etwas
/// Eigenes, überschreibt es nichts und setzt nur `hinweis`.
@MainActor
@Observable
final class DokumentModell {
    let paperlessId: Int
    private(set) var dokument: PaperlessDokumentDTO?
    private(set) var ladezustand: Ladezustand = .unbekannt
    /// Das Bearbeiten-Formular; `nil`, solange nicht bearbeitet wird.
    private(set) var formular: MetadatenModell?
    /// Hinweis auf eine Änderung in Paperless, die ein offenes Formular nicht überschreibt.
    private(set) var hinweis: String?
    /// Fehler einer Aktion (Neuladen, Notiz, Löschen).
    private(set) var fehler: String?
    var notizText = ""
    private(set) var notizFehler: String?
    private(set) var beschaeftigt = false
    private(set) var geloescht = false

    static let geaendertHinweis = "Das Dokument wurde in Paperless geändert. Deine Eingaben bleiben unverändert; beim Speichern prüft Lector auf Konflikte."

    private let client: APIClient
    private let bereiche: BereichsModell
    private let live: LiveZentrale
    private let geaendert: (PaperlessDokumentDTO) -> Void
    private let geloeschtMelden: (Int) -> Void
    private var generation = 0

    init(
        paperlessId: Int, client: APIClient, bereiche: BereichsModell, live: LiveZentrale,
        geaendert: @escaping (PaperlessDokumentDTO) -> Void = { _ in },
        geloescht: @escaping (Int) -> Void = { _ in }
    ) {
        self.paperlessId = paperlessId
        self.client = client
        self.bereiche = bereiche
        self.live = live
        self.geaendert = geaendert
        self.geloeschtMelden = geloescht
    }

    /// Quelle für den `DateiBetrachter` (Vorschau der Datei).
    var dateiQuelle: @Sendable () async throws -> DateiAntwort {
        let client = client
        let id = paperlessId
        return { try await client.datei(paperlessId: id) }
    }

    // MARK: - Laden und Live

    /// Abonniert die Meldungen (vor dem Laden, damit keine aus der Ladezeit fehlt), lädt und liest
    /// dann bis zum Abbruch der Aufgabe.
    func starten() async {
        let meldungen = live.abonnieren([.paperless, .wiederaufgebaut])
        if dokument == nil { await laden() } else { await nachladen(hinweisBeiAenderung: false) }
        for await meldung in meldungen {
            switch meldung {
            case .paperless(let id) where id == paperlessId: await nachladen(hinweisBeiAenderung: true)
            case .wiederaufgebaut: await nachladen(hinweisBeiAenderung: false)
            default: break
            }
        }
    }

    func laden(still: Bool = false) async {
        generation += 1
        let meine = generation
        if !still || dokument == nil { ladezustand = .laedt }
        do {
            let neu = try await client.dokument(paperlessId: paperlessId)
            guard meine == generation else { return }
            dokument = neu
            ladezustand = .bereit
            fehler = nil
        } catch {
            guard meine == generation else { return }
            if Task.isCancelled {
                if dokument == nil { ladezustand = .unbekannt }
                return
            }
            await bereiche.pruefen(error)
            guard let text = AlltagsFehler.text(fuer: error) else {
                if dokument == nil { ladezustand = .unbekannt }
                return
            }
            if dokument == nil { ladezustand = .fehler(text) } else { fehler = text }
        }
    }

    /// Lädt den Stand neu, ohne ein Formular mit eigenen Änderungen zu überschreiben.
    func nachladen(hinweisBeiAenderung: Bool) async {
        guard !geloescht else { return }
        if let formular, formular.istGeaendert {
            if hinweisBeiAenderung { hinweis = Self.geaendertHinweis }
            return
        }
        await laden(still: true)
        if let formular, let dokument { formular.basisErsetzen(dokument) }
    }

    // MARK: - Bearbeiten

    func bearbeiten() {
        guard let dokument, formular == nil else { return }
        hinweis = nil
        formular = MetadatenModell(
            dokument: dokument, client: client, bereiche: bereiche,
            neuerStand: { [weak self] neu in self?.stand(neu) })
    }

    func bearbeitenAbbrechen() {
        formular = nil
        hinweis = nil
    }

    /// Sichert das Formular; bei Erfolg schließt es sich.
    func speichern() async {
        guard let formular else { return }
        if await formular.speichern() { abschliessen() }
    }

    func bestaetigen() async {
        guard let formular else { return }
        if await formular.bestaetigen() { abschliessen() }
    }

    private func abschliessen() {
        formular = nil
        hinweis = nil
    }

    /// Neuer Stand aus einer Antwort (Speichern, Notiz, Konflikt): anzeigen und weitermelden.
    private func stand(_ neu: PaperlessDokumentDTO) {
        generation += 1
        dokument = neu
        ladezustand = .bereit
        geaendert(neu)
    }

    // MARK: - Notizen

    func notizAnlegen() async {
        let text = notizText.trimmed
        guard !text.isEmpty else {
            notizFehler = "Bitte gib einen Text ein."
            return
        }
        guard !beschaeftigt else { return }
        beschaeftigt = true
        defer { beschaeftigt = false }
        notizFehler = nil
        fehler = nil
        do {
            let neu = try await client.notizAnlegen(paperlessId: paperlessId, text: text)
            stand(neu)
            formular?.basisErsetzen(neu)
            notizText = ""
        } catch {
            await aktionFehlgeschlagen(error, notiz: true)
        }
    }

    func notizLoeschen(_ notiz: NotizDTO) async {
        guard let id = notiz.id, !beschaeftigt else { return }
        beschaeftigt = true
        defer { beschaeftigt = false }
        fehler = nil
        do {
            try await client.notizLoeschen(paperlessId: paperlessId, notizId: id)
            await laden(still: true)
            if let formular, let dokument { formular.basisErsetzen(dokument) }
            if let dokument { geaendert(dokument) }
        } catch {
            await aktionFehlgeschlagen(error, notiz: false)
        }
    }

    // MARK: - Löschen

    /// Verschiebt das Dokument in den Papierkorb von Paperless. Bei Erfolg ist `geloescht` gesetzt; die
    /// Ansicht kehrt zurück, die Liste entfernt die Zeile.
    func loeschen() async {
        guard !beschaeftigt, !geloescht else { return }
        beschaeftigt = true
        defer { beschaeftigt = false }
        fehler = nil
        do {
            try await client.dokumentLoeschen(paperlessId: paperlessId)
            geloescht = true
            geloeschtMelden(paperlessId)
            // Auch Listen und Details in anderen Bereichen erfahren es (Rechnungen, Empfänger, Archiv).
            live.verteilen(.geloescht(paperlessId))
        } catch {
            await aktionFehlgeschlagen(error, notiz: false)
        }
    }

    private func aktionFehlgeschlagen(_ error: any Error, notiz: Bool) async {
        await bereiche.pruefen(error)
        if notiz, let text = (error as? APIFehler)?.feldFehler["text"] {
            notizFehler = text
        } else {
            fehler = AlltagsFehler.text(fuer: error)
        }
    }
}
