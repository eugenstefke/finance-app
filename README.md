# Finanz-App

**English** | [Deutsch](README.de.md)

A small, self-hosted web app for tracking income and expenses month by month.
Built with Python, Flask and SQLite. No JavaScript framework, no build step.

> The user interface is in **German** (amounts like `1.234,56 €`, German month and weekday names).
> The code, comments and tests are in English.

## Features

- **Monthly overview** – carry-over from the previous month, income, expenses and the amount still available.
  Every day is a card with its bookings, a daily total and a daily balance. Single days (or all at once) can be
  collapsed and expanded; a folded day shows how many bookings it holds, and the app remembers which days
  you folded, also the next time you open it.
  The calendar button jumps straight to any month or year.
- **Booking details and notes** – every booking and every occurrence of a series has a detail page
  (including an optional note); edit and delete start from there.
- **Sub-bookings** – split a booking or a series into up to 25 parts, each with description, category,
  optional note and amount (e.g. an insurance debit of 61.73 € made up of several policies). The main page keeps
  showing one booking. In the monthly and yearly category overviews the parts count in their own category and
  the rest stays in the main category. The parts may not add up to more than the main booking.
- **Safety question** – if you add, delete or change the amount of a booking dated yesterday or earlier and
  that changes the balance, a popup asks for confirmation ("Ja, Buchung durchführen" / "Nein, Buchung nicht durchführen").
  Moving a booking to another day is not asked. The question can be switched off in the menu; then deleting a
  past booking shows the usual browser confirmation instead.
- **New booking** – its own page with an *expense / income* switch. Clicking the date field opens the calendar.
- **Remembers your position** – after editing or deleting a booking you land at the same spot in the list.
- **Category suggestions** – known categories are suggested while typing, selectable with arrow keys and Enter. The × next to a suggestion removes
  that category everywhere. The bookings stay, only the category is cleared.
- **Category overviews** per month and per year. Click a booking to edit it, and you return to the overview.
- **Search** – finds bookings, payments of recurring series and sub-bookings by description, category or note
  (matches are highlighted), filterable by income/expense and year, with the totals of all hits.
- **Budgets** – set a monthly budget per category. The budget page shows the used part per month as a bar
  (yellow from 80 %, red when exceeded) and lists spending in categories without a budget. Budgets can be changed and deleted.
- **Change history** – every create, change, move and delete (bookings, series, single occurrences, sub-bookings, budgets,
  removed categories) is recorded for 12 months. Changes to single bookings can be undone or restored
  (only while the booking has not been changed again; the safety question applies here too).
- **Investment overview** per month and per year: every category containing "Investment"
  (any capitalisation, e.g. "Investment ETF"), income and expenses alike. Amounts are shown neutrally,
  without plus/minus signs or red/green colours.
- **Recurring transactions** – listed as *limited* and *unlimited* (limited ones in the category "Ratenzahlung" get their own list;
  finished ones are hidden but still counted in the totals). Each series has a payments page (series without end date: per year,
  merging series and bookings with the same name and note). Rhythms: monthly, every 3 months, half-yearly or yearly, with an optional end date.
  Booking days that don't exist in short months (e.g. the 31st) move to the end of the month.
- **Edit a whole series** – change description, amount, rhythm, start and end date, including unlimited ↔ limited.
  A preview shows the effect. Changing rhythm or start resets individually adjusted occurrences,
  changing only the end date leaves them untouched.
- **Edit single occurrences of a series** – change or delete *only this one*, *this and all previous*,
  *this and all following* or *all* occurrences. Moving a date shifts all affected occurrences.
- **Drag & drop** – move a booking to another day or month by dragging it.
- **Installable as an app (PWA)** – on the phone via *Add to Home Screen*, on the desktop via the install icon
  in the address bar. Pages always come fresh from the server; only styles and icons are cached.
- **Menu** – navigation lives behind the menu icon (three bars) at the top left. It also holds the switches for
  dark mode, daily totals, daily balances and the safety question (stored in the browser).
- **Day counter (optional)** – shows the days until the 30th of the month in the header, only for accounts in
  `DAY_TIMER_USERS` (`main.py`, default `EugenStefke`). Invisible for everyone else.
