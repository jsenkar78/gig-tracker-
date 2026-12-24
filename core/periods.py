from datetime import date, timedelta


def get_monday_of_week(d: date) -> date:
    """Return the Monday (start of the Monday–Sunday work week) for any date."""
    return d - timedelta(days=d.weekday())


def get_sunday_of_week(d: date) -> date:
    """Return the Sunday (end of the Monday–Sunday work week) for any date."""
    return get_monday_of_week(d) + timedelta(days=6)


def get_week_bounds(d: date) -> tuple[date, date]:
    """Return (monday_start, sunday_end) for any date."""
    wk_start = get_monday_of_week(d)
    return wk_start, wk_start + timedelta(days=6)


def get_period_key(d: date) -> tuple[int, int]:
    """
    Monday-Anchor Period Rule:
    Every Monday–Sunday week belongs to the (year, month) period containing its Monday.
    Example: Mon Nov 30, 2026 -> (2026, 11) (Period 11).
             Mon Dec 7, 2026  -> (2026, 12) (Period 12).
    """
    wk_start = get_monday_of_week(d)
    return (wk_start.year, wk_start.month)


def list_period_weeks(year: int, month: int) -> list[date]:
    """Return all Monday week-start dates whose Monday falls inside calendar (year, month)."""
    d = date(year, month, 1)
    # Advance to the first Monday in the month
    while d.weekday() != 0:
        d += timedelta(days=1)

    mondays: list[date] = []
    while d.month == month:
        mondays.append(d)
        d += timedelta(days=7)
    return mondays


def get_period_bounds(year: int, month: int) -> tuple[date, date]:
    """Return (first_monday, last_sunday) for the Monday-anchored period."""
    weeks = list_period_weeks(year, month)
    if not weeks:
        start = date(year, month, 1)
        return start, start
    return weeks[0], weeks[-1] + timedelta(days=6)


def format_period_label(year: int, month: int) -> str:
    """Human-readable label, e.g. 'Period 12 · 2026 (Dec 07–Jan 03, 4 wks)'."""
    weeks = list_period_weeks(year, month)
    p_start, p_end = get_period_bounds(year, month)
    return (
        f"Period {month} · {year} "
        f"({p_start.strftime('%b %d')}–{p_end.strftime('%b %d')}, {len(weeks)} wks)"
    )


def list_mondays_in_range(start_date: date, end_date: date) -> list[date]:
    """Return all Monday week-start dates overlapping [start_date, end_date]."""
    curr = get_monday_of_week(start_date)
    end_mon = get_monday_of_week(end_date)
    mondays: list[date] = []
    while curr <= end_mon:
        mondays.append(curr)
        curr += timedelta(days=7)
    return mondays
