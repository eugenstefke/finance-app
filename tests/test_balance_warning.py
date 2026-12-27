"""Safety question when a booking changes yesterday or earlier (and so today's balance)."""

from datetime import date

import pytest

import db
import main


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch, app, client):
    monkeypatch.setattr(main, "_today", lambda: date(2026, 6, 10))
    app.config["ASK_BALANCE"] = True


def _count(table="transactions"):
    with db.connect() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _data(datum, **extra):
    data = {"typ": "ausgabe", "datum": datum, "beschreibung": "Advocard", "kategorie": "", "betrag": "33,26"}
    data.update(extra)
    return data


def test_past_booking_asks_first_and_saves_only_after_yes(client):
    page = client.post("/buchung", data=_data("2026-06-09")).get_data(as_text=True)    # yesterday
    assert "Die getätigte Buchung verändert den aktuellen Kontostand" in page
    assert "Ja, Buchung durchführen" in page and "Nein, Buchung nicht durchführen" in page
    assert "0,00 € → −33,26 €" in page or "0,00 € → -33,26 €" in page
    assert _count() == 0
    r = client.post("/buchung", data=_data("2026-06-09", bestaetigt="1"))
    assert r.status_code == 302 and _count() == 1


def test_today_and_future_bookings_need_no_question(client):
    assert client.post("/buchung", data=_data("2026-06-10")).status_code == 302
    assert client.post("/buchung", data=_data("2026-06-25")).status_code == 302
    assert _count() == 2


def test_delete_past_booking_asks_first(client):
    client.post("/buchung", data=_data("2026-06-01", bestaetigt="1"))
    with db.connect() as conn:
        tid = conn.execute("SELECT id FROM transactions").fetchone()["id"]
    page = client.post(f"/buchung/{tid}/loeschen").get_data(as_text=True)
    assert "verändert den aktuellen Kontostand" in page and _count() == 1
    assert client.post(f"/buchung/{tid}/loeschen", data={"bestaetigt": "1"}).status_code == 302
    assert _count() == 0


def test_delete_future_booking_needs_no_question(client):
    client.post("/buchung", data=_data("2026-06-20"))
    with db.connect() as conn:
        tid = conn.execute("SELECT id FROM transactions").fetchone()["id"]
    assert client.post(f"/buchung/{tid}/loeschen").status_code == 302


def test_new_series_with_past_occurrences_asks(client):
    data = {"typ": "ausgabe", "beschreibung": "Generali", "kategorie": "", "betrag": "10",
            "intervall_monate": "1", "start_datum": "2026-04-01", "end_datum": "", "wiederkehrend": "1"}
    page = client.post("/buchung", data=data).get_data(as_text=True)
    assert "verändert den aktuellen Kontostand" in page and _count("recurring") == 0
    assert client.post("/buchung", data={**data, "bestaetigt": "1"}).status_code == 302
    assert _count("recurring") == 1


def test_new_series_only_in_future_needs_no_question(client):
    data = {"typ": "ausgabe", "beschreibung": "Neu", "kategorie": "", "betrag": "10",
            "intervall_monate": "1", "start_datum": "2026-07-01", "end_datum": "", "wiederkehrend": "1"}
    assert client.post("/buchung", data=data).status_code == 302


def test_delete_series_and_single_occurrence_ask(client):
    client.post("/buchung", data={"typ": "ausgabe", "beschreibung": "G", "kategorie": "", "betrag": "10",
                                  "intervall_monate": "1", "start_datum": "2026-04-01", "end_datum": "",
                                  "wiederkehrend": "1", "bestaetigt": "1"})
    with db.connect() as conn:
        rid = conn.execute("SELECT id FROM recurring").fetchone()["id"]
    page = client.post(f"/serie/{rid}/0", data={"aktion": "loeschen", "umfang": "einzeln"}).get_data(as_text=True)
    assert "verändert den aktuellen Kontostand" in page
    page = client.post(f"/wiederkehrend/{rid}/loeschen").get_data(as_text=True)
    assert "verändert den aktuellen Kontostand" in page and _count("recurring") == 1
    assert client.post(f"/wiederkehrend/{rid}/loeschen", data={"bestaetigt": "1"}).status_code == 302
    assert _count("recurring") == 0


def test_moving_a_booking_never_asks(client):
    client.post("/buchung", data=_data("2026-06-20"))
    with db.connect() as conn:
        tid = conn.execute("SELECT id FROM transactions").fetchone()["id"]
    r = client.post("/verschieben", data={"art": "buchung", "id": tid, "nummer": "", "datum": "2026-06-02"})
    assert r.status_code in (200, 204, 302)


