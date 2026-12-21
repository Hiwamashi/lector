import Foundation

// Abbild der Alltagsendpunkte (`feature-documentation/app-schnittstelle.md`). Schlüssel kommen als
// snake_case und werden von `JSONKodierung` in camelCase gelesen; Datumswerte ohne Zeit sind
// `Kalendertag`, Zeitpunkte `Date`. Rumpf-Typen der Anfragen schreiben ihre Schlüssel selbst
// (siehe `Schluessel`).

// MARK: - Funktionsauskunft

/// `GET /api/v1/features`. Unbekannte Schlüssel ignoriert die App, fehlende gelten als `false`.
struct FunktionenDTO: Decodable, Equatable, Sendable {
    let archive: Bool
    let invoices: Bool
    let recipients: Bool
    let recipientSuggestions: Bool
    let sevdesk: Bool

    static let keine = FunktionenDTO(archive: false, invoices: false, recipients: false, recipientSuggestions: false, sevdesk: false)

    init(archive: Bool, invoices: Bool, recipients: Bool, recipientSuggestions: Bool, sevdesk: Bool) {
        self.archive = archive
        self.invoices = invoices
        self.recipients = recipients
        self.recipientSuggestions = recipientSuggestions
        self.sevdesk = sevdesk
    }

    init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: Schluessel.self)
        func lesen(_ name: String) -> Bool { (try? c.decodeIfPresent(Bool.self, forKey: Schluessel(name))) ?? false }
        archive = lesen("archive")
        invoices = lesen("invoices")
        recipients = lesen("recipients")
        recipientSuggestions = lesen("recipientSuggestions")
        sevdesk = lesen("sevdesk")
    }
}

// MARK: - Stammdaten und Archiv

/// `{ "id", "name" }` der Stammdatenlisten.
struct NameDTO: Decodable, Equatable, Hashable, Sendable, Identifiable {
    let id: Int
    let name: String
}

/// `GET /api/v1/masterdata`
struct StammdatenDTO: Decodable, Equatable, Sendable {
    let correspondents: [NameDTO]
    let documentTypes: [NameDTO]
    let tags: [NameDTO]
}

/// Zeile der Archivliste.
struct ArchivZeileDTO: Decodable, Equatable, Sendable, Identifiable {
    let paperlessId: Int
    let title: String
    let correspondent: String?
    let documentType: String?
    let tags: [String]
    let documentDate: Kalendertag?
    /// Kennung des Lector-Vorgangs, `nil` ohne Vorgang.
    let lectorDocumentId: Int?

    var id: Int { paperlessId }
}

/// Die wirksamen Filter der Archivliste (`from`/`to` heißen hier `von`/`bis`).
struct ArchivFilterDTO: Decodable, Equatable, Sendable {
    let q: String?
    let correspondent: Int?
    let documentType: Int?
    let tagIds: [Int]
    let von: Kalendertag?
    let bis: Kalendertag?
    let sort: String

    init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: Schluessel.self)
        q = try c.decodeIfPresent(String.self, forKey: Schluessel("q"))
        correspondent = try c.decodeIfPresent(Int.self, forKey: Schluessel("correspondent"))
        documentType = try c.decodeIfPresent(Int.self, forKey: Schluessel("documentType"))
        tagIds = try c.decodeIfPresent([Int].self, forKey: Schluessel("tagIds")) ?? []
        von = try c.decodeIfPresent(Kalendertag.self, forKey: Schluessel("from"))
        bis = try c.decodeIfPresent(Kalendertag.self, forKey: Schluessel("to"))
        sort = try c.decode(String.self, forKey: Schluessel("sort"))
    }
}

/// `GET /api/v1/archive`
struct ArchivDTO: Decodable, Equatable, Sendable {
    let rows: [ArchivZeileDTO]
    let count: Int
    let page: Int
    let totalPages: Int
    let filters: ArchivFilterDTO
}

// MARK: - Dokumentansicht

struct FeldDTO: Decodable, Equatable, Sendable {
    let name: String
    let value: String
}

struct NotizDTO: Decodable, Equatable, Sendable {
    /// Kann fehlen; für Listen `listenId` nehmen.
    let id: Int?
    let text: String
    let author: String?
    let created: Date?

    var listenId: String { "\(id.map(String.init) ?? "-")|\(created?.timeIntervalSince1970 ?? 0)|\(text)" }
}

