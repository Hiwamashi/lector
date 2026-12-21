import SwiftUI

/// Registriert die Ziele anderer Bereiche in einem Reiter-Stapel (`ios-alltag` D1). Archiv und
/// Rechnungen registrieren ihr eigenes Ziel selbst (mit Rückmeldung an ihre Liste); hier kommen
/// nur die fehlenden dazu, damit kein Typ im selben Stapel doppelt registriert ist:
///
/// | Reiter     | Dokument | Rechnung |
/// |------------|----------|----------|
/// | Eingang    | hier     | hier     |
/// | Archiv     | Archiv   | hier     |
/// | Rechnungen | hier     | Liste    |
/// | Empfänger  | hier     | hier     |
struct ZielNavigation: ViewModifier {
    let client: APIClient
    let bereiche: BereichsModell
    let live: LiveZentrale
    var dokument = true
    var rechnung = true

    func body(content: Content) -> some View {
        content
            .modifier(Bedingt(aktiv: dokument) {
                $0.navigationDestination(for: DokumentZiel.self) { ziel in
                    DokumentAnsicht(paperlessId: ziel.paperlessId, client: client, bereiche: bereiche, live: live)
                }
            })
            .modifier(Bedingt(aktiv: rechnung) {
                $0.navigationDestination(for: RechnungsZiel.self) { ziel in
                    RechnungsDetailAnsicht(id: ziel.id, client: client, bereiche: bereiche, live: live)
                }
            })
    }

    /// Wendet `anwenden` nur an, wenn `aktiv` ist; der Wert ändert sich für einen Stapel nie.
    private struct Bedingt<Ergebnis: View>: ViewModifier {
        let aktiv: Bool
        let anwenden: (AnyView) -> Ergebnis

        func body(content: Content) -> some View {
            if aktiv { anwenden(AnyView(content)) } else { content }
        }
    }
}

extension View {
    func zielNavigation(
        client: APIClient, bereiche: BereichsModell, live: LiveZentrale, dokument: Bool = true, rechnung: Bool = true
    ) -> some View {
        modifier(ZielNavigation(client: client, bereiche: bereiche, live: live, dokument: dokument, rechnung: rechnung))
    }
}
