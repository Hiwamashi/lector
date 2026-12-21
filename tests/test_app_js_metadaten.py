# ruff: noqa: E501  (eingebettetes JS in den Szenarien)
"""Prüft die Metadaten-Pflege in ``app/static/app.js`` (Change metadaten-pflege, Aufgabe 3.3):
Tag-Filter, Kennzeichnung neuer Namen, Rückfrage vor dem Löschen, Schließen der Leiste
(``X-Lector-Panel: closed``), Fehlerformular (409/422) und Listen-Refresh nach dem Speichern.

Gleicher DOM-Ersatz in Node wie in ``test_app_js_panel.py`` (dessen Harness hier um
``confirm``, Antwortköpfe und versteckte Felder in ``FormData`` ergänzt wird).
"""

from __future__ import annotations

import json
import subprocess
import textwrap
from pathlib import Path

import pytest
from test_app_js_panel import APP_JS, HARNESS, pytestmark  # noqa: F401

_ERSATZ = [
    # Antwortköpfe aus route.headers.
    (
        "text: () => Promise.resolve(inhalt) }",
        "text: () => Promise.resolve(inhalt), headers: { get: (n) => (route.headers || {})[n] || null } }",
    ),
    # Bestätigungsdialog: Antwort steuert das Szenario über config.confirm.
    (
        "global.window = win;",
        "win.confirm = (t) => { confirms.push(t); return config.confirm !== false; };\nglobal.window = win;",
    ),
    ("const focusLog = [];", "const focusLog = [];\nconst confirms = [];"),
    # FormData liest zusätzlich versteckte Eingaben, die app.js angelegt hat.
    (
        "global.FormData = function (form) { this.forEach = (cb) => form.fields.forEach(([n, v]) => cb(v, n)); };",
        "global.FormData = function (form) { this.forEach = (cb) => { form.fields.forEach(([n, v]) => cb(v, n)); "
        'form.descendants().filter((e) => e.tagName === "INPUT" && e.attrs.type === "hidden" && e.attrs.name).forEach((e) => cb(e.attrs.value || "", e.attrs.name)); }; };',
    ),
    ("  El, sleep, dispatch,", "  El, sleep, dispatch, confirms,"),
]
_HARNESS = HARNESS
for alt, neu in _ERSATZ:
    assert alt in _HARNESS, alt
    _HARNESS = _HARNESS.replace(alt, neu, 1)


