#if DEBUG
import Foundation
import Synchronization

/// Zustand der Attrappe für Archiv, Stammdaten und Dokumentansicht (`/api/v1/archive`,
/// `/api/v1/masterdata`, `/api/v1/paperless/{id}` mit Notizen und Löschen). Mutex-geschützt,
/// `@unchecked Sendable` wie `UITestDienst`.
///
/// Bestand: 101 „Stromrechnung Dezember“ (Stadtwerke, Rechnung, Tag Strom, eine Notiz),
/// 102 „Mietvertrag Garage“ (ohne Korrespondent, ohne Notiz). Ein PATCH ändert den Titel
/// (`changes.title`), die Archivnummer 5 meldet 422 `invalid` am Feld `asn`; ein Titel mit
/// „Neu“ im Korrespondenten verlangt `needs_confirmation`. Dateien gibt es nicht (415).
final class UITestArchivStand: @unchecked Sendable {
    private struct Dokument {
        var id: Int
        var titel: String
        var korrespondent: String?
        var typ: String?
        var tagIds: [Int]
        var notizen: [(id: Int, text: String)]
        var asn: Int?
        var geaendert = 0
    }

    private let zustand = Mutex<[Dokument]>([
        Dokument(id: 101, titel: "Stromrechnung Dezember", korrespondent: "Stadtwerke", typ: "Rechnung", tagIds: [1],
                 notizen: [(1, "Zahlung am 15. prüfen")]),
        Dokument(id: 102, titel: "Mietvertrag Garage", korrespondent: nil, typ: nil, tagIds: [], notizen: []),
    ])
    private let naechsteNotiz = Mutex(2)

    static let korrespondenten = [(1, "Stadtwerke"), (2, "Vermieter Müller")]
    static let typen = [(1, "Rechnung"), (2, "Vertrag")]
    static let tags = [(1, "Strom"), (2, "Wohnung")]

    init() {}

    private static func js(_ text: String) -> String {
        guard let daten = try? JSONEncoder().encode(text), let s = String(data: daten, encoding: .utf8) else { return "\"\"" }
        return s
    }

    private static func js(_ text: String?) -> String { text.map(js) ?? "null" }

    private static func tagNamen(_ ids: [Int]) -> [String] {
        ids.compactMap { id in tags.first { $0.0 == id }?.1 }
    }

    private func metadaten(_ d: Dokument) -> String {
        """
        {"title":\(Self.js(d.titel)),"created":"2026-11-30","correspondent":\(Self.js(d.korrespondent)),\
        "document_type":\(Self.js(d.typ)),"tag_ids":[\(d.tagIds.map(String.init).joined(separator: ","))],\
        "asn":\(d.asn.map(String.init) ?? "null")}
        """
    }

    private func ansicht(_ d: Dokument) -> String {
        let notizen = d.notizen.map {
            #"{"id":\#($0.id),"text":\#(Self.js($0.text)),"author":"sascha","created":"2026-12-02T09:00:00Z"}"#
        }.joined(separator: ",")
        let tags = Self.tagNamen(d.tagIds).map(Self.js).joined(separator: ",")
        return """
        {"paperless_id":\(d.id),"title":\(Self.js(d.titel)),"correspondent":\(Self.js(d.korrespondent)),\
        "document_type":\(Self.js(d.typ)),"created":"2026-11-30","added":"2026-12-01",\
        "archive_serial_number":\(d.asn.map(String.init) ?? "null"),"page_count":2,"tags":[\(tags)],\
        "custom_fields":[{"name":"Beispielfeld","value":"Beispielwert"}],"notes":[\(notizen)],\
        "modified":"2026-12-02T09:00:00.\(String(format: "%06d", d.geaendert))Z","metadata":\(metadaten(d)),\
        "recipient":{"field_present":false,"options":[],"current":null},"invoice_id":null,"lector_document_id":null}
        """
    }

