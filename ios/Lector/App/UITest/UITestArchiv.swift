#if DEBUG
import Foundation
import Synchronization

/// Zustand der Attrappe für Archiv, Stammdaten und Dokumentansicht (`/api/v1/archive`, `/masterdata`, `/paperless/…`) (Platzhalter der App-Grundlagen). Der Agent des Bereichs
/// legt hier seinen Bestand an (Mutex-geschützt, `@unchecked Sendable` wie `UITestDienst`).
final class UITestArchivStand: @unchecked Sendable {
    init() {}
}

extension UITestTransport {
    /// Feste Antworten für Archiv, Stammdaten und Dokumentansicht (`/api/v1/archive`, `/masterdata`, `/paperless/…`); `nil` für unbekannte Anfragen (dann antwortet die Attrappe
    /// 404 `not_found`). Hilfen: `antwort(_:_:_:)` und `fehler(_:_:_:_:)` der `UITestTransport`.
    func archivAntwort(_ request: URLRequest) -> (Data, HTTPURLResponse)? {
        nil
    }
}
#endif
