import Observation
import PDFKit
import SwiftUI

/// Temporäre Dateien der Ansicht (D5): Jede Datei liegt in `<tmp>/lector-ansicht/<uuid>/<Name>`.
/// Das Schließen des Betrachters löscht den Ordner, beim Start der Hauptansicht räumt
/// `verwaisteAufraeumen()` liegengebliebene Ordner (Absturz) weg.
@MainActor
enum DateiAblage {
    static var wurzel: URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("lector-ansicht", isDirectory: true)
    }

    /// Ordner geöffneter Betrachter; `verwaisteAufraeumen` lässt sie stehen.
    private static var offene: Set<URL> = []

    /// Schreibt die Daten unter `name` in einen neuen Ordner und liefert den Dateipfad.
    static func ablegen(_ daten: Data, name: String) throws -> URL {
        let ordner = wurzel.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: ordner, withIntermediateDirectories: true)
        let datei = ordner.appendingPathComponent(name)
        try daten.write(to: datei, options: .completeFileProtection)
        offene.insert(ordner)
        return datei
    }

    /// Löscht den Ordner der Datei.
    static func freigeben(_ datei: URL) {
        let ordner = datei.deletingLastPathComponent()
        offene.remove(ordner)
        try? FileManager.default.removeItem(at: ordner)
    }

    /// Löscht alle Ordner unter `wurzel`, die kein offener Betrachter hält.
    static func verwaisteAufraeumen() {
        let inhalt = (try? FileManager.default.contentsOfDirectory(at: wurzel, includingPropertiesForKeys: nil)) ?? []
        for ordner in inhalt where !offene.contains(ordner) {
            try? FileManager.default.removeItem(at: ordner)
        }
    }
}

/// Modell des Betrachters: holt die Datei, legt sie ab und räumt sie weg.
@MainActor
@Observable
final class DateiBetrachterModell {
    enum Art: Equatable, Sendable {
        case pdf, bild
        /// Etwa XML-E-Rechnungen: keine Vorschau, nur Teilen.
        case nurTeilen
    }

    private(set) var ladezustand: Ladezustand = .unbekannt
    private(set) var datei: URL?
    private(set) var art: Art = .nurTeilen

    private let quelle: @Sendable () async throws -> DateiAntwort

    init(quelle: @escaping @Sendable () async throws -> DateiAntwort) {
        self.quelle = quelle
    }

    /// Lädt die Datei, falls noch nicht geschehen. Fehler (auch `original_missing`, `unsupported_type`)
    /// landen als Text im Ladezustand.
    func laden() async {
        guard datei == nil, ladezustand != .laedt else { return }
        ladezustand = .laedt
        do {
            let antwort = try await quelle()
            guard !Task.isCancelled else { ladezustand = .unbekannt; return }
            let name = Self.dateiname(fuer: antwort)
            datei = try DateiAblage.ablegen(antwort.daten, name: name)
            art = Self.art(fuer: antwort, name: name)
            ladezustand = .bereit
        } catch {
            if let text = AlltagsFehler.text(fuer: error) {
                ladezustand = .fehler(text)
            } else if error is CancellationError {
                ladezustand = .unbekannt
            } else {
                ladezustand = .fehler("Die Datei konnte nicht geöffnet werden.")
            }
        }
    }

    /// Löscht die temporäre Datei (Betrachter geschlossen).
    func aufraeumen() {
        if let datei { DateiAblage.freigeben(datei) }
        datei = nil
        if ladezustand == .bereit { ladezustand = .unbekannt }
    }

    static func dateiname(fuer antwort: DateiAntwort) -> String {
        if let name = antwort.dateiname { return name }
        let endung = switch antwort.inhaltstyp?.lowercased() {
        case let typ? where typ.hasPrefix("application/pdf"): "pdf"
        case let typ? where typ.hasPrefix("image/png"): "png"
        case let typ? where typ.hasPrefix("image/jpeg"): "jpg"
        case let typ? where typ.contains("xml"): "xml"
        default: "dat"
        }
        return "Dokument.\(endung)"
    }

