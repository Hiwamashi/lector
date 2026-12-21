import Foundation

/// Auswertung des Feldes `error.details` (D2, D4). Die Rohwerte stehen in `APIFehler.server`.
extension APIFehler {
    var code: FehlerCode? {
        if case .server(_, let code, _, _) = self { code } else { nil }
    }

    var meldung: String? {
        if case .server(_, _, let meldung, _) = self { meldung } else { nil }
    }

    var details: [String: JSONWert]? {
        if case .server(_, _, _, let details) = self { details } else { nil }
    }

    /// 422 `needs_confirmation`: die Namen, die neu angelegt würden (`details.new_names`).
    var neueNamen: [String] {
        details?["new_names"]?.alsListe?.compactMap(\.alsText) ?? []
    }

    /// 422 `invalid`: die Meldung je Feld (`details.fields`), Schlüssel wie im Web
    /// (`title`, `created`, `asn`, `tags`, `text`, …).
    var feldFehler: [String: String] {
        guard let felder = details?["fields"]?.alsObjekt else { return [:] }
        return felder.compactMapValues(\.alsText)
    }

    /// 409 `conflict`: der aktuelle Stand des Dokuments in Paperless (`details.current`).
    var aktuellesDokument: PaperlessDokumentDTO? {
        try? details?["current"]?.dekodieren(PaperlessDokumentDTO.self)
    }
}
