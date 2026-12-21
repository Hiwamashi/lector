import Foundation
import Testing
@testable import Lector

/// Pfad, Methode, Query und Rumpf jedes Alltagsaufrufs gegen `TransportAttrappe`.
@Suite("APIClient: Alltagsaufrufe")
struct AlltagClientTests {
    /// Antwortet auf jede Anfrage mit `antwort`.
    private func aufbau(_ antwort: AttrappenAntwort) -> (APIClient, TransportAttrappe) {
        Hilfen.client { _ in antwort }
    }

    private func letzte(_ transport: TransportAttrappe) async throws -> URLRequest {
        try #require(await transport.anfragen.last)
    }

    private func abfrage(_ anfrage: URLRequest) -> [URLQueryItem] {
        URLComponents(url: anfrage.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []
    }

    private func werte(_ anfrage: URLRequest, _ name: String) -> [String] {
        abfrage(anfrage).filter { $0.name == name }.compactMap(\.value)
    }

    private let dokument = AttrappenAntwort.json(AlltagDekodierung.dokumentJSON)
    private let rechnung = AttrappenAntwort.json(AlltagDekodierung.rechnungDetailJSON)

    // MARK: Auskunft, Stammdaten, Archiv

    @Test("features und masterdata: GET ohne Query, mit Schlüssel")
    func auskunft() async throws {
        let (client, transport) = aufbau(.json(#"{"archive":true}"#))
        _ = try await client.funktionen()
        var a = try await letzte(transport)
        #expect(a.httpMethod == "GET" && a.url?.path == "/api/v1/features" && a.bearer == "k1")
        let (c2, t2) = aufbau(.json(#"{"correspondents":[],"document_types":[],"tags":[]}"#))
        _ = try await c2.stammdaten()
        a = try await letzte(t2)
        #expect(a.httpMethod == "GET" && a.url?.path == "/api/v1/masterdata" && a.url?.query == nil)
    }

    @Test("Archiv: alle Filter als Query, Tags wiederholt, Standardsortierung und Seite 1")
    func archivQuery() async throws {
        let json = #"{"rows":[],"count":0,"page":1,"total_pages":0,"filters":{"q":null,"correspondent":null,"document_type":null,"tag_ids":[],"from":null,"to":null,"sort":"-created"}}"#
        let (client, transport) = aufbau(.json(json))
        _ = try await client.archiv(ArchivAbfrage())
        var a = try await letzte(transport)
        #expect(a.httpMethod == "GET" && a.url?.path == "/api/v1/archive")
        #expect(abfrage(a).map(\.name) == ["sort", "page"])
        #expect(werte(a, "sort") == ["-created"] && werte(a, "page") == ["1"])

        var voll = ArchivAbfrage()
        voll.suche = "  Versicherung C++ & Co  "
        voll.korrespondent = 4
        voll.dokumenttyp = 2
        voll.tags = [3, 7]
        voll.von = Kalendertag(iso: "2023-01-01")
        voll.bis = Kalendertag(iso: "2023-12-31")
        voll.sortierung = .titel
        voll.seite = 3
        _ = try await client.archiv(voll)
        a = try await letzte(transport)
        #expect(werte(a, "q") == ["Versicherung C++ & Co"])
        #expect(a.url?.absoluteString.contains("q=Versicherung%20C%2B%2B%20%26%20Co") == true)
        #expect(werte(a, "correspondent") == ["4"] && werte(a, "document_type") == ["2"])
        #expect(werte(a, "tag") == ["3", "7"])
        #expect(werte(a, "from") == ["2023-01-01"] && werte(a, "to") == ["2023-12-31"])
        #expect(werte(a, "sort") == ["title"] && werte(a, "page") == ["3"])
    }

    // MARK: Dokument

    @Test("Dokument laden, Notiz anlegen, Notiz und Dokument löschen")
    func dokumentAufrufe() async throws {
        let (client, transport) = aufbau(dokument)
        let d = try await client.dokument(paperlessId: 1234)
        #expect(d.paperlessId == 1234)
        var a = try await letzte(transport)
        #expect(a.httpMethod == "GET" && a.url?.path == "/api/v1/paperless/1234")

        _ = try await client.notizAnlegen(paperlessId: 1234, text: "Hallo")
        a = try await letzte(transport)
        #expect(a.httpMethod == "POST" && a.url?.path == "/api/v1/paperless/1234/notes")
        #expect(a.jsonRumpf as? [String: String] == ["text": "Hallo"])
        #expect(a.value(forHTTPHeaderField: "Content-Type") == "application/json")

        let (c2, t2) = aufbau(.leer(204))
        try await c2.notizLoeschen(paperlessId: 1234, notizId: 7)
        a = try await letzte(t2)
        #expect(a.httpMethod == "DELETE" && a.url?.path == "/api/v1/paperless/1234/notes/7")
        try await c2.dokumentLoeschen(paperlessId: 1234)
        a = try await letzte(t2)
        #expect(a.httpMethod == "DELETE" && a.url?.path == "/api/v1/paperless/1234")
    }

    @Test("PATCH: orig vollständig mit null, changes nur geänderte Felder, leeren als null")
    func patchRumpf() async throws {
        let (client, transport) = aufbau(dokument)
        var aenderung = MetadatenAenderung()
        aenderung.title = .some("Neuer Titel")
        aenderung.correspondent = .some(nil)
        aenderung.tagIds = [5, 6]
        aenderung.newTags = ["Neu"]
        aenderung.asn = .some(12)
        aenderung.created = .some(Kalendertag(iso: "2026-12-01"))
        _ = try await client.dokumentSpeichern(
            paperlessId: 1234,
            anfrage: MetadatenSpeichernAnfrage(modified: "M1", orig: AlltagDekodierung.metadaten, changes: aenderung, confirmNew: true))
        let a = try await letzte(transport)
        #expect(a.httpMethod == "PATCH" && a.url?.path == "/api/v1/paperless/1234")
        let rumpf = try #require(a.jsonRumpf)
        #expect(rumpf["modified"] as? String == "M1")
        #expect(rumpf["confirm_new"] as? Bool == true)
        let orig = try #require(rumpf["orig"] as? [String: Any])
        #expect(Set(orig.keys) == ["title", "created", "correspondent", "document_type", "tag_ids", "asn"])
        #expect(orig["asn"] is NSNull)
        #expect(orig["document_type"] as? String == "Rechnung")
        #expect(orig["tag_ids"] as? [Int] == [5])
        let changes = try #require(rumpf["changes"] as? [String: Any])
        #expect(Set(changes.keys) == ["title", "created", "correspondent", "tag_ids", "new_tags", "asn"])
        #expect(changes["title"] as? String == "Neuer Titel")
        #expect(changes["correspondent"] is NSNull)
        #expect(changes["created"] as? String == "2026-12-01")
        #expect(changes["asn"] as? Int == 12)
        #expect(changes["new_tags"] as? [String] == ["Neu"])
    }

    @Test("PATCH ohne Änderungen: changes ist ein leeres Objekt, modified darf null sein")
    func patchLeer() async throws {
        let (client, transport) = aufbau(dokument)
        #expect(MetadatenAenderung().istLeer)
        _ = try await client.dokumentSpeichern(
            paperlessId: 1,
            anfrage: MetadatenSpeichernAnfrage(modified: nil, orig: AlltagDekodierung.metadaten, changes: MetadatenAenderung(), confirmNew: false))
        let rumpf = try #require(try await letzte(transport).jsonRumpf)
        #expect((rumpf["changes"] as? [String: Any])?.isEmpty == true)
        #expect(rumpf["modified"] is NSNull)
        #expect(rumpf["confirm_new"] as? Bool == false)
    }

    @Test("Datei und Original: GET mit Schlüssel, Name aus Content-Disposition, Typ aus Content-Type")
    func dateien() async throws {
        let (client, transport) = aufbau(AttrappenAntwort(
            status: 200, rumpf: Data([1, 2, 3]),
            kopfzeilen: ["Content-Type": "application/pdf", "Content-Disposition": #"inline; filename="dokument-1234.pdf""#]))
        let datei = try await client.datei(paperlessId: 1234)
        #expect(datei == DateiAntwort(daten: Data([1, 2, 3]), dateiname: "dokument-1234.pdf", inhaltstyp: "application/pdf"))
        var a = try await letzte(transport)
        #expect(a.httpMethod == "GET" && a.url?.path == "/api/v1/paperless/1234/file" && a.bearer == "k1")
        #expect(a.value(forHTTPHeaderField: "Accept") == "*/*")
        _ = try await client.original(vorgangId: 9)
        a = try await letzte(transport)
        #expect(a.url?.path == "/api/v1/documents/9/original")
    }

    @Test("Dateiname aus Content-Disposition: einfach, kodiert, Pfad und Punkte entfernt")
    func dateiname() {
        #expect(DateiAntwort.dateiname(ausKopfzeile: nil) == nil)
        #expect(DateiAntwort.dateiname(ausKopfzeile: "attachment; filename=rechnung.xml") == "rechnung.xml")
        #expect(DateiAntwort.dateiname(ausKopfzeile: #"inline; filename="a b.pdf"; size=3"#) == "a b.pdf")
        #expect(DateiAntwort.dateiname(ausKopfzeile: "attachment; filename*=UTF-8''K%C3%BCndigung.pdf; filename=x.pdf") == "Kündigung.pdf")
        #expect(DateiAntwort.dateiname(ausKopfzeile: #"inline; filename="../../etc/passwd""#) == "passwd")
        #expect(DateiAntwort.dateiname(ausKopfzeile: #"inline; filename="..""#) == nil)
        #expect(DateiAntwort.dateiname(ausKopfzeile: "inline") == nil)
    }

    @Test("Datei-Fehler: 415 und original_missing kommen mit Code an")
    func dateiFehler() async {
        let (client, _) = aufbau(.fehler(415, "unsupported_type", "Typ"))
        await #expect(throws: APIFehler.server(status: 415, code: .typNichtUnterstuetzt, meldung: "Typ")) {
            try await client.datei(paperlessId: 1)
        }
        let (c2, _) = aufbau(.fehler(404, "original_missing", "Weg"))
        await #expect(throws: APIFehler.server(status: 404, code: .originalFehlt, meldung: "Weg")) {
            try await c2.original(vorgangId: 1)
        }
    }

    // MARK: Rechnungen

    @Test("Rechnungsliste: Standard offen, 100 pro Seite, offset, Suche, Sortierung")
    func rechnungsListe() async throws {
        let (client, transport) = aufbau(.json(#"{"invoices":[],"limit":100,"truncated":false,"offset":0}"#))
        _ = try await client.rechnungen(RechnungsAbfrage())
        var a = try await letzte(transport)
        #expect(a.httpMethod == "GET" && a.url?.path == "/api/v1/invoices")
        #expect(werte(a, "open") == ["true"] && werte(a, "limit") == ["100"] && werte(a, "offset") == ["0"])
        #expect(werte(a, "sort") == ["date"] && werte(a, "dir") == ["desc"] && werte(a, "q").isEmpty)

        var zweite = RechnungsAbfrage()
        zweite.suche = "Telekom"
        zweite.nurOffene = false
        zweite.sortierung = .betrag
        zweite.aufsteigend = true
        zweite.offset = 100
        _ = try await client.rechnungen(zweite)
        a = try await letzte(transport)
        #expect(werte(a, "q") == ["Telekom"] && werte(a, "open") == ["false"])
        #expect(werte(a, "sort") == ["amount"] && werte(a, "dir") == ["asc"] && werte(a, "offset") == ["100"])
    }

    @Test("Rechnung laden, Zahldaten speichern (alle Felder, null wenn leer), überwiesen")
    func rechnungAufrufe() async throws {
        let (client, transport) = aufbau(rechnung)
        _ = try await client.rechnung(id: 37)
        var a = try await letzte(transport)
        #expect(a.httpMethod == "GET" && a.url?.path == "/api/v1/invoices/37")

        _ = try await client.zahldatenSpeichern(
            rechnungId: 37, ZahldatenAnfrage(creditorName: "Firma", iban: "DE00", bic: nil, amount: 12.5, purpose: nil))
        a = try await letzte(transport)
        #expect(a.httpMethod == "PUT" && a.url?.path == "/api/v1/invoices/37/payment")
        let rumpf = try #require(a.jsonRumpf)
        #expect(Set(rumpf.keys) == ["creditor_name", "iban", "bic", "amount", "purpose"])
        #expect(rumpf["creditor_name"] as? String == "Firma")
        #expect(rumpf["amount"] as? Double == 12.5)
        #expect(rumpf["bic"] is NSNull && rumpf["purpose"] is NSNull)

        _ = try await client.ueberwiesen(rechnungId: 37, true)
        a = try await letzte(transport)
        #expect(a.httpMethod == "PUT" && a.url?.path == "/api/v1/invoices/37/paid")
        #expect(a.jsonRumpf as? [String: Bool] == ["paid": true])
        _ = try await client.ueberwiesen(rechnungId: 37, false)
        #expect(try await letzte(transport).jsonRumpf as? [String: Bool] == ["paid": false])
    }

    @Test("Export: POST mit confirm, Ausgang kommt als Ergebnis; Abgleich: PUT mit decision, Beleg-ID kodiert")
    func exportUndAbgleich() async throws {
        let (client, transport) = aufbau(.json(#"{"outcome":{"status":"exported","message":"ok","reasons":[],"voucher_id":"V9"},"invoice":\#(AlltagDekodierung.rechnungDetailJSON)}"#))
        let ergebnis = try await client.exportieren(rechnungId: 37)
        #expect(ergebnis.outcome.art == .exportiert)
        var a = try await letzte(transport)
        #expect(a.httpMethod == "POST" && a.url?.path == "/api/v1/invoices/37/export")
        #expect(a.jsonRumpf as? [String: Bool] == ["confirm": false])
        _ = try await client.exportieren(rechnungId: 37, bestaetigt: true)
        #expect(try await letzte(transport).jsonRumpf as? [String: Bool] == ["confirm": true])

        let (c2, t2) = aufbau(rechnung)
        _ = try await c2.belegEntscheiden(rechnungId: 37, belegId: "V 1/2", .bestaetigen)
        a = try await letzte(t2)
        #expect(a.httpMethod == "PUT")
        #expect(a.url?.absoluteString.hasSuffix("/api/v1/invoices/37/matches/V%201%2F2") == true)
        #expect(a.jsonRumpf as? [String: String] == ["decision": "confirm"])
        _ = try await c2.belegEntscheiden(rechnungId: 37, belegId: "V1", .verwerfen)
        #expect(try await letzte(t2).jsonRumpf as? [String: String] == ["decision": "reject"])
    }

    @Test("SevDesk-Stand: GET, Abruf: POST ohne Rumpf")
    func sevdesk() async throws {
        let (client, transport) = aufbau(.json(#"{"ok":true,"last_success_at":null,"last_error":null,"last_error_at":null}"#))
        _ = try await client.sevdeskStand()
        var a = try await letzte(transport)
        #expect(a.httpMethod == "GET" && a.url?.path == "/api/v1/sevdesk/status")
        let abruf = try await client.sevdeskAbrufen()
        #expect(abruf.ok)
        a = try await letzte(transport)
        #expect(a.httpMethod == "POST" && a.url?.path == "/api/v1/sevdesk/refresh" && a.httpBody == nil)
    }

    // MARK: Empfänger

    @Test("Empfängerliste: Suche, missing, page")
    func empfaengerListe() async throws {
        let (client, transport) = aufbau(.json(#"{"rows":[],"options":[],"field_present":true,"count":0,"page":2,"total_pages":2}"#))
        _ = try await client.empfaenger(EmpfaengerAbfrage())
        var a = try await letzte(transport)
        #expect(a.httpMethod == "GET" && a.url?.path == "/api/v1/recipients")
        #expect(werte(a, "missing") == ["false"] && werte(a, "page") == ["1"] && werte(a, "q").isEmpty)
        _ = try await client.empfaenger(EmpfaengerAbfrage(suche: "Max", nurOhneEmpfaenger: true, seite: 2))
        a = try await letzte(transport)
        #expect(werte(a, "q") == ["Max"] && werte(a, "missing") == ["true"] && werte(a, "page") == ["2"])
    }

    @Test("Empfänger setzen und entfernen (null), Vorschlag anfordern")
    func empfaengerSetzen() async throws {
        let (client, transport) = aufbau(.json(#"{"paperless_id":1234,"recipient":"Max"}"#))
        _ = try await client.empfaengerSetzen(paperlessId: 1234, "Max")
        var a = try await letzte(transport)
        #expect(a.httpMethod == "PUT" && a.url?.path == "/api/v1/paperless/1234/recipient")
        #expect(a.jsonRumpf as? [String: String] == ["recipient": "Max"])
        _ = try await client.empfaengerSetzen(paperlessId: 1234, nil)
        let leer = try #require(try await letzte(transport).jsonRumpf)
        #expect(leer.count == 1 && leer["recipient"] is NSNull)

        let (c2, t2) = aufbau(.json(#"{"suggestion":null}"#))
        let v = try await c2.empfaengerVorschlag(paperlessId: 1234)
        #expect(v.suggestion == nil)
        a = try await letzte(t2)
        #expect(a.httpMethod == "POST" && a.url?.path == "/api/v1/paperless/1234/recipient/suggestion" && a.httpBody == nil)
    }

    @Test("invalid_recipient und match_not_open kommen als Code an")
    func fehlerCodes() async {
        let (client, _) = aufbau(.fehler(422, "invalid_recipient", "Nein"))
        await #expect(throws: APIFehler.server(status: 422, code: .ungueltigerEmpfaenger, meldung: "Nein")) {
            try await client.empfaengerSetzen(paperlessId: 1, "X")
        }
        let (c2, _) = aufbau(.fehler(404, "match_not_open", "Zu"))
        await #expect(throws: APIFehler.server(status: 404, code: .belegNichtOffen, meldung: "Zu")) {
            try await c2.belegEntscheiden(rechnungId: 1, belegId: "V", .verwerfen)
        }
    }

    @Test("401 verwirft die Sitzung auch bei Alltagsaufrufen")
    func nichtAngemeldet() async {
        let (client, _) = aufbau(.fehler(401, "not_authenticated", "Nein"))
        await #expect(throws: APIFehler.nichtAngemeldet) { try await client.stammdaten() }
    }
}
