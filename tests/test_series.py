"""Change/delete single occurrences of a series: only this one, before, from, all."""

import pytest

import db
import finance as fin


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "series.db"
    db.init_db(path)
    c = db.connect(path)
    yield c
    c.close()


def add_rent(conn, end="2027-06-30", start="2027-01-01", amount=100000, interval=1):
    """Expense 1,000 €, monthly 01.01.–30.06.2027 (6 occurrences, numbers 0–5)."""
    db.add_recurring(conn, 1, "Miete", "", "", amount, fin.EXPENSE, interval, start, end)
    return conn.execute("SELECT max(id) FROM recurring").fetchone()[0]


def occurrences(conn, first="2026-12", last="2027-08"):
    """{datum: (beschreibung, betrag)} of all series occurrences in the period, via month_summary."""
    series, overrides = db.all_recurring(conn, 1), db.all_overrides(conn, 1)
    result = {}
    month = first
    while month <= last:
        for e in fin.month_summary([], series, month, overrides)["entries"]:
            result[e["datum"]] = (e["beschreibung"], e["betrag_cent"])
        month = fin.shift_month(month, 1)
    return result


def balance_after(conn, month="2027-08"):
    return fin.month_summary([], db.all_recurring(conn, 1), month, db.all_overrides(conn, 1))["carry_over"]


def change(conn, rid, number, scope, iso_date, description="Miete neu", amount=120000):
    db.edit_occurrence(conn, rid, number, scope, iso_date, description, "", "", amount, fin.EXPENSE)


OLD = ("Miete", 100000)
NEW = ("Miete neu", 120000)


def test_only_this_occurrence(conn):
    rid = add_rent(conn)
    change(conn, rid, 2, "einzeln", "2027-03-01")
    o = occurrences(conn)
    assert o["2027-03-01"] == NEW
    assert [o[f"2027-0{m}-01"] for m in (1, 2, 4, 5, 6)] == [OLD] * 5
    assert balance_after(conn) == -(5 * 100000 + 120000)


def test_only_this_occurrence_moved_to_another_month(conn):
    rid = add_rent(conn)
    change(conn, rid, 2, "einzeln", "2027-04-15", amount=100000)  # March occurrence moved to 15.04.
    o = occurrences(conn)
    assert "2027-03-01" not in o
    assert o["2027-04-15"] == ("Miete neu", 100000)
    assert o["2027-04-01"] == OLD
    # Carry-over at the end of March: only Jan + Feb
    assert fin.month_summary([], db.all_recurring(conn, 1), "2027-04", db.all_overrides(conn, 1))["carry_over"] == -200000


def test_this_and_all_following(conn):
    rid = add_rent(conn)
    change(conn, rid, 3, "ab", "2027-04-01")
    o = occurrences(conn)
    assert [o[f"2027-0{m}-01"] for m in range(1, 7)] == [OLD] * 3 + [NEW] * 3
    assert len(o) == 6
    assert balance_after(conn) == -(3 * 100000 + 3 * 120000)


def test_this_and_all_previous(conn):
    rid = add_rent(conn)
    change(conn, rid, 3, "vorher", "2027-04-01")
    o = occurrences(conn)
    assert [o[f"2027-0{m}-01"] for m in range(1, 7)] == [NEW] * 4 + [OLD] * 2
    assert len(o) == 6


def test_all_occurrences(conn):
    rid = add_rent(conn)
    change(conn, rid, 3, "alle", "2027-04-01")
    o = occurrences(conn)
    assert [o[f"2027-0{m}-01"] for m in range(1, 7)] == [NEW] * 6
    assert len(db.all_recurring(conn, 1)) == 1


def test_following_with_new_day_moves_all_following(conn):
    rid = add_rent(conn)
    change(conn, rid, 3, "ab", "2027-04-15")
    o = occurrences(conn)
    assert sorted(o) == ["2027-01-01", "2027-02-01", "2027-03-01",
                         "2027-04-15", "2027-05-15", "2027-06-15"]


def test_previous_with_new_day_keeps_last_occurrence(conn):
    # The end date of the front part must move along, otherwise occurrence 3 would be lost
    rid = add_rent(conn)
    change(conn, rid, 3, "vorher", "2027-04-20")
    o = occurrences(conn)
    assert sorted(o) == ["2027-01-20", "2027-02-20", "2027-03-20",
                         "2027-04-20", "2027-05-01", "2027-06-01"]


