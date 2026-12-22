import Foundation
import Testing
@testable import Lector

@MainActor
@Suite("Rechnungsdetail: Zahldaten, überwiesen, SevDesk")
struct RechnungsModellTests {
    private struct Aufbau {
        let modell: RechnungsModell
        let transport: TransportAttrappe
        let bereiche: BereichsModell
        let zentrale: LiveZentrale
    }

    private func aufbau(
        funktionen: Bool = true, _ antworter: @escaping TransportAttrappe.Antworter
    ) async -> Aufbau {
        let (client, transport) = Hilfen.client { anfrage in
            if anfrage.url?.path == "/api/v1/features" { return RechnungenHilfen.alleFunktionen }
            return try await antworter(anfrage)
        }
        let strom = EreignisStrom(client: client, quelle: StromQuelleAttrappe([StromVerbindung()]), pause: PausenProtokoll().pause)
        let zentrale = LiveZentrale(strom: strom)
        let bereiche = BereichsModell(client: client)
        if funktionen { await bereiche.neuLaden() }
        return Aufbau(
            modell: RechnungsModell(id: 37, client: client, bereiche: bereiche, live: zentrale), transport: transport,
            bereiche: bereiche, zentrale: zentrale)
    }

    private func detail(_ text: String) -> AttrappenAntwort { .json(text) }

    @Test("Laden: Rechnung, Formular aus dem Stand, GiroCode-Text vorhanden")
    func laden() async {
        let a = await aufbau { _ in .json(RechnungenHilfen.detail()) }
        await a.modell.laden()
        #expect(a.modell.ladezustand == .bereit)
        #expect(a.modell.rechnung?.epcPayload != nil)
        #expect(a.modell.eingabe.betrag == "119,00")
        #expect(a.modell.eingabe.iban == "DE89370400440532013000")
        #expect(!a.modell.formularGeaendert)
    }

    @Test("Zahldaten speichern: PUT …/payment mit allen fünf Schlüsseln, Betrag mit Komma gelesen, Formular folgt der Antwort")
    func zahldatenSpeichern() async throws {
        let a = await aufbau { anfrage in
            anfrage.httpMethod == "PUT" ? .json(RechnungenHilfen.detail(giro: "edited")) : .json(RechnungenHilfen.detail())
        }
        await a.modell.laden()
        a.modell.eingabe.betrag = "1.234,50"
        a.modell.eingabe.bic = " "
        #expect(a.modell.formularGeaendert)
        #expect(await a.modell.zahldatenSpeichern())
        let put = try #require(await a.transport.anfragen.first { $0.httpMethod == "PUT" })
        #expect(put.url?.path == "/api/v1/invoices/37/payment")
        let rumpf = try #require(put.jsonRumpf)
        #expect(Set(rumpf.keys) == ["creditor_name", "iban", "bic", "amount", "purpose"])
        #expect(rumpf["amount"] as? Double == 1234.5)
        #expect(rumpf["bic"] is NSNull)
        #expect(a.modell.rechnung?.giroStatus == "edited")
        #expect(!a.modell.formularGeaendert)
    }

    @Test("Ungültiger Betrag: Feldfehler, keine Anfrage")
    func ungueltigerBetrag() async {
        let a = await aufbau { _ in .json(RechnungenHilfen.detail()) }
        await a.modell.laden()
        a.modell.eingabe.betrag = "abc"
        #expect(await a.modell.zahldatenSpeichern() == false)
        #expect(a.modell.feldFehler["amount"] != nil)
        #expect(await a.transport.anfragen.filter { $0.httpMethod == "PUT" }.isEmpty)
    }

    @Test("Ungültige IBAN: kein GiroCode, der Hinweis nennt den Grund")
    func ungueltigeIban() async {
        let a = await aufbau { anfrage in
            anfrage.httpMethod == "PUT"
                ? .json(RechnungenHilfen.detail(giro: "failed", epc: false, iban: "DE00"))
                : .json(RechnungenHilfen.detail())
        }
        await a.modell.laden()
        a.modell.eingabe.iban = "DE00"
        #expect(await a.modell.zahldatenSpeichern())
        #expect(a.modell.rechnung?.epcPayload == nil)
        #expect(a.modell.rechnung?.giroStatus == "failed")
        #expect(GiroCode.hinweis(giroStatus: a.modell.rechnung?.giroStatus ?? "") == "Zahldaten ungültig")
    }

