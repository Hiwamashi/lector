#if DEBUG
import Foundation
import Synchronization

/// Zustand der Attrappe für Rechnungen und SevDesk (`/api/v1/invoices…`, `/sevdesk/…`): drei Rechnungen,
/// die „überwiesen“, Zahldaten, Export und Belegentscheidungen mitmachen (Mutex-geschützt,
/// `@unchecked Sendable` wie `UITestDienst`).
///
/// - 101 „Strom Dezember“: offen, GiroCode bereit; mit SevDesk ein möglicher Beleg `V1` und ein Rückfragegrund.
/// - 102 „Wartung Server“: offen, Zahldaten unvollständig (kein GiroCode).
/// - 103 „Miete November“: schon überwiesen.
final class UITestRechnungenStand: @unchecked Sendable {
    private struct Rechnung {
        var id: Int
        var titel: String
        var korrespondent: String
        var betrag: Double?
        var iban: String?
        var empfaenger: String?
        var zweck: String?
        var ueberwiesen = false
        var giro: String
        var sevdesk = "none"
        var beleg: String?
        var kandidatOffen = false
        var abgleich: String
        var paperlessId: Int { 5000 + id }
    }

    private struct Zustand {
        var rechnungen: [Rechnung] = [
            Rechnung(
                id: 103, titel: "Miete November", korrespondent: "Hausverwaltung Nord", betrag: 950, iban: "DE89370400440532013000",
                empfaenger: "Hausverwaltung Nord", zweck: "Miete November", ueberwiesen: true, giro: "ready", abgleich: "no_match"),
            Rechnung(
                id: 102, titel: "Wartung Server", korrespondent: "Server Service GmbH", betrag: 240.5, iban: "DE00", empfaenger: nil,
                zweck: nil, giro: "failed", abgleich: "no_match"),
            Rechnung(
                id: 101, titel: "Strom Dezember", korrespondent: "Stadtwerke Beispiel", betrag: 119, iban: "DE89370400440532013000",
                empfaenger: "Stadtwerke Beispiel", zweck: "Strom Dezember", giro: "ready", kandidatOffen: true,
                abgleich: "possible_duplicate"),
        ]
        var abrufe = 0
    }

    private let zustand = Mutex(Zustand())

    init() {}

    // MARK: JSON

    private static func text(_ wert: String?) -> String {
        guard let wert else { return "null" }
        let kodiert = (try? JSONSerialization.data(withJSONObject: [wert], options: [.fragmentsAllowed])).flatMap { String(data: $0, encoding: .utf8) }
        return kodiert.map { String($0.dropFirst().dropLast()) } ?? "null"
    }

    private static func zahl(_ wert: Double?) -> String { wert.map { String($0) } ?? "null" }

    private static func epc(_ r: Rechnung) -> String? {
        guard r.giro != "failed", let name = r.empfaenger, let iban = r.iban, let betrag = r.betrag else { return nil }
        return "BCD\n002\n1\nSCT\n\n\(name)\n\(iban)\nEUR\(String(format: "%.2f", betrag))\n\n\n\(r.zweck ?? "")"
    }

    private static func sevdesk(_ r: Rechnung) -> String {
        let gruende = r.sevdesk == "exported" ? "[]" : #"["Betrag über 100 Euro"]"#
        return #"{"context":{"bucket":"it","confidence":0.9,"source":"llm","detail":"Beispiel"},"match":{"state":"\#(r.abgleich)","voucher_id":\#(text(r.beleg ?? (r.kandidatOffen ? "V1" : nil))),"score":\#(r.kandidatOffen ? "0.8" : "null")},"blockers":{"hard":null,"reasons":\#(gruende)}}"#
    }

    private static func zeile(_ r: Rechnung, mitSevdesk: Bool) -> String {
        let sev = mitSevdesk ? sevdesk(r) : "null"
        return #"{"id":\#(r.id),"paperless_id":\#(r.paperlessId),"title":\#(text(r.titel)),"correspondent":\#(text(r.korrespondent)),"amount":\#(zahl(r.betrag)),"currency":"EUR","document_date":"2026-11-30T00:00:00Z","giro_status":"\#(r.giro)","sevdesk_status":"\#(r.sevdesk)","paid":\#(r.ueberwiesen),"sevdesk":\#(sev)"#
    }

