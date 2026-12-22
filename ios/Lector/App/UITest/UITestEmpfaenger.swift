#if DEBUG
import Foundation
import Synchronization

/// Zustand der Attrappe für Empfänger (`/api/v1/recipients`, `/paperless/{id}/recipient…`).
/// Mutex-geschützt, `@unchecked Sendable` wie `UITestDienst`.
///
/// Bestand: 1301 ohne Empfänger, 1302 mit Empfänger „Erika Muster“, 1303 ohne Empfänger mit
/// zwischengespeichertem Vorschlag „Max Mustermann“ (88 %). Der angeforderte Vorschlag (POST) wird
/// nur gespeichert, nicht angewendet. Optionen: „Max Mustermann“ und „Erika Muster“.
final class UITestEmpfaengerStand: @unchecked Sendable {
    struct Zeile {
        var id: Int
        var titel: String
        var korrespondent: String
        var datum: String
        var aktuell: String?
        var vorschlag: (label: String, sicherheit: Double, begruendung: String)?
    }

    static let optionen = ["Max Mustermann", "Erika Muster"]
    private static let seitengroesse = 50

    private let zeilen = Mutex<[Zeile]>([
        Zeile(id: 1303, titel: "Kontoauszug Dezember", korrespondent: "Sparkasse", datum: "2026-12-02", aktuell: nil,
              vorschlag: ("Max Mustermann", 0.88, "Name im Anschriftenfeld")),
        Zeile(id: 1302, titel: "Versicherungsschein", korrespondent: "Allianz", datum: "2026-11-20", aktuell: "Erika Muster"),
        Zeile(id: 1301, titel: "Stromrechnung November", korrespondent: "Stadtwerke", datum: "2026-11-05", aktuell: nil),
    ])

    init() {}

    private static func text(_ wert: String?) -> String {
        guard let wert else { return "null" }
        let daten = (try? JSONSerialization.data(withJSONObject: [wert], options: [])) ?? Data()
        let json = String(decoding: daten, as: UTF8.self)
        return String(json.dropFirst().dropLast())
    }

    /// `GET /api/v1/recipients?q=&missing=&page=`
    func liste(query: String) -> String {
        let parameter = Dictionary(
            URLComponents(string: "?" + query)?.queryItems?.map { ($0.name, $0.value ?? "") } ?? [],
            uniquingKeysWith: { _, neu in neu })
        let suche = parameter["q"].flatMap { $0.isEmpty ? nil : $0 }
        let nurOhne = parameter["missing"] == "true"
        let seite = max(1, Int(parameter["page"] ?? "") ?? 1)
        let treffer = zeilen.withLock { alle in
            alle.filter { zeile in
                if nurOhne, zeile.aktuell != nil { return false }
                if let suche, !(zeile.titel + " " + zeile.korrespondent).localizedCaseInsensitiveContains(suche) { return false }
                return true
            }
        }
        let seiten = max(1, (treffer.count + Self.seitengroesse - 1) / Self.seitengroesse)
        let ausschnitt = Array(treffer.dropFirst((seite - 1) * Self.seitengroesse).prefix(Self.seitengroesse))
        let zeilenJSON = ausschnitt.map { zeile in
            let vorschlag = zeile.vorschlag.map {
                #"{"label":\#(Self.text($0.label)),"confidence":\#($0.sicherheit),"reasoning":\#(Self.text($0.begruendung)),"status":"suggested"}"#
            } ?? "null"
            return #"{"paperless_id":\#(zeile.id),"title":\#(Self.text(zeile.titel)),"correspondent":\#(Self.text(zeile.korrespondent)),"document_date":\#(Self.text(zeile.datum)),"current_recipient":\#(Self.text(zeile.aktuell)),"suggestion":\#(vorschlag)}"#
        }
        let optionen = Self.optionen.map { Self.text($0) }.joined(separator: ",")
        return #"{"rows":[\#(zeilenJSON.joined(separator: ","))],"options":[\#(optionen)],"field_present":true,"count":\#(treffer.count),"page":\#(seite),"total_pages":\#(seiten)}"#
    }

    enum Setzen { case ok(String?), ungueltig, nichtGefunden }

    /// `PUT /api/v1/paperless/{id}/recipient`; `nil` oder leer entfernt.
    func setzen(_ id: Int, _ empfaenger: String?) -> Setzen {
        let wert = empfaenger.flatMap { $0.isEmpty ? nil : $0 }
        if let wert, !Self.optionen.contains(wert) { return .ungueltig }
        return zeilen.withLock { alle in
            guard let index = alle.firstIndex(where: { $0.id == id }) else { return .nichtGefunden }
            alle[index].aktuell = wert
            return .ok(wert)
        }
    }

    /// `POST /api/v1/paperless/{id}/recipient/suggestion`: speichert und liefert den Vorschlag.
    func vorschlag(_ id: Int) -> String? {
        zeilen.withLock { alle in
            guard let index = alle.firstIndex(where: { $0.id == id }) else { return nil }
            let neu = (label: "Max Mustermann", sicherheit: 0.62, begruendung: "Name im Adressfeld")
            alle[index].vorschlag = neu
            return #"{"suggestion":{"label":\#(Self.text(neu.label)),"confidence":\#(neu.sicherheit),"reasoning":\#(Self.text(neu.begruendung)),"it_probability":null}}"#
        }
    }
}

extension UITestTransport {
    /// Feste Antworten für Empfänger (`/api/v1/recipients`, `/paperless/{id}/recipient…`); `nil` für
    /// unbekannte Anfragen (dann antwortet die Attrappe 404 `not_found`).
    func empfaengerAntwort(_ request: URLRequest) -> (Data, HTTPURLResponse)? {
        let teile = (request.url?.path ?? "").split(separator: "/").map(String.init)
        let methode = request.httpMethod ?? "GET"
        let stand = dienst.empfaenger
        switch (methode, teile.count) {
        case ("GET", 3) where teile[2] == "recipients":
            return antwort(200, stand.liste(query: request.url?.query ?? ""), request)
        case ("PUT", 5) where teile[2] == "paperless" && teile[4] == "recipient":
            guard let id = Int(teile[3]) else { return nil }
            let rumpf = request.httpBody.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            switch stand.setzen(id, rumpf?["recipient"] as? String) {
            case .ok(let wert):
                let text = wert.map { "\"\($0)\"" } ?? "null"
                return antwort(200, #"{"paperless_id":\#(id),"recipient":\#(text)}"#, request)
            case .ungueltig:
                return fehler(422, "invalid_recipient", "Dieser Empfänger ist in Paperless nicht als Auswahl vorhanden.", request)
            case .nichtGefunden:
                return fehler(404, "not_found", "Dokument nicht gefunden.", request)
            }
        case ("POST", 6) where teile[2] == "paperless" && teile[4] == "recipient" && teile[5] == "suggestion":
            guard let id = Int(teile[3]) else { return nil }
            guard let text = stand.vorschlag(id) else { return fehler(404, "not_found", "Dokument nicht gefunden.", request) }
            return antwort(200, text, request)
        default:
            return nil
        }
    }
}
#endif
