import Foundation

/// Beliebiger Schlüssel für handgeschriebene `encode(to:)`/`init(from:)`. Anfragen gehen mit
/// `snake_case` hinaus (`JSONKodierung.encoder()` wandelt nicht um), gelesen wird mit der
/// Umwandlung in camelCase: Rumpf-Typen schreiben deshalb beides von Hand.
struct Schluessel: CodingKey {
    let stringValue: String
    var intValue: Int? { nil }

    init(_ text: String) { stringValue = text }
    init?(stringValue: String) { self.stringValue = stringValue }
    init?(intValue: Int) { nil }
}
