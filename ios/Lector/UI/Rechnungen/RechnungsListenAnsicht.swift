import SwiftUI

/// Reiter „Rechnungen“ (`ios-alltag` 4.1): Suche, „Nur offene“ (vorausgewählt), Sortierung, Nachladen
/// am Listenende. `HauptAnsicht` bettet die Ansicht in einen `NavigationStack` und ergänzt den
/// Einstellungen-Knopf. Das Detail ist über `RechnungsZiel` erreichbar; das Ziel registriert diese
/// Ansicht selbst.
struct RechnungsListenAnsicht: View {
    let client: APIClient
    let bereiche: BereichsModell
    let live: LiveZentrale

    @State private var modell: RechnungsListenModell
    @State private var suchtext = ""

    init(client: APIClient, bereiche: BereichsModell, live: LiveZentrale) {
        self.client = client
        self.bereiche = bereiche
        self.live = live
        _modell = State(initialValue: RechnungsListenModell(client: client, live: live, bereiche: bereiche))
    }

    var body: some View {
        inhalt
            .navigationTitle("Rechnungen")
            .navigationDestination(for: RechnungsZiel.self) { ziel in
                RechnungsDetailAnsicht(
                    id: ziel.id, client: client, bereiche: bereiche, live: live,
                    aktualisiert: { modell.uebernehmen($0) })
            }
            .searchable(text: $suchtext, prompt: "Titel, Korrespondent")
            .task(id: suchtext) {
                // Verzögert, damit nicht jede Taste eine Anfrage auslöst.
                if suchtext != modell.suche {
                    try? await Task.sleep(for: .milliseconds(400))
                    guard !Task.isCancelled else { return }
                }
                await modell.sucheSetzen(suchtext)
            }
            .task { await modell.betreiben() }
            .toolbar { ToolbarItem(placement: .topBarLeading) { sortierMenue } }
            .accessibilityIdentifier("rechnungen.liste")
    }

    @ViewBuilder
    private var inhalt: some View {
        if modell.rechnungen.isEmpty, modell.ladezustand != .bereit {
            VStack(spacing: 12) {
                offenFilter.padding(.horizontal)
                LadezustandInhalt(zustand: modell.ladezustand, erneut: { Task { await modell.laden() } }) {
                    EmptyView()
                }
            }
        } else {
            liste
        }
    }

    private var offenFilter: some View {
        Toggle("Nur offene Rechnungen", isOn: Binding(
            get: { modell.nurOffene },
            set: { neu in Task { await modell.nurOffeneSetzen(neu) } }))
            .accessibilityIdentifier("rechnungen.offen")
    }

    private var liste: some View {
        List {
            Section { offenFilter }
            if let text = modell.ladezustand.fehlerText {
                Section {
                    Fehlerflaeche(text: text, erneut: { Task { await modell.laden() } })
                        .listRowInsets(EdgeInsets())
                        .listRowBackground(Color.clear)
                }
            }
            if modell.rechnungen.isEmpty {
                Section {
                    ContentUnavailableView {
                        Label(modell.filterAktiv ? "Keine Treffer" : "Keine Rechnungen", systemImage: "eurosign.circle")
                    } description: {
                        Text(modell.filterAktiv ? "Zu diesen Filtern gibt es keine Rechnung." : "Es sind keine Rechnungen vorhanden.")
                    } actions: {
                        if modell.filterAktiv {
                            Button("Zurücksetzen") {
                                suchtext = ""
                                Task { await modell.filterZuruecksetzen() }
                            }
                        }
                    }
                    .listRowBackground(Color.clear)
                }
            } else {
                Section {
                    ForEach(modell.rechnungen) { rechnung in
                        NavigationLink(value: RechnungsZiel(id: rechnung.id)) {
                            RechnungsZeile(rechnung: rechnung)
                        }
                        .accessibilityIdentifier("rechnungen.zeile.\(rechnung.id)")
                        .onAppear {
                            if rechnung.id == modell.rechnungen.last?.id { Task { await modell.weitereLaden() } }
                        }
                    }
                    fuss
                }
            }
        }
        .refreshable { await modell.laden(still: true) }
    }

