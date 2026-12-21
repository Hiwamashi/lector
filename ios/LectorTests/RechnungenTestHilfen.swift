import Foundation
@testable import Lector

/// Beispielantworten der Rechnungsbereiche (Liste, Detail, Ausgänge) für die Tests von Gruppe 4.
enum RechnungenHilfen {
    static func zeile(
        _ id: Int, paid: Bool = false, titel: String = "Rechnung", giro: String = "ready", sevdesk: String = "none"
    ) -> String {
        #"{"id":\#(id),"paperless_id":\#(1000 + id),"title":"\#(titel) \#(id)","correspondent":"Beispiel GmbH","amount":119.0,"currency":"EUR","document_date":"2026-11-30T00:00:00Z","giro_status":"\#(giro)","sevdesk_status":"\#(sevdesk)","paid":\#(paid),"sevdesk":null}"#
    }

    static func liste(_ ids: [Int], truncated: Bool = false, offset: Int = 0, paid: Set<Int> = []) -> AttrappenAntwort {
        let zeilen = ids.map { zeile($0, paid: paid.contains($0)) }.joined(separator: ",")
        return .json(#"{"invoices":[\#(zeilen)],"limit":100,"truncated":\#(truncated),"offset":\#(offset)}"#)
    }

    static let epc = "BCD\\n002\\n1\\nSCT\\n\\nBeispiel GmbH\\nDE89370400440532013000\\nEUR119.00\\n\\n\\nBeispielzweck"

    /// Detail einer Rechnung. `epc: false` ohne EPC-Text (ungültige Zahldaten).
    static func detail(
        _ id: Int = 37, paid: Bool = false, giro: String = "ready", epc mitEpc: Bool = true, sevdesk: String = "none",
        iban: String = "DE89370400440532013000", voucher: String? = nil, hart: String? = nil,
        gruende: [String] = [], kandidaten: Bool = false, mitSevdesk: Bool = true
    ) -> String {
        let hartText = hart.map { "\"\($0)\"" } ?? "null"
        let gruendeText = "[" + gruende.map { "\"\($0)\"" }.joined(separator: ",") + "]"
        let sev = mitSevdesk
            ? #"{"context":{"bucket":"it","confidence":0.9,"source":"llm","detail":"Beispiel"},"match":{"state":"possible_duplicate","voucher_id":"V1","score":0.8},"blockers":{"hard":\#(hartText),"reasons":\#(gruendeText)}}"#
            : "null"
        let kand = kandidaten
            ? #"[{"voucher_id":"V1","date":"2026-11-29","supplier":"Beispiel GmbH","amount":119.0,"currency":"EUR","score":0.8,"url":"https://sevdesk.example/V1"}]"#
            : "null"
        return #"{"id":\#(id),"paperless_id":\#(1000 + id),"title":"Rechnung \#(id)","correspondent":"Beispiel GmbH","amount":119.0,"currency":"EUR","document_date":"2026-11-30T00:00:00Z","giro_status":"\#(giro)","sevdesk_status":"\#(sevdesk)","paid":\#(paid),"sevdesk":\#(sev),"creditor_name":"Beispiel GmbH","iban":"\#(iban)","bic":null,"purpose":"Beispielzweck","epc_payload":\#(mitEpc ? "\"" + epc + "\"" : "null"),"sevdesk_voucher_id":\#(voucher.map { "\"\($0)\"" } ?? "null"),"review_reason":null,"error_message":null,"candidates":\#(kand)}"#
    }

    static func ausgang(_ status: String, message: String = "Meldung", reasons: [String] = [], voucher: String? = nil, invoice: String) -> AttrappenAntwort {
        let gruende = "[" + reasons.map { "\"\($0)\"" }.joined(separator: ",") + "]"
        let beleg = voucher.map { "\"\($0)\"" } ?? "null"
        return .json(#"{"outcome":{"status":"\#(status)","message":"\#(message)","reasons":\#(gruende),"voucher_id":\#(beleg)},"invoice":\#(invoice)}"#)
    }

    static let alleFunktionen = AttrappenAntwort.json(
        #"{"archive":true,"invoices":true,"recipients":true,"recipient_suggestions":true,"sevdesk":true}"#)
}
