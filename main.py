"""Finance app: manage income and expenses per month.

First time:  uv run set_password.py   (create a user account, as many as you like)
Demo:        uv run reset_demo.py     (public demo account with sample data)
Start:       uv run main.py           ->   http://127.0.0.1:5000
Online:      see PYTHONANYWHERE.md
"""

import json
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, send_from_directory, url_for

from markupsafe import Markup, escape

import auth
import db
import finance as fin

app = Flask(__name__)


def _load_secret_key() -> str:
    """Key for signing the session cookies; generated once and stored."""
    path = Path(__file__).with_name(".secret_key")
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()


app.secret_key = _load_secret_key()
app.jinja_env.filters["eur"] = fin.format_eur
app.jinja_env.filters["input_amount"] = fin.format_input
app.jinja_env.filters["month_name"] = fin.month_label
app.jinja_env.filters["day_name"] = fin.day_label
app.jinja_env.filters["day_total"] = fin.day_total
app.jinja_env.filters["date"] = fin.format_date
app.jinja_env.filters["rhythm"] = fin.rhythm_label
app.jinja_env.filters["occurrence_count"] = fin.occurrence_count
app.jinja_env.globals["RHYTHMS"] = fin.RHYTHMS



def _highlight(text, query):
    """Text with the search words marked (`<mark>`); everything else is escaped."""
    text = str(text or "")
    words = sorted({w for w in (query or "").casefold().split() if w}, key=len, reverse=True)
    if not words:
        return escape(text)
    spans = []
    lower = text.casefold()
    if len(lower) == len(text):
        for w in words:
            start = lower.find(w)
            while start >= 0:
                spans.append((start, start + len(w)))
                start = lower.find(w, start + len(w))
    out, pos = [], 0
    for a, b in sorted(spans):
        if a < pos:
            continue
        out.append(escape(text[pos:a]))
        out.append(Markup("<mark>") + escape(text[a:b]) + Markup("</mark>"))
        pos = b
    out.append(escape(text[pos:]))
    return Markup("").join(out)


app.jinja_env.filters["highlight"] = _highlight

db.init_app(app)
auth.init_app(app)


# --- Form parsing ----------------------------------------------------------------

def _common_fields(form):
    """Validates description, category, note, amount and type. Raises ValueError with a message."""
    description = form.get("beschreibung", "").strip()
    if not description:
        raise ValueError("Bitte eine Beschreibung eingeben.")
    kind = form.get("typ")
    if kind not in (fin.INCOME, fin.EXPENSE):
        raise ValueError("Bitte Einnahme oder Ausgabe wählen.")
    category = form.get("kategorie", "").strip()
    note = form.get("notiz", "").strip()
    amount_cents = fin.parse_amount(form.get("betrag", ""))
    return description, category, note, amount_cents, kind


def _parse_date(text, message):
    try:
        return date.fromisoformat(text or "").isoformat()
    except ValueError:
        raise ValueError(message) from None


def _parse_transaction(form):
    iso_date = _parse_date(form.get("datum"), "Bitte ein gültiges Datum eingeben.")
    return (iso_date, *_common_fields(form))


def _parse_recurring(form):
    description, category, note, amount_cents, kind = _common_fields(form)
    try:
        interval = int(form.get("intervall_monate", ""))
    except ValueError:
        interval = 0
    if interval not in fin.RHYTHMS:
        raise ValueError("Bitte einen Rhythmus wählen.")
    start = _parse_date(form.get("start_datum"), "Bitte ein gültiges Startdatum eingeben.")
    end = None
    if form.get("end_datum"):
        end = _parse_date(form.get("end_datum"), "Bitte ein gültiges Enddatum eingeben.")
        if end < start:
            raise ValueError("Das Enddatum darf nicht vor dem Startdatum liegen.")
    return description, category, note, amount_cents, kind, interval, start, end


def _save_recurring(conn, form):
    """Creates a recurring transaction and reports what is being entered."""
    values = _parse_recurring(form)
    rid = db.add_recurring(conn, g.user["id"], *values)
    entry = dict(zip(
        ("beschreibung", "kategorie", "notiz", "betrag_cent", "typ",
         "intervall_monate", "start_datum", "end_datum"), values))
    entry["tag"] = int(entry["start_datum"][8:10])
    text = (f"„{entry['beschreibung']}“ {fin.rhythm_label(entry['intervall_monate'])}"
            f" ab {fin.format_date(entry['start_datum'])}")
    if entry["end_datum"]:
        text += (f" bis {fin.format_date(entry['end_datum'])}:"
                 f" {fin.occurrence_count(entry)} Buchungen eingetragen.")
    else:
        text += " eingetragen (ohne Enddatum)."
    flash(text, "ok")
    _log("serie", "neu", entry["beschreibung"], new=_series_state({**entry, "end_datum": entry["end_datum"]}),
         info=f"{fin.rhythm_label(entry['intervall_monate'])} ab {fin.format_date(entry['start_datum'])}"
              f" · {fin.format_eur(entry['betrag_cent'])}", ref_id=rid)
    return entry


# Only these accounts get the day counter in the top bar (exact user names)
DAY_TIMER_USERS = {"EugenStefke"}
DAY_TIMER_DAY = 30


def _today() -> date:
    """Today's date in Germany (the server of PythonAnywhere runs in UTC)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Berlin")).date()
    except Exception:   # no time zone data (e.g. on Windows): the computer's own date
        return date.today()


def _now() -> str:
    """Current German time as "YYYY-MM-DD HH:MM:SS" (for the change history)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _log(art, action, title, old=None, new=None, info="", ref_id=None):
    """Writes an entry to the change history of the logged-in user."""
    db.log_change(db.get_db(), g.user["id"], _now(), art, action, title, old, new, info, ref_id)


_SERIES_KEYS = ("beschreibung", "kategorie", "notiz", "betrag_cent", "typ",
                "intervall_monate", "start_datum", "end_datum")


def _series_state(row) -> dict:
    return {k: row[k] for k in _SERIES_KEYS}