def test_following_without_end_date(conn):
    rid = add_rent(conn, end=None)
    change(conn, rid, 2, "ab", "2027-03-01")
    o = occurrences(conn, last="2028-01")
    assert o["2027-02-01"] == OLD and o["2027-03-01"] == NEW and o["2028-01-01"] == NEW


def test_quarterly_following(conn):
    rid = add_rent(conn, start="2027-01-31", end=None, interval=3)
    change(conn, rid, 1, "ab", "2027-04-30")
    o = occurrences(conn, last="2027-12")
    assert o == {"2027-01-31": OLD, "2027-04-30": NEW, "2027-07-31": NEW, "2027-10-31": NEW}


def test_day_31_kept_after_split(conn):
    rid = add_rent(conn, start="2027-01-31", end=None)
    change(conn, rid, 1, "ab", "2027-02-28")  # February occurrence (28th) without date change
    o = occurrences(conn, last="2027-04")
    assert o == {"2027-01-31": OLD, "2027-02-28": NEW, "2027-03-31": NEW, "2027-04-30": NEW}


def test_day_deliberately_changed(conn):
    rid = add_rent(conn, start="2027-01-31", end=None)
    change(conn, rid, 1, "ab", "2027-02-27")
    o = occurrences(conn, last="2027-04")
    assert o == {"2027-01-31": OLD, "2027-02-27": NEW, "2027-03-27": NEW, "2027-04-27": NEW}


def test_single_changes_overwritten_by_following_deletions_kept(conn):
    rid = add_rent(conn)
    change(conn, rid, 4, "einzeln", "2027-05-01", description="Sonder", amount=1)
    db.delete_occurrence(conn, rid, 5, "einzeln")
    change(conn, rid, 3, "ab", "2027-04-01")
    o = occurrences(conn)
    assert o["2027-05-01"] == NEW
    assert "2027-06-01" not in o


def test_single_change_before_split_kept(conn):
    rid = add_rent(conn)
    change(conn, rid, 1, "einzeln", "2027-02-01", description="Feb", amount=5)
    change(conn, rid, 3, "ab", "2027-04-01")
    assert occurrences(conn)["2027-02-01"] == ("Feb", 5)


@pytest.mark.parametrize("scope, remaining", [
    ("einzeln", ["2027-01-01", "2027-02-01", "2027-04-01", "2027-05-01", "2027-06-01"]),
    ("vorher", ["2027-04-01", "2027-05-01", "2027-06-01"]),
    ("ab", ["2027-01-01", "2027-02-01"]),
    ("alle", []),
])
def test_delete(conn, scope, remaining):
    rid = add_rent(conn)
    db.delete_occurrence(conn, rid, 2, scope)
    assert sorted(occurrences(conn)) == remaining
    assert balance_after(conn) == -len(remaining) * 100000


def test_delete_edge_cases(conn):
    rid = add_rent(conn)
    db.delete_occurrence(conn, rid, 0, "ab")          # from the first = everything
    assert occurrences(conn) == {}
    rid = add_rent(conn)
    db.delete_occurrence(conn, rid, 5, "vorher")      # up to the last = everything
    assert occurrences(conn) == {}
    assert db.all_overrides(conn, 1) == []


def test_override_ignored_after_ending(conn):
    rid = add_rent(conn)
    change(conn, rid, 5, "einzeln", "2027-06-01")
    db.set_recurring_end(conn, rid, "2027-03-31")
    assert sorted(occurrences(conn)) == ["2027-01-01", "2027-02-01", "2027-03-01"]


def test_carry_over_consistent_with_overrides(conn):
    rid = add_rent(conn, end=None)
    change(conn, rid, 2, "einzeln", "2027-05-10", amount=7)
    db.delete_occurrence(conn, rid, 4, "einzeln")
    change(conn, rid, 6, "ab", "2027-07-15", amount=3)
    series, overrides = db.all_recurring(conn, 1), db.all_overrides(conn, 1)
    month = "2026-11"
    for _ in range(14):
        next_month = fin.shift_month(month, 1)
        a = fin.month_summary([], series, month, overrides)
        b = fin.month_summary([], series, next_month, overrides)
        assert b["carry_over"] == a["available"], next_month
        month = next_month


