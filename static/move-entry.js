// Month view: move a booking by pressing and holding it (finger or mouse), then dragging it onto
// another day or onto ‹ › (previous / next month). A short tap still opens the booking.
(function () {
  "use strict";

  var form = document.getElementById("verschieben");
  if (!form) return;

  var HOLD_MS = 400;      // how long to hold before the booking "lifts"
  var SLOP_PX = 10;       // moving more than this before that means: the person is scrolling
  var pending = null;     // pressed, not lifted yet
  var drag = null;        // lifted
  var suppressClick = false;

  function daysIn(month) { var p = month.split("-").map(Number); return new Date(p[0], p[1], 0).getDate(); }

  function targetDate(element) {
    var day = element && element.closest(".tage .tag");
    if (day) return { element: day, date: day.dataset.datum };
    var arrow = element && element.closest("[data-zielmonat]");
    if (!arrow) return null;
    var month = arrow.dataset.zielmonat;
    var dayNumber = Math.min(Number(drag.from.slice(8, 10)), daysIn(month));
    return { element: arrow, date: month + "-" + String(dayNumber).padStart(2, "0") };
  }

  // --- Press ---------------------------------------------------------------------------
  function press(e) {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    if (pending || drag) return;
    pending = { row: e.currentTarget, x: e.clientX, y: e.clientY, id: e.pointerId,
                timer: setTimeout(lift, HOLD_MS) };
    window.addEventListener("pointermove", checkSlop);
    window.addEventListener("pointerup", cancelPending);
    window.addEventListener("pointercancel", cancelPending);
  }

  function checkSlop(e) {
    if (!pending) return;
    if (Math.abs(e.clientX - pending.x) > SLOP_PX || Math.abs(e.clientY - pending.y) > SLOP_PX) cancelPending();
  }

  function cancelPending() {
    if (!pending) return;
    clearTimeout(pending.timer);
    pending = null;
    window.removeEventListener("pointermove", checkSlop);
    window.removeEventListener("pointerup", cancelPending);
    window.removeEventListener("pointercancel", cancelPending);
  }

  // --- Lift ----------------------------------------------------------------------------
  function lift() {
    var row = pending.row, x = pending.x, y = pending.y;
    cancelPending();
    var ghost = document.createElement("div");
    ghost.className = "zieh-geist";
    ghost.textContent = row.querySelector(".beschreibung").textContent + "  " + row.querySelector(".betrag").textContent;
    document.body.append(ghost);
    drag = { row: row, ghost: ghost, from: row.dataset.datum, target: null, x: x, y: y };
    row.classList.add("wird-gezogen");
    document.body.classList.add("ziehen");
    if (navigator.vibrate) navigator.vibrate(15);   // short buzz on phones: "lifted"
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", drop);
    window.addEventListener("pointercancel", stop);
    window.addEventListener("keydown", escape);
    drag.timer = setInterval(edgeScroll, 16);
    move({ clientX: x, clientY: y });
  }

  function move(e) {
    drag.x = e.clientX; drag.y = e.clientY;
    drag.ghost.style.transform = "translate(" + (e.clientX + 14) + "px, " + (e.clientY + 10) + "px)";
    var target = targetDate(document.elementFromPoint(e.clientX, e.clientY));
    if (target && target.date === drag.from) target = null;
    if ((target && target.element) !== (drag.target && drag.target.element)) {
      if (drag.target) drag.target.element.classList.remove("ziel");
      if (target) target.element.classList.add("ziel");
    }
    drag.target = target;
  }

  // Scroll along while held near the top or bottom edge (runs only while a booking is lifted)
  function edgeScroll() {
    if (!drag) return;
    if (drag.y < 90) window.scrollBy(0, -14);
    else if (drag.y > window.innerHeight - 110) window.scrollBy(0, 14);
  }

  function stop() {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", drop);
    window.removeEventListener("pointercancel", stop);
    window.removeEventListener("keydown", escape);
    if (drag.target) drag.target.element.classList.remove("ziel");
    drag.row.classList.remove("wird-gezogen");
    document.body.classList.remove("ziehen");
    drag.ghost.remove();
    clearInterval(drag.timer);
    var result = drag;
    drag = null;
    // The release would also count as a tap on the booking: swallow that one click
    suppressClick = true;
    setTimeout(function () { suppressClick = false; }, 400);
    return result;
  }

  function drop() {
    var result = stop(), row = result.row, target = result.target;
    if (!target) return;
    ["art", "id", "nummer"].forEach(function (field) { form.elements[field].value = row.dataset[field]; });
    form.elements.datum.value = target.date;
    form.submit();
  }

  function escape(e) { if (e.key === "Escape") stop(); }

  // While lifted the page must not scroll with the finger (touch only; the interval above scrolls at the edges)
  document.addEventListener("touchmove", function (e) { if (drag && e.cancelable) e.preventDefault(); }, { passive: false });
  // A long press on a link would open the phone's context menu or start a native drag
  document.addEventListener("contextmenu", function (e) { if (e.target.closest(".tage .eintrag")) e.preventDefault(); });
  document.addEventListener("dragstart", function (e) { if (e.target.closest(".tage .eintrag")) e.preventDefault(); });
  document.addEventListener("click", function (e) {
    if (suppressClick && e.target.closest(".tage .eintrag")) { e.preventDefault(); e.stopPropagation(); }
  }, true);

  document.querySelectorAll(".tage .eintrag").forEach(function (row) {
    row.addEventListener("pointerdown", press);
  });
})();