def _booking_info(state) -> str:
    parts = [fin.format_date(state["datum"]), state["kategorie"], fin.format_eur(state["betrag_cent"])]
    return " · ".join(p for p in parts if p)


@app.context_processor
def _day_timer():
    """`day_timer` in templates: days until the 30th, only for the accounts in DAY_TIMER_USERS."""
    user = g.get("user")
    if user is None or user["benutzername"] not in DAY_TIMER_USERS:
        return {"day_timer": None}
    days, target = fin.days_until_day(_today().isoformat(), DAY_TIMER_DAY)
    return {"day_timer": {"days": days, "label": f"{target[8:10]}.{target[5:7]}.", "date": target}}


@app.context_processor
def _category_suggestions():
    """`category_names()` in templates: the user's known categories (queried only when used)."""
    return {"category_names": lambda: db.category_names(db.get_db(), g.user["id"])}


@app.post("/kategorie/entfernen")
def delete_category():
    """Removes a category everywhere (called by the x in the suggestion list)."""
    name = request.form.get("kategorie", "").strip()
    if not name:
        abort(400)
    db.remove_category(db.get_db(), g.user["id"], name)
    _log("kategorie", "loeschen", name, info="Kategorie aus allen Buchungen entfernt")
    return "", 204


# --- Routes ---------------------------------------------------------------------

def _by_cat(entries, typ):
    """Returns entries of `typ` grouped by category label, sorted by date."""
    cats = fin.category_totals(entries, typ)
    return {
        c["kategorie"]: sorted(
            [e for e in entries
             if e["typ"] == typ
             and ((e["kategorie"] or "").strip() or "Sonstiges") == c["kategorie"]],
            key=lambda e: e["datum"],
        )
        for c in cats
    }

# --- Progressive web app ---------------------------------------------------------------

@app.get("/sw.js")
def service_worker():
    """Served from the root so the service worker may control the whole app."""
    response = send_from_directory(app.static_folder, "sw.js", mimetype="text/javascript")
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory(app.static_folder, "manifest.webmanifest",
                               mimetype="application/manifest+json")


@app.route("/")
def index():
    return redirect(url_for("show_month", month=fin.current_month()))


@app.route("/monat/<month>")
def show_month(month):
    if not fin.is_valid_month(month):
        abort(404)
    conn, uid = db.get_db(), g.user["id"]
    summary = fin.month_summary(db.all_transactions(conn, uid), db.all_recurring(conn, uid), month,
                                db.all_overrides(conn, uid))

    today = date.today()
    default_date = today.isoformat() if fin.month_of(today.isoformat()) == month else f"{month}-01"

    return render_template(
        "month.html",
        summary=summary,
        prev_month=fin.shift_month(month, -1),
        next_month=fin.shift_month(month, 1),
        is_current=month == fin.current_month(),
        default_date=default_date,
        scopes=db.SCOPES,
    )


def _show_day(iso_date):
    """Month page, scrolled to the given day."""
    return redirect(url_for("show_month", month=fin.month_of(iso_date), _anchor=f"tag-{iso_date}"))


def _kind(value):
    return value if value in (fin.INCOME, fin.EXPENSE) else fin.EXPENSE


def _new_form(kind, form, status=200):
    try:
        default_date = date.fromisoformat(request.args.get("datum", "")).isoformat()
    except ValueError:
        default_date = date.today().isoformat()
    chosen = form.get("datum") or form.get("start_datum") or default_date
    back_month = fin.month_of(chosen) if fin.is_valid_month(fin.month_of(chosen)) else fin.current_month()
    return render_template("new.html", kind=kind, form=form, default_date=default_date,
                           back_month=back_month), status


@app.get("/buchung/neu")
def new_form():
    return _new_form(_kind(request.args.get("typ")), {})


# --- Safety question: bookings that change the account balance of today -------------------

def _balances(conn, uid, today):
    """(balance at the end of yesterday, balance at the end of today)."""
    data = (db.all_transactions(conn, uid), db.all_recurring(conn, uid), db.all_overrides(conn, uid))
    yesterday = (today - timedelta(days=1)).isoformat()
    return fin.balance_until(*data, yesterday), fin.balance_until(*data, today.isoformat())


def _ask_balance_change(action, what, label="Betrag"):
    """Asks for confirmation if `action` (add or delete bookings) would change the past, i.e. yesterday or
    earlier, and with it today's account balance. Returns the confirmation page, or None if the action
    may go ahead (no change of the past, or already confirmed with "Ja").

    `action(conn)` is tried on an in-memory copy of the database first, so nothing is saved by this check.
    """
    if request.form.get("bestaetigt") or not app.config.get("ASK_BALANCE", True):
        return None
    conn, uid, today = db.get_db(), g.user["id"], _today()
    before_past, before_today = _balances(conn, uid, today)
    copy = sqlite3.connect(":memory:")
    copy.row_factory = sqlite3.Row
    try:
        conn.backup(copy)
        action(copy)
        after_past, after_today = _balances(copy, uid, today)
    finally:
        copy.close()
    if after_past == before_past:
        return None
    fields = [(k, v) for k, v in request.form.items(multi=True) if k not in ("csrf_token", "bestaetigt")]
    return render_template("bestaetigung.html", what=what, label=label, change=after_past - before_past,
                           before=before_today, after=after_today, fields=fields, action_url=request.full_path.rstrip("?"))


@app.post("/buchung")
def new_transaction():
    try:
        if request.form.get("wiederkehrend"):
            recurring_values = _parse_recurring(request.form)
            values = None
        else:
            values = _parse_transaction(request.form)
    except ValueError as e:
        # Stay on the form and keep the input
        flash(str(e), "fehler")
        return _new_form(_kind(request.form.get("typ")), request.form, 400)
    if values is None:
        ask = _ask_balance_change(lambda c: db.add_recurring(c, g.user["id"], *recurring_values),
                                  f"{recurring_values[0]} · Dauerauftrag", "Betrag (vergangene Termine)")
        if ask:
            return ask
        entry = _save_recurring(db.get_db(), request.form)
        return _show_day(entry["start_datum"])
    ask = _ask_balance_change(lambda c: db.add_transaction(c, g.user["id"], *values),
                              f"{values[1]} · {fin.format_date(values[0])[:6]}")
    if ask:
        return ask
    tid = db.add_transaction(db.get_db(), g.user["id"], *values)
    state = dict(zip(db.TRANSACTION_FIELDS, values))
    _log("buchung", "neu", values[1], new=state, info=_booking_info(state), ref_id=tid)
    flash("Buchung gespeichert.", "ok")
    return _show_day(values[0])


