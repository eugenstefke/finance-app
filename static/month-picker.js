// Month view: calendar button opens a small window to jump to any month of any year.
(function () {
  "use strict";

  var dialog = document.getElementById("monat-dialog");
  if (!dialog) return;

  var NAMES = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
  var FIRST_YEAR = 2000, LAST_YEAR = 2099;
  var shown = dialog.dataset.monat;                       // "YYYY-MM" of the page
  var year = Number(shown.slice(0, 4));
  var today = new Date();
  var thisMonth = today.getFullYear() + "-" + String(today.getMonth() + 1).padStart(2, "0");
  var grid = document.getElementById("monat-raster");

  function draw() {
    document.getElementById("jahr-anzeige").textContent = year;
    document.getElementById("jahr-zurueck").disabled = year <= FIRST_YEAR;
    document.getElementById("jahr-vor").disabled = year >= LAST_YEAR;
    grid.textContent = "";
    NAMES.forEach(function (name, i) {
      var value = year + "-" + String(i + 1).padStart(2, "0");
      var button = document.createElement("button");
      button.type = "button";
      button.className = "btn monat-knopf";
      if (value === shown) button.classList.add("gewaehlt");
      if (value === thisMonth) button.classList.add("heute");
      button.textContent = name;
      button.addEventListener("click", function () {
        window.location.href = dialog.dataset.url.replace("0000-00", value);
      });
      grid.appendChild(button);
    });
  }

  document.querySelectorAll(".monat-oeffnen").forEach(function (button) {
    button.addEventListener("click", function () {
      year = Number(shown.slice(0, 4));
      draw();
      dialog.showModal();
    });
  });
  document.getElementById("jahr-zurueck").addEventListener("click", function () { year--; draw(); });
  document.getElementById("jahr-vor").addEventListener("click", function () { year++; draw(); });
  document.getElementById("monat-schliessen").addEventListener("click", function () { dialog.close(); });
  // Tap on the dark area around the window closes it
  dialog.addEventListener("click", function (event) { if (event.target === dialog) dialog.close(); });
})();
