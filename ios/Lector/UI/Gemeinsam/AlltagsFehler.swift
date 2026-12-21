import Foundation

/// Meldungstexte für Fehler der Alltagsbereiche (D3). `nil` heißt „nichts anzeigen“: Abbruch durch
/// die Person oder abgelaufene Sitzung, die die Wurzelansicht zur Anmeldung führt.
///
/// Feste Texte gibt es für fehlendes Netz und nicht erreichbares Paperless; sonst gilt die deutsche
/// Meldung des Dienstes, ersatzweise ein allgemeiner Text.
enum AlltagsFehler {
    static let keinNetz = "Keine Verbindung zum Lector-Dienst. Bitte prüfe das Netz und versuche es erneut."
    static let paperlessNichtErreichbar = "Paperless ist derzeit nicht erreichbar. Bitte versuche es später erneut."

    static func text(fuer fehler: any Error) -> String? {
        switch fehler {
        case is CancellationError: nil
        case APIFehler.nichtAngemeldet: nil
        case APIFehler.keinNetz: keinNetz
        case APIFehler.server(_, .paperlessUnavailable, _, _): paperlessNichtErreichbar
        default: HistorieFehler.text(fuer: fehler)
        }
    }
}
