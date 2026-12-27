// Menu sheet behind "Menü" in the bottom bar, and the display options inside it
// (day total / day balance), which are remembered in this browser (localStorage).
(function () {
  "use strict";

  var dialog = document.getElementById("menue-dialog");
  var openButton = document.getElementById("menue-knopf");
  if (dialog && openButton) {
    openButton.addEventListener("click", function () { dialog.showModal(); });
    document.getElementById("menue-zu").addEventListener("click", function () { dialog.close(); });
    // Tap on the dark area next to the sheet (desktop) closes it
    dialog.addEventListener("click", function (event) { if (event.target === dialog) dialog.close(); });
    dialog.addEventListener("click", function (event) { if (event.target.closest("a")) dialog.close(); });
  }

  // Dark mode switch: on = dark (default), off = light mode on all pages
  var dark = document.getElementById("darkmode-schalter");
  if (dark) {
    dark.checked = !document.documentElement.classList.contains("hell");
    dark.addEventListener("change", function () {
      try { localStorage.setItem("darkmode", dark.checked ? "1" : "0"); } catch (e) { /* ignore */ }
      document.documentElement.classList.toggle("hell", !dark.checked);
      var meta = document.querySelector("meta[name=theme-color]");
      if (meta) meta.content = dark.checked ? "#0f1115" : "#f6f7f9";
    });
  }

  // Safety question for bookings in the past: on (default) = the server asks, off = this browser
  // confirms every form in advance ("bestaetigt"), so the question is skipped. Remembered per browser.
  function askEnabled() {
    try { return localStorage.getItem("sicherheitsabfrage") !== "0"; } catch (e) { return true; }
  }
  var safety = document.getElementById("sicherheit-schalter");
  if (safety) {
    safety.checked = askEnabled();
    safety.addEventListener("change", function () {
      try { localStorage.setItem("sicherheitsabfrage", safety.checked ? "1" : "0"); } catch (e) { /* ignore */ }
    });
  }
  document.addEventListener("submit", function (event) {
    var form = event.target;
    // Safety question off: deleting a past booking asks the plain question instead (data-bestaetigen)
    if (!askEnabled() && form.dataset && form.dataset.bestaetigen && !window.confirm(form.dataset.bestaetigen)) {
      event.preventDefault();
      return;
    }
    if (askEnabled() || !form.method || form.method.toLowerCase() !== "post" || form.querySelector("[name=bestaetigt]")) return;
    var field = document.createElement("input");
    field.type = "hidden"; field.name = "bestaetigt"; field.value = "1";
    form.appendChild(field);
  }, true);

  document.querySelectorAll("[data-option]").forEach(function (box) {
    var key = "zeige-" + box.dataset.option;
    try { box.checked = localStorage.getItem(key) === "1"; } catch (e) { /* storage not available */ }
    box.addEventListener("change", function () {
      try { localStorage.setItem(key, box.checked ? "1" : "0"); } catch (e) { /* ignore */ }
      document.documentElement.classList.toggle(key, box.checked);
    });
  });
})();