    func masterdata() -> String {
        func liste(_ eintraege: [(Int, String)]) -> String {
            "[" + eintraege.map { #"{"id":\#($0.0),"name":\#(Self.js($0.1))}"# }.joined(separator: ",") + "]"
        }
        return #"{"correspondents":\#(liste(Self.korrespondenten)),"document_types":\#(liste(Self.typen)),"tags":\#(liste(Self.tags))}"#
    }

    func archiv(query: String) -> String {
        let parameter = Dictionary(
            URLComponents(string: "?" + query)?.queryItems?.map { ($0.name, $0.value ?? "") } ?? [],
            uniquingKeysWith: { _, neu in neu })
        let suche = parameter["q"].flatMap { $0.isEmpty ? nil : $0 }
        let treffer = zustand.withLock { liste in
            liste.filter { d in suche.map { d.titel.localizedCaseInsensitiveContains($0) } ?? true }
        }
        let zeilen = treffer.map { d in
            let tags = Self.tagNamen(d.tagIds).map(Self.js).joined(separator: ",")
            return #"{"paperless_id":\#(d.id),"title":\#(Self.js(d.titel)),"correspondent":\#(Self.js(d.korrespondent)),"document_type":\#(Self.js(d.typ)),"tags":[\#(tags)],"document_date":"2026-11-30","lector_document_id":null}"#
        }.joined(separator: ",")
        let q = suche.map(Self.js) ?? "null"
        return #"{"rows":[\#(zeilen)],"count":\#(treffer.count),"page":1,"total_pages":1,"filters":{"q":\#(q),"correspondent":null,"document_type":null,"tag_ids":[],"from":null,"to":null,"sort":"-created"}}"#
    }

    func dokument(_ id: Int) -> String? {
        zustand.withLock { $0.first { $0.id == id }.map(ansicht) }
    }

    enum Aenderung { case ok(String), nichtGefunden, ungueltig(String), bestaetigung([String]) }

    /// PATCH: übernimmt Titel, Korrespondent, Dokumenttyp und Archivnummer aus `changes`.
    func aendern(_ id: Int, rumpf: [String: Any]) -> Aenderung {
        let aenderungen = rumpf["changes"] as? [String: Any] ?? [:]
        let bestaetigt = rumpf["confirm_new"] as? Bool ?? false
        return zustand.withLock { liste in
            guard let index = liste.firstIndex(where: { $0.id == id }) else { return .nichtGefunden }
            if let asn = aenderungen["asn"] as? Int, asn == 5 { return .ungueltig("Diese Archivnummer ist schon vergeben.") }
            if let name = aenderungen["correspondent"] as? String, !bestaetigt,
               !Self.korrespondenten.contains(where: { $0.1.caseInsensitiveCompare(name) == .orderedSame }) {
                return .bestaetigung([name])
            }
            if let titel = aenderungen["title"] as? String { liste[index].titel = titel }
            if let name = aenderungen["correspondent"] as? String { liste[index].korrespondent = name }
            if aenderungen["correspondent"] is NSNull { liste[index].korrespondent = nil }
            if let typ = aenderungen["document_type"] as? String { liste[index].typ = typ }
            if aenderungen["document_type"] is NSNull { liste[index].typ = nil }
            if let ids = aenderungen["tag_ids"] as? [Int] { liste[index].tagIds = ids }
            if let asn = aenderungen["asn"] as? Int { liste[index].asn = asn }
            if aenderungen["asn"] is NSNull { liste[index].asn = nil }
            liste[index].geaendert += 1
            return .ok(ansicht(liste[index]))
        }
    }

    func notizAnlegen(_ id: Int, text: String) -> String? {
        let nummer = naechsteNotiz.withLock { n in defer { n += 1 }; return n }
        return zustand.withLock { liste in
            guard let index = liste.firstIndex(where: { $0.id == id }) else { return nil }
            liste[index].notizen.append((nummer, text))
            liste[index].geaendert += 1
            return ansicht(liste[index])
        }
    }

    func notizLoeschen(_ id: Int, notiz: Int) -> Bool {
        zustand.withLock { liste in
            guard let index = liste.firstIndex(where: { $0.id == id }) else { return false }
            liste[index].notizen.removeAll { $0.id == notiz }
            liste[index].geaendert += 1
            return true
        }
    }

    func loeschen(_ id: Int) -> Bool {
        zustand.withLock { liste in
            guard let index = liste.firstIndex(where: { $0.id == id }) else { return false }
            liste.remove(at: index)
            return true
        }
    }
}

extension UITestTransport {
    /// Feste Antworten für Archiv, Stammdaten und Dokumentansicht; `nil` für unbekannte Anfragen
    /// (dann antwortet die Attrappe 404 `not_found`).
    func archivAntwort(_ request: URLRequest) -> (Data, HTTPURLResponse)? {
        let teile = (request.url?.path ?? "").split(separator: "/").map(String.init)
        let methode = request.httpMethod ?? "GET"
        let stand = dienst.archiv
        guard teile.count >= 3, teile[0] == "api", teile[1] == "v1" else { return nil }
        switch (methode, teile[2], teile.count) {
        case ("GET", "archive", 3):
            return antwort(200, stand.archiv(query: request.url?.query ?? ""), request)
        case ("GET", "masterdata", 3):
            return antwort(200, stand.masterdata(), request)
        case (_, "paperless", let anzahl) where anzahl >= 4:
            guard let id = Int(teile[3]) else { return nil }
            return paperlessAntwort(request, methode: methode, id: id, rest: Array(teile.dropFirst(4)))
        default:
            return nil
        }
    }

