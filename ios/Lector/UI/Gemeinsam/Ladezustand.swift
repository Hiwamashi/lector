import SwiftUI

/// Ladezustand einer Liste oder Ansicht der Alltagsbereiche (D3). `unbekannt` heißt „noch nie
/// geladen“; ein Fehler trägt den fertigen Text (`AlltagsFehler.text(fuer:)`).
enum Ladezustand: Equatable, Sendable {
    case unbekannt
    case laedt
    case bereit
    case fehler(String)

    var fehlerText: String? {
        if case .fehler(let text) = self { text } else { nil }
    }
}

/// Zeigt je nach Ladezustand eine Ladeanzeige, die Fehlerfläche mit „Erneut versuchen“ oder den Inhalt.
/// Für Ansichten, die ohne Daten nichts zu zeigen haben; Listen mit vorhandenen Zeilen zeigen den
/// Inhalt und melden Fehler beim Nachladen anders.
struct LadezustandInhalt<Inhalt: View>: View {
    let zustand: Ladezustand
    let erneut: () -> Void
    @ViewBuilder let inhalt: () -> Inhalt

    var body: some View {
        switch zustand {
        case .unbekannt, .laedt:
            ProgressView("Lädt …")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .accessibilityIdentifier("laden.anzeige")
        case .fehler(let text):
            VStack {
                Fehlerflaeche(text: text, erneut: erneut)
                    .padding()
                Spacer()
            }
        case .bereit:
            inhalt()
        }
    }
}