def test_migration_day_column(tmp_path):
    path = tmp_path / "without_day.db"
    with db.connect(path) as c:
        c.executescript("""
            CREATE TABLE recurring (id INTEGER PRIMARY KEY AUTOINCREMENT, beschreibung TEXT NOT NULL,
                kategorie TEXT NOT NULL DEFAULT '', betrag_cent INTEGER NOT NULL, typ TEXT NOT NULL,
                intervall_monate INTEGER NOT NULL DEFAULT 1, start_datum TEXT NOT NULL, end_datum TEXT);
            INSERT INTO recurring (beschreibung, betrag_cent, typ, start_datum)
                VALUES ('Miete', 100, 'ausgabe', '2027-01-15');
        """)
    db.init_db(path)
    with db.connect(path) as c:
        assert db.get_recurring(c, 1, 1)["tag"] == 15
        assert db.all_overrides(c, 1) == []


# --- Editing a whole series (page "Wiederkehrend") ------------------------------------

def _series_form(**changes):
    form = {"typ": "ausgabe", "beschreibung": "Fitness", "kategorie": "Sport", "notiz": "", "betrag": "30",
            "intervall_monate": "1", "start_datum": "2026-01-10", "end_datum": ""}
    form.update(changes)
    return form


def _make_series(client, **changes):
    client.post("/wiederkehrend", data=_series_form(**changes))


def test_edit_series_page_is_prefilled(client):
    _make_series(client, notiz="Studio", end_datum="2026-06-10")
    page = client.get("/wiederkehrend/1/bearbeiten").get_data(as_text=True)
    assert 'value="Fitness"' in page and 'value="Sport"' in page and 'value="Studio"' in page
    assert 'value="30,00"' in page and 'value="2026-01-10"' in page and 'value="2026-06-10"' in page
    assert "Enddatum entfernen" in page
    assert client.get("/wiederkehrend/99/bearbeiten").status_code == 404


def test_series_unlimited_to_limited_and_back(client):
    _make_series(client)
    with db.connect() as conn:
        assert db.get_recurring(conn, 1, 1)["end_datum"] is None

    r = client.post("/wiederkehrend/1/bearbeiten", data=_series_form(end_datum="2026-04-10"), follow_redirects=True)
    assert "„Fitness“ aktualisiert." in r.get_data(as_text=True)
    with db.connect() as conn:
        assert db.get_recurring(conn, 1, 1)["end_datum"] == "2026-04-10"
    assert "Fitness" not in client.get("/monat/2026-05").get_data(as_text=True)   # series ends in April

    # End one month too early -> move it back, or remove it altogether
    client.post("/wiederkehrend/1/bearbeiten", data=_series_form(end_datum="2026-05-10"))
    assert "Fitness" in client.get("/monat/2026-05").get_data(as_text=True)
    client.post("/wiederkehrend/1/bearbeiten", data=_series_form(end_datum=""))
    with db.connect() as conn:
        assert db.get_recurring(conn, 1, 1)["end_datum"] is None
    assert "Fitness" in client.get("/monat/2026-11").get_data(as_text=True)


def test_series_changing_fields_updates_everything(client):
    _make_series(client)
    client.post("/wiederkehrend/1/bearbeiten", data=_series_form(
        typ="einnahme", beschreibung="Zuschuss", kategorie="Arbeit", notiz="neu", betrag="45,50",
        intervall_monate="3", start_datum="2026-02-20"))
    with db.connect() as conn:
        s = db.get_recurring(conn, 1, 1)
        assert (s["typ"], s["beschreibung"], s["kategorie"], s["notiz"], s["betrag_cent"]) == \
            ("einnahme", "Zuschuss", "Arbeit", "neu", 4550)
        assert (s["intervall_monate"], s["start_datum"], s["tag"]) == (3, "2026-02-20", 20)
    assert "Zuschuss" in client.get("/monat/2026-05").get_data(as_text=True)   # Feb, May, Aug, Nov
    assert "Zuschuss" not in client.get("/monat/2026-04").get_data(as_text=True)