    @Test("Feldfehler des Dienstes (422 invalid) landen am Feld")
    func feldFehlerDesDienstes() async {
        let a = await aufbau { anfrage in
            anfrage.httpMethod == "PUT"
                ? .json(422, #"{"error":{"code":"invalid","message":"Ungültig","details":{"fields":{"iban":"IBAN ungültig"}}}}"#)
                : .json(RechnungenHilfen.detail())
        }
        await a.modell.laden()
        a.modell.eingabe.iban = "x"
        #expect(await a.modell.zahldatenSpeichern() == false)
        #expect(a.modell.feldFehler["iban"] == "IBAN ungültig")
        #expect(a.modell.aktionsFehler == nil)
    }

    @Test("Überwiesen setzen und zurücknehmen: PUT …/paid mit paid true bzw. false")
    func ueberwiesen() async throws {
        let a = await aufbau { anfrage in
            if anfrage.httpMethod == "PUT" {
                let paid = (anfrage.jsonRumpf?["paid"] as? Bool) ?? false
                return .json(RechnungenHilfen.detail(paid: paid))
            }
            return .json(RechnungenHilfen.detail())
        }
        await a.modell.laden()
        await a.modell.ueberwiesenSetzen(true)
        #expect(a.modell.rechnung?.paid == true)
        await a.modell.ueberwiesenSetzen(false)
        #expect(a.modell.rechnung?.paid == false)
        let puts = await a.transport.anfragen(pfad: "/api/v1/invoices/37/paid")
        #expect(puts.compactMap { $0.jsonRumpf?["paid"] as? Bool } == [true, false])
    }

    @Test("Die Liste erfährt jeden neuen Stand über das Callback")
    func meldetAnListe() async {
        let (client, _) = Hilfen.client { anfrage in
            anfrage.httpMethod == "PUT" ? .json(RechnungenHilfen.detail(paid: true)) : .json(RechnungenHilfen.detail())
        }
        let strom = EreignisStrom(client: client, quelle: StromQuelleAttrappe([]), pause: PausenProtokoll().pause)
        let liste = Gemeldet()
        let modell = RechnungsModell(
            id: 37, client: client, bereiche: BereichsModell(client: client), live: LiveZentrale(strom: strom),
            aktualisiert: { liste.stand.append($0.paid) })
        await modell.laden()
        await modell.ueberwiesenSetzen(true)
        #expect(liste.stand == [false, true])
    }

    @MainActor
    final class Gemeldet { var stand: [Bool] = [] }

    // MARK: Export

    private func exportAufbau(_ ausgang: String, status: String = "none", gruende: [String] = [], hart: String? = nil, ergebnisStatus: String? = nil, voucher: String? = nil) async -> Aufbau {
        await aufbau { anfrage in
            if anfrage.httpMethod == "POST", anfrage.url?.path == "/api/v1/invoices/37/export" {
                let bestaetigt = (anfrage.jsonRumpf?["confirm"] as? Bool) ?? false
                let aus = (ausgang == "needs_confirmation" && bestaetigt) ? "exported" : ausgang
                return RechnungenHilfen.ausgang(
                    aus, message: "Text", reasons: aus == "needs_confirmation" ? ["Grund A"] : [], voucher: aus == "exported" ? "V9" : nil,
                    invoice: RechnungenHilfen.detail(sevdesk: ergebnisStatus ?? (aus == "exported" ? "exported" : status), voucher: aus == "exported" ? "V9" : voucher))
            }
            return .json(RechnungenHilfen.detail(sevdesk: status, voucher: voucher, hart: hart, gruende: gruende))
        }
    }

    @Test("Export exportiert: Meldung mit Beleg, Knopf danach gesperrt (Bereits exportiert)")
    func exportErfolg() async throws {
        let a = await exportAufbau("exported")
        await a.modell.laden()
        #expect(a.modell.exportMoeglich)
        await a.modell.exportieren()
        #expect(a.modell.exportMeldung?.art == .hinweis)
        #expect(a.modell.exportMeldung?.text.contains("V9") == true)
        #expect(a.modell.rechnung?.sevdeskStatus == "exported")
        #expect(!a.modell.exportMoeglich)
        #expect(a.modell.exportTitel == "Bereits exportiert")
        let post = try #require(await a.transport.anfragen.first { $0.httpMethod == "POST" })
        #expect(post.jsonRumpf?["confirm"] as? Bool == false)
    }

    @Test("needs_confirmation: Rückfrage mit Gründen, Bestätigen sendet confirm true und exportiert")
    func exportRueckfrage() async throws {
        let a = await exportAufbau("needs_confirmation", gruende: ["Grund A"])
        await a.modell.laden()
        await a.modell.exportieren()
        #expect(a.modell.rueckfrage == ExportRueckfrage(gruende: ["Grund A"]))
        #expect(a.modell.exportMeldung == nil)
        await a.modell.rueckfrageBestaetigen()
        #expect(a.modell.rueckfrage == nil)
        #expect(a.modell.rechnung?.sevdeskStatus == "exported")
        let posts = await a.transport.anfragen(pfad: "/api/v1/invoices/37/export")
        #expect(posts.compactMap { $0.jsonRumpf?["confirm"] as? Bool } == [false, true])
    }

    @Test("Rückfrage verwerfen: kein zweiter Export")
    func rueckfrageVerwerfen() async {
        let a = await exportAufbau("needs_confirmation")
        await a.modell.laden()
        await a.modell.exportieren()
        a.modell.rueckfrageVerwerfen()
        #expect(a.modell.rueckfrage == nil)
        #expect(await a.transport.anzahl(pfad: "/api/v1/invoices/37/export") == 1)
    }

    @Test("blocked: Fehlerfläche mit Grund")
    func exportGesperrt() async {
        let a = await exportAufbau("blocked")
        await a.modell.laden()
        await a.modell.exportieren()
        #expect(a.modell.exportMeldung?.art == .fehler)
        #expect(a.modell.exportMeldung?.text.contains("gesperrt") == true)
    }

    @Test("failed: Fehlermeldung, Export bleibt möglich")
    func exportFehlgeschlagen() async {
        let a = await exportAufbau("failed", ergebnisStatus: "failed")
        await a.modell.laden()
        await a.modell.exportieren()
        #expect(a.modell.exportMeldung?.art == .fehler)
        #expect(a.modell.exportMeldung?.text.contains("fehlgeschlagen") == true)
        #expect(a.modell.exportMoeglich)
    }

    @Test("uncertain sperrt den Knopf – auch wenn die Antwort den Stand nicht nachzieht")
    func exportUnklar() async {
        let a = await exportAufbau("uncertain", ergebnisStatus: "none")
        await a.modell.laden()
        await a.modell.exportieren()
        #expect(a.modell.exportUnklar)
        #expect(!a.modell.exportMoeglich)
        #expect(a.modell.exportTitel == "Export unklar – in SevDesk prüfen")
        await a.modell.exportieren()
        #expect(await a.transport.anzahl(pfad: "/api/v1/invoices/37/export") == 1)
    }

    @Test("skipped: Hinweis")
    func exportUebersprungen() async {
        let a = await exportAufbau("skipped")
        await a.modell.laden()
        await a.modell.exportieren()
        #expect(a.modell.exportMeldung == RechnungsModell.Meldung(text: "Text", art: .hinweis))
    }

    @Test("Harte Sperre: Knopf gesperrt, keine Anfrage")
    func harteSperre() async {
        let a = await exportAufbau("exported", hart: "Bereits exportiert")
        await a.modell.laden()
        #expect(!a.modell.exportMoeglich)
        await a.modell.exportieren()
        #expect(await a.transport.anzahl(pfad: "/api/v1/invoices/37/export") == 0)
    }

    @Test("Ohne den Bereich sevdesk gibt es keinen Export")
    func ohneSevdesk() async {
        let a = await aufbau(funktionen: false) { _ in .json(RechnungenHilfen.detail()) }
        await a.modell.laden()
        #expect(!a.modell.sevdeskAktiv)
        #expect(!a.modell.exportMoeglich)
    }

    // MARK: Belegabgleich

    @Test("Derselbe Beleg und anderer Beleg: PUT …/matches/{id} mit confirm bzw. reject, neuer Stand übernommen")
    func belegEntscheiden() async throws {
        let a = await aufbau { anfrage in
            if anfrage.httpMethod == "PUT" {
                return .json(RechnungenHilfen.detail(kandidaten: false))
            }
            return .json(RechnungenHilfen.detail(kandidaten: true))
        }
        await a.modell.laden()
        #expect(a.modell.rechnung?.candidates?.count == 1)
        await a.modell.belegEntscheiden("V1", .bestaetigen)
        await a.modell.belegEntscheiden("V1", .verwerfen)
        let puts = await a.transport.anfragen(pfad: "/api/v1/invoices/37/matches/V1")
        #expect(puts.compactMap { $0.jsonRumpf?["decision"] as? String } == ["confirm", "reject"])
        #expect((a.modell.rechnung?.candidates ?? []).isEmpty)
        #expect(a.modell.aktionsFehler == nil)
    }

    @Test("match_not_open: die Rechnung wird neu geladen und ein Hinweis erscheint")
    func belegNichtOffen() async {
        let a = await aufbau { anfrage in
            anfrage.httpMethod == "PUT" ? .fehler(404, "match_not_open") : .json(RechnungenHilfen.detail(kandidaten: true))
        }
        await a.modell.laden()
        await a.modell.belegEntscheiden("V1", .bestaetigen)
        #expect(await a.transport.anzahl(pfad: "/api/v1/invoices/37") == 2)
        #expect(a.modell.aktionsFehler == "Dieser Treffer ist nicht mehr offen. Die Rechnung wurde neu geladen.")
    }

    @Test("SevDesk-Stand laden und Belegabzug neu abrufen (ok und gescheitert)")
    func sevdeskStand() async {
        let ok = Wechsel()
        let a = await aufbau { anfrage in
            switch anfrage.url?.path {
            case "/api/v1/sevdesk/status": return .json(#"{"last_success_at":"2026-12-20T08:00:00Z","last_error":null,"last_error_at":null}"#)
            case "/api/v1/sevdesk/refresh":
                return ok.wert
                    ? .json(#"{"ok":true,"last_success_at":"2026-12-21T08:00:00Z","last_error":null,"last_error_at":null}"#)
                    : .json(#"{"ok":false,"last_success_at":"2026-12-20T08:00:00Z","last_error":"Zeitüberschreitung","last_error_at":"2026-12-21T08:00:00Z"}"#)
            default: return .json(RechnungenHilfen.detail())
            }
        }
        await a.modell.laden()
        await a.modell.sevdeskStandLaden()
        #expect(a.modell.sevdeskStand?.lastSuccessAt != nil)
        ok.wert = false
        await a.modell.sevdeskAbrufen()
        #expect(a.modell.abrufMeldung?.art == .fehler)
        #expect(a.modell.abrufMeldung?.text.contains("Zeitüberschreitung") == true)
        ok.wert = true
        await a.modell.sevdeskAbrufen()
        #expect(a.modell.abrufMeldung?.art == .hinweis)
        #expect(a.modell.sevdeskStand?.lastError == nil)
    }

    final class Wechsel: @unchecked Sendable { nonisolated(unsafe) var wert = true }

    // MARK: Live

    @Test("Live: inv: mit der eigenen Kennung lädt neu; bei geändertem Formular bleibt die Eingabe und ein Hinweis erscheint")
    func live() async {
        let a = await aufbau { _ in .json(RechnungenHilfen.detail()) }
        let aufgabe = Task { await a.modell.betreiben() }
        #expect(await Hilfen.warten { a.modell.rechnung != nil && a.zentrale.abonnentenAnzahl == 1 })
        a.modell.eingabe.zweck = "Eigene Eingabe"
        let vorher = await a.transport.anzahl(pfad: "/api/v1/invoices/37")
        a.zentrale.verteilen(.rechnung(5))
        a.zentrale.verteilen(.rechnung(37))
        #expect(await Hilfen.warten { a.modell.geaendertHinweis != nil })
        #expect(await a.transport.anzahl(pfad: "/api/v1/invoices/37") == vorher + 1)
        #expect(a.modell.eingabe.zweck == "Eigene Eingabe")
        aufgabe.cancel()
    }

    @Test("Ladefehler: Fehlertext im Ladezustand; feature_disabled stößt eine neue Funktionsabfrage an")
    func ladefehler() async {
        let a = await aufbau { _ in .fehler(404, "feature_disabled", "Nicht eingerichtet.") }
        let vorher = await a.transport.anzahl(pfad: "/api/v1/features")
        await a.modell.laden()
        #expect(a.modell.ladezustand == .fehler("Nicht eingerichtet."))
        #expect(await a.transport.anzahl(pfad: "/api/v1/features") == vorher + 1)
    }

    @Test("404 not_found beim Laden: die Rechnung gilt als verschwunden, kein Fehlerzustand zum Wiederholen")
    func nichtGefunden() async {
        let a = await aufbau { _ in .fehler(404, "not_found", "Rechnung nicht gefunden.") }
        await a.modell.laden()
        #expect(a.modell.verschwunden)
    }

    @Test("Lokale Meldung .geloescht mit der Paperless-Kennung der Rechnung: verschwunden; andere Kennungen nicht")
    func geloeschtVerschwunden() async {
        let a = await aufbau { _ in .json(RechnungenHilfen.detail()) }
        let aufgabe = Task { await a.modell.betreiben() }
        #expect(await Hilfen.warten { a.modell.rechnung != nil && a.zentrale.abonnentenAnzahl == 1 })
        a.zentrale.verteilen(.geloescht(5))
        a.zentrale.verteilen(.paperless(1037))
        try? await Task.sleep(for: .milliseconds(100))
        #expect(!a.modell.verschwunden)
        a.zentrale.verteilen(.geloescht(1037))
        #expect(await Hilfen.warten { a.modell.verschwunden })
        aufgabe.cancel()
    }
}
