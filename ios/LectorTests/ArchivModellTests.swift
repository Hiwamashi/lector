import Foundation
import Synchronization
import Testing
@testable import Lector

@MainActor
@Suite("ArchivModell: Suche, Filter, Blättern")
struct ArchivModellTests {
    private func aufbau(_ antworter: @escaping TransportAttrappe.Antworter) -> (ArchivModell, TransportAttrappe, BereichsModell) {
        let (client, transport) = Hilfen.client(antworter)
        let bereiche = BereichsModell(client: client)
        return (ArchivModell(client: client, bereiche: bereiche), transport, bereiche)
    }

    @Test("Laden holt die erste Seite mit Trefferzahl")
    func laden() async {
        let (modell, transport, _) = aufbau { _ in ArchivTestHilfen.archiv(ids: [3, 2, 1], count: 41, totalPages: 2) }
        await modell.laden()
        #expect(modell.ladezustand == .bereit)
        #expect(modell.zeilen.map(\.paperlessId) == [3, 2, 1])
        #expect(modell.anzahl == 41)
        #expect(modell.weitereVerfuegbar)
        let anfrage = await transport.anfragen(pfad: "/api/v1/archive").first
        #expect(anfrage?.httpMethod == "GET")
    }

    @Test("Filter, Suche und Sortierung gehen in die Query; jede Änderung lädt Seite 1")
    func filterInDerQuery() async throws {
        let (modell, transport, _) = aufbau { _ in ArchivTestHilfen.archiv(ids: [1]) }
        await modell.laden()
        await modell.sucheSetzen("  Versicherung ")
        await modell.filterSetzen(
            korrespondent: 4, dokumenttyp: 2, tags: [7, 9], von: Kalendertag(iso: "2023-01-01"), bis: Kalendertag(iso: "2023-12-31"))
        await modell.sortierungWaehlen(.titel)
        let letzte = try #require(await transport.anfragen(pfad: "/api/v1/archive").last)
        let query = ArchivTestHilfen.abfrage(letzte)
        func wert(_ name: String) -> [String] { query.filter { $0.name == name }.compactMap(\.value) }
        #expect(wert("q") == ["Versicherung"])
        #expect(wert("correspondent") == ["4"])
        #expect(wert("document_type") == ["2"])
        #expect(wert("tag") == ["7", "9"])
        #expect(wert("from") == ["2023-01-01"])
        #expect(wert("to") == ["2023-12-31"])
        #expect(wert("sort") == ["title"])
        #expect(wert("page") == ["1"])
        #expect(modell.filterAktiv)
        #expect(await transport.anzahl(pfad: "/api/v1/archive") == 4)
    }

    @Test("Zurücksetzen leert Suche und Filter, die Sortierung bleibt")
    func zuruecksetzen() async throws {
        let (modell, transport, _) = aufbau { _ in ArchivTestHilfen.archiv(ids: [1]) }
        await modell.sortierungWaehlen(.aeltesteZuerst)
        await modell.sucheSetzen("x")
        await modell.filterSetzen(korrespondent: 1, dokumenttyp: nil, tags: [2], von: nil, bis: nil)
        #expect(modell.filterAktiv)
        await modell.zuruecksetzen()
        #expect(!modell.filterAktiv)
        let letzte = try #require(await transport.anfragen(pfad: "/api/v1/archive").last)
        let namen = ArchivTestHilfen.abfrage(letzte).map(\.name)
        #expect(!namen.contains("q") && !namen.contains("correspondent") && !namen.contains("tag"))
        #expect(ArchivTestHilfen.abfrage(letzte).first { $0.name == "sort" }?.value == "created")
    }

    @Test("Blättern: die nächste Seite wird angehängt, Doppelte bleiben draußen")
    func blaettern() async throws {
        let (modell, transport, _) = aufbau { request in
            let seite = ArchivTestHilfen.abfrage(request).first { $0.name == "page" }?.value
            return seite == "2"
                ? ArchivTestHilfen.archiv(ids: [3, 2], count: 4, page: 2, totalPages: 2)
                : ArchivTestHilfen.archiv(ids: [5, 4, 3], count: 4, page: 1, totalPages: 2)
        }
        await modell.laden()
        #expect(modell.weitereVerfuegbar)
        await modell.weitereLaden()
        #expect(modell.zeilen.map(\.paperlessId) == [5, 4, 3, 2])
        #expect(!modell.weitereVerfuegbar)
        await modell.weitereLaden()
        #expect(await transport.anzahl(pfad: "/api/v1/archive") == 2)
    }

