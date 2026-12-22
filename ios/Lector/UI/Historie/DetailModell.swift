import Foundation
import Observation

/// Modell der Detailansicht eines Vorgangs: Angaben, Verlauf und die Entscheidung über einen
/// angehaltenen Vorgang (Freigeben/Verwerfen).
@MainActor
@Observable
final class DetailModell {
    enum Entscheidung: Equatable {
        case freigeben
        case verwerfen

        var pfad: String {
            switch self {
            case .freigeben: "release"
            case .verwerfen: "discard"
            }
        }
    }

    private(set) var dokument: DokumentDTO
    /// Verlauf in zeitlicher Reihenfolge (älteste zuerst).
    private(set) var ereignisse: [EreignisDTO] = []
    private(set) var seitenGrenze: Int?
    private(set) var versuchsGrenze: Int?
    private(set) var geladen = false
    private(set) var laedt = false
    /// Fehler beim Laden oder Entscheiden; nicht der 409-Fall.
    private(set) var fehler: String?
    /// Der Vorgang war nicht mehr angehalten (409). Der Stand wurde nachgeladen.
    private(set) var hinweis: String?
    private(set) var entscheidetGerade = false
    /// Das Archiv wird angeboten (`GET /api/v1/features`). Erst bekannt, wenn der Vorgang mit
    /// einem Paperless-Dokument verknüpft ist; bis dahin `false` (D9).
    private(set) var archivAktiv = false
    private var archivGeprueft = false

    private let client: APIClient
    /// Meldet jeden frischen Stand an die Historie (Liste und Zähler).
    private let aktualisiert: @MainActor (DokumentDTO) async -> Void

    init(dokument: DokumentDTO, client: APIClient, aktualisiert: @escaping @MainActor (DokumentDTO) async -> Void = { _ in }) {
        self.dokument = dokument
        self.client = client
        self.aktualisiert = aktualisiert
    }

    var istAngehalten: Bool { dokument.zustand == .blocked }

    /// Bezeichnungen der Verknüpfung wie im Web (`paperless_link_labels`); `—` ohne Angabe,
    /// unbekannte Werte erscheinen roh.
    static func verknuepfungText(_ link: String?) -> String {
        switch link {
        case nil: "—"
        case "pending": "wartet"
        case "linked", "linked_by_name": "verknüpft"
        case "not_found": "nicht gefunden"
        case "missing": "nicht mehr vorhanden"
        case let anderer?: anderer
        }
    }

    var verknuepfungText: String { Self.verknuepfungText(dokument.paperlessLink) }

    /// Kennung des Paperless-Dokuments, wenn „In Paperless ansehen“ gilt: verknüpft (`linked` oder
    /// `linked_by_name`), Kennung gesetzt und Archiv angeboten.
    var paperlessZiel: Int? {
        guard archivAktiv, let id = dokument.paperlessId,
              dokument.paperlessLink == "linked" || dokument.paperlessLink == "linked_by_name" else { return nil }
        return id
    }

    /// „Original ansehen“ statt Paperless. Ob die Datei noch da ist, zeigt der Betrachter (`original_missing`).
    var originalAnbieten: Bool { paperlessZiel == nil }

    func laden() async {
        laedt = true
        defer { laedt = false }
        do {
            let detail: DokumentDetailDTO = try await client.anfrage("GET", "/api/v1/documents/\(dokument.id)")
            guard !Task.isCancelled else { return }
            uebernehmen(detail)
            fehler = nil
            await aktualisiert(detail.document)
            await archivPruefen()
        } catch {
            guard !Task.isCancelled else { return }
            fehler = HistorieFehler.text(fuer: error)
        }
    }

    /// Fragt die Funktionsauskunft, aber nur für einen verknüpften Vorgang und nur einmal erfolgreich.
    /// Ein Fehler lässt `archivAktiv` auf `false`: Dann bleibt das Original der Weg.
    private func archivPruefen() async {
        guard !archivGeprueft, dokument.paperlessId != nil,
              dokument.paperlessLink == "linked" || dokument.paperlessLink == "linked_by_name" else { return }
        guard let funktionen = try? await client.funktionen() else { return }
        archivAktiv = funktionen.archive
        archivGeprueft = true
    }

    private func uebernehmen(_ detail: DokumentDetailDTO) {
        dokument = detail.document
        ereignisse = detail.events.sorted { ($0.timestamp, $0.id) < ($1.timestamp, $1.id) }
        seitenGrenze = detail.pageLimit
        versuchsGrenze = detail.retryMax
        geladen = true
    }

    /// Sendet die bestätigte Entscheidung. Bei 409 („nicht angehalten“) erscheint ein Hinweis und
    /// der Stand wird nachgeladen.
    func entscheiden(_ entscheidung: Entscheidung) async {
        guard !entscheidetGerade else { return }
        entscheidetGerade = true
        fehler = nil
        hinweis = nil
        defer { entscheidetGerade = false }
        do {
            let antwort: DokumentAntwortDTO = try await client.anfrage(
                "POST", "/api/v1/documents/\(dokument.id)/\(entscheidung.pfad)")
            dokument = antwort.document
            await aktualisiert(antwort.document)
            await laden()
        } catch APIFehler.server(_, .nichtAngehalten, _, _) {
            hinweis = "Der Vorgang ist nicht mehr angehalten. Er wurde inzwischen anderweitig entschieden."
            await laden()
        } catch {
            guard !Task.isCancelled else { return }
            fehler = HistorieFehler.text(fuer: error)
        }
    }

    func hinweisSchliessen() { hinweis = nil }
}
