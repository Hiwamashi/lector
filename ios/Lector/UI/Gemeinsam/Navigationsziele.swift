import Foundation

/// Werte für `navigationDestination(for:)`: Bereiche öffnen Ziele anderer Bereiche im aktuellen
/// Stapel, ohne die Ansicht des Ziels zu kennen (`ios-alltag` D1). Ein `NavigationLink(value:)`
/// genügt; die Zielansicht registriert der Bereich, dem sie gehört.
///
/// - `DokumentZiel`: die Dokumentansicht (`DokumentAnsicht`); der Archiv-Reiter registriert sie.
/// - `RechnungsZiel`: das Rechnungsdetail; der Rechnungen-Reiter registriert sie.
struct DokumentZiel: Hashable, Sendable {
    let paperlessId: Int
}

struct RechnungsZiel: Hashable, Sendable {
    let id: Int
}