/// Bearbeitbarer Stand der Kernfelder (`metadata`). Beim Speichern geht er unverändert als `orig`
/// zurück; alle sechs Felder stehen dann im Rumpf, auch leere als `null`.
struct MetadatenDTO: Codable, Equatable, Sendable {
    var title: String
    var created: Kalendertag?
    var correspondent: String?
    var documentType: String?
    var tagIds: [Int]
    var asn: Int?
}

extension MetadatenDTO {
    init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: Schluessel.self)
        title = try c.decode(String.self, forKey: Schluessel("title"))
        created = try c.decodeIfPresent(Kalendertag.self, forKey: Schluessel("created"))
        correspondent = try c.decodeIfPresent(String.self, forKey: Schluessel("correspondent"))
        documentType = try c.decodeIfPresent(String.self, forKey: Schluessel("documentType"))
        tagIds = try c.decodeIfPresent([Int].self, forKey: Schluessel("tagIds")) ?? []
        asn = try c.decodeIfPresent(Int.self, forKey: Schluessel("asn"))
    }

    func encode(to encoder: any Encoder) throws {
        var c = encoder.container(keyedBy: Schluessel.self)
        try c.encode(title, forKey: Schluessel("title"))
        try c.encode(created, forKey: Schluessel("created"))
        try c.encode(correspondent, forKey: Schluessel("correspondent"))
        try c.encode(documentType, forKey: Schluessel("document_type"))
        try c.encode(tagIds, forKey: Schluessel("tag_ids"))
        try c.encode(asn, forKey: Schluessel("asn"))
    }
}

/// `recipient` der Dokumentansicht.
struct EmpfaengerStandDTO: Decodable, Equatable, Sendable {
    let fieldPresent: Bool
    let options: [String]
    let current: String?
}

/// `GET /api/v1/paperless/{id}` und Antwort von PATCH und `POST …/notes`.
struct PaperlessDokumentDTO: Decodable, Equatable, Sendable, Identifiable {
    let paperlessId: Int
    let title: String
    let correspondent: String?
    let documentType: String?
    let created: Kalendertag?
    let added: Kalendertag?
    let archiveSerialNumber: Int?
    let pageCount: Int?
    let tags: [String]
    let customFields: [FeldDTO]
    let notes: [NotizDTO]
    /// Änderungszeitpunkt aus Paperless; geht beim Speichern unverändert zurück (Konfliktschutz).
    let modified: String?
    let metadata: MetadatenDTO
    let recipient: EmpfaengerStandDTO
    /// Kennung der Rechnung in Lector, falls das Dokument eine ist.
    let invoiceId: Int?
    let lectorDocumentId: Int?

    var id: Int { paperlessId }
}

// MARK: - Dokument ändern (Anfragen)

/// `changes` des PATCH: nur gesetzte Felder gehen hinaus. Je Feld heißt `nil` „unverändert“
/// (Schlüssel fehlt) und `.some(nil)` „leeren“ (`null`).
struct MetadatenAenderung: Encodable, Equatable, Sendable {
    var title: String??
    var created: Kalendertag??
    var correspondent: String??
    var documentType: String??
    var tagIds: [Int]?
    /// Namen neuer Tags; der Dienst legt sie nur mit `confirm_new` an.
    var newTags: [String]?
    var asn: Int??

    init() {}

    var istLeer: Bool {
        title == nil && created == nil && correspondent == nil && documentType == nil && tagIds == nil
            && newTags == nil && asn == nil
    }

    func encode(to encoder: any Encoder) throws {
        var c = encoder.container(keyedBy: Schluessel.self)
        if let title { try c.encode(title, forKey: Schluessel("title")) }
        if let created { try c.encode(created, forKey: Schluessel("created")) }
        if let correspondent { try c.encode(correspondent, forKey: Schluessel("correspondent")) }
        if let documentType { try c.encode(documentType, forKey: Schluessel("document_type")) }
        if let tagIds { try c.encode(tagIds, forKey: Schluessel("tag_ids")) }
        if let newTags { try c.encode(newTags, forKey: Schluessel("new_tags")) }
        if let asn { try c.encode(asn, forKey: Schluessel("asn")) }
    }
}

/// Rumpf von `PATCH /api/v1/paperless/{id}`.
struct MetadatenSpeichernAnfrage: Encodable, Equatable, Sendable {
    /// `modified` der letzten Dokumentansicht.
    let modified: String?
    /// `metadata` der letzten Dokumentansicht.
    let orig: MetadatenDTO
    let changes: MetadatenAenderung
    /// `true` nach der Rückfrage zu neuen Stammdaten.
    let confirmNew: Bool