    private static func detail(_ r: Rechnung, mitSevdesk: Bool) -> String {
        let kandidaten = r.kandidatOffen
            ? #"[{"voucher_id":"V1","date":"2026-11-29","supplier":"Stadtwerke Beispiel","amount":119.0,"currency":"EUR","score":0.8,"url":"https://sevdesk.example/V1"}]"#
            : "[]"
        return zeile(r, mitSevdesk: mitSevdesk)
            + #","creditor_name":\#(text(r.empfaenger)),"iban":\#(text(r.iban)),"bic":null,"purpose":\#(text(r.zweck)),"epc_payload":\#(text(epc(r))),"sevdesk_voucher_id":\#(text(r.sevdesk == "exported" ? r.beleg : nil)),"review_reason":null,"error_message":null,"candidates":\#(mitSevdesk ? kandidaten : "null")}"#
    }

    // MARK: Antworten

    /// `GET /api/v1/invoices` mit `q`, `open`, `sort`, `dir`, `limit`, `offset`.
    func liste(query: String, mitSevdesk: Bool) -> String {
        let parameter = Dictionary(
            URLComponents(string: "?" + query)?.queryItems?.map { ($0.name, $0.value ?? "") } ?? [],
            uniquingKeysWith: { _, neu in neu })
        let limit = max(1, min(Int(parameter["limit"] ?? "") ?? 200, 200))
        let offset = max(0, Int(parameter["offset"] ?? "") ?? 0)
        let suche = (parameter["q"] ?? "").lowercased()
        let nurOffene = parameter["open"] == "true"
        let aufsteigend = parameter["dir"] == "asc"
        var treffer = zustand.withLock { $0.rechnungen }
            .filter { (!nurOffene || !$0.ueberwiesen) && (suche.isEmpty || ($0.titel + " " + $0.korrespondent).lowercased().contains(suche)) }
        switch parameter["sort"] {
        case "title": treffer.sort { $0.titel < $1.titel }
        case "amount": treffer.sort { ($0.betrag ?? 0) < ($1.betrag ?? 0) }
        default: treffer.sort { $0.id < $1.id }
        }
        if !aufsteigend { treffer.reverse() }
        let seite = Array(treffer.dropFirst(offset).prefix(limit))
        let zeilen = seite.map { Self.zeile($0, mitSevdesk: mitSevdesk) + "}" }.joined(separator: ",")
        return #"{"invoices":[\#(zeilen)],"limit":\#(limit),"truncated":\#(treffer.count > offset + limit),"offset":\#(offset)}"#
    }

    func detail(_ id: Int, mitSevdesk: Bool) -> String? {
        zustand.withLock { $0.rechnungen.first { $0.id == id } }.map { Self.detail($0, mitSevdesk: mitSevdesk) }
    }

    /// Ändert eine Rechnung und liefert ihren neuen Stand; `nil`, wenn es sie nicht gibt.
    private func aendern(_ id: Int, mitSevdesk: Bool, _ aenderung: (inout Rechnung) -> Void) -> String? {
        zustand.withLock { stand in
            guard let index = stand.rechnungen.firstIndex(where: { $0.id == id }) else { return nil }
            aenderung(&stand.rechnungen[index])
            return Self.detail(stand.rechnungen[index], mitSevdesk: mitSevdesk)
        }
    }

    func ueberwiesen(_ id: Int, _ wert: Bool, mitSevdesk: Bool) -> String? {
        aendern(id, mitSevdesk: mitSevdesk) { $0.ueberwiesen = wert }
    }

    func zahldaten(_ id: Int, rumpf: [String: Any], mitSevdesk: Bool) -> String? {
        aendern(id, mitSevdesk: mitSevdesk) { r in
            func text(_ schluessel: String) -> String? {
                (rumpf[schluessel] as? String).flatMap { $0.isEmpty ? nil : $0 }
            }
            r.empfaenger = text("creditor_name")
            r.iban = text("iban")
            r.zweck = text("purpose")
            r.betrag = rumpf["amount"] as? Double
            let gueltig = (r.iban?.count ?? 0) >= 15 && r.empfaenger != nil && r.betrag != nil
            r.giro = gueltig ? "edited" : "failed"
        }
    }

    /// `POST …/export`: ohne `confirm` die Rückfrage, mit `confirm` der Export.
    func exportieren(_ id: Int, bestaetigt: Bool, mitSevdesk: Bool) -> String? {
        var rueckfrage = false
        let rechnung = aendern(id, mitSevdesk: mitSevdesk) { r in
            if bestaetigt || r.sevdesk == "exported" {
                r.sevdesk = "exported"
                r.beleg = "V9"
            } else {
                rueckfrage = true
            }
        }
        guard let rechnung else { return nil }
        let ausgang = rueckfrage
            ? #"{"status":"needs_confirmation","message":"Vor dem Export klären.","reasons":["Betrag über 100 Euro"],"voucher_id":null}"#
            : #"{"status":"exported","message":"Exportiert.","reasons":[],"voucher_id":"V9"}"#
        return #"{"outcome":\#(ausgang),"invoice":\#(rechnung)}"#
    }

