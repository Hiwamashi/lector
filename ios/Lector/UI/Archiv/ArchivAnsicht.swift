import SwiftUI

/// Reiter „Archiv“ (`ios-alltag` Gruppe 3): die Paperless-Dokumente mit Suche, Filter, Sortierung und
/// Nachladen am Listenende. `HauptAnsicht` bettet die Ansicht in einen `NavigationStack` und ergänzt
/// den Einstellungen-Knopf; Titel, Suche, Filter und das Ziel `DokumentZiel` setzt die Ansicht selbst.
/// Der Init mit `client`, `bereiche` und `live` ist der Vertrag mit `HauptAnsicht`.
struct ArchivAnsicht: View {
    let client: APIClient
    let bereiche: BereichsModell
    let live: LiveZentrale
    @State private var modell: ArchivModell
    @State private var suche = ""
    @State private var filterOffen = false

    init(client: APIClient, bereiche: BereichsModell, live: LiveZentrale) {
        self.client = client
        self.bereiche = bereiche
        self.live = live
        _modell = State(initialValue: ArchivModell(client: client, bereiche: bereiche, live: live))
    }

    var body: some View {
        inhalt
            .navigationTitle("Archiv")
            .searchable(text: $suche, prompt: "Titel und Inhalt durchsuchen…")
            .toolbar {
                ToolbarItemGroup(placement: .topBarLeading) {
                    sortierung
                    Button("Filter", systemImage: modell.auswahlFilterAktiv
                           ? "line.3.horizontal.decrease.circle.fill" : "line.3.horizontal.decrease.circle") {
                        filterOffen = true
                    }
                    .accessibilityIdentifier("archiv.filter")
                }
            }
            .navigationDestination(for: DokumentZiel.self) { ziel in
                DokumentAnsicht(
                    paperlessId: ziel.paperlessId, client: client, bereiche: bereiche, live: live,
                    geaendert: { modell.aktualisieren($0) },
                    geloescht: { modell.entfernen(paperlessId: $0) })
            }
            .sheet(isPresented: $filterOffen) { ArchivFilterAnsicht(modell: modell) }
            .task { await modell.geloeschtBeobachten() }
            .task { if modell.ladezustand != .bereit { await modell.laden() } }
            .task(id: suche) {
                // Verzögert: erst nach einer kurzen Tipppause suchen.
                guard suche.trimmed != modell.abfrage.suche else { return }
                try? await Task.sleep(for: .milliseconds(400))
                guard !Task.isCancelled else { return }
                await modell.sucheSetzen(suche)
            }
    }

    private var sortierung: some View {
        Menu("Sortierung", systemImage: "arrow.up.arrow.down") {
            Picker("Sortierung", selection: Binding(
                get: { modell.abfrage.sortierung },
                set: { neu in Task { await modell.sortierungWaehlen(neu) } })
            ) {
                ForEach(ArchivSortierung.allCases, id: \.self) { Text($0.bezeichnung).tag($0) }
            }
        }
        .accessibilityIdentifier("archiv.sortierung")
    }

    @ViewBuilder
    private var inhalt: some View {
        switch modell.ladezustand {
        case .unbekannt where modell.zeilen.isEmpty, .laedt where modell.zeilen.isEmpty:
            ProgressView("Lädt …")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .accessibilityIdentifier("laden.anzeige")
        case .fehler(let text) where modell.zeilen.isEmpty:
            VStack(spacing: 12) {
                if modell.filterAktiv { kopf }
                Fehlerflaeche(text: text, erneut: { Task { await modell.laden() } })
                    .accessibilityIdentifier("archiv.fehler")
                Spacer()
            }
            .padding()
        case .bereit where modell.zeilen.isEmpty:
            leer
        default:
            liste
        }
    }

