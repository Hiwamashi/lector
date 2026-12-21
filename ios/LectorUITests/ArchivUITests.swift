import XCTest

/// Archiv und Dokumentansicht gegen die Attrappe (`UITestArchiv`): Suche, Bearbeiten, Notiz, Löschen.
final class ArchivUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    @MainActor
    private func archivOeffnen() -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = [
            "-UITEST_ATTRAPPE", "-UITEST_ADRESSE_GESETZT", "-UITEST_ANGEMELDET", "-UITEST_AUTH_MODUS", "oidc",
            "-UITEST_BEREICHE", "archiv",
        ]
        app.launch()
        let reiter = app.tabBars.buttons["Archiv"]
        XCTAssertTrue(reiter.waitForExistence(timeout: 10), "Reiter Archiv fehlt")
        reiter.tap()
        return app
    }

    @MainActor
    private func dokumentOeffnen(_ app: XCUIApplication, id: Int) {
        let zeile = app.buttons["archiv.zeile.\(id)"]
        XCTAssertTrue(zeile.waitForExistence(timeout: 10), "Zeile \(id) fehlt im Archiv")
        zeile.tap()
        XCTAssertTrue(app.staticTexts["dokument.titel"].waitForExistence(timeout: 10), "Dokumentansicht öffnet nicht")
    }

    /// Scrollt, bis das Element sichtbar ist.
    @MainActor
    private func sichtbar(_ app: XCUIApplication, _ element: XCUIElement) {
        var versuche = 0
        while !(element.exists && element.isHittable) && versuche < 8 {
            app.swipeUp()
            versuche += 1
        }
        XCTAssertTrue(element.exists && element.isHittable, "Nicht sichtbar: \(element)")
    }

    @MainActor
    func testArchivListeUndSuche() {
        let app = archivOeffnen()
        XCTAssertTrue(app.buttons["archiv.zeile.101"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["archiv.zeile.102"].exists)
        XCTAssertTrue(app.staticTexts["archiv.anzahl"].exists)

        let suche = app.searchFields.firstMatch
        XCTAssertTrue(suche.waitForExistence(timeout: 5))
        suche.tap()
        suche.typeText("Miet")
        // Verzögerte Suche: erst danach verschwindet die andere Zeile, der Filter ist sichtbar.
        let weg = NSPredicate(format: "exists == false")
        expectation(for: weg, evaluatedWith: app.buttons["archiv.zeile.101"])
        waitForExpectations(timeout: 10)
        XCTAssertTrue(app.buttons["archiv.zeile.102"].exists)
        let zuruecksetzen = app.buttons["archiv.zuruecksetzen"]
        XCTAssertTrue(zuruecksetzen.waitForExistence(timeout: 5), "Gesetzte Filter müssen sichtbar und rücksetzbar sein")
        zuruecksetzen.tap()
        XCTAssertTrue(app.buttons["archiv.zeile.101"].waitForExistence(timeout: 10))
    }

    @MainActor
    func testArchivDokumentBearbeitenSpeichern() {
        let app = archivOeffnen()
        dokumentOeffnen(app, id: 101)
        XCTAssertEqual(app.staticTexts["dokument.titel"].label, "Stromrechnung Dezember")

        app.buttons["dokument.bearbeiten"].tap()
        let titel = app.textFields["bearbeiten.titel"]
        XCTAssertTrue(titel.waitForExistence(timeout: 5))
        titel.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.5)).tap()
        titel.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 40))
        titel.typeText("Stromrechnung bezahlt")
        let sichern = app.buttons["dokument.sichern"]
        XCTAssertTrue(sichern.isEnabled)
        sichern.tap()

        let neu = NSPredicate(format: "label == %@", "Stromrechnung bezahlt")
        expectation(for: neu, evaluatedWith: app.staticTexts["dokument.titel"])
        waitForExpectations(timeout: 10)
        XCTAssertTrue(app.buttons["dokument.bearbeiten"].waitForExistence(timeout: 5), "Formular schließt nach dem Sichern")
    }

    @MainActor
    func testArchivArchivnummerFehlerAmFeld() {
        let app = archivOeffnen()
        dokumentOeffnen(app, id: 101)
        app.buttons["dokument.bearbeiten"].tap()
        let asn = app.textFields["bearbeiten.asn"]
        sichtbar(app, asn)
        asn.tap()
        asn.typeText("5")
        app.buttons["dokument.sichern"].tap()
        XCTAssertTrue(app.staticTexts["Diese Archivnummer ist schon vergeben."].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["dokument.sichern"].exists, "Das Formular bleibt offen")
    }

    @MainActor
    func testArchivNotizAnlegen() {
        let app = archivOeffnen()
        dokumentOeffnen(app, id: 101)
        let feld = app.textFields["dokument.notizText"]
        sichtbar(app, feld)
        feld.tap()
        feld.typeText("Neue Testnotiz")
        let knopf = app.buttons["dokument.notizHinzufuegen"]
        sichtbar(app, knopf)
        knopf.tap()
        XCTAssertTrue(app.staticTexts["Neue Testnotiz"].waitForExistence(timeout: 10), "Die Notiz erscheint in der Ansicht")
    }

    @MainActor
    func testArchivDokumentLoeschen() {
        let app = archivOeffnen()
        dokumentOeffnen(app, id: 102)
        let loeschen = app.buttons["dokument.loeschen"]
        sichtbar(app, loeschen)
        loeschen.tap()
        let bestaetigen = app.buttons.matching(identifier: "dokument.loeschenBestaetigen").firstMatch
        XCTAssertTrue(bestaetigen.waitForExistence(timeout: 5), "Rückfrage fehlt")
        bestaetigen.tap()
        // Zurück in der Liste, ohne das gelöschte Dokument.
        XCTAssertTrue(app.buttons["archiv.zeile.101"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["archiv.zeile.102"].exists)
    }
}
