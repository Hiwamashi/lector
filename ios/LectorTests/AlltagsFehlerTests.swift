import Foundation
import Testing
@testable import Lector

@Suite("AlltagsFehler: Meldungstexte")
struct AlltagsFehlerTests {
    @Test("Kein Netz und Paperless nicht erreichbar haben feste Texte")
    func festeTexte() {
        #expect(AlltagsFehler.text(fuer: APIFehler.keinNetz) == "Keine Verbindung zum Lector-Dienst. Bitte prüfe das Netz und versuche es erneut.")
        // Auch wenn der Dienst eine andere Meldung mitschickt.
        let paperless = APIFehler.server(status: 502, code: .paperlessUnavailable, meldung: "Irgendwas")
        #expect(AlltagsFehler.text(fuer: paperless) == "Paperless ist derzeit nicht erreichbar. Bitte versuche es später erneut.")
    }

    @Test("Sonst gilt die Meldung des Dienstes")
    func dienstMeldung() {
        #expect(AlltagsFehler.text(fuer: APIFehler.server(status: 422, code: .ungueltig, meldung: "Titel fehlt.")) == "Titel fehlt.")
        #expect(AlltagsFehler.text(fuer: APIFehler.server(status: 404, code: .originalFehlt, meldung: "Das Original ist nicht mehr vorhanden."))
                == "Das Original ist nicht mehr vorhanden.")
    }

    @Test("Ohne Meldung ein allgemeiner Text, bei Abbruch und abgelaufener Sitzung keiner")
    func ersatz() {
        #expect(AlltagsFehler.text(fuer: APIFehler.server(status: 500, code: .interneStoerung, meldung: nil)) != nil)
        #expect(AlltagsFehler.text(fuer: APIFehler.ungueltigeAntwort) != nil)
        #expect(AlltagsFehler.text(fuer: CancellationError()) == nil)
        #expect(AlltagsFehler.text(fuer: APIFehler.nichtAngemeldet) == nil)
    }
}
