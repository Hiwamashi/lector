import Foundation
import Observation

/// Die Reiter der Hauptansicht. Der Eingang gibt es immer, die übrigen nur, wenn der Dienst den
/// Bereich anbietet (`BereichsModell`).
enum Bereich: Hashable, CaseIterable, Sendable {
    case eingang, archiv, rechnungen, empfaenger
}

/// Hält die Funktionsauskunft des Dienstes (`GET /api/v1/features`) und die Stammdaten (D1, D4).
///
/// - **Funktionen:** Sie werden nach der Anmeldung geladen und bei der Rückkehr in den Vordergrund
///   erneut, wenn die letzte Abfrage scheiterte oder länger als zehn Minuten her ist. Scheitert eine
///   Abfrage, bleibt der letzte Stand sichtbar (vorher: nur der Eingang) und `hinweis` nennt den Grund.
///   Unbekannte Schlüssel ignoriert die App, fehlende gelten als `false`.
/// - **Stammdaten:** Korrespondenten, Dokumenttypen und Tags werden zehn Minuten vorgehalten wie der
///   Namens-Cache des Servers; nach dem Anlegen neuer Namen lädt `stammdatenLaden(erneuern: true)` sofort neu.
/// - **`feature_disabled`:** Meldet eine Anfrage, dass ihr Bereich abgeschaltet ist, ruft die
///   aufrufende Ansicht `pruefen(_:)`: Die Auskunft wird neu geholt, der Reiter verschwindet.
@MainActor
@Observable
final class BereichsModell {
    /// Gültigkeit der Funktionsauskunft und der Stammdaten.
    static let gueltigkeit: TimeInterval = 10 * 60

    /// Letzte erfolgreiche Funktionsauskunft; `nil`, solange noch keine vorlag.
    private(set) var funktionen: FunktionenDTO?
    /// Text zur letzten gescheiterten Abfrage, sonst `nil`.
    private(set) var hinweis: String?
    /// Zuletzt geladene Stammdaten (auch abgelaufene); `stammdatenLaden` liefert garantiert frische.
    private(set) var stammdaten: StammdatenDTO?

    private let client: APIClient
    private let jetzt: @Sendable () -> Date
    private var letzteAbfrage: Date?
    private var letzteAbfrageFehlgeschlagen = false
    private var funktionenAufgabe: Task<Void, Never>?
    private var stammdatenStand: Date?
    private var stammdatenAufgabe: Task<StammdatenDTO, any Error>?

    /// `jetzt` ist für Tests austauschbar.
    init(client: APIClient, jetzt: @escaping @Sendable () -> Date = { .now }) {
        self.client = client
        self.jetzt = jetzt
    }

    // MARK: Bereiche

    var archivAktiv: Bool { funktionen?.archive ?? false }
    var rechnungenAktiv: Bool { funktionen?.invoices ?? false }
    var empfaengerAktiv: Bool { funktionen?.recipients ?? false }
    /// KI-Vorschlag für Empfänger. Gilt nur zusammen mit dem Bereich Empfänger.
    var vorschlaegeAktiv: Bool { empfaengerAktiv && (funktionen?.recipientSuggestions ?? false) }
    var sevdeskAktiv: Bool { rechnungenAktiv && (funktionen?.sevdesk ?? false) }

    /// Die Reiter in Anzeigereihenfolge; der Eingang ist immer dabei.
    var sichtbareBereiche: [Bereich] {
        var bereiche: [Bereich] = [.eingang]
        if archivAktiv { bereiche.append(.archiv) }
        if rechnungenAktiv { bereiche.append(.rechnungen) }
        if empfaengerAktiv { bereiche.append(.empfaenger) }
        return bereiche
    }

    // MARK: Funktionsauskunft

    /// Nach der Anmeldung und bei jeder Rückkehr in den Vordergrund: fragt nur, wenn nötig
    /// (noch nie gefragt, letzte Abfrage gescheitert oder älter als zehn Minuten).
    func vordergrund() async {
        let veraltet = letzteAbfrage.map { jetzt().timeIntervalSince($0) > Self.gueltigkeit } ?? true
        guard funktionen == nil || letzteAbfrageFehlgeschlagen || veraltet else { return }
        await neuLaden()
    }

    /// Fragt die Funktionsauskunft jetzt. Parallele Aufrufe teilen sich eine Anfrage.
    func neuLaden() async {
        if let laufende = funktionenAufgabe {
            await laufende.value
            return
        }
        let aufgabe = Task { await abfragen() }
        funktionenAufgabe = aufgabe
        await aufgabe.value
        funktionenAufgabe = nil
    }

    private func abfragen() async {
        do {
            let neu = try await client.funktionen()
            funktionen = neu
            hinweis = nil
            letzteAbfrageFehlgeschlagen = false
            letzteAbfrage = jetzt()
            // Ein abgeschaltetes Archiv braucht seine Stammdaten nicht mehr.
            if !neu.archive { stammdatenVerwerfen() }
        } catch {
            // Abbruch und abgelaufene Sitzung (Wurzelansicht übernimmt) sind kein Fehler dieser Abfrage.
            guard let text = AlltagsFehler.text(fuer: error) else { return }
            letzteAbfrageFehlgeschlagen = true
            hinweis = text
        }
    }

    /// Wertet einen Fehler einer Anfrage aus: `feature_disabled` stößt eine neue Abfrage an, damit der
    /// Reiter des abgeschalteten Bereichs verschwindet.
    func pruefen(_ fehler: any Error) async {
        if case APIFehler.server(_, .featureDisabled, _, _) = fehler { await neuLaden() }
    }

    // MARK: Stammdaten

    /// Die Stammdaten: aus dem Speicher, wenn jünger als zehn Minuten, sonst vom Dienst. `erneuern`
    /// erzwingt eine neue Abfrage (nach dem Anlegen neuer Namen). Gleichzeitige Aufrufe teilen sich eine Anfrage.
    func stammdatenLaden(erneuern: Bool = false) async throws -> StammdatenDTO {
        if !erneuern, let stand = stammdatenStand, let vorhanden = stammdaten,
           jetzt().timeIntervalSince(stand) <= Self.gueltigkeit {
            return vorhanden
        }
        if !erneuern, let laufende = stammdatenAufgabe {
            return try await laufende.value
        }
        let client = client
        let aufgabe = Task { try await client.stammdaten() }
        stammdatenAufgabe = aufgabe
        defer { stammdatenAufgabe = nil }
        let geladen = try await aufgabe.value
        stammdaten = geladen
        stammdatenStand = jetzt()
        return geladen
    }

    func stammdatenVerwerfen() {
        stammdaten = nil
        stammdatenStand = nil
    }
}
