import Foundation
import Observation

/// Bearbeiten der Kernfelder eines Paperless-Dokuments (`ios-alltag` D4).
///
/// - `basis`/`modified`: Stand der letzten Dokumentansicht; geht beim Speichern als `orig` und
///   `modified` zurück (Konfliktschutz).
/// - `eingabe`: die Formularwerte. `geaendert` leitet die Feldmenge aus dem Vergleich mit `basis` ab;
///   gesendet werden nur diese Felder.
/// - 422 `needs_confirmation`: `rueckfrage` nennt die neuen Namen; `bestaetigen()` sendet dieselbe
///   Anfrage mit `confirm_new`.
/// - 409 `conflict`: `basis` wird der aktuelle Stand; die Felder aus `geaendert` behalten ihre Eingabe,
///   alle anderen übernehmen den neuen Stand. Gespeichert wird erst beim nächsten Sichern.
/// - 422 `invalid`: die Meldungen stehen in `feldFehler` am jeweiligen Feld.
@MainActor
@Observable
final class MetadatenModell {
    enum Feld: Hashable, Sendable, CaseIterable {
        case titel, datum, korrespondent, dokumenttyp, tags, asn

        var bezeichnung: String {
            switch self {
            case .titel: "Titel"
            case .datum: "Ausgestellt"
            case .korrespondent: "Korrespondent"
            case .dokumenttyp: "Dokumenttyp"
            case .tags: "Tags"
            case .asn: "Archivnummer"
            }
        }

        /// Schlüssel in `details.fields` (wie im Web).
        init?(schluessel: String) {
            switch schluessel {
            case "title": self = .titel
            case "created": self = .datum
            case "correspondent": self = .korrespondent
            case "document_type": self = .dokumenttyp
            case "tags", "tag_ids", "new_tags": self = .tags
            case "asn": self = .asn
            default: return nil
            }
        }
    }

    /// Die Formularwerte. Korrespondent und Dokumenttyp gehen als Name (leer = keiner), Tags als
    /// Kennungen bestehender Tags plus Namen neuer.
    struct Eingabe: Equatable, Sendable {
        var titel: String
        var datum: Kalendertag?
        var korrespondent: String
        var dokumenttyp: String
        var tagIds: [Int]
        var neueTags: [String]
        var asn: String

        init(_ metadaten: MetadatenDTO) {
            titel = metadaten.title
            datum = metadaten.created
            korrespondent = metadaten.correspondent ?? ""
            dokumenttyp = metadaten.documentType ?? ""
            tagIds = metadaten.tagIds
            neueTags = []
            asn = metadaten.asn.map(String.init) ?? ""
        }
    }

    private(set) var basis: MetadatenDTO
    private(set) var modified: String?
    var eingabe: Eingabe
    private(set) var feldFehler: [Feld: String] = [:]
    private(set) var fehler: String?
    /// Hinweis nach einem Konflikt (Zusammenführung).
    private(set) var konfliktHinweis: String?
    /// Die neuen Namen, deren Anlegen die Person noch bestätigen muss; `nil` ohne offene Rückfrage.
    private(set) var rueckfrage: [String]?
    private(set) var beschaeftigt = false
    private(set) var stammdaten: StammdatenDTO?
    private(set) var stammdatenFehler: String?

    private let paperlessId: Int
    private let client: APIClient
    private let bereiche: BereichsModell
    private let neuerStand: (PaperlessDokumentDTO) -> Void

    /// `neuerStand` meldet das gespeicherte bzw. (nach einem Konflikt) das aktuelle Dokument.
    init(
        dokument: PaperlessDokumentDTO, client: APIClient, bereiche: BereichsModell,
        neuerStand: @escaping (PaperlessDokumentDTO) -> Void = { _ in }
    ) {
        paperlessId = dokument.paperlessId
        basis = dokument.metadata
        modified = dokument.modified
        eingabe = Eingabe(dokument.metadata)
        self.client = client
        self.bereiche = bereiche
        self.neuerStand = neuerStand
    }

    // MARK: - Änderungen