def _return_path():
    """Page to go back to after editing (`zurueck`), e.g. the category overview; only paths of this app."""
    target = request.values.get("zurueck", "")
    if target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return None


@app.route("/buchung/<int:tid>", methods=["GET", "POST"])
def edit_transaction(tid):
    conn = db.get_db()
    transaction = db.get_transaction(conn, g.user["id"], tid)
    if transaction is None:
        abort(404)
    if request.method == "POST":
        try:
            values = _parse_transaction(request.form)
        except ValueError as e:
            flash(str(e), "fehler")
            return redirect(url_for("edit_transaction", tid=tid, zurueck=_return_path()))
        ask = _ask_balance_change(lambda c: db.update_transaction(c, g.user["id"], tid, *values),
                                  f"{values[1]} ändern", "Veränderung")
        if ask:
            return ask
        before = db.transaction_state(transaction)
        db.update_transaction(conn, g.user["id"], tid, *values)
        after = dict(zip(db.TRANSACTION_FIELDS, values))
        _log("buchung", "aendern", values[1], before, after, ref_id=tid)
        flash("Buchung aktualisiert.", "ok")
        return redirect(_return_path() or url_for("show_month", month=fin.month_of(values[0])))
    return render_template("edit.html", entry=transaction, back=_return_path())


def _sub_context(conn, art, pid, edit_id):
    """Template values for the sub-bookings block of a detail page."""
    subs = db.subs_of(conn, g.user["id"], art, pid)
    editing = next((s for s in subs if s["id"] == edit_id), None)
    return dict(subs=subs, sub_art=art, sub_pid=pid, sub_total=sum(s["betrag_cent"] for s in subs),
                sub_limit=db.SUB_LIMIT, sub_edit=editing)


@app.get("/buchung/<int:tid>/ansicht")
def view_transaction(tid):
    """A single booking with all its details (including the note); edit and delete start from here."""
    transaction = db.get_transaction(db.get_db(), g.user["id"], tid)
    if transaction is None:
        abort(404)
    back = _return_path()
    return render_template(
        "detail.html", entry=transaction, series=None, number=None, scopes=db.SCOPES,
        back=back, back_url=back or url_for("show_month", month=fin.month_of(transaction["datum"])),
        edit_url=url_for("edit_transaction", tid=tid, zurueck=back),
        parent_amount=transaction["betrag_cent"],
        ist_vergangen=transaction["datum"] < _today().isoformat(),
        **_sub_context(db.get_db(), "buchung", tid, request.args.get("unter", type=int)),
    )


@app.get("/serie/<int:rid>/<int:number>/ansicht")
def view_occurrence(rid, number):
    """One occurrence of a recurring booking with all its details."""
    conn = db.get_db()
    series = db.get_recurring(conn, g.user["id"], rid)
    if series is None or not fin.is_valid_number(series, number):
        abort(404)
    override = db.get_override(conn, rid, number)
    if override is not None and override["geloescht"]:
        abort(404)
    entry = {**dict(override or series), "datum": fin.occurrence_date(series, number)} if override is None \
        else override
    back = _return_path()
    return render_template(
        "detail.html", entry=entry, series=series, number=number, count=fin.occurrence_count(series),
        scopes=db.SCOPES, back=back, back_url=back or url_for("show_month", month=fin.month_of(entry["datum"])),
        edit_url=url_for("edit_occurrence", rid=rid, number=number, zurueck=back),
        delete_url=url_for("edit_occurrence", rid=rid, number=number),
        parent_amount=entry["betrag_cent"],
        **_sub_context(conn, "serie", rid, request.args.get("unter", type=int)),
    )


@app.post("/buchung/<int:tid>/loeschen")
def delete_transaction(tid):
    conn = db.get_db()
    transaction = db.get_transaction(conn, g.user["id"], tid)
    if transaction is None:
        abort(404)
    ask = _ask_balance_change(lambda c: db.delete_transaction(c, g.user["id"], tid),
                              f"{transaction['beschreibung']} löschen")
    if ask:
        return ask
    before = {**db.transaction_state(transaction),
              "unterbuchungen": [dict(beschreibung=s["beschreibung"], kategorie=s["kategorie"],
                                      notiz=s["notiz"], betrag_cent=s["betrag_cent"])
                                 for s in db.subs_of(conn, g.user["id"], "buchung", tid)]}
    db.delete_transaction(conn, g.user["id"], tid)
    _log("buchung", "loeschen", transaction["beschreibung"], old=before,
         info=_booking_info(before), ref_id=tid)
    flash("Buchung gelöscht.", "ok")
    return redirect(url_for("show_month", month=fin.month_of(transaction["datum"])))


# --- Sub-bookings -----------------------------------------------------------------

def _sub_parent(conn, art, pid):
    """Amount of the main booking or series (aborts with 404 if it is not the user's)."""
    if art == "buchung":
        row = db.get_transaction(conn, g.user["id"], pid)
    elif art == "serie":
        row = db.get_recurring(conn, g.user["id"], pid)
    else:
        abort(404)
    if row is None:
        abort(404)
    return row["betrag_cent"]


def _detail_path():
    """Detail page to return to after saving a sub-booking (`weiter`); only paths of this app."""
    target = request.form.get("weiter", "")
    if target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target.split("?")[0]
    return url_for("index")


