#if DEBUG
import Foundation
import Synchronization

/// Zustand der Attrappe für Rechnungen und SevDesk (`/api/v1/invoices…`, `/sevdesk/…`) (Platzhalter der App-Grundlagen). Der Agent des Bereichs
/// legt hier seinen Bestand an (Mutex-geschützt, `@unchecked Sendable` wie `UITestDienst`).
final class UITestRechnungenStand: @unchecked Sendable {
    init() {}
}

extension UITestTransport {
    /// Feste Antworten für Rechnungen und SevDesk (`/api/v1/invoices…`, `/sevdesk/…`); `nil` für unbekannte Anfragen (dann antwortet die Attrappe
    /// 404 `not_found`). Hilfen: `antwort(_:_:_:)` und `fehler(_:_:_:_:)` der `UITestTransport`.
    func rechnungenAntwort(_ request: URLRequest) -> (Data, HTTPURLResponse)? {
        nil
    }
}
#endif
