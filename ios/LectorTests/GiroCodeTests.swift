import CoreImage
import Foundation
import Testing
import UIKit
@testable import Lector

@Suite("GiroCode und Beträge")
struct GiroCodeTests {
    private static let epc = "BCD\n002\n1\nSCT\n\nBeispiel GmbH\nDE89370400440532013000\nEUR119.00\n\n\nBeispielzweck"

    @Test("Der QR-Code liest sich mit CIDetector zum EPC-Text zurück")
    func rundlauf() throws {
        let bild = try #require(GiroCode.bild(fuer: Self.epc))
        let ci = try #require(CIImage(image: bild))
        let detektor = try #require(CIDetector(
            ofType: CIDetectorTypeQRCode, context: nil, options: [CIDetectorAccuracy: CIDetectorAccuracyHigh]))
        let treffer = detektor.features(in: ci).compactMap { $0 as? CIQRCodeFeature }
        #expect(treffer.count == 1)
        #expect(treffer.first?.messageString == Self.epc)
    }

    @Test("Umlaute im EPC-Text bleiben als UTF-8 erhalten")
    func umlaute() throws {
        let text = "BCD\n002\n1\nSCT\n\nMüller & Söhne GmbH\nDE89370400440532013000\nEUR12.50\n\n\nRechnung Nr. 5"
        let bild = try #require(GiroCode.bild(fuer: text))
        let ci = try #require(CIImage(image: bild))
        let detektor = try #require(CIDetector(ofType: CIDetectorTypeQRCode, context: nil, options: [CIDetectorAccuracy: CIDetectorAccuracyHigh]))
        let gelesen = detektor.features(in: ci).compactMap { ($0 as? CIQRCodeFeature)?.messageString }.first
        #expect(gelesen == text)
    }

    @Test("Hinweise ohne EPC-Text je giro_status")
    func hinweise() {
        #expect(GiroCode.hinweis(giroStatus: "failed") == "Zahldaten ungültig")
        #expect(GiroCode.hinweis(giroStatus: "none") == "Keine Zahldaten erkannt")
    }

    @Test("Beträge: deutsches Dezimalkomma lesen und schreiben")
    func betraege() {
        #expect(RechnungsDarstellung.betragLesen("119,50") == .wert(119.5))
        #expect(RechnungsDarstellung.betragLesen("1.234,56") == .wert(1234.56))
        #expect(RechnungsDarstellung.betragLesen(" 119 € ") == .wert(119))
        #expect(RechnungsDarstellung.betragLesen("119.50") == .wert(119.5))
        #expect(RechnungsDarstellung.betragLesen("1.234") == .wert(1234))
        #expect(RechnungsDarstellung.betragLesen("") == .leer)
        #expect(RechnungsDarstellung.betragLesen("abc") == .ungueltig)
        #expect(RechnungsDarstellung.betragLesen("1,2,3") == .ungueltig)
        #expect(RechnungsDarstellung.betragLesen("-5") == .ungueltig)
        #expect(RechnungsDarstellung.betragEingabe(1234.5) == "1234,50")
        #expect(RechnungsDarstellung.betragEingabe(nil) == "")
    }
}
