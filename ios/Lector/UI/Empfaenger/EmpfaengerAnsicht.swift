import SwiftUI

/// Reiter „Empfänger“ (`ios-alltag` 5.1): Dokumente aus Paperless mit Empfänger-Auswahl und, wenn der
/// Dienst ihn anbietet, KI-Vorschlag. `HauptAnsicht` bettet die Ansicht in einen `NavigationStack`
/// und ergänzt den Einstellungen-Knopf; der Init mit `client`, `bereiche` und `live` ist der Vertrag
/// mit ihr.
struct EmpfaengerAnsicht: View {
    let client: APIClient
    let bereiche: BereichsModell
    let live: LiveZentrale
    @State private var modell: EmpfaengerModell
    @State private var suchtext = ""

    init(client: APIClient, bereiche: BereichsModell, live: LiveZentrale) {
        self.client = client
        self.bereiche = bereiche
        self.live = live
        _modell = State(initialValue: EmpfaengerModell(client: client, bereiche: bereiche, live: live))
    }

    var body: some View {
        inhalt
            .navigationTitle("Empfänger")
            .searchable(text: $suchtext, prompt: "Dokument suchen")
            // Entprellt: erst nach einer kurzen Pause im Tippen laden.
            .task(id: suchtext) {
                guard suchtext.trimmingCharacters(in: .whitespaces) != modell.abfrage.suche else { return }
                try? await Task.sleep(for: .milliseconds(400))
                guard !Task.isCancelled else { return }
                await modell.sucheSetzen(suchtext)
            }
            .task { await modell.betreiben() }
    }

    @ViewBuilder
    private var inhalt: some View {
        if modell.zeilen.isEmpty, modell.ladezustand != .bereit {
            switch modell.ladezustand {
            case .fehler(let text):
                VStack {
                    Fehlerflaeche(text: text, erneut: { Task { await modell.laden() } })
                        .padding()
                        .accessibilityIdentifier("empfaenger.fehler")
                    Spacer()
                }
            default:
                ProgressView("Lädt …")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .accessibilityIdentifier("laden.anzeige")
            }
        } else {
            liste
        }
    }

    private var liste: some View {
        List {
            if !modell.feldVorhanden {
                Fehlerflaeche(
                    text: "Das Feld „Empfänger“ (Typ Auswahl) wurde in Paperless nicht gefunden. Lege es dort mit den gewünschten Optionen an; Lector legt es bewusst nicht selbst an.",
                    art: .hinweis)
                    .listRowSeparator(.hidden)
                    .accessibilityIdentifier("empfaenger.hinweisFeld")
            }
            if case .fehler(let text) = modell.ladezustand {
                Fehlerflaeche(text: text, erneut: { Task { await modell.laden() } })
                    .listRowSeparator(.hidden)
                    .accessibilityIdentifier("empfaenger.fehler")
            }
            Section {
                Toggle("Nur ohne Empfänger", isOn: Binding(
                    get: { modell.abfrage.nurOhneEmpfaenger },
                    set: { neu in Task { await modell.nurOhneSetzen(neu) } }))
                    .accessibilityIdentifier("empfaenger.filter")
                Text(anzahlText).font(.caption).foregroundStyle(.textLeise)
                    .accessibilityIdentifier("empfaenger.anzahl")
            }
            if modell.zeilen.isEmpty {
                leer
            }
            ForEach(modell.zeilen) { zeile in
                zeilenAnsicht(zeile)
                    .onAppear {
                        if zeile.id == modell.zeilen.last?.id { Task { await modell.weitereLaden() } }
                    }
            }
            if modell.laedtWeitere {
                ProgressView().frame(maxWidth: .infinity)
            }
            if let fehler = modell.weitereFehler {
                Fehlerflaeche(text: fehler, erneut: { Task { await modell.weitereLaden() } })
                    .listRowSeparator(.hidden)
            }
        }
        .refreshable { await modell.laden() }
        .accessibilityIdentifier("empfaenger.liste")
    }

    private var anzahlText: String {
        let nomen = modell.anzahl == 1 ? "Dokument" : "Dokumente"
        return "\(modell.anzahl) \(nomen)" + (modell.abfrage.nurOhneEmpfaenger ? " ohne Empfänger" : "")
    }

    @ViewBuilder
    private var leer: some View {
        VStack(alignment: .leading, spacing: 8) {
            if modell.filterAktiv {
                Text("Keine Dokumente für diese Filter.").font(.headline)
                Button("Filter zurücksetzen") {
                    suchtext = ""
                    Task { await modell.filterZuruecksetzen() }
                }
                .accessibilityIdentifier("empfaenger.filterZuruecksetzen")
            } else {
                Text("Keine Dokumente in Paperless gefunden.").font(.headline)
            }
        }
        .accessibilityIdentifier("empfaenger.leer")
    }

