import Foundation
import Testing
@testable import Lector

@Suite("AuthSession: Anmelden, Abmelden")
struct AuthSessionTests {
    private func sitzung(
        schluessel: String? = nil, transport: any Transport
    ) -> (AuthSession, SpeicherTokenStore, ServerKonfiguration) {
        let store = SpeicherTokenStore(schluessel)
        let konfiguration = testKonfiguration()
        return (AuthSession(konfiguration: konfiguration, transport: transport, tokenStore: store), store, konfiguration)
    }

    @Test("Anfangszustand folgt dem Schlüssel")
    func anfangszustand() async {
        #expect(AuthSession.anfangszustand(tokenStore: SpeicherTokenStore("k")) == .angemeldet)
        #expect(AuthSession.anfangszustand(tokenStore: SpeicherTokenStore()) == .anmeldungNoetig)
    }

    @Test("Erfolgreiche Anmeldung speichert den Schlüssel und meldet „angemeldet“")
    func erfolg() async throws {
        let transport = TransportAttrappe { _ in .json(#"{"token":"neu","username":"anna"}"#) }
        let (s, store, _) = sitzung(transport: transport)
        try await s.anmelden(nutzername: "anna", passwort: "geheim", code: "123456")
        #expect(store.lesen() == "neu")
        #expect(await s.zustand == .angemeldet)
        let anfrage = try #require(await transport.anfragen(pfad: "/api/v1/login").first)
        #expect(anfrage.httpMethod == "POST")
        #expect(anfrage.value(forHTTPHeaderField: "Content-Type") == "application/json")
        #expect(anfrage.jsonRumpf?["username"] as? String == "anna")
        #expect(anfrage.jsonRumpf?["code"] as? String == "123456")
        #expect(anfrage.value(forHTTPHeaderField: "Authorization") == nil)
    }

    @Test("Leerer MFA-Code geht als null hinaus")
    func leererCode() async throws {
        let transport = TransportAttrappe { _ in .json(#"{"token":"neu","username":"anna"}"#) }
        let (s, _, _) = sitzung(transport: transport)
        try await s.anmelden(nutzername: "anna", passwort: "geheim", code: "  ")
        #expect(await transport.anfragen.first?.jsonRumpf?["code"] is NSNull)
    }

    @Test("Die vier Ablehnungsgründe sind unterscheidbar und lassen keinen Schlüssel zurück")
    func ablehnungen() async {
        let tabelle: [(AttrappenAntwort, AnmeldeFehler)] = [
            (.fehler(401, "invalid_credentials"), .ungueltigeAnmeldedaten),
            (.fehler(401, "mfa_required"), .mfaErforderlich),
            (.fehler(503, "paperless_unavailable"), .paperlessNichtErreichbar),
            (.fehler(429, "throttled"), .gebremst),
            (.fehler(415, "invalid_request"), .unerwartet(status: 415)),
            (.json(500, "<html>"), .unerwartet(status: 500)),
        ]
        for (antwort, erwartet) in tabelle {
            let transport = TransportAttrappe { _ in antwort }
            let (s, store, _) = sitzung(transport: transport)
            await #expect(throws: erwartet) { try await s.anmelden(nutzername: "a", passwort: "b", code: nil) }
            #expect(store.lesen() == nil)
            #expect(await s.zustand == .anmeldungNoetig)
        }
    }

    @Test("Anmelden ohne Netz meldet keinNetz")
    func ohneNetz() async {
        let (s, _, _) = sitzung(transport: TransportOhneNetz())
        await #expect(throws: AnmeldeFehler.keinNetz) { try await s.anmelden(nutzername: "a", passwort: "b", code: nil) }
    }

    @Test("Abmelden meldet beim Dienst ab, mit Schlüssel, und löscht ihn")
    func abmelden() async throws {
        let transport = TransportAttrappe { _ in .leer(204) }
        let (s, store, _) = sitzung(schluessel: "k1", transport: transport)
        await s.abmelden()
        let anfrage = try #require(await transport.anfragen(pfad: "/api/v1/logout").first)
        #expect(anfrage.bearer == "k1")
        #expect(store.lesen() == nil)
        #expect(await s.zustand == .anmeldungNoetig)
    }

    @Test("Abmelden ohne Netz entfernt den Schlüssel trotzdem")
    func abmeldenOhneNetz() async {
        let (s, store, _) = sitzung(schluessel: "k1", transport: TransportOhneNetz())
        await s.abmelden()
        #expect(store.lesen() == nil)
        #expect(await s.zustand == .anmeldungNoetig)
    }

    @Test("Abmelden bei einem Serverfehler entfernt den Schlüssel ebenso")
    func abmeldenServerfehler() async {
        let (s, store, _) = sitzung(schluessel: "k1", transport: TransportAttrappe { _ in .fehler(500, "x") })
        await s.abmelden()
        #expect(store.lesen() == nil)
    }

    @Test("Die Zustandsfolge liefert den aktuellen Zustand und jede Änderung")
    func zustandsfolge() async {
        let (s, _, _) = sitzung(schluessel: "k1", transport: TransportOhneNetz())
        var folge = await s.zustandsfolge().makeAsyncIterator()
        #expect(await folge.next() == .angemeldet)
        await s.abmelden()
        #expect(await folge.next() == .anmeldungNoetig)
    }

    // MARK: Anmeldung über die Plattform

    /// Anmeldefenster der Attrappe: merkt sich die Start-Adresse und liefert die vorgegebene Rückkehr.
    private actor WebAttrappe: WebAnmeldung {
        private(set) var starts: [(url: URL, schema: String)] = []
        private let ergebnis: @Sendable () throws -> URL
        init(_ ergebnis: @escaping @Sendable () throws -> URL) { self.ergebnis = ergebnis }
        func anmelden(startURL: URL, callbackScheme: String) async throws -> URL {
            starts.append((startURL, callbackScheme))
            return try ergebnis()
        }
    }

    private static let paar = PKCEPaar(verifier: "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")

    @Test("PKCE: Challenge ist base64url(SHA256(Verifier)) ohne Padding (RFC 7636, Anhang B)")
    func pkce() {
        #expect(Self.paar.challenge == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")
        let zufall = PKCEPaar.zufaellig()
        #expect(zufall.verifier.count == 43)
        #expect(!zufall.challenge.contains("=") && !zufall.verifier.contains("="))
        #expect(zufall != PKCEPaar.zufaellig())
    }

    @Test("Plattform: Start-Adresse mit Challenge, Einlösen mit Code und Verifier, Schlüssel gespeichert")
    func plattformErfolg() async throws {
        let transport = TransportAttrappe { _ in .json(#"{"token":"plattform-schluessel","username":"anna"}"#) }
        let web = WebAttrappe { URL(string: "me.krinke.lector://anmeldung?code=einmal123")! }
        let (s, store, _) = sitzung(transport: transport)
        let ergebnis = try await s.anmeldenUeberPlattform(web: web, paar: Self.paar)
        #expect(ergebnis == .angemeldet)
        let start = try #require(await web.starts.first)
        #expect(start.schema == "me.krinke.lector")
        #expect(start.url.path == "/api/v1/login/start")
        #expect(start.url.absoluteString.hasSuffix("?challenge=" + Self.paar.challenge))
        let einloesen = try #require(await transport.anfragen(pfad: "/api/v1/login/exchange").first)
        #expect(einloesen.httpMethod == "POST")
        #expect(einloesen.jsonRumpf?["code"] as? String == "einmal123")
        #expect(einloesen.jsonRumpf?["verifier"] as? String == Self.paar.verifier)
        #expect(einloesen.value(forHTTPHeaderField: "Authorization") == nil)
        #expect(store.lesen() == "plattform-schluessel")
        #expect(await s.zustand == .angemeldet)
    }

    @Test("Plattform: Abbruch durch die Person ist kein Fehler und sendet nichts")
    func plattformAbbruch() async throws {
        let transport = TransportAttrappe { _ in .leer(500) }
        let web = WebAttrappe { throw WebAnmeldungFehler.abgebrochen }
        let (s, store, _) = sitzung(transport: transport)
        let ergebnis = try await s.anmeldenUeberPlattform(web: web, paar: Self.paar)
        #expect(ergebnis == .abgebrochen)
        #expect(store.lesen() == nil)
        #expect(await s.zustand == .anmeldungNoetig)
        #expect(await transport.anfragen.isEmpty)
    }

    @Test("Plattform: abgelehnte Einlösung lässt keinen Schlüssel zurück")
    func plattformAbgelehnt() async {
        let transport = TransportAttrappe { _ in .fehler(401, "invalid_credentials") }
        let web = WebAttrappe { URL(string: "me.krinke.lector://anmeldung?code=alt")! }
        let (s, store, _) = sitzung(transport: transport)
        await #expect(throws: AnmeldeFehler.plattformAnmeldungFehlgeschlagen) {
            try await s.anmeldenUeberPlattform(web: web, paar: Self.paar)
        }
        #expect(store.lesen() == nil)
        #expect(await s.zustand == .anmeldungNoetig)
    }

    @Test("Plattform: Rückkehr ohne Code oder an ein fremdes Ziel wird nicht eingelöst")
    func plattformRueckkehrUngueltig() async {
        for rueckkehr in ["me.krinke.lector://anmeldung", "me.krinke.lector://anmeldung?code=", "me.krinke.lector://anders?code=x"] {
            let transport = TransportAttrappe { _ in .leer(500) }
            let web = WebAttrappe { URL(string: rueckkehr)! }
            let (s, _, _) = sitzung(transport: transport)
            await #expect(throws: AnmeldeFehler.plattformAnmeldungFehlgeschlagen) {
                try await s.anmeldenUeberPlattform(web: web, paar: Self.paar)
            }
            #expect(await transport.anfragen.isEmpty)
        }
    }

    @Test("Plattform: Fehler-Rückkehr je Grund, unbekannter Grund wie failed, nichts wird eingelöst")
    func plattformFehlerRueckkehr() async {
        let faelle: [(String, AnmeldeFehler)] = [
            ("platform_unavailable", .plattformNichtErreichbar),
            ("denied", .plattformAbgelehnt),
            ("throttled", .plattformGedrosselt),
            ("failed", .plattformAnmeldungFehlgeschlagen),
            ("etwas_neues", .plattformAnmeldungFehlgeschlagen),
        ]
        for (grund, erwartet) in faelle {
            let transport = TransportAttrappe { _ in .leer(500) }
            let web = WebAttrappe { URL(string: "me.krinke.lector://anmeldung?error=\(grund)")! }
            let (s, store, _) = sitzung(transport: transport)
            await #expect(throws: erwartet) {
                try await s.anmeldenUeberPlattform(web: web, paar: Self.paar)
            }
            #expect(store.lesen() == nil)
            #expect(await transport.anfragen.isEmpty)
        }
    }

    @Test("Plattform: falscher Modus (404) und kein Netz")
    func plattformSonstigeFehler() async {
        let web = WebAttrappe { URL(string: "me.krinke.lector://anmeldung?code=x")! }
        let (s404, _, _) = sitzung(transport: TransportAttrappe { _ in .fehler(404, "not_found") })
        await #expect(throws: AnmeldeFehler.unerwartet(status: 404)) {
            try await s404.anmeldenUeberPlattform(web: web, paar: Self.paar)
        }
        let (sOffline, _, _) = sitzung(transport: TransportOhneNetz())
        await #expect(throws: AnmeldeFehler.keinNetz) {
            try await sOffline.anmeldenUeberPlattform(web: web, paar: Self.paar)
        }
    }
}
