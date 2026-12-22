import Foundation
import Observation

/// Die Formularwerte der Zahldaten (alles Text; der Betrag mit deutschem Dezimalkomma).
struct ZahldatenEingabe: Equatable, Sendable {
    var empfaenger = ""
    var iban = ""
    var bic = ""
    var betrag = ""
    var zweck = ""

    init() {}

    init(aus rechnung: RechnungDetailDTO) {
        empfaenger = rechnung.creditorName ?? ""
        iban = rechnung.iban ?? ""
        bic = rechnung.bic ?? ""
        betrag = RechnungsDarstellung.betragEingabe(rechnung.amount)
        zweck = rechnung.purpose ?? ""
    }
}

/// Rückfrage des Exports (`needs_confirmation`): die Gründe, die vorher zu klären sind.
struct ExportRueckfrage: Equatable, Sendable {
    let gruende: [String]
}

/// Modell des Rechnungsdetails (`ios-alltag` 4.3, 4.4): Zahldaten, „überwiesen“, SevDesk-Export und
/// Belegabgleich. Jede Antwort einer Änderung ist der neue Stand der Rechnung und ersetzt den alten;
/// ein Generationszähler verwirft dabei ältere Ladeantworten. Live (`inv:`) lädt still neu; ist das
/// Formular geändert, bleiben die Eingaben stehen und nur ein Hinweis erscheint.
@MainActor
@Observable
final class RechnungsModell {
    struct Meldung: Equatable {
        let text: String
        let art: Fehlerflaeche.Art
    }

    let id: Int
    private(set) var rechnung: RechnungDetailDTO?
    private(set) var ladezustand: Ladezustand = .unbekannt
    /// Hinweis, dass die Rechnung sich geändert hat, während das Formular Eingaben enthält.
    private(set) var geaendertHinweis: String?
    /// Fehler einer Aktion (Speichern, überwiesen, Beleg entscheiden).
    private(set) var aktionsFehler: String?
    private(set) var aktionLaeuft = false
    /// Zahldaten-Formular und seine Fehler je Feld (`creditor_name`, `iban`, `bic`, `amount`, `purpose`).
    var eingabe = ZahldatenEingabe()
    private(set) var feldFehler: [String: String] = [:]
    /// Meldung zum letzten Export.
    private(set) var exportMeldung: Meldung?
    private(set) var rueckfrage: ExportRueckfrage?
    private(set) var exportLaeuft = false
    /// Nach dem Ausgang `uncertain` bleibt der Export gesperrt, bis die Person in SevDesk nachgesehen hat.
    private(set) var exportUnklar = false
    private(set) var sevdeskStand: SevdeskStandDTO?
    private(set) var abrufLaeuft = false
    private(set) var abrufMeldung: Meldung?
    /// Die Rechnung gibt es nicht mehr (404 `not_found` oder ihr Dokument wurde gelöscht). Die Ansicht
    /// kehrt zurück bzw. zeigt `verschwundenText` ohne „Erneut versuchen“.
    private(set) var verschwunden = false

    static let verschwundenText = "Die Rechnung gibt es nicht mehr."

    private let client: APIClient
    private let bereiche: BereichsModell
    private let live: LiveZentrale
    private let aktualisiert: (@MainActor (RechnungDetailDTO) -> Void)?
    private var basis = ZahldatenEingabe()
    private var generation = 0

    init(
        id: Int, client: APIClient, bereiche: BereichsModell, live: LiveZentrale,
        aktualisiert: (@MainActor (RechnungDetailDTO) -> Void)? = nil
    ) {
        self.id = id
        self.client = client
        self.bereiche = bereiche
        self.live = live
        self.aktualisiert = aktualisiert
    }

    var formularGeaendert: Bool { eingabe != basis }
    var sevdeskAktiv: Bool { bereiche.sevdeskAktiv }

    /// Ist der Export-Knopf bedienbar? Gesperrt bei laufender Anfrage, unklarem Ausgang, harter Sperre
    /// und nach einem erfolgreichen Export.
    var exportMoeglich: Bool {
        guard let rechnung, sevdeskAktiv, !exportLaeuft, !exportUnklar else { return false }
        if rechnung.sevdeskStatus == "uncertain" { return false }
        if rechnung.sevdeskStatus == "exported", rechnung.sevdeskVoucherId != nil { return false }
        return rechnung.sevdesk?.blockers.hard == nil
    }

    /// Beschriftung des Export-Knopfs wie im Web.
    var exportTitel: String {
        if exportUnklar || rechnung?.sevdeskStatus == "uncertain" { return "Export unklar – in SevDesk prüfen" }
        if rechnung?.sevdeskStatus == "exported", rechnung?.sevdeskVoucherId != nil { return "Bereits exportiert" }
        return "Nach SevDesk exportieren"
    }

    // MARK: Laden und Live

