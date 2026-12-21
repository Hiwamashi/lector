import SwiftUI

/// Reiter „Rechnungen“ (Gruppe 4).
/// Platzhalter der App-Grundlagen (`ios-alltag` Gruppe 2): Der Init mit `client`, `bereiche` und
/// `live` ist der Vertrag mit `HauptAnsicht` und bleibt beim Ersetzen erhalten. `HauptAnsicht`
/// bettet die Ansicht in einen `NavigationStack` und ergänzt den Einstellungen-Knopf; Titel,
/// Suche und Navigationsziele setzt die Ansicht selbst.
struct RechnungsListenAnsicht: View {
    let client: APIClient
    let bereiche: BereichsModell
    let live: LiveZentrale

    var body: some View {
        ContentUnavailableView(
            "Rechnungen", systemImage: "hammer",
            description: Text("Dieser Bereich folgt in Kürze."))
            .navigationTitle("Rechnungen")
            .accessibilityIdentifier("rechnungen.platzhalter")
    }
}
