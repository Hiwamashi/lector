// Seite „Agenten-Zugänge“: Kopier-Schaltfläche für den einmal angezeigten Token und die
// Rückfrage-Texte der Anlegen-Maske. Kein Inline-Skript (CSP).
(function () {
  "use strict";

  // Kopier-Schaltfläche: ohne JavaScript bleibt das Feld zum Markieren, die Schaltfläche versteckt.
  var kopieren = document.getElementById("token-kopieren");
  var wert = document.getElementById("token-wert");
  if (kopieren && wert) {
    kopieren.hidden = false;
    kopieren.addEventListener("click", function () {
      var rueckmeldung = document.getElementById("token-kopiert");
      function fertig() {
        if (rueckmeldung) rueckmeldung.hidden = false;
      }
      wert.focus();
      wert.select();
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(wert.value).then(fertig, function () {
          // Zwischenablage gesperrt: der Wert bleibt markiert, Strg+C genügt.
        });
      } else if (document.execCommand && document.execCommand("copy")) {
        fertig();
      }
    });
  }

  // Bei "unbegrenzt" nennt die Rückfrage ausdrücklich, dass das Token nie abläuft.
  var form = document.getElementById("agenten-anlegen");
  var auswahl = document.getElementById("agent-gueltigkeit");
  if (form && auswahl) {
    var aktualisieren = function () {
      var attr = auswahl.value === "unbegrenzt" ? "data-confirm-unlimited" : "data-confirm-default";
      form.setAttribute("data-confirm", form.getAttribute(attr) || "");
    };
    auswahl.addEventListener("change", aktualisieren);
    aktualisieren();
  }
})();
