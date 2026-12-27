"""Change history and undoing changes of single bookings."""

import db
import finance as fin


def _new(client, description="Tanken", date="2026-12-20", amount="64,20", **extra):
    data = {"typ": "ausgabe", "datum": date, "beschreibung": description,
            "kategorie": "Auto", "betrag": amount}
    data.update(extra)
    client.post("/buchung", data=data)
    with db.connect() as conn:
        return conn.execute("SELECT id FROM transactions ORDER BY id DESC").fetchone()["id"]


def _history():
    with db.connect() as conn:
        return db.history(conn, 1)


def _edit(client, tid, **extra):
    data = {"typ": "ausgabe", "datum": "2026-12-20", "beschreibung": "Tanken",
            "kategorie": "Auto", "betrag": "64,20"}
    data.update(extra)
    return client.post(f"/buchung/{tid}", data=data)


def test_create_change_move_delete_are_logged(client):
    tid = _new(client)
    _edit(client, tid, betrag="70")
    client.post("/verschieben", data={"art": "buchung", "id": tid, "datum": "2026-12-22"})
    client.post(f"/buchung/{tid}/loeschen")
    assert [(e["art"], e["aktion"]) for e in reversed(_history())] == [
        ("buchung", "neu"), ("buchung", "aendern"), ("buchung", "verschieben"), ("buchung", "loeschen")]
    page = client.get("/verlauf").get_data(as_text=True)
    assert "Angelegt" in page and "Gelöscht" in page and "Verschoben" in page
    assert "64,20 €" in page and "70,00 €" in page          # old and new amount of the change


def test_page_filter(client):
    tid = _new(client)
    client.post(f"/buchung/{tid}/loeschen")
    only_deleted = client.get("/verlauf?art=loeschen").get_data(as_text=True)
    assert 'verlauf-tag loeschen' in only_deleted and 'verlauf-tag neu' not in only_deleted


def test_everything_else_is_logged_too(client):
    client.post("/buchung", data={"typ": "ausgabe", "wiederkehrend": "1", "beschreibung": "Miete",
                                  "kategorie": "Wohnen", "betrag": "900", "intervall_monate": "1",
                                  "start_datum": "2026-01-03"})
    with db.connect() as conn:
        rid = conn.execute("SELECT id FROM recurring").fetchone()["id"]
    client.post(f"/serie/{rid}/2", data={"umfang": "einzeln", "typ": "ausgabe", "datum": "2026-03-04",
                                         "beschreibung": "Miete", "kategorie": "Wohnen", "betrag": "910"})
    client.post(f"/serie/{rid}/3", data={"umfang": "einzeln", "aktion": "loeschen"})
    client.post("/budget", data={"kategorie": "Wohnen", "betrag": "1000"})
    client.post("/kategorie/entfernen", data={"kategorie": "Wohnen"})
    kinds = {(e["art"], e["aktion"]) for e in _history()}
    assert {("serie", "neu"), ("termin", "aendern"), ("termin", "loeschen"),
            ("budget", "neu"), ("kategorie", "loeschen")} <= kinds
    assert client.get("/verlauf").status_code == 200


def test_sub_bookings_are_logged(client):
    tid = _new(client, amount="61,73")
    client.post(f"/unterbuchung/buchung/{tid}", data={"beschreibung": "Glas", "kategorie": "Glas",
                                                       "betrag": "6,40", "weiter": f"/buchung/{tid}/ansicht"})
    assert ("unterbuchung", "neu") in {(e["art"], e["aktion"]) for e in _history()}


def test_undo_delete_brings_booking_and_sub_bookings_back(client):
    tid = _new(client, amount="61,73")
    client.post(f"/unterbuchung/buchung/{tid}", data={"beschreibung": "Glas", "kategorie": "Glas",
                                                       "betrag": "6,40", "weiter": f"/buchung/{tid}/ansicht"})
    client.post(f"/buchung/{tid}/loeschen")
    entry = next(e for e in _history() if e["aktion"] == "loeschen")
    assert "Wiederherstellen" in client.get("/verlauf").get_data(as_text=True)
    assert client.post(f"/verlauf/{entry['id']}/zurueck").status_code == 302
    with db.connect() as conn:
        rows = db.all_transactions(conn, 1)
        assert [r["beschreibung"] for r in rows] == ["Tanken"] and rows[0]["betrag_cent"] == 6173
        assert [s["beschreibung"] for s in db.subs_of(conn, 1, "buchung", rows[0]["id"])] == ["Glas"]
    # cannot be done twice
    client.post(f"/verlauf/{entry['id']}/zurueck")
    with db.connect() as conn:
        assert len(db.all_transactions(conn, 1)) == 1
    assert "Bereits zurückgenommen" in client.get("/verlauf").get_data(as_text=True)


def test_undo_change_and_move_and_create(client):
    tid = _new(client)
    _edit(client, tid, betrag="70")
    change = next(e for e in _history() if e["aktion"] == "aendern")
    client.post(f"/verlauf/{change['id']}/zurueck")
    with db.connect() as conn:
        assert db.get_transaction(conn, 1, tid)["betrag_cent"] == 6420
    client.post("/verschieben", data={"art": "buchung", "id": tid, "datum": "2026-12-24"})
    move = next(e for e in _history() if e["aktion"] == "verschieben")
    client.post(f"/verlauf/{move['id']}/zurueck")
    with db.connect() as conn:
        assert db.get_transaction(conn, 1, tid)["datum"] == "2026-12-20"
    # both changes were undone: the booking looks like right after creation again, so creation can be undone
    created = next(e for e in _history() if e["aktion"] == "neu")
    with db.connect() as conn:
        assert db.can_restore(conn, 1, db.get_history_entry(conn, 1, created["id"]))


def test_newer_change_blocks_older_undo(client):
    tid = _new(client)
    _edit(client, tid, betrag="70")
    first = next(e for e in _history() if e["aktion"] == "aendern")
    _edit(client, tid, betrag="80")
    client.post(f"/verlauf/{first['id']}/zurueck")
    with db.connect() as conn:
        assert db.get_transaction(conn, 1, tid)["betrag_cent"] == 8000     # untouched


def test_undo_of_creation_deletes_booking(client):
    tid = _new(client)
    created = next(e for e in _history() if e["aktion"] == "neu")
    client.post(f"/verlauf/{created['id']}/zurueck")
    with db.connect() as conn:
        assert db.get_transaction(conn, 1, tid) is None


def test_undo_in_the_past_asks_for_confirmation(client, monkeypatch):
    import main
    from datetime import date
    monkeypatch.setattr(main, "_today", lambda: date(2026, 12, 27))
    tid = _new(client, date="2026-12-01")
    client.application.config["ASK_BALANCE"] = True
    created = next(e for e in _history() if e["aktion"] == "neu")
    page = client.post(f"/verlauf/{created['id']}/zurueck").get_data(as_text=True)
    assert "verändert den aktuellen Kontostand" in page
    with db.connect() as conn:
        assert db.get_transaction(conn, 1, tid) is not None


def test_history_is_per_user_and_changes_text():
    assert fin.changes({"betrag_cent": 100, "typ": "ausgabe"}, {"betrag_cent": 250, "typ": "ausgabe"}) == \
        [("Betrag", "1,00 €", "2,50 €")]
    assert fin.changes({"end_datum": None}, {"end_datum": "2026-12-31"}) == [("Enddatum", "–", "31.12.2026")]
