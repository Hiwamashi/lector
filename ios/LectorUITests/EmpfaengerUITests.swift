import XCTest

/// Reiter Empfänger gegen den Attrappen-Dienst (`UITestEmpfaenger`): Zeilen 1303 (Vorschlag),
/// 1302 (Empfänger „Erika Muster“) und 1301 (ohne Empfänger).
final class EmpfaengerUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    @MainActor
    private func starten(_ bereiche: String = "alle") -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-UITEST_ATTRAPPE", "-UITEST_ADRESSE_GESETZT", "-UITEST_ANGEMELDET",
                               "-UITEST_AUTH_MODUS", "oidc", "-UITEST_BEREICHE", bereiche]
        app.launch()
        let reiter = app.tabBars.buttons["Empfänger"]
        XCTAssertTrue(reiter.waitForExistence(timeout: 10), "Reiter Empfänger fehlt")
        reiter.tap()
        return app
    }

    @MainActor
    func testEmpfaengerSetzen() {
        let app = starten()
        let menue = app.buttons["empfaenger.menu.1301"]
        XCTAssertTrue(menue.waitForExistence(timeout: 10), "Zeile 1301 fehlt")
        XCTAssertTrue(menue.label.contains("Kein Empfänger"))
        menue.tap()
        let option = app.buttons["Max Mustermann"]
        XCTAssertTrue(option.waitForExistence(timeout: 5))
        option.tap()
        let gesetzt = NSPredicate(format: "label CONTAINS 'Max Mustermann'")
        expectation(for: gesetzt, evaluatedWith: app.buttons["empfaenger.menu.1301"])
        waitForExpectations(timeout: 10)
    }

    @MainActor
    func testEmpfaengerEntfernen() {
        let app = starten()
        let menue = app.buttons["empfaenger.menu.1302"]
        XCTAssertTrue(menue.waitForExistence(timeout: 10))
        XCTAssertTrue(menue.label.contains("Erika Muster"))
        menue.tap()
        let kein = app.buttons["— kein —"]
        XCTAssertTrue(kein.waitForExistence(timeout: 5))
        kein.tap()
        expectation(for: NSPredicate(format: "label CONTAINS 'Kein Empfänger'"), evaluatedWith: app.buttons["empfaenger.menu.1302"])
        waitForExpectations(timeout: 10)
    }

    @MainActor
    func testVorschlagUebernehmen() {
        let app = starten()
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'KI: Max Mustermann (88 %)'")).firstMatch
            .waitForExistence(timeout: 10), "Vorschlag mit Sicherheit fehlt")
        XCTAssertTrue(app.staticTexts["Name im Anschriftenfeld"].exists, "Begründung fehlt")
        app.buttons["empfaenger.uebernehmen.1303"].tap()
        expectation(for: NSPredicate(format: "label CONTAINS 'Max Mustermann'"), evaluatedWith: app.buttons["empfaenger.menu.1303"])
        waitForExpectations(timeout: 10)
        XCTAssertFalse(app.buttons["empfaenger.uebernehmen.1303"].exists, "Mit Empfänger entfällt der Vorschlag")
    }

    @MainActor
    func testVorschlagAnfordernNurMitFunktion() {
        let ohne = starten("empfaenger")
        XCTAssertTrue(ohne.buttons["empfaenger.menu.1301"].waitForExistence(timeout: 10))
        XCTAssertFalse(ohne.buttons["empfaenger.anfordern.1301"].exists, "Ohne recipient_suggestions kein Knopf")
        ohne.terminate()

        let mit = starten("empfaenger,vorschlaege")
        let anfordern = mit.buttons["empfaenger.anfordern.1301"]
        XCTAssertTrue(anfordern.waitForExistence(timeout: 10))
        anfordern.tap()
        XCTAssertTrue(mit.buttons["empfaenger.uebernehmen.1301"].waitForExistence(timeout: 10), "Angeforderter Vorschlag fehlt")
    }

    @MainActor
    func testFilterOhneEmpfaenger() {
        let app = starten()
        XCTAssertTrue(app.buttons["empfaenger.menu.1302"].waitForExistence(timeout: 10))
        // Die Zeile umfasst Beschriftung und Schalter; getippt wird auf den Schalter rechts.
        app.switches["empfaenger.filter"].coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
        expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: app.buttons["empfaenger.menu.1302"])
        waitForExpectations(timeout: 10)
        XCTAssertTrue(app.buttons["empfaenger.menu.1301"].exists)
    }
}
