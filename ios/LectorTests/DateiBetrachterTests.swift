import Foundation
import Testing
@testable import Lector

@MainActor
@Suite("DateiBetrachter: temporäre Dateien")
struct DateiBetrachterTests {
    private func modell(_ antwort: DateiAntwort) -> DateiBetrachterModell {
        DateiBetrachterModell { antwort }
    }

    @Test("Laden legt die Datei unter dem Namen des Dienstes ab, Aufräumen löscht den Ordner")
    func ladenUndAufraeumen() async throws {
        let m = modell(DateiAntwort(daten: Data([37, 80, 68, 70]), dateiname: "rechnung.pdf", inhaltstyp: "application/pdf"))
        await m.laden()
        #expect(m.ladezustand == .bereit)
        #expect(m.art == .pdf)
        let datei = try #require(m.datei)
        #expect(datei.lastPathComponent == "rechnung.pdf")
        #expect(datei.path.contains("lector-ansicht"))
        #expect(try Data(contentsOf: datei) == Data([37, 80, 68, 70]))
        let ordner = datei.deletingLastPathComponent()
        m.aufraeumen()
        #expect(!FileManager.default.fileExists(atPath: ordner.path))
        #expect(m.datei == nil)
    }

    @Test("Art: PDF, Bild, sonst nur Teilen; Name ersatzweise aus dem Typ")
    func art() async {
        let bild = modell(DateiAntwort(daten: Data([1]), dateiname: nil, inhaltstyp: "image/png"))
        await bild.laden()
        #expect(bild.art == .bild)
        #expect(bild.datei?.lastPathComponent == "Dokument.png")
        bild.aufraeumen()
        let xml = modell(DateiAntwort(daten: Data([1]), dateiname: "rechnung.xml", inhaltstyp: "application/xml"))
        await xml.laden()
        #expect(xml.art == .nurTeilen)
        xml.aufraeumen()
        let pdfOhneTyp = modell(DateiAntwort(daten: Data([1]), dateiname: "a.PDF", inhaltstyp: nil))
        await pdfOhneTyp.laden()
        #expect(pdfOhneTyp.art == .pdf)
        pdfOhneTyp.aufraeumen()
    }

    @Test("Fehler des Dienstes werden zum Text, original_missing mit seiner Meldung")
    func fehler() async {
        let m = DateiBetrachterModell { throw APIFehler.server(status: 404, code: .originalFehlt, meldung: "Das Original ist nicht mehr vorhanden.") }
        await m.laden()
        #expect(m.ladezustand == .fehler("Das Original ist nicht mehr vorhanden."))
        #expect(m.datei == nil)
        let ohneNetz = DateiBetrachterModell { throw APIFehler.keinNetz }
        await ohneNetz.laden()
        #expect(ohneNetz.ladezustand == .fehler(AlltagsFehler.keinNetz))
    }

    @Test("Erneut laden nach einem Fehler gelingt; ein zweites Laden holt nicht noch einmal")
    func erneut() async {
        let zaehler = ZaehlerBox()
        let m = DateiBetrachterModell {
            if zaehler.erhoehen() == 1 { throw APIFehler.keinNetz }
            return DateiAntwort(daten: Data([1]), dateiname: "a.pdf", inhaltstyp: "application/pdf")
        }
        await m.laden()
        #expect(m.ladezustand.fehlerText != nil)
        await m.laden()
        #expect(m.ladezustand == .bereit)
        await m.laden()
        #expect(zaehler.wert == 2)
        m.aufraeumen()
    }

    @Test("verwaisteAufraeumen löscht liegengebliebene Ordner, aber keinen offenen Betrachter")
    func verwaiste() async throws {
        let offen = modell(DateiAntwort(daten: Data([1]), dateiname: "offen.pdf", inhaltstyp: "application/pdf"))
        await offen.laden()
        let liegengeblieben = DateiAblage.wurzel.appendingPathComponent("alt-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: liegengeblieben, withIntermediateDirectories: true)
        try Data([1]).write(to: liegengeblieben.appendingPathComponent("x.pdf"))
        DateiAblage.verwaisteAufraeumen()
        #expect(!FileManager.default.fileExists(atPath: liegengeblieben.path))
        #expect(FileManager.default.fileExists(atPath: try #require(offen.datei).path))
        offen.aufraeumen()
    }
}

private final class ZaehlerBox: @unchecked Sendable {
    private let sperre = NSLock()
    private var zahl = 0
    var wert: Int { sperre.withLock { zahl } }
    func erhoehen() -> Int { sperre.withLock { zahl += 1; return zahl } }
}
