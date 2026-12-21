import Foundation

/// Ein Kalendertag ohne Uhrzeit und Zeitzone, auf dem Draht `YYYY-MM-DD` (D2). Als `Date` gelesen
/// könnte eine Zeitzone den Tag verschieben; dieser Typ hält Jahr, Monat und Tag fest.
struct Kalendertag: Codable, Hashable, Comparable, Sendable, CustomStringConvertible {
    let jahr: Int
    let monat: Int
    let tag: Int

    private static let kalender: Calendar = {
        var kalender = Calendar(identifier: .gregorian)
        kalender.timeZone = TimeZone(identifier: "UTC")!
        return kalender
    }()

    /// `nil` bei einem Tag, den es nicht gibt (30.02.).
    init?(jahr: Int, monat: Int, tag: Int) {
        guard (1...9999).contains(jahr),
              let datum = Self.kalender.date(from: DateComponents(year: jahr, month: monat, day: tag)),
              Self.kalender.dateComponents([.year, .month, .day], from: datum)
                == DateComponents(year: jahr, month: monat, day: tag)
        else { return nil }
        self.jahr = jahr
        self.monat = monat
        self.tag = tag
    }

    /// Liest `YYYY-MM-DD`. Folgt dahinter eine Uhrzeit (`2026-11-30T00:00:00Z`), zählt nur der Tag.
    init?(iso text: String) {
        let kopf = text.prefix(10)
        let teile = kopf.split(separator: "-", omittingEmptySubsequences: false)
        guard kopf.count == 10, teile.count == 3, teile[0].count == 4, teile[1].count == 2, teile[2].count == 2,
              let jahr = Int(teile[0]), let monat = Int(teile[1]), let tag = Int(teile[2])
        else { return nil }
        self.init(jahr: jahr, monat: monat, tag: tag)
    }

    /// Der Tag, an dem `datum` im Kalender (Vorgabe: der des Geräts) liegt.
    init(datum: Date, kalender: Calendar = .current) {
        let teile = kalender.dateComponents([.year, .month, .day], from: datum)
        self.init(jahr: teile.year!, monat: teile.month!, tag: teile.day!)!
    }

    init(from decoder: any Decoder) throws {
        let text = try decoder.singleValueContainer().decode(String.self)
        guard let tag = Kalendertag(iso: text) else {
            throw DecodingError.dataCorrupted(.init(
                codingPath: decoder.codingPath, debugDescription: "Kein Kalendertag (YYYY-MM-DD): \(text)"))
        }
        self = tag
    }

    func encode(to encoder: any Encoder) throws {
        var behaelter = encoder.singleValueContainer()
        try behaelter.encode(iso)
    }

    /// `YYYY-MM-DD`, wie der Dienst es erwartet.
    var iso: String { String(format: "%04d-%02d-%02d", jahr, monat, tag) }

    /// `TT.MM.JJJJ`, wie die Weboberfläche es zeigt.
    var anzeige: String { String(format: "%02d.%02d.%04d", tag, monat, jahr) }

    var description: String { iso }

    /// Mittag des Tages im angegebenen Kalender (Vorgabe: Gerät); für Datumsauswahl.
    func datum(kalender: Calendar = .current) -> Date {
        kalender.date(from: DateComponents(year: jahr, month: monat, day: tag, hour: 12)) ?? .distantPast
    }

    static func < (links: Kalendertag, rechts: Kalendertag) -> Bool {
        (links.jahr, links.monat, links.tag) < (rechts.jahr, rechts.monat, rechts.tag)
    }
}
