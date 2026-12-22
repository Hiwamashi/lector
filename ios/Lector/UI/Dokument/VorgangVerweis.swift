import SwiftUI

/// Ziel des Verweises „Vorgang im Eingang“ in der Dokumentansicht. Die Ansicht lädt den Vorgang
/// und zeigt ihn mit der `DetailAnsicht` des Eingangs.
struct VorgangsZiel: Hashable, Sendable {
    let id: Int
}

/// Lädt den Vorgang `id` und öffnet seine Detailansicht. Die Historie dahinter ist nur der
/// Rückmeldekanal der `DetailAnsicht` und wird nicht abonniert.
struct VorgangVerweis: View {
    let id: Int
    let client: APIClient
    @State private var historie: HistorieModell
    @State private var dokument: DokumentDTO?
    @State private var zustand: Ladezustand = .unbekannt

    init(id: Int, client: APIClient, live: LiveZentrale) {
        self.id = id
        self.client = client
        _historie = State(initialValue: HistorieModell(client: client, live: live))
    }

    var body: some View {
        Group {
            if let dokument {
                DetailAnsicht(dokument: dokument, client: client, historie: historie)
            } else {
                LadezustandInhalt(zustand: zustand, erneut: { Task { await laden() } }) { EmptyView() }
                    .navigationTitle("Vorgang")
            }
        }
        .task { if dokument == nil { await laden() } }
    }

    private func laden() async {
        zustand = .laedt
        do {
            let detail: DokumentDetailDTO = try await client.anfrage("GET", "/api/v1/documents/\(id)")
            dokument = detail.document
            zustand = .bereit
        } catch {
            zustand = AlltagsFehler.text(fuer: error).map { .fehler($0) } ?? .unbekannt
        }
    }
}
