import Foundation
import Testing
@testable import Lector

@MainActor
@Suite("LiveZentrale: eine Verbindung, Verteilung an alle Abonnenten")
struct LiveZentraleTests {
    private func aufbau(_ verbindungen: [StromVerbindung]) -> (LiveZentrale, StromQuelleAttrappe) {
        let (client, _) = Hilfen.client { _ in .leer(204) }
        let quelle = StromQuelleAttrappe(verbindungen)
        let strom = EreignisStrom(client: client, quelle: quelle, pause: PausenProtokoll().pause)
        return (LiveZentrale(strom: strom), quelle)
    }

    /// Liest `anzahl` Meldungen aus dem Abonnement; bricht nach 5 s ab.
    private func lesen(_ meldungen: AsyncStream<StromMeldung>, _ anzahl: Int) async -> [StromMeldung] {
        await withTaskGroup(of: [StromMeldung].self) { gruppe in
            gruppe.addTask {
                var ergebnis: [StromMeldung] = []
                for await meldung in meldungen {
                    ergebnis.append(meldung)
                    if ergebnis.count == anzahl { break }
                }
                return ergebnis
            }
            gruppe.addTask {
                try? await Task.sleep(for: .seconds(5))
                return []
            }
            let erste = await gruppe.next() ?? []
            gruppe.cancelAll()
            return erste
        }
    }

    @Test("Zwei Abonnenten bekommen jede Meldung aus einer einzigen Verbindung")
    func verteiltAnZwei() async {
        let (zentrale, quelle) = aufbau([
            StromVerbindung(pakete: ["data: doc:1\n\n", "data: inv:2\n\n", "data: pl:3\n\n", "data: rec:4\n\n"]),
        ])
        let a = zentrale.abonnieren()
        let b = zentrale.abonnieren()
        #expect(zentrale.abonnentenAnzahl == 2)
        zentrale.starten()
        let erwartet: [StromMeldung] = [.dokument(1), .rechnung(2), .paperless(3), .empfaenger(4)]
        async let ersteA = lesen(a, 4)
        async let ersteB = lesen(b, 4)
        #expect(await ersteA == erwartet)
        #expect(await ersteB == erwartet)
        #expect(quelle.oeffnungen == 1)
        zentrale.stoppen()
    }

    @Test("Ein Abonnement kann auf Sorten begrenzt werden")
    func filtert() async {
        let (zentrale, _) = aufbau([StromVerbindung(pakete: ["data: doc:1\n\n", "data: inv:2\n\n", "data: inv:3\n\n"])])
        let nurRechnungen = zentrale.abonnieren([.rechnung])
        zentrale.starten()
        #expect(await lesen(nurRechnungen, 2) == [.rechnung(2), .rechnung(3)])
        zentrale.stoppen()
    }

    @Test("Wiederaufbau wird an alle gemeldet, die ihn abonniert haben")
    func wiederaufbau() async {
        let (zentrale, quelle) = aufbau([
            StromVerbindung(pakete: ["data: doc:1\n\n"], ende: .fehler),
            StromVerbindung(pakete: ["data: doc:2\n\n"]),
        ])
        let alle = zentrale.abonnieren()
        zentrale.starten()
        #expect(await lesen(alle, 3) == [.dokument(1), .wiederaufgebaut, .dokument(2)])
        #expect(quelle.oeffnungen == 2)
        zentrale.stoppen()
    }

    @Test("Starten ist idempotent, Stoppen schließt die Verbindung, Abonnenten bleiben eingetragen")
    func startenUndStoppen() async {
        let (zentrale, quelle) = aufbau([StromVerbindung(), StromVerbindung()])
        let meldungen = zentrale.abonnieren()
        zentrale.starten()
        zentrale.starten()
        #expect(zentrale.laeuft)
        #expect(await Hilfen.warten { quelle.oeffnungen == 1 })
        zentrale.stoppen()
        #expect(!zentrale.laeuft)
        #expect(await Hilfen.warten { quelle.abgebaut == 1 })
        #expect(zentrale.abonnentenAnzahl == 1)
        zentrale.starten()
        #expect(await Hilfen.warten { quelle.oeffnungen == 2 })
        zentrale.stoppen()
        _ = meldungen
    }

    @Test("Ein beendeter Abonnent wird ausgetragen")
    func traegtAus() async {
        let (zentrale, _) = aufbau([StromVerbindung()])
        let aufgabe = Task { for await _ in zentrale.abonnieren() {} }
        #expect(await Hilfen.warten { zentrale.abonnentenAnzahl == 1 })
        aufgabe.cancel()
        #expect(await Hilfen.warten { zentrale.abonnentenAnzahl == 0 })
    }

    @Test("Ein 401 beendet den Strom; danach öffnet Starten ihn neu")
    func endeVonSelbst() async {
        let (zentrale, quelle) = aufbau([StromVerbindung(status: 401, ende: .sauber), StromVerbindung()])
        zentrale.starten()
        #expect(await Hilfen.warten { !zentrale.laeuft })
        zentrale.starten()
        #expect(await Hilfen.warten { quelle.oeffnungen == 2 })
        zentrale.stoppen()
    }

    @Test("Ab dem zweiten Start verteilt starten() einmal .wiederaufgebaut; der erste Start tut es nicht")
    func wiederaufbauNachHintergrund() async {
        let (zentrale, quelle) = aufbau([StromVerbindung(), StromVerbindung(pakete: ["data: doc:2\n\n"])])
        let alle = zentrale.abonnieren()
        zentrale.starten()
        #expect(await Hilfen.warten { quelle.oeffnungen == 1 })
        zentrale.stoppen()
        #expect(await Hilfen.warten { quelle.abgebaut == 1 })
        zentrale.starten()
        // Der erste Start hat nichts verteilt; der zweite meldet den Wiederaufbau vor den neuen Meldungen.
        #expect(await lesen(alle, 2) == [.wiederaufgebaut, .dokument(2)])
        zentrale.starten()  // läuft schon: kein weiteres .wiederaufgebaut
        zentrale.stoppen()
    }

    @Test("Lokale Meldungen (.geloescht) laufen über verteilen() an die Abonnenten ihrer Sorte")
    func geloeschtLokal() async {
        let (zentrale, _) = aufbau([StromVerbindung()])
        let geloescht = zentrale.abonnieren([.geloescht])
        let rechnungen = zentrale.abonnieren([.rechnung])
        zentrale.verteilen(.geloescht(7))
        zentrale.verteilen(.rechnung(1))
        #expect(await lesen(geloescht, 1) == [.geloescht(7)])
        #expect(await lesen(rechnungen, 1) == [.rechnung(1)])
    }
}
