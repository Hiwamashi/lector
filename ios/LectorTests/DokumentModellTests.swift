import Foundation
import Testing
@testable import Lector

@MainActor
@Suite("DokumentModell: Laden, Live, Notizen, Löschen")
struct DokumentModellTests {
    private struct Aufbau {
        let modell: DokumentModell
        let transport: TransportAttrappe
        let zentrale: LiveZentrale
    }

    private func aufbau(
        geaendert: @escaping (PaperlessDokumentDTO) -> Void = { _ in }, geloescht: @escaping (Int) -> Void = { _ in },
        _ antworter: @escaping TransportAttrappe.Antworter
    ) -> Aufbau {
        let (client, transport) = Hilfen.client(antworter)
        let zentrale = ArchivTestHilfen.zentrale(client)
        let modell = DokumentModell(
            paperlessId: 1234, client: client, bereiche: BereichsModell(client: client), live: zentrale,
            geaendert: geaendert, geloescht: geloescht)
        return Aufbau(modell: modell, transport: transport, zentrale: zentrale)
    }

    nonisolated private static func ok(_ titel: String = "Beispieltitel", notizen: String = "[]") -> AttrappenAntwort {
        .json(ArchivTestHilfen.dokument(titel: titel, notizen: notizen))
    }

    @Test("Laden zeigt das Dokument")
    func laden() async {
        let a = aufbau { _ in Self.ok() }
        await a.modell.laden()
        #expect(a.modell.ladezustand == .bereit)
        #expect(a.modell.dokument?.title == "Beispieltitel")
        #expect(await a.transport.anfragen.first?.url?.path == "/api/v1/paperless/1234")
    }

    @Test("Fehler beim Laden: fester Text für nicht erreichbares Paperless")
    func ladefehler() async {
        let a = aufbau { _ in .fehler(502, "paperless_unavailable") }
        await a.modell.laden()
        #expect(a.modell.ladezustand == .fehler(AlltagsFehler.paperlessNichtErreichbar))
        #expect(a.modell.dokument == nil)
    }

    @Test("Live: Eine Meldung zu diesem Dokument lädt neu, andere Dokumente nicht")
    func liveNeuladen() async {
        let zaehler = ZaehlerAttrappe()
        let a = aufbau { _ in Self.ok(zaehler.erhoehen() == 1 ? "Alt" : "Neu") }
        let aufgabe = Task { await a.modell.starten() }
        #expect(await Hilfen.warten { a.modell.dokument?.title == "Alt" })
        a.zentrale.verteilen(.paperless(999))
        a.zentrale.verteilen(.rechnung(1234))
        a.zentrale.verteilen(.paperless(1234))
        #expect(await Hilfen.warten { a.modell.dokument?.title == "Neu" })
        #expect(await a.transport.anzahl(pfad: "/api/v1/paperless/1234") == 2)
        aufgabe.cancel()
    }

    @Test("Live: Ein Formular mit Änderungen wird nicht überschrieben, es erscheint nur der Hinweis")
    func liveMitFormular() async {
        let a = aufbau { _ in Self.ok() }
        let aufgabe = Task { await a.modell.starten() }
        #expect(await Hilfen.warten { a.modell.dokument != nil })
        a.modell.bearbeiten()
        a.modell.formular?.eingabe.titel = "Meine Änderung"
        a.zentrale.verteilen(.paperless(1234))
        #expect(await Hilfen.warten { a.modell.hinweis == DokumentModell.geaendertHinweis })
        #expect(a.modell.formular?.eingabe.titel == "Meine Änderung")
        #expect(await a.transport.anzahl(pfad: "/api/v1/paperless/1234") == 1)
        aufgabe.cancel()
    }

    @Test("Live: Ein unverändertes Formular übernimmt den neuen Stand")
    func liveUnveraendertesFormular() async {
        let zaehler = ZaehlerAttrappe()
        let a = aufbau { _ in Self.ok(zaehler.erhoehen() == 1 ? "Alt" : "Neu") }
        let aufgabe = Task { await a.modell.starten() }
        #expect(await Hilfen.warten { a.modell.dokument != nil })
        a.modell.bearbeiten()
        a.zentrale.verteilen(.paperless(1234))
        #expect(await Hilfen.warten { a.modell.formular?.eingabe.titel == "Neu" })
        #expect(a.modell.hinweis == nil)
        aufgabe.cancel()
    }

    @Test("Speichern schließt das Formular und meldet den neuen Stand")
    func speichern() async {
        let gemeldet = ErgebnisBox()
        let a = aufbau(geaendert: { gemeldet.setzen($0.title) }) { request in
            request.httpMethod == "PATCH" ? Self.ok("Neuer Titel") : Self.ok()
        }
        await a.modell.laden()
        a.modell.bearbeiten()
        a.modell.formular?.eingabe.titel = "Neuer Titel"
        await a.modell.speichern()
        #expect(a.modell.formular == nil)
        #expect(a.modell.dokument?.title == "Neuer Titel")
        #expect(gemeldet.wert == "Neuer Titel")
    }

