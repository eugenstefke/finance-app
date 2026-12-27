"""Sub-bookings: parts of a booking or series with their own category."""

import db
import finance as fin


def _booking(client, **extra):
    data = {"typ": "ausgabe", "datum": "2026-10-01", "beschreibung": "Generali",
            "kategorie": "Versicherung", "betrag": "61,73"}
    data.update(extra)
    client.post("/buchung", data=data)
    with db.connect() as conn:
        return conn.execute("SELECT id FROM transactions ORDER BY id DESC").fetchone()["id"]


def _sub(client, tid, name, category, amount, art="buchung", **extra):
    return client.post(f"/unterbuchung/{art}/{tid}", data={
        "beschreibung": name, "kategorie": category, "betrag": amount,
        "weiter": f"/buchung/{tid}/ansicht", **extra})


def test_add_show_and_rest(client):
    tid = _booking(client)
    assert _sub(client, tid, "Privathaftpflicht", "Haftpflichtversicherung", "9,85").status_code == 302
    _sub(client, tid, "Glas", "Glasversicherung", "6,40")
    page = client.get(f"/buchung/{tid}/ansicht").get_data(as_text=True)
    assert "Setzt sich zusammen aus" in page
    assert "Privathaftpflicht" in page and "Haftpflichtversicherung" in page
    assert "45,48 €" in page      # rest 61,73 - 9,85 - 6,40


def test_sum_may_not_exceed_main_amount(client):
    tid = _booking(client)
    _sub(client, tid, "A", "X", "60")
    _sub(client, tid, "B", "Y", "2")      # 62 > 61,73
    with db.connect() as conn:
        assert [s["beschreibung"] for s in db.subs_of(conn, 1, "buchung", tid)] == ["A"]


def test_limit_25(client):
    tid = _booking(client, betrag="100")
    for i in range(27):
        _sub(client, tid, f"T{i}", "X", "1")
    with db.connect() as conn:
        assert len(db.subs_of(conn, 1, "buchung", tid)) == 25


def test_edit_and_delete(client):
    tid = _booking(client)
    _sub(client, tid, "Alt", "K", "5")
    with db.connect() as conn:
        sid = db.subs_of(conn, 1, "buchung", tid)[0]["id"]
    _sub(client, tid, "Neu", "K2", "7", unter=sid)
    with db.connect() as conn:
        row = db.get_sub(conn, 1, sid)
        assert (row["beschreibung"], row["kategorie"], row["betrag_cent"]) == ("Neu", "K2", 700)
    client.post(f"/unterbuchung/{sid}/loeschen", data={"weiter": f"/buchung/{tid}/ansicht"})
    with db.connect() as conn:
        assert db.subs_of(conn, 1, "buchung", tid) == []


def test_month_and_year_evaluation_split_categories(client):
    tid = _booking(client)
    _sub(client, tid, "Privathaftpflicht", "Haftpflichtversicherung", "9,85")
    for url in ("/kategorien/2026-10", "/kategorien/jahr/2026"):
        page = client.get(url).get_data(as_text=True)
        assert "Haftpflichtversicherung" in page and "9,85 €" in page
        assert "51,88 €" in page      # rest stays in "Versicherung"


def test_series_subs_apply_to_every_month_and_year_total(client):
    client.post("/wiederkehrend", data={
        "typ": "ausgabe", "beschreibung": "Generali", "kategorie": "Versicherung", "betrag": "61,73",
        "intervall_monate": "1", "start_datum": "2026-01-01", "end_datum": ""})
    with db.connect() as conn:
        rid = conn.execute("SELECT id FROM recurring").fetchone()["id"]
    client.post(f"/unterbuchung/serie/{rid}", data={
        "beschreibung": "Privathaftpflicht", "kategorie": "Haftpflichtversicherung", "betrag": "9,85",
        "weiter": f"/serie/{rid}/0/ansicht"})
    year = client.get("/kategorien/jahr/2026").get_data(as_text=True)
    assert "118,20 €" in year          # 12 x 9,85
    assert "622,56 €" in year          # 12 x 51,88
    page = client.get(f"/serie/{rid}/0/ansicht").get_data(as_text=True)
    assert "Privathaftpflicht" in page


def test_split_copies_subs_and_delete_removes_them(client):
    client.post("/wiederkehrend", data={
        "typ": "ausgabe", "beschreibung": "G", "kategorie": "V", "betrag": "50",
        "intervall_monate": "1", "start_datum": "2026-01-01", "end_datum": ""})
    with db.connect() as conn:
        rid = conn.execute("SELECT id FROM recurring").fetchone()["id"]
    client.post(f"/unterbuchung/serie/{rid}", data={"beschreibung": "T", "kategorie": "K", "betrag": "5",
                                                     "weiter": "/"})
    with db.connect() as conn:
        new_id = db._split(conn, db.get_recurring(conn, 1, rid), 3)
        assert len(db.subs_of(conn, 1, "serie", new_id)) == 1
        db.delete_recurring(conn, rid)
        assert db.subs_of(conn, 1, "serie", rid) == []


def test_with_subs_ignores_subs_larger_than_entry():
    entry = {"id": 1, "is_recurring": False, "betrag_cent": 500, "beschreibung": "X", "kategorie": "A",
             "typ": "ausgabe", "datum": "2026-01-01", "notiz": ""}
    subs = {("buchung", 1): [{"beschreibung": "t", "kategorie": "B", "betrag_cent": 600}]}
    assert fin.with_subs([entry], subs) == [entry]


def test_other_users_booking_is_not_reachable(client):
    assert _sub(client, 999, "A", "B", "1").status_code == 404
    assert client.post("/unterbuchung/1/loeschen", data={}).status_code == 404


def test_note_is_saved_shown_and_edited(client):
    tid = _booking(client)
    _sub(client, tid, "Glas", "Glasversicherung", "6,40", notiz="Vertrag 4711")
    assert "Vertrag 4711" in client.get(f"/buchung/{tid}/ansicht").get_data(as_text=True)
    with db.connect() as conn:
        sid = db.subs_of(conn, 1, "buchung", tid)[0]["id"]
    _sub(client, tid, "Glas", "Glasversicherung", "6,40", unter=sid, notiz="Neue Notiz")
    page = client.get(f"/buchung/{tid}/ansicht?unter={sid}").get_data(as_text=True)
    assert "Neue Notiz" in page and "Vertrag 4711" not in page