def _run(script: str, tmp_path: Path, **config) -> dict:
    harness = tmp_path / "harness_metadaten.js"
    harness.write_text(_HARNESS, encoding="utf-8")
    out = subprocess.run(
        ["node", str(harness), json.dumps(config), str(APP_JS), textwrap.dedent(script)],
        capture_output=True, text=True, timeout=30,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


# Leiste offen für Dokument 12, mit einem Formular (data-panel-form, ggf. data-confirm).
_LEISTE = """
    const form = new H.El("form", { "data-panel-form": "", action: "/paperless/12/ACTION", method: "post" CONFIRM }, H.panel);
    form.fields = [["title", "Neu"]];
    const knopf = new H.El("button", { type: "submit" }, form);
"""


def _formular(action: str, confirm: str | None = None) -> str:
    extra = f', "data-confirm": "{confirm}"' if confirm else ""
    return _LEISTE.replace("ACTION", action).replace("CONFIRM", extra)


# --- Tag-Filter -------------------------------------------------------------------


def test_tag_filter_blendet_unpassende_aus_und_laesst_gewaehlte_stehen(tmp_path):
    erg = _run(
        """
        const set = new H.El("fieldset", {}, H.body);
        const suche = new H.El("input", { "data-tag-filter": "" }, set);
        const mk = (name, checked) => {
            const li = new H.El("li", { "data-tag-name": name }, set);
            const cb = new H.El("input", { type: "checkbox", name: "tag" }, li);
            cb.checked = checked;
            return li;
        };
        const steuer = mk("steuer", false), auto = mk("auto", false), vertrag = mk("vertrag", true);
        Object.defineProperty(suche, "value", { get: () => "  AU ", configurable: true });
        H.dispatch("input", { target: suche });
        const nach = [steuer.hidden, auto.hidden, vertrag.hidden];
        Object.defineProperty(suche, "value", { get: () => "", configurable: true });
        H.dispatch("input", { target: suche });
        return { nach, leer: [steuer.hidden, auto.hidden, vertrag.hidden] };
    """,
        tmp_path,
    )
    assert erg["nach"] == [True, False, False]  # Steuer weg, Auto passt, Vertrag ist gewählt
    assert erg["leer"] == [False, False, False]


# --- "neu"-Kennzeichnung ----------------------------------------------------------


def test_unbekannte_namen_werden_als_neu_gekennzeichnet(tmp_path):
    erg = _run(
        """
        const liste = new H.El("datalist", { id: "dl" }, H.body);
        ["Stadtwerke", "Telekom"].forEach((n) => new H.El("option", { value: n }, liste));
        const flag = new H.El("span", { id: "fl" }, H.body);
        flag.hidden = true;
        const feld = new H.El("input", { "data-known": "dl", "data-flag": "fl" }, H.body);
        const setze = (v) => { Object.defineProperty(feld, "value", { get: () => v, configurable: true }); H.dispatch("input", { target: feld }); };
        setze("telekom");
        const bekannt = { hidden: flag.hidden, text: flag.textContent };
        setze("Stadtwerke Kiel");
        const neu = { hidden: flag.hidden, text: flag.textContent };
        setze("");
        return { bekannt, neu, leer: flag.hidden };
    """,
        tmp_path,
    )
    assert erg["bekannt"] == {"hidden": True, "text": ""}  # Schreibweise zählt nicht
    assert erg["neu"]["hidden"] is False and "Stadtwerke Kiel" in erg["neu"]["text"]
    assert erg["leer"] is True


def test_mehrere_neue_tags_werden_einzeln_geprueft(tmp_path):
    erg = _run(
        """
        const liste = new H.El("datalist", { id: "dl" }, H.body);
        ["Steuer", "Auto"].forEach((n) => new H.El("option", { value: n }, liste));
        const flag = new H.El("span", { id: "fl" }, H.body);
        const feld = new H.El("input", { "data-known": "dl", "data-flag": "fl", "data-multi": "" }, H.body);
        Object.defineProperty(feld, "value", { get: () => "steuer, Neu1 ,, Neu2" });
        H.dispatch("change", { target: feld });
        return { hidden: flag.hidden, text: flag.textContent };
    """,
        tmp_path,
    )
    assert erg["hidden"] is False
    assert "Neu1, Neu2" in erg["text"] and "steuer" not in erg["text"].lower().replace("neu", "")


# --- Rückfrage vor dem Löschen ----------------------------------------------------


def test_abbrechen_der_rueckfrage_sendet_nichts(tmp_path):
    erg = _run(
        """
        H.click(H.titel(1)); await H.sleep(20);
        """ + _formular("loeschen", "Wirklich löschen?") + """
        const nVorher = H.calls.length;
        const ev = H.submit(form, knopf);
        await H.sleep(30);
        return { verhindert: ev.defaultPrevented, neu: H.calls.length - nVorher, confirms: H.confirms };
        """,
        tmp_path, confirm=False,
    )  # fmt: skip
    assert erg == {"verhindert": True, "neu": 0, "confirms": ["Wirklich löschen?"]}


def test_bestaetigen_sendet_bestaetigt_eins_mit(tmp_path):
    erg = _run(
        """
        H.click(H.titel(1)); await H.sleep(20);
        """ + _formular("loeschen", "Wirklich löschen?") + """
        const nVorher = H.calls.length;
        H.submit(form, knopf);
        await H.sleep(30);
        const aufruf = H.calls.slice(nVorher)[0];
        return { url: aufruf.url, methode: aufruf.method, kopf: aufruf.headers["X-Lector-Panel"], body: aufruf.body };
        """,
        tmp_path,
    )  # fmt: skip
    assert erg["url"] == "/paperless/12/loeschen" and erg["methode"] == "POST"
    assert erg["kopf"] == "1"
    assert "bestaetigt=1" in erg["body"] and "title=Neu" in erg["body"]


def test_formular_ohne_data_confirm_fragt_nicht(tmp_path):
    erg = _run(
        """
        H.click(H.titel(1)); await H.sleep(20);
        """ + _formular("metadaten") + """
        H.submit(form, knopf);
        await H.sleep(30);
        return { confirms: H.confirms };
        """,
        tmp_path,
    )  # fmt: skip
    assert erg["confirms"] == []


def test_bestaetigung_auch_auf_der_vollen_seite_ohne_leiste(tmp_path):
    erg = _run(
        """
        const form = new H.El("form", { action: "/paperless/12/loeschen", method: "post", "data-confirm": "Löschen?" }, H.body);
        const ev = H.submit(form);
        const feld = form.querySelector("input[name=bestaetigt]");
        return { verhindert: ev.defaultPrevented, wert: feld && feld.getAttribute("value") };
    """,
        tmp_path,
    )
    assert erg == {"verhindert": False, "wert": "1"}  # nativer Submit läuft weiter


# --- Antworten der Leiste ---------------------------------------------------------


def test_loeschen_schliesst_leiste_nimmt_doc_aus_der_adresse_und_laedt_liste_neu(tmp_path):
    erg = _run(
        """
        H.click(H.titel(1)); await H.sleep(20);
        """ + _formular("loeschen", "Wirklich löschen?") + """
        H.routes["POST /paperless/12/loeschen"] = { body: "", headers: { "X-Lector-Panel": "closed" } };
        const n = H.calls.length;
        H.submit(form, knopf);
        await H.sleep(80);
        return { hidden: H.panel.hidden, klasse: H.hatPanelKlasse(), push: H.pushes[H.pushes.length - 1],
                 aktuell: H.aktuell(), urls: H.calls.slice(n).map(c => c.method + " " + c.url) };
        """,
        tmp_path,
    )  # fmt: skip
    assert erg["hidden"] is True and erg["klasse"] is False
    assert erg["push"] == "/invoices?status=open"  # doc= entfernt
    assert erg["aktuell"] == []
    assert erg["urls"][0] == "POST /paperless/12/loeschen"
    assert "GET /fragment/invoices?status=open" in erg["urls"]  # Liste neu geladen


def test_speichern_laedt_die_liste_neu_und_zeigt_die_lesende_ansicht(tmp_path):
    erg = _run(
        """
        H.click(H.titel(1)); await H.sleep(20);
        """ + _formular("metadaten") + """
        H.routes["POST /paperless/12/metadaten"] = { url: "/fragment/paperless/12", body: '<h1 id="panel-title">Neuer Titel</h1>' };
        const n = H.calls.length;
        H.submit(form, knopf);
        await H.sleep(80);
        return { html: H.panel.innerHTML, urls: H.calls.slice(n).map(c => c.method + " " + c.url),
                 fragment: H.panel.getAttribute("data-fragment"), hidden: H.panel.hidden };
        """,
        tmp_path,
    )  # fmt: skip
    assert "Neuer Titel" in erg["html"] and erg["hidden"] is False
    assert erg["fragment"] == "/fragment/paperless/12"
    assert any(u.startswith("GET /fragment/invoices?status=open") for u in erg["urls"])
    assert not any(
        u.startswith("GET /fragment/paperless/12") for u in erg["urls"]
    )  # Leiste bleibt frisch


@pytest.mark.parametrize("status", [409, 422, 403])
def test_formularfehler_ersetzt_den_inhalt_statt_hinweis_und_laedt_liste_nicht(tmp_path, status):
    erg = _run(
        """
        H.click(H.titel(1)); await H.sleep(20);
        """ + _formular("metadaten") + f"""
        H.routes["POST /paperless/12/metadaten"] = {{ status: {status}, headers: {{ "X-Lector-Panel": "form" }},
            body: '<h1 id="panel-title">Formular mit Fehler</h1>' }};
        const n = H.calls.length;
        H.submit(form, knopf);
        await H.sleep(80);
        return {{ html: H.panel.innerHTML, hinweis: !!H.panel.querySelector("[data-panel-alert]"),
                 urls: H.calls.slice(n).map(c => c.url) }};
        """,
        tmp_path,
    )  # fmt: skip
    assert "Formular mit Fehler" in erg["html"]
    assert erg["hinweis"] is False
    assert erg["urls"] == ["/paperless/12/metadaten"]  # kein Listen-Refresh nach Fehlschlag


def test_nach_formularfehler_ueberschreibt_der_refresh_die_leiste_nicht(tmp_path):
    erg = _run(
        """
        H.click(H.titel(1)); await H.sleep(20);
        """ + _formular("metadaten") + """
        H.routes["POST /paperless/12/metadaten"] = { status: 409, headers: { "X-Lector-Panel": "form" },
            body: '<h1 id="panel-title">Konflikt</h1>' };
        H.submit(form, knopf);
        await H.sleep(80);
        const n = H.calls.length;
        H.sse().onmessage({ data: "inv:5" });
        await H.sleep(400);
        return { html: H.panel.innerHTML,
                 panelGeladen: H.calls.slice(n).some(c => c.url.indexOf("/fragment/paperless") === 0) };
        """,
        tmp_path, sse=True,
    )  # fmt: skip
    assert "Konflikt" in erg["html"]
    assert erg["panelGeladen"] is False


def test_fehler_ohne_formularkopf_bleibt_hinweis(tmp_path):
    erg = _run(
        """
        H.click(H.titel(1)); await H.sleep(20);
        """ + _formular("metadaten") + """
        H.routes["POST /paperless/12/metadaten"] = { status: 422, body: "kaputt" };
        H.submit(form, knopf);
        await H.sleep(80);
        return { hinweis: !!H.panel.querySelector("[data-panel-alert]"), html: H.panel.innerHTML };
        """,
        tmp_path,
    )  # fmt: skip
    assert erg["hinweis"] is True and "kaputt" not in erg["html"]