    /// Abonniert den Strom, lädt die Rechnung (und den SevDesk-Stand) und liest die Meldungen, bis die
    /// Aufgabe endet. Zuerst abonnieren, dann laden (`LiveZentrale`).
    func betreiben() async {
        let meldungen = live.abonnieren([.rechnung, .wiederaufgebaut, .geloescht])
        await laden()
        await sevdeskStandLaden()
        for await meldung in meldungen {
            switch meldung {
            case .rechnung(let gemeldet) where gemeldet == id: await laden(still: true)
            case .wiederaufgebaut: await laden(still: true)
            case .geloescht(let paperlessId) where paperlessId == rechnung?.paperlessId: verschwunden = true
            default: break
            }
        }
    }

    /// Lädt die Rechnung. `still`: Ladeanzeige und Fehlerfläche entfallen, wenn schon etwas zu sehen ist.
    func laden(still: Bool = false) async {
        generation += 1
        let meine = generation
        if !(still && rechnung != nil) { ladezustand = .laedt }
        do {
            let neu = try await client.rechnung(id: id)
            guard meine == generation else { return }
            let nutzerEingabe = formularGeaendert
            uebernehmen(neu)
            if nutzerEingabe { geaendertHinweis = "Die Rechnung wurde geändert. Deine Eingaben im Formular bleiben erhalten." }
            ladezustand = .bereit
        } catch {
            guard meine == generation, !Task.isCancelled else { return }
            await bereiche.pruefen(error)
            if case APIFehler.server(_, .nichtGefunden, _, _) = error {
                verschwunden = true
                return
            }
            if still && rechnung != nil { return }
            if let text = AlltagsFehler.text(fuer: error) {
                ladezustand = .fehler(text)
            } else {
                ladezustand = rechnung == nil ? .unbekannt : .bereit
            }
        }
    }

    /// Setzt den Stand; das Formular folgt ihm nur, solange die Person nichts eingegeben hat.
    private func uebernehmen(_ neu: RechnungDetailDTO, formularZuruecksetzen: Bool = false) {
        let unveraendert = !formularGeaendert
        rechnung = neu
        if unveraendert || formularZuruecksetzen {
            basis = ZahldatenEingabe(aus: neu)
            eingabe = basis
            geaendertHinweis = nil
            feldFehler = [:]
        }
        aktualisiert?(neu)
    }

    /// Antwort einer Änderung: neuer Stand; Ladeantworten von davor sind damit überholt.
    private func angewendet(_ neu: RechnungDetailDTO, formularZuruecksetzen: Bool = false) {
        generation += 1
        uebernehmen(neu, formularZuruecksetzen: formularZuruecksetzen)
        ladezustand = .bereit
    }

    func formularVerwerfen() {
        eingabe = basis
        feldFehler = [:]
        geaendertHinweis = nil
    }

    // MARK: Zahldaten

    /// Speichert die Zahldaten. `true`, wenn der Dienst sie übernommen hat (Formular schließen).
    /// Eine ungültige IBAN nimmt der Dienst an: Es gibt dann keinen GiroCode, die Ansicht nennt den Grund.
    func zahldatenSpeichern() async -> Bool {
        guard !aktionLaeuft else { return false }
        feldFehler = [:]
        aktionsFehler = nil
        let betrag: Double?
        switch RechnungsDarstellung.betragLesen(eingabe.betrag) {
        case .leer: betrag = nil
        case .wert(let wert): betrag = wert
        case .ungueltig:
            feldFehler["amount"] = "Bitte einen Betrag wie 119,50 eingeben."
            return false
        }
        func text(_ wert: String) -> String? {
            let bereinigt = wert.trimmingCharacters(in: .whitespacesAndNewlines)
            return bereinigt.isEmpty ? nil : bereinigt
        }
        let anfrage = ZahldatenAnfrage(
            creditorName: text(eingabe.empfaenger), iban: text(eingabe.iban), bic: text(eingabe.bic),
            amount: betrag, purpose: text(eingabe.zweck))
        aktionLaeuft = true
        defer { aktionLaeuft = false }
        do {
            let neu = try await client.zahldatenSpeichern(rechnungId: id, anfrage)
            angewendet(neu, formularZuruecksetzen: true)
            return true
        } catch {
            await aktionFehlgeschlagen(error)
            return false
        }
    }

    // MARK: Überwiesen

    /// Setzt „überwiesen“ oder nimmt es zurück.
    func ueberwiesenSetzen(_ wert: Bool) async {
        guard !aktionLaeuft else { return }
        aktionsFehler = nil
        aktionLaeuft = true
        defer { aktionLaeuft = false }
        do {
            angewendet(try await client.ueberwiesen(rechnungId: id, wert))
        } catch {
            await aktionFehlgeschlagen(error)
        }
    }

    // MARK: SevDesk

