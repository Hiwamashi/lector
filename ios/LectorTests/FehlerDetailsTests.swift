import Foundation
import Testing
@testable import Lector

@Suite("Fehlerantwort: Codes und details")
struct FehlerDetailsTests {
    private func fehler(_ status: Int, _ json: String) -> APIFehler {
        Anfrage.fehler(status: status, daten: Data(json.utf8))
    }

    @Test("conflict: details.current wird als Dokumentansicht gelesen")
    func konflikt() throws {
        let dokument = AlltagDekodierung.dokumentJSON
        let f = fehler(409, #"{"error":{"code":"conflict","message":"Geändert.","details":{"current":\#(dokument),"conflict":{"fields":["title"]},"form":{"title":"Mein Titel"}}}}"#)
        #expect(f.code == .konflikt)
        #expect(f.meldung == "Geändert.")
        let aktuell = try #require(f.aktuellesDokument)
        #expect(aktuell.paperlessId == 1234)
        #expect(aktuell.metadata.tagIds == [5])
        #expect(f.details?["form"]?["title"]?.alsText == "Mein Titel")
        #expect(f.details?["conflict"]?["fields"]?.alsListe == [.text("title")])
    }

    @Test("needs_confirmation: details.new_names nennt die neuen Namen")
    func bestaetigung() {
        let f = fehler(422, #"{"error":{"code":"needs_confirmation","message":"Neu.","details":{"new_names":["Neue GmbH","Steuer 2027"]}}}"#)
        #expect(f.code == .bestaetigungNoetig)
        #expect(f.neueNamen == ["Neue GmbH", "Steuer 2027"])
    }

    @Test("invalid: details.fields nennt die Meldung je Feld")
    func ungueltig() {
        let f = fehler(422, #"{"error":{"code":"invalid","message":"Ungültig.","details":{"fields":{"asn":"ASN 5 ist vergeben.","tags":"Ein Tag-Name darf kein Komma enthalten."}}}}"#)
        #expect(f.code == .ungueltig)
        #expect(f.feldFehler == ["asn": "ASN 5 ist vergeben.", "tags": "Ein Tag-Name darf kein Komma enthalten."])
    }

    @Test("Alle neuen Codes werden erkannt")
    func neueCodes() {
        let erwartet: [(String, FehlerCode)] = [
            ("feature_disabled", .featureDisabled), ("paperless_unavailable", .paperlessUnavailable),
            ("paperless_forbidden", .paperlessVerweigert), ("conflict", .konflikt), ("needs_confirmation", .bestaetigungNoetig),
            ("invalid", .ungueltig), ("invalid_recipient", .ungueltigerEmpfaenger), ("match_not_open", .belegNichtOffen),
            ("original_missing", .originalFehlt), ("unsupported_type", .typNichtUnterstuetzt), ("internal_error", .interneStoerung),
        ]
        for (roh, code) in erwartet {
            #expect(fehler(400, #"{"error":{"code":"\#(roh)","message":"M"}}"#).code == code, "Code \(roh)")
        }
    }

    @Test("Unbekannter Code und fehlendes details")
    func unbekanntUndOhneDetails() {
        let f = fehler(418, #"{"error":{"code":"teekanne","message":"Tee."}}"#)
        #expect(f == .server(status: 418, code: .unbekannt, meldung: "Tee.", details: nil))
        #expect(f.details == nil)
        #expect(f.neueNamen.isEmpty)
        #expect(f.feldFehler.isEmpty)
        #expect(f.aktuellesDokument == nil)
    }

    @Test("details, das kein Objekt ist, zählt als fehlend; Code und Meldung bleiben")
    func detailsKeinObjekt() {
        let f = fehler(422, #"{"error":{"code":"invalid","message":"M","details":["a"]}}"#)
        #expect(f == .server(status: 422, code: .ungueltig, meldung: "M", details: nil))
    }

    @Test("Ein Rumpf ohne Fehlerformat ergibt unbekannt ohne Meldung")
    func keinFormat() {
        #expect(fehler(502, "<html>Bad Gateway</html>") == .server(status: 502, code: .unbekannt, meldung: nil, details: nil))
    }

    @Test("Der Client wirft den Fehler mit details")
    func clientWirftDetails() async {
        let (client, _) = Hilfen.client { _ in
            .json(422, #"{"error":{"code":"needs_confirmation","message":"Neu.","details":{"new_names":["X"]}}}"#)
        }
        do {
            _ = try await client.dokumentSpeichern(
                paperlessId: 1,
                anfrage: MetadatenSpeichernAnfrage(modified: nil, orig: AlltagDekodierung.metadaten, changes: MetadatenAenderung(), confirmNew: false))
            Issue.record("Hätte werfen müssen")
        } catch {
            #expect((error as? APIFehler)?.neueNamen == ["X"])
        }
    }

    @Test("JSONWert: Rundlauf und Zugriffe")
    func jsonWert() throws {
        let wert = try JSONDecoder().decode(JSONWert.self, from: Data(#"{"a":[1,true,null,"x"],"b":{"c":2.5}}"#.utf8))
        #expect(wert["a"]?.alsListe == [.zahl(1), .bool(true), .null, .text("x")])
        #expect(wert["b"]?["c"]?.alsZahl == 2.5)
        #expect(wert["fehlt"] == nil)
        let zurueck = try JSONDecoder().decode(JSONWert.self, from: JSONEncoder().encode(wert))
        #expect(zurueck == wert)
    }

    @Test("JSONWert: 0 und 1 bleiben Zahlen; ein Konfliktstand mit page_count 1, asn 1 und paperless_id 1 wird gelesen")
    func zahlenSindKeineBools() throws {
        let wert = try JSONDecoder().decode(JSONWert.self, from: Data(#"{"n":[0,1,2],"b":[true,false]}"#.utf8))
        #expect(wert["n"]?.alsListe == [.zahl(0), .zahl(1), .zahl(2)])
        #expect(wert["b"]?.alsListe == [.bool(true), .bool(false)])

        let dokument = ArchivTestHilfen.dokument(id: 1, asn: 1).replacingOccurrences(of: #""page_count":2"#, with: #""page_count":1"#)
        let f = fehler(409, #"{"error":{"code":"conflict","message":"Geändert.","details":{"current":\#(dokument),"flag":true}}}"#)
        let aktuell = try #require(f.aktuellesDokument)
        #expect(aktuell.paperlessId == 1)
        #expect(aktuell.pageCount == 1)
        #expect(aktuell.archiveSerialNumber == 1)
        #expect(f.details?["flag"]?.alsBool == true)
        // Rundlauf des ganzen Objekts verändert keinen Typ.
        let details = JSONWert.objekt(try #require(f.details))
        #expect(try JSONDecoder().decode(JSONWert.self, from: JSONEncoder().encode(details)) == details)
    }
}
