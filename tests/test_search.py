"""Search over bookings, series payments and sub-bookings."""

import db


def _booking(client, description, date="2026-10-01", amount="10", **extra):
    data = {"typ": "ausgabe", "datum": date, "beschreibung": description,
            "kategorie": "Auto", "betrag": amount}
    data.update(extra)
    client.post("/buchung", data=data)
    with db.connect() as conn:
        return conn.execute("SELECT id FROM transactions ORDER BY id DESC").fetchone()["id"]


def test_finds_and_marks_hits(client):
    _booking(client, "Tanken Aral", amount="64,20")
    _booking(client, "Wocheneinkauf")
    page = client.get("/suche?q=tank").get_data(as_text=True)
    assert "<mark>Tank</mark>en" in page
    assert "Wocheneinkauf" not in page
    assert "64,20 €" in page


def test_searches_notes_and_categories_ignoring_case(client):
    _booking(client, "Etwas", notiz="Urlaub Italien", kategorie="Reisen")
    assert "Etwas" in client.get("/suche?q=ITALIEN").get_data(as_text=True)
    assert "Etwas" in client.get("/suche?q=reisen").get_data(as_text=True)


def test_filters_type_and_year(client):
    _booking(client, "Alt", date="2025-05-02")
    _booking(client, "Neu", date="2026-05-02")
    _booking(client, "Lohn", date="2026-05-03", typ="einnahme")
    page = client.get("/suche?q=&jahr=2026&typ=ausgabe").get_data(as_text=True)
    assert "Neu" in page and "Alt" not in page and "Lohn" not in page


def test_sub_booking_hit_counts_only_its_amount(client):
    tid = _booking(client, "Generali", amount="61,73", kategorie="Versicherung")
    client.post(f"/unterbuchung/buchung/{tid}", data={
        "beschreibung": "Glas", "kategorie": "Glasversicherung", "betrag": "6,40",
        "weiter": f"/buchung/{tid}/ansicht"})
    page = client.get("/suche?q=glas").get_data(as_text=True)
    assert "Generali" in page and "Unterbuchung" in page
    assert "6,40 €" in page and "61,73" not in page


def test_series_occurrences_are_found(client):
    client.post("/buchung", data={"typ": "ausgabe", "wiederkehrend": "1", "beschreibung": "Miete",
                                  "kategorie": "Wohnen", "betrag": "900", "intervall_monate": "1",
                                  "start_datum": "2026-01-03"})
    page = client.get("/suche?q=miete").get_data(as_text=True)
    assert page.count("monatlich") >= 12


def test_without_search_nothing_is_listed(client):
    _booking(client, "Tanken")
    page = client.get("/suche").get_data(as_text=True)
    assert "Tanken" not in page and "Keine Treffer" not in page


def test_other_users_data_is_not_found(client):
    import auth
    _booking(client, "Geheim")
    with db.connect() as conn:
        uid = db.set_user(conn, "zweiter", auth.hash_password("passwort-12345"))
        db.add_transaction(conn, uid, "2026-10-02", "Geheim fremd", "", "", 100, "ausgabe")
    page = client.get("/suche?q=geheim").get_data(as_text=True)
    assert "fremd" not in page
