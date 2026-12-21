import Foundation

/// Hält die **eine** Verbindung zum Ereignisstrom und verteilt ihre Meldungen an alle Ansichten
/// (`ios-alltag` D7). Wer Meldungen braucht, ruft `abonnieren(_:)` und liest den `AsyncStream`;
/// die Zentrale selbst startet und stoppt `HauptAnsicht` mit dem Vordergrund.
///
/// ```swift
/// let meldungen = live.abonnieren([.rechnung])      // nur `inv:`; ohne Argument alles
/// for await meldung in meldungen { … }              // endet mit dem Abbruch der Aufgabe
/// ```
///
/// Ein Abonnement überlebt `stoppen()`/`starten()`: Der Abonnent bleibt eingetragen, bis seine
/// Aufgabe endet. **Wichtig:** zuerst abonnieren, dann laden, dann lesen — wer erst nach dem
/// Laden abonniert, verpasst Meldungen aus der Ladezeit. Nach `.wiederaufgebaut` (Verbindung war
/// weg) muss ein Abonnent seinen Stand neu laden, weil Meldungen verloren gegangen sein können.
@MainActor
final class LiveZentrale {
    /// Die Sorten von Meldungen, nach denen sich abonnieren lässt.
    enum Art: Hashable, Sendable {
        case dokument, paperless, rechnung, empfaenger, wiederaufgebaut
    }

    private struct Abonnent {
        let fortsetzung: AsyncStream<StromMeldung>.Continuation
        /// `nil`: alle Meldungen.
        let arten: Set<Art>?
    }

    private let strom: EreignisStrom
    private var abonnenten: [UUID: Abonnent] = [:]
    private var aufgabe: Task<Void, Never>?

    init(strom: EreignisStrom) {
        self.strom = strom
    }

    var laeuft: Bool { aufgabe != nil }

    /// Anzahl der eingetragenen Abonnenten (für Tests und Diagnose).
    var abonnentenAnzahl: Int { abonnenten.count }

    /// Ein eigener Strom für diesen Abonnenten. `arten` begrenzt auf bestimmte Sorten; `nil` liefert alles.
    func abonnieren(_ arten: Set<Art>? = nil) -> AsyncStream<StromMeldung> {
        let (strom, fortsetzung) = AsyncStream<StromMeldung>.makeStream()
        let kennung = UUID()
        abonnenten[kennung] = Abonnent(fortsetzung: fortsetzung, arten: arten)
        fortsetzung.onTermination = { [weak self] _ in
            Task { @MainActor in self?.abonnenten[kennung] = nil }
        }
        return strom
    }

    /// Öffnet die Verbindung (App im Vordergrund). Ohne Wirkung, wenn sie schon läuft.
    func starten() {
        guard aufgabe == nil else { return }
        let meldungen = strom.meldungen()
        aufgabe = Task { [weak self] in
            for await meldung in meldungen { self?.verteilen(meldung) }
            // Der Strom endete von selbst (abgelaufene Sitzung): ein späteres Starten darf neu öffnen.
            if !Task.isCancelled { self?.aufgabe = nil }
        }
    }

    /// Schließt die Verbindung (App im Hintergrund). Die Abonnenten bleiben eingetragen.
    func stoppen() {
        aufgabe?.cancel()
        aufgabe = nil
    }

    /// Reicht eine Meldung an die passenden Abonnenten weiter.
    func verteilen(_ meldung: StromMeldung) {
        for abonnent in abonnenten.values where abonnent.arten?.contains(meldung.art) ?? true {
            abonnent.fortsetzung.yield(meldung)
        }
    }
}

extension StromMeldung {
    var art: LiveZentrale.Art {
        switch self {
        case .dokument: .dokument
        case .paperless: .paperless
        case .rechnung: .rechnung
        case .empfaenger: .empfaenger
        case .wiederaufgebaut: .wiederaufgebaut
        }
    }
}