    private var leer: some View {
        VStack {
            if modell.filterAktiv {
                ContentUnavailableView {
                    Label("Nichts gefunden", systemImage: "magnifyingglass")
                } description: {
                    Text("Kein Dokument passt zu Suche und Filtern.")
                } actions: {
                    Button("Zurücksetzen") { zuruecksetzen() }
                        .accessibilityIdentifier("archiv.zuruecksetzen")
                }
            } else {
                ContentUnavailableView("Noch keine Dokumente", systemImage: "archivebox",
                                       description: Text("In Paperless liegen noch keine Dokumente."))
            }
        }
    }

    private var liste: some View {
        List {
            if case .fehler(let text) = modell.ladezustand {
                Fehlerflaeche(text: text, erneut: { Task { await modell.laden() } })
                    .listRowSeparator(.hidden)
                    .accessibilityIdentifier("archiv.fehler")
            }
            Section { kopf.listRowSeparator(.hidden) }
            ForEach(modell.zeilen) { zeile in
                NavigationLink(value: DokumentZiel(paperlessId: zeile.paperlessId)) {
                    ArchivZeile(zeile: zeile)
                }
                .accessibilityIdentifier("archiv.zeile.\(zeile.paperlessId)")
            }
            if modell.weitereVerfuegbar { weitere }
        }
        .listStyle(.plain)
        .refreshable { await modell.laden(still: true) }
        .accessibilityIdentifier("archiv.liste")
    }

    /// Trefferzahl und die gesetzten Filter mit „Zurücksetzen“.
    private var kopf: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("\(modell.anzahl) \(modell.anzahl == 1 ? "Dokument" : "Dokumente")")
                .font(.subheadline).foregroundStyle(.textLeise)
                .accessibilityIdentifier("archiv.anzahl")
            if modell.filterAktiv {
                HStack(alignment: .firstTextBaseline) {
                    Text(filterText).font(.footnote)
                        .accessibilityIdentifier("archiv.filterText")
                    Spacer()
                    Button("Zurücksetzen") { zuruecksetzen() }
                        .font(.footnote)
                        .buttonStyle(.bordered)
                        .accessibilityIdentifier("archiv.zuruecksetzen")
                }
            }
        }
    }

    private var weitere: some View {
        VStack(spacing: 8) {
            if let fehler = modell.weitereFehler {
                Fehlerflaeche(text: fehler, erneut: { Task { await modell.weitereLaden() } })
                    .accessibilityIdentifier("archiv.weitereFehler")
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity)
                    .task { await modell.weitereLaden() }
                    .accessibilityIdentifier("archiv.weitere")
            }
        }
        .listRowSeparator(.hidden)
    }

    private func zuruecksetzen() {
        suche = ""
        Task { await modell.zuruecksetzen() }
    }

    private var filterText: String {
        let a = modell.abfrage
        var teile: [String] = []
        if !a.suche.isEmpty { teile.append("„\(a.suche)“") }
        if let id = a.korrespondent { teile.append(modell.korrespondentName(id) ?? "Korrespondent") }
        if let id = a.dokumenttyp { teile.append(modell.dokumenttypName(id) ?? "Dokumenttyp") }
        teile += a.tags.map { modell.tagName($0) ?? "Tag" }
        if let von = a.von { teile.append("ab \(von.anzeige)") }
        if let bis = a.bis { teile.append("bis \(bis.anzeige)") }
        return "Filter: " + teile.joined(separator: " · ")
    }
}

private struct ArchivZeile: View {
    let zeile: ArchivZeileDTO

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(zeile.title).font(.headline).lineLimit(2)
            let angaben = [zeile.correspondent, zeile.documentType, zeile.documentDate?.anzeige].compactMap { $0 }
            if !angaben.isEmpty {
                Text(angaben.joined(separator: " · ")).font(.subheadline).foregroundStyle(.textLeise)
            }
            if !zeile.tags.isEmpty {
                Text(zeile.tags.joined(separator: ", ")).font(.caption).foregroundStyle(.akzent)
            }
        }
    }
}
