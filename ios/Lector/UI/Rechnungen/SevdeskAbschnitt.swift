import SwiftUI

/// SevDesk-Abschnitt des Rechnungsdetails (4.4, nur mit dem Bereich `sevdesk`): Einstufung, Abgleich mit
/// Kandidaten, Sperren, Export mit Rückfrage und Stand des Belegabzugs.
struct SevdeskAbschnitt: View {
    let modell: RechnungsModell
    let rechnung: RechnungDetailDTO
    let sevdesk: RechnungSevdeskDTO

    var body: some View {
        Group {
            kontext
            abgleich
            export
            stand
        }
        .alert(
            "Vor dem Export klären",
            isPresented: Binding(get: { modell.rueckfrage != nil }, set: { if !$0 { modell.rueckfrageVerwerfen() } }),
            presenting: modell.rueckfrage
        ) { _ in
            Button("Trotzdem exportieren") { Task { await modell.rueckfrageBestaetigen() } }
            Button("Abbrechen", role: .cancel) { modell.rueckfrageVerwerfen() }
        } message: { rueckfrage in
            Text(rueckfrage.gruende.joined(separator: "\n") + "\n\nTrotzdem nach SevDesk exportieren?")
        }
    }

    private var kontext: some View {
        Section("Kontext") {
            let kontext = sevdesk.context
            HStack {
                Text(RechnungsDarstellung.kontext(kontext.bucket))
                    .accessibilityIdentifier("sevdesk.kontext")
                Spacer()
                if kontext.confidence != nil { Text(RechnungsDarstellung.prozent(kontext.confidence)).foregroundStyle(.secondary) }
            }
            if let quelle = RechnungsDarstellung.quelle(kontext) {
                Text("Quelle: \(quelle)").font(.footnote).foregroundStyle(.secondary)
            }
            if let begruendung = RechnungsDarstellung.begruendung(kontext) {
                Text("Begründung: \(begruendung)").font(.footnote).foregroundStyle(.secondary)
            }
        }
    }

    private var abgleich: some View {
        Section("SevDesk-Abgleich") {
            Text(RechnungsDarstellung.abgleich(sevdesk.match.state))
                .accessibilityIdentifier("sevdesk.abgleich")
            if let beleg = sevdesk.match.voucherId, ["in_sevdesk", "missing_in_sevdesk"].contains(sevdesk.match.state) {
                Text("Beleg \(beleg)").font(.footnote).foregroundStyle(.secondary)
            }
            if let kandidaten = rechnung.candidates, !kandidaten.isEmpty {
                Text("Diese Belege in SevDesk haben denselben Betrag und ein ähnliches Datum. Entscheide, ob es derselbe Beleg ist.")
                    .font(.footnote).foregroundStyle(.secondary)
                ForEach(kandidaten) { kandidat in
                    KandidatZeile(modell: modell, kandidat: kandidat, waehrung: rechnung.currency)
                }
            }
        }
    }

    private var export: some View {
        Section("Export") {
            if let hart = sevdesk.blockers.hard {
                Label("Export gesperrt: \(hart)", systemImage: "lock")
                    .accessibilityIdentifier("sevdesk.sperre")
            }
            if let meldung = modell.exportMeldung {
                Fehlerflaeche(text: meldung.text, art: meldung.art)
                    .listRowInsets(EdgeInsets())
                    .accessibilityIdentifier("sevdesk.exportmeldung")
            }
            if !sevdesk.blockers.reasons.isEmpty && sevdesk.blockers.hard == nil {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Vor dem Export zu klären").font(.footnote.bold())
                    ForEach(sevdesk.blockers.reasons, id: \.self) { Text("• \($0)").font(.footnote) }
                }
            }
            if let beleg = rechnung.sevdeskVoucherId {
                Text("Beleg-ID: \(beleg)").font(.footnote).foregroundStyle(.secondary)
            }
            Button {
                Task { await modell.exportieren() }
            } label: {
                HStack {
                    Label(modell.exportTitel, systemImage: "square.and.arrow.up")
                    if modell.exportLaeuft { Spacer(); ProgressView() }
                }
            }
            .disabled(!modell.exportMoeglich)
            .accessibilityIdentifier("sevdesk.export")
        }
    }

    private var stand: some View {
        Section("Belegabzug") {
            if let stand = modell.sevdeskStand {
                Text(stand.lastSuccessAt.map { "Letzter Abruf: \(Zeitanzeige.text($0))" } ?? "Noch kein erfolgreicher Abruf")
                    .font(.footnote).foregroundStyle(.secondary)
                if let fehler = stand.lastError {
                    Text("Letzter Fehler: \(fehler)").font(.footnote).foregroundStyle(Color.rot)
                }
            }
            if let meldung = modell.abrufMeldung {
                Fehlerflaeche(text: meldung.text, art: meldung.art).listRowInsets(EdgeInsets())
            }
            Button {
                Task { await modell.sevdeskAbrufen() }
            } label: {
                HStack {
                    Label("Neu abrufen", systemImage: "arrow.clockwise")
                    if modell.abrufLaeuft { Spacer(); ProgressView() }
                }
            }
            .disabled(modell.abrufLaeuft)
            .accessibilityIdentifier("sevdesk.abrufen")
        }
    }
}

private struct KandidatZeile: View {
    let modell: RechnungsModell
    let kandidat: RechnungKandidatDTO
    let waehrung: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                if let url = URL(string: kandidat.url), url.scheme == "https" || url.scheme == "http" {
                    Link("Beleg \(kandidat.voucherId)", destination: url)
                } else {
                    Text("Beleg \(kandidat.voucherId)")
                }
                Spacer()
                Text("Score \(RechnungsDarstellung.score(kandidat.score))").font(.footnote).foregroundStyle(.secondary)
            }
            Text([kandidat.supplier, kandidat.date, kandidat.amount.map { RechnungsDarstellung.betrag($0, waehrung: kandidat.currency ?? waehrung) }]
                .compactMap { $0 }.joined(separator: " · "))
                .font(.footnote).foregroundStyle(.secondary)
            HStack {
                Button("Derselbe Beleg") { Task { await modell.belegEntscheiden(kandidat.voucherId, .bestaetigen) } }
                    .accessibilityIdentifier("sevdesk.kandidat.\(kandidat.voucherId).bestaetigen")
                Button("Anderer Beleg") { Task { await modell.belegEntscheiden(kandidat.voucherId, .verwerfen) } }
                    .accessibilityIdentifier("sevdesk.kandidat.\(kandidat.voucherId).verwerfen")
            }
            .buttonStyle(.bordered)
            .disabled(modell.aktionLaeuft)
        }
    }
}
