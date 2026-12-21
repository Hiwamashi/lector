import XCTest

/// Rechnungen gegen die Attrappe (`UITestRechnungen`): Liste, GiroCode, überwiesen, Zahldaten, SevDesk.
final class RechnungenUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    @MainActor
    private func starten(bereiche: String = "alle") -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = [
            "-UITEST_ATTRAPPE", "-UITEST_ADRESSE_GESETZT", "-UITEST_ANGEMELDET", "-UITEST_AUTH_MODUS", "oidc",
            "-UITEST_BEREICHE", bereiche,
        ]
        app.launch()
        return app
    }

    @MainActor
    private func listeOeffnen(_ app: XCUIApplication) {
        let reiter = app.tabBars.buttons["Rechnungen"]
        XCTAssertTrue(reiter.waitForExistence(timeout: 10), "Reiter Rechnungen fehlt")
        reiter.tap()
        XCTAssertTrue(app.buttons["rechnungen.zeile.101"].waitForExistence(timeout: 10), "Rechnung 101 fehlt in der Liste")
    }

    @MainActor
    func testListeZeigtNurOffeneUndNachUmschaltenAlle() {
        let app = starten()
        listeOeffnen(app)
        XCTAssertTrue(app.buttons["rechnungen.zeile.102"].exists)
        XCTAssertFalse(app.buttons["rechnungen.zeile.103"].exists, "Überwiesene Rechnungen stehen nicht unter „offen“")
        // Der Schalter sitzt am rechten Rand der Zeile; die Mitte der Zeile schaltet nicht.
        app.switches["rechnungen.offen"].coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.5)).tap()
        XCTAssertTrue(app.buttons["rechnungen.zeile.103"].waitForExistence(timeout: 5))
    }

    @MainActor
    func testRechnungGiroCodeSichtbarUndUeberwiesen() {
        let app = starten()
        listeOeffnen(app)
        app.buttons["rechnungen.zeile.101"].tap()
        XCTAssertTrue(app.images["rechnung.girocode"].waitForExistence(timeout: 10), "GiroCode fehlt")
        let kopieren = app.buttons["rechnung.iban.kopieren"]
        for _ in 0..<6 where !kopieren.isHittable { app.swipeUp() }
        XCTAssertTrue(kopieren.isHittable, "Die IBAN steht zum Kopieren da")

        let knopf = app.buttons["rechnung.ueberwiesen"]
        for _ in 0..<6 where !knopf.isHittable { app.swipeUp() }
        XCTAssertTrue(knopf.isHittable)
        XCTAssertEqual(knopf.label, "Als überwiesen markieren")
        knopf.tap()
        let zurueck = app.buttons["Überweisung zurücksetzen"]
        XCTAssertTrue(zurueck.waitForExistence(timeout: 5), "Nach dem Markieren heißt der Knopf „Überweisung zurücksetzen“")

        // Zurück in der Liste (offen) ist die Rechnung weg.
        app.navigationBars.buttons.firstMatch.tap()
        XCTAssertTrue(app.buttons["rechnungen.zeile.102"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["rechnungen.zeile.101"].exists)
    }

    @MainActor
    func testUngueltigeZahldatenZeigenHinweisStattGiroCode() {
        let app = starten()
        listeOeffnen(app)
        app.buttons["rechnungen.zeile.102"].tap()
        XCTAssertTrue(app.staticTexts["Zahldaten ungültig"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.images["rechnung.girocode"].exists)
    }

    @MainActor
    func testZahldatenKorrigierenErzeugtGiroCode() {
        let app = starten()
        listeOeffnen(app)
        app.buttons["rechnungen.zeile.102"].tap()
        XCTAssertTrue(app.buttons["rechnung.zahldaten.bearbeiten"].waitForExistence(timeout: 10))
        app.buttons["rechnung.zahldaten.bearbeiten"].tap()
        let empfaenger = app.textFields["zahldaten.empfaenger"]
        XCTAssertTrue(empfaenger.waitForExistence(timeout: 5))
        empfaenger.tap()
        empfaenger.typeText("Server Service GmbH")
        let iban = app.textFields["zahldaten.iban"]
        iban.tap()
        iban.clearAndType("DE89370400440532013000")
        app.buttons["zahldaten.sichern"].tap()
        XCTAssertTrue(app.images["rechnung.girocode"].waitForExistence(timeout: 10), "Nach dem Speichern steht der GiroCode")
    }

    @MainActor
    func testSevdeskAbschnittNurMitBereichUndExportMitRueckfrage() {
        let app = starten(bereiche: "rechnungen")
        listeOeffnen(app)
        app.buttons["rechnungen.zeile.101"].tap()
        XCTAssertTrue(app.images["rechnung.girocode"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["sevdesk.export"].exists, "Ohne den Bereich sevdesk gibt es keinen Export")

        let mit = starten(bereiche: "alle")
        listeOeffnen(mit)
        mit.buttons["rechnungen.zeile.101"].tap()
        let export = mit.buttons["sevdesk.export"]
        XCTAssertTrue(mit.images["rechnung.girocode"].waitForExistence(timeout: 10))
        for _ in 0..<6 where !export.isHittable { mit.swipeUp() }
        XCTAssertTrue(export.isHittable, "Der Export-Knopf ist nach dem Scrollen erreichbar")
        export.tap()
        XCTAssertTrue(mit.alerts["Vor dem Export klären"].waitForExistence(timeout: 5), "Die Rückfrage erscheint")
        mit.alerts.buttons["Trotzdem exportieren"].tap()
        XCTAssertTrue(mit.staticTexts["Bereits exportiert"].waitForExistence(timeout: 5))
    }
}

private extension XCUIElement {
    func clearAndType(_ text: String) {
        guard let aktuell = value as? String, !aktuell.isEmpty else { typeText(text); return }
        press(forDuration: 1.0)
        typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: aktuell.count) + text)
    }
}
