import Foundation
import Testing
@testable import Lector

@MainActor
@Suite("Rechnungsliste: Filter, Blättern, Live")
struct RechnungsListenModellTests {
    private struct Aufbau {
        let modell: RechnungsListenModell
        let transport: TransportAttrappe
        let zentrale: LiveZentrale
    }

    private func aufbau(_ antworter: @escaping TransportAttrappe.Antworter) -> Aufbau {
        let (client, transport) = Hilfen.client(antworter)
        let quelle = StromQuelleAttrappe([StromVerbindung()])
        let strom = EreignisStrom(client: client, quelle: quelle, pause: PausenProtokoll().pause)
        let zentrale = LiveZentrale(strom: strom)
        return Aufbau(modell: RechnungsListenModell(client: client, live: zentrale), transport: transport, zentrale: zentrale)
    }

    private nonisolated static func abfrage(_ anfrage: URLRequest) -> [String: String] {
        let items = URLComponents(url: anfrage.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []
        return Dictionary(uniqueKeysWithValues: items.map { ($0.name, $0.value ?? "") })
    }

    @Test("Laden fragt „offen“ vorausgewählt, nach Datum absteigend, 100 je Seite")
    func laden() async throws {
        let a = aufbau { _ in RechnungenHilfen.liste([3, 2, 1]) }
        await a.modell.laden()
        #expect(a.modell.rechnungen.map(\.id) == [3, 2, 1])
        #expect(a.modell.ladezustand == .bereit)
        #expect(!a.modell.weitereVerfuegbar)
        let anfrage = try #require(await a.transport.anfragen.last)
        #expect(Self.abfrage(anfrage) == ["open": "true", "sort": "date", "dir": "desc", "limit": "100", "offset": "0"])
    }

    @Test("Zweite Seite: offset ab der Zahl geladener Zeilen, Doppelte bleiben draußen")
    func zweiteSeite() async throws {
        let a = aufbau { anfrage in
            Self.abfrage(anfrage)["offset"] == "0"
                ? RechnungenHilfen.liste([5, 4], truncated: true)
                : RechnungenHilfen.liste([4, 3], truncated: false, offset: 2)
        }
        await a.modell.laden()
        #expect(a.modell.weitereVerfuegbar)
        await a.modell.weitereLaden()
        #expect(a.modell.rechnungen.map(\.id) == [5, 4, 3])
        let letzte = try #require(await a.transport.anfragen.last)
        #expect(Self.abfrage(letzte)["offset"] == "2")
        #expect(Self.abfrage(letzte)["limit"] == "100")
    }

    @Test("Ende der Liste: bei truncated false folgt keine weitere Anfrage")
    func endeDerListe() async {
        let a = aufbau { _ in RechnungenHilfen.liste([2, 1]) }
        await a.modell.laden()
        await a.modell.weitereLaden()
        await a.modell.weitereLaden()
        #expect(await a.transport.anzahl(pfad: "/api/v1/invoices") == 1)
        #expect(!a.modell.weitereVerfuegbar)
    }

    @Test("Fehler beim Nachladen: Liste bleibt, Meldung steht bereit")
    func nachladenFehler() async {
        let a = aufbau { anfrage in
            Self.abfrage(anfrage)["offset"] == "0" ? RechnungenHilfen.liste([2, 1], truncated: true) : .fehler(502, "paperless_unavailable")
        }
        await a.modell.laden()
        await a.modell.weitereLaden()
        #expect(a.modell.rechnungen.count == 2)
        #expect(a.modell.weitereFehler == AlltagsFehler.paperlessNichtErreichbar)
        #expect(a.modell.weitereVerfuegbar)
    }

    @Test("Suche, Sortierung und „alle“ gehen als Parameter an den Dienst; Zurücksetzen stellt „offen“ wieder her")
    func filter() async throws {
        let a = aufbau { _ in RechnungenHilfen.liste([1]) }
        await a.modell.laden()
        await a.modell.sucheSetzen("  Strom ")
        await a.modell.nurOffeneSetzen(false)
        await a.modell.sortierungWaehlen(.betrag)
        await a.modell.richtungSetzen(aufsteigend: true)
        let letzte = try #require(await a.transport.anfragen.last)
        #expect(Self.abfrage(letzte) == ["q": "Strom", "open": "false", "sort": "amount", "dir": "asc", "limit": "100", "offset": "0"])
        #expect(a.modell.filterAktiv)
        await a.modell.filterZuruecksetzen()
        let danach = try #require(await a.transport.anfragen.last)
        #expect(Self.abfrage(danach)["open"] == "true")
        #expect(Self.abfrage(danach)["q"] == nil)
        #expect(!a.modell.filterAktiv)
    }

    @Test("Eine veraltete Antwort überschreibt den neueren Filter nicht")
    func veralteteAntwort() async {
        let a = aufbau { anfrage in
            if anfrage.url?.query?.contains("q=Neu") == true { return RechnungenHilfen.liste([1]) }
            try await Task.sleep(for: .milliseconds(150))
            return RechnungenHilfen.liste([9, 8])
        }
        let langsam = Task { await a.modell.laden() }
        try? await Task.sleep(for: .milliseconds(30))
        await a.modell.sucheSetzen("Neu")
        await langsam.value
        #expect(a.modell.rechnungen.map(\.id) == [1])
    }

    @Test("Netzfehler beim Laden: Meldung, Zeilen bleiben")
    func ladenOhneNetz() async {
        let konfiguration = testKonfiguration()
        let transport = TransportOhneNetz()
        let sitzung = AuthSession(konfiguration: konfiguration, transport: transport, tokenStore: SpeicherTokenStore("k1"))
        let client = APIClient(konfiguration: konfiguration, transport: transport, sitzung: sitzung)
        let strom = EreignisStrom(client: client, quelle: StromQuelleAttrappe([]), pause: PausenProtokoll().pause)
        let modell = RechnungsListenModell(client: client, live: LiveZentrale(strom: strom))
        await modell.laden()
        #expect(modell.ladezustand == .fehler(AlltagsFehler.keinNetz))
    }

    @Test("Eine überwiesene Rechnung verschwindet bei „offen“, bei „alle“ bleibt die Zeile ersetzt")
    func ueberwiesenEntfernt() async throws {
        let a = aufbau { _ in RechnungenHilfen.liste([3, 2, 1]) }
        await a.modell.laden()
        let detail = try JSONKodierung.decoder().decode(RechnungDetailDTO.self, from: Data(RechnungenHilfen.detail(2, paid: true).utf8))
        a.modell.uebernehmen(detail)
        #expect(a.modell.rechnungen.map(\.id) == [3, 1])

        let b = aufbau { _ in RechnungenHilfen.liste([3, 2, 1]) }
        await b.modell.nurOffeneSetzen(false)
        b.modell.uebernehmen(detail)
        #expect(b.modell.rechnungen.map(\.id) == [3, 2, 1])
        #expect(b.modell.rechnungen[1].paid)
    }

    @Test("Nach dem Entfernen beginnt die nächste Seite eine Stelle früher")
    func offsetNachEntfernen() async throws {
        let a = aufbau { anfrage in
            Self.abfrage(anfrage)["offset"] == "0" ? RechnungenHilfen.liste([5, 4, 3], truncated: true) : RechnungenHilfen.liste([2], offset: 2)
        }
        await a.modell.laden()
        a.modell.uebernehmen(try JSONKodierung.decoder().decode(
            RechnungDetailDTO.self, from: Data(RechnungenHilfen.detail(4, paid: true).utf8)))
        await a.modell.weitereLaden()
        let letzte = try #require(await a.transport.anfragen.last)
        #expect(Self.abfrage(letzte)["offset"] == "2")
        #expect(a.modell.rechnungen.map(\.id) == [5, 3, 2])
    }

    @Test("Live: inv:-Meldung ersetzt die Zeile an ihrer Stelle, ohne neu zu sortieren")
    func liveErsetzt() async throws {
        let a = aufbau { anfrage in
            if anfrage.url?.path == "/api/v1/invoices/2" { return .json(RechnungenHilfen.detail(2, giro: "edited")) }
            return RechnungenHilfen.liste([3, 2, 1])
        }
        let aufgabe = Task { await a.modell.betreiben() }
        #expect(await Hilfen.warten { a.modell.rechnungen.count == 3 && a.zentrale.abonnentenAnzahl == 1 })
        a.zentrale.verteilen(.rechnung(2))
        #expect(await Hilfen.warten { a.modell.rechnungen.first { $0.id == 2 }?.giroStatus == "edited" })
        #expect(a.modell.rechnungen.map(\.id) == [3, 2, 1])
        // Eine Rechnung außerhalb der Liste wird nicht abgefragt.
        a.zentrale.verteilen(.rechnung(99))
        try? await Task.sleep(for: .milliseconds(50))
        #expect(await a.transport.anzahl(pfad: "/api/v1/invoices/99") == 0)
        aufgabe.cancel()
    }

    @Test("Lokale Meldung .geloescht entfernt die Rechnung mit dieser paperless_id")
    func geloeschtEntfernt() async {
        let a = aufbau { _ in RechnungenHilfen.liste([3, 2, 1]) }
        let aufgabe = Task { await a.modell.betreiben() }
        #expect(await Hilfen.warten { a.modell.rechnungen.count == 3 && a.zentrale.abonnentenAnzahl == 1 })
        a.zentrale.verteilen(.geloescht(5))
        a.zentrale.verteilen(.geloescht(1002))
        #expect(await Hilfen.warten { a.modell.rechnungen.map(\.id) == [3, 1] })
        aufgabe.cancel()
    }
}