    static func art(fuer antwort: DateiAntwort, name: String) -> Art {
        let typ = antwort.inhaltstyp?.lowercased() ?? ""
        let endung = (name as NSString).pathExtension.lowercased()
        if typ.hasPrefix("application/pdf") || endung == "pdf" { return .pdf }
        if typ.hasPrefix("image/") || ["png", "jpg", "jpeg", "heic", "gif", "tif", "tiff"].contains(endung) { return .bild }
        return .nurTeilen
    }
}

/// Zeigt eine Datei des Dienstes an: PDF im PDFKit-Betrachter, Bilder mit Zoom, alles mit Teilen-Menü.
/// Die Datei kommt mit dem Bearer-Schlüssel (`APIClient`), liegt nur temporär auf dem Gerät und wird
/// beim Schließen gelöscht (D5). Gedacht als Ziel einer `NavigationLink`/`navigationDestination`.
struct DateiBetrachter: View {
    let titel: String
    @State private var modell: DateiBetrachterModell

    init(titel: String, quelle: @escaping @Sendable () async throws -> DateiAntwort) {
        self.titel = titel
        _modell = State(initialValue: DateiBetrachterModell(quelle: quelle))
    }

    /// Vorschau eines Paperless-Dokuments (`GET /api/v1/paperless/{id}/file`).
    static func paperless(client: APIClient, paperlessId: Int, titel: String) -> DateiBetrachter {
        DateiBetrachter(titel: titel) { try await client.datei(paperlessId: paperlessId) }
    }

    /// Lokales Original eines Vorgangs (`GET /api/v1/documents/{id}/original`).
    static func original(client: APIClient, vorgangId: Int, titel: String) -> DateiBetrachter {
        DateiBetrachter(titel: titel) { try await client.original(vorgangId: vorgangId) }
    }

    var body: some View {
        LadezustandInhalt(zustand: modell.ladezustand, erneut: { Task { await modell.laden() } }) {
            if let datei = modell.datei {
                switch modell.art {
                case .pdf: PDFAnsicht(datei: datei)
                case .bild: ZoomBild(datei: datei)
                case .nurTeilen:
                    ContentUnavailableView(
                        "Keine Vorschau", systemImage: "doc",
                        description: Text("Dieser Dateityp lässt sich nur teilen."))
                }
            }
        }
        .navigationTitle(titel)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if let datei = modell.datei {
                ToolbarItem(placement: .topBarTrailing) {
                    ShareLink(item: datei) { Label("Teilen", systemImage: "square.and.arrow.up") }
                        .accessibilityIdentifier("betrachter.teilen")
                }
            }
        }
        .task { await modell.laden() }
        .onDisappear { modell.aufraeumen() }
        .accessibilityIdentifier("betrachter")
    }
}

private struct PDFAnsicht: UIViewRepresentable {
    let datei: URL

    func makeUIView(context: Context) -> PDFView {
        let ansicht = PDFView()
        ansicht.autoScales = true
        ansicht.displayMode = .singlePageContinuous
        ansicht.displayDirection = .vertical
        ansicht.document = PDFDocument(url: datei)
        return ansicht
    }

    func updateUIView(_ ansicht: PDFView, context: Context) {}
}

private struct ZoomBild: View {
    let datei: URL
    @State private var massstab: CGFloat = 1
    @State private var startMassstab: CGFloat = 1

    var body: some View {
        if let bild = UIImage(contentsOfFile: datei.path) {
            ScrollView([.horizontal, .vertical]) {
                Image(uiImage: bild)
                    .resizable()
                    .scaledToFit()
                    .containerRelativeFrame(.horizontal) { breite, _ in breite * massstab }
                    .gesture(
                        MagnifyGesture()
                            .onChanged { massstab = min(6, max(1, startMassstab * $0.magnification)) }
                            .onEnded { _ in startMassstab = massstab })
            }
            .accessibilityLabel("Bild")
        } else {
            ContentUnavailableView("Bild nicht lesbar", systemImage: "photo")
        }
    }
}