def _series_with_overrides(client):
    """Series Jan-Dec; occurrence 1 (Feb) changed to 99, occurrence 2 (Mar) deleted."""
    _make_series(client, end_datum="2026-12-10")
    client.post("/serie/1/1", data={"typ": "ausgabe", "datum": "2026-02-10", "beschreibung": "Fitness",
                                    "kategorie": "Sport", "notiz": "", "betrag": "99", "umfang": "einzeln"})
    client.post("/serie/1/2", data={"aktion": "loeschen", "umfang": "einzeln"})
    with db.connect() as conn:
        assert len(db.all_overrides(conn, 1)) == 2


def test_series_end_date_only_keeps_individual_changes(client):
    _series_with_overrides(client)
    r = client.post("/wiederkehrend/1/bearbeiten", data=_series_form(end_datum="2026-11-10"), follow_redirects=True)
    assert "zurückgesetzt" not in r.get_data(as_text=True)
    with db.connect() as conn:
        assert len(db.all_overrides(conn, 1)) == 2
    assert "99,00 €" in client.get("/monat/2026-02").get_data(as_text=True)


def test_series_changed_values_reset_changed_but_keep_deleted(client):
    _series_with_overrides(client)
    r = client.post("/wiederkehrend/1/bearbeiten", data=_series_form(betrag="40", end_datum="2026-12-10"),
                    follow_redirects=True)
    assert "1 einzeln geänderte oder gelöschte Termine wurden dabei zurückgesetzt" in r.get_data(as_text=True)
    with db.connect() as conn:
        left = db.all_overrides(conn, 1)
        assert [(o["nummer"], o["geloescht"]) for o in left] == [(2, 1)]   # only the deleted one remains
    assert "40,00 €" in client.get("/monat/2026-02").get_data(as_text=True)
    assert "Fitness" not in client.get("/monat/2026-03").get_data(as_text=True)


def test_series_changed_rhythm_resets_all_individual_changes(client):
    _series_with_overrides(client)
    r = client.post("/wiederkehrend/1/bearbeiten", data=_series_form(intervall_monate="3", end_datum="2026-12-10"),
                    follow_redirects=True)
    assert "2 einzeln geänderte oder gelöschte Termine wurden dabei zurückgesetzt" in r.get_data(as_text=True)
    with db.connect() as conn:
        assert db.all_overrides(conn, 1) == []


def test_series_edit_invalid_input_changes_nothing(client):
    _make_series(client)
    r = client.post("/wiederkehrend/1/bearbeiten", data=_series_form(end_datum="2025-12-31"), follow_redirects=True)
    assert "Das Enddatum darf nicht vor dem Startdatum liegen." in r.get_data(as_text=True)
    r = client.post("/wiederkehrend/1/bearbeiten", data=_series_form(betrag="abc"), follow_redirects=True)
    assert r.status_code == 200
    with db.connect() as conn:
        s = db.get_recurring(conn, 1, 1)
        assert (s["end_datum"], s["betrag_cent"]) == (None, 3000)


def test_series_edit_returns_to_the_matching_list(client):
    _make_series(client)
    r = client.post("/wiederkehrend/1/bearbeiten", data=_series_form(end_datum="2026-06-10", zeitraum="unbegrenzt"))
    assert r.headers["Location"].endswith("/wiederkehrend/begrenzt")   # now it belongs to the limited list
    page = client.get("/wiederkehrend/begrenzt").get_data(as_text=True)
    assert "/wiederkehrend/1/zahlungen?zeitraum=begrenzt" in page
    assert "/wiederkehrend/1/zahlungen?zeitraum=begrenzt" in page and "beenden" not in page   # no end/delete in the overview
    assert "/wiederkehrend/1/bearbeiten?zeitraum=begrenzt" in client.get("/wiederkehrend/1/zahlungen?zeitraum=begrenzt").get_data(as_text=True)
    r = client.post("/wiederkehrend/1/bearbeiten", data=_series_form(zeitraum="begrenzt"))
    assert r.headers["Location"].endswith("/wiederkehrend/unbegrenzt")


def test_series_payments_rows_have_edit_delete_end(client):
    _make_series(client)
    page = client.get("/wiederkehrend/1/zahlungen").get_data(as_text=True)
    assert 'action="/serie/1/0"' in page and 'action="/wiederkehrend/1/beenden"' in page
    assert 'action="/wiederkehrend/1/loeschen"' in page            # whole series
