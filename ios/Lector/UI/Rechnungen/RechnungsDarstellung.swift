import CoreImage.CIFilterBuiltins
import Foundation
import UIKit

/// Texte und Formate der Rechnungen. Die Bezeichnungen übernehmen die der Weboberfläche
/// (`app/main.py`: `SEVDESK_LABELS`, `MATCH_STATE_LABELS`, `GIRO_LABELS`, `CONTEXT_BUCKET_LABELS`).
enum RechnungsDarstellung {
    private static let deutsch = Locale(identifier: "de_DE")

    // MARK: Beträge

    /// Betrag mit Währung, deutsch gesetzt (`1.234,56 €`); ohne Betrag ein Strich.
    static func betrag(_ wert: Double?, waehrung: String) -> String {
        guard let wert else { return "—" }
        let format = NumberFormatter()
        format.locale = deutsch
        format.numberStyle = .currency
        format.currencyCode = waehrung.isEmpty ? "EUR" : waehrung
        return format.string(from: NSNumber(value: wert)) ?? String(format: "%.2f", wert)
    }

    /// Betrag für das Eingabefeld und zum Kopieren: zwei Nachkommastellen mit Komma, ohne Tausenderpunkt.
    static func betragEingabe(_ wert: Double?) -> String {
        guard let wert else { return "" }
        return String(format: "%.2f", wert).replacingOccurrences(of: ".", with: ",")
    }

    enum BetragEingabe: Equatable {
        case leer
        case wert(Double)
        case ungueltig
    }

    /// Liest einen Betrag mit deutschem Dezimalkomma (`1.234,56`, `119,5`). Ohne Komma gilt ein einzelner
    /// Punkt mit höchstens zwei Stellen dahinter als Dezimalpunkt (`119.50`), sonst als Tausenderpunkt.
    static func betragLesen(_ text: String) -> BetragEingabe {
        var rest = text.trimmingCharacters(in: .whitespacesAndNewlines)
            .replacingOccurrences(of: "€", with: "")
            .replacingOccurrences(of: "EUR", with: "")
            .filter { !$0.isWhitespace }
        if rest.isEmpty { return .leer }
        if rest.contains(",") {
            rest = rest.replacingOccurrences(of: ".", with: "").replacingOccurrences(of: ",", with: ".")
        } else {
            let teile = rest.split(separator: ".", omittingEmptySubsequences: false)
            if teile.count == 2, let hinten = teile.last, hinten.count <= 2, !hinten.isEmpty {
                // Dezimalpunkt
            } else {
                rest = rest.replacingOccurrences(of: ".", with: "")
            }
        }
        guard rest.allSatisfy({ $0.isNumber || $0 == "." }), rest.filter({ $0 == "." }).count <= 1,
              let wert = Double(rest), wert.isFinite, wert >= 0
        else { return .ungueltig }
        return .wert(wert)
    }

    // MARK: Zeitangaben

    /// Der Kalendertag eines Datums, das der Dienst als Mitternacht UTC liefert (`TT.MM.JJJJ`).
    static func tag(_ datum: Date?) -> String {
        guard let datum else { return "—" }
        var kalender = Calendar(identifier: .gregorian)
        kalender.timeZone = TimeZone(identifier: "UTC")!
        return Kalendertag(datum: datum, kalender: kalender).anzeige
    }

    // MARK: Bezeichnungen

    static func giroStatus(_ status: String) -> String {
        switch status {
        case "ready": "Bereit"
        case "edited": "Bearbeitet"
        case "failed": "Unvollständig"
        default: "—"
        }
    }

    static func sevdeskStatus(_ status: String) -> String {
        switch status {
        case "queued": "Vorgemerkt"
        case "exporting": "Wird exportiert"
        case "exported": "Exportiert"
        case "failed": "Fehlgeschlagen"
        case "uncertain": "Unklar – prüfen"
        case "review": "Zu prüfen"
        case "dismissed": "Verworfen"
        default: "—"
        }
    }