@app.post("/unterbuchung/<art>/<int:pid>")
def save_sub(art, pid):
    """Adds a sub-booking (or changes one if `unter` is given). Together they may not exceed the amount."""
    conn, uid = db.get_db(), g.user["id"]
    parent_amount = _sub_parent(conn, art, pid)
    back = _detail_path()
    try:
        description = request.form.get("beschreibung", "").strip()
        if not description:
            raise ValueError("Bitte eine Beschreibung für die Unterbuchung eingeben.")
        category = request.form.get("kategorie", "").strip()
        note = request.form.get("notiz", "").strip()
        cents = fin.parse_amount(request.form.get("betrag", ""))
        existing = db.subs_of(conn, uid, art, pid)
        sub_id = request.form.get("unter", type=int)
        others = [s for s in existing if s["id"] != sub_id]
        if sub_id is None and len(existing) >= db.SUB_LIMIT:
            raise ValueError(f"Es sind höchstens {db.SUB_LIMIT} Unterbuchungen möglich.")
        if sub_id is not None and len(others) == len(existing):
            abort(404)
        if sum(s["betrag_cent"] for s in others) + cents > parent_amount:
            raise ValueError("Die Unterbuchungen dürfen zusammen nicht mehr als die Hauptbuchung betragen.")
    except ValueError as e:
        flash(str(e), "fehler")
        return redirect(back)
    new_state = {"beschreibung": description, "kategorie": category, "notiz": note, "betrag_cent": cents}
    where = "Hauptbuchung" if art == "buchung" else "Serie"
    if sub_id is None:
        db.add_sub(conn, uid, art, pid, description, category, cents, note)
        _log("unterbuchung", "neu", description, new=new_state,
             info=f"Unterbuchung ({where} Nr. {pid}) · {fin.format_eur(cents)}")
        flash("Unterbuchung hinzugefügt.", "ok")
    else:
        old_row = next(s for s in existing if s["id"] == sub_id)
        old_state = {k: old_row[k] for k in new_state}
        db.update_sub(conn, uid, sub_id, description, category, cents, note)
        _log("unterbuchung", "aendern", description, old_state, new_state, info=f"Unterbuchung ({where} Nr. {pid})")
        flash("Unterbuchung aktualisiert.", "ok")
    return redirect(back)


@app.post("/unterbuchung/<int:sid>/loeschen")
def delete_sub(sid):
    conn = db.get_db()
    sub = db.get_sub(conn, g.user["id"], sid)
    if sub is None:
        abort(404)
    db.delete_sub(conn, g.user["id"], sid)
    _log("unterbuchung", "loeschen", sub["beschreibung"],
         old={k: sub[k] for k in ("beschreibung", "kategorie", "notiz", "betrag_cent")},
         info=f"Unterbuchung · {fin.format_eur(sub['betrag_cent'])}")
    flash("Unterbuchung gelöscht.", "ok")
    return redirect(_detail_path())


@app.post("/verschieben")
def move_entry():
    """Drag & drop: moves a booking to another date; for series only this one occurrence."""
    conn, uid, form = db.get_db(), g.user["id"], request.form
    try:
        new_date = _parse_date(form.get("datum"), "Ungültiges Zieldatum.")
        entry_id = int(form.get("id", ""))
        number = int(form.get("nummer") or 0)
    except ValueError:
        abort(400)

    if form.get("art") == "buchung":
        current = db.get_transaction(conn, uid, entry_id)
        if current is None:
            abort(404)
        before = db.transaction_state(current)
        db.update_transaction(conn, uid, entry_id, new_date, current["beschreibung"],
                              current["kategorie"], current["notiz"], current["betrag_cent"], current["typ"])
        _log("buchung", "verschieben", current["beschreibung"], before, {**before, "datum": new_date},
             ref_id=entry_id)
    elif form.get("art") == "serie":
        series = db.get_recurring(conn, uid, entry_id)
        if series is None or not fin.is_valid_number(series, number):
            abort(404)
        current = db.get_override(conn, entry_id, number) or series
        if current is not series and current["geloescht"]:
            abort(404)
        old_date = (current["datum"] if current is not series and current["datum"]
                    else fin.occurrence_date(series, number))
        db.edit_occurrence(conn, entry_id, number, "einzeln", new_date, current["beschreibung"],
                           current["kategorie"], current["notiz"], current["betrag_cent"], current["typ"])
        _log("termin", "verschieben", current["beschreibung"], {"datum": old_date}, {"datum": new_date},
             info="Einzelner Termin einer Serie")
    else:
        abort(400)

    flash(f"„{current['beschreibung']}“ verschoben auf {fin.format_date(new_date)}.", "ok")
    return redirect(url_for("show_month", month=fin.month_of(new_date)))


UPCOMING_LIMIT = 5   # upcoming payments shown for series without end date


