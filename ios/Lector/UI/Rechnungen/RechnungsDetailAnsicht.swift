import SwiftUI
import UIKit

/// Detail einer Rechnung (`ios-alltag` 4.2 bis 4.4): GiroCode, Zahldaten zum Kopieren und Korrigieren,
/// „überwiesen“, Verweis auf die Dokumentansicht und – mit dem Bereich `sevdesk` – der SevDesk-Abschnitt.
///
/// `aktualisiert` meldet jeden neuen Stand der Rechnung an die Liste. Der Verweis aufs Dokument ist ein
/// `NavigationLink(value: DokumentZiel(…))`; das Ziel registriert die Ansicht, die die Dokumentansicht liefert.
struct RechnungsDetailAnsicht: View {
    let bereiche: BereichsModell
    @State private var modell: RechnungsModell
    @State private var formularOffen = false
    @Environment(\.dismiss) private var dismiss

    init(
        id: Int, client: APIClient, bereiche: BereichsModell, live: LiveZentrale,
        aktualisiert: (@MainActor (RechnungDetailDTO) -> Void)? = nil
    ) {
        self.bereiche = bereiche
        _modell = State(initialValue: RechnungsModell(
            id: id, client: client, bereiche: bereiche, live: live, aktualisiert: aktualisiert))
    }

    var body: some View {
        Group {
            if modell.verschwunden {
                ContentUnavailableView(RechnungsModell.verschwundenText, systemImage: "eurosign.circle")
                    .accessibilityIdentifier("rechnung.verschwunden")
            } else {
                LadezustandInhalt(zustand: modell.ladezustand, erneut: { Task { await modell.laden() } }) {
                    if let rechnung = modell.rechnung {
                        inhalt(rechnung)
                    }
                }
            }
        }
        .navigationTitle("Rechnung")
        .navigationBarTitleDisplayMode(.inline)
        .task { await modell.betreiben() }
        .onChange(of: modell.verschwunden) { _, neu in if neu { dismiss() } }
        .sheet(isPresented: $formularOffen) { ZahldatenFormular(modell: modell) }
        .accessibilityIdentifier("rechnung.detail")
    }

    private func inhalt(_ rechnung: RechnungDetailDTO) -> some View {
        List {
            kopf(rechnung)
            meldungen(rechnung)
            giroCode(rechnung)
            zahldaten(rechnung)
            aktionen(rechnung)
            if bereiche.sevdeskAktiv, let sevdesk = rechnung.sevdesk {
                SevdeskAbschnitt(modell: modell, rechnung: rechnung, sevdesk: sevdesk)
            }
        }
        .refreshable { await modell.laden(still: true) }
    }

    // MARK: Abschnitte

    private func kopf(_ rechnung: RechnungDetailDTO) -> some View {
        Section {
            VStack(alignment: .leading, spacing: 6) {
                Text(rechnung.title ?? "Ohne Titel").font(.title3.bold())
                if let korrespondent = rechnung.correspondent { Text(korrespondent).foregroundStyle(.secondary) }
                Text(RechnungsDarstellung.betrag(rechnung.amount, waehrung: rechnung.currency))
                    .font(.title2.monospacedDigit())
                    .accessibilityIdentifier("rechnung.betrag")
                Text("Dokumentdatum \(RechnungsDarstellung.tag(rechnung.documentDate))")
                    .font(.subheadline).foregroundStyle(.secondary)
                RechnungsMarken(giroStatus: rechnung.giroStatus, sevdeskStatus: rechnung.sevdeskStatus, paid: rechnung.paid)
                    .accessibilityIdentifier("rechnung.marken")
            }
            if bereiche.archivAktiv {
                NavigationLink(value: DokumentZiel(paperlessId: rechnung.paperlessId)) {
                    Label("Dokument ansehen", systemImage: "doc.text")
                }
                .accessibilityIdentifier("rechnung.dokument")
            }
        }
    }

    @ViewBuilder
    private func meldungen(_ rechnung: RechnungDetailDTO) -> some View {
        let fehler = [modell.aktionsFehler, rechnung.errorMessage.map { "Grund: \($0)" }].compactMap { $0 }
        if !fehler.isEmpty || modell.geaendertHinweis != nil {
            Section {
                ForEach(fehler, id: \.self) { Fehlerflaeche(text: $0) }
                if let hinweis = modell.geaendertHinweis { Fehlerflaeche(text: hinweis, art: .hinweis) }
            }
            .listRowInsets(EdgeInsets())
            .listRowBackground(Color.clear)
        }
    }

