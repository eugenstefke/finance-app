"""Pure calculation logic of the finance app: amounts, months, monthly overview.

Transactions are passed as mappings (dict or sqlite3.Row).
Amounts are always positive integers in cents; the sign follows from `typ`.
"""

import calendar
import re
from datetime import date

INCOME = "einnahme"
EXPENSE = "ausgabe"

MONTH_NAMES = [
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
]

_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


# --- Amounts -------------------------------------------------------------------

def parse_amount(text: str) -> int:
    """Converts an input like '1.234,56' or '12.5' to cents.

    Raises ValueError on invalid input or an amount <= 0.
    """
    s = text.strip().replace("€", "").replace(" ", "")
    if not s:
        raise ValueError("Bitte einen Betrag eingeben.")
    if "," in s:
        # German format: dot = thousands separator, comma = decimal separator
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1 or re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        # Treat '1.234' or '1.234.567' as thousands separators
        s = s.replace(".", "")
    if not re.fullmatch(r"\d+(\.\d{1,2})?", s):
        raise ValueError(f"Ungültiger Betrag: {text!r}")
    euros, _, cents = s.partition(".")
    value = int(euros) * 100 + int(cents.ljust(2, "0") or 0)
    if value <= 0:
        raise ValueError("Der Betrag muss größer als 0 sein.")
    return value


def format_eur(cents: int) -> str:
    """123456 -> '1.234,56 €', -500 -> '-5,00 €'."""
    sign = "-" if cents < 0 else ""
    euros, rest = divmod(abs(cents), 100)
    euro_str = f"{euros:,}".replace(",", ".")
    return f"{sign}{euro_str},{rest:02d} €"


def format_input(cents: int) -> str:
    """Amount for a form field: 123456 -> '1234,56'."""
    euros, rest = divmod(cents, 100)
    return f"{euros},{rest:02d}"


# --- Months --------------------------------------------------------------------

def is_valid_month(month: str) -> bool:
    m = _MONTH_RE.match(month or "")
    return bool(m) and 1 <= int(m.group(2)) <= 12


def month_index(month: str) -> int:
    """Consecutive month number, e.g. for distances between months."""
    year, mon = month.split("-")
    return int(year) * 12 + int(mon) - 1


def _index_to_month(index: int) -> str:
    year, mon = divmod(index, 12)
    return f"{year:04d}-{mon + 1:02d}"


def shift_month(month: str, delta: int) -> str:
    """shift_month('2026-12', 1) -> '2027-01'."""
    return _index_to_month(month_index(month) + delta)


def current_month() -> str:
    return date.today().strftime("%Y-%m")


def month_label(month: str) -> str:
    """'2026-10' -> 'Oktober 2026'."""
    year, mon = month.split("-")
    return f"{MONTH_NAMES[int(mon) - 1]} {year}"


WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]


def day_label(iso_date: str, short: bool = False) -> str:
    """'2026-10-15' -> 'Donnerstag, 15. Oktober' (short: 'Do, 15. Oktober')."""
    d = date.fromisoformat(iso_date)
    weekday = WEEKDAYS[d.weekday()]
    return f"{weekday[:2] if short else weekday}, {d.day}. {MONTH_NAMES[d.month - 1]}"


def day_total(entries) -> int:
    """Balance of a list of transactions in cents (income positive)."""
    return sum(_signed(e) for e in entries)


def month_of(iso_date: str) -> str:
    """'2026-10-15' -> '2026-10'."""
    return iso_date[:7]


def format_date(iso_date: str) -> str:
    """'2026-10-15' -> '15.10.2026'."""
    return f"{iso_date[8:10]}.{iso_date[5:7]}.{iso_date[:4]}"


def clamped_date(month: str, day: int) -> str:
    """Date in the month; a day that is too large is cut to the month's end (31st -> 28.02.)."""
    year, mon = (int(x) for x in month.split("-"))
    day = min(day, calendar.monthrange(year, mon)[1])
    return f"{year:04d}-{mon:02d}-{day:02d}"


# --- Recurring transactions ------------------------------------------------------

