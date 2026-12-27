"""Walk through the web interface with a temporary database."""

import db


# Fixture `client` (logged in, without CSRF check) comes from conftest.py


def test_full_flow(client):
    client.post("/wiederkehrend", data={
        "typ": "einnahme", "beschreibung": "Gehalt", "betrag": "2.500,00",
        "intervall_monate": "1", "start_datum": "2026-10-01", "end_datum": "",
    })
    # Via "Neue Buchung" with the "Wiederkehrend" checkbox (the date field is then disabled)
    r = client.post("/buchung", data={
        "typ": "ausgabe", "beschreibung": "Miete", "betrag": "900", "wiederkehrend": "1",
        "intervall_monate": "1", "start_datum": "2026-10-03", "end_datum": "",
    }, follow_redirects=True)
    assert "„Miete“ monatlich ab 03.10.2026 eingetragen" in r.get_data(as_text=True)
    client.post("/buchung", data={
        "typ": "ausgabe", "datum": "2026-10-15", "beschreibung": "Einkauf", "betrag": "120,50",
    })

    october = client.get("/monat/2026-10").get_data(as_text=True)
    assert "Einkauf" in october and "Gehalt" in october
    assert "1.479,50 €" in october  # 2500 - 900 - 120,50
    # One heading per day, in date order
    days = ["Donnerstag, 1. Oktober", "Samstag, 3. Oktober", "Donnerstag, 15. Oktober"]
    positions = [october.index(day) for day in days]
    assert positions == sorted(positions)
    assert october.count('class="tageskopf tag-toggle"') == 3

    november = client.get("/monat/2026-11").get_data(as_text=True)
    assert "1.479,50 €" in november   # carry-over
    assert "3.079,50 €" in november   # available

    september = client.get("/monat/2026-09").get_data(as_text=True)
    assert "Keine Buchungen" in september

    # Edit and delete
    assert client.get("/buchung/1").status_code == 200
    client.post("/buchung/1", data={
        "typ": "ausgabe", "datum": "2026-10-15", "beschreibung": "Einkauf", "betrag": "20,50",
    })
    assert "1.579,50 €" in client.get("/monat/2026-10").get_data(as_text=True)
    client.post("/buchung/1/loeschen")
    assert "1.600,00 €" in client.get("/monat/2026-10").get_data(as_text=True)

    # End rent at the end of December -> no more rent in January
    client.post("/wiederkehrend/2/beenden", data={"end_datum": "2026-12-31"})
    january = client.get("/monat/2027-01").get_data(as_text=True)
    assert "Miete" not in january


def test_quarterly_with_period(client):
    r = client.post("/buchung", data={
        "typ": "ausgabe", "beschreibung": "Versicherung", "betrag": "150", "wiederkehrend": "1",
        "intervall_monate": "3", "start_datum": "2026-11-15", "end_datum": "2027-11-30",
    }, follow_redirects=True)
    text = r.get_data(as_text=True)
    assert "bis 30.11.2027: 5 Buchungen eingetragen" in text
    assert "November 2026" in text  # redirect to the start month

    for month, expected in [("2026-11", True), ("2026-12", False), ("2027-02", True),
                            ("2027-11", True), ("2028-02", False)]:
        page = client.get(f"/monat/{month}").get_data(as_text=True)
        assert ("Versicherung" in page) is expected, month

    assert "5 Buchungen" in client.get("/wiederkehrend/begrenzt").get_data(as_text=True)


def test_edit_occurrence_via_ui(client):
    client.post("/wiederkehrend", data={
        "typ": "ausgabe", "beschreibung": "Handy", "betrag": "20", "intervall_monate": "1",
        "start_datum": "2027-01-05", "end_datum": "2027-12-31",
    })
    january = client.get("/monat/2027-01").get_data(as_text=True)
    assert "/serie/1/0" in january

    page = client.get("/serie/1/3").get_data(as_text=True)   # April occurrence
    assert "Termin 4 von 12" in page
    assert 'value="2027-04-05"' in page
    for text in ("Nur dieser Termin", "Dieser und alle vorherigen Termine",
                 "Dieser und alle folgenden Termine", "Alle Termine der Serie"):
        assert text in page

    form = {"typ": "ausgabe", "datum": "2027-04-05", "beschreibung": "Handy neu",
            "kategorie": "", "betrag": "25", "aktion": "speichern"}
    # Without choosing a scope nothing is changed
    r = client.post("/serie/1/3", data=form, follow_redirects=True)
    assert "Bitte auswählen" in r.get_data(as_text=True)

    r = client.post("/serie/1/3", data={**form, "umfang": "ab"}, follow_redirects=True)
    assert "Geändert: dieser und alle folgenden Termine." in r.get_data(as_text=True)
    assert "Handy neu" in client.get("/monat/2027-12").get_data(as_text=True)
    assert "Handy neu" not in client.get("/monat/2027-03").get_data(as_text=True)

    # Delete a single occurrence
    r = client.post("/serie/1/1", data={**form, "aktion": "loeschen", "umfang": "einzeln"},
                    follow_redirects=True)
    assert "Gelöscht: nur dieser Termin." in r.get_data(as_text=True)
    assert "Handy" not in client.get("/monat/2027-02").get_data(as_text=True)
    assert client.get("/serie/1/1").status_code == 404
    assert client.get("/serie/1/99").status_code == 404


