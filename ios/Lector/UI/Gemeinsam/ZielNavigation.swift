import SwiftUI

/// Registriert die Ziele anderer Bereiche in einem Reiter-Stapel (`ios-alltag` D1). Archiv und
/// Rechnungen registrieren ihr eigenes Ziel selbst (mit Rückmeldung an ihre Liste); hier kommen
/// nur die fehlenden dazu, damit kein Typ im selben Stapel doppelt registriert ist. Das Ziel
/// `VorgangsZiel` (Verweis „Vorgang im Eingang“ der Dokumentansicht) registriert nur diese Stelle,
/// in jedem Reiter genau einmal:
///
/// | Reiter     | Dokument | Rechnung | Vorgang |
/// |------------|----------|----------|---------|
/// | Eingang    | hier     | hier     | hier    |
/// | Archiv     | Archiv   | hier     | hier    |
/// | Rechnungen | hier     | Liste    | hier    |
/// | Empfänger  | hier     | hier     | hier    |
///
/// Ein Löschen über die Dokumentansicht erreicht Listen und Details über die lokale
/// `StromMeldung.geloescht` der `LiveZentrale`, nicht über Rückrufe.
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
            .navigationDestination(for: VorgangsZiel.self) { ziel in
                VorgangVerweis(id: ziel.id, client: client, live: live)
            }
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