RHYTHMS = {1: "monatlich", 3: "alle 3 Monate", 6: "halbjährlich", 12: "jährlich"}


def days_until_day(today_iso: str, day: int = 30) -> tuple[int, str]:
    """Days from today until the next `day`-th of a month, and that date (YYYY-MM-DD).

    Today counts as 0 days when it is that day itself. Months that are too short (February)
    use their last day. After the date has passed, the next month is meant.
    """
    month = month_of(today_iso)
    target = clamped_date(month, day)
    if target < today_iso:
        target = clamped_date(shift_month(month, 1), day)
    return (date.fromisoformat(target) - date.fromisoformat(today_iso)).days, target


def rhythm_label(interval_months: int) -> str:
    return RHYTHMS.get(interval_months, f"alle {interval_months} Monate")


def recurring_date(r, month: str) -> str:
    """Booking date of a recurring transaction in the month.

    `tag` is the desired booking day; in shorter months it is cut to the month's end.
    """
    return clamped_date(month, r["tag"])


def _start_index(r) -> int:
    return month_index(month_of(r["start_datum"]))


def occurs_in(r, month: str) -> bool:
    """Does the recurring transaction `r` fall into this month?"""
    start = _start_index(r)
    index = month_index(month)
    if index < start or (index - start) % r["intervall_monate"]:
        return False
    return not r["end_datum"] or recurring_date(r, month) <= r["end_datum"]


def recurring_for_month(recurring, month: str) -> list:
    return [r for r in recurring if occurs_in(r, month)]


def occurrence_number(r, month: str) -> int | None:
    """Sequence number (from 0) of r's occurrence in this month, otherwise None."""
    if not occurs_in(r, month):
        return None
    return (month_index(month) - _start_index(r)) // r["intervall_monate"]


def occurrence_date(r, number: int) -> str:
    """Scheduled date of occurrence `number` (from 0)."""
    month = _index_to_month(_start_index(r) + number * r["intervall_monate"])
    return recurring_date(r, month)


def is_valid_number(r, number: int) -> bool:
    return number >= 0 and (not r["end_datum"] or occurrence_date(r, number) <= r["end_datum"])


def _occurrences_before(r, month: str) -> int:
    """Number of occurrences of r in the months before `month`."""
    start = _start_index(r)
    last = month_index(month) - 1
    if r["end_datum"]:
        last = min(last, month_index(month_of(r["end_datum"])))
    if last < start:
        return 0
    count = (last - start) // r["intervall_monate"] + 1
    # The last occurrence may fall after the end date within the end month
    if not occurs_in(r, _index_to_month(start + (count - 1) * r["intervall_monate"])):
        count -= 1
    return count


def occurrence_count(r) -> int | None:
    """Total number of occurrences; None if no end date is set."""
    if not r["end_datum"]:
        return None
    return _occurrences_before(r, shift_month(month_of(r["end_datum"]), 1))