@app.route("/serie/<int:rid>/<int:number>", methods=["GET", "POST"])
def edit_occurrence(rid, number):
    """Change or delete one occurrence of a recurring transaction."""
    conn = db.get_db()
    series = db.get_recurring(conn, g.user["id"], rid)
    if series is None or not fin.is_valid_number(series, number):
        abort(404)
    override = db.get_override(conn, rid, number)
    if override is not None and override["geloescht"]:
        abort(404)
    current = override or {**dict(series), "datum": fin.occurrence_date(series, number)}

    if request.method == "GET":
        # Overview of the payments still due; open-ended series: only the next few
        limit = None if series["end_datum"] else UPCOMING_LIMIT
        upcoming = fin.upcoming_occurrences(series, db.all_overrides(conn, g.user["id"]),
                                            date.today().isoformat(), limit)
        return render_template(
            "edit.html", entry=current, series=series, number=number,
            count=fin.occurrence_count(series), scopes=db.SCOPES,
            upcoming=upcoming, upcoming_total=fin.day_total(upcoming), upcoming_limit=limit,
            back=_return_path(),
        )

    scope = request.form.get("umfang")
    if scope not in db.SCOPES:
        flash("Bitte auswählen, welche Termine geändert werden sollen.", "fehler")
        return redirect(url_for("edit_occurrence", rid=rid, number=number, zurueck=_return_path()))

    if request.form.get("aktion") == "loeschen":
        ask = _ask_balance_change(lambda c: db.delete_occurrence(c, rid, number, scope),
                                  f"{series['beschreibung']} löschen ({db.SCOPES[scope]})",
                                  "Betrag (vergangene Termine)")
        if ask:
            return ask
        db.delete_occurrence(conn, rid, number, scope)
        _log("termin", "loeschen", series["beschreibung"],
             info=f"Termin vom {fin.format_date(current['datum'])} · {db.SCOPES[scope]}")
        flash(f"Gelöscht: {db.SCOPES[scope]}.", "ok")
        return redirect(_return_path() or url_for("show_month", month=fin.month_of(current["datum"])))

    try:
        iso_date, *values = _parse_transaction(request.form)
    except ValueError as e:
        flash(str(e), "fehler")
        return redirect(url_for("edit_occurrence", rid=rid, number=number, zurueck=_return_path()))
    ask = _ask_balance_change(lambda c: db.edit_occurrence(c, rid, number, scope, iso_date, *values),
                              f"{series['beschreibung']} ändern ({db.SCOPES[scope]})",
                              "Veränderung (vergangene Termine)")
    if ask:
        return ask
    keys = ("beschreibung", "kategorie", "notiz", "betrag_cent", "typ")
    before = {"datum": current["datum"], **{k: current[k] for k in keys}}
    db.edit_occurrence(conn, rid, number, scope, iso_date, *values)
    _log("termin", "aendern", series["beschreibung"], before, {"datum": iso_date, **dict(zip(keys, values))},
         info=f"Termin vom {fin.format_date(before['datum'])} · {db.SCOPES[scope]}")
    flash(f"Geändert: {db.SCOPES[scope]}.", "ok")
    return redirect(_return_path() or url_for("show_month", month=fin.month_of(iso_date)))


@app.route("/wiederkehrend", methods=["GET", "POST"])
def recurring():
    conn = db.get_db()
    if request.method == "POST":
        try:
            _save_recurring(conn, request.form)
        except ValueError as e:
            flash(str(e), "fehler")
        return redirect(url_for("recurring"))
    return recurring_by_period("unbegrenzt")


_PERIODS = {"begrenzt": "Begrenzte", "unbegrenzt": "Unbegrenzte"}


@app.get("/wiederkehrend/<int:rid>/zahlungen")
def series_payments(rid):
    """All payments of one series, from the start date to the end date."""
    conn, uid = db.get_db(), g.user["id"]
    series = db.get_recurring(conn, uid, rid)
    if series is None:
        abort(404)
    period = request.args.get("zeitraum")
    period = period if period in _PERIODS else None
    today = _today().isoformat()
    overrides = db.all_overrides(conn, uid)
    year_view = not series["end_datum"]
    if year_view:
        # Series without end date: all payments of the current year (and what was paid so far this year)
        chosen = request.args.get("jahr", "")
        year = chosen if chosen.isdigit() and len(chosen) == 4 and 2000 <= int(chosen) <= 2099 else today[:4]
        needed = (fin.month_index(year + "-12") - fin.month_index(fin.month_of(series["start_datum"]))) \
            // series["intervall_monate"] + 2 + len(overrides)

        def key(row):
            """Same name and same note (ignoring case and spaces at the edges) belong together."""
            return ((row["beschreibung"] or "").strip().casefold(), (row["notiz"] or "").strip().casefold())

        wanted = key(series)

        def of_year(r):
            n = (fin.month_index(year + "-12") - fin.month_index(fin.month_of(r["start_datum"]))) \
                // r["intervall_monate"] + 2 + len(overrides)
            return [p for p in fin.all_occurrences(r, overrides, max(n, 1)) if p["datum"][:4] == year]

        payments = of_year(series)
        # Same name and same note this year: other series (also finished ones, e.g. before a price change) and single bookings
        for r in db.all_recurring(conn, uid):
            if r["id"] != rid and key(r) == wanted:
                payments += of_year(r)
        for t in db.all_transactions(conn, uid):
            if t["datum"][:4] == year and key(t) == wanted:
                payments.append({**dict(t), "is_single": True, "is_changed": False, "number": None})
        payments.sort(key=lambda p: p["datum"])
    else:
        year = None
        payments = fin.all_occurrences(series, overrides, None)
    past = [p for p in payments if p["datum"] < today]
    return render_template(
        "series_payments.html", series=series, period=period, payments=payments, today=today,
        total=fin.day_total(payments), total_past=fin.day_total(past),
        total_open=fin.day_total(payments) - fin.day_total(past), past_count=len(past),
        year=year, planned=None if year_view else fin.occurrence_count(series),
        prev_year=int(year) - 1 if year and int(year) > 2000 else None,
        next_year=int(year) + 1 if year and int(year) < 2099 else None,
    )


def _back_to_recurring():
    """Back to the list the form was sent from (all, begrenzt or unbegrenzt)."""
    period = request.form.get("zeitraum")
    if period in _PERIODS:
        return redirect(url_for("recurring_by_period", period=period))
    return redirect(url_for("recurring"))


@app.get("/wiederkehrend/<period>")
def recurring_by_period(period):
    """Recurring transactions with an end date (begrenzt) or without one (unbegrenzt)."""
    if period not in _PERIODS:
        abort(404)
    limited = period == "begrenzt"
    series_list = [r for r in db.all_recurring(db.get_db(), g.user["id"])
                   if bool(r["end_datum"]) == limited]
    today = _today().isoformat()
    # Finished series (end date before today) are no longer listed, but still count in the totals
    shown = [r for r in series_list if not (limited and r["end_datum"] < today)]
    finished = len(series_list) - len(shown)
    # Limited series in the category "Ratenzahlung" get their own list
    installments = [r for r in shown if limited and _is_installment(r)]
    all_series = db.all_recurring(db.get_db(), g.user["id"])
    running = [r for r in all_series if not r["end_datum"] or r["end_datum"] >= today]
    return render_template(
        "recurring_period.html",
        period=period,
        count_limited=sum(1 for r in running if r["end_datum"]),
        count_unlimited=sum(1 for r in running if not r["end_datum"]),
        heading=f"{_PERIODS[period]} Daueraufträge",
        limited=limited,
        series_list=[r for r in shown if r not in installments],
        installments=installments,
        finished=finished,
        installment_totals=fin.recurring_totals(installments),
        totals=fin.recurring_totals(series_list),
        today=today,
    )