    func sevdeskStandLaden() async {
        guard sevdeskAktiv else { return }
        do {
            sevdeskStand = try await client.sevdeskStand()
        } catch {
            await bereiche.pruefen(error)
        }
    }

    /// Ruft den Belegabzug neu ab und lädt danach die Rechnung (der Abgleich kann sich geändert haben).
    func sevdeskAbrufen() async {
        guard !abrufLaeuft else { return }
        abrufLaeuft = true
        abrufMeldung = nil
        defer { abrufLaeuft = false }
        do {
            let ergebnis = try await client.sevdeskAbrufen()
            sevdeskStand = ergebnis.stand
            if ergebnis.ok {
                abrufMeldung = Meldung(text: "Belegabzug aktualisiert.", art: .hinweis)
                await laden(still: true)
            } else {
                let grund = ergebnis.lastError.map { ": \($0)" } ?? ""
                abrufMeldung = Meldung(text: "Der Abruf aus SevDesk ist fehlgeschlagen\(grund)", art: .fehler)
            }
        } catch {
            await bereiche.pruefen(error)
            if let text = AlltagsFehler.text(fuer: error) { abrufMeldung = Meldung(text: text, art: .fehler) }
        }
    }

    /// Exportiert nach SevDesk. Der Ausgang steht in `exportMeldung`, `rueckfrage` oder `exportUnklar`;
    /// die Rechnung folgt dem Stand aus der Antwort. Mit `bestaetigt` nach der Rückfrage.
    func exportieren(bestaetigt: Bool = false) async {
        guard exportMoeglich else { return }
        exportLaeuft = true
        exportMeldung = nil
        rueckfrage = nil
        aktionsFehler = nil
        defer { exportLaeuft = false }
        do {
            let ergebnis = try await client.exportieren(rechnungId: id, bestaetigt: bestaetigt)
            angewendet(ergebnis.invoice)
            let aus = ergebnis.outcome
            let gruende = aus.reasons.isEmpty ? "" : " " + aus.reasons.joined(separator: " ")
            switch aus.art {
            case .exportiert:
                let beleg = aus.voucherId.map { " (Beleg \($0))" } ?? ""
                exportMeldung = Meldung(text: "Nach SevDesk exportiert\(beleg).", art: .hinweis)
            case .gesperrt:
                exportMeldung = Meldung(text: "Export gesperrt: \(aus.message)\(gruende)", art: .fehler)
            case .rueckfrage:
                rueckfrage = ExportRueckfrage(gruende: aus.reasons.isEmpty ? [aus.message] : aus.reasons)
            case .fehlgeschlagen:
                exportMeldung = Meldung(text: "Export nach SevDesk fehlgeschlagen. \(aus.message)", art: .fehler)
            case .unklar:
                exportUnklar = true
                exportMeldung = Meldung(
                    text: "Ob der Export nach SevDesk angekommen ist, ist unklar. Bitte in SevDesk nachsehen, bevor erneut exportiert wird.",
                    art: .fehler)
            case .uebersprungen, nil:
                exportMeldung = Meldung(text: aus.message, art: .hinweis)
            }
        } catch {
            await bereiche.pruefen(error)
            if let text = AlltagsFehler.text(fuer: error) { exportMeldung = Meldung(text: text, art: .fehler) }
        }
    }

    /// „Trotzdem exportieren“ nach der Rückfrage.
    func rueckfrageBestaetigen() async {
        await exportieren(bestaetigt: true)
    }

    func rueckfrageVerwerfen() {
        rueckfrage = nil
    }

    /// Bestätigt (`derselbe Beleg`) oder verwirft (`anderer Beleg`) einen ähnlichen Beleg. Gibt es keinen
    /// offenen Treffer mehr (`match_not_open`), lädt die Ansicht neu.
    func belegEntscheiden(_ belegId: String, _ entscheidung: BelegEntscheidung) async {
        guard !aktionLaeuft else { return }
        aktionsFehler = nil
        aktionLaeuft = true
        defer { aktionLaeuft = false }
        do {
            angewendet(try await client.belegEntscheiden(rechnungId: id, belegId: belegId, entscheidung))
        } catch APIFehler.server(_, .belegNichtOffen, _, _) {
            await laden(still: true)
            aktionsFehler = "Dieser Treffer ist nicht mehr offen. Die Rechnung wurde neu geladen."
        } catch {
            await aktionFehlgeschlagen(error)
        }
    }

    // MARK: Fehler

    private func aktionFehlgeschlagen(_ fehler: any Error) async {
        await bereiche.pruefen(fehler)
        if let api = fehler as? APIFehler, case .ungueltig = api.code {
            let felder = api.feldFehler
            if !felder.isEmpty {
                feldFehler = felder
                return
            }
        }
        aktionsFehler = AlltagsFehler.text(fuer: fehler)
    }
}