    private func paperlessAntwort(_ request: URLRequest, methode: String, id: Int, rest: [String]) -> (Data, HTTPURLResponse)? {
        let stand = dienst.archiv
        let rumpf = (request.httpBody.flatMap { try? JSONSerialization.jsonObject(with: $0) }) as? [String: Any] ?? [:]
        func nichtGefunden() -> (Data, HTTPURLResponse) { fehler(404, "not_found", "Dokument nicht gefunden.", request) }
        switch (methode, rest) {
        case ("GET", []):
            return stand.dokument(id).map { antwort(200, $0, request) } ?? nichtGefunden()
        case ("PATCH", []):
            switch stand.aendern(id, rumpf: rumpf) {
            case .ok(let text): return antwort(200, text, request)
            case .nichtGefunden: return nichtGefunden()
            case .ungueltig(let text):
                return antwort(422, #"{"error":{"code":"invalid","message":"Eingaben ungültig.","details":{"fields":{"asn":"\#(text)"}}}}"#, request)
            case .bestaetigung(let namen):
                let liste = namen.map { "\"\($0)\"" }.joined(separator: ",")
                return antwort(422, #"{"error":{"code":"needs_confirmation","message":"Neue Namen.","details":{"new_names":[\#(liste)]}}}"#, request)
            }
        case ("POST", ["notes"]):
            guard let text = (rumpf["text"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else {
                return antwort(422, #"{"error":{"code":"invalid","message":"Ungültig.","details":{"fields":{"text":"Die Notiz darf nicht leer sein."}}}}"#, request)
            }
            return stand.notizAnlegen(id, text: text).map { antwort(201, $0, request) } ?? nichtGefunden()
        case ("DELETE", _) where rest.count == 2 && rest[0] == "notes":
            guard let notiz = Int(rest[1]), stand.notizLoeschen(id, notiz: notiz) else { return nichtGefunden() }
            return antwort(204, "", request)
        case ("DELETE", []):
            return stand.loeschen(id) ? antwort(204, "", request) : nichtGefunden()
        case ("GET", ["file"]):
            return fehler(415, "unsupported_type", "Dieser Dateityp wird nicht angezeigt.", request)
        default:
            return nil
        }
    }
}
#endif
