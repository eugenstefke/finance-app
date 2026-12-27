// Month view: fold the bookings of a day away (click on the day), or all days at once.
// The folded days are remembered in this browser (localStorage), so they stay folded after
// saving, deleting or moving a booking, and also the next time the app is opened.
(function () {
  "use strict";

  var days = Array.prototype.slice.call(document.querySelectorAll(".tage .tag"));
  var allButton = document.getElementById("tage-alle");
  if (!days.length) return;

  var KEY = "eingeklappte-tage";
  var folded = new Set();
  try { folded = new Set(JSON.parse(localStorage.getItem(KEY)) || []); } catch (e) { /* storage not available */ }
  // Forget days older than about a year so the list does not grow forever
  var limit = new Date(Date.now() - 400 * 864e5).toISOString().slice(0, 10);
  folded.forEach(function (date) { if (date < limit) folded.delete(date); });

  function save() {
    try { localStorage.setItem(KEY, JSON.stringify(Array.from(folded))); } catch (e) { /* ignore */ }
  }

  function setFolded(day, value) {
    day.classList.toggle("eingeklappt", value);
    day.querySelector(".tag-toggle").setAttribute("aria-expanded", String(!value));
    if (value) folded.add(day.dataset.datum); else folded.delete(day.dataset.datum);
  }

  function updateButton() {
    if (!allButton) return;
    var all = days.every(function (day) { return day.classList.contains("eingeklappt"); });
    var word = allButton.dataset.wort || "Tage";
    allButton.textContent = all ? "Alle " + word + " ausklappen" : "Alle " + word + " einklappen";
  }

  days.forEach(function (day) {
    setFolded(day, folded.has(day.dataset.datum));
    day.querySelector(".tageskopf").addEventListener("click", function () {
      setFolded(day, !day.classList.contains("eingeklappt"));
      save();
      updateButton();
    });
  });

  // A day that is jumped to (after saving) must be open
  var target = location.hash && document.querySelector(".tage .tag" + location.hash.replace(/[^#\w-]/g, ""));
  if (target) setFolded(target, false);

  if (allButton) {
    allButton.addEventListener("click", function () {
      var fold = !days.every(function (day) { return day.classList.contains("eingeklappt"); });
      days.forEach(function (day) { setFolded(day, fold); });
      save();
      updateButton();
    });
  }
  save();
  updateButton();
})();
