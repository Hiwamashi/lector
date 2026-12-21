import Foundation

// Typisierte Aufrufe der Alltagsendpunkte (D2). Pfad, Methode, Query und Rumpf folgen
// `feature-documentation/app-schnittstelle.md`. Fehler wirft `APIClient` als `APIFehler`
// (`.server` mit Code, Meldung und `details`).

// MARK: - Abfragen

enum ArchivSortierung: String, CaseIterable, Sendable {
    case neuesteZuerst = "-created"
    case aeltesteZuerst = "created"
    case zuletztHinzugefuegt = "-added"
    case titel = "title"

    var bezeichnung: String {
        switch self {
        case .neuesteZuerst: "Datum, neueste zuerst"
        case .aeltesteZuerst: "Datum, älteste zuerst"
        case .zuletztHinzugefuegt: "Zuletzt hinzugefügt"
        case .titel: "Titel"
        }
    }
}

/// Suchparameter von `GET /api/v1/archive`. Leere Werte gehen nicht mit.
struct ArchivAbfrage: Equatable, Sendable {
    var suche = ""
    var korrespondent: Int?
    var dokumenttyp: Int?
    var tags: [Int] = []
    var von: Kalendertag?
    var bis: Kalendertag?
    var sortierung: ArchivSortierung = .neuesteZuerst
    /// Ab 1.
    var seite = 1

    var queryItems: [URLQueryItem] {
        var items: [URLQueryItem] = []
        let text = suche.trimmingCharacters(in: .whitespaces)
        if !text.isEmpty { items.append(URLQueryItem(name: "q", value: text)) }
        if let korrespondent { items.append(URLQueryItem(name: "correspondent", value: String(korrespondent))) }
        if let dokumenttyp { items.append(URLQueryItem(name: "document_type", value: String(dokumenttyp))) }
        for tag in tags { items.append(URLQueryItem(name: "tag", value: String(tag))) }
        if let von { items.append(URLQueryItem(name: "from", value: von.iso)) }
        if let bis { items.append(URLQueryItem(name: "to", value: bis.iso)) }
        items.append(URLQueryItem(name: "sort", value: sortierung.rawValue))
        items.append(URLQueryItem(name: "page", value: String(max(1, seite))))
        return items
    }
}

enum RechnungsSortierung: String, CaseIterable, Sendable {
    case datum = "date"
    case titel = "title"
    case korrespondent = "correspondent"
    case betrag = "amount"
    case giroCode = "giro"
    case sevdesk = "sevdesk"
    case ueberwiesen = "paid"
}

/// Suchparameter von `GET /api/v1/invoices`. Der Dienst blättert mit `offset`; `limit` höchstens 200.
struct RechnungsAbfrage: Equatable, Sendable {
    /// Seitengröße der App (D3).
    static let seitengroesse = 100

    var suche = ""
    /// Nur Rechnungen, die noch nicht überwiesen sind.
    var nurOffene = true
    var sortierung: RechnungsSortierung = .datum
    var aufsteigend = false
    var limit = RechnungsAbfrage.seitengroesse
    var offset = 0

    var queryItems: [URLQueryItem] {
        var items: [URLQueryItem] = []
        let text = suche.trimmingCharacters(in: .whitespaces)
        if !text.isEmpty { items.append(URLQueryItem(name: "q", value: text)) }
        items.append(URLQueryItem(name: "open", value: nurOffene ? "true" : "false"))
        items.append(URLQueryItem(name: "sort", value: sortierung.rawValue))
        items.append(URLQueryItem(name: "dir", value: aufsteigend ? "asc" : "desc"))
        items.append(URLQueryItem(name: "limit", value: String(limit)))
        items.append(URLQueryItem(name: "offset", value: String(offset)))
        return items
    }
}

/// Suchparameter von `GET /api/v1/recipients`.
struct EmpfaengerAbfrage: Equatable, Sendable {
    var suche = ""
    var nurOhneEmpfaenger = false
    /// Ab 1.
    var seite = 1

    var queryItems: [URLQueryItem] {
        var items: [URLQueryItem] = []
        let text = suche.trimmingCharacters(in: .whitespaces)
        if !text.isEmpty { items.append(URLQueryItem(name: "q", value: text)) }
        items.append(URLQueryItem(name: "missing", value: nurOhneEmpfaenger ? "true" : "false"))
        items.append(URLQueryItem(name: "page", value: String(max(1, seite))))
        return items
    }
}

/// Eine heruntergeladene Datei (Vorschau oder Original).
struct DateiAntwort: Equatable, Sendable {
    let daten: Data
    /// Name aus `Content-Disposition`, bereinigt; `nil`, wenn der Dienst keinen nennt.
    let dateiname: String?
    /// `Content-Type` der Antwort (z. B. `application/pdf`).
    let inhaltstyp: String?

