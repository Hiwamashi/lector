import SwiftUI

/// Filterblatt des Archivs: Korrespondent, Dokumenttyp, Tags und Zeitraum, gewählt aus den
/// Stammdaten (mit Suche). „Anwenden“ lädt die Liste neu, „Zurücksetzen“ leert die Auswahl.
struct ArchivFilterAnsicht: View {
    let modell: ArchivModell
    @State private var korrespondent: Int?
    @State private var dokumenttyp: Int?
    @State private var tags: [Int]
    @State private var von: Kalendertag?
    @State private var bis: Kalendertag?
    @Environment(\.dismiss) private var dismiss

    init(modell: ArchivModell) {
        self.modell = modell
        _korrespondent = State(initialValue: modell.abfrage.korrespondent)
        _dokumenttyp = State(initialValue: modell.abfrage.dokumenttyp)
        _tags = State(initialValue: modell.abfrage.tags)
        _von = State(initialValue: modell.abfrage.von)
        _bis = State(initialValue: modell.abfrage.bis)
    }

    private var zeitraumUngueltig: Bool {
        if let von, let bis { von > bis } else { false }
    }

    var body: some View {
        NavigationStack {
            Form {
                if let fehler = modell.stammdatenFehler {
                    Fehlerflaeche(text: fehler, erneut: { Task { await modell.stammdatenLaden() } })
                        .accessibilityIdentifier("filter.fehler")
                }
                Section("Auswahl") {
                    NavigationLink {
                        NamenAuswahl(
                            titel: "Korrespondent", optionen: modell.stammdaten?.correspondents ?? [],
                            mehrfach: false, neuErlaubt: false, auswahl: einzel($korrespondent))
                    } label: {
                        LabeledContent("Korrespondent", value: modell.korrespondentName(korrespondent) ?? "Alle")
                    }
                    .disabled(modell.stammdaten == nil)
                    .accessibilityIdentifier("filter.korrespondent")
                    NavigationLink {
                        NamenAuswahl(
                            titel: "Dokumenttyp", optionen: modell.stammdaten?.documentTypes ?? [],
                            mehrfach: false, neuErlaubt: false, auswahl: einzel($dokumenttyp))
                    } label: {
                        LabeledContent("Dokumenttyp", value: modell.dokumenttypName(dokumenttyp) ?? "Alle")
                    }
                    .disabled(modell.stammdaten == nil)
                    .accessibilityIdentifier("filter.dokumenttyp")
                    NavigationLink {
                        NamenAuswahl(
                            titel: "Tags", optionen: modell.stammdaten?.tags ?? [],
                            mehrfach: true, neuErlaubt: false,
                            auswahl: Binding(
                                get: { tags.map { .id($0) } },
                                set: { tags = $0.compactMap { if case .id(let id) = $0 { id } else { nil } } }))
                    } label: {
                        LabeledContent("Tags", value: tags.isEmpty ? "Alle" : tags.map { modell.tagName($0) ?? "Tag" }.joined(separator: ", "))
                    }
                    .disabled(modell.stammdaten == nil)
                    .accessibilityIdentifier("filter.tags")
                }
                Section("Zeitraum") {
                    TagesAuswahl(titel: "Von", tag: $von).accessibilityIdentifier("filter.von")
                    TagesAuswahl(titel: "Bis", tag: $bis).accessibilityIdentifier("filter.bis")
                    if zeitraumUngueltig {
                        Text("Das Ende liegt vor dem Anfang.").font(.footnote).foregroundStyle(.rot)
                    }
                }
                Section {
                    Button("Zurücksetzen", role: .destructive) {
                        korrespondent = nil
                        dokumenttyp = nil
                        tags = []
                        von = nil
                        bis = nil
                    }
                    .accessibilityIdentifier("filter.zuruecksetzen")
                }
            }
            .navigationTitle("Filter")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Abbrechen") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Anwenden") {
                        let (k, d, t, v, b) = (korrespondent, dokumenttyp, tags, von, bis)
                        dismiss()
                        Task { await modell.filterSetzen(korrespondent: k, dokumenttyp: d, tags: t, von: v, bis: b) }
                    }
                    .disabled(zeitraumUngueltig)
                    .accessibilityIdentifier("filter.anwenden")
                }
            }
            .task { await modell.stammdatenLaden() }
        }
    }

    private func einzel(_ wert: Binding<Int?>) -> Binding<[AuswahlWert]> {
        Binding(
            get: { wert.wrappedValue.map { [.id($0)] } ?? [] },
            set: { werte in
                if case .id(let id)? = werte.first { wert.wrappedValue = id } else { wert.wrappedValue = nil }
            })
    }
}

/// Ein optionaler Kalendertag: Schalter plus Datumswahl.
struct TagesAuswahl: View {
    let titel: String
    @Binding var tag: Kalendertag?

    var body: some View {
        VStack(alignment: .leading) {
            Toggle(titel, isOn: Binding(
                get: { tag != nil },
                set: { an in tag = an ? (tag ?? Kalendertag(datum: .now)) : nil }))
            if tag != nil {
                DatePicker(
                    titel,
                    selection: Binding(get: { tag?.datum() ?? .now }, set: { tag = Kalendertag(datum: $0) }),
                    displayedComponents: .date)
            }
        }
    }
}