    private var asnText: String { eingabe.asn.trimmingCharacters(in: .whitespaces) }
    private var asnWert: Int? { Int(asnText) }
    private var asnUngueltig: Bool { !asnText.isEmpty && asnWert == nil }

    /// Die Felder, deren Eingabe vom Basisstand abweicht.
    var geaendert: Set<Feld> {
        var felder = Set<Feld>()
        if eingabe.titel.trimmed != basis.title.trimmed { felder.insert(.titel) }
        if eingabe.datum != basis.created { felder.insert(.datum) }
        if eingabe.korrespondent.trimmed != (basis.correspondent ?? "").trimmed { felder.insert(.korrespondent) }
        if eingabe.dokumenttyp.trimmed != (basis.documentType ?? "").trimmed { felder.insert(.dokumenttyp) }
        if Set(eingabe.tagIds) != Set(basis.tagIds) || !eingabe.neueTags.isEmpty { felder.insert(.tags) }
        if asnUngueltig || asnWert != basis.asn { felder.insert(.asn) }
        return felder
    }

    var istGeaendert: Bool { !geaendert.isEmpty }

    /// Der `changes`-Rumpf: nur geänderte Felder. Eine ungültige Archivnummer geht nicht mit.
    func aenderung() -> MetadatenAenderung {
        var aenderung = MetadatenAenderung()
        let felder = geaendert
        if felder.contains(.titel) { aenderung.title = .some(eingabe.titel.trimmed) }
        if felder.contains(.datum) { aenderung.created = .some(eingabe.datum) }
        if felder.contains(.korrespondent) {
            let name = eingabe.korrespondent.trimmed
            aenderung.correspondent = name.isEmpty ? String??.some(nil) : String??.some(name)
        }
        if felder.contains(.dokumenttyp) {
            let name = eingabe.dokumenttyp.trimmed
            aenderung.documentType = name.isEmpty ? String??.some(nil) : String??.some(name)
        }
        if felder.contains(.tags) {
            aenderung.tagIds = eingabe.tagIds
            if !eingabe.neueTags.isEmpty { aenderung.newTags = eingabe.neueTags }
        }
        if felder.contains(.asn), !asnUngueltig { aenderung.asn = .some(asnWert) }
        return aenderung
    }

    // MARK: - Stammdaten

    /// Lädt die Auswahllisten (zehn Minuten im `BereichsModell` vorgehalten).
    func stammdatenLaden(erneuern: Bool = false) async {
        do {
            stammdaten = try await bereiche.stammdatenLaden(erneuern: erneuern)
            stammdatenFehler = nil
        } catch {
            await bereiche.pruefen(error)
            if let text = AlltagsFehler.text(fuer: error) { stammdatenFehler = text }
        }
    }

    /// `true`, wenn der Name (ohne Beachtung der Schreibweise) in der Liste fehlt.
    static func istNeu(_ name: String, in liste: [NameDTO]) -> Bool {
        let gesucht = name.trimmed
        return !gesucht.isEmpty && !liste.contains { $0.name.compare(gesucht, options: .caseInsensitive) == .orderedSame }
    }

    var korrespondentIstNeu: Bool { stammdaten.map { Self.istNeu(eingabe.korrespondent, in: $0.correspondents) } ?? false }
    var dokumenttypIstNeu: Bool { stammdaten.map { Self.istNeu(eingabe.dokumenttyp, in: $0.documentTypes) } ?? false }

    // MARK: - Speichern

    /// Sendet die geänderten Felder. `true`, wenn gespeichert wurde oder nichts zu speichern war;
    /// `false` bei Rückfrage, Konflikt, Feldfehler und anderen Fehlern (die Eingabe bleibt).
    func speichern(bestaetigt: Bool = false) async -> Bool {
        guard !beschaeftigt else { return false }
        feldFehler = [:]
        fehler = nil
        rueckfrage = nil
        if asnUngueltig {
            feldFehler[.asn] = "Die Archivnummer muss eine ganze Zahl sein."
            return false
        }
        let aenderung = aenderung()
        guard !aenderung.istLeer else { return true }
        beschaeftigt = true
        defer { beschaeftigt = false }
        let anfrage = MetadatenSpeichernAnfrage(modified: modified, orig: basis, changes: aenderung, confirmNew: bestaetigt)
        do {
            let neu = try await client.dokumentSpeichern(paperlessId: paperlessId, anfrage: anfrage)
            konfliktHinweis = nil
            // Neue Namen sind jetzt Stammdaten: Auswahllisten sofort neu laden.
            if bestaetigt { await stammdatenLaden(erneuern: true) }
            neuerStand(neu)
            return true
        } catch {
            await fehlerBehandeln(error)
            return false
        }
    }