    /// Liest den Dateinamen aus einer `Content-Disposition`-Kopfzeile (`filename*=UTF-8''…` vor `filename=`).
    static func dateiname(ausKopfzeile kopf: String?) -> String? {
        guard let kopf else { return nil }
        func wert(nach schluessel: String) -> String? {
            guard let bereich = kopf.range(of: schluessel, options: .caseInsensitive) else { return nil }
            var rest = kopf[bereich.upperBound...].drop { $0 == " " }
            if rest.first == "\"" {
                rest = rest.dropFirst()
                return String(rest.prefix { $0 != "\"" })
            }
            return String(rest.prefix { $0 != ";" }).trimmingCharacters(in: .whitespaces)
        }
        var name: String?
        if let erweitert = wert(nach: "filename*=") {
            // `UTF-8''dokument%20eins.pdf`
            let teile = erweitert.split(separator: "'", maxSplits: 2, omittingEmptySubsequences: false)
            name = (teile.count == 3 ? String(teile[2]) : erweitert).removingPercentEncoding
        }
        if name == nil { name = wert(nach: "filename=") }
        guard let name else { return nil }
        // Nie ein Pfad: nur der letzte Bestandteil, ohne führende Punkte.
        var sauber = (name as NSString).lastPathComponent
        while sauber.hasPrefix(".") { sauber.removeFirst() }
        return sauber.isEmpty ? nil : sauber
    }
}

// MARK: - Aufrufe

extension APIClient {
    /// Kennungen aus dem Dienst (Beleg-IDs) gehören prozentkodiert in den Pfad.
    private static func segment(_ text: String) -> String {
        text.addingPercentEncoding(withAllowedCharacters: .alphanumerics.union(CharacterSet(charactersIn: "-._~"))) ?? text
    }

    // Funktionsauskunft, Stammdaten, Archiv

    /// `GET /api/v1/features`
    func funktionen() async throws -> FunktionenDTO {
        try await anfrage("GET", "/api/v1/features")
    }

    /// `GET /api/v1/masterdata` (Bereich `archive`)
    func stammdaten() async throws -> StammdatenDTO {
        try await anfrage("GET", "/api/v1/masterdata")
    }

    /// `GET /api/v1/archive` (Bereich `archive`)
    func archiv(_ abfrage: ArchivAbfrage) async throws -> ArchivDTO {
        try await anfrage("GET", "/api/v1/archive", query: abfrage.queryItems)
    }

    // Dokumentansicht und Pflege (Bereich `archive`)

    /// `GET /api/v1/paperless/{id}`
    func dokument(paperlessId: Int) async throws -> PaperlessDokumentDTO {
        try await anfrage("GET", "/api/v1/paperless/\(paperlessId)")
    }

    /// `PATCH /api/v1/paperless/{id}`. Wirft u. a. 409 `conflict`, 422 `needs_confirmation`, 422 `invalid`.
    func dokumentSpeichern(paperlessId: Int, anfrage rumpf: MetadatenSpeichernAnfrage) async throws -> PaperlessDokumentDTO {
        try await anfrage("PATCH", "/api/v1/paperless/\(paperlessId)", rumpf: rumpf)
    }

    /// `POST /api/v1/paperless/{id}/notes` (201): die Dokumentansicht mit der neuen Notiz.
    func notizAnlegen(paperlessId: Int, text: String) async throws -> PaperlessDokumentDTO {
        struct Rumpf: Encodable, Sendable { let text: String }
        return try await anfrage("POST", "/api/v1/paperless/\(paperlessId)/notes", rumpf: Rumpf(text: text))
    }

    /// `DELETE /api/v1/paperless/{id}/notes/{note_id}` (204)
    func notizLoeschen(paperlessId: Int, notizId: Int) async throws {
        _ = try await senden("DELETE", "/api/v1/paperless/\(paperlessId)/notes/\(notizId)")
    }

    /// `DELETE /api/v1/paperless/{id}` (204): Papierkorb in Paperless.
    func dokumentLoeschen(paperlessId: Int) async throws {
        _ = try await senden("DELETE", "/api/v1/paperless/\(paperlessId)")
    }

    /// `GET /api/v1/paperless/{id}/file`: Vorschau (PDF oder Bild). 415 `unsupported_type` für andere Typen.
    func datei(paperlessId: Int) async throws -> DateiAntwort {
        try await herunterladen("/api/v1/paperless/\(paperlessId)/file")
    }

    /// `GET /api/v1/documents/{id}/original`: das lokale Original eines Vorgangs (kein Bereich nötig).
    /// 404 `original_missing`, wenn es nicht mehr vorhanden ist.
    func original(vorgangId: Int) async throws -> DateiAntwort {
        try await herunterladen("/api/v1/documents/\(vorgangId)/original")
    }

    private func herunterladen(_ pfad: String) async throws -> DateiAntwort {
        var request = try await authentifizierteAnfrage("GET", pfad, zeitlimit: 60)
        request.setValue("*/*", forHTTPHeaderField: "Accept")
        let (daten, antwort) = try await Anfrage.uebertragen(request, ueber: transport)
        let rumpf = try await pruefen(antwort, daten, gesendet: request)
        return DateiAntwort(
            daten: rumpf,
            dateiname: DateiAntwort.dateiname(ausKopfzeile: antwort.value(forHTTPHeaderField: "Content-Disposition")),
            inhaltstyp: antwort.value(forHTTPHeaderField: "Content-Type"))
    }

