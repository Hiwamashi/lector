import SwiftUI

/// Dokumentansicht eines Paperless-Dokuments (`ios-alltag` Gruppe 3): alle Felder, Notizen,
/// Empfänger, Verweise auf Rechnung und Vorgang, Datei ansehen, Bearbeiten, Notizen und Löschen.
///
/// Wird vom Archiv geöffnet und von anderen Bereichen (Rechnungsdetail, Vorgang) mit
/// `DokumentAnsicht(paperlessId:client:bereiche:live:)`. Der Verweis auf die Rechnung ist ein
/// `NavigationLink(value: RechnungsZiel)`; die Zielansicht registriert der Rechnungen-Bereich.
/// `geaendert` und `geloescht` melden Änderungen an eine Liste dahinter.
struct DokumentAnsicht: View {
    let client: APIClient
    let bereiche: BereichsModell
    let live: LiveZentrale
    @State private var modell: DokumentModell
    @State private var loeschenFragen = false
    @State private var notizZuLoeschen: NotizDTO?
    @Environment(\.dismiss) private var dismiss

    init(
        paperlessId: Int, client: APIClient, bereiche: BereichsModell, live: LiveZentrale,
        geaendert: @escaping (PaperlessDokumentDTO) -> Void = { _ in },
        geloescht: @escaping (Int) -> Void = { _ in }
    ) {
        self.client = client
        self.bereiche = bereiche
        self.live = live
        _modell = State(initialValue: DokumentModell(
            paperlessId: paperlessId, client: client, bereiche: bereiche, live: live,
            geaendert: geaendert, geloescht: geloescht))
    }

    var body: some View {
        LadezustandInhalt(zustand: modell.ladezustand, erneut: { Task { await modell.laden() } }) {
            if let dokument = modell.dokument { inhalt(dokument) }
        }
        .navigationTitle(modell.dokument?.title ?? "Dokument")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { werkzeugleiste }
        .navigationDestination(for: VorgangsZiel.self) { ziel in
            VorgangVerweis(id: ziel.id, client: client, live: live)
        }
        .task { await modell.starten() }
        .onChange(of: modell.geloescht) { _, neu in if neu { dismiss() } }
        .confirmationDialog(
            "„\(modell.dokument?.title ?? "Dokument")“ löschen?", isPresented: $loeschenFragen, titleVisibility: .visible
        ) {
            Button("Dokument löschen", role: .destructive) { Task { await modell.loeschen() } }
                .accessibilityIdentifier("dokument.loeschenBestaetigen")
            Button("Abbrechen", role: .cancel) {}
        } message: {
            Text("Das Dokument wandert in den Papierkorb von Paperless und lässt sich dort wiederherstellen. Lector vergisst dabei eine zugehörige Rechnung und die Empfänger-Zuordnung.")
        }
        .confirmationDialog(
            "Notiz löschen?", isPresented: Binding(get: { notizZuLoeschen != nil }, set: { if !$0 { notizZuLoeschen = nil } }),
            titleVisibility: .visible, presenting: notizZuLoeschen
        ) { notiz in
            Button("Notiz löschen", role: .destructive) { Task { await modell.notizLoeschen(notiz) } }
                .accessibilityIdentifier("dokument.notizLoeschenBestaetigen")
            Button("Abbrechen", role: .cancel) {}
        } message: { notiz in
            Text("„\(notiz.text)“ wird in Paperless entfernt.")
        }
        .confirmationDialog(
            "Neu anlegen: \((modell.formular?.rueckfrage ?? []).joined(separator: ", "))?",
            isPresented: Binding(
                get: { modell.formular?.rueckfrage != nil },
                set: { if !$0 { modell.formular?.rueckfrageAblehnen() } }),
            titleVisibility: .visible
        ) {
            Button("Neu anlegen und speichern") { Task { await modell.bestaetigen() } }
                .accessibilityIdentifier("bearbeiten.neuBestaetigen")
            Button("Abbrechen", role: .cancel) {}
        } message: {
            Text("Diese Namen gibt es in Paperless noch nicht. Sie werden beim Speichern angelegt.")
        }
        .accessibilityIdentifier("dokument.ansicht")
    }

    // MARK: - Werkzeugleiste

    @ToolbarContentBuilder
    private var werkzeugleiste: some ToolbarContent {
        if let formular = modell.formular {
            ToolbarItem(placement: .cancellationAction) {
                Button("Abbrechen") { modell.bearbeitenAbbrechen() }
                    .accessibilityIdentifier("dokument.abbrechen")
            }
            ToolbarItem(placement: .confirmationAction) {
                Button("Sichern") { Task { await modell.speichern() } }
                    .disabled(!formular.istGeaendert || formular.beschaeftigt)
                    .accessibilityIdentifier("dokument.sichern")
            }
        } else if modell.dokument != nil {
            ToolbarItem(placement: .primaryAction) {
                Button("Bearbeiten") { modell.bearbeiten() }
                    .accessibilityIdentifier("dokument.bearbeiten")
            }
        }
    }

    // MARK: - Inhalt

