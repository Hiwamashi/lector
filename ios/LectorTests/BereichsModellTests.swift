import Foundation
import Synchronization
import Testing
@testable import Lector

@MainActor
@Suite("BereichsModell: Funktionsauskunft und Stammdaten")
struct BereichsModellTests {
    /// Eine veränderliche Uhr für die Zehn-Minuten-Grenze.
    private final class Uhr: Sendable {
        private let stand = Mutex(Date(timeIntervalSince1970: 1_800_000_000))
        var jetzt: Date { stand.withLock { $0 } }
        func weiter(_ sekunden: TimeInterval) { stand.withLock { $0 = $0.addingTimeInterval(sekunden) } }
    }

    private let alle = #"{"archive":true,"invoices":true,"recipients":true,"recipient_suggestions":true,"sevdesk":true}"#

    private func aufbau(_ antworter: @escaping TransportAttrappe.Antworter) -> (BereichsModell, TransportAttrappe, Uhr) {
        let (client, transport) = Hilfen.client(antworter)
        let uhr = Uhr()
        return (BereichsModell(client: client, jetzt: { uhr.jetzt }), transport, uhr)
    }

    @Test("Vor der ersten Antwort gibt es nur den Eingang")
    func anfang() {
        let (modell, _, _) = aufbau { _ in .json("{}") }
        #expect(modell.sichtbareBereiche == [.eingang])
        #expect(modell.funktionen == nil)
        #expect(!modell.archivAktiv && !modell.sevdeskAktiv && !modell.vorschlaegeAktiv)
    }

    @Test("Erfolg: alle Bereiche und Zusatzfunktionen sichtbar")
    func alleBereiche() async {
        let (modell, _, _) = aufbau { _ in .json(alle) }
        await modell.vordergrund()
        #expect(modell.sichtbareBereiche == [.eingang, .archiv, .rechnungen, .empfaenger])
        #expect(modell.sevdeskAktiv && modell.vorschlaegeAktiv)
        #expect(modell.hinweis == nil)
    }