def upcoming_occurrences(r, overrides, today: str, limit: int | None = None) -> list:
    """Occurrences of series r on or after `today`, sorted by date.

    Individually changed occurrences use their changed values (and date), deleted ones are left out.
    `overrides` may contain overrides of other series too. With `limit` at most that many are
    returned (meant for series without end date); without, all remaining ones (needs an end date).
    """
    if limit is None and not r["end_datum"]:
        raise ValueError("Without an end date a limit is needed.")
    changed = {o["nummer"]: o for o in overrides
               if o["recurring_id"] == r["id"] and is_valid_number(r, o["nummer"])}
    count = occurrence_count(r)

    def entry(number):
        """The occurrence as it currently stands, or None if deleted or already past."""
        o = changed.get(number)
        if o is not None and o["geloescht"]:
            return None
        e = {**dict(r), "number": number, "is_changed": o is not None,
             "datum": occurrence_date(r, number)}
        if o is not None:
            e.update({k: o[k] for k in _OVERRIDE_FIELDS})
        return e if e["datum"] >= today else None

    # Occurrences scheduled before the previous month can only be upcoming if they were moved
    first = max(0, (month_index(month_of(today)) - _start_index(r)) // r["intervall_monate"] - 1)
    result = [e for e in map(entry, sorted(n for n in changed if n < first)) if e]
    # Changed occurrences may move out of order, so look ahead by their number
    wanted = None if limit is None else limit + len(changed)
    number = first
    while (count is None or number < count) and (wanted is None or len(result) < wanted):
        e = entry(number)
        if e:
            result.append(e)
        number += 1
    result.sort(key=lambda e: (e["datum"], e["number"]))
    return result if limit is None else result[:limit]


def all_occurrences(r, overrides, limit: int | None = None) -> list:
    """All occurrences of series r from its start date on (also the past ones), sorted by date.

    Same rules as `upcoming_occurrences`: changed ones use their values, deleted ones are left out.
    Series without end date need a `limit`.
    """
    return upcoming_occurrences(r, overrides, "0001-01-01", limit)


# --- Category overview -----------------------------------------------------------

def category_totals(entries, typ: str) -> list[dict]:
    """Groups entries of the given type by category; empty category → 'Sonstiges'.

    Returns list of {kategorie, betrag_cent}, the highest amount first; equal amounts alphabetically.
    """
    totals: dict[str, int] = {}
    for e in entries:
        if e["typ"] != typ:
            continue
        cat = (e["kategorie"] or "").strip() or "Sonstiges"
        totals[cat] = totals.get(cat, 0) + e["betrag_cent"]
    return sorted(
        [{"kategorie": k, "betrag_cent": v} for k, v in totals.items()],
        key=lambda x: (-x["betrag_cent"], x["kategorie"].lower()),
    )


def balance_until(transactions, recurring, overrides, iso_date: str) -> int:
    """Account balance at the end of `iso_date` (carry-over plus all bookings up to that day)."""
    summary = month_summary(transactions, recurring, month_of(iso_date), overrides)
    return summary["carry_over"] + day_total([e for e in summary["entries"] if e["datum"] <= iso_date])


def with_subs(entries, subs) -> list:
    """Splits entries with sub-bookings for the category views (month, year, investment).

    `subs` is {("buchung" | "serie", id): [sub-bookings]}. The sub-bookings count in their own
    category, the rest stays in the category of the main booking, so the total does not change.
    If the sub-bookings exceed the amount of an entry (e.g. one occurrence was changed to a smaller
    amount), the entry stays as it is. Sub-bookings keep the link to their main booking.
    """
    result = []
    for e in entries:
        parts = subs.get(("serie" if e["is_recurring"] else "buchung", e["id"]))
        total = sum(p["betrag_cent"] for p in parts) if parts else 0
        if not parts or total > e["betrag_cent"]:
            result.append(e)
            continue
        if e["betrag_cent"] > total:
            result.append({**e, "betrag_cent": e["betrag_cent"] - total})
        for p in parts:
            result.append({**e, "beschreibung": f"{e['beschreibung']} · {p['beschreibung']}",
                           "kategorie": p["kategorie"], "betrag_cent": p["betrag_cent"],
                           "notiz": p["notiz"] if "notiz" in p.keys() else ""})
    return result


INVESTMENT_KEYWORD = "investment"


def is_investment(entry) -> bool:
    """True if the category contains "Investment" (any capitalisation), e.g. "Investment ETF"."""
    return INVESTMENT_KEYWORD in (entry["kategorie"] or "").casefold()


def category_expenses(entries) -> list[dict]:
    return category_totals(entries, EXPENSE)


# --- Recurring overview ----------------------------------------------------------

def recurring_totals(series_list) -> dict:
    """Income and expenses of recurring series, converted to one month.

    A quarterly 300 € counts as 100 € per month. For series with an end date
    `income_total` / `expenses_total` also add up the whole term
    (amount x number of occurrences); unlimited series count as 0 there.
    """
    totals = {"income_month": 0, "expenses_month": 0, "income_total": 0, "expenses_total": 0}
    for r in series_list:
        kind = "income" if r["typ"] == INCOME else "expenses"
        totals[f"{kind}_month"] += round(r["betrag_cent"] / r["intervall_monate"])
        totals[f"{kind}_total"] += r["betrag_cent"] * (occurrence_count(r) or 0)
    totals["balance_month"] = totals["income_month"] - totals["expenses_month"]
    totals["balance_total"] = totals["income_total"] - totals["expenses_total"]
    return totals


# --- Monthly overview ------------------------------------------------------------

_OVERRIDE_FIELDS = ("datum", "beschreibung", "kategorie", "notiz", "betrag_cent", "typ")


def _signed(r) -> int:
    return r["betrag_cent"] if r["typ"] == INCOME else -r["betrag_cent"]


def month_summary(transactions, recurring, month: str, overrides=()) -> dict:
    """Calculates carry-over, income, expenses and available amount of a month.

    `transactions` may contain all single transactions (other months too).
    `overrides` are individually changed or deleted occurrences of series
    (key: recurring_id + nummer); a changed occurrence may also lie in
    a different month than scheduled.

    `day_balances` maps each booking day to the balance at the end of that day.

    Each entry of the result is a transaction row plus `is_recurring`; series
    occurrences additionally carry `number` and `is_changed`.
    """
    first_of_month = f"{month}-01"
    series_by_id = {r["id"]: r for r in recurring}
    # Ignore overrides for occurrences that no longer exist, e.g. after "end series"
    overrides_by_key = {
        (o["recurring_id"], o["nummer"]): o
        for o in overrides
        if o["recurring_id"] in series_by_id and is_valid_number(series_by_id[o["recurring_id"]], o["nummer"])
    }

    carry_over = sum(_signed(t) for t in transactions if t["datum"] < first_of_month)
    carry_over += sum(_signed(r) * _occurrences_before(r, month) for r in recurring)
    for (rid, number), o in overrides_by_key.items():
        r = series_by_id[rid]
        if occurrence_date(r, number) < first_of_month:
            carry_over -= _signed(r)          # remove the scheduled occurrence
        if not o["geloescht"] and o["datum"] < first_of_month:
            carry_over += _signed(o)          # add the changed occurrence

    entries = [
        {**dict(t), "is_recurring": False}
        for t in transactions
        if month_of(t["datum"]) == month
    ]
    for r in recurring_for_month(recurring, month):
        number = occurrence_number(r, month)
        if (r["id"], number) not in overrides_by_key:
            entries.append({**dict(r), "datum": recurring_date(r, month), "number": number,
                            "is_recurring": True, "is_changed": False})
    for (rid, number), o in overrides_by_key.items():
        if not o["geloescht"] and month_of(o["datum"]) == month:
            entries.append({**dict(series_by_id[rid]), **{k: o[k] for k in _OVERRIDE_FIELDS},
                            "number": number, "is_recurring": True, "is_changed": True})
    entries.sort(key=lambda e: (e["datum"], e["typ"] != INCOME, e["beschreibung"].lower()))

    income = sum(e["betrag_cent"] for e in entries if e["typ"] == INCOME)
    expenses = sum(e["betrag_cent"] for e in entries if e["typ"] == EXPENSE)

    # Running balance at the end of each booking day (carry-over included)
    day_balances = {}
    balance = carry_over
    for e in entries:
        balance += _signed(e)
        day_balances[e["datum"]] = balance

    return {
        "month": month,
        "carry_over": carry_over,
        "income": income,
        "expenses": expenses,
        "available": carry_over + income - expenses,
        "entries": entries,
        "day_balances": day_balances,
    }


# --- Search ------------------------------------------------------------------------

def all_entries(transactions, recurring, overrides, last_date: str) -> list:
    """Every booking and every series occurrence up to `last_date`, newest first.

    Entries carry `is_recurring`; series ones also `number` (their `id` is the series id).
    """
    entries = [{**dict(t), "is_recurring": False} for t in transactions if t["datum"] <= last_date]
    for r in recurring:
        limit = None
        if not r["end_datum"]:
            months = month_index(month_of(last_date)) - _start_index(r)
            limit = max(months, 0) // r["intervall_monate"] + 1 + len(overrides)
        for e in all_occurrences(r, overrides, limit):
            if e["datum"] <= last_date:
                entries.append({**e, "is_recurring": True})
    entries.sort(key=lambda e: (e["datum"], e["id"]), reverse=True)
    return entries


def search_entries(entries, subs, query: str) -> list:
    """Entries whose description, category or note contains `query` (any capitalisation).

    A sub-booking of an entry counts as well. If only sub-bookings match, the entry is returned with
    their amount and `hit_subs` (their descriptions), because only that part was searched for.
    Without a query all entries are returned.
    """
    words = [w for w in query.casefold().split() if w]

    def hit(*texts):
        text = " ".join(t or "" for t in texts).casefold()
        return all(w in text for w in words)

    result = []
    for e in entries:
        if hit(e["beschreibung"], e["kategorie"], e["notiz"]):
            result.append({**e, "hit_subs": []})
            continue
        own = subs.get(("serie" if e["is_recurring"] else "buchung", e["id"]), [])
        found = [s for s in own if hit(s["beschreibung"], s["kategorie"], s["notiz"])]
        if found:
            result.append({**e, "betrag_cent": sum(s["betrag_cent"] for s in found),
                           "hit_subs": [s["beschreibung"] for s in found]})
    return result


# --- Budgets -----------------------------------------------------------------------

BUDGET_WARNING_PERCENT = 80


def budget_rows(cat_expenses, budgets):
    """Budget status per category for one month.

    `cat_expenses` comes from `category_totals(entries, EXPENSE)`, `budgets` are rows with
    `kategorie` and `betrag_cent`. Categories match regardless of capitalisation.
    Returns (with_budget, without_budget):
    - with_budget: [{kategorie, budget, spent, rest, percent, state}] with the fullest first;
      state is "ok", "warn" (from 80 %) or "over"
    - without_budget: [{kategorie, spent}] spending in categories that have no budget
    """
    spent: dict[str, int] = {}
    names: dict[str, str] = {}
    for c in cat_expenses:
        key = c["kategorie"].strip().casefold()
        spent[key] = spent.get(key, 0) + c["betrag_cent"]
        names.setdefault(key, c["kategorie"])
    budgeted = set()
    with_budget = []
    for b in budgets:
        key = b["kategorie"].strip().casefold()
        budgeted.add(key)
        used = spent.get(key, 0)
        percent = round(used / b["betrag_cent"] * 100)
        state = "over" if used > b["betrag_cent"] else "warn" if percent >= BUDGET_WARNING_PERCENT else "ok"
        with_budget.append({"kategorie": b["kategorie"], "budget": b["betrag_cent"], "spent": used,
                            "rest": b["betrag_cent"] - used, "percent": percent, "state": state})
    with_budget.sort(key=lambda r: (-r["percent"], r["kategorie"].casefold()))
    without = [{"kategorie": names[k], "spent": v} for k, v in spent.items() if k not in budgeted]
    without.sort(key=lambda r: (-r["spent"], r["kategorie"].casefold()))
    return with_budget, without


# --- Change history -----------------------------------------------------------------

CHANGE_LABELS = {
    "datum": "Datum", "beschreibung": "Beschreibung", "kategorie": "Kategorie", "notiz": "Notiz",
    "betrag_cent": "Betrag", "typ": "Art", "intervall_monate": "Rhythmus",
    "start_datum": "Startdatum", "end_datum": "Enddatum",
}


def _change_text(key, value) -> str:
    if value in (None, ""):
        return "–"
    if key == "betrag_cent":
        return format_eur(value)
    if key in ("datum", "start_datum", "end_datum"):
        return format_date(value)
    if key == "typ":
        return "Einnahme" if value == INCOME else "Ausgabe"
    if key == "intervall_monate":
        return rhythm_label(value)
    return str(value)


def changes(old: dict, new: dict) -> list[tuple[str, str, str]]:
    """[(label, old text, new text)] for every value that differs between two states."""
    return [(CHANGE_LABELS[k], _change_text(k, old.get(k)), _change_text(k, new.get(k)))
            for k in CHANGE_LABELS if k in old and k in new and old[k] != new[k]]