- **Multiple user accounts** – every account only sees its own data.
- **Optional public demo account** – with sample data, can be reset daily.
- **Security basics built in** – password hashing (scrypt), CSRF protection on every form,
  login lock after 5 failed attempts per account, all other sessions are logged out after a password change,
  secure session cookies.

## Quick start

Requirements: Python 3.10 or newer. [uv](https://docs.astral.sh/uv/) is recommended but optional.

```bash
git clone https://github.com/eugenstefke/finance-app.git
cd finance-app

# 1. Create a user account (asks for username and password)
uv run set_password.py

# 2. Start the app
uv run main.py
```

Then open <http://127.0.0.1:5000> and log in.

Without uv:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python set_password.py
python main.py
```

The database `finanzen.db` and the session key `.secret_key` are created automatically on first start.
Both are listed in `.gitignore` and must never be committed.

> Note: `pyproject.toml` declares `requires-python >= 3.14` for uv. The app itself runs on Python 3.10+.

## Managing accounts

```bash
uv run set_password.py
```

- Enter a **new** username to create another account.
- Enter an **existing** username to reset its password. This also lifts a login lock for that account
  and logs out all of its sessions.

There is intentionally no sign-up page. Accounts can only be created by whoever has access to the server.

## Demo account (optional)

```bash
uv run reset_demo.py
```

This creates the account `demo` with sample data, or resets it. Once it exists, the login page shows the credentials
(defined as `DEMO_USERNAME` / `DEMO_PASSWORD` in `auth.py`).
The demo account cannot change its password. All visitors share its data, so run the script once a day
(e.g. as a cron job or scheduled task) to clear what visitors entered.
Other accounts are never touched.

## Deployment

The app runs on any host that supports WSGI. Step-by-step instructions (in German) for
[PythonAnywhere](https://www.pythonanywhere.com/) are in [PYTHONANYWHERE.md](PYTHONANYWHERE.md).

Important when hosting it yourself:

- Serve it over **HTTPS** only. The session cookie is marked `Secure` and is not sent over plain HTTP.
  `main.py` turns this off only when started locally with `python main.py`.
- Back up `finanzen.db` regularly. It contains all data.
- Database schema changes are applied automatically on startup. Old databases are migrated in place,
  so download a backup before updating.

## Running the tests

```bash
uv run pytest
```

The tests use a temporary database and never touch `finanzen.db`.

## Backups and history

The app keeps **no change history**: `finanzen.db` only holds the current state, without timestamps.
To get back an earlier state you need a copy of the file. Make a backup before bigger changes,
e.g. in the folder `sicherungen/` (listed in `.gitignore`, never commit it).
PythonAnywhere and your local machine use separate databases.


## Project structure

| Path | Purpose |
|---|---|
| `main.py` | Flask app, routes and form parsing |
| `auth.py` | Login, logout, CSRF protection, login lock, password change |
| `db.py` | SQLite schema, migrations and all queries |
| `finance.py` | Pure calculation logic: amounts, months, recurring dates, monthly summary |
| `set_password.py` | CLI: create an account or reset a password |
| `reset_demo.py` | CLI: create/reset the demo account |
| `templates/`, `static/` | Jinja templates (incl. reusable `_category_field.html`, `_kategorie_liste.html`; `detail.html` booking details, `bestaetigung.html` safety question, `series_payments.html`, `search.html`, `budget.html`, `history.html`), CSS, icons |
| `static/*.js` | Small framework-free scripts: `categories.js` (suggestions, remove category), `menu.js`, `collapse-days.js` (fold days, remembered in the browser), `scroll-memory.js`, `month-picker.js`, `category-pages.js`, `move-entry.js` (drag & drop) |
| `static/manifest.webmanifest`, `static/sw.js` | PWA: app manifest and service worker (served from `/`) |
| `tests/` | pytest suite |

Amounts are stored as integers in cents. Database columns and form fields keep their original German names
(`datum`, `beschreibung`, `betrag_cent`, …), so existing databases keep working.

## License

[MIT](LICENSE)