    private func giroCode(_ rechnung: RechnungDetailDTO) -> some View {
        Section("GiroCode") {
            if let epc = rechnung.epcPayload {
                if let bild = GiroCode.bild(fuer: epc) {
                    VStack(spacing: 8) {
                        Image(uiImage: bild)
                            .resizable()
                            .interpolation(.none)
                            .scaledToFit()
                            .frame(maxWidth: 260)
                            .accessibilityLabel("GiroCode")
                            .accessibilityIdentifier("rechnung.girocode")
                        Text("Mit der Banking-App scannen, um die Überweisung vorauszufüllen.")
                            .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                } else {
                    Text("Der GiroCode konnte nicht erzeugt werden.").foregroundStyle(.secondary)
                        .accessibilityIdentifier("rechnung.girocode.hinweis")
                }
            } else {
                Label(GiroCode.hinweis(giroStatus: rechnung.giroStatus), systemImage: "qrcode")
                    .foregroundStyle(rechnung.giroStatus == "failed" ? Color.rot : Color.secondary)
                    .accessibilityIdentifier("rechnung.girocode.hinweis")
            }
        }
    }

    private func zahldaten(_ rechnung: RechnungDetailDTO) -> some View {
        Section("Zahldaten") {
            KopierZeile(titel: "Empfänger", wert: rechnung.creditorName, kennung: "empfaenger")
            KopierZeile(titel: "IBAN", wert: rechnung.iban, kennung: "iban")
            KopierZeile(titel: "BIC", wert: rechnung.bic, kennung: "bic")
            KopierZeile(
                titel: "Betrag (\(rechnung.currency))",
                wert: rechnung.amount.map { RechnungsDarstellung.betragEingabe($0) }, kennung: "betrag")
            KopierZeile(titel: "Verwendungszweck", wert: rechnung.purpose, kennung: "zweck")
            Button {
                formularOffen = true
            } label: {
                Label("Zahldaten bearbeiten", systemImage: "pencil")
            }
            .accessibilityIdentifier("rechnung.zahldaten.bearbeiten")
        }
    }

    private func aktionen(_ rechnung: RechnungDetailDTO) -> some View {
        Section {
            Button {
                Task { await modell.ueberwiesenSetzen(!rechnung.paid) }
            } label: {
                Label(
                    rechnung.paid ? "Überweisung zurücksetzen" : "Als überwiesen markieren",
                    systemImage: rechnung.paid ? "arrow.uturn.backward.circle" : "checkmark.circle")
            }
            .disabled(modell.aktionLaeuft)
            .accessibilityIdentifier("rechnung.ueberwiesen")
        }
    }
}

/// Eine Zeile „Titel, Wert“ mit Knopf zum Kopieren (Zwischenablage). Ohne Wert zeigt sie einen Strich.
private struct KopierZeile: View {
    let titel: String
    let wert: String?
    let kennung: String
    @State private var kopiert = false

    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(titel).font(.caption).foregroundStyle(.secondary)
                Text(wert.flatMap { $0.isEmpty ? nil : $0 } ?? "—")
                    .textSelection(.enabled)
                    .accessibilityIdentifier("rechnung.\(kennung)")
            }
            Spacer()
            if let wert, !wert.isEmpty {
                Button {
                    UIPasteboard.general.string = wert
                    kopiert = true
                    Task {
                        try? await Task.sleep(for: .seconds(1.5))
                        kopiert = false
                    }
                } label: {
                    Label(kopiert ? "Kopiert" : "Kopieren", systemImage: kopiert ? "checkmark" : "doc.on.doc")
                        .labelStyle(.iconOnly)
                }
                .buttonStyle(.borderless)
                .accessibilityLabel("\(titel) kopieren")
                .accessibilityIdentifier("rechnung.\(kennung).kopieren")
                .sensoryFeedback(.success, trigger: kopiert) { _, neu in neu }
            }
        }
    }
}

/// Formular für die Zahldaten (4.3). Der Betrag nimmt das deutsche Dezimalkomma; Feldfehler des Dienstes
/// stehen am Feld.
private struct ZahldatenFormular: View {
    let modell: RechnungsModell
    @Environment(\.dismiss) private var schliessen

    var body: some View {
        @Bindable var modell = modell
        NavigationStack {
            Form {
                feld("Empfänger", text: $modell.eingabe.empfaenger, schluessel: "creditor_name", kennung: "empfaenger")
                feld("IBAN", text: $modell.eingabe.iban, schluessel: "iban", kennung: "iban", gross: true)
                feld("BIC", text: $modell.eingabe.bic, schluessel: "bic", kennung: "bic", gross: true)
                feld("Betrag", text: $modell.eingabe.betrag, schluessel: "amount", kennung: "betrag", dezimal: true)
                feld("Verwendungszweck", text: $modell.eingabe.zweck, schluessel: "purpose", kennung: "zweck")
                if let fehler = modell.aktionsFehler {
                    Section { Fehlerflaeche(text: fehler) }.listRowInsets(EdgeInsets())
                }
            }
            .navigationTitle("Zahldaten")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Abbrechen") {
                        modell.formularVerwerfen()
                        schliessen()
                    }
                    .accessibilityIdentifier("zahldaten.abbrechen")
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Sichern") {
                        Task { if await modell.zahldatenSpeichern() { schliessen() } }
                    }
                    .disabled(modell.aktionLaeuft || !modell.formularGeaendert)
                    .accessibilityIdentifier("zahldaten.sichern")
                }
            }
        }
        .interactiveDismissDisabled(modell.formularGeaendert)
        .accessibilityIdentifier("zahldaten.formular")
    }

    private func feld(
        _ titel: String, text: Binding<String>, schluessel: String, kennung: String,
        gross: Bool = false, dezimal: Bool = false
    ) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(titel).font(.caption).foregroundStyle(.secondary)
            TextField(titel, text: text)
                .keyboardType(dezimal ? .decimalPad : .default)
                .textInputAutocapitalization(gross ? .characters : .sentences)
                .autocorrectionDisabled(gross || dezimal)
                .accessibilityIdentifier("zahldaten.\(kennung)")
            if let fehler = modell.feldFehler[schluessel] {
                Text(fehler).font(.footnote).foregroundStyle(Color.rot)
                    .accessibilityIdentifier("zahldaten.\(kennung).fehler")
            }
        }
    }
}
