// Category input: suggestion list with an x per entry to remove that category everywhere.
(function () {
  "use strict";

  document.querySelectorAll(".kat-wrap").forEach(function (wrap) {
    var input = wrap.querySelector("input[name=kategorie]");
    var list = wrap.querySelector(".kat-liste");
    var hideTimer = null;

    function entries() {
      return Array.prototype.slice.call(list.querySelectorAll("li"));
    }

    // Show the categories that start with what has been typed (all while the field is empty);
    // if none starts with it, those that contain it
    function refresh() {
      var query = input.value.trim().toLocaleLowerCase();
      var names = entries();
      var starts = names.filter(function (li) { return li.dataset.name.toLocaleLowerCase().indexOf(query) === 0; });
      var shown = !query || starts.length ? starts : names.filter(function (li) {
        return li.dataset.name.toLocaleLowerCase().indexOf(query) !== -1;
      });
      names.forEach(function (li) {
        li.hidden = shown.indexOf(li) === -1;
        li.classList.remove("aktiv");
      });
      list.hidden = shown.length === 0;
    }

    function hide() {
      list.hidden = true;
    }

    function visibleEntries() {
      return entries().filter(function (li) { return !li.hidden; });
    }

    function choose(li) {
      input.value = li.dataset.name;
      hide();
    }

    // Keyboard: arrow down / up moves through the suggestions, Enter takes the marked one, Esc closes
    input.addEventListener("keydown", function (event) {
      var key = event.key;
      if (key !== "ArrowDown" && key !== "ArrowUp" && key !== "Enter" && key !== "Escape") return;
      if (list.hidden && (key === "ArrowDown" || key === "ArrowUp")) refresh();
      var items = visibleEntries();
      var current = items.findIndex(function (li) { return li.classList.contains("aktiv"); });

      if (key === "Escape") {
        if (!list.hidden) { hide(); event.preventDefault(); }
      } else if (key === "Enter") {
        // Enter only picks a suggestion while one is marked; otherwise the form is sent as usual
        if (!list.hidden && current !== -1) {
          event.preventDefault();
          choose(items[current]);
        }
      } else if (items.length) {
        event.preventDefault();
        var next = key === "ArrowDown" ? (current + 1) % items.length : (current <= 0 ? items.length - 1 : current - 1);
        items.forEach(function (li) { li.classList.remove("aktiv"); });
        items[next].classList.add("aktiv");
        items[next].scrollIntoView({ block: "nearest" });
      }
    });

    input.addEventListener("focus", function () {
      clearTimeout(hideTimer);
      refresh();
    });
    input.addEventListener("input", refresh);
    // Short delay, so that a tap on an entry still arrives before the list disappears
    input.addEventListener("blur", function () {
      hideTimer = setTimeout(hide, 200);
    });
    // Keep the focus in the input while an entry is pressed
    list.addEventListener("mousedown", function (event) {
      event.preventDefault();
    });

    list.addEventListener("click", function (event) {
      var li = event.target.closest("li");
      if (!li) return;

      if (event.target.closest(".kat-x")) {
        removeCategory(li);
      } else {
        choose(li);
      }
    });

    function removeCategory(li) {
      var name = li.dataset.name;
      if (!window.confirm("Kategorie \u201e" + name + "\u201c aus allen Buchungen entfernen?")) return;

      var body = new URLSearchParams({ csrf_token: wrap.dataset.csrf, kategorie: name });
      fetch(wrap.dataset.url, { method: "POST", body: body, credentials: "same-origin" })
        .then(function (response) {
          if (!response.ok) throw new Error("HTTP " + response.status);
          li.remove();
          // The booking that is just being edited may show this category
          if (input.value.trim().toLocaleLowerCase() === name.toLocaleLowerCase()) input.value = "";
          refresh();
        })
        .catch(function () {
          window.alert("Die Kategorie konnte nicht entfernt werden. Bitte die Seite neu laden und erneut versuchen.");
        });
    }
  });
})();
