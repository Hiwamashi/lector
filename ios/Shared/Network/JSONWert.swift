import Foundation

/// Beliebiges JSON als Wert. Dient dem Feld `details` der Fehlerantwort (D2): Seine Form hängt vom
/// Fehlercode ab, deshalb bleibt es roh und wird erst beim Auswerten in einen Typ gelesen.
///
/// Gelesen wird mit einem Dekoder **ohne** Schlüsselumwandlung, die Schlüssel bleiben also
/// `snake_case` (`new_names`). `dekodieren(_:)` wandelt sie beim Lesen in einen DTO-Typ um.
enum JSONWert: Codable, Equatable, Sendable {
    case null
    case bool(Bool)
    case zahl(Double)
    case text(String)
    case liste([JSONWert])
    case objekt([String: JSONWert])

    init(from decoder: any Decoder) throws {
        let behaelter = try decoder.singleValueContainer()
        if behaelter.decodeNil() {
            self = .null
        } else if let wert = try? behaelter.decode(Double.self) {
            // Zahlen zuerst: `0` und `1` dürfen nie als Bool gelesen werden (`page_count`, `asn`, IDs).
            // Ein echtes `true`/`false` ist für Double ein Typfehler und fällt zu Bool durch.
            self = .zahl(wert)
        } else if let wert = try? behaelter.decode(Bool.self) {
            self = .bool(wert)
        } else if let wert = try? behaelter.decode(String.self) {
            self = .text(wert)
        } else if let wert = try? behaelter.decode([JSONWert].self) {
            self = .liste(wert)
        } else {
            self = .objekt(try behaelter.decode([String: JSONWert].self))
        }
    }

    func encode(to encoder: any Encoder) throws {
        var behaelter = encoder.singleValueContainer()
        switch self {
        case .null: try behaelter.encodeNil()
        case .bool(let wert): try behaelter.encode(wert)
        case .zahl(let wert): try behaelter.encode(wert)
        case .text(let wert): try behaelter.encode(wert)
        case .liste(let wert): try behaelter.encode(wert)
        case .objekt(let wert): try behaelter.encode(wert)
        }
    }

    /// Der Eintrag zu einem Schlüssel, wenn der Wert ein Objekt ist.
    subscript(schluessel: String) -> JSONWert? {
        if case .objekt(let objekt) = self { objekt[schluessel] } else { nil }
    }

    var alsText: String? { if case .text(let wert) = self { wert } else { nil } }
    var alsZahl: Double? { if case .zahl(let wert) = self { wert } else { nil } }
    var alsBool: Bool? { if case .bool(let wert) = self { wert } else { nil } }
    var alsListe: [JSONWert]? { if case .liste(let wert) = self { wert } else { nil } }
    var alsObjekt: [String: JSONWert]? { if case .objekt(let wert) = self { wert } else { nil } }

    /// Liest den Wert als DTO-Typ der Schnittstelle (mit der üblichen Schlüsselumwandlung).
    func dekodieren<T: Decodable>(_ typ: T.Type = T.self) throws -> T {
        try JSONKodierung.decoder().decode(typ, from: JSONEncoder().encode(self))
    }
}