    @Test("Eine veraltete Antwort überschreibt die neuere Suche nicht")
    func veralteteAntwort() async {
        let (modell, _, _) = aufbau { request in
            let q = ArchivTestHilfen.abfrage(request).first { $0.name == "q" }?.value
            if q == "alt" {
                try await Task.sleep(for: .milliseconds(300))
                return ArchivTestHilfen.archiv(ids: [1])
            }
            return ArchivTestHilfen.archiv(ids: [2])
        }
        let langsam = Task { await modell.sucheSetzen("alt") }
        try? await Task.sleep(for: .milliseconds(50))
        await modell.sucheSetzen("neu")
        await langsam.value
        #expect(modell.zeilen.map(\.paperlessId) == [2])
        #expect(modell.abfrage.suche == "neu")
    }

    @Test("paperless_unavailable: fester Text, Erneut versuchen lädt")
    func paperlessNichtErreichbar() async {
        let zaehler = ZaehlerAttrappe()
        let (modell, _, _) = aufbau { _ in
            zaehler.erhoehen() == 1 ? .fehler(502, "paperless_unavailable") : ArchivTestHilfen.archiv(ids: [1])
        }
        await modell.laden()
        #expect(modell.ladezustand == .fehler(AlltagsFehler.paperlessNichtErreichbar))
        #expect(modell.zeilen.isEmpty)
        await modell.laden()
        #expect(modell.ladezustand == .bereit)
        #expect(modell.zeilen.count == 1)
    }

    @Test("Fehler beim Nachladen lässt die Liste stehen")
    func fehlerBeimNachladen() async {
        let (modell, _, _) = aufbau { request in
            ArchivTestHilfen.abfrage(request).first { $0.name == "page" }?.value == "2"
                ? .fehler(502, "paperless_unavailable")
                : ArchivTestHilfen.archiv(ids: [1], count: 2, totalPages: 2)
        }
        await modell.laden()
        await modell.weitereLaden()
        #expect(modell.zeilen.count == 1)
        #expect(modell.weitereFehler == AlltagsFehler.paperlessNichtErreichbar)
        #expect(modell.ladezustand == .bereit)
    }

    @Test("feature_disabled stößt eine neue Funktionsabfrage an")
    func featureDisabled() async {
        let (modell, transport, _) = aufbau { request in
            request.url?.path == "/api/v1/features" ? .json(#"{"archive":false}"#) : .fehler(404, "feature_disabled")
        }
        await modell.laden()
        #expect(await transport.anzahl(pfad: "/api/v1/features") == 1)
    }

    @Test("Entfernen und Angleichen einer Zeile aus der Dokumentansicht")
    func entfernenUndAktualisieren() async throws {
        let (modell, _, _) = aufbau { _ in ArchivTestHilfen.archiv(ids: [2, 1], count: 2) }
        await modell.laden()
        modell.aktualisieren(try ArchivTestHilfen.dto(ArchivTestHilfen.dokument(id: 1, titel: "Neuer Titel")))
        #expect(modell.zeilen.last?.title == "Neuer Titel")
        modell.entfernen(paperlessId: 2)
        #expect(modell.zeilen.map(\.paperlessId) == [1])
        #expect(modell.anzahl == 1)
    }

    @Test("Stammdaten für die Filter: Namen zu Kennungen")
    func stammdaten() async {
        let (modell, _, _) = aufbau { _ in .json(ArchivTestHilfen.stammdaten) }
        await modell.stammdatenLaden()
        #expect(modell.korrespondentName(2) == "Stadtwerke")
        #expect(modell.dokumenttypName(1) == "Rechnung")
        #expect(modell.tagName(6) == "Strom")
        #expect(modell.korrespondentName(nil) == nil)
    }

    @Test("Lokale Meldung .geloescht entfernt die Zeile auch ohne Rückruf der Dokumentansicht")
    func geloeschtBeobachten() async {
        let (client, _) = Hilfen.client { _ in ArchivTestHilfen.archiv(ids: [3, 2, 1]) }
        let zentrale = ArchivTestHilfen.zentrale(client)
        let modell = ArchivModell(client: client, bereiche: BereichsModell(client: client), live: zentrale)
        await modell.laden()
        let aufgabe = Task { await modell.geloeschtBeobachten() }
        #expect(await Hilfen.warten { zentrale.abonnentenAnzahl == 1 })
        zentrale.verteilen(.geloescht(2))
        #expect(await Hilfen.warten { modell.zeilen.map(\.paperlessId) == [3, 1] })
        #expect(modell.anzahl == 2)
        aufgabe.cancel()
    }
}

/// Zählt Aufrufe einer Attrappen-Antwort.
final class ZaehlerAttrappe: Sendable {
    private let wert = Mutex(0)
    func erhoehen() -> Int { wert.withLock { $0 += 1; return $0 } }
}