    // MARK: Zeile

    private func zeilenAnsicht(_ zeile: EmpfaengerZeileDTO) -> some View {
        let beschaeftigt = modell.beschaeftigt.contains(zeile.id)
        return VStack(alignment: .leading, spacing: 8) {
            Text(zeile.title).font(.headline)
            HStack(spacing: 8) {
                Text(zeile.correspondent ?? "—")
                Text(zeile.documentDate?.anzeige ?? "—")
            }
            .font(.caption)
            .foregroundStyle(.textLeise)
            if modell.feldVorhanden { auswahl(zeile, gesperrt: beschaeftigt) }
            vorschlagAnsicht(zeile, gesperrt: beschaeftigt)
            if let fehler = modell.zeilenFehler[zeile.id] {
                Fehlerflaeche(text: fehler)
                    .accessibilityIdentifier("empfaenger.zeilenfehler.\(zeile.id)")
            }
            if let hinweis = modell.zeilenHinweis[zeile.id] {
                Text(hinweis).font(.caption).foregroundStyle(.textLeise)
                    .accessibilityIdentifier("empfaenger.zeilenhinweis.\(zeile.id)")
            }
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("empfaenger.zeile.\(zeile.id)")
    }

    private func auswahl(_ zeile: EmpfaengerZeileDTO, gesperrt: Bool) -> some View {
        let aktuell = zeile.currentRecipient.flatMap { $0.isEmpty ? nil : $0 }
        return HStack {
            Menu {
                Button("— kein —") { Task { await modell.setzen(zeile.id, empfaenger: nil) } }
                ForEach(modell.optionen, id: \.self) { option in
                    Button {
                        Task { await modell.setzen(zeile.id, empfaenger: option) }
                    } label: {
                        if option == aktuell {
                            Label(option, systemImage: "checkmark")
                        } else {
                            Text(option)
                        }
                    }
                }
            } label: {
                HStack(spacing: 6) {
                    Text(aktuell ?? "Kein Empfänger")
                    Image(systemName: "chevron.up.chevron.down").font(.caption2)
                }
            }
            .disabled(gesperrt)
            .accessibilityIdentifier("empfaenger.menu.\(zeile.id)")
            if gesperrt { ProgressView() }
        }
    }

    @ViewBuilder
    private func vorschlagAnsicht(_ zeile: EmpfaengerZeileDTO, gesperrt: Bool) -> some View {
        let ohneEmpfaenger = zeile.currentRecipient?.isEmpty ?? true
        if ohneEmpfaenger, let vorschlag = modell.vorschlag(fuer: zeile) {
            VStack(alignment: .leading, spacing: 6) {
                if vorschlag.status == "unknown" || (vorschlag.label ?? "").isEmpty {
                    Label("KI: unklar", systemImage: "questionmark.circle")
                        .font(.subheadline)
                } else if let label = vorschlag.label {
                    Label("KI: \(label)\(Self.prozent(vorschlag.confidence))", systemImage: "sparkles")
                        .font(.subheadline.weight(.semibold))
                }
                if let begruendung = vorschlag.reasoning, !begruendung.isEmpty {
                    Text(begruendung).font(.caption).foregroundStyle(.textLeise)
                }
                if modell.feldVorhanden, vorschlag.status != "unknown", let label = vorschlag.label, !label.isEmpty {
                    Button("Übernehmen") { Task { await modell.vorschlagUebernehmen(zeile.id) } }
                        .buttonStyle(.bordered)
                        .tint(.akzent)
                        .disabled(gesperrt)
                        .accessibilityIdentifier("empfaenger.uebernehmen.\(zeile.id)")
                }
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("empfaenger.vorschlag.\(zeile.id)")
        }
        if modell.vorschlaegeMoeglich && modell.feldVorhanden {
            Button("KI-Vorschlag anfordern", systemImage: "sparkles") {
                Task { await modell.vorschlagAnfordern(zeile.id) }
            }
            .font(.callout)
            .disabled(gesperrt)
            .accessibilityIdentifier("empfaenger.anfordern.\(zeile.id)")
        }
    }

    /// „ (92 %)“ oder leer ohne Sicherheit.
    private static func prozent(_ sicherheit: Double?) -> String {
        guard let sicherheit else { return "" }
        return " (\(Int((sicherheit * 100).rounded())) %)"
    }
}
