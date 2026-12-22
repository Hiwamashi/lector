import Foundation
import Testing
@testable import Lector

@Suite("Alltags-DTOs: Dekodieren der Beispiele aus app-schnittstelle.md")
struct AlltagDekodierungTests {
    private func lesen<T: Decodable>(_ typ: T.Type, _ json: String) throws -> T {
        try JSONKodierung.decoder().decode(typ, from: Data(json.utf8))
    }

    @Test("Funktionsauskunft: unbekannte Schlüssel entfallen, fehlende gelten als false")
    func funktionen() throws {
        let voll = try lesen(FunktionenDTO.self, #"{"archive":true,"invoices":true,"recipients":false,"recipient_suggestions":false,"sevdesk":true,"neu":true}"#)
        #expect(voll == FunktionenDTO(archive: true, invoices: true, recipients: false, recipientSuggestions: false, sevdesk: true))
        let leer = try lesen(FunktionenDTO.self, #"{"archive":true}"#)
        #expect(leer == FunktionenDTO(archive: true, invoices: false, recipients: false, recipientSuggestions: false, sevdesk: false))
        #expect(try lesen(FunktionenDTO.self, "{}") == .keine)
    }

    @Test("Archivliste mit Filtern (from/to) und Kalendertagen")
    func archiv() throws {
        let archiv = try lesen(ArchivDTO.self, #"""
        {"rows":[{"paperless_id":1234,"title":"Beispieltitel","correspondent":"Beispiel GmbH","document_type":"Rechnung",
                  "tags":["Steuer"],"document_date":"2026-11-30","lector_document_id":42},
                 {"paperless_id":5,"title":"Ohne","correspondent":null,"document_type":null,"tags":[],"document_date":null,"lector_document_id":null}],
         "count":1653,"page":1,"total_pages":34,
         "filters":{"q":null,"correspondent":null,"document_type":3,"tag_ids":[1,2],"from":"2026-01-01","to":"2026-12-31","sort":"-created"}}
        """#)
        #expect(archiv.count == 1653)
        #expect(archiv.totalPages == 34)
        #expect(archiv.rows[0].id == 1234)
        #expect(archiv.rows[0].documentDate == Kalendertag(jahr: 2026, monat: 11, tag: 30))
        #expect(archiv.rows[0].lectorDocumentId == 42)
        #expect(archiv.rows[1].documentDate == nil)
        #expect(archiv.filters.documentType == 3)
        #expect(archiv.filters.tagIds == [1, 2])
        #expect(archiv.filters.von == Kalendertag(iso: "2026-01-01"))
        #expect(archiv.filters.bis == Kalendertag(iso: "2026-12-31"))
        #expect(archiv.filters.sort == "-created")
    }

    @Test("Stammdaten")
    func stammdaten() throws {
        let s = try lesen(StammdatenDTO.self, #"{"correspondents":[{"id":1,"name":"A"}],"document_types":[{"id":2,"name":"B"}],"tags":[{"id":3,"name":"C"},{"id":4,"name":"D"}]}"#)
        #expect(s.correspondents == [NameDTO(id: 1, name: "A")])
        #expect(s.documentTypes.first?.name == "B")
        #expect(s.tags.map(\.id) == [3, 4])
    }

    @Test("Dokumentansicht")
    func dokument() throws {
        let d = try lesen(PaperlessDokumentDTO.self, AlltagDekodierung.dokumentJSON)
        #expect(d.paperlessId == 1234)
        #expect(d.created == Kalendertag(iso: "2026-11-30"))
        #expect(d.added == Kalendertag(iso: "2026-12-01"))
        #expect(d.archiveSerialNumber == nil)
        #expect(d.pageCount == 2)
        #expect(d.customFields == [FeldDTO(name: "Beispielfeld", value: "Beispielwert")])
        #expect(d.notes.first?.id == 7)
        #expect(d.notes.first?.author == "sascha")
        #expect(d.notes.first?.created == JSONKodierung.datum(aus: "2026-12-02T09:00:00Z"))
        #expect(d.modified == "2026-12-02T09:00:00.123456Z")
        #expect(d.metadata == AlltagDekodierung.metadaten)
        #expect(d.recipient == EmpfaengerStandDTO(fieldPresent: true, options: ["Max Mustermann"], current: nil))
        #expect(d.invoiceId == nil)
        #expect(d.lectorDocumentId == 42)
    }

    @Test("Rechnungsliste mit und ohne offset, ohne und mit SevDesk")
    func rechnungsliste() throws {
        let alt = try lesen(RechnungListeDTO.self, #"""
        {"invoices":[{"id":37,"paperless_id":1234,"title":"T","correspondent":null,"amount":119.0,"currency":"EUR",
                      "document_date":"2026-11-30T00:00:00Z","giro_status":"ready","sevdesk_status":"none","paid":false,"sevdesk":null}],
         "limit":200,"truncated":false}
        """#)
        #expect(alt.offset == nil)
        #expect(alt.truncated == false)
        #expect(alt.invoices[0].amount == 119.0)
        #expect(alt.invoices[0].sevdesk == nil)
        #expect(alt.invoices[0].documentDate == JSONKodierung.datum(aus: "2026-11-30T00:00:00Z"))
        let neu = try lesen(RechnungListeDTO.self, #"{"invoices":[],"limit":100,"truncated":true,"offset":100}"#)
        #expect(neu.offset == 100)
        #expect(neu.truncated)
    }

    @Test("Rechnungsdetail mit SevDesk, EPC-Text und Kandidaten")
    func rechnungsdetail() throws {
        let r = try lesen(RechnungDetailDTO.self, AlltagDekodierung.rechnungDetailJSON)
        #expect(r.id == 37)
        #expect(r.epcPayload?.hasPrefix("BCD\n002\n1\nSCT") == true)
        #expect(r.iban == "DE00000000000000000000")
        #expect(r.bic == nil)
        #expect(r.sevdesk?.context.bucket == "it")
        #expect(r.sevdesk?.match.state == "possible_duplicate")
        #expect(r.sevdesk?.blockers.reasons == ["Beispielgrund"])
        #expect(r.sevdesk?.blockers.hard == nil)
        #expect(r.candidates?.first?.voucherId == "V1")
        #expect(r.candidates?.first?.id == "V1")
        #expect(r.alsZeile.id == 37)
        #expect(r.alsZeile.giroStatus == "ready")
    }

    @Test("Rechnungsdetail ohne SevDesk: sevdesk und candidates sind null")
    func rechnungOhneSevdesk() throws {
        let r = try lesen(RechnungDetailDTO.self, #"""
        {"id":1,"paperless_id":2,"title":null,"correspondent":null,"amount":null,"currency":"EUR","document_date":null,
         "giro_status":"none","sevdesk_status":"none","paid":true,"sevdesk":null,"creditor_name":null,"iban":null,"bic":null,
         "purpose":null,"epc_payload":null,"sevdesk_voucher_id":null,"review_reason":null,"error_message":null,"candidates":null}
        """#)
        #expect(r.sevdesk == nil)
        #expect(r.candidates == nil)
        #expect(r.paid)
    }

    @Test("Export-Ausgang und SevDesk-Stand")
    func export() throws {
        let json = #"{"outcome":{"status":"needs_confirmation","message":"Beispieltext","reasons":["Beispielgrund"],"voucher_id":null},"invoice":\#(AlltagDekodierung.rechnungDetailJSON)}"#
        let e = try lesen(ExportErgebnisDTO.self, json)
        #expect(e.outcome.art == .rueckfrage)
        #expect(e.outcome.reasons == ["Beispielgrund"])
        #expect(e.invoice.id == 37)
        for (roh, art) in [("exported", ExportArt.exportiert), ("blocked", .gesperrt), ("failed", .fehlgeschlagen),
                           ("uncertain", .unklar), ("skipped", .uebersprungen)] {
            let a = try lesen(ExportAusgangDTO.self, #"{"status":"\#(roh)","message":"m","reasons":[],"voucher_id":null}"#)
            #expect(a.art == art)
        }
        #expect(try lesen(ExportAusgangDTO.self, #"{"status":"neu","message":"m","reasons":[],"voucher_id":null}"#).art == nil)

        let stand = try lesen(SevdeskStandDTO.self, #"{"last_success_at":"2026-12-01T10:00:00Z","last_error":null,"last_error_at":null}"#)
        #expect(stand.lastSuccessAt != nil)
        #expect(stand.lastError == nil)
        let abruf = try lesen(SevdeskAbrufDTO.self, #"{"ok":false,"last_success_at":null,"last_error":"Timeout","last_error_at":"2026-12-02T10:00:00Z"}"#)
        #expect(!abruf.ok)
        #expect(abruf.stand.lastError == "Timeout")
    }

    @Test("Empfängerliste, Setzen und KI-Vorschlag")
    func empfaenger() throws {
        let liste = try lesen(EmpfaengerListeDTO.self, #"""
        {"rows":[{"paperless_id":1234,"title":"T","correspondent":"K","document_date":"2026-11-30","current_recipient":null,
                  "suggestion":{"label":"Max Mustermann","confidence":0.92,"reasoning":"Beispieltext","status":"pending"}},
                 {"paperless_id":5,"title":"U","correspondent":null,"document_date":null,"current_recipient":"Eva","suggestion":null}],
         "options":["Max Mustermann","Eva"],"field_present":true,"count":2,"page":1,"total_pages":1}
        """#)
        #expect(liste.rows[0].suggestion?.confidence == 0.92)
        #expect(liste.rows[0].documentDate == Kalendertag(iso: "2026-11-30"))
        #expect(liste.rows[1].suggestion == nil)
        #expect(liste.rows[1].currentRecipient == "Eva")
        #expect(liste.fieldPresent)
        #expect(liste.options.count == 2)
        let gesetzt = try lesen(EmpfaengerGesetztDTO.self, #"{"paperless_id":1234,"recipient":null}"#)
        #expect(gesetzt.paperlessId == 1234 && gesetzt.recipient == nil)
        let vorschlag = try lesen(EmpfaengerKIErgebnisDTO.self, #"{"suggestion":{"label":"Max","confidence":0.5,"reasoning":null,"it_probability":null}}"#)
        #expect(vorschlag.suggestion?.label == "Max")
        #expect(try lesen(EmpfaengerKIErgebnisDTO.self, #"{"suggestion":null}"#).suggestion == nil)
    }

    @Test("Vorgang: Paperless-Felder sind optional, damit alte Server lesbar bleiben")
    func vorgangFelder() throws {
        func vorgang(_ zusatz: String) throws -> DokumentDTO {
            try lesen(DokumentDTO.self, #"{"id":1,"original_filename":"a.pdf","status":"done","doc_type":"pdf","total_pages":1,"processed_pages":1,"attempt_count":1,"next_retry_at":null,"error_message":null,"page_limit_approved":false,"created_at":null,"started_at":null,"finished_at":null\#(zusatz)}"#)
        }
        let alt = try vorgang("")
        #expect(alt.paperlessId == nil && alt.paperlessLink == nil)
        let neu = try vorgang(#","paperless_id":1234,"paperless_link":"linked""#)
        #expect(neu.paperlessId == 1234)
        #expect(neu.paperlessLink == "linked")
        let ohneBezug = try vorgang(#","paperless_id":null,"paperless_link":null"#)
        #expect(ohneBezug.paperlessId == nil)
    }

    @Test("Kalendertag: lesen, schreiben, vergleichen, Grenzen")
    func kalendertag() throws {
        #expect(Kalendertag(iso: "2026-02-28")?.anzeige == "28.02.2026")
        #expect(Kalendertag(iso: "2026-02-30") == nil)
        #expect(Kalendertag(iso: "2024-02-29") != nil)
        #expect(Kalendertag(iso: "26-1-1") == nil)
        #expect(Kalendertag(iso: "") == nil)
        #expect(Kalendertag(iso: "2026-11-30T00:00:00Z")?.iso == "2026-11-30")
        #expect(Kalendertag(iso: "2026-01-02")! < Kalendertag(iso: "2026-01-03")!)
        #expect(Kalendertag(iso: "2025-12-31")! < Kalendertag(iso: "2026-01-01")!)
        let daten = try JSONEncoder().encode(["tag": Kalendertag(iso: "2026-03-04")!])
        #expect(String(decoding: daten, as: UTF8.self) == #"{"tag":"2026-03-04"}"#)
        #expect(throws: DecodingError.self) { try JSONDecoder().decode([String: Kalendertag].self, from: Data(#"{"t":"nope"}"#.utf8)) }
    }

    @Test("Kalendertag: Tag ohne Zeitzonenverschiebung aus Date und zurück")
    func kalendertagDatum() {
        var kalender = Calendar(identifier: .gregorian)
        kalender.timeZone = TimeZone(identifier: "Pacific/Auckland")!
        let tag = Kalendertag(jahr: 2026, monat: 12, tag: 31)!
        #expect(Kalendertag(datum: tag.datum(kalender: kalender), kalender: kalender) == tag)
    }
}