INSTALLMENT_CATEGORY = "ratenzahlung"


def _is_installment(r) -> bool:
    return (r["kategorie"] or "").strip().lower() == INSTALLMENT_CATEGORY


@app.post("/wiederkehrend/<int:rid>/beenden")
def end_recurring(rid):
    """Sets the end date; past transactions remain unchanged."""
    conn = db.get_db()
    series = db.get_recurring(conn, g.user["id"], rid)
    if series is None:
        abort(404)
    try:
        end = _parse_date(request.form.get("end_datum"), "Bitte ein gültiges Enddatum eingeben.")
        if end < series["start_datum"]:
            raise ValueError("Das Enddatum darf nicht vor dem Startdatum liegen.")
    except ValueError as e:
        flash(str(e), "fehler")
    else:
        ask = _ask_balance_change(lambda c: db.set_recurring_end(c, rid, end),
                                  f"{series['beschreibung']} beenden", "Betrag (vergangene Termine)")
        if ask:
            return ask
        db.set_recurring_end(conn, rid, end)
        _log("serie", "beenden", series["beschreibung"], {"end_datum": series["end_datum"]}, {"end_datum": end},
             info="Dauerauftrag beendet")
        flash(f"Läuft jetzt bis einschließlich {fin.format_date(end)}.", "ok")
    return _back_to_recurring()


@app.post("/wiederkehrend/<int:rid>/loeschen")
def delete_recurring(rid):
    conn = db.get_db()
    if db.get_recurring(conn, g.user["id"], rid) is None:
        abort(404)
    ask = _ask_balance_change(lambda c: db.delete_recurring(c, rid),
                              f"{db.get_recurring(conn, g.user['id'], rid)['beschreibung']} · Dauerauftrag löschen",
                              "Betrag (vergangene Termine)")
    if ask:
        return ask
    gone = db.get_recurring(conn, g.user["id"], rid)
    db.delete_recurring(conn, rid)
    _log("serie", "loeschen", gone["beschreibung"], old=_series_state(gone),
         info=f"{fin.rhythm_label(gone['intervall_monate'])} · {fin.format_eur(gone['betrag_cent'])}")
    flash("Dauerauftrag gelöscht.", "ok")
    return _back_to_recurring()


@app.route("/wiederkehrend/<int:rid>/bearbeiten", methods=["GET", "POST"])
def edit_series(rid):
    """Changes a whole series: all fields, rhythm, start date and end date (also removing it)."""
    conn, uid = db.get_db(), g.user["id"]
    series = db.get_recurring(conn, uid, rid)
    if series is None:
        abort(404)
    period = request.values.get("zeitraum")
    period = period if period in _PERIODS else None
    if request.method == "POST":
        try:
            values = _parse_recurring(request.form)
        except ValueError as e:
            flash(str(e), "fehler")
            return redirect(url_for("edit_series", rid=rid, zeitraum=period))
        ask = _ask_balance_change(lambda cn: db.update_series(cn, rid, *values),
                                  f"{values[0]} · Serie ändern", "Veränderung (vergangene Termine)")
        if ask:
            return ask
        before = _series_state(series)
        reset = db.update_series(conn, rid, *values)
        _log("serie", "aendern", values[0], before, dict(zip(_SERIES_KEYS, values)),
             info=f"{reset} einzeln geänderte Termine zurückgesetzt" if reset else "")
        text = f"„{values[0]}“ aktualisiert."
        if reset:
            text += f" {reset} einzeln geänderte oder gelöschte Termine wurden dabei zurückgesetzt."
        flash(text, "ok")
        if period:   # the series may now belong to the other list (with / without end date)
            return redirect(url_for("recurring_by_period", period="begrenzt" if values[-1] else "unbegrenzt"))
        return redirect(url_for("recurring"))
    changed = sum(1 for o in db.all_overrides(conn, uid)
                  if o["recurring_id"] == rid and fin.is_valid_number(series, o["nummer"]))
    return render_template("edit_series.html", series=series, period=period, overrides_count=changed)


@app.route("/kategorien/jahr")
@app.route("/kategorien/jahr/<int:year>")
def category_overview_year(year=None):
    today = date.today()
    if year is None:
        year = today.year
    conn, uid = db.get_db(), g.user["id"]
    transactions = db.all_transactions(conn, uid)
    recurring = db.all_recurring(conn, uid)
    overrides = db.all_overrides(conn, uid)

    all_entries = []
    for mon in range(1, 13):
        all_entries.extend(
            fin.month_summary(transactions, recurring, f"{year:04d}-{mon:02d}", overrides)["entries"]
        )
    all_entries = fin.with_subs(all_entries, db.all_subs(conn, uid))

    cat_expenses = fin.category_totals(all_entries, fin.EXPENSE)
    cat_income = fin.category_totals(all_entries, fin.INCOME)

    return render_template(
        "kategorien_jahr.html",
        year=year,
        is_current_year=year == today.year,
        prev_year=year - 1,
        next_year=year + 1,
        cat_expenses=cat_expenses,
        total_expenses=sum(c["betrag_cent"] for c in cat_expenses),
        expenses_by_cat=_by_cat(all_entries, fin.EXPENSE),
        cat_income=cat_income,
        total_income=sum(c["betrag_cent"] for c in cat_income),
        income_by_cat=_by_cat(all_entries, fin.INCOME),
    )


