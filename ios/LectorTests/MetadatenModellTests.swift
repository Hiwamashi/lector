import Foundation
import Testing
@testable import Lector

@MainActor
@Suite("MetadatenModell: Bearbeiten mit Basisstand, Bestätigung und Konflikt")
struct MetadatenModellTests {
    private func aufbau(
        _ antworter: @escaping TransportAttrappe.Antworter, gespeichert: @escaping (PaperlessDokumentDTO) -> Void = { _ in }
    ) throws -> (MetadatenModell, TransportAttrappe) {
        let (client, transport) = Hilfen.client(antworter)
        let modell = MetadatenModell(
            dokument: try ArchivTestHilfen.dto(ArchivTestHilfen.dokument()), client: client,
            bereiche: BereichsModell(client: client), neuerStand: gespeichert)
        return (modell, transport)
    }

    nonisolated private static func ok(_ titel: String = "Beispieltitel") -> AttrappenAntwort { .json(ArchivTestHilfen.dokument(titel: titel)) }

    @Test("Ohne Änderung wird nichts gesendet")
    func ohneAenderung() async throws {
        let (modell, transport) = try aufbau { _ in Self.ok() }
        #expect(!modell.istGeaendert)
        #expect(await modell.speichern())
        #expect(await transport.anfragen.isEmpty)
    }

    @Test("Nur geänderte Felder gehen als changes hinaus, orig und modified vom geladenen Stand")
    func nurGeaenderte() async throws {
        let neuerStand = ErgebnisBox()
        let (modell, transport) = try aufbau({ _ in Self.ok("Beispieltitel") }, gespeichert: { neuerStand.setzen($0.title) })
        modell.eingabe.datum = Kalendertag(iso: "2026-12-01")
        #expect(modell.geaendert == [.datum])
        #expect(await modell.speichern())
        let anfrage = try #require(await transport.anfragen(pfad: "/api/v1/paperless/1234").first)
        #expect(anfrage.httpMethod == "PATCH")
        let rumpf = ArchivTestHilfen.rumpf(anfrage)
        let aenderung = try #require(rumpf["changes"] as? [String: Any])
        #expect(Set(aenderung.keys) == ["created"])
        #expect(aenderung["created"] as? String == "2026-12-01")
        #expect(rumpf["modified"] as? String == "2026-12-02T09:00:00.123456Z")
        #expect(rumpf["confirm_new"] as? Bool == false)
        let orig = try #require(rumpf["orig"] as? [String: Any])
        #expect(Set(orig.keys) == ["title", "created", "correspondent", "document_type", "tag_ids", "asn"])
        #expect(orig["title"] as? String == "Beispieltitel")
        #expect(orig["asn"] is NSNull)
        #expect(neuerStand.wert == "Beispieltitel")
    }

    @Test("Leeren eines Korrespondenten sendet null, Tags gehen als Kennungen und neue Namen")
    func leerenUndTags() async throws {
        let (modell, transport) = try aufbau { _ in Self.ok() }
        modell.eingabe.korrespondent = " "
        modell.eingabe.tagIds = [5, 6]
        modell.eingabe.neueTags = ["Garage"]
        #expect(modell.geaendert == [.korrespondent, .tags])
        _ = await modell.speichern()
        let letzte = try #require(await transport.anfragen.last)
        let aenderung = try #require(ArchivTestHilfen.rumpf(letzte)["changes"] as? [String: Any])
        #expect(aenderung["correspondent"] is NSNull)
        #expect(aenderung["tag_ids"] as? [Int] == [5, 6])
        #expect(aenderung["new_tags"] as? [String] == ["Garage"])
        #expect(aenderung["title"] == nil)
    }