    @ViewBuilder
    private var fuss: some View {
        if modell.laedtWeitere {
            ProgressView().frame(maxWidth: .infinity)
        } else if let text = modell.weitereFehler {
            Fehlerflaeche(text: text, erneut: { Task { await modell.weitereLaden() } })
                .listRowInsets(EdgeInsets())
                .listRowBackground(Color.clear)
        }
    }

    private var sortierMenue: some View {
        Menu {
            Picker("Sortierung", selection: Binding(
                get: { modell.abfrage.sortierung },
                set: { neu in Task { await modell.sortierungWaehlen(neu) } })) {
                ForEach(RechnungsSortierung.allCases, id: \.self) { Text($0.titel).tag($0) }
            }
            Picker("Richtung", selection: Binding(
                get: { modell.abfrage.aufsteigend },
                set: { neu in Task { await modell.richtungSetzen(aufsteigend: neu) } })) {
                Text("Absteigend").tag(false)
                Text("Aufsteigend").tag(true)
            }
        } label: {
            Label("Sortieren", systemImage: "arrow.up.arrow.down")
        }
        .accessibilityIdentifier("rechnungen.sortierung")
    }
}

extension RechnungsSortierung {
    var titel: String {
        switch self {
        case .datum: "Datum"
        case .titel: "Titel"
        case .korrespondent: "Korrespondent"
        case .betrag: "Betrag"
        case .giroCode: "GiroCode"
        case .sevdesk: "SevDesk"
        case .ueberwiesen: "Überwiesen"
        }
    }
}

/// Eine Zeile der Liste: Titel, Korrespondent, Betrag, Datum und die Stände als beschriftete Marken.
private struct RechnungsZeile: View {
    let rechnung: RechnungDTO

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Text(rechnung.title ?? "Ohne Titel").font(.headline).lineLimit(2)
                Spacer(minLength: 8)
                Text(RechnungsDarstellung.betrag(rechnung.amount, waehrung: rechnung.currency))
                    .font(.body.monospacedDigit())
            }
            HStack {
                Text(rechnung.correspondent ?? "Ohne Korrespondent").lineLimit(1)
                Spacer(minLength: 8)
                Text(RechnungsDarstellung.tag(rechnung.documentDate)).monospacedDigit()
            }
            .font(.subheadline)
            .foregroundStyle(.secondary)
            RechnungsMarken(giroStatus: rechnung.giroStatus, sevdeskStatus: rechnung.sevdeskStatus, paid: rechnung.paid)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }
}

/// Die Stände einer Rechnung als Marken mit Text (nie nur Farbe).
struct RechnungsMarken: View {
    let giroStatus: String
    let sevdeskStatus: String
    let paid: Bool

    var body: some View {
        HStack(spacing: 6) {
            marke(paid ? "Überwiesen" : "Offen", vordergrund: paid ? .gruen : .amber, flaeche: paid ? .gruenFlaeche : .amberFlaeche)
            if giroStatus != "none" {
                marke("GiroCode: \(RechnungsDarstellung.giroStatus(giroStatus))",
                      vordergrund: giroStatus == "failed" ? .rot : .akzent,
                      flaeche: giroStatus == "failed" ? .rotFlaeche : .akzentHauch)
            }
            if sevdeskStatus != "none" {
                marke("SevDesk: \(RechnungsDarstellung.sevdeskStatus(sevdeskStatus))",
                      vordergrund: sevdeskStatus == "failed" || sevdeskStatus == "uncertain" ? .rot : .violett,
                      flaeche: sevdeskStatus == "failed" || sevdeskStatus == "uncertain" ? .rotFlaeche : .violettFlaeche)
            }
        }
    }

    private func marke(_ text: String, vordergrund: Color, flaeche: Color) -> some View {
        Text(text)
            .font(.caption)
            .foregroundStyle(vordergrund)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(flaeche, in: Capsule())
            .lineLimit(1)
    }
}