    static func abgleich(_ zustand: String) -> String {
        switch zustand {
        case "in_sevdesk": "In SevDesk"
        case "missing_in_sevdesk": "Beleg in SevDesk nicht gefunden"
        case "possible_duplicate": "Mögliche Dublette"
        case "no_amount": "Ohne Betrag nicht prüfbar"
        case "no_match": "Kein Treffer"
        default: "Abgleich nicht verfügbar"
        }
    }

    static func kontext(_ bucket: String) -> String {
        switch bucket {
        case "it": "IT-Consulting"
        case "unsure": "Unsicher"
        case "not_it": "Nicht IT-Consulting"
        default: "Nicht eingeschätzt"
        }
    }

    /// Quelle der Einstufung wie in der Web-Zeile: „Empfänger“, „Korrespondent 3/3“, „KI“.
    static func quelle(_ kontext: RechnungKontextDTO) -> String? {
        switch kontext.source {
        case "recipient": return "Empfänger"
        case "correspondent":
            let verhaeltnis = (kontext.detail ?? "").split(separator: " ").first.map(String.init) ?? ""
            return "Korrespondent \(verhaeltnis)".trimmingCharacters(in: .whitespaces)
        case "llm": return "KI"
        default: return nil
        }
    }

    /// Begründung der Einstufung wie im Web (`invoice_sections.html`).
    static func begruendung(_ kontext: RechnungKontextDTO) -> String? {
        let detail = kontext.detail ?? ""
        switch kontext.source {
        case "recipient": return "Am Dokument ist der Empfänger „\(detail)“ gesetzt."
        case "correspondent": return "Frühere Rechnungen dieses Korrespondenten: \(detail)."
        case "llm": return detail.isEmpty ? "Einschätzung der KI." : "Einschätzung der KI: \(detail)."
        case "none":
            return "Keine Quelle liefert eine Einschätzung: kein Empfänger, keine eindeutige Historie des Korrespondenten und keine KI-Einschätzung."
        default: return nil
        }
    }

    /// Konfidenz als ganze Prozent (`95 %`).
    static func prozent(_ wert: Double?) -> String {
        wert.map { "\(Int(($0 * 100).rounded())) %" } ?? "—"
    }

    /// Score mit Komma (`0,87`).
    static func score(_ wert: Double?) -> String {
        wert.map { String(format: "%.2f", locale: deutsch, $0) } ?? "—"
    }
}

/// GiroCode (D6): der QR-Code entsteht lokal aus dem EPC-Text des Dienstes, ohne eigene Prüfung des Inhalts.
enum GiroCode {
    static let hinweisUngueltig = "Zahldaten ungültig"
    static let hinweisKeine = "Keine Zahldaten erkannt"

    /// Der Hinweis, wenn der Dienst keinen EPC-Text liefert: `failed` heißt ungültige Zahldaten, sonst fehlen sie.
    static func hinweis(giroStatus: String) -> String {
        giroStatus == "failed" ? hinweisUngueltig : hinweisKeine
    }

    /// Module je Seite des Codes bei `massstab` 1, Ruhezone in Modulen (EPC-Standard: vier).
    private static let ruhezone: CGFloat = 4

    /// QR-Code mit Fehlerkorrektur M, ganzzahlig und ohne Glättung vergrößert, mit weißer Ruhezone.
    static func bild(fuer epcText: String, massstab: CGFloat = 8) -> UIImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(epcText.utf8)
        filter.correctionLevel = "M"
        guard let code = filter.outputImage else { return nil }
        let module = code.extent.width
        let skaliert = code.samplingNearest().transformed(by: CGAffineTransform(scaleX: massstab, y: massstab))
        let rand = ruhezone * massstab
        let seite = module * massstab + 2 * rand
        let flaeche = CIImage(color: .white).cropped(to: CGRect(x: 0, y: 0, width: seite, height: seite))
        let ergebnis = skaliert.transformed(by: CGAffineTransform(translationX: rand, y: rand)).composited(over: flaeche)
        let kontext = CIContext(options: [.useSoftwareRenderer: false])
        guard let bild = kontext.createCGImage(ergebnis, from: CGRect(x: 0, y: 0, width: seite, height: seite)) else { return nil }
        return UIImage(cgImage: bild)
    }
}