    @Test("Unbekannte Schlüssel werden ignoriert, fehlende gelten als false")
    func schluessel() async {
        let (modell, _, _) = aufbau { _ in .json(#"{"archive":true,"zukunft":true}"#) }
        await modell.vordergrund()
        #expect(modell.sichtbareBereiche == [.eingang, .archiv])
        #expect(!modell.rechnungenAktiv && !modell.empfaengerAktiv)
    }

    @Test("Zusatzfunktionen hängen an ihrem Bereich: SevDesk ohne Rechnungen und Vorschlag ohne Empfänger sind aus")
    func zusatzAnBereich() async {
        let (modell, _, _) = aufbau { _ in .json(#"{"archive":true,"invoices":false,"recipients":false,"recipient_suggestions":true,"sevdesk":true}"#) }
        await modell.vordergrund()
        #expect(!modell.sevdeskAktiv && !modell.vorschlaegeAktiv)
    }

    @Test("Fehler: nur der Eingang mit Hinweis; Rückkehr in den Vordergrund wiederholt, danach ist Ruhe")
    func fehlerMitWiederholung() async {
        let ausfall = Mutex(true)
        let (modell, transport, _) = aufbau { _ in
            if ausfall.withLock({ $0 }) { throw URLError(.notConnectedToInternet) }
            return .json(self.alle)
        }
        await modell.vordergrund()
        #expect(modell.sichtbareBereiche == [.eingang])
        #expect(modell.hinweis == AlltagsFehler.keinNetz)
        ausfall.withLock { $0 = false }
        await modell.vordergrund()
        #expect(modell.sichtbareBereiche.count == 4)
        #expect(modell.hinweis == nil)
        await modell.vordergrund()
        await modell.vordergrund()
        #expect(await transport.anzahl(pfad: "/api/v1/features") == 2)
    }

    @Test("Nach einem Fehler bleibt der letzte Stand sichtbar")
    func letzterStandBleibt() async {
        let ausfall = Mutex(false)
        let (modell, _, uhr) = aufbau { _ in
            if ausfall.withLock({ $0 }) { throw URLError(.notConnectedToInternet) }
            return .json(self.alle)
        }
        await modell.vordergrund()
        ausfall.withLock { $0 = true }
        uhr.weiter(11 * 60)
        await modell.vordergrund()
        #expect(modell.sichtbareBereiche.count == 4)
        #expect(modell.hinweis != nil)
    }

    @Test("Eine Abfrage jünger als zehn Minuten wird nicht wiederholt, eine ältere schon")
    func zehnMinuten() async {
        let (modell, transport, uhr) = aufbau { _ in .json(alle) }
        await modell.vordergrund()
        uhr.weiter(9 * 60)
        await modell.vordergrund()
        #expect(await transport.anzahl(pfad: "/api/v1/features") == 1)
        uhr.weiter(2 * 60)
        await modell.vordergrund()
        #expect(await transport.anzahl(pfad: "/api/v1/features") == 2)
    }

    @Test("feature_disabled aus einer Anfrage stößt eine neue Abfrage an und blendet den Bereich aus")
    func featureDisabled() async {
        let abgeschaltet = Mutex(false)
        let (modell, transport, _) = aufbau { _ in
            .json(abgeschaltet.withLock { $0 } ? #"{"archive":false,"invoices":true}"# : #"{"archive":true,"invoices":true}"#)
        }
        await modell.vordergrund()
        #expect(modell.archivAktiv)
        abgeschaltet.withLock { $0 = true }
        await modell.pruefen(APIFehler.server(status: 404, code: .featureDisabled, meldung: "Aus."))
        #expect(!modell.archivAktiv)
        #expect(modell.sichtbareBereiche == [.eingang, .rechnungen])
        #expect(await transport.anzahl(pfad: "/api/v1/features") == 2)
        // Andere Fehler lösen nichts aus.
        await modell.pruefen(APIFehler.server(status: 404, code: .nichtGefunden, meldung: nil))
        await modell.pruefen(APIFehler.keinNetz)
        #expect(await transport.anzahl(pfad: "/api/v1/features") == 2)
    }

    @Test("Parallele neuLaden-Aufrufe teilen sich eine Anfrage")
    func parallel() async {
        let (modell, transport, _) = aufbau { _ in
            try await Task.sleep(for: .milliseconds(50))
            return .json(self.alle)
        }
        async let a: Void = modell.neuLaden()
        async let b: Void = modell.neuLaden()
        _ = await (a, b)
        #expect(await transport.anzahl(pfad: "/api/v1/features") == 1)
    }

    // MARK: Stammdaten

    private let stammdatenJSON = #"{"correspondents":[{"id":1,"name":"A"}],"document_types":[],"tags":[]}"#

    @Test("Stammdaten werden zehn Minuten vorgehalten und danach neu geladen")
    func stammdatenCache() async throws {
        let (modell, transport, uhr) = aufbau { _ in .json(stammdatenJSON) }
        let erste = try await modell.stammdatenLaden()
        #expect(erste.correspondents.first?.name == "A")
        _ = try await modell.stammdatenLaden()
        uhr.weiter(9 * 60)
        _ = try await modell.stammdatenLaden()
        #expect(await transport.anzahl(pfad: "/api/v1/masterdata") == 1)
        uhr.weiter(2 * 60)
        _ = try await modell.stammdatenLaden()
        #expect(await transport.anzahl(pfad: "/api/v1/masterdata") == 2)
    }

    @Test("Erneuern lädt sofort neu; Verwerfen auch")
    func stammdatenErneuern() async throws {
        let (modell, transport, _) = aufbau { _ in .json(stammdatenJSON) }
        _ = try await modell.stammdatenLaden()
        _ = try await modell.stammdatenLaden(erneuern: true)
        #expect(await transport.anzahl(pfad: "/api/v1/masterdata") == 2)
        modell.stammdatenVerwerfen()
        #expect(modell.stammdaten == nil)
        _ = try await modell.stammdatenLaden()
        #expect(await transport.anzahl(pfad: "/api/v1/masterdata") == 3)
    }

    @Test("Gleichzeitige Stammdaten-Aufrufe teilen sich eine Anfrage; ein Fehler wird geworfen und nicht gemerkt")
    func stammdatenParallelUndFehler() async throws {
        let fehlschlag = Mutex(true)
        let (modell, transport, _) = aufbau { _ in
            try await Task.sleep(for: .milliseconds(50))
            if fehlschlag.withLock({ $0 }) { return .fehler(502, "paperless_unavailable", "Weg") }
            return .json(self.stammdatenJSON)
        }
        await #expect(throws: APIFehler.server(status: 502, code: .paperlessUnavailable, meldung: "Weg")) {
            try await modell.stammdatenLaden()
        }
        fehlschlag.withLock { $0 = false }
        async let a = modell.stammdatenLaden()
        async let b = modell.stammdatenLaden()
        let (ra, rb) = try await (a, b)
        #expect(ra == rb)
        #expect(await transport.anzahl(pfad: "/api/v1/masterdata") == 2)
    }

    @Test("Wird das Archiv abgeschaltet, verwirft das Modell die Stammdaten")
    func archivAus() async throws {
        let archiv = Mutex(true)
        let (modell, _, _) = aufbau { anfrage in
            anfrage.url?.path == "/api/v1/features"
                ? .json(archiv.withLock { $0 } ? #"{"archive":true}"# : #"{"archive":false}"#) : .json(stammdatenJSON)
        }
        await modell.vordergrund()
        _ = try await modell.stammdatenLaden()
        #expect(modell.stammdaten != nil)
        archiv.withLock { $0 = false }
        await modell.neuLaden()
        #expect(modell.stammdaten == nil)
    }
}