def test_drag_and_drop_move(client):
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-10-15",
                                  "beschreibung": "Einkauf", "betrag": "50"})
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Miete", "betrag": "900",
                                        "intervall_monate": "1", "start_datum": "2026-10-01",
                                        "end_datum": "2027-03-31"})
    october = client.get("/monat/2026-10").get_data(as_text=True)
    assert 'data-art="buchung" data-id="1"' in october
    assert 'data-art="serie" data-id="1" data-nummer="0"' in october
    assert 'data-zielmonat="2026-11"' in october

    # Single booking: only the date changes
    r = client.post("/verschieben", data={"art": "buchung", "id": "1", "datum": "2026-10-01"},
                    follow_redirects=True)
    assert "„Einkauf“ verschoben auf 01.10.2026." in r.get_data(as_text=True)
    with db.connect() as conn:
        t = db.get_transaction(conn, 1, 1)
    assert (t["datum"], t["beschreibung"], t["betrag_cent"], t["typ"]) == ("2026-10-01", "Einkauf", 5000, "ausgabe")

    # Series: only this occurrence moves, also into another month
    r = client.post("/verschieben", data={"art": "serie", "id": "1", "nummer": "1",
                                          "datum": "2026-12-03"}, follow_redirects=True)
    december = r.get_data(as_text=True)
    assert "„Miete“ verschoben auf 03.12.2026." in december
    assert "Donnerstag, 3. Dezember" in december and "Dienstag, 1. Dezember" in december
    assert "Miete" not in client.get("/monat/2026-11").get_data(as_text=True)
    # Moving an already moved occurrence again
    client.post("/verschieben", data={"art": "serie", "id": "1", "nummer": "1", "datum": "2026-11-20"})
    assert "Freitag, 20. November" in client.get("/monat/2026-11").get_data(as_text=True)

    assert client.post("/verschieben", data={"art": "serie", "id": "1", "nummer": "99",
                                             "datum": "2026-11-20"}).status_code == 404
    assert client.post("/verschieben", data={"art": "buchung", "id": "1", "datum": "kaputt"}).status_code == 400
    assert client.post("/verschieben", data={"art": "x", "id": "1", "datum": "2026-11-20"}).status_code == 400


def test_delete_recurring_from_booking_page(client):
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Abo", "betrag": "10",
                                        "intervall_monate": "1", "start_datum": "2026-10-05",
                                        "end_datum": "2027-03-31"})
    november = client.get("/monat/2026-11").get_data(as_text=True)
    # The month list only links to the booking; deleting starts on the booking page
    assert 'href="/serie/1/1/ansicht"' in november and "serie-loeschen" not in november
    page = client.get("/serie/1/1/ansicht").get_data(as_text=True)
    assert 'action="/serie/1/1"' in page and "Dieser und alle folgenden Termine" in page   # scope choice in the dialog

    # What the dialog sends: only action and scope
    r = client.post("/serie/1/1", data={"aktion": "loeschen", "umfang": "ab"}, follow_redirects=True)
    assert "Gelöscht: dieser und alle folgenden Termine." in r.get_data(as_text=True)
    assert "Abo" in client.get("/monat/2026-10").get_data(as_text=True)
    assert "Abo" not in client.get("/monat/2026-12").get_data(as_text=True)


def test_upcoming_payments_on_edit_page(client):
    from datetime import date
    year = date.today().year + 1
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Kredit", "betrag": "100",
                                        "intervall_monate": "1", "start_datum": f"{year}-01-10",
                                        "end_datum": f"{year}-12-31"})
    page = client.get("/serie/1/0").get_data(as_text=True)
    assert "Anstehende Zahlungen" in page
    assert f"Noch 12 Zahlungen bis 31.12.{year}" in page
    assert "− 1.200,00 €" in page
    assert "dieser Termin" in page and "/serie/1/11" in page

    client.post("/wiederkehrend", data={"typ": "einnahme", "beschreibung": "Gehalt", "betrag": "2000",
                                        "intervall_monate": "1", "start_datum": f"{year}-01-01",
                                        "end_datum": ""})
    page = client.get("/serie/2/0").get_data(as_text=True)
    assert "Ohne Enddatum · die nächsten 5 Zahlungen" in page
    assert page.count('class="nr gedimmt"') == 5