    // Rechnungen (Bereich `invoices`, SevDesk zusätzlich `sevdesk`)

    /// `GET /api/v1/invoices`
    func rechnungen(_ abfrage: RechnungsAbfrage) async throws -> RechnungListeDTO {
        try await anfrage("GET", "/api/v1/invoices", query: abfrage.queryItems)
    }

    /// `GET /api/v1/invoices/{id}`
    func rechnung(id: Int) async throws -> RechnungDetailDTO {
        try await anfrage("GET", "/api/v1/invoices/\(id)")
    }

    /// `PUT /api/v1/invoices/{id}/payment`
    func zahldatenSpeichern(rechnungId: Int, _ zahldaten: ZahldatenAnfrage) async throws -> RechnungDetailDTO {
        try await anfrage("PUT", "/api/v1/invoices/\(rechnungId)/payment", rumpf: zahldaten)
    }

    /// `PUT /api/v1/invoices/{id}/paid`: „überwiesen“ setzen oder zurücknehmen.
    func ueberwiesen(rechnungId: Int, _ ueberwiesen: Bool) async throws -> RechnungDetailDTO {
        struct Rumpf: Encodable, Sendable { let paid: Bool }
        return try await anfrage("PUT", "/api/v1/invoices/\(rechnungId)/paid", rumpf: Rumpf(paid: ueberwiesen))
    }

    /// `POST /api/v1/invoices/{id}/export`. Der Ausgang steht in `outcome`; Sperre, Rückfrage und
    /// Fehlschlag sind 200. Bei `needs_confirmation` mit `bestaetigt: true` erneut senden.
    func exportieren(rechnungId: Int, bestaetigt: Bool = false) async throws -> ExportErgebnisDTO {
        struct Rumpf: Encodable, Sendable { let confirm: Bool }
        return try await anfrage("POST", "/api/v1/invoices/\(rechnungId)/export", rumpf: Rumpf(confirm: bestaetigt))
    }

    /// `PUT /api/v1/invoices/{id}/matches/{voucher_id}`: Treffer bestätigen oder verwerfen.
    /// 404 `match_not_open`, wenn es dazu keinen offenen Treffer mehr gibt.
    func belegEntscheiden(rechnungId: Int, belegId: String, _ entscheidung: BelegEntscheidung) async throws -> RechnungDetailDTO {
        struct Rumpf: Encodable, Sendable { let decision: String }
        return try await anfrage(
            "PUT", "/api/v1/invoices/\(rechnungId)/matches/\(Self.segment(belegId))",
            rumpf: Rumpf(decision: entscheidung.rawValue))
    }

    /// `GET /api/v1/sevdesk/status`
    func sevdeskStand() async throws -> SevdeskStandDTO {
        try await anfrage("GET", "/api/v1/sevdesk/status")
    }

    /// `POST /api/v1/sevdesk/refresh`: ruft den Belegabzug neu ab. Ein gescheiterter Abruf ist 200 mit `ok: false`.
    func sevdeskAbrufen() async throws -> SevdeskAbrufDTO {
        try await anfrage("POST", "/api/v1/sevdesk/refresh")
    }

    // Empfänger (Bereich `recipients`, Vorschlag zusätzlich `recipient_suggestions`)

    /// `GET /api/v1/recipients`
    func empfaenger(_ abfrage: EmpfaengerAbfrage) async throws -> EmpfaengerListeDTO {
        try await anfrage("GET", "/api/v1/recipients", query: abfrage.queryItems)
    }

    /// `PUT /api/v1/paperless/{id}/recipient`. `nil` entfernt den Empfänger (`{"recipient": null}`).
    /// 422 `invalid_recipient`, wenn die Bezeichnung keine Auswahl in Paperless ist.
    func empfaengerSetzen(paperlessId: Int, _ empfaenger: String?) async throws -> EmpfaengerGesetztDTO {
        struct Rumpf: Encodable, Sendable {
            let recipient: String?
            func encode(to encoder: any Encoder) throws {
                var c = encoder.container(keyedBy: Schluessel.self)
                try c.encode(recipient, forKey: Schluessel("recipient"))
            }
        }
        return try await anfrage("PUT", "/api/v1/paperless/\(paperlessId)/recipient", rumpf: Rumpf(recipient: empfaenger))
    }

    /// `POST /api/v1/paperless/{id}/recipient/suggestion`: fordert einen KI-Vorschlag an. Je nach
    /// Sicherheit wendet Lector ihn gleich an (wie das Web).
    func empfaengerVorschlag(paperlessId: Int) async throws -> EmpfaengerKIErgebnisDTO {
        try await anfrage("POST", "/api/v1/paperless/\(paperlessId)/recipient/suggestion")
    }
}