    @Test("needs_confirmation: Namen nennen, nach Zustimmung dieselbe Anfrage mit confirm_new")
    func bestaetigung() async throws {
        let zaehler = ZaehlerAttrappe()
        let (modell, transport) = try aufbau { request in
            if request.url?.path == "/api/v1/masterdata" { return .json(ArchivTestHilfen.stammdaten) }
            return zaehler.erhoehen() == 1
                ? ArchivTestHilfen.fehler(422, "needs_confirmation", details: #"{"new_names":["Neue GmbH"]}"#)
                : Self.ok()
        }
        modell.eingabe.korrespondent = "Neue GmbH"
        #expect(!(await modell.speichern()))
        #expect(modell.rueckfrage == ["Neue GmbH"])
        #expect(modell.eingabe.korrespondent == "Neue GmbH")
        #expect(await modell.bestaetigen())
        #expect(modell.rueckfrage == nil)
        let patches = await transport.anfragen(pfad: "/api/v1/paperless/1234")
        #expect(patches.count == 2)
        let erste = ArchivTestHilfen.rumpf(patches[0]), zweite = ArchivTestHilfen.rumpf(patches[1])
        #expect(erste["confirm_new"] as? Bool == false)
        #expect(zweite["confirm_new"] as? Bool == true)
        #expect((zweite["changes"] as? [String: Any])?["correspondent"] as? String == "Neue GmbH")
        // Neue Namen sind Stammdaten: sofort neu laden.
        #expect(await transport.anzahl(pfad: "/api/v1/masterdata") == 1)
    }

    @Test("Zustimmung verweigert: nichts weiter gesendet, Eingabe bleibt")
    func bestaetigungAbgelehnt() async throws {
        let (modell, transport) = try aufbau { _ in
            ArchivTestHilfen.fehler(422, "needs_confirmation", details: #"{"new_names":["Neue GmbH"]}"#)
        }
        modell.eingabe.korrespondent = "Neue GmbH"
        _ = await modell.speichern()
        modell.rueckfrageAblehnen()
        #expect(modell.rueckfrage == nil)
        #expect(modell.eingabe.korrespondent == "Neue GmbH")
        #expect(await transport.anzahl(pfad: "/api/v1/paperless/1234") == 1)
    }

    @Test("conflict: eigene Felder bleiben, übrige vom neuen Stand; erneutes Sichern nutzt den neuen Stand")
    func konflikt() async throws {
        let zaehler = ZaehlerAttrappe()
        let aktuell = ArchivTestHilfen.dokument(titel: "Neuer Titel", modified: "2026-12-03T10:00:00.000000Z")
        let gemeldet = ErgebnisBox()
        let (modell, transport) = try aufbau({ _ in
            zaehler.erhoehen() == 1
                ? ArchivTestHilfen.fehler(409, "conflict", details: #"{"current":\#(aktuell),"conflict":{},"form":{}}"#)
                : Self.ok("Neuer Titel")
        }, gespeichert: { gemeldet.setzen($0.title) })
        modell.eingabe.datum = Kalendertag(iso: "2026-12-01")
        #expect(!(await modell.speichern()))
        #expect(modell.konfliktHinweis != nil)
        #expect(modell.fehler == nil)
        // Neuer Titel vom Dienst, eigenes Datum bleibt.
        #expect(modell.eingabe.titel == "Neuer Titel")
        #expect(modell.eingabe.datum == Kalendertag(iso: "2026-12-01"))
        #expect(modell.basis.title == "Neuer Titel")
        #expect(modell.geaendert == [.datum])
        #expect(gemeldet.wert == "Neuer Titel")
        // Zweites Sichern: neuer Basisstand, nur das Datum.
        #expect(await modell.speichern())
        let patches = await transport.anfragen(pfad: "/api/v1/paperless/1234")
        let zweite = ArchivTestHilfen.rumpf(patches[1])
        #expect(zweite["modified"] as? String == "2026-12-03T10:00:00.000000Z")
        #expect((zweite["orig"] as? [String: Any])?["title"] as? String == "Neuer Titel")
        #expect(Set((zweite["changes"] as? [String: Any] ?? [:]).keys) == ["created"])
        #expect(modell.konfliktHinweis == nil)
    }

    @Test("invalid: Archivnummer-Meldung steht am Feld, nichts gespeichert, Eingabe bleibt")
    func feldFehler() async throws {
        let (modell, _) = try aufbau { _ in
            ArchivTestHilfen.fehler(422, "invalid", details: #"{"fields":{"asn":"Diese Archivnummer ist schon vergeben."}}"#)
        }
        modell.eingabe.asn = "7"
        #expect(!(await modell.speichern()))
        #expect(modell.feldFehler[.asn] == "Diese Archivnummer ist schon vergeben.")
        #expect(modell.fehler == nil)
        #expect(modell.eingabe.asn == "7")
    }

    @Test("Eine Archivnummer, die keine Zahl ist, wird gar nicht gesendet")
    func asnKeineZahl() async throws {
        let (modell, transport) = try aufbau { _ in Self.ok() }
        modell.eingabe.asn = "abc"
        #expect(!(await modell.speichern()))
        #expect(modell.feldFehler[.asn] != nil)
        #expect(await transport.anfragen.isEmpty)
    }

    @Test("Feldfehler anderer Felder: Titel am Feld, Unbekanntes als allgemeiner Fehler")
    func andereFeldFehler() async throws {
        let (modell, _) = try aufbau { _ in
            ArchivTestHilfen.fehler(422, "invalid", details: #"{"fields":{"title":"Der Titel darf nicht leer sein.","sonst":"Etwas anderes."}}"#)
        }
        modell.eingabe.titel = ""
        _ = await modell.speichern()
        #expect(modell.feldFehler[.titel] == "Der Titel darf nicht leer sein.")
        #expect(modell.fehler == "Etwas anderes.")
    }

    @Test("Neu-Kennzeichnung: bekannte Namen ohne Beachtung der Schreibweise, unbekannte als neu")
    func neuKennzeichnung() async throws {
        let (modell, _) = try aufbau { _ in .json(ArchivTestHilfen.stammdaten) }
        await modell.stammdatenLaden()
        modell.eingabe.korrespondent = "stadtwerke"
        #expect(!modell.korrespondentIstNeu)
        modell.eingabe.korrespondent = "Neue GmbH"
        #expect(modell.korrespondentIstNeu)
        modell.eingabe.dokumenttyp = ""
        #expect(!modell.dokumenttypIstNeu)
    }

    @Test("Netzfehler: fester Text, Eingabe bleibt")
    func keinNetz() async throws {
        let (client, _) = (Hilfen.client { _ in throw URLError(.notConnectedToInternet) })
        let modell = MetadatenModell(
            dokument: try ArchivTestHilfen.dto(ArchivTestHilfen.dokument()), client: client, bereiche: BereichsModell(client: client))
        modell.eingabe.titel = "Anders"
        #expect(!(await modell.speichern()))
        #expect(modell.fehler == AlltagsFehler.keinNetz)
        #expect(modell.eingabe.titel == "Anders")
    }
}

/// Merkt sich einen Wert aus einer Rückruf-Closure.
final class ErgebnisBox: @unchecked Sendable {
    private(set) var wert: String?
    func setzen(_ neu: String) { wert = neu }
}
