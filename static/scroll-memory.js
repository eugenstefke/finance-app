// Month view: after editing or deleting a booking, return to the place in the list where you were.
// Before leaving (tap on "edit", or sending a delete) the day at the top of the window and the
// distance to it are remembered; the next month page puts the window back there.
// Remembering by day (not by pixels) keeps the place even if the list got shorter or a
// message appeared at the top.
(function () {
  "use strict";

  var KEY = "scroll-nach-bearbeiten";
  var MAX_AGE_MS = 2 * 60 * 60 * 1000;
  var month = document.currentScript && document.currentScript.dataset.month;
  if (!month) return;

  // --- Remember ---------------------------------------------------------------------
  function remember() {
    var days = document.querySelectorAll(".tage .tag");
    var top = null;
    for (var i = 0; i < days.length; i++) {
      if (days[i].getBoundingClientRect().bottom > 0) { top = days[i]; break; }
    }
    var state = {
      month: month, y: window.scrollY, t: Date.now(),
      day: top ? top.id : null, offset: top ? top.getBoundingClientRect().top : 0,
    };
    try { sessionStorage.setItem(KEY, JSON.stringify(state)); } catch (e) { /* ignore */ }
  }

  // Tapping a booking opens it; the place in the list is remembered for the way back
  document.querySelectorAll(".tage .eintrag").forEach(function (link) {
    link.addEventListener("click", remember);
  });

  // --- Restore ----------------------------------------------------------------------
  var state = null;
  try {
    state = JSON.parse(sessionStorage.getItem(KEY));
    sessionStorage.removeItem(KEY);   // use once
  } catch (e) { /* ignore */ }
  if (!state || state.month !== month || Date.now() - state.t > MAX_AGE_MS) return;
  if (location.hash) return;          // a deliberate jump to a day wins

  // Only when coming back from an edit page or from this page itself (delete)
  if (document.referrer) {
    var path = "";
    try { path = new URL(document.referrer).pathname; } catch (e) { /* ignore */ }
    if (!/^\/(buchung|serie|monat)\//.test(path)) return;
  }

  var day = state.day && document.getElementById(state.day);
  if (day) window.scrollTo(0, window.scrollY + day.getBoundingClientRect().top - state.offset);
  else window.scrollTo(0, state.y);
})();
