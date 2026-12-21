import SwiftUI

/// Die Bearbeiten-Felder der Dokumentansicht (D4): Titel, Datum, Korrespondent, Dokumenttyp, Tags,
/// Archivnummer. Feldfehler des Dienstes stehen am Feld, neue Namen sind als „neu“ gekennzeichnet.
struct MetadatenFormular: View {
    @Bindable var modell: MetadatenModell

    var body: some View {
        Group {
            if let hinweis = modell.konfliktHinweis {
                Fehlerflaeche(text: hinweis, art: .hinweis)
                    .accessibilityIdentifier("bearbeiten.konflikt")
            }
            if let fehler = modell.fehler {
                Fehlerflaeche(text: fehler)
                    .accessibilityIdentifier("bearbeiten.fehler")
            }
            if let fehler = modell.stammdatenFehler {
                Fehlerflaeche(text: fehler, erneut: { Task { await modell.stammdatenLaden(erneuern: true) } })
                    .accessibilityIdentifier("bearbeiten.stammdatenFehler")
            }

            feld(.titel) {
                TextField("Titel", text: $modell.eingabe.titel)
                    .accessibilityIdentifier("bearbeiten.titel")
            }
            feld(.datum) { datum }
            feld(.korrespondent) {
                NavigationLink {
                    NamenAuswahl(
                        titel: "Korrespondent", optionen: modell.stammdaten?.correspondents ?? [],
                        mehrfach: false, neuErlaubt: true,
                        auswahl: einzel($modell.eingabe.korrespondent, modell.stammdaten?.correspondents ?? []))
                } label: {
                    LabeledContent("Korrespondent", value: anzeige(modell.eingabe.korrespondent, neu: modell.korrespondentIstNeu))
                }
                .disabled(modell.stammdaten == nil)
                .accessibilityIdentifier("bearbeiten.korrespondent")
            }
            feld(.dokumenttyp) {
                NavigationLink {
                    NamenAuswahl(
                        titel: "Dokumenttyp", optionen: modell.stammdaten?.documentTypes ?? [],
                        mehrfach: false, neuErlaubt: true,
                        auswahl: einzel($modell.eingabe.dokumenttyp, modell.stammdaten?.documentTypes ?? []))
                } label: {
                    LabeledContent("Dokumenttyp", value: anzeige(modell.eingabe.dokumenttyp, neu: modell.dokumenttypIstNeu))
                }
                .disabled(modell.stammdaten == nil)
                .accessibilityIdentifier("bearbeiten.dokumenttyp")
            }
            feld(.tags) {
                NavigationLink {
                    NamenAuswahl(
                        titel: "Tags", optionen: modell.stammdaten?.tags ?? [],
                        mehrfach: true, neuErlaubt: true, auswahl: tags)
                } label: {
                    LabeledContent("Tags", value: tagText)
                }
                .disabled(modell.stammdaten == nil)
                .accessibilityIdentifier("bearbeiten.tags")
            }
            feld(.asn) {
                LabeledContent("Archivnummer") {
                    TextField("keine", text: $modell.eingabe.asn)
                        .keyboardType(.numberPad)
                        .multilineTextAlignment(.trailing)
                        .accessibilityIdentifier("bearbeiten.asn")
                }
            }
        }
        .task { await modell.stammdatenLaden() }
    }

    /// Das Feld mit seiner Fehlermeldung darunter.
    private func feld<Inhalt: View>(_ feld: MetadatenModell.Feld, @ViewBuilder _ inhalt: () -> Inhalt) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            inhalt()
            if let text = modell.feldFehler[feld] {
                Text(text).font(.footnote).foregroundStyle(.rot)
                    .accessibilityIdentifier("bearbeiten.fehler.\(feld.schluessel)")
            }
        }
    }

    private var datum: some View {
        let gesetzt = Binding(
            get: { modell.eingabe.datum != nil },
            set: { an in modell.eingabe.datum = an ? (modell.eingabe.datum ?? Kalendertag(datum: .now)) : nil })
        let wert = Binding(
            get: { modell.eingabe.datum?.datum() ?? .now },
            set: { modell.eingabe.datum = Kalendertag(datum: $0) })
        return VStack(alignment: .leading) {
            Toggle("Ausgestellt am", isOn: gesetzt)
                .accessibilityIdentifier("bearbeiten.datumAn")
            if gesetzt.wrappedValue {
                DatePicker("Datum", selection: wert, displayedComponents: .date)
                    .accessibilityIdentifier("bearbeiten.datum")
            }
        }
    }

    private func anzeige(_ name: String, neu: Bool) -> String {
        let text = name.trimmed
        if text.isEmpty { return "—" }
        return neu ? "\(text) (neu)" : text
    }

    private var tagText: String {
        let namen = modell.eingabe.tagIds.map { id in modell.stammdaten?.tags.first { $0.id == id }?.name ?? "Nr. \(id)" }
            + modell.eingabe.neueTags.map { "\($0) (neu)" }
        return namen.isEmpty ? "—" : namen.joined(separator: ", ")
    }

    /// Einzelauswahl auf einem Namensfeld: bekannter Name als Kennung, unbekannter als neu.
    private func einzel(_ name: Binding<String>, _ optionen: [NameDTO]) -> Binding<[AuswahlWert]> {
        Binding(
            get: {
                let text = name.wrappedValue.trimmed
                if text.isEmpty { return [] }
                if let treffer = optionen.first(where: { $0.name.compare(text, options: .caseInsensitive) == .orderedSame }) {
                    return [.id(treffer.id)]
                }
                return [.neu(text)]
            },
            set: { werte in
                guard let erster = werte.first else { name.wrappedValue = ""; return }
                switch erster {
                case .neu(let text): name.wrappedValue = text
                case .id(let id): name.wrappedValue = optionen.first { $0.id == id }?.name ?? name.wrappedValue
                }
            })
    }

    private var tags: Binding<[AuswahlWert]> {
        Binding(
            get: { modell.eingabe.tagIds.map { .id($0) } + modell.eingabe.neueTags.map { .neu($0) } },
            set: { werte in
                modell.eingabe.tagIds = werte.compactMap { if case .id(let id) = $0 { id } else { nil } }
                modell.eingabe.neueTags = werte.compactMap { if case .neu(let name) = $0 { name } else { nil } }
            })
    }
}

extension MetadatenModell.Feld {
    var schluessel: String {
        switch self {
        case .titel: "titel"
        case .datum: "datum"
        case .korrespondent: "korrespondent"
        case .dokumenttyp: "dokumenttyp"
        case .tags: "tags"
        case .asn: "asn"
        }
    }
}
