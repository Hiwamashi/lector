import Foundation
import Testing
@testable import Lector

@MainActor
@Suite("EmpfängerModell: Laden, Blättern, Setzen, Vorschlag, Live")
struct EmpfaengerModellTests {
    nonisolated private static let alle = #"{"archive":true,"invoices":true,"recipients":true,"recipient_suggestions":true,"sevdesk":true}"#

    nonisolated private static func zeile(_ id: Int, aktuell: String? = nil, vorschlag: String? = nil) -> String {
        let aktuellText = aktuell.map { "\"\($0)\"" } ?? "null"
        return #"{"paperless_id":\#(id),"title":"Dokument \#(id)","correspondent":"Beispiel GmbH","document_date":"2026-11-30","current_recipient":\#(aktuellText),"suggestion":\#(vorschlag ?? "null")}"#
    }

    nonisolated private static func liste(_ zeilen: [String], seite: Int = 1, seiten: Int = 1, anzahl: Int? = nil,
                              optionen: [String] = ["Max Mustermann", "Erika Muster"], feld: Bool = true) -> AttrappenAntwort {
        let opt = optionen.map { "\"\($0)\"" }.joined(separator: ",")
        return .json(#"{"rows":[\#(zeilen.joined(separator: ","))],"options":[\#(opt)],"field_present":\#(feld),"count":\#(anzahl ?? zeilen.count),"page":\#(seite),"total_pages":\#(seiten)}"#)
    }

    private func aufbau(
        drossel: Duration = .seconds(2), funktionen: String = alle, _ antworter: @escaping TransportAttrappe.Antworter
    ) async -> (EmpfaengerModell, TransportAttrappe, LiveZentrale, BereichsModell) {
        let (client, transport) = Hilfen.client { anfrage in
            if anfrage.url?.path == "/api/v1/features" { return .json(funktionen) }
            return try await antworter(anfrage)
        }
        let strom = EreignisStrom(client: client, quelle: StromQuelleAttrappe([]), pause: PausenProtokoll().pause)
        let zentrale = LiveZentrale(strom: strom)
        let bereiche = BereichsModell(client: client)
        await bereiche.neuLaden()
        return (EmpfaengerModell(client: client, bereiche: bereiche, live: zentrale, drossel: drossel), transport, zentrale, bereiche)
    }

    nonisolated private static func query(_ anfrage: URLRequest) -> [String: String] {
        Dictionary(uniqueKeysWithValues: (URLComponents(url: anfrage.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []).map { ($0.name, $0.value ?? "") })
    }

    nonisolated private static func rumpf(_ anfrage: URLRequest) -> [String: Any] {
        (anfrage.httpBody.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]) ?? [:]
    }

    @Test("Laden: Zeilen, Optionen, Anzahl und Abfrage ohne Filter")
    func laden() async throws {
        let (m, transport, _, _) = await aufbau { _ in Self.liste([Self.zeile(1), Self.zeile(2, aktuell: "Erika Muster")], anzahl: 2) }
        await m.laden()
        #expect(m.zeilen.map(\.paperlessId) == [1, 2])
        #expect(m.optionen == ["Max Mustermann", "Erika Muster"])
        #expect(m.anzahl == 2)
        #expect(m.ladezustand == .bereit)
        #expect(!m.weitereVerfuegbar)
        let frage = try #require(await transport.anfragen(pfad: "/api/v1/recipients").first)
        #expect(Self.query(frage) == ["missing": "false", "page": "1"])
    }

    @Test("Suche und „ohne Empfänger“ gehen als q und missing=true; Zurücksetzen räumt beides")
    func filter() async throws {
        let (m, transport, _, _) = await aufbau { _ in Self.liste([]) }
        await m.sucheSetzen("  Strom ")
        await m.nurOhneSetzen(true)
        let letzte = try #require(await transport.anfragen(pfad: "/api/v1/recipients").last)
        #expect(Self.query(letzte) == ["q": "Strom", "missing": "true", "page": "1"])
        #expect(m.filterAktiv)
        await m.filterZuruecksetzen()
        let danach = try #require(await transport.anfragen(pfad: "/api/v1/recipients").last)
        #expect(Self.query(danach) == ["missing": "false", "page": "1"])
        #expect(!m.filterAktiv)
    }

    @Test("Blättern hängt Seite 2 an, doppelte Zeilen bleiben draußen")
    func blaettern() async throws {
        let (m, transport, _, _) = await aufbau { anfrage in
            Self.query(anfrage)["page"] == "2"
                ? Self.liste([Self.zeile(2), Self.zeile(3)], seite: 2, seiten: 2, anzahl: 3)
                : Self.liste([Self.zeile(1), Self.zeile(2)], seite: 1, seiten: 2, anzahl: 3)
        }
        await m.laden()
        #expect(m.weitereVerfuegbar)
        await m.weitereLaden()
        #expect(m.zeilen.map(\.paperlessId) == [1, 2, 3])
        #expect(!m.weitereVerfuegbar)
        #expect(await transport.anfragen(pfad: "/api/v1/recipients").count == 2)
        await m.weitereLaden()
        #expect(await transport.anfragen(pfad: "/api/v1/recipients").count == 2, "Am Ende wird nichts nachgeladen")
    }

    @Test("Fehler beim Laden: fester Text für Paperless, Meldung des Dienstes sonst; feature_disabled stößt die Auskunft an")
    func fehler() async {
        let (m, transport, _, _) = await aufbau { _ in .fehler(502, "paperless_unavailable", "x") }
        await m.laden()
        #expect(m.ladezustand == .fehler(AlltagsFehler.paperlessNichtErreichbar))

        let (m2, transport2, _, _) = await aufbau { _ in .fehler(404, "feature_disabled", "Diese Funktion ist nicht eingerichtet.") }
        let vorher = await transport2.anzahl(pfad: "/api/v1/features")
        await m2.laden()
        #expect(m2.ladezustand == .fehler("Diese Funktion ist nicht eingerichtet."))
        #expect(await transport2.anzahl(pfad: "/api/v1/features") == vorher + 1)
        _ = transport
    }

    @Test("Hinweis ohne Empfängerfeld: field_present false")
    func ohneFeld() async {
        let (m, _, _, _) = await aufbau { _ in Self.liste([Self.zeile(1)], optionen: [], feld: false) }
        await m.laden()
        #expect(!m.feldVorhanden)
        #expect(m.optionen.isEmpty)
    }

    @Test("Setzen sendet PUT mit der Bezeichnung und zeigt sie als aktuellen Empfänger")
    func setzen() async throws {
        let (m, transport, _, _) = await aufbau { anfrage in
            anfrage.httpMethod == "PUT" ? .json(#"{"paperless_id":1,"recipient":"Max Mustermann"}"#) : Self.liste([Self.zeile(1)])
        }
        await m.laden()
        await m.setzen(1, empfaenger: "Max Mustermann")
        let put = try #require(await transport.anfragen.first { $0.httpMethod == "PUT" })
        #expect(put.url?.path == "/api/v1/paperless/1/recipient")
        #expect(Self.rumpf(put)["recipient"] as? String == "Max Mustermann")
        #expect(m.zeilen.first?.currentRecipient == "Max Mustermann")
        #expect(m.zeilenFehler[1] == nil)
        #expect(m.beschaeftigt.isEmpty)
    }

    @Test("Entfernen sendet recipient: null")
    func entfernen() async throws {
        let (m, transport, _, _) = await aufbau { anfrage in
            anfrage.httpMethod == "PUT" ? .json(#"{"paperless_id":1,"recipient":null}"#) : Self.liste([Self.zeile(1, aktuell: "Max Mustermann")])
        }
        await m.laden()
        await m.setzen(1, empfaenger: nil)
        let put = try #require(await transport.anfragen.first { $0.httpMethod == "PUT" })
        #expect(String(decoding: put.httpBody ?? Data(), as: UTF8.self).contains(#""recipient":null"#))
        #expect(m.zeilen.first?.currentRecipient == nil)
    }

    @Test("invalid_recipient: Meldung an der Zeile, Empfänger bleibt, Liste lädt still neu")
    func ungueltigerEmpfaenger() async {
        let (m, transport, _, _) = await aufbau { anfrage in
            anfrage.httpMethod == "PUT"
                ? .fehler(422, "invalid_recipient", "Dieser Empfänger ist in Paperless nicht als Auswahl vorhanden.")
                : Self.liste([Self.zeile(1, aktuell: "Erika Muster")])
        }
        await m.laden()
        await m.setzen(1, empfaenger: "Unbekannt")
        #expect(m.zeilenFehler[1] == "Dieser Empfänger ist in Paperless nicht als Auswahl vorhanden.")
        #expect(m.zeilen.first?.currentRecipient == "Erika Muster")
        #expect(await transport.anzahl(pfad: "/api/v1/recipients") == 2)
    }

    @Test("Vorschlag anfordern: Ergebnis erscheint an der Zeile; Übernehmen setzt den Empfänger")
    func vorschlagUebernehmen() async throws {
        let (m, transport, _, _) = await aufbau { anfrage in
            switch (anfrage.httpMethod, anfrage.url?.path) {
            case ("POST", "/api/v1/paperless/1/recipient/suggestion"?):
                return .json(#"{"suggestion":{"label":"Max Mustermann","confidence":0.92,"reasoning":"Adressfeld","it_probability":null}}"#)
            case ("PUT", _):
                return .json(#"{"paperless_id":1,"recipient":"Max Mustermann"}"#)
            default:
                return Self.liste([Self.zeile(1)])
            }
        }
        #expect(m.vorschlaegeMoeglich)
        await m.laden()
        await m.vorschlagAnfordern(1)
        let zeile = try #require(m.zeilen.first)
        let vorschlag = try #require(m.vorschlag(fuer: zeile))
        #expect(vorschlag.label == "Max Mustermann")
        #expect(vorschlag.confidence == 0.92)
        #expect(vorschlag.reasoning == "Adressfeld")
        await m.vorschlagUebernehmen(1)
        let put = try #require(await transport.anfragen.first { $0.httpMethod == "PUT" })
        #expect(Self.rumpf(put)["recipient"] as? String == "Max Mustermann")
        #expect(m.zeilen.first?.currentRecipient == "Max Mustermann")
    }

    @Test("Vorschlag ohne Ergebnis: Hinweis an der Zeile; zwischengespeicherter Vorschlag kommt aus der Liste")
    func vorschlagLeer() async {
        let (m, _, _, _) = await aufbau { anfrage in
            anfrage.httpMethod == "POST"
                ? .json(#"{"suggestion":null}"#)
                : Self.liste([Self.zeile(1, vorschlag: #"{"label":"Erika Muster","confidence":0.5,"reasoning":null,"status":"suggested"}"#)])
        }
        await m.laden()
        #expect(m.vorschlag(fuer: m.zeilen[0])?.label == "Erika Muster")
        await m.vorschlagAnfordern(1)
        #expect(m.zeilenHinweis[1] == "Für dieses Dokument gibt es keinen Vorschlag.")
    }

    @Test("Ohne recipient_suggestions kein Vorschlag")
    func ohneVorschlaege() async {
        let (m, _, _, _) = await aufbau(
            funktionen: #"{"archive":true,"invoices":false,"recipients":true,"recipient_suggestions":false,"sevdesk":false}"#
        ) { _ in Self.liste([]) }
        #expect(!m.vorschlaegeMoeglich)
    }

    @Test("Veraltete Antwort: die Antwort der älteren Suche überschreibt die neuere nicht")
    func veraltet() async {
        let (m, _, _, _) = await aufbau { anfrage in
            if Self.query(anfrage)["q"] == "alt" {
                try await Task.sleep(for: .milliseconds(300))
                return Self.liste([Self.zeile(1)])
            }
            return Self.liste([Self.zeile(2)])
        }
        async let erste: Void = m.sucheSetzen("alt")
        try? await Task.sleep(for: .milliseconds(50))
        await m.sucheSetzen("neu")
        await erste
        #expect(m.zeilen.map(\.paperlessId) == [2])
        #expect(m.abfrage.suche == "neu")
    }

    @Test("Live: rec: lädt still neu, gedrosselt; ein Neuladen am Ende des Fensters")
    func live() async {
        let (m, transport, zentrale, _) = await aufbau(drossel: .milliseconds(400)) { _ in Self.liste([Self.zeile(1)]) }
        let aufgabe = Task { await m.betreiben() }
        defer { aufgabe.cancel() }
        #expect(await Hilfen.warten { m.ladezustand == .bereit })
        let anfang = await transport.anzahl(pfad: "/api/v1/recipients")
        #expect(anfang == 1)
        zentrale.verteilen(.empfaenger(1))
        #expect(await Hilfen.warten { await transport.anzahl(pfad: "/api/v1/recipients") == 2 })
        zentrale.verteilen(.empfaenger(1))
        zentrale.verteilen(.empfaenger(2))
        try? await Task.sleep(for: .milliseconds(100))
        #expect(await transport.anzahl(pfad: "/api/v1/recipients") == 2, "Im Fenster wird noch nicht geladen")
        #expect(await Hilfen.warten { await transport.anzahl(pfad: "/api/v1/recipients") == 3 })
        try? await Task.sleep(for: .milliseconds(600))
        #expect(await transport.anzahl(pfad: "/api/v1/recipients") == 3, "Zwei Meldungen im Fenster ergeben ein Neuladen")
        // Andere Meldungen lösen nichts aus.
        zentrale.verteilen(.dokument(1))
        try? await Task.sleep(for: .milliseconds(100))
        #expect(await transport.anzahl(pfad: "/api/v1/recipients") == 3)
    }

    @Test("Lokale Meldung .geloescht entfernt die Zeile und zählt die Anzahl herunter")
    func geloeschtEntfernt() async {
        let (m, _, zentrale, _) = await aufbau { _ in Self.liste([Self.zeile(1), Self.zeile(2)], anzahl: 2) }
        let aufgabe = Task { await m.betreiben() }
        #expect(await Hilfen.warten { m.ladezustand == .bereit && zentrale.abonnentenAnzahl == 1 })
        zentrale.verteilen(.geloescht(99))
        zentrale.verteilen(.geloescht(1))
        #expect(await Hilfen.warten { m.zeilen.map(\.paperlessId) == [2] })
        #expect(m.anzahl == 1)
        aufgabe.cancel()
    }
}