@app.route("/kategorien")
@app.route("/kategorien/<month>")
def category_overview(month=None):
    if month is None:
        month = fin.current_month()
    if not fin.is_valid_month(month):
        abort(404)
    conn, uid = db.get_db(), g.user["id"]
    summary = fin.month_summary(db.all_transactions(conn, uid), db.all_recurring(conn, uid),
                                month, db.all_overrides(conn, uid))
    entries = fin.with_subs(summary["entries"], db.all_subs(conn, uid))
    cat_expenses = fin.category_totals(entries, fin.EXPENSE)
    cat_income = fin.category_totals(entries, fin.INCOME)

    return render_template(
        "kategorien.html",
        month=month,
        is_current=month == fin.current_month(),
        prev_month=fin.shift_month(month, -1),
        next_month=fin.shift_month(month, 1),
        cat_expenses=cat_expenses,
        total_expenses=sum(c["betrag_cent"] for c in cat_expenses),
        expenses_by_cat=_by_cat(entries, fin.EXPENSE),
        cat_income=cat_income,
        total_income=sum(c["betrag_cent"] for c in cat_income),
        income_by_cat=_by_cat(entries, fin.INCOME),
    )


# --- Change history ---------------------------------------------------------------------

HISTORY_LIMIT = 300
HISTORY_GROUPS = {"neu": "neu", "aendern": "aendern", "verschieben": "aendern", "beenden": "aendern",
                  "zurueck": "aendern", "loeschen": "loeschen"}
HISTORY_WORDS = {"neu": "Angelegt", "aendern": "Geändert", "verschieben": "Verschoben",
                 "beenden": "Beendet", "zurueck": "Rückgängig", "loeschen": "Gelöscht"}
HISTORY_AREAS = {"buchung": "Buchung", "serie": "Dauerauftrag", "termin": "Serientermin",
                 "unterbuchung": "Unterbuchung", "budget": "Budget", "kategorie": "Kategorie"}


def _history_time(stamp: str) -> str:
    """'Heute, 18:12', 'Gestern, 09:02' or '23.12., 11:48'."""
    day, clock = stamp[:10], stamp[11:16]
    today = _today()
    if day == today.isoformat():
        return f"Heute, {clock}"
    if day == (today - timedelta(days=1)).isoformat():
        return f"Gestern, {clock}"
    return f"{day[8:10]}.{day[5:7]}.{'' if day[:4] == str(today.year) else day[:4]}, {clock}"


def _history_view(conn, uid, entry) -> dict:
    old = json.loads(entry["alt"]) if entry["alt"] else None
    new = json.loads(entry["neu"]) if entry["neu"] else None
    lines = fin.changes(old, new) if old and new else []
    if entry["aktion"] == "aendern" and entry["art"] == "budget" and old and new:
        lines = [("Betrag", fin.format_eur(old["betrag_cent"]), fin.format_eur(new["betrag_cent"]))]
    if entry["aktion"] == "beenden" and old and new:
        lines = fin.changes(old, new)
    if entry["aktion"] in ("neu", "loeschen") and entry["art"] == "budget":
        state = new or old
        lines = []
        info = f"Monatsbudget · {fin.format_eur(state['betrag_cent'])}"
    else:
        info = entry["info"]
    return {
        "id": entry["id"], "group": HISTORY_GROUPS.get(entry["aktion"], "aendern"),
        "word": HISTORY_WORDS.get(entry["aktion"], entry["aktion"]),
        "area": HISTORY_AREAS.get(entry["art"], entry["art"]),
        "title": entry["titel"], "info": info, "lines": lines,
        "time": _history_time(entry["zeit"]),
        "undone": bool(entry["rueckgaengig"]),
        "can_restore": db.can_restore(conn, uid, entry),
        "button": "Wiederherstellen" if entry["aktion"] == "loeschen" else "Rückgängig",
    }


@app.get("/verlauf")
def history():
    """Everything that was created, changed, moved or deleted, newest first."""
    conn, uid = db.get_db(), g.user["id"]
    group = request.args.get("art")
    group = group if group in ("neu", "aendern", "loeschen") else ""
    entries = [_history_view(conn, uid, e) for e in db.history(conn, uid, HISTORY_LIMIT)]
    if group:
        entries = [e for e in entries if e["group"] == group]
    return render_template("history.html", entries=entries, group=group, limit=HISTORY_LIMIT)


@app.post("/verlauf/<int:lid>/zurueck")
def restore_change(lid):
    """Undoes a change of a single booking (asks first if the account balance of the past changes)."""
    conn, uid = db.get_db(), g.user["id"]
    entry = db.get_history_entry(conn, uid, lid)
    if entry is None or entry["art"] != "buchung":
        abort(404)
    if not db.can_restore(conn, uid, entry):
        flash("Das lässt sich nicht mehr zurücknehmen: Die Buchung wurde seitdem erneut geändert.", "fehler")
        return redirect(url_for("history"))
    ask = _ask_balance_change(lambda c: db.restore_transaction(c, uid, entry),
                              f"{entry['titel']} · {HISTORY_WORDS[entry['aktion']].lower()} zurücknehmen")
    if ask:
        return ask
    before = json.loads(entry["neu"]) if entry["neu"] else None
    after = json.loads(entry["alt"]) if entry["alt"] else None
    tid = db.restore_transaction(conn, uid, entry)
    _log("buchung", "zurueck", entry["titel"], before, {k: after[k] for k in db.TRANSACTION_FIELDS} if after else None,
         info=f"{HISTORY_WORDS[entry['aktion']]} zurückgenommen", ref_id=tid)
    flash("Zurückgenommen.", "ok")
    return redirect(url_for("history"))


@app.get("/budget")
@app.get("/budget/<month>")
def budget(month=None):
    """Monthly budgets per category and how much of each is used in the chosen month."""
    month = month or fin.current_month()
    if not fin.is_valid_month(month):
        abort(404)
    conn, uid = db.get_db(), g.user["id"]
    summary = fin.month_summary(db.all_transactions(conn, uid), db.all_recurring(conn, uid),
                                month, db.all_overrides(conn, uid))
    entries = fin.with_subs(summary["entries"], db.all_subs(conn, uid))
    with_budget, without_budget = fin.budget_rows(fin.category_totals(entries, fin.EXPENSE),
                                                  db.all_budgets(conn, uid))
    return render_template(
        "budget.html", month=month, is_current=month == fin.current_month(),
        prev_month=fin.shift_month(month, -1), next_month=fin.shift_month(month, 1),
        with_budget=with_budget, without_budget=without_budget,
        budget_total=sum(r["budget"] for r in with_budget),
        spent_total=sum(r["spent"] for r in with_budget),
    )