    private func inhalt(_ dokument: PaperlessDokumentDTO) -> some View {
        List {
            Section {
                Text(dokument.title).font(.title3.bold())
                    .accessibilityIdentifier("dokument.titel")
                if let hinweis = modell.hinweis {
                    Fehlerflaeche(text: hinweis, art: .hinweis)
                        .accessibilityIdentifier("dokument.hinweis")
                }
                if let fehler = modell.fehler {
                    Fehlerflaeche(text: fehler)
                        .accessibilityIdentifier("dokument.fehler")
                }
                NavigationLink {
                    DateiBetrachter(titel: dokument.title, quelle: modell.dateiQuelle)
                } label: {
                    Label("Datei ansehen", systemImage: "doc.text.magnifyingglass")
                }
                .accessibilityIdentifier("dokument.datei")
            }

            verweise(dokument)

            Section("Angaben aus Paperless") {
                if let formular = modell.formular {
                    MetadatenFormular(modell: formular)
                    zeile("Hinzugefügt", dokument.added?.anzeige ?? "—")
                    zeile("Seiten", dokument.pageCount.map(String.init) ?? "—")
                    zeile("Paperless-ID", String(dokument.paperlessId))
                } else {
                    zeile("Korrespondent", dokument.correspondent ?? "—")
                    zeile("Dokumenttyp", dokument.documentType ?? "—")
                    zeile("Ausgestellt", dokument.created?.anzeige ?? "—")
                    zeile("Hinzugefügt", dokument.added?.anzeige ?? "—")
                    zeile("Archivnummer (ASN)", dokument.archiveSerialNumber.map(String.init) ?? "—")
                    zeile("Seiten", dokument.pageCount.map(String.init) ?? "—")
                    zeile("Paperless-ID", String(dokument.paperlessId))
                    zeile("Tags", dokument.tags.isEmpty ? "—" : dokument.tags.joined(separator: ", "))
                }
            }

            Section("Felder") {
                if dokument.customFields.isEmpty {
                    Text("—").foregroundStyle(.textLeise)
                } else {
                    ForEach(dokument.customFields, id: \.name) { feld in zeile(feld.name, feld.value) }
                }
            }

            notizen(dokument)

            if dokument.recipient.fieldPresent {
                Section("Empfänger") {
                    zeile("Empfänger", dokument.recipient.current ?? "—")
                        .accessibilityIdentifier("dokument.empfaenger")
                }
            }

            if modell.formular == nil {
                Section {
                    Button("Dokument löschen", role: .destructive) { loeschenFragen = true }
                        .disabled(modell.beschaeftigt)
                        .accessibilityIdentifier("dokument.loeschen")
                }
            }
        }
        .accessibilityIdentifier("dokument.liste")
    }

    @ViewBuilder
    private func verweise(_ dokument: PaperlessDokumentDTO) -> some View {
        let rechnung = bereiche.rechnungenAktiv ? dokument.invoiceId : nil
        if rechnung != nil || dokument.lectorDocumentId != nil {
            Section("Verweise") {
                if let rechnung {
                    NavigationLink(value: RechnungsZiel(id: rechnung)) {
                        Label("Rechnung mit GiroCode", systemImage: "eurosign.circle")
                    }
                    .accessibilityIdentifier("dokument.rechnung")
                }
                if let vorgang = dokument.lectorDocumentId {
                    NavigationLink(value: VorgangsZiel(id: vorgang)) {
                        Label("Vorgang im Eingang", systemImage: "tray")
                    }
                    .accessibilityIdentifier("dokument.vorgang")
                }
            }
        }
    }

    private func notizen(_ dokument: PaperlessDokumentDTO) -> some View {
        Section("Notizen") {
            if dokument.notes.isEmpty {
                Text("—").foregroundStyle(.textLeise)
            }
            ForEach(dokument.notes, id: \.listenId) { notiz in
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(notiz.text)
                        Text("\(notiz.author ?? "—") · \(Zeitanzeige.text(notiz.created))")
                            .font(.caption).foregroundStyle(.textLeise)
                    }
                    Spacer()
                    if notiz.id != nil {
                        Button("Löschen", role: .destructive) { notizZuLoeschen = notiz }
                            .buttonStyle(.borderless)
                            .font(.callout)
                            .accessibilityLabel("Notiz löschen")
                            .accessibilityIdentifier("dokument.notizLoeschen")
                    }
                }
            }
            VStack(alignment: .leading, spacing: 6) {
                TextField("Neue Notiz …", text: $modell.notizText, axis: .vertical)
                    .lineLimit(1...4)
                    .accessibilityIdentifier("dokument.notizText")
                if let fehler = modell.notizFehler {
                    Text(fehler).font(.footnote).foregroundStyle(.rot)
                        .accessibilityIdentifier("dokument.notizFehler")
                }
                Button("Notiz hinzufügen") { Task { await modell.notizAnlegen() } }
                    .disabled(modell.beschaeftigt)
                    .accessibilityIdentifier("dokument.notizHinzufuegen")
            }
        }
    }

    private func zeile(_ name: String, _ wert: String) -> some View {
        LabeledContent(name, value: wert)
    }
}
