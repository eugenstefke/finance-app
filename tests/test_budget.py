"""Monthly budgets per category."""

import db
import finance as fin


def _spend(client, category, amount, date="2026-10-05", description="Etwas"):
    client.post("/buchung", data={"typ": "ausgabe", "datum": date, "beschreibung": description,
                                  "kategorie": category, "betrag": amount})


def _set(client, category, amount):
    return client.post("/budget", data={"kategorie": category, "betrag": amount})


def test_set_show_and_states(client):
    _spend(client, "Lebensmittel", "312")
    _spend(client, "Auto", "271")
    _spend(client, "Freizeit", "50")
    _set(client, "Lebensmittel", "400")   # 78 %  -> ok
    _set(client, "Auto", "250")           # 108 % -> over
    _set(client, "Freizeit", "60")        # 83 %  -> warn
    page = client.get("/budget/2026-10").get_data(as_text=True)
    assert "312,00 € von 400,00 €" in page
    assert "Über Budget um 21,00 €" in page
    assert 'budget-balken over' in page and 'budget-balken warn' in page and 'budget-balken ok' in page
    assert "Noch 88,00 € übrig" in page


def test_spending_without_budget_is_listed_and_empty_amount_removes(client):
    _spend(client, "Freizeit", "50")
    page = client.get("/budget/2026-10").get_data(as_text=True)
    assert "Ausgaben ohne Budget" in page and "Freizeit" in page
    _set(client, "Freizeit", "60")
    assert "Ausgaben ohne Budget" not in client.get("/budget/2026-10").get_data(as_text=True)
    _set(client, "Freizeit", "")
    with db.connect() as conn:
        assert db.all_budgets(conn, 1) == []


def test_category_spelling_and_sub_bookings_count(client):
    _spend(client, "auto", "100")
    _set(client, "AUTO", "200")
    with db.connect() as conn:
        assert len(db.all_budgets(conn, 1)) == 1
        tid = conn.execute("SELECT id FROM transactions").fetchone()["id"]
    client.post(f"/unterbuchung/buchung/{tid}", data={"beschreibung": "Teil", "kategorie": "Werkstatt",
                                                       "betrag": "30", "weiter": f"/buchung/{tid}/ansicht"})
    _set(client, "Werkstatt", "20")
    page = client.get("/budget/2026-10").get_data(as_text=True)
    assert "70,00 € von 200,00 €" in page          # rest stays in "auto"
    assert "30,00 € von 20,00 €" in page           # sub-booking in its own category


def test_invalid_amount_changes_nothing(client):
    r = _set(client, "Auto", "abc")
    assert r.status_code == 302
    with db.connect() as conn:
        assert db.all_budgets(conn, 1) == []


def test_budgets_are_per_user_and_removed_with_category(client):
    import auth
    with db.connect() as conn:
        other = db.set_user(conn, "zweiter", auth.hash_password("passwort-12345"))
        db.set_budget(conn, other, "Auto", 10000)
    _set(client, "Auto", "50")
    with db.connect() as conn:
        assert [b["betrag_cent"] for b in db.all_budgets(conn, 1)] == [5000]
        assert [b["betrag_cent"] for b in db.all_budgets(conn, other)] == [10000]
    client.post("/kategorie/entfernen", data={"kategorie": "Auto"})
    with db.connect() as conn:
        assert db.all_budgets(conn, 1) == []
        assert len(db.all_budgets(conn, other)) == 1


def test_budget_rows_logic():
    cats = [{"kategorie": "Auto", "betrag_cent": 100}, {"kategorie": "Sonstiges", "betrag_cent": 50}]
    rows, without = fin.budget_rows(cats, [{"kategorie": "auto", "betrag_cent": 100}])
    assert rows[0]["state"] == "warn" and rows[0]["percent"] == 100 and rows[0]["rest"] == 0
    assert without == [{"kategorie": "Sonstiges", "spent": 50}]


def test_page_offers_change_and_delete_for_every_budget(client):
    _set(client, "Auto", "250")
    page = client.get("/budget").get_data(as_text=True)
    assert "Ändern" in page and "Löschen" in page and 'value="250,00"' in page
    _set(client, "Auto", "300")        # change
    with db.connect() as conn:
        assert [b["betrag_cent"] for b in db.all_budgets(conn, 1)] == [30000]
    _set(client, "Auto", "")           # delete (what the Löschen button sends)
    with db.connect() as conn:
        assert db.all_budgets(conn, 1) == []
