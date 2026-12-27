"""SQLite access of the finance app."""

import calendar
import json
import sqlite3
from pathlib import Path

from flask import g

import finance as fin

DB_PATH = Path(__file__).with_name("finanzen.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL DEFAULT 1,    -- owner (users.id)
    datum         TEXT    NOT NULL,              -- YYYY-MM-DD
    beschreibung  TEXT    NOT NULL,
    kategorie     TEXT    NOT NULL DEFAULT '',
    notiz         TEXT    NOT NULL DEFAULT '',
    betrag_cent   INTEGER NOT NULL CHECK (betrag_cent > 0),
    typ           TEXT    NOT NULL CHECK (typ IN ('einnahme', 'ausgabe'))
);

CREATE TABLE IF NOT EXISTS recurring (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id          INTEGER NOT NULL DEFAULT 1, -- owner (users.id)
    beschreibung     TEXT    NOT NULL,
    kategorie        TEXT    NOT NULL DEFAULT '',
    notiz            TEXT    NOT NULL DEFAULT '',
    betrag_cent      INTEGER NOT NULL CHECK (betrag_cent > 0),
    typ              TEXT    NOT NULL CHECK (typ IN ('einnahme', 'ausgabe')),
    intervall_monate INTEGER NOT NULL DEFAULT 1, -- 1, 3, 6 or 12
    tag              INTEGER NOT NULL DEFAULT 1, -- booking day 1–31 (end of month in short months)
    start_datum      TEXT    NOT NULL,           -- YYYY-MM-DD, date of the first occurrence
    end_datum        TEXT                        -- YYYY-MM-DD or NULL = unlimited
);

-- Individually changed or deleted occurrences of a series (owner via the series)
CREATE TABLE IF NOT EXISTS recurring_overrides (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    recurring_id  INTEGER NOT NULL REFERENCES recurring(id),
    nummer        INTEGER NOT NULL,              -- sequence number of the occurrence, from 0
    geloescht     INTEGER NOT NULL DEFAULT 0,
    datum         TEXT,
    beschreibung  TEXT,
    kategorie     TEXT,
    notiz         TEXT,
    betrag_cent   INTEGER,
    typ           TEXT,
    UNIQUE (recurring_id, nummer)
);

-- Sub-bookings: parts of a booking or of a series (e.g. the single insurances inside one
-- monthly insurance payment). parent_art 'buchung' = transactions.id, 'serie' = recurring.id
CREATE TABLE IF NOT EXISTS unterbuchungen (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    parent_art    TEXT    NOT NULL CHECK (parent_art IN ('buchung', 'serie')),
    parent_id     INTEGER NOT NULL,
    beschreibung  TEXT    NOT NULL,
    kategorie     TEXT    NOT NULL DEFAULT '',
    notiz         TEXT    NOT NULL DEFAULT '',
    betrag_cent   INTEGER NOT NULL CHECK (betrag_cent > 0)
);

-- User accounts; password only as a hash. Demo accounts may not change their password.
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    benutzername  TEXT    NOT NULL UNIQUE,
    passwort_hash TEXT    NOT NULL,
    ist_demo      INTEGER NOT NULL DEFAULT 0
);

-- Monthly budget per category (only categories with a budget have a row)
CREATE TABLE IF NOT EXISTS budgets (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    kategorie     TEXT    NOT NULL,
    betrag_cent   INTEGER NOT NULL CHECK (betrag_cent > 0)
);

-- Change history: every change the user makes (kept for a limited time, see HISTORY_DAYS)
CREATE TABLE IF NOT EXISTS verlauf (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    zeit          TEXT    NOT NULL,              -- YYYY-MM-DD HH:MM:SS (German time)
    art           TEXT    NOT NULL,              -- buchung, serie, termin, unterbuchung, budget, kategorie
    aktion        TEXT    NOT NULL,              -- neu, aendern, verschieben, loeschen, beenden, zurueck
    ref_id        INTEGER,                       -- id of the changed row (for single bookings)
    titel         TEXT    NOT NULL DEFAULT '',
    info          TEXT    NOT NULL DEFAULT '',
    alt           TEXT,                          -- JSON: state before
    neu           TEXT,                          -- JSON: state after
    rueckgaengig  INTEGER NOT NULL DEFAULT 0     -- 1 = already undone / restored
);

