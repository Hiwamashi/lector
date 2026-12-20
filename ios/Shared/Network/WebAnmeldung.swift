import CryptoKit
import Foundation
import Security

/// Das Anmeldefenster des Systems (`ASWebAuthenticationSession`) hinter einem Protokoll, damit
/// `AuthSession` ohne Fenster testbar bleibt. Die echte Umsetzung liegt im App-Target
/// (`SystemWebAnmeldung`), Tests und UI-Tests nutzen Attrappen.
protocol WebAnmeldung: Sendable {
    /// Öffnet `startURL` und liefert die Rückkehradresse mit dem Schema `callbackScheme`.
    /// Wirft `WebAnmeldungFehler.abgebrochen`, wenn die Person das Fenster schließt.
    func anmelden(startURL: URL, callbackScheme: String) async throws -> URL
}

enum WebAnmeldungFehler: Error, Equatable {
    /// Die Person hat das Anmeldefenster geschlossen (`canceledLogin`): kein Fehler, keine Meldung.
    case abgebrochen
    /// Das System hat das Anmeldefenster nicht geöffnet.
    case nichtGestartet
}

/// PKCE-Paar der App↔Lector-Bindung (design.md D4): `challenge = base64url(SHA256(verifier))`, ohne Padding.
struct PKCEPaar: Equatable, Sendable {
    let verifier: String
    let challenge: String

    init(verifier: String) {
        self.verifier = verifier
        self.challenge = Self.base64url(Data(SHA256.hash(data: Data(verifier.utf8))))
    }

    /// 32 Zufallsbytes ergeben einen Verifier mit 43 Zeichen (zulässig sind 43 bis 128).
    static func zufaellig() -> PKCEPaar {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        precondition(status == errSecSuccess, "Zufallszahlen nicht verfügbar")
        return PKCEPaar(verifier: base64url(Data(bytes)))
    }

    static func base64url(_ daten: Data) -> String {
        daten.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}