def test_browser_confirm_only_for_today_and_future_deletes(client):
    client.post("/buchung", data=_data("2026-06-01", bestaetigt="1"))
    client.post("/buchung", data=_data("2026-06-20"))
    with db.connect() as conn:
        past, future = [r["id"] for r in conn.execute("SELECT id FROM transactions ORDER BY datum")]
    assert "confirm('Buchung wirklich" not in client.get(f"/buchung/{past}/ansicht").get_data(as_text=True)
    assert "confirm('Buchung wirklich" in client.get(f"/buchung/{future}/ansicht").get_data(as_text=True)


def _series(client):
    client.post("/buchung", data={"typ": "ausgabe", "beschreibung": "G", "kategorie": "", "betrag": "10",
                                  "intervall_monate": "1", "start_datum": "2026-04-01", "end_datum": "",
                                  "wiederkehrend": "1", "bestaetigt": "1"})
    with db.connect() as conn:
        return conn.execute("SELECT id FROM recurring").fetchone()["id"]


def test_changing_amount_of_past_booking_asks_first(client):
    client.post("/buchung", data=_data("2026-06-01", bestaetigt="1"))
    with db.connect() as conn:
        tid = conn.execute("SELECT id FROM transactions").fetchone()["id"]
    edit = _data("2026-06-01", betrag="40")
    page = client.post(f"/buchung/{tid}", data=edit).get_data(as_text=True)
    assert "verändert den aktuellen Kontostand" in page
    assert "33,26 € → " in page and "40,00 €" in page.split("33,26 € → ")[1][:20]
    with db.connect() as conn:
        assert db.get_transaction(conn, 1, tid)["betrag_cent"] == 3326
    assert client.post(f"/buchung/{tid}", data={**edit, "bestaetigt": "1"}).status_code == 302
    with db.connect() as conn:
        assert db.get_transaction(conn, 1, tid)["betrag_cent"] == 4000


def test_changing_text_or_future_booking_needs_no_question(client):
    client.post("/buchung", data=_data("2026-06-01", bestaetigt="1"))
    client.post("/buchung", data=_data("2026-06-20"))
    with db.connect() as conn:
        past, future = [r["id"] for r in conn.execute("SELECT id FROM transactions ORDER BY datum")]
    same_amount = _data("2026-06-01", beschreibung="Anderer Name")
    assert client.post(f"/buchung/{past}", data=same_amount).status_code == 302
    assert client.post(f"/buchung/{future}", data=_data("2026-06-20", betrag="99")).status_code == 302


def test_changing_amount_of_series_or_occurrence_asks_first(client):
    rid = _series(client)
    edit = {"typ": "ausgabe", "datum": "2026-04-01", "beschreibung": "G", "kategorie": "", "notiz": "",
            "betrag": "25", "umfang": "einzeln"}
    page = client.post(f"/serie/{rid}/0", data=edit).get_data(as_text=True)
    assert "verändert den aktuellen Kontostand" in page and "umfang" in page
    assert client.post(f"/serie/{rid}/0", data={**edit, "bestaetigt": "1"}).status_code == 302
    series_form = {"typ": "ausgabe", "beschreibung": "G", "kategorie": "", "notiz": "", "betrag": "30",
                   "intervall_monate": "1", "start_datum": "2026-04-01", "end_datum": ""}
    page = client.post(f"/wiederkehrend/{rid}/bearbeiten", data=series_form).get_data(as_text=True)
    assert "verändert den aktuellen Kontostand" in page
    assert client.post(f"/wiederkehrend/{rid}/bearbeiten", data={**series_form, "bestaetigt": "1"}).status_code == 302


def test_menu_has_switch_for_the_safety_question(client):
    page = client.get("/", follow_redirects=True).get_data(as_text=True)
    assert 'id="sicherheit-schalter"' in page and "Abfrage bei Buchungen in der Vergangenheit" in page


def test_past_delete_form_carries_plain_question_for_when_switch_is_off(client):
    client.post("/buchung", data=_data("2026-06-01", bestaetigt="1"))
    with db.connect() as conn:
        tid = conn.execute("SELECT id FROM transactions").fetchone()["id"]
    page = client.get(f"/buchung/{tid}/ansicht").get_data(as_text=True)
    assert 'data-bestaetigen="Buchung wirklich löschen?"' in page


def test_day_header_carries_booking_count_for_folded_days(client):
    for name in ("A", "B"):
        client.post("/buchung", data=_data("2026-06-20", beschreibung=name))
    page = client.get("/monat/2026-06").get_data(as_text=True)
    assert 'class="tag-anzahl"' in page and "(2)" in page