    func encode(to encoder: any Encoder) throws {
        var c = encoder.container(keyedBy: Schluessel.self)
        try c.encode(modified, forKey: Schluessel("modified"))
        try c.encode(orig, forKey: Schluessel("orig"))
        try c.encode(changes, forKey: Schluessel("changes"))
        try c.encode(confirmNew, forKey: Schluessel("confirm_new"))
    }
}

// MARK: - Rechnungen

struct RechnungKontextDTO: Decodable, Equatable, Sendable {
    /// `it`, `unsure`, `not_it` oder `unknown`.
    let bucket: String
    let confidence: Double?
    let source: String
    let detail: String?
}

struct RechnungAbgleichDTO: Decodable, Equatable, Sendable {
    /// `unavailable`, `in_sevdesk`, `missing_in_sevdesk`, `possible_duplicate`, `no_amount` oder `no_match`.
    let state: String
    let voucherId: String?
    let score: Double?
}

struct RechnungSperrenDTO: Decodable, Equatable, Sendable {
    /// Harte Sperre (Text) oder `nil`.
    let hard: String?
    /// Rückfragegründe.
    let reasons: [String]
}

/// `sevdesk` einer Rechnung; `nil` ohne den Bereich `sevdesk`.
struct RechnungSevdeskDTO: Decodable, Equatable, Sendable {
    let context: RechnungKontextDTO
    let match: RechnungAbgleichDTO
    let blockers: RechnungSperrenDTO
}

/// Zeile der Rechnungsliste.
struct RechnungDTO: Decodable, Equatable, Sendable, Identifiable {
    let id: Int
    let paperlessId: Int
    let title: String?
    let correspondent: String?
    let amount: Double?
    let currency: String
    let documentDate: Date?
    /// `none`, `ready`, `edited` oder `failed`.
    let giroStatus: String
    /// `none`, `queued`, `exporting`, `exported`, `failed`, `uncertain`, `review` oder `dismissed`.
    let sevdeskStatus: String
    let paid: Bool
    let sevdesk: RechnungSevdeskDTO?
}

/// `GET /api/v1/invoices`
struct RechnungListeDTO: Decodable, Equatable, Sendable {
    let invoices: [RechnungDTO]
    let limit: Int
    /// `true`, wenn nach dieser Seite weitere Rechnungen folgen.
    let truncated: Bool
    /// Neu mit `ios-alltag`; fehlt bei älteren Diensten.
    let offset: Int?
}

/// Offener ähnlicher Beleg in SevDesk; Beleg-Angaben sind `nil`, wenn er nicht (mehr) im Abzug steht.
struct RechnungKandidatDTO: Decodable, Equatable, Sendable, Identifiable {
    let voucherId: String
    let date: String?
    let supplier: String?
    let amount: Double?
    let currency: String?
    let score: Double?
    let url: String

    var id: String { voucherId }
}

/// `GET /api/v1/invoices/{id}` und Antwort der Änderungen an einer Rechnung.
struct RechnungDetailDTO: Decodable, Equatable, Sendable, Identifiable {
    let id: Int
    let paperlessId: Int
    let title: String?
    let correspondent: String?
    let amount: Double?
    let currency: String
    let documentDate: Date?
    let giroStatus: String
    let sevdeskStatus: String
    let paid: Bool
    let sevdesk: RechnungSevdeskDTO?
    let creditorName: String?
    let iban: String?
    let bic: String?
    let purpose: String?
    /// EPC-Text des GiroCodes; nur bei gültiger IBAN, Empfängername und Betrag.
    let epcPayload: String?
    let sevdeskVoucherId: String?
    let reviewReason: String?
    let errorMessage: String?
    /// Nur mit dem Bereich `sevdesk`.
    let candidates: [RechnungKandidatDTO]?

    /// Die Listenzeile zu diesem Stand (zum Ersetzen in der Liste).
    var alsZeile: RechnungDTO {
        RechnungDTO(
            id: id, paperlessId: paperlessId, title: title, correspondent: correspondent, amount: amount,
            currency: currency, documentDate: documentDate, giroStatus: giroStatus, sevdeskStatus: sevdeskStatus,
            paid: paid, sevdesk: sevdesk)
    }
}