    func entscheiden(_ id: Int, belegId: String, bestaetigen: Bool, mitSevdesk: Bool) -> String? {
        var offen = false
        let rechnung = aendern(id, mitSevdesk: mitSevdesk) { r in
            guard r.kandidatOffen, belegId == "V1" else { return }
            offen = true
            r.kandidatOffen = false
            r.abgleich = bestaetigen ? "in_sevdesk" : "no_match"
            r.beleg = bestaetigen ? "V1" : nil
        }
        return offen ? rechnung : nil
    }

    func sevdeskStand() -> String {
        #"{"last_success_at":"2026-12-20T08:00:00Z","last_error":null,"last_error_at":null}"#
    }

    func sevdeskAbrufen() -> String {
        zustand.withLock { $0.abrufe += 1 }
        return #"{"ok":true,"last_success_at":"2026-12-21T08:00:00Z","last_error":null,"last_error_at":null}"#
    }
}

extension UITestTransport {
    /// Feste Antworten für Rechnungen und SevDesk (`/api/v1/invoices…`, `/sevdesk/…`); `nil` für unbekannte Anfragen (dann antwortet die Attrappe
    /// 404 `not_found`). Hilfen: `antwort(_:_:_:)` und `fehler(_:_:_:_:)` der `UITestTransport`.
    func rechnungenAntwort(_ request: URLRequest) -> (Data, HTTPURLResponse)? {
        let stand = dienst.rechnungen
        let mitSevdesk = dienst.bereiche.contains(UITestBereich.sevdesk.rawValue)
        let methode = request.httpMethod ?? "GET"
        let teile = (request.url?.path ?? "").split(separator: "/").map(String.init)
        // api / v1 / invoices|sevdesk / …
        guard teile.count >= 3 else { return nil }
        let rumpf = (request.httpBody.flatMap { try? JSONSerialization.jsonObject(with: $0) }) as? [String: Any] ?? [:]

        func nichtGefunden() -> (Data, HTTPURLResponse) { fehler(404, "not_found", "Rechnung nicht gefunden.", request) }
        func ergebnis(_ text: String?) -> (Data, HTTPURLResponse) {
            text.map { antwort(200, $0, request) } ?? nichtGefunden()
        }

        if teile[2] == "sevdesk" {
            guard mitSevdesk, teile.count == 4 else { return nil }
            switch (methode, teile[3]) {
            case ("GET", "status"): return antwort(200, stand.sevdeskStand(), request)
            case ("POST", "refresh"): return antwort(200, stand.sevdeskAbrufen(), request)
            default: return nil
            }
        }
        guard teile[2] == "invoices" else { return nil }
        if teile.count == 3, methode == "GET" {
            return antwort(200, stand.liste(query: request.url?.query ?? "", mitSevdesk: mitSevdesk), request)
        }
        guard teile.count >= 4, let id = Int(teile[3]) else { return nil }
        switch (methode, teile.count, teile.count > 4 ? teile[4] : "") {
        case ("GET", 4, _):
            return ergebnis(stand.detail(id, mitSevdesk: mitSevdesk))
        case ("PUT", 5, "paid"):
            return ergebnis(stand.ueberwiesen(id, rumpf["paid"] as? Bool ?? false, mitSevdesk: mitSevdesk))
        case ("PUT", 5, "payment"):
            return ergebnis(stand.zahldaten(id, rumpf: rumpf, mitSevdesk: mitSevdesk))
        case ("POST", 5, "export"):
            return ergebnis(stand.exportieren(id, bestaetigt: rumpf["confirm"] as? Bool ?? false, mitSevdesk: mitSevdesk))
        case ("PUT", 6, "matches"):
            guard let beleg = teile.last?.removingPercentEncoding else { return nil }
            guard let text = stand.entscheiden(
                id, belegId: beleg, bestaetigen: rumpf["decision"] as? String == "confirm", mitSevdesk: mitSevdesk)
            else { return fehler(404, "match_not_open", "Kein offener Treffer.", request) }
            return antwort(200, text, request)
        default:
            return nil
        }
    }
}
#endif
