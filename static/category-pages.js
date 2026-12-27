// Category overviews (month, year, investment): after editing a booking you come back to the
// same place - the opened categories stay open and the window returns to where it was.
(function () {
  "use strict";

  var lists = document.querySelectorAll("details.kategorie-details");
  if (!lists.length) return;

  var OPEN_KEY = "kategorien-offen:" + location.pathname;
  var SCROLL_KEY = "kategorien-scroll:" + location.pathname;

  function read(key, fallback) {
    try { return JSON.parse(sessionStorage.getItem(key)) || fallback; } catch (e) { return fallback; }
  }
  function write(key, value) {
    try { sessionStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* ignore */ }
  }

  // Same category name can appear under "Ausgaben" and "Einnahmen": the heading belongs to the id
  function idOf(details) {
    var section = details.closest("section");
    var heading = section && section.querySelector("h2");
    return (heading ? heading.textContent.trim() : "") + "|" + details.querySelector(".kategorie-name").textContent.trim();
  }

  var open = read(OPEN_KEY, []);
  lists.forEach(function (details) {
    if (open.indexOf(idOf(details)) !== -1) details.open = true;
    details.addEventListener("toggle", function () {
      var now = read(OPEN_KEY, []).filter(function (id) { return id !== idOf(details); });
      if (details.open) now.push(idOf(details));
      write(OPEN_KEY, now);
    });
  });

  // Remember the position when a booking is opened, restore it when coming back from an edit page
  document.querySelectorAll("a.kategorie-eintrag").forEach(function (link) {
    link.addEventListener("click", function () { write(SCROLL_KEY, window.scrollY); });
  });
  var y = read(SCROLL_KEY, null);
  try { sessionStorage.removeItem(SCROLL_KEY); } catch (e) { /* ignore */ }
  var path = "";
  try { path = new URL(document.referrer).pathname; } catch (e) { /* no referrer */ }
  if (y !== null && !location.hash && (!document.referrer || /^\/(buchung|serie)\//.test(path))) {
    window.scrollTo(0, y);
  }
})();
