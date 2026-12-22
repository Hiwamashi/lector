#if DEBUG
import Foundation

/// Die Bereiche der Funktionsauskunft in der Attrappe und die Weiche zu den Antworten je Bereich.
///
/// **So ergänzt ein Bereich feste Antworten:** In `UITestArchiv.swift`, `UITestRechnungen.swift`
/// bzw. `UITestEmpfaenger.swift` die Funktion `archivAntwort`/`rechnungenAntwort`/`empfaengerAntwort`
/// füllen (Pfad, Methode und Query der Anfrage auswerten, `nil` für unbekannte Pfade) und den Zustand
/// in der Klasse `UITest…Stand` halten. Die Weiche hier ruft sie nur auf, wenn der Bereich über
/// `-UITEST_BEREICHE` angeboten ist; sonst antwortet sie 404 `feature_disabled` wie der Dienst.
enum UITestBereich: String, CaseIterable, Sendable {
    case archiv = "archive"
    case rechnungen = "invoices"
    case empfaenger = "recipients"
    case vorschlaege = "recipient_suggestions"
    case sevdesk = "sevdesk"

    /// Die Schreibweisen des Startarguments (deutsch oder wie der Schlüssel der Funktionsauskunft).
    private init?(argument: String) {
        switch argument {
        case "archiv", "archive": self = .archiv
        case "rechnungen", "invoices": self = .rechnungen
        case "empfaenger", "recipients": self = .empfaenger
        case "vorschlaege", "recipient_suggestions": self = .vorschlaege
        case "sevdesk": self = .sevdesk
        default: return nil
        }
    }

    /// Schlüssel der Funktionsauskunft zu `-UITEST_BEREICHE`; `alle` ist jeder Bereich, Unbekanntes entfällt.
    static func schluessel(aus argument: String) -> Set<String> {
        var ergebnis = Set<String>()
        for teil in argument.split(separator: ",").map({ $0.trimmingCharacters(in: .whitespaces).lowercased() }) {
            if teil == "alle" {
                ergebnis.formUnion(allCases.map(\.rawValue))
            } else if let bereich = UITestBereich(argument: teil) {
                ergebnis.insert(bereich.rawValue)
            }
        }
        return ergebnis
    }

    /// Der Bereich, an dem ein Pfad hängt; `nil` für Pfade ohne Bereich (Vorgänge, Original, Funktionsauskunft).
    static func bereich(fuerPfad pfad: String) -> UITestBereich? {
        let teile = pfad.split(separator: "/").map(String.init)
        guard teile.count >= 3, teile[0] == "api", teile[1] == "v1" else { return nil }
        switch teile[2] {
        case "archive", "masterdata": return .archiv
        case "invoices": return .rechnungen
        case "recipients": return .empfaenger
        case "sevdesk": return .sevdesk
        case "paperless":
            // `/paperless/{id}/recipient/suggestion` und `/paperless/{id}/recipient` gehören zu den Empfängern.
            if teile.count >= 5, teile[4] == "recipient", teile[3].allSatisfy(\.isNumber) {
                return teile.count >= 6 && teile[5] == "suggestion" ? .vorschlaege : .empfaenger
            }
            return .archiv
        default: return nil
        }
    }
}

extension UITestDienst {
    /// Antwort von `GET /api/v1/features`.
    func funktionenAntwort() -> String {
        let eintraege = UITestBereich.allCases.map { "\"\($0.rawValue)\":\(bereiche.contains($0.rawValue))" }
        return "{" + eintraege.joined(separator: ",") + "}"
    }
}

extension UITestTransport {
    /// Weiche zu den Antworten der Bereiche: `nil`, wenn der Pfad keinem Bereich gehört oder keine Datei
    /// ihn beantwortet.
    func alltagAntwort(_ request: URLRequest) -> (Data, HTTPURLResponse)? {
        let pfad = request.url?.path ?? ""
        guard let bereich = UITestBereich.bereich(fuerPfad: pfad) else { return nil }
        guard dienst.bereiche.contains(bereich.rawValue) else {
            return fehler(404, "feature_disabled", "Diese Funktion ist nicht eingerichtet.", request)
        }
        switch bereich {
        case .archiv: return archivAntwort(request)
        case .rechnungen, .sevdesk: return rechnungenAntwort(request)
        case .empfaenger, .vorschlaege: return empfaengerAntwort(request)
        }
    }
}
#endif