/// Ausgang eines Exports. Auch Sperre, Rückfrage und Fehlschlag sind Antworten mit 200.
struct ExportAusgangDTO: Decodable, Equatable, Sendable {
    /// `exported`, `blocked`, `needs_confirmation`, `failed`, `uncertain` oder `skipped`.
    let status: String
    let message: String
    let reasons: [String]
    let voucherId: String?

    var art: ExportArt? { ExportArt(rawValue: status) }
}

enum ExportArt: String, Sendable {
    case exportiert = "exported"
    case gesperrt = "blocked"
    case rueckfrage = "needs_confirmation"
    case fehlgeschlagen = "failed"
    case unklar = "uncertain"
    case uebersprungen = "skipped"
}

/// `POST /api/v1/invoices/{id}/export`
struct ExportErgebnisDTO: Decodable, Equatable, Sendable {
    let outcome: ExportAusgangDTO
    let invoice: RechnungDetailDTO
}

/// `GET /api/v1/sevdesk/status`
struct SevdeskStandDTO: Decodable, Equatable, Sendable {
    let lastSuccessAt: Date?
    let lastError: String?
    let lastErrorAt: Date?
}

/// `POST /api/v1/sevdesk/refresh`: Stand plus `ok` (`false`, wenn der Abruf scheiterte).
struct SevdeskAbrufDTO: Decodable, Equatable, Sendable {
    let ok: Bool
    let lastSuccessAt: Date?
    let lastError: String?
    let lastErrorAt: Date?

    var stand: SevdeskStandDTO { SevdeskStandDTO(lastSuccessAt: lastSuccessAt, lastError: lastError, lastErrorAt: lastErrorAt) }
}

/// Rumpf von `PUT /api/v1/invoices/{id}/payment`. Fehlende oder leere Felder löscht der Dienst;
/// alle fünf Schlüssel stehen immer im Rumpf.
struct ZahldatenAnfrage: Encodable, Equatable, Sendable {
    var creditorName: String?
    var iban: String?
    var bic: String?
    var amount: Double?
    var purpose: String?

    func encode(to encoder: any Encoder) throws {
        var c = encoder.container(keyedBy: Schluessel.self)
        try c.encode(creditorName, forKey: Schluessel("creditor_name"))
        try c.encode(iban, forKey: Schluessel("iban"))
        try c.encode(bic, forKey: Schluessel("bic"))
        try c.encode(amount, forKey: Schluessel("amount"))
        try c.encode(purpose, forKey: Schluessel("purpose"))
    }
}

/// `decision` von `PUT /api/v1/invoices/{id}/matches/{voucher_id}`.
enum BelegEntscheidung: String, Sendable {
    case bestaetigen = "confirm"
    case verwerfen = "reject"
}

// MARK: - Empfänger

/// Zwischengespeicherter KI-Vorschlag in der Empfängerliste.
struct EmpfaengerVorschlagDTO: Decodable, Equatable, Sendable {
    let label: String?
    let confidence: Double?
    let reasoning: String?
    /// z. B. `pending`; Rohwert des Dienstes.
    let status: String
}

struct EmpfaengerZeileDTO: Decodable, Equatable, Sendable, Identifiable {
    let paperlessId: Int
    let title: String
    let correspondent: String?
    let documentDate: Kalendertag?
    let currentRecipient: String?
    let suggestion: EmpfaengerVorschlagDTO?

    var id: Int { paperlessId }
}

/// `GET /api/v1/recipients`
struct EmpfaengerListeDTO: Decodable, Equatable, Sendable {
    let rows: [EmpfaengerZeileDTO]
    /// Wählbare Bezeichnungen aus Paperless.
    let options: [String]
    let fieldPresent: Bool
    let count: Int
    let page: Int
    let totalPages: Int
}

/// `PUT /api/v1/paperless/{id}/recipient`
struct EmpfaengerGesetztDTO: Decodable, Equatable, Sendable {
    let paperlessId: Int
    let recipient: String?
}

/// Frisch angeforderter KI-Vorschlag.
struct EmpfaengerKIVorschlagDTO: Decodable, Equatable, Sendable {
    let label: String?
    let confidence: Double
    let reasoning: String?
    let itProbability: Double?
}

/// `POST /api/v1/paperless/{id}/recipient/suggestion`; `suggestion` ist `nil` ohne Vorschlag.
struct EmpfaengerKIErgebnisDTO: Decodable, Equatable, Sendable {
    let suggestion: EmpfaengerKIVorschlagDTO?
}