@app.post("/budget")
def save_budget():
    """Sets (or with an empty amount removes) the monthly budget of one category."""
    category = request.form.get("kategorie", "").strip()
    amount = request.form.get("betrag", "").strip()
    back = _return_path() or url_for("budget")
    if not category:
        flash("Bitte eine Kategorie eingeben.", "fehler")
        return redirect(back)
    try:
        cents = fin.parse_amount(amount) if amount else None
    except ValueError as e:
        flash(str(e), "fehler")
        return redirect(back)
    existing = next((b for b in db.all_budgets(db.get_db(), g.user["id"])
                     if b["kategorie"].strip().casefold() == category.casefold()), None)
    db.set_budget(db.get_db(), g.user["id"], category, cents)
    if existing or cents:
        _log("budget", "loeschen" if not cents else "aendern" if existing else "neu", category,
             old={"betrag_cent": existing["betrag_cent"]} if existing else None,
             new={"betrag_cent": cents} if cents else None,
             info="Monatsbudget")
    flash(f"Budget für „{category}“ gespeichert." if cents else f"Budget für „{category}“ entfernt.", "ok")
    return redirect(back)


SEARCH_LIMIT = 200   # hits shown at most (the totals count all hits)


@app.get("/suche")
def search():
    """Search in descriptions, categories and notes of all bookings, series payments and sub-bookings."""
    conn, uid = db.get_db(), g.user["id"]
    query = request.args.get("q", "").strip()[:100]
    kind = request.args.get("typ")
    kind = kind if kind in (fin.INCOME, fin.EXPENSE) else ""
    today = _today()
    entries = fin.all_entries(db.all_transactions(conn, uid), db.all_recurring(conn, uid),
                              db.all_overrides(conn, uid), f"{today.year}-12-31")
    years = sorted({e["datum"][:4] for e in entries}, reverse=True)
    year = request.args.get("jahr", "")
    year = year if year in years else ""
    if kind:
        entries = [e for e in entries if e["typ"] == kind]
    if year:
        entries = [e for e in entries if e["datum"][:4] == year]
    searched = bool(query or kind or year)
    hits = fin.search_entries(entries, db.all_subs(conn, uid), query) if searched else []
    return render_template(
        "search.html", q=query, typ=kind, year=year, years=years, searched=searched,
        hits=hits[:SEARCH_LIMIT], hit_count=len(hits), limit=SEARCH_LIMIT,
        total_income=sum(e["betrag_cent"] for e in hits if e["typ"] == fin.INCOME),
        total_expenses=sum(e["betrag_cent"] for e in hits if e["typ"] == fin.EXPENSE),
    )


def _by_month(entries):
    """[(month "YYYY-MM", entries, balance_cents)] with the newest month first, bookings newest first."""
    groups = {}
    for e in sorted(entries, key=lambda e: e["datum"], reverse=True):
        groups.setdefault(fin.month_of(e["datum"]), []).append(e)
    return [(m, items, fin.day_total(items)) for m, items in sorted(groups.items(), reverse=True)]


def _investment_view(entries):
    """Template values for the investment pages: only entries whose category contains "Investment"."""
    entries = [e for e in entries if fin.is_investment(e)]
    cat_expenses = fin.category_totals(entries, fin.EXPENSE)
    cat_income = fin.category_totals(entries, fin.INCOME)
    total_expenses = sum(c["betrag_cent"] for c in cat_expenses)
    total_income = sum(c["betrag_cent"] for c in cat_income)
    return dict(
        entries=entries,
        months_expense=_by_month([e for e in entries if e["typ"] == fin.EXPENSE]),
        months_income=_by_month([e for e in entries if e["typ"] == fin.INCOME]),
        n_expense=sum(1 for e in entries if e["typ"] == fin.EXPENSE),
        n_income=sum(1 for e in entries if e["typ"] == fin.INCOME),
        cat_expenses=cat_expenses, total_expenses=total_expenses,
        expenses_by_cat=_by_cat(entries, fin.EXPENSE),
        cat_income=cat_income, total_income=total_income,
        income_by_cat=_by_cat(entries, fin.INCOME),
        balance=total_income - total_expenses,
    )


@app.route("/investment")
@app.route("/investment/<month>")
def investment(month=None):
    """Overview of all bookings in categories containing "Investment" (income and expenses)."""
    if month is None:
        month = fin.current_month()
    if not fin.is_valid_month(month):
        abort(404)
    conn, uid = db.get_db(), g.user["id"]
    summary = fin.month_summary(db.all_transactions(conn, uid), db.all_recurring(conn, uid),
                                month, db.all_overrides(conn, uid))
    return render_template(
        "investment.html",
        month=month,
        is_current=month == fin.current_month(),
        prev_month=fin.shift_month(month, -1),
        next_month=fin.shift_month(month, 1),
        **_investment_view(fin.with_subs(summary["entries"], db.all_subs(conn, uid))),
    )


@app.route("/investment/jahr")
@app.route("/investment/jahr/<int:year>")
def investment_year(year=None):
    today = date.today()
    if year is None:
        year = today.year
    conn, uid = db.get_db(), g.user["id"]
    transactions = db.all_transactions(conn, uid)
    recurring = db.all_recurring(conn, uid)
    overrides = db.all_overrides(conn, uid)
    entries = []
    for mon in range(1, 13):
        entries.extend(
            fin.month_summary(transactions, recurring, f"{year:04d}-{mon:02d}", overrides)["entries"]
        )
    return render_template(
        "investment_jahr.html",
        year=year,
        is_current_year=year == today.year,
        prev_year=year - 1,
        next_year=year + 1,
        **_investment_view(fin.with_subs(entries, db.all_subs(conn, uid))),
    )


db.init_db()

if __name__ == "__main__":
    # Locally the app runs without HTTPS, so allow cookies over http as well.
    # For access from a phone on your own Wi-Fi: set host="0.0.0.0".
    app.config["SESSION_COOKIE_SECURE"] = False
    app.run(host="127.0.0.1", port=5000, debug=True)