def test_new_booking_page(client):
    month = client.get("/monat/2026-11").get_data(as_text=True)
    assert "/buchung/neu?typ=ausgabe&amp;datum=" in month
    assert 'name="beschreibung"' not in month          # the form itself is no longer on the main page
    # Sticky bar: month switcher and "back to top" for when the heading is scrolled away
    bar = month[month.index('id="leiste"'):month.index("</div>\n</div>", month.index('id="leiste"'))]
    assert 'data-zielmonat="2026-10"' in bar and 'data-zielmonat="2026-12"' in bar
    assert "November 2026" in bar and "nach-oben" in bar and "Noch verfügbar" in bar and "Neue Buchung" not in bar

    page = client.get("/buchung/neu?typ=einnahme&datum=2026-11-10").get_data(as_text=True)
    assert "Neue Einnahme" in page
    assert 'name="typ" value="einnahme"' in page and 'value="2026-11-10"' in page
    assert 'id="wk-dialog"' in page
    assert "Neue Ausgabe" in client.get("/buchung/neu?typ=unsinn&datum=kaputt").get_data(as_text=True)

    # Saving jumps to the booking's day
    r = client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-11-10",
                                      "beschreibung": "Tanken", "betrag": "60"})
    assert r.headers["Location"].endswith("/monat/2026-11#tag-2026-11-10")
    assert 'id="tag-2026-11-10"' in client.get("/monat/2026-11").get_data(as_text=True)
    r = client.post("/buchung", data={"typ": "einnahme", "beschreibung": "Miete Garage", "betrag": "50",
                                      "wiederkehrend": "1", "intervall_monate": "1",
                                      "start_datum": "2026-12-05", "end_datum": ""})
    assert r.headers["Location"].endswith("/monat/2026-12#tag-2026-12-05")

    # Invalid input: stay on the form, input kept
    r = client.post("/buchung", data={"typ": "einnahme", "datum": "2026-11-10",
                                      "beschreibung": "Bonus", "betrag": "abc"})
    page = r.get_data(as_text=True)
    assert r.status_code == 400 and "Ungültiger Betrag" in page
    assert 'value="Bonus"' in page and "Neue Einnahme" in page


def test_recurring_invalid(client):
    base = {"typ": "ausgabe", "beschreibung": "X", "betrag": "10", "wiederkehrend": "1",
            "intervall_monate": "1", "start_datum": "2026-11-15"}
    r = client.post("/buchung", data={**base, "end_datum": "2026-10-01"}, follow_redirects=True)
    assert "Enddatum darf nicht vor dem Startdatum" in r.get_data(as_text=True)
    r = client.post("/buchung", data={**base, "intervall_monate": "2"}, follow_redirects=True)
    assert "Rhythmus" in r.get_data(as_text=True)


