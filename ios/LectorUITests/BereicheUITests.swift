import XCTest

/// Reiter der Hauptansicht nach der Funktionsauskunft der Attrappe (`-UITEST_BEREICHE`).
final class BereicheUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    @MainActor
    private func starten(bereiche: String?) -> XCUIApplication {
        let app = XCUIApplication()
        var argumente = ["-UITEST_ATTRAPPE", "-UITEST_ADRESSE_GESETZT", "-UITEST_ANGEMELDET", "-UITEST_AUTH_MODUS", "oidc"]
        if let bereiche { argumente += ["-UITEST_BEREICHE", bereiche] }
        app.launchArguments = argumente
        app.launch()
        return app
    }

    @MainActor
    private func reiter(_ app: XCUIApplication, _ name: String) -> XCUIElement {
        app.tabBars.buttons[name]
    }

    @MainActor
    func testAlleBereicheZeigenVierReiter() {
        let app = starten(bereiche: "alle")
        XCTAssertTrue(reiter(app, "Archiv").waitForExistence(timeout: 10), "Reiter Archiv fehlt")
        XCTAssertTrue(reiter(app, "Eingang").exists)
        XCTAssertTrue(reiter(app, "Rechnungen").exists)
        XCTAssertTrue(reiter(app, "Empfänger").exists)
        XCTAssertEqual(app.tabBars.buttons.count, 4)

        // Jeder Reiter zeigt seine Ansicht (Platzhalter bis zu den Bereichen), Einstellungen überall.
        reiter(app, "Archiv").tap()
        XCTAssertTrue(app.otherElements["archiv.platzhalter"].waitForExistence(timeout: 5)
                      || app.staticTexts["Archiv"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["haupt.einstellungen"].exists)
        reiter(app, "Rechnungen").tap()
        XCTAssertTrue(app.buttons["haupt.einstellungen"].waitForExistence(timeout: 5))
        reiter(app, "Empfänger").tap()
        XCTAssertTrue(app.buttons["haupt.einstellungen"].waitForExistence(timeout: 5))
        reiter(app, "Eingang").tap()
        XCTAssertTrue(app.buttons["historie.zeile.7"].waitForExistence(timeout: 10), "Der Eingang zeigt die Historie")
    }

    @MainActor
    func testNurArchivZeigtEingangUndArchiv() {
        let app = starten(bereiche: "archiv")
        XCTAssertTrue(reiter(app, "Archiv").waitForExistence(timeout: 10))
        XCTAssertTrue(reiter(app, "Eingang").exists)
        XCTAssertFalse(reiter(app, "Rechnungen").exists)
        XCTAssertFalse(reiter(app, "Empfänger").exists)
        XCTAssertEqual(app.tabBars.buttons.count, 2)
    }

    @MainActor
    func testOhneBereicheBleibtNurDerEingang() {
        let app = starten(bereiche: nil)
        // Wie vor der Änderung: Historie ohne Tab-Leiste.
        XCTAssertTrue(app.buttons["historie.zeile.7"].waitForExistence(timeout: 10))
        XCTAssertEqual(app.tabBars.buttons.count, 0, "Mit nur einem Bereich bleibt die Tab-Leiste verborgen")
        XCTAssertFalse(reiter(app, "Archiv").exists)
        XCTAssertTrue(app.buttons["haupt.einstellungen"].exists)
        XCTAssertTrue(app.buttons["haupt.hinzufuegen"].exists)
    }
}
