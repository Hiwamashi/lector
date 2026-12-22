import Foundation
@testable import Lector

/// Beispielantworten aus `feature-documentation/app-schnittstelle.md` für die Tests der Alltagsbereiche.
/// Andere Test-Dateien dürfen sie wiederverwenden.
enum AlltagDekodierung {
    static let metadatenJSON = #"{"title":"Beispieltitel","created":"2026-11-30","correspondent":"Beispiel GmbH","document_type":"Rechnung","tag_ids":[5],"asn":null}"#

    static let metadaten = MetadatenDTO(
        title: "Beispieltitel", created: Kalendertag(iso: "2026-11-30"), correspondent: "Beispiel GmbH",
        documentType: "Rechnung", tagIds: [5], asn: nil)

    static let dokumentJSON = #"""
    {"paperless_id":1234,"title":"Beispieltitel","correspondent":"Beispiel GmbH","document_type":"Rechnung",
     "created":"2026-11-30","added":"2026-12-01","archive_serial_number":null,"page_count":2,"tags":["Steuer"],
     "custom_fields":[{"name":"Beispielfeld","value":"Beispielwert"}],
     "notes":[{"id":7,"text":"Beispielnotiz","author":"sascha","created":"2026-12-02T09:00:00Z"}],
     "modified":"2026-12-02T09:00:00.123456Z","metadata":\#(metadatenJSON),
     "recipient":{"field_present":true,"options":["Max Mustermann"],"current":null},
     "invoice_id":null,"lector_document_id":42}
    """#

    static let rechnungDetailJSON = #"""
    {"id":37,"paperless_id":1234,"title":"Beispieltitel","correspondent":"Beispiel GmbH","amount":119.0,"currency":"EUR",
     "document_date":"2026-11-30T00:00:00Z","giro_status":"ready","sevdesk_status":"none","paid":false,
     "sevdesk":{"context":{"bucket":"it","confidence":0.9,"source":"llm","detail":"Beispiel"},
                "match":{"state":"possible_duplicate","voucher_id":"V1","score":0.8},
                "blockers":{"hard":null,"reasons":["Beispielgrund"]}},
     "creditor_name":"Beispiel GmbH","iban":"DE00000000000000000000","bic":null,"purpose":"Beispielzweck",
     "epc_payload":"BCD\n002\n1\nSCT\n\nBeispiel GmbH\nDE00000000000000000000\nEUR119.00\n\n\nBeispielzweck",
     "sevdesk_voucher_id":null,"review_reason":null,"error_message":null,
     "candidates":[{"voucher_id":"V1","date":"2026-11-29","supplier":"Beispiel GmbH","amount":119.0,"currency":"EUR","score":0.8,"url":"https://sevdesk.example/V1"}]}
    """#
}
