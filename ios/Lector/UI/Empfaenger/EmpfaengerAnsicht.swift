import SwiftUI

/// Reiter „Empfänger“ (Gruppe 5).
/// Platzhalter der App-Grundlagen (`ios-alltag` Gruppe 2): Der Init mit `client`, `bereiche` und
/// `live` ist der Vertrag mit `HauptAnsicht` und bleibt beim Ersetzen erhalten. `HauptAnsicht`
/// bettet die Ansicht in einen `NavigationStack` und ergänzt den Einstellungen-Knopf; Titel,
/// Suche und Navigationsziele setzt die Ansicht selbst.
struct EmpfaengerAnsicht: View {
    let client: APIClient
    let bereiche: BereichsModell
    let live: LiveZentrale

    var body: some View {
        ContentUnavailableView(
            "Empfänger", systemImage: "hammer",
            description: Text("Dieser Bereich folgt in Kürze."))
            .navigationTitle("Empfänger")
            .accessibilityIdentifier("empfaenger.platzhalter")
    }
}