def test_migration_old_format(tmp_path):
    path = tmp_path / "old.db"
    with db.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE recurring (id INTEGER PRIMARY KEY, beschreibung TEXT, kategorie TEXT,
                betrag_cent INTEGER, typ TEXT, tag_im_monat INTEGER, start_monat TEXT, end_monat TEXT);
            INSERT INTO recurring VALUES (1, 'Miete', '', 90000, 'ausgabe', 31, '2026-02', '2026-06');
            INSERT INTO recurring VALUES (2, 'Gehalt', '', 250000, 'einnahme', 1, '2026-10', NULL);
        """)
    db.init_db(path)
    with db.connect(path) as conn:
        rows = [dict(row) for row in db.all_recurring(conn, 1)]
    assert {row["beschreibung"]: (row["start_datum"], row["end_datum"], row["intervall_monate"]) for row in rows} == {
        "Miete": ("2026-02-28", "2026-06-30", 1),
        "Gehalt": ("2026-10-01", None, 1),
    }


def test_invalid_input(client):
    r = client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-10-15",
                                      "beschreibung": "X", "betrag": "abc"},
                    follow_redirects=True)
    assert "Ungültiger Betrag" in r.get_data(as_text=True)
    assert client.get("/monat/2026-13").status_code == 404
    assert client.get("/buchung/999").status_code == 404


def test_recurring_by_period(client):
    client.post("/wiederkehrend", data={"typ": "einnahme", "beschreibung": "Gehalt", "betrag": "2000",
                                         "intervall_monate": "1", "start_datum": "2026-01-01", "end_datum": ""})
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Versicherung", "betrag": "300",
                                         "intervall_monate": "3", "start_datum": "2026-01-01", "end_datum": ""})
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Kredit", "betrag": "100",
                                         "intervall_monate": "1", "start_datum": "2026-01-01",
                                         "end_datum": "2026-06-30"})

    overview = client.get("/wiederkehrend").get_data(as_text=True)
    assert "Unbegrenzt (2)" in overview and "Begrenzt (1)" in overview

    unlimited = client.get("/wiederkehrend/unbegrenzt").get_data(as_text=True)
    assert "Gehalt" in unlimited and "Versicherung" in unlimited and "Kredit" not in unlimited
    assert "2.000,00 €" in unlimited and "100,00 €" in unlimited  # 300 € quarterly = 100 € per month
    assert "1.900,00 €" in unlimited
    assert "Gesamte Laufzeit" not in unlimited

    limited = client.get("/wiederkehrend/begrenzt").get_data(as_text=True)
    assert "Kredit" in limited and "Gehalt" not in limited
    assert "Gesamte Laufzeit" in limited and "600,00 €" in limited  # 6 x 100 €

    assert client.get("/wiederkehrend/irgendwas").status_code == 404

    # Actions on the sub-page lead back to it
    r = client.post("/wiederkehrend/3/loeschen", data={"zeitraum": "begrenzt"})
    assert r.headers["Location"].endswith("/wiederkehrend/begrenzt")


def test_installments_listed_separately(client, monkeypatch):
    import main
    from datetime import date
    monkeypatch.setattr(main, "_today", lambda: date(2026, 3, 1))
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Handy", "kategorie": " ratenzahlung ",
                                         "betrag": "50", "intervall_monate": "1", "start_datum": "2026-01-01",
                                         "end_datum": "2026-12-31"})
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Fitness", "kategorie": "Sport",
                                         "betrag": "30", "intervall_monate": "1", "start_datum": "2026-01-01",
                                         "end_datum": "2026-03-31"})
    page = client.get("/wiederkehrend/begrenzt").get_data(as_text=True)
    assert "Ratenzahlungen (1)" in page
    assert page.index("Ratenzahlungen (1)") < page.index(">Handy</span>") < page.index("Weitere 1 Buchung") < page.index(">Fitness</span>")
    assert "−600,00 € gesamt" in page or "-600,00 € gesamt" in page  # 12 x 50 €
    # Without installments there is no extra section
    client.post("/wiederkehrend/1/loeschen")
    assert "Ratenzahlungen" not in client.get("/wiederkehrend/begrenzt").get_data(as_text=True)


def test_back_to_month_links(client):
    for url in ["/passwort"]:
        page = client.get(url).get_data(as_text=True)
        assert 'class="btn klein zurueck" href="/"' in page and "Zurück" in page, url
    assert "Auswertung" in client.get("/kategorien/2026-03").get_data(as_text=True)


def test_category_suggestions(client):
    for description, category in [("Strom", "Rechnungen"), ("Wasser", "rechnungen"),
                                  ("Gas", "Rechnungen"), ("Brot", " Lebensmittel "), ("Kaffee", "")]:
        client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-10-15",
                                      "beschreibung": description, "kategorie": category, "betrag": "5"})
    client.post("/wiederkehrend", data={
        "typ": "ausgabe", "beschreibung": "Handy", "kategorie": "Kommunikation", "betrag": "25",
        "intervall_monate": "1", "start_datum": "2026-10-01", "end_datum": "",
    })

    with db.connect() as conn:
        # Case variants count as one (most used spelling wins), trimmed, no empty entry, sorted
        assert db.category_names(conn, 1) == ["Kommunikation", "Lebensmittel", "Rechnungen"]

    # The suggestions are on the forms for new bookings, editing and series
    for url in ("/buchung/neu?typ=ausgabe", "/buchung/1", "/wiederkehrend/1/bearbeiten"):
        page = client.get(url).get_data(as_text=True)
        assert 'class="kat-liste"' in page, url
        assert 'data-name="Rechnungen"' in page, url
        assert 'data-name="rechnungen"' not in page, url


def test_remove_category(client):
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-10-15", "beschreibung": "Strom",
                                  "kategorie": "Rechnungen", "notiz": "Abschlag", "betrag": "40"})
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-10-16", "beschreibung": "Wasser",
                                  "kategorie": " rechnungen ", "betrag": "20"})
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-10-17", "beschreibung": "Brot",
                                  "kategorie": "Lebensmittel", "betrag": "3"})
    client.post("/wiederkehrend", data={
        "typ": "ausgabe", "beschreibung": "Internet", "kategorie": "Rechnungen", "betrag": "30",
        "intervall_monate": "1", "start_datum": "2026-10-01", "end_datum": "",
    })
    # One occurrence of the series carries its own category
    client.post("/serie/1/1", data={
        "typ": "ausgabe", "datum": "2026-11-01", "beschreibung": "Internet", "kategorie": "Rechnungen",
        "notiz": "", "betrag": "35", "umfang": "einzeln",
    })
    with db.connect() as conn:
        assert db.get_override(conn, 1, 1)["kategorie"] == "Rechnungen"

    r = client.post("/kategorie/entfernen", data={"kategorie": "RECHNUNGEN"})
    assert r.status_code == 204

    with db.connect() as conn:
        assert db.category_names(conn, 1) == ["Lebensmittel"]
        # Everything else stays as it was
        strom = db.get_transaction(conn, 1, 1)
        assert (strom["kategorie"], strom["beschreibung"], strom["notiz"], strom["betrag_cent"]) == \
            ("", "Strom", "Abschlag", 4000)
        assert db.get_transaction(conn, 1, 3)["kategorie"] == "Lebensmittel"
        series = db.all_recurring(conn, 1)[0]
        assert (series["kategorie"], series["beschreibung"], series["betrag_cent"]) == ("", "Internet", 3000)
        override = db.get_override(conn, 1, 1)
        assert (override["kategorie"], override["betrag_cent"]) == ("", 3500)

    page = client.get("/monat/2026-10").get_data(as_text=True)
    assert "Strom" in page and "Wasser" in page


def test_remove_category_needs_name_and_post(client):
    assert client.post("/kategorie/entfernen", data={"kategorie": "  "}).status_code == 400
    assert client.get("/kategorie/entfernen").status_code == 405


def test_investment_overview(client):
    for typ, day, description, category, amount in [
        ("ausgabe", "2026-10-05", "ETF-Sparplan", "Investment ETF", "200"),
        ("ausgabe", "2026-10-20", "Aktie", "investment", "50"),
        ("einnahme", "2026-10-25", "Dividende", "Investment ETF", "12,50"),
        ("ausgabe", "2026-10-06", "Einkauf", "Lebensmittel", "80"),
        ("einnahme", "2026-10-01", "Gehalt", "", "2.000"),
        ("ausgabe", "2026-09-10", "Zertifikat", "Investment Krypto", "30"),
    ]:
        client.post("/buchung", data={"typ": typ, "datum": day, "beschreibung": description,
                                      "kategorie": category, "betrag": amount})
    client.post("/wiederkehrend", data={
        "typ": "ausgabe", "beschreibung": "Fondssparplan", "kategorie": "Investment Fonds", "betrag": "100",
        "intervall_monate": "1", "start_datum": "2026-10-15", "end_datum": "",
    })

    page = client.get("/investment/2026-10").get_data(as_text=True)
    assert "ETF-Sparplan" in page and "Aktie" in page and "Dividende" in page and "Fondssparplan" in page
    assert "Einkauf" not in page and "Gehalt" not in page and "Zertifikat" not in page
    assert "350,00 €" in page          # expenses 200 + 50 + 100
    assert "12,50 €" in page           # income
    assert "337,50 €" in page and "-337,50 €" not in page and "−337,50 €" not in page   # balance, neutral
    assert 'class="aktiv"' in page     # menu entry is marked

    year = client.get("/investment/jahr/2026").get_data(as_text=True)
    assert "Zertifikat" in year and "580,00 €" in year   # 200 + 50 + 30 + 3 x 100 (series: Oct-Dec)
    assert "Gehalt" not in year

    empty = client.get("/investment/2026-01").get_data(as_text=True)
    assert "Keine Investment-Buchungen" in empty
    assert client.get("/investment/kaputt").status_code == 404


def test_days_can_be_folded(client):
    for day, description in [("2026-10-05", "Einkauf"), ("2026-10-05", "Tanken"), ("2026-10-09", "Kino")]:
        client.post("/buchung", data={"typ": "ausgabe", "datum": day, "beschreibung": description, "betrag": "10"})
    page = client.get("/monat/2026-10").get_data(as_text=True)
    assert page.count('class="tageskopf tag-toggle"') == 2   # one per day
    assert ">(2)</span>" in page and ">(1)</span>" in page  # number of bookings per day
    assert 'id="tage-alle"' in page and "collapse-days.js" in page
    assert 'id="tage-alle"' not in client.get("/monat/2026-01").get_data(as_text=True)


def test_scroll_memory_is_loaded_on_month_page(client):
    page = client.get("/monat/2026-10").get_data(as_text=True)
    assert 'scroll-memory.js' in page and 'data-month="2026-10"' in page


def test_new_booking_can_switch_between_expense_and_income(client):
    page = client.get("/buchung/neu?typ=ausgabe").get_data(as_text=True)
    assert 'name="typ" value="ausgabe" checked' in page and 'name="typ" value="einnahme" checked' not in page
    page = client.get("/buchung/neu?typ=einnahme").get_data(as_text=True)
    assert 'name="typ" value="einnahme" checked' in page and "Neue Einnahme" in page

    # Opened as expense, switched to income in the form -> saved as income
    client.get("/buchung/neu?typ=ausgabe")
    client.post("/buchung", data={"typ": "einnahme", "datum": "2026-10-15", "beschreibung": "Gehalt",
                                  "betrag": "100"})
    with db.connect() as conn:
        assert db.get_transaction(conn, 1, 1)["typ"] == "einnahme"

    # After an input error the choice is kept
    r = client.post("/buchung", data={"typ": "einnahme", "datum": "2026-10-15", "beschreibung": "", "betrag": "5"})
    assert r.status_code == 400 and 'name="typ" value="einnahme" checked' in r.get_data(as_text=True)


def test_new_booking_date_fields_open_the_calendar_on_click(client):
    page = client.get("/buchung/neu?typ=ausgabe").get_data(as_text=True)
    assert "showPicker()" in page and 'input[type=date]' in page


def test_month_page_has_month_chooser(client):
    page = client.get("/monat/2026-10").get_data(as_text=True)
    assert 'id="monat-dialog"' in page and 'data-monat="2026-10"' in page
    assert 'data-url="/monat/0000-00"' in page and "month-picker.js" in page
    assert page.count("monat-oeffnen") >= 2      # button at the heading and in the fixed bar


def _overview_link(page, fragment):
    """First link of the category lists whose address contains `fragment`."""
    import re
    import html
    match = re.search(r'href="([^"]*%s[^"]*)"' % re.escape(fragment), page)
    return html.unescape(match.group(1)) if match else None


def test_overview_bookings_open_the_edit_page_and_return(client):
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-10-15", "beschreibung": "Einkauf",
                                  "kategorie": "Lebensmittel", "betrag": "20"})
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Miete", "kategorie": "Wohnen",
                                        "betrag": "900", "intervall_monate": "1",
                                        "start_datum": "2026-10-03", "end_datum": ""})
    for overview in ("/kategorien/2026-10", "/kategorien/jahr/2026"):
        page = client.get(overview).get_data(as_text=True)
        single = _overview_link(page, "/buchung/1")
        series = _overview_link(page, "/serie/1/")
        assert single and series, overview
        assert single.endswith("zurueck=" + overview), single

    # Single booking: Cancel link and saving go back to the overview, not to the month
    link = _overview_link(client.get("/kategorien/2026-10").get_data(as_text=True), "/buchung/1")
    assert "/ansicht" in link                                     # the list opens the detail page first
    link = link.replace("/ansicht", "")
    page = client.get(link).get_data(as_text=True)
    assert 'href="/kategorien/2026-10">Abbrechen' in page
    r = client.post(link, data={"typ": "ausgabe", "datum": "2026-10-15", "beschreibung": "Einkauf",
                                "kategorie": "Lebensmittel", "betrag": "25"})
    assert r.headers["Location"] == "/kategorien/2026-10"
    assert "25,00 €" in client.get("/kategorien/2026-10").get_data(as_text=True)

    # Series occurrence: save and delete also return to the overview
    link = _overview_link(client.get("/kategorien/2026-10").get_data(as_text=True), "/serie/1/").replace("/ansicht", "")
    r = client.post(link, data={"typ": "ausgabe", "datum": "2026-10-03", "beschreibung": "Miete",
                                "kategorie": "Wohnen", "betrag": "950", "umfang": "einzeln"})
    assert r.headers["Location"] == "/kategorien/2026-10"
    r = client.post(link, data={"aktion": "loeschen", "umfang": "einzeln"})
    assert r.headers["Location"] == "/kategorien/2026-10"


def test_edit_return_target_must_stay_inside_the_app(client):
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-10-15", "beschreibung": "Einkauf", "betrag": "20"})
    form = {"typ": "ausgabe", "datum": "2026-10-15", "beschreibung": "Einkauf", "betrag": "21"}
    for bad in ("https://evil.example/", "//evil.example/", "/\\evil", "javascript:alert(1)"):
        r = client.post("/buchung/1", query_string={"zurueck": bad}, data=form)
        assert r.headers["Location"] == "/monat/2026-10", bad
        assert "evil" not in client.get("/buchung/1", query_string={"zurueck": bad}).get_data(as_text=True)
    # Error in the form: the way back is kept
    r = client.post("/buchung/1", query_string={"zurueck": "/kategorien/2026-10"}, data={**form, "betrag": "abc"})
    assert r.headers["Location"] == "/buchung/1?zurueck=/kategorien/2026-10"


def test_finished_installments_are_hidden(client, monkeypatch):
    import main
    from datetime import date
    monkeypatch.setattr(main, "_today", lambda: date(2026, 8, 3))

    def add(name, end):
        client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": name, "kategorie": "Ratenzahlung",
                                             "betrag": "50", "intervall_monate": "1",
                                             "start_datum": "2026-02-02", "end_datum": end})
    add("Alt", "2026-08-02")      # ended yesterday: hidden
    add("Heute", "2026-08-03")    # ends today: still shown
    add("Neu", "2026-12-02")
    page = client.get("/wiederkehrend/begrenzt").get_data(as_text=True)
    assert ">Alt</span>" not in page and ">Heute</span>" in page and ">Neu</span>" in page
    assert "Ratenzahlungen (2)" in page
    assert "1 abgeschlossene Buchung ausgeblendet" in page
    # The series itself still exists (visible in the overview and not deleted)
    assert "Begrenzt (2)" in client.get("/wiederkehrend").get_data(as_text=True)   # finished one hidden there too
    assert len(db.all_recurring(db.connect(), 1)) == 3


def test_finished_other_limited_bookings_are_hidden(client, monkeypatch):
    import main
    from datetime import date
    monkeypatch.setattr(main, "_today", lambda: date(2026, 8, 3))
    for name, end in [("Fitness alt", "2026-03-31"), ("Fitness neu", "2026-12-31")]:
        client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": name, "kategorie": "Sport",
                                             "betrag": "30", "intervall_monate": "1",
                                             "start_datum": "2026-01-01", "end_datum": end})
    page = client.get("/wiederkehrend/begrenzt").get_data(as_text=True)
    assert ">Fitness alt</span>" not in page and ">Fitness neu</span>" in page
    assert "Weitere" not in page and "Begrenzt (1)" in page
    assert "1 abgeschlossene Buchung ausgeblendet" in page
    # Unlimited list is never filtered
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Miete", "betrag": "900",
                                         "intervall_monate": "1", "start_datum": "2026-01-01", "end_datum": ""})
    assert ">Miete</span>" in client.get("/wiederkehrend/unbegrenzt").get_data(as_text=True)



def test_series_payments_page(client, monkeypatch):
    import main
    from datetime import date
    monkeypatch.setattr(main, "_today", lambda: date(2026, 4, 15))
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Handy", "kategorie": "Ratenzahlung",
                                         "betrag": "50", "intervall_monate": "1",
                                         "start_datum": "2026-02-02", "end_datum": "2026-06-02"})
    # The series name in the list links to the payments page
    assert "/wiederkehrend/1/zahlungen" in client.get("/wiederkehrend/begrenzt").get_data(as_text=True)
    page = client.get("/wiederkehrend/1/zahlungen?zeitraum=begrenzt").get_data(as_text=True)
    assert "Zahlungen (5)" in page                      # Feb-Jun; Feb, Mar, Apr are before 15.04.
    assert "Bereits gezahlt (3)" in page and "Noch offen (2)" in page
    assert "Gesamtsumme" in page and "250,00 €" in page    # total of 5 x 50 EUR, neutral (no sign or colour)
    assert 'class="kachel haupt' not in page
    assert "/serie/1/0?zurueck=" in page and "/serie/1/4?zurueck=" in page
    # One payment deleted individually: not listed any more
    client.post("/serie/1/2", data={"aktion": "loeschen", "umfang": "einzeln"})
    page = client.get("/wiederkehrend/1/zahlungen").get_data(as_text=True)
    assert "Zahlungen (4 von 5 geplant)" in page
    # Other users get a 404
    assert client.get("/wiederkehrend/99/zahlungen").status_code == 404


def test_overview_hides_finished_series(client, monkeypatch):
    import main
    from datetime import date
    monkeypatch.setattr(main, "_today", lambda: date(2026, 8, 3))
    for name, end in [("Alt", "2026-08-02"), ("Heute", "2026-08-03"), ("Offen", "")]:
        client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": name, "betrag": "10",
                                             "intervall_monate": "1", "start_datum": "2026-02-02", "end_datum": end})
    page = client.get("/wiederkehrend/begrenzt").get_data(as_text=True)
    assert ">Alt</span>" not in page and ">Heute</span>" in page
    assert "Begrenzt (1)" in page and "Unbegrenzt (1)" in page
    assert "1 abgeschlossene Buchung ausgeblendet" in page
    # Nothing was deleted: the series is still in the database
    assert any(r["beschreibung"] == "Alt" for r in db.all_recurring(db.connect(), 1))


def test_month_list_links_to_booking_page_without_actions(client):
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-10-05", "beschreibung": "Rewe",
                                  "kategorie": "Lebensmittel", "notiz": "Wocheneinkauf", "betrag": "46,20"})
    month = client.get("/monat/2026-10").get_data(as_text=True)
    assert 'href="/buchung/1/ansicht"' in month and "Rewe" in month and "Lebensmittel" in month
    assert "Wocheneinkauf" not in month                                  # the note is hidden in the list
    assert "/buchung/1/loeschen" not in month and 'title="Bearbeiten"' not in month and "griff" not in month

    page = client.get("/buchung/1/ansicht").get_data(as_text=True)
    assert "Wocheneinkauf" in page and "46,20" in page and "Lebensmittel" in page
    assert 'href="/buchung/1"' in page and 'action="/buchung/1/loeschen"' in page   # edit and delete live here
    assert client.get("/buchung/99/ansicht").status_code == 404


def test_booking_page_of_a_series_occurrence(client):
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Abo", "betrag": "10", "notiz": "jährlich prüfen",
                                        "intervall_monate": "1", "start_datum": "2026-10-05", "end_datum": "2027-03-31"})
    page = client.get("/serie/1/2/ansicht").get_data(as_text=True)
    assert "Abo" in page and "jährlich prüfen" in page and "3 von 6" in page and "monatlich" in page
    assert 'href="/serie/1/2"' in page and "/wiederkehrend/1/zahlungen" in page
    assert client.get("/serie/1/99/ansicht").status_code == 404
    client.post("/serie/1/2", data={"aktion": "loeschen", "umfang": "einzeln"})
    assert client.get("/serie/1/2/ansicht").status_code == 404              # deleted occurrence


def test_display_options_live_in_the_menu(client):
    page = client.get("/monat/2026-10").get_data(as_text=True)
    assert 'data-option="tagessumme"' in page and 'data-option="tagessaldo"' in page
    assert 'id="menue-dialog"' in page and "Auswertung" in page and "Daueraufträge" in page
    assert "Monatsübersicht" not in page and "Wiederkehrend</a>" not in page


def test_booking_can_be_moved_by_long_press_script(client):
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-10-05", "beschreibung": "Kino", "betrag": "10"})
    page = client.get("/monat/2026-10").get_data(as_text=True)
    assert "move-entry.js" in page and 'id="verschieben"' in page
    r = client.post("/verschieben", data={"art": "buchung", "id": "1", "nummer": "", "datum": "2026-10-09"})
    assert r.status_code == 302 and "Kino" in client.get("/monat/2026-10").get_data(as_text=True)



def test_menu_has_darkmode_switch(client):
    page = client.get("/monat/2026-10").get_data(as_text=True)
    assert 'id="darkmode-schalter"' in page and "Darkmode" in page
    assert 'localStorage.getItem("darkmode")' in page            # applied before the page is drawn


def test_unlimited_series_page_shows_the_current_year(client, monkeypatch):
    import main
    from datetime import date
    monkeypatch.setattr(main, "_today", lambda: date(2026, 6, 15))
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Strom", "betrag": "50",
                                        "intervall_monate": "1", "start_datum": "2025-03-05", "end_datum": ""})
    page = client.get("/wiederkehrend/1/zahlungen?zeitraum=unbegrenzt").get_data(as_text=True)
    assert "Zahlungen 2026 (12)" in page                       # every payment of the year, not just five
    assert "Dieses Jahr bereits bezahlt" not in page and "600,00" in page     # whole year: twelve times 50 euros
    assert "Noch offen" not in page and "Gesamtsumme" not in page
    assert "5. Dezember 2026" in page and "Dezember 2025" not in page


def test_unlimited_series_page_includes_same_name_and_note(client, monkeypatch):
    import main
    from datetime import date
    monkeypatch.setattr(main, "_today", lambda: date(2026, 6, 15))
    series = {"typ": "ausgabe", "beschreibung": "Advocard", "intervall_monate": "1", "end_datum": ""}
    client.post("/wiederkehrend", data={**series, "betrag": "20", "notiz": "Vertrag 1", "intervall_monate": "12",
                                        "start_datum": "2025-02-10"})
    client.post("/wiederkehrend", data={**series, "beschreibung": "advocard ", "betrag": "5", "notiz": "vertrag 1 ",
                                        "start_datum": "2026-05-01"})
    client.post("/wiederkehrend", data={**series, "betrag": "6", "notiz": "Vertrag 2", "start_datum": "2026-05-01"})
    client.post("/wiederkehrend", data={**series, "betrag": "7", "notiz": "Vertrag 1", "start_datum": "2026-05-01",
                                        "end_datum": "2026-06-30"})
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-03-03", "beschreibung": "Advocard",
                                  "notiz": "Vertrag 1", "betrag": "11"})
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2026-03-04", "beschreibung": "Advocard",
                                  "notiz": "anderes", "betrag": "13"})
    client.post("/buchung", data={"typ": "ausgabe", "datum": "2025-03-03", "beschreibung": "Advocard",
                                  "notiz": "Vertrag 1", "betrag": "17"})
    page = client.get("/wiederkehrend/1/zahlungen").get_data(as_text=True)
    # yearly series (1) + single booking with the same note (1) + other series, May to Dec (8)
    # + the finished series with the same name and note (May, Jun = 2)
    assert "Zahlungen 2026 (12)" in page
    assert "Einzelbuchung" in page and "weiterer Dauerauftrag" in page
    assert "Dieses Jahr bereits bezahlt" not in page and "85,00" in page     # 20 + 11 + 8 * 5 + 2 * 7, past and future
    for other in ("13,00", "17,00", "6,00"):                              # other note or other year
        assert other not in page, other


def test_series_page_year_can_be_changed(client, monkeypatch):
    import main
    from datetime import date
    monkeypatch.setattr(main, "_today", lambda: date(2026, 6, 15))
    client.post("/wiederkehrend", data={"typ": "ausgabe", "beschreibung": "Strom", "betrag": "50",
                                        "intervall_monate": "1", "start_datum": "2025-03-05", "end_datum": ""})
    page = client.get("/wiederkehrend/1/zahlungen?zeitraum=unbegrenzt&jahr=2025").get_data(as_text=True)
    assert "Zahlungen 2025 (10)" in page and "500,00" in page            # March to December 2025
    assert "jahr=2024" in page and "jahr=2026" in page and "zeitraum=unbegrenzt" in page
    assert "Zahlungen 2026 (12)" in client.get("/wiederkehrend/1/zahlungen?jahr=abc").get_data(as_text=True)
    assert "Zahlungen 2027 (12)" in client.get("/wiederkehrend/1/zahlungen?jahr=2027").get_data(as_text=True)
