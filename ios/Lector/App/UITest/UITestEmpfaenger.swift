#if DEBUG
import Foundation
import Synchronization

/// Zustand der Attrappe für Empfänger (`/api/v1/recipients`, `/paperless/{id}/recipient…`) (Platzhalter der App-Grundlagen). Der Agent des Bereichs
/// legt hier seinen Bestand an (Mutex-geschützt, `@unchecked Sendable` wie `UITestDienst`).
final class UITestEmpfaengerStand: @unchecked Sendable {
    init() {}
}

extension UITestTransport {
    /// Feste Antworten für Empfänger (`/api/v1/recipients`, `/paperless/{id}/recipient…`); `nil` für unbekannte Anfragen (dann antwortet die Attrappe
    /// 404 `not_found`). Hilfen: `antwort(_:_:_:)` und `fehler(_:_:_:_:)` der `UITestTransport`.
    func empfaengerAntwort(_ request: URLRequest) -> (Data, HTTPURLResponse)? {
        nil
    }
}
#endif
