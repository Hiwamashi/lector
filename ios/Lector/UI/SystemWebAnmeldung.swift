import AuthenticationServices
import UIKit

/// Das echte Anmeldefenster: `ASWebAuthenticationSession` mit der Safari-Sitzung des Geräts
/// (`prefersEphemeralWebBrowserSession = false`), damit eine bestehende Plattform-Sitzung
/// wiederverwendet wird. Gehört ins App-Target; die Share Extension meldet nie an.
@MainActor
final class SystemWebAnmeldung: NSObject, WebAnmeldung, ASWebAuthenticationPresentationContextProviding {
    private var sitzung: ASWebAuthenticationSession?

    func anmelden(startURL: URL, callbackScheme: String) async throws -> URL {
        defer { sitzung = nil }
        return try await withCheckedThrowingContinuation { fortsetzung in
            let neu = ASWebAuthenticationSession(url: startURL, callbackURLScheme: callbackScheme) { url, fehler in
                if let url {
                    fortsetzung.resume(returning: url)
                } else if (fehler as? ASWebAuthenticationSessionError)?.code == .canceledLogin {
                    fortsetzung.resume(throwing: WebAnmeldungFehler.abgebrochen)
                } else {
                    fortsetzung.resume(throwing: fehler ?? WebAnmeldungFehler.nichtGestartet)
                }
            }
            neu.presentationContextProvider = self
            neu.prefersEphemeralWebBrowserSession = false
            sitzung = neu
            if !neu.start() { fortsetzung.resume(throwing: WebAnmeldungFehler.nichtGestartet) }
        }
    }

    nonisolated func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        MainActor.assumeIsolated {
            let szenen = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
            let szene = szenen.first(where: { $0.activationState == .foregroundActive }) ?? szenen.first
            let fenster = szene?.windows.first(where: \.isKeyWindow) ?? szene?.windows.first
            if let fenster { return fenster }
            // Eine im Vordergrund laufende App hat immer eine Szene; `init()` des Fensters ist seit iOS 26 veraltet.
            guard let szene else { preconditionFailure("Keine Fensterszene für das Anmeldefenster") }
            return ASPresentationAnchor(windowScene: szene)
        }
    }
}