    @Test("Notiz anlegen: Text getrimmt gesendet, Antwort übernommen, Eingabe geleert; leer wird abgelehnt")
    func notizAnlegen() async throws {
        let neu = #"[{"id":8,"text":"Hallo","author":"sascha","created":"2026-12-02T09:00:00Z"}]"#
        let a = aufbau { request in request.httpMethod == "POST" ? Self.ok(notizen: neu) : Self.ok() }
        await a.modell.laden()
        a.modell.notizText = "   "
        await a.modell.notizAnlegen()
        #expect(a.modell.notizFehler != nil)
        #expect(await a.transport.anzahl(pfad: "/api/v1/paperless/1234/notes") == 0)
        a.modell.notizText = "  Hallo \n"
        await a.modell.notizAnlegen()
        let anfrage = try #require(await a.transport.anfragen(pfad: "/api/v1/paperless/1234/notes").first)
        #expect(ArchivTestHilfen.rumpf(anfrage)["text"] as? String == "Hallo")
        #expect(a.modell.dokument?.notes.map(\.text) == ["Hallo"])
        #expect(a.modell.notizText.isEmpty)
        #expect(a.modell.notizFehler == nil)
    }

    @Test("Notiz anlegen: Feldfehler des Dienstes steht bei der Notiz")
    func notizFehler() async {
        let a = aufbau { request in
            request.httpMethod == "POST"
                ? ArchivTestHilfen.fehler(422, "invalid", details: #"{"fields":{"text":"Zu lang."}}"#) : Self.ok()
        }
        await a.modell.laden()
        a.modell.notizText = "x"
        await a.modell.notizAnlegen()
        #expect(a.modell.notizFehler == "Zu lang.")
        #expect(a.modell.notizText == "x")
    }

    @Test("Notiz löschen: DELETE auf die Notiz, danach neuer Stand")
    func notizLoeschen() async throws {
        let alt = #"[{"id":7,"text":"Weg damit","author":null,"created":"2026-12-02T09:00:00Z"}]"#
        let a = aufbau { request in
            request.httpMethod == "DELETE" ? .leer(204) : Self.ok(notizen: alt)
        }
        await a.modell.laden()
        let notiz = try #require(a.modell.dokument?.notes.first)
        await a.modell.notizLoeschen(notiz)
        let loeschen = await a.transport.anfragen.filter { $0.httpMethod == "DELETE" }
        #expect(loeschen.count == 1)
        #expect(loeschen.first?.url?.path == "/api/v1/paperless/1234/notes/7")
        #expect(await a.transport.anzahl(pfad: "/api/v1/paperless/1234") == 2)
    }

    @Test("Dokument löschen: DELETE, geloescht gesetzt und die Liste informiert")
    func loeschen() async {
        let entfernt = ErgebnisBox()
        let a = aufbau(geloescht: { entfernt.setzen(String($0)) }) { request in
            request.httpMethod == "DELETE" ? .leer(204) : Self.ok()
        }
        await a.modell.laden()
        await a.modell.loeschen()
        #expect(a.modell.geloescht)
        #expect(entfernt.wert == "1234")
        let loeschen = await a.transport.anfragen.filter { $0.httpMethod == "DELETE" }
        #expect(loeschen.first?.url?.path == "/api/v1/paperless/1234")
    }

    @Test("Löschen scheitert: Fehlertext, nicht gelöscht")
    func loeschenScheitert() async {
        let a = aufbau { request in
            request.httpMethod == "DELETE" ? .fehler(502, "paperless_unavailable") : Self.ok()
        }
        await a.modell.laden()
        await a.modell.loeschen()
        #expect(!a.modell.geloescht)
        #expect(a.modell.fehler == AlltagsFehler.paperlessNichtErreichbar)
    }

    @Test("Die Datei liegt nur für die Dauer der Anzeige als temporäre Datei vor")
    func temporaereDatei() async throws {
        let a = aufbau { request in
            request.url?.path.hasSuffix("/file") == true
                ? AttrappenAntwort(
                    status: 200, rumpf: Data([37, 80, 68, 70]),
                    kopfzeilen: ["Content-Type": "application/pdf", "Content-Disposition": "inline; filename=\"rechnung.pdf\""])
                : Self.ok()
        }
        let betrachter = DateiBetrachterModell(quelle: a.modell.dateiQuelle)
        await betrachter.laden()
        #expect(betrachter.ladezustand == .bereit)
        let datei = try #require(betrachter.datei)
        #expect(datei.lastPathComponent == "rechnung.pdf")
        #expect(FileManager.default.fileExists(atPath: datei.path))
        #expect(await a.transport.anzahl(pfad: "/api/v1/paperless/1234/file") == 1)
        betrachter.aufraeumen()
        #expect(!FileManager.default.fileExists(atPath: datei.path))
    }

    @Test("Dokument löschen: die LiveZentrale verteilt lokal .geloescht mit der Paperless-Kennung")
    func loeschenVerteilt() async {
        let a = aufbau { request in request.httpMethod == "DELETE" ? .leer(204) : Self.ok() }
        var meldungen = a.zentrale.abonnieren([.geloescht]).makeAsyncIterator()
        await a.modell.laden()
        await a.modell.loeschen()
        #expect(await meldungen.next() == .geloescht(1234))
    }
}