-- Times of failed logins (seconds since 1970), for the lock per username
CREATE TABLE IF NOT EXISTS login_fehlversuche (
    zeit          REAL    NOT NULL,
    benutzername  TEXT    NOT NULL DEFAULT ''
);
"""


def connect(path=None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_db() -> sqlite3.Connection:
    """Connection for the current request (closed automatically at the end)."""
    if "db" not in g:
        g.db = connect()
    return g.db


def _close_db(_exc) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_app(app) -> None:
    app.teardown_appcontext(_close_db)


def init_db(path=None) -> None:
    with connect(path) as conn:
        conn.executescript(SCHEMA)
        _migrate_users(conn)
        _migrate_recurring(conn)
        _add_tag_column(conn)
        _add_column(conn, "transactions", "user_id", "INTEGER NOT NULL DEFAULT 1")
        _add_column(conn, "recurring", "user_id", "INTEGER NOT NULL DEFAULT 1")
        _add_column(conn, "login_fehlversuche", "benutzername", "TEXT NOT NULL DEFAULT ''")
        _add_notiz_columns(conn)


def _add_notiz_columns(conn) -> None:
    _add_column(conn, "transactions", "notiz", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "recurring", "notiz", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "recurring_overrides", "notiz", "TEXT")
    _add_column(conn, "unterbuchungen", "notiz", "TEXT NOT NULL DEFAULT ''")


def _columns(conn, table) -> set:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def _add_column(conn, table, column, definition) -> None:
    """Adds a column to databases created before it was introduced.

    Existing rows get the default value, e.g. user_id 1 = the previously only account.
    """
    if column not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        conn.commit()


def _migrate_users(conn) -> None:
    """Converts the old table for exactly one account (CHECK id = 1) to the new format."""
    if "ist_demo" in _columns(conn, "users"):
        return
    conn.execute("ALTER TABLE users RENAME TO users_alt")
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO users (id, benutzername, passwort_hash)"
                 " SELECT id, benutzername, passwort_hash FROM users_alt")
    conn.execute("DROP TABLE users_alt")
    conn.commit()


def _add_tag_column(conn) -> None:
    """Adds the column `tag` to databases created before it was introduced."""
    if "tag" in _columns(conn, "recurring"):
        return
    conn.execute("ALTER TABLE recurring ADD COLUMN tag INTEGER NOT NULL DEFAULT 1")
    conn.execute("UPDATE recurring SET tag = CAST(substr(start_datum, 9, 2) AS INTEGER)")
    conn.commit()


def _migrate_recurring(conn) -> None:
    """Converts the old format (tag_im_monat, start_monat, end_monat) to the new one."""
    if "start_monat" not in _columns(conn, "recurring"):
        return
    old_rows = conn.execute("SELECT * FROM recurring").fetchall()
    conn.execute("DROP TABLE recurring")
    conn.executescript(SCHEMA)
    for r in old_rows:
        year, mon = (int(x) for x in r["start_monat"].split("-"))
        day = min(r["tag_im_monat"], calendar.monthrange(year, mon)[1])
        start = f"{year:04d}-{mon:02d}-{day:02d}"
        end = None
        if r["end_monat"]:
            year, mon = (int(x) for x in r["end_monat"].split("-"))
            end = f"{year:04d}-{mon:02d}-{calendar.monthrange(year, mon)[1]:02d}"
        conn.execute(
            "INSERT INTO recurring (id, beschreibung, kategorie, betrag_cent, typ,"
            " intervall_monate, tag, start_datum, end_datum) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)",
            (r["id"], r["beschreibung"], r["kategorie"], r["betrag_cent"], r["typ"],
             r["tag_im_monat"], start, end),
        )
    conn.commit()


# --- Single transactions --------------------------------------------------------

# Functions taking `uid` only see and change data of this user.

def all_transactions(conn, uid):
    return conn.execute("SELECT * FROM transactions WHERE user_id = ? ORDER BY datum, id",
                        (uid,)).fetchall()


def get_transaction(conn, uid, tid):
    return conn.execute("SELECT * FROM transactions WHERE id = ? AND user_id = ?",
                        (tid, uid)).fetchone()


def add_transaction(conn, uid, iso_date, description, category, note, amount_cents, kind):
    """Creates a booking and returns its id."""
    cur = conn.execute(
        "INSERT INTO transactions (user_id, datum, beschreibung, kategorie, notiz, betrag_cent, typ)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (uid, iso_date, description, category, note, amount_cents, kind),
    )
    conn.commit()
    return cur.lastrowid


def update_transaction(conn, uid, tid, iso_date, description, category, note, amount_cents, kind):
    conn.execute(
        "UPDATE transactions SET datum = ?, beschreibung = ?, kategorie = ?, notiz = ?,"
        " betrag_cent = ?, typ = ? WHERE id = ? AND user_id = ?",
        (iso_date, description, category, note, amount_cents, kind, tid, uid),
    )
    conn.commit()


def delete_transaction(conn, uid, tid):
    conn.execute("DELETE FROM transactions WHERE id = ? AND user_id = ?", (tid, uid))
    conn.execute("DELETE FROM unterbuchungen WHERE parent_art = 'buchung' AND parent_id = ? AND user_id = ?",
                 (tid, uid))
    conn.commit()


# --- Recurring transactions ------------------------------------------------------
# Functions taking `rid` but no `uid` expect a series whose ownership has already
# been checked via get_recurring(conn, uid, rid).

def all_recurring(conn, uid):
    return conn.execute(
        "SELECT * FROM recurring WHERE user_id = ? ORDER BY typ, start_datum, beschreibung", (uid,)
    ).fetchall()


def category_names(conn, uid) -> list:
    """Categories this user has already used (bookings, series and changed occurrences).

    Spelling variants that differ only in upper/lower case count as one category; the
    spelling used most often wins. Sorted alphabetically, without empty entries.
    """
    rows = conn.execute(
        "SELECT TRIM(kategorie) AS name, COUNT(*) AS n FROM ("
        " SELECT kategorie FROM transactions WHERE user_id = ?"
        " UNION ALL SELECT kategorie FROM recurring WHERE user_id = ?"
        " UNION ALL SELECT o.kategorie FROM recurring_overrides o"
        "   JOIN recurring r ON r.id = o.recurring_id WHERE r.user_id = ?"
        " UNION ALL SELECT kategorie FROM unterbuchungen WHERE user_id = ?"
        ") WHERE TRIM(COALESCE(kategorie, '')) != '' GROUP BY TRIM(kategorie)",
        (uid, uid, uid, uid),
    ).fetchall()
    best = {}
    for row in sorted(rows, key=lambda r: (-r["n"], r["name"])):
        best.setdefault(row["name"].casefold(), row["name"])
    return sorted(best.values(), key=str.casefold)


def remove_category(conn, uid, name) -> None:
    """Removes a category from all bookings, series and changed occurrences of this user.

    Only the category is cleared, nothing else changes. All spellings that differ only in
    upper/lower case or surrounding spaces are removed together.
    """
    key = name.strip().casefold()
    own_series = "recurring_id IN (SELECT id FROM recurring WHERE user_id = ?)"
    for table, owner, params in (("transactions", "user_id = ?", (uid,)),
                                 ("recurring", "user_id = ?", (uid,)),
                                 ("unterbuchungen", "user_id = ?", (uid,)),
                                 ("recurring_overrides", own_series, (uid,))):
        used = conn.execute(f"SELECT DISTINCT kategorie FROM {table} WHERE {owner}", params).fetchall()
        spellings = [r["kategorie"] for r in used if (r["kategorie"] or "").strip().casefold() == key]
        if spellings:
            marks = ", ".join("?" * len(spellings))
            conn.execute(f"UPDATE {table} SET kategorie = '' WHERE {owner} AND kategorie IN ({marks})",
                         (*params, *spellings))
    set_budget(conn, uid, name, None)


def _insert_recurring(conn, uid, description, category, note, amount_cents, kind,
                      interval_months, day, start_date, end_date) -> int:
    cur = conn.execute(
        "INSERT INTO recurring (user_id, beschreibung, kategorie, notiz, betrag_cent, typ,"
        " intervall_monate, tag, start_datum, end_datum) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (uid, description, category, note, amount_cents, kind, interval_months, day, start_date, end_date),
    )
    return cur.lastrowid


def add_recurring(conn, uid, description, category, note, amount_cents, kind,
                  interval_months, start_date, end_date):
    rid = _insert_recurring(conn, uid, description, category, note, amount_cents, kind, interval_months,
                            int(start_date[8:10]), start_date, end_date)
    conn.commit()
    return rid


def get_recurring(conn, uid, rid):
    return conn.execute("SELECT * FROM recurring WHERE id = ? AND user_id = ?", (rid, uid)).fetchone()


def _recurring(conn, rid):
    return conn.execute("SELECT * FROM recurring WHERE id = ?", (rid,)).fetchone()


def set_recurring_end(conn, rid, end_date):
    conn.execute("UPDATE recurring SET end_datum = ? WHERE id = ?", (end_date, rid))
    conn.commit()


def update_series(conn, rid, description, category, note, amount_cents, kind,
                  interval_months, start_date, end_date) -> int:
    """Changes a whole series (all fields, the end date can be removed again with None).

    Individually changed or deleted occurrences are known by their number within the series:
    - rhythm or start date changed: the numbers no longer fit the dates, so all of them are reset
    - description, category, note, amount or type changed: like "all occurrences" when editing a
      single one, the individually changed ones take the new values, deleted ones stay deleted
    - only the end date changed: nothing is reset
    Returns how many individually changed or deleted occurrences were reset.
    """
    old = _recurring(conn, rid)
    reset = 0
    if (old["intervall_monate"], old["start_datum"]) != (interval_months, start_date):
        rows = conn.execute("SELECT nummer FROM recurring_overrides WHERE recurring_id = ?", (rid,)).fetchall()
        reset = sum(1 for o in rows if fin.is_valid_number(old, o["nummer"]))
        conn.execute("DELETE FROM recurring_overrides WHERE recurring_id = ?", (rid,))
    elif (old["beschreibung"], old["kategorie"], old["notiz"], old["betrag_cent"], old["typ"]) != \
            (description, category, note, amount_cents, kind):
        rows = conn.execute("SELECT nummer FROM recurring_overrides WHERE recurring_id = ? AND geloescht = 0",
                            (rid,)).fetchall()
        reset = sum(1 for o in rows if fin.is_valid_number(old, o["nummer"]))
        conn.execute("DELETE FROM recurring_overrides WHERE recurring_id = ? AND geloescht = 0", (rid,))
    conn.execute(
        "UPDATE recurring SET beschreibung = ?, kategorie = ?, notiz = ?, betrag_cent = ?, typ = ?,"
        " intervall_monate = ?, tag = ?, start_datum = ?, end_datum = ? WHERE id = ?",
        (description, category, note, amount_cents, kind, interval_months,
         int(start_date[8:10]), start_date, end_date, rid),
    )
    conn.commit()
    return reset


def _delete_series(conn, rid):
    conn.execute("DELETE FROM recurring_overrides WHERE recurring_id = ?", (rid,))
    conn.execute("DELETE FROM unterbuchungen WHERE parent_art = 'serie' AND parent_id = ?", (rid,))
    conn.execute("DELETE FROM recurring WHERE id = ?", (rid,))


def delete_recurring(conn, rid):
    _delete_series(conn, rid)
    conn.commit()


# --- Single occurrences of a series ------------------------------------------------

# Scope when changing/deleting an occurrence (keys are the form values)
SCOPES = {
    "einzeln": "nur dieser Termin",
    "vorher": "dieser und alle vorherigen Termine",
    "ab": "dieser und alle folgenden Termine",
    "alle": "alle Termine der Serie",
}


def all_overrides(conn, uid):
    return conn.execute(
        "SELECT o.* FROM recurring_overrides o JOIN recurring r ON r.id = o.recurring_id"
        " WHERE r.user_id = ?", (uid,)
    ).fetchall()


def get_override(conn, rid, number):
    return conn.execute(
        "SELECT * FROM recurring_overrides WHERE recurring_id = ? AND nummer = ?", (rid, number)
    ).fetchone()


def _upsert_override(conn, rid, number, deleted, iso_date=None, description=None,
                     category=None, note=None, amount_cents=None, kind=None):
    conn.execute(
        "INSERT INTO recurring_overrides (recurring_id, nummer, geloescht, datum, beschreibung,"
        " kategorie, notiz, betrag_cent, typ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (recurring_id, nummer) DO UPDATE SET geloescht = excluded.geloescht,"
        " datum = excluded.datum, beschreibung = excluded.beschreibung,"
        " kategorie = excluded.kategorie, notiz = excluded.notiz,"
        " betrag_cent = excluded.betrag_cent, typ = excluded.typ",
        (rid, number, int(deleted), iso_date, description, category, note, amount_cents, kind),
    )


def _split(conn, r, number) -> int:
    """Splits series r before occurrence `number`; returns the id of the new series (from `number`).

    The old series keeps occurrences 0 … number-1; overrides move along.
    """
    new_id = _insert_recurring(
        conn, r["user_id"], r["beschreibung"], r["kategorie"], r["notiz"], r["betrag_cent"], r["typ"],
        r["intervall_monate"], r["tag"], fin.occurrence_date(r, number), r["end_datum"],
    )
    conn.execute(
        "INSERT INTO unterbuchungen (user_id, parent_art, parent_id, beschreibung, kategorie, notiz, betrag_cent)"
        " SELECT user_id, 'serie', ?, beschreibung, kategorie, notiz, betrag_cent FROM unterbuchungen"
        " WHERE parent_art = 'serie' AND parent_id = ?", (new_id, r["id"]))
    conn.execute(
        "UPDATE recurring_overrides SET recurring_id = ?, nummer = nummer - ?"
        " WHERE recurring_id = ? AND nummer >= ?",
        (new_id, number, r["id"], number),
    )
    conn.execute("UPDATE recurring SET end_datum = ? WHERE id = ?",
                 (fin.occurrence_date(r, number - 1), r["id"]))
    return new_id


def _is_last(r, number) -> bool:
    return not fin.is_valid_number(r, number + 1)


def _apply_to_series(conn, rid, old_date, new_date, description, category, note, amount_cents, kind):
    """Applies the change of one occurrence to all occurrences of series `rid`.

    If the occurrence's date was moved, all occurrences move the same way:
    new booking day, and by the same number of months. The number of occurrences stays the same.
    Individually changed occurrences take the new values, deleted ones stay deleted.
    """
    r = _recurring(conn, rid)
    count = fin.occurrence_count(r)
    offset = fin.month_index(fin.month_of(new_date)) - fin.month_index(fin.month_of(old_date))
    # Day unchanged (e.g. 30.04. with booking day 31) -> keep the booking day
    day = r["tag"] if new_date[8:10] == old_date[8:10] else int(new_date[8:10])
    start = fin.clamped_date(fin.shift_month(fin.month_of(r["start_datum"]), offset), day)
    shifted = {**dict(r), "tag": day, "start_datum": start}
    end = fin.occurrence_date(shifted, count - 1) if count else None
    conn.execute(
        "UPDATE recurring SET beschreibung = ?, kategorie = ?, notiz = ?, betrag_cent = ?, typ = ?,"
        " tag = ?, start_datum = ?, end_datum = ? WHERE id = ?",
        (description, category, note, amount_cents, kind, day, start, end, rid),
    )
    conn.execute("DELETE FROM recurring_overrides WHERE recurring_id = ? AND geloescht = 0", (rid,))


def edit_occurrence(conn, rid, number, scope, iso_date, description, category, note, amount_cents, kind):
    """Changes occurrence `number` of series `rid` in the chosen scope (see SCOPES)."""
    r = _recurring(conn, rid)
    old_date = fin.occurrence_date(r, number)
    values = (description, category, note, amount_cents, kind)
    if scope == "einzeln":
        _upsert_override(conn, rid, number, False, iso_date, *values)
    elif scope == "alle":
        _apply_to_series(conn, rid, old_date, iso_date, *values)
    elif scope == "ab":
        target = _split(conn, r, number) if number > 0 else rid
        _apply_to_series(conn, target, old_date, iso_date, *values)
    elif scope == "vorher":
        if not _is_last(r, number):
            _split(conn, r, number + 1)
        _apply_to_series(conn, rid, old_date, iso_date, *values)
    else:
        raise ValueError(f"Unbekannter Umfang: {scope}")
    conn.commit()


def delete_occurrence(conn, rid, number, scope):
    """Deletes occurrence `number` of series `rid` in the chosen scope (see SCOPES)."""
    r = _recurring(conn, rid)
    if scope == "einzeln":
        _upsert_override(conn, rid, number, True)
    elif scope == "alle" or (scope == "ab" and number == 0) or (scope == "vorher" and _is_last(r, number)):
        _delete_series(conn, rid)
    elif scope == "ab":
        _delete_series(conn, _split(conn, r, number))
    elif scope == "vorher":
        _split(conn, r, number + 1)
        _delete_series(conn, rid)
    else:
        raise ValueError(f"Unbekannter Umfang: {scope}")
    conn.commit()


# --- Sub-bookings ------------------------------------------------------------------

SUB_LIMIT = 25   # per booking or series


def all_subs(conn, uid) -> dict:
    """All sub-bookings of the user: {("buchung" | "serie", parent id): [rows in input order]}."""
    result = {}
    for row in conn.execute("SELECT * FROM unterbuchungen WHERE user_id = ? ORDER BY id", (uid,)):
        result.setdefault((row["parent_art"], row["parent_id"]), []).append(row)
    return result


def subs_of(conn, uid, art, pid):
    return conn.execute(
        "SELECT * FROM unterbuchungen WHERE user_id = ? AND parent_art = ? AND parent_id = ? ORDER BY id",
        (uid, art, pid)).fetchall()


def get_sub(conn, uid, sid):
    return conn.execute("SELECT * FROM unterbuchungen WHERE id = ? AND user_id = ?", (sid, uid)).fetchone()


def add_sub(conn, uid, art, pid, description, category, amount_cents, note=""):
    conn.execute(
        "INSERT INTO unterbuchungen (user_id, parent_art, parent_id, beschreibung, kategorie, notiz, betrag_cent)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)", (uid, art, pid, description, category, note, amount_cents))
    conn.commit()


def update_sub(conn, uid, sid, description, category, amount_cents, note=""):
    conn.execute("UPDATE unterbuchungen SET beschreibung = ?, kategorie = ?, betrag_cent = ?, notiz = ?"
                 " WHERE id = ? AND user_id = ?", (description, category, amount_cents, note, sid, uid))
    conn.commit()


def delete_sub(conn, uid, sid):
    conn.execute("DELETE FROM unterbuchungen WHERE id = ? AND user_id = ?", (sid, uid))
    conn.commit()


# --- Change history ----------------------------------------------------------------

HISTORY_DAYS = 365
TRANSACTION_FIELDS = ("datum", "beschreibung", "kategorie", "notiz", "betrag_cent", "typ")


def transaction_state(row) -> dict:
    """The values of a booking that matter for the history and for undoing a change."""
    return {k: row[k] for k in TRANSACTION_FIELDS}


def log_change(conn, uid, now, art, action, title, old=None, new=None, info="", ref_id=None):
    """Writes one history entry; `now` is "YYYY-MM-DD HH:MM:SS". Entries older than a year are dropped."""
    conn.execute(
        "INSERT INTO verlauf (user_id, zeit, art, aktion, ref_id, titel, info, alt, neu)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (uid, now, art, action, ref_id, title, info,
         None if old is None else json.dumps(old, ensure_ascii=False),
         None if new is None else json.dumps(new, ensure_ascii=False)))
    cutoff = f"{int(now[:4]) - 1}{now[4:]}"      # one year back (HISTORY_DAYS)
    conn.execute("DELETE FROM verlauf WHERE user_id = ? AND zeit < ?", (uid, cutoff))
    conn.commit()


def history(conn, uid, limit=300):
    return conn.execute("SELECT * FROM verlauf WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                        (uid, limit)).fetchall()


def get_history_entry(conn, uid, lid):
    return conn.execute("SELECT * FROM verlauf WHERE id = ? AND user_id = ?", (lid, uid)).fetchone()


def can_restore(conn, uid, entry) -> bool:
    """May this entry of a single booking still be undone?

    Only if the booking is exactly as the change left it (otherwise a newer change would be overwritten).
    A deleted booking can always be brought back.
    """
    if entry["art"] != "buchung" or entry["rueckgaengig"] or entry["aktion"] == "zurueck":
        return False
    if entry["aktion"] == "loeschen":
        return True
    current = get_transaction(conn, uid, entry["ref_id"])
    return current is not None and transaction_state(current) == json.loads(entry["neu"])


def restore_transaction(conn, uid, entry) -> int:
    """Undoes a change of a single booking: created -> delete it, changed or moved -> old values back,
    deleted -> create it again (with its sub-bookings). Returns the id of the booking afterwards."""
    old = json.loads(entry["alt"]) if entry["alt"] else None
    tid = entry["ref_id"]
    if entry["aktion"] == "neu":
        delete_transaction(conn, uid, tid)
    elif entry["aktion"] in ("aendern", "verschieben"):
        update_transaction(conn, uid, tid, *(old[k] for k in TRANSACTION_FIELDS))
    elif entry["aktion"] == "loeschen":
        tid = add_transaction(conn, uid, *(old[k] for k in TRANSACTION_FIELDS))
        for s in old.get("unterbuchungen", []):
            add_sub(conn, uid, "buchung", tid, s["beschreibung"], s["kategorie"], s["betrag_cent"], s["notiz"])
    conn.execute("UPDATE verlauf SET rueckgaengig = 1 WHERE id = ? AND user_id = ?", (entry["id"], uid))
    conn.commit()
    return tid


# --- Budgets ------------------------------------------------------------------------

def all_budgets(conn, uid):
    return conn.execute("SELECT * FROM budgets WHERE user_id = ? ORDER BY kategorie COLLATE NOCASE",
                        (uid,)).fetchall()


def set_budget(conn, uid, category, amount_cents):
    """Sets the monthly budget of a category; None removes it. Spelling differences in
    upper/lower case or surrounding spaces count as the same category."""
    key = category.strip().casefold()
    for row in all_budgets(conn, uid):
        if row["kategorie"].strip().casefold() == key:
            conn.execute("DELETE FROM budgets WHERE id = ?", (row["id"],))
    if amount_cents:
        conn.execute("INSERT INTO budgets (user_id, kategorie, betrag_cent) VALUES (?, ?, ?)",
                     (uid, category.strip(), amount_cents))
    conn.commit()


# --- User accounts ----------------------------------------------------------------

def get_user(conn, uid):
    return conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def all_users(conn):
    return conn.execute("SELECT * FROM users ORDER BY id").fetchall()


def get_user_by_name(conn, username):
    return conn.execute("SELECT * FROM users WHERE benutzername = ?", (username,)).fetchone()


def set_user(conn, username, password_hash, is_demo=False) -> int:
    """Creates an account or sets password and demo flag of an existing one; returns the id."""
    conn.execute(
        "INSERT INTO users (benutzername, passwort_hash, ist_demo) VALUES (?, ?, ?)"
        " ON CONFLICT (benutzername) DO UPDATE SET passwort_hash = excluded.passwort_hash,"
        " ist_demo = excluded.ist_demo",
        (username, password_hash, int(is_demo)),
    )
    conn.commit()
    return get_user_by_name(conn, username)["id"]


def set_password(conn, uid, password_hash):
    conn.execute("UPDATE users SET passwort_hash = ? WHERE id = ?", (password_hash, uid))
    conn.commit()


def count_failures_since(conn, username, since: float) -> int:
    return conn.execute("SELECT count(*) FROM login_fehlversuche WHERE benutzername = ? AND zeit > ?",
                        (username, since)).fetchone()[0]


def add_failure(conn, username, timestamp: float):
    conn.execute("INSERT INTO login_fehlversuche (zeit, benutzername) VALUES (?, ?)",
                 (timestamp, username))
    conn.commit()


def clear_failures(conn, username=None):
    """Lifts the login lock for one username, or for all if none is given."""
    if username is None:
        conn.execute("DELETE FROM login_fehlversuche")
    else:
        conn.execute("DELETE FROM login_fehlversuche WHERE benutzername = ?", (username,))
    conn.commit()


def delete_user_data(conn, uid):
    """Deletes all transactions and series of a user; the account itself remains."""
    conn.execute("DELETE FROM recurring_overrides WHERE recurring_id IN"
                 " (SELECT id FROM recurring WHERE user_id = ?)", (uid,))
    conn.execute("DELETE FROM recurring WHERE user_id = ?", (uid,))
    conn.execute("DELETE FROM unterbuchungen WHERE user_id = ?", (uid,))
    conn.execute("DELETE FROM budgets WHERE user_id = ?", (uid,))
    conn.execute("DELETE FROM verlauf WHERE user_id = ?", (uid,))
    conn.execute("DELETE FROM transactions WHERE user_id = ?", (uid,))
    conn.commit()
