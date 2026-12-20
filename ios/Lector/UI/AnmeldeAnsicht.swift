import SwiftUI

/// Anmeldung im Modus `oidc`: kein Formular, nur der Knopf „Mit KIT-Plattform anmelden“ (Anmeldefenster
/// des Systems). Kennt die App den Zugangsmodus nicht, zeigt sie stattdessen einen Hinweis.
struct AnmeldeAnsicht: View {
    let modell: SitzungsModell

    var body: some View {
        ScrollViewReader { leser in
            ScrollView {
                if modell.authModus == .oidc { plattformAnmeldung } else { modusUnbekannt }
            }
            // Ein Fehler ist sonst nur sichtbar, wenn er zufällig im Bild liegt, und VoiceOver hört nichts.
            .onChange(of: modell.fehlermeldung, initial: true) { _, neu in
                guard let neu else { return }
                AccessibilityNotification.Announcement(neu).post()
                Task { @MainActor in leser.scrollTo("meldung", anchor: .center) }
            }
        }
    }

    private var plattformAnmeldung: some View {
        VStack(alignment: .leading, spacing: 24) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Anmelden").font(.largeTitle.bold())
                Text("Melde dich mit deinem Konto der KIT-Plattform an.").foregroundStyle(.secondary)
                if let adresse = modell.serverAdresse {
                    Text(adresse.absoluteString).font(.footnote).foregroundStyle(.secondary)
                        .accessibilityIdentifier("anmeldung.server")
                }
            }

            if let meldung = modell.fehlermeldung {
                Fehlerflaeche(text: meldung, art: .fehler)
                    .id("meldung")
                    .accessibilityIdentifier("anmeldung.fehler")
            }

            Button {
                Task { await modell.anmeldenUeberPlattform() }
            } label: {
                Group {
                    if modell.laeuft {
                        ProgressView().tint(.akzentAuf).accessibilityLabel("Anmeldung läuft")
                    } else {
                        Text("Mit KIT-Plattform anmelden")
                    }
                }
                .font(.headline)
                .foregroundStyle(.akzentAuf)
                .frame(maxWidth: .infinity, minHeight: 48)
                .background(.akzent, in: RoundedRectangle(cornerRadius: 10))
            }
            .disabled(modell.laeuft)
            .accessibilityIdentifier("anmeldung.plattform")

            Button("Anderen Server einrichten") {
                Task { await modell.serverWechseln() }
            }
            .font(.subheadline)
            .frame(maxWidth: .infinity)
            .accessibilityIdentifier("anmeldung.serverWechseln")
        }
        .padding(24)
        .frame(maxWidth: 480)
        .frame(maxWidth: .infinity)
    }

    /// Modus `none` ist hier nie zu sehen (keine Anmeldung nötig). Jeder andere Modus als `oidc`, auch
    /// der frühere `paperless`, kennt diese App-Version nicht: Hinweis statt Anmeldung.
    private var modusUnbekannt: some View {
        VStack(alignment: .leading, spacing: 24) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Anmelden").font(.largeTitle.bold())
                if let adresse = modell.serverAdresse {
                    Text(adresse.absoluteString).font(.footnote).foregroundStyle(.secondary)
                        .accessibilityIdentifier("anmeldung.server")
                }
            }

            Fehlerflaeche(
                text: "Dieser Lector verlangt eine Anmeldung, die diese App-Version nicht kennt. Bitte aktualisiere die App oder prüfe den Server.",
                art: .hinweis)
                .accessibilityIdentifier("anmeldung.modusUnbekannt")

            Button("Anderen Server einrichten") {
                Task { await modell.serverWechseln() }
            }
            .font(.subheadline)
            .frame(maxWidth: .infinity)
            .accessibilityIdentifier("anmeldung.serverWechseln")
        }
        .padding(24)
        .frame(maxWidth: 480)
        .frame(maxWidth: .infinity)
    }
}
