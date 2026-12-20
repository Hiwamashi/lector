import XCTest

/// Einrichtung, Anmeldung und Serverwechsel gegen den Attrappen-Transport der App (Debug,
/// `UITestStart`): kein Netz, kein Keychain, keine App Group.
final class AnmeldungUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    @MainActor
    private func starten(_ zusatz: [String] = [], adresseGesetzt: Bool = true, modus: String = "oidc") -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-UITEST_ATTRAPPE", "-UITEST_AUTH_MODUS", modus]
            + (adresseGesetzt ? ["-UITEST_ADRESSE_GESETZT"] : []) + zusatz
        app.launch()
        return app
    }

    @MainActor
    private func tippen(_ feld: XCUIElement, _ text: String) {
        XCTAssertTrue(feld.waitForExistence(timeout: 10), "Feld fehlt: \(feld)")
        feld.tap()
        feld.typeText(text)
    }

    // MARK: Anmeldung

    @MainActor
    func testAnmeldungUeberPlattform() {
        let app = starten()
        XCTAssertFalse(app.textFields["anmeldung.nutzername"].exists, "Im Modus oidc gibt es kein Formular")
        let knopf = app.buttons["anmeldung.plattform"]
        XCTAssertTrue(knopf.waitForExistence(timeout: 10), "Plattform-Knopf fehlt")
        XCTAssertEqual(knopf.label, "Mit KIT-Plattform anmelden")
        knopf.tap()
        XCTAssertTrue(app.buttons["historie.zaehler.done"].waitForExistence(timeout: 10), "Historie nach Plattform-Anmeldung fehlt")
    }

    @MainActor
    func testPlattformAnmeldungAbgebrochenZeigtKeinenFehler() {
        let app = starten(["-UITEST_WEB_ABBRUCH"])
        let knopf = app.buttons["anmeldung.plattform"]
        XCTAssertTrue(knopf.waitForExistence(timeout: 10), "Plattform-Knopf fehlt")
        knopf.tap()
        XCTAssertTrue(knopf.waitForExistence(timeout: 10))
        XCTAssertTrue(knopf.isEnabled, "Knopf wieder bedienbar")
        XCTAssertFalse(app.otherElements["anmeldung.fehler"].exists, "Abbruch meldet keinen Fehler")
        XCTAssertFalse(app.buttons["historie.zaehler.done"].exists)
    }

    @MainActor
    func testFruehererModusPaperlessZeigtHinweis() {
        let app = starten(modus: "paperless")
        XCTAssertTrue(app.descendants(matching: .any)["anmeldung.modusUnbekannt"].waitForExistence(timeout: 10), "Hinweis zum unbekannten Modus fehlt")
        XCTAssertFalse(app.buttons["anmeldung.plattform"].exists)
        XCTAssertFalse(app.textFields["anmeldung.nutzername"].exists)
    }

    // MARK: Einrichtung

    @MainActor
    func testEinrichtungOhneLector() {
        let app = starten(adresseGesetzt: false)
        tippen(app.textFields["einrichtung.adresse"], "kein-lector.test")
        app.buttons["einrichtung.senden"].tap()
        let meldung = app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'kein Lector gefunden'")).firstMatch
        XCTAssertTrue(meldung.waitForExistence(timeout: 10), "Meldung „kein Lector“ fehlt")
        XCTAssertFalse(app.buttons["anmeldung.plattform"].exists)
    }

    @MainActor
    func testEinrichtungFuehrtZurAnmeldung() {
        let app = starten(adresseGesetzt: false)
        tippen(app.textFields["einrichtung.adresse"], "lector.test")
        app.buttons["einrichtung.senden"].tap()
        XCTAssertTrue(app.buttons["anmeldung.plattform"].waitForExistence(timeout: 10), "Anmeldung fehlt")
    }

    // MARK: Einstellungen

    @MainActor
    func testServerWechselnBisZurErneutenPruefung() {
        let app = starten(["-UITEST_ANGEMELDET"])
        app.buttons["haupt.einstellungen"].tap()
        XCTAssertTrue(app.buttons["einstellungen.serverWechseln"].waitForExistence(timeout: 10))
        app.buttons["einstellungen.serverWechseln"].tap()

        // Einrichtung mit der bisherigen Adresse vorausgefüllt.
        let feld = app.textFields["einrichtung.adresse"]
        XCTAssertTrue(feld.waitForExistence(timeout: 10), "Einrichtung fehlt")
        XCTAssertEqual(feld.value as? String, "https://lector.test")

        // Neue Adresse: erst ohne Lector abgewiesen, dann bestätigt; die alte Anmeldung ist beendet.
        feld.tap()
        feld.press(forDuration: 1.0)
        if app.menuItems["Alles auswählen"].waitForExistence(timeout: 2) { app.menuItems["Alles auswählen"].tap() }
        feld.typeText("kein-lector.test")
        app.buttons["einrichtung.senden"].tap()
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'kein Lector gefunden'")).firstMatch
            .waitForExistence(timeout: 10))
        feld.press(forDuration: 1.0)
        if app.menuItems["Alles auswählen"].waitForExistence(timeout: 2) { app.menuItems["Alles auswählen"].tap() }
        feld.typeText("zweiter.lector.test")
        app.buttons["einrichtung.senden"].tap()
        XCTAssertTrue(app.buttons["anmeldung.plattform"].waitForExistence(timeout: 10),
                      "Nach bestätigter Adresse muss die Anmeldung kommen (alter Schlüssel beendet)")
    }

    @MainActor
    func testAbmelden() {
        let app = starten(["-UITEST_ANGEMELDET"])
        app.buttons["haupt.einstellungen"].tap()
        app.buttons["einstellungen.abmelden"].tap()
        XCTAssertTrue(app.buttons["anmeldung.plattform"].waitForExistence(timeout: 10), "Anmeldung nach Abmelden fehlt")
    }
}
