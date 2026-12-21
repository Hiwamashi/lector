import SwiftUI

/// Ein gewählter Eintrag: bestehender Name (Kennung) oder ein noch unbekannter, neuer Name.
enum AuswahlWert: Hashable, Sendable {
    case id(Int)
    case neu(String)
}

/// Auswahl aus den Stammdaten mit Suche (D4). Ohne Eingabe zeigt sie die Gewählten und eine kurze
/// Liste; erst die Suche zeigt weitere Treffer (bei hunderten Korrespondenten keine schwere Liste).
/// Mit `neuErlaubt` lässt sich ein unbekannter Name als „Neu anlegen“ übernehmen und bleibt als neu
/// gekennzeichnet.
struct NamenAuswahl: View {
    private static let kurzeListe = 15
    private static let hoechstTreffer = 100

    let titel: String
    let optionen: [NameDTO]
    let mehrfach: Bool
    let neuErlaubt: Bool
    /// Bei Einzelauswahl: „Keine Auswahl“ anbieten (leert den Wert).
    var leerenErlaubt = true
    @Binding var auswahl: [AuswahlWert]
    @State private var suche = ""
    @Environment(\.dismiss) private var dismiss

    private var gesucht: String { suche.trimmed }

    private func name(_ wert: AuswahlWert) -> String {
        switch wert {
        case .id(let id): optionen.first { $0.id == id }?.name ?? "Nr. \(id)"
        case .neu(let name): name
        }
    }

    private var treffer: [NameDTO] {
        if gesucht.isEmpty {
            let gewaehlt = Set(auswahl.compactMap { if case .id(let id) = $0 { id } else { nil } })
            return Array(optionen.filter { !gewaehlt.contains($0.id) }.prefix(Self.kurzeListe))
        }
        return Array(optionen.filter { $0.name.localizedCaseInsensitiveContains(gesucht) }.prefix(Self.hoechstTreffer))
    }

    private var neuAnbieten: Bool {
        guard neuErlaubt, !gesucht.isEmpty else { return false }
        if optionen.contains(where: { $0.name.compare(gesucht, options: .caseInsensitive) == .orderedSame }) { return false }
        return !auswahl.contains(.neu(gesucht))
    }

    var body: some View {
        List {
            if gesucht.isEmpty {
                if !mehrfach && leerenErlaubt {
                    Button {
                        auswahl = []
                        dismiss()
                    } label: {
                        zeile("Keine Auswahl", gewaehlt: auswahl.isEmpty)
                    }
                    .accessibilityIdentifier("auswahl.keine")
                }
                ForEach(auswahl, id: \.self) { wert in
                    Button { umschalten(wert) } label: {
                        zeile(name(wert) + (wert.istNeu ? " (neu)" : ""), gewaehlt: true)
                    }
                }
            }
            if neuAnbieten {
                Button {
                    waehlen(.neu(gesucht))
                } label: {
                    Label("Neu anlegen: \(gesucht)", systemImage: "plus.circle")
                }
                .accessibilityIdentifier("auswahl.neu")
            }
            ForEach(treffer) { option in
                Button { waehlen(.id(option.id)) } label: {
                    zeile(option.name, gewaehlt: auswahl.contains(.id(option.id)))
                }
                .accessibilityIdentifier("auswahl.option.\(option.id)")
            }
            if gesucht.isEmpty, optionen.count > Self.kurzeListe {
                Text("Suche, um weitere zu sehen (\(optionen.count) insgesamt).")
                    .font(.footnote).foregroundStyle(.textLeise)
            } else if !gesucht.isEmpty, treffer.isEmpty, !neuAnbieten {
                Text("Nichts gefunden.").font(.footnote).foregroundStyle(.textLeise)
            }
        }
        .navigationTitle(titel)
        .navigationBarTitleDisplayMode(.inline)
        .searchable(text: $suche, placement: .navigationBarDrawer(displayMode: .always), prompt: "Suchen")
        .accessibilityIdentifier("auswahl.liste")
    }

    private func zeile(_ text: String, gewaehlt: Bool) -> some View {
        HStack {
            Text(text).foregroundStyle(.primary)
            Spacer()
            if gewaehlt { Image(systemName: "checkmark").foregroundStyle(.akzent) }
        }
        .contentShape(Rectangle())
    }

    private func waehlen(_ wert: AuswahlWert) {
        if mehrfach {
            umschalten(wert)
            suche = ""
        } else {
            auswahl = [wert]
            dismiss()
        }
    }

    private func umschalten(_ wert: AuswahlWert) {
        if let index = auswahl.firstIndex(of: wert) { auswahl.remove(at: index) } else { auswahl.append(wert) }
    }
}

private extension AuswahlWert {
    var istNeu: Bool { if case .neu = self { true } else { false } }
}