    /// Zustimmung zur Rückfrage: dieselben Änderungen noch einmal, mit `confirm_new`.
    func bestaetigen() async -> Bool {
        await speichern(bestaetigt: true)
    }

    func rueckfrageAblehnen() {
        rueckfrage = nil
    }

    private func fehlerBehandeln(_ error: any Error) async {
        guard let apiFehler = error as? APIFehler, let code = apiFehler.code else {
            fehler = AlltagsFehler.text(fuer: error)
            return
        }
        switch code {
        case .bestaetigungNoetig:
            let namen = apiFehler.neueNamen
            if namen.isEmpty { fehler = apiFehler.meldung ?? "Das Speichern braucht eine Bestätigung." } else { rueckfrage = namen }
        case .konflikt:
            konfliktUebernehmen(apiFehler)
        case .ungueltig:
            feldFehlerUebernehmen(apiFehler)
        default:
            await bereiche.pruefen(error)
            fehler = AlltagsFehler.text(fuer: error)
        }
    }

    private func feldFehlerUebernehmen(_ apiFehler: APIFehler) {
        var allgemein: [String] = []
        for (schluessel, text) in apiFehler.feldFehler.sorted(by: { $0.key < $1.key }) {
            if let feld = Feld(schluessel: schluessel) { feldFehler[feld] = text } else { allgemein.append(text) }
        }
        if feldFehler.isEmpty && allgemein.isEmpty { allgemein = [apiFehler.meldung ?? "Die Eingaben sind ungültig."] }
        fehler = allgemein.isEmpty ? nil : allgemein.joined(separator: " ")
    }

    /// 409: neuer Stand als Basis, eigene Änderungen bleiben (D4).
    private func konfliktUebernehmen(_ apiFehler: APIFehler) {
        guard let aktuell = apiFehler.aktuellesDokument else {
            fehler = "Das Dokument wurde in Paperless inzwischen geändert. Bitte lade es neu."
            return
        }
        let eigene = geaendert
        let alt = eingabe
        var neu = Eingabe(aktuell.metadata)
        if eigene.contains(.titel) { neu.titel = alt.titel }
        if eigene.contains(.datum) { neu.datum = alt.datum }
        if eigene.contains(.korrespondent) { neu.korrespondent = alt.korrespondent }
        if eigene.contains(.dokumenttyp) { neu.dokumenttyp = alt.dokumenttyp }
        if eigene.contains(.tags) { neu.tagIds = alt.tagIds; neu.neueTags = alt.neueTags }
        if eigene.contains(.asn) { neu.asn = alt.asn }
        basis = aktuell.metadata
        modified = aktuell.modified
        eingabe = neu
        let namen = Feld.allCases.filter { eigene.contains($0) }.map(\.bezeichnung).joined(separator: ", ")
        konfliktHinweis = "Das Dokument wurde in Paperless inzwischen geändert. Der neue Stand ist übernommen."
            + (namen.isEmpty ? "" : " Deine Änderungen (\(namen)) bleiben erhalten; sichere erneut, wenn sie so stimmen.")
        neuerStand(aktuell)
    }

    /// Das Dokument wurde von außen neu geladen: neuer Basisstand, wenn nichts Eigenes im Formular steht.
    func basisErsetzen(_ dokument: PaperlessDokumentDTO) {
        guard !istGeaendert else { return }
        basis = dokument.metadata
        modified = dokument.modified
        eingabe = Eingabe(dokument.metadata)
    }
}

extension String {
    var trimmed: String { trimmingCharacters(in: .whitespacesAndNewlines) }
}
