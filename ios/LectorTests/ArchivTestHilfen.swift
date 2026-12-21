import Foundation
@testable import Lector

/// Bausteine für die Tests von Archiv, Dokumentansicht und Bearbeiten.
enum ArchivTestHilfen {
    static func zeile(_ id: Int, titel: String? = nil) -> String {
        #"{"paperless_id":\#(id),"title":"\#(titel ?? "Titel \(id)")","correspondent":null,"document_type":null,"tags":[],"document_date":"2026-11-30","lector_document_id":null}"#
    }

    static func archiv(ids: [Int], count: Int? = nil, page: Int = 1, totalPages: Int = 1) -> AttrappenAntwort {
        let zeilen = ids.map { zeile($0) }.joined(separator: ",")
        return .json(#"{"rows":[\#(zeilen)],"count":\#(count ?? ids.count),"page":\#(page),"total_pages":\#(totalPages),"filters":{"q":null,"correspondent":null,"document_type":null,"tag_ids":[],"from":null,"to":null,"sort":"-created"}}"#)
    }

    static let stammdaten = #"{"correspondents":[{"id":1,"name":"Beispiel GmbH"},{"id":2,"name":"Stadtwerke"}],"document_types":[{"id":1,"name":"Rechnung"}],"tags":[{"id":5,"name":"Steuer"},{"id":6,"name":"Strom"}]}"#

    static func dokument(
        id: Int = 1234, titel: String = "Beispieltitel", created: String = "2026-11-30",
        modified: String = "2026-12-02T09:00:00.123456Z", korrespondent: String? = "Beispiel GmbH",
        tagIds: [Int] = [5], asn: Int? = nil, notizen: String = "[]"
    ) -> String {
        let k = korrespondent.map { "\"\($0)\"" } ?? "null"
        let a = asn.map(String.init) ?? "null"
        return #"""
        {"paperless_id":\#(id),"title":"\#(titel)","correspondent":\#(k),"document_type":"Rechnung",
         "created":"\#(created)","added":"2026-12-01","archive_serial_number":\#(a),"page_count":2,"tags":["Steuer"],
         "custom_fields":[],"notes":\#(notizen),"modified":"\#(modified)",
         "metadata":{"title":"\#(titel)","created":"\#(created)","correspondent":\#(k),"document_type":"Rechnung","tag_ids":[\#(tagIds.map(String.init).joined(separator: ","))],"asn":\#(a)},
         "recipient":{"field_present":false,"options":[],"current":null},"invoice_id":null,"lector_document_id":null}
        """#
    }

    static func dto(_ json: String) throws -> PaperlessDokumentDTO {
        try JSONKodierung.decoder().decode(PaperlessDokumentDTO.self, from: Data(json.utf8))
    }

    static func fehler(_ status: Int, _ code: String, details: String) -> AttrappenAntwort {
        .json(status, #"{"error":{"code":"\#(code)","message":"Meldung des Dienstes","details":\#(details)}}"#)
    }

    /// JSON-Rumpf einer Anfrage als Wörterbuch.
    static func rumpf(_ request: URLRequest) -> [String: Any] {
        (request.httpBody.flatMap { try? JSONSerialization.jsonObject(with: $0) }) as? [String: Any] ?? [:]
    }

    static func abfrage(_ request: URLRequest) -> [URLQueryItem] {
        request.url.flatMap { URLComponents(url: $0, resolvingAgainstBaseURL: false)?.queryItems } ?? []
    }

    /// Eine Zentrale ohne Verbindung: Meldungen gehen per `verteilen` ein.
    @MainActor
    static func zentrale(_ client: APIClient) -> LiveZentrale {
        LiveZentrale(strom: EreignisStrom(client: client, quelle: StromQuelleAttrappe([]), pause: PausenProtokoll().pause))
    }
}
