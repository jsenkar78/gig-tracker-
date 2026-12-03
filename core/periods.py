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


def get_period_info(d: date, anchor_monday: date | None = None) -> dict:
    """
    Map any date to a Monday-anchored 4-week (28-day) period so every period
    has an exact, consistent Monday–Sunday structure without mid-week splits.
    """
    wk_start = get_monday_of_week(d)
    anchor = get_monday_of_week(anchor_monday) if anchor_monday else date(d.year, 1, 5)
    if anchor > wk_start:
        anchor = get_monday_of_week(date(d.year - 1, 1, 5))

    weeks_since_anchor = (wk_start - anchor).days // 7
    period_index = (weeks_since_anchor // 4) + 1
    week_of_period = (weeks_since_anchor % 4) + 1

    period_start = anchor + timedelta(days=(period_index - 1) * 28)
    period_end = period_start + timedelta(days=27)

    return {
        "period_index": period_index,
        "period_start": period_start,
        "period_end": period_end,
        "week_of_period": week_of_period,
        "week_start": wk_start,
        "week_end": wk_start + timedelta(days=6),
    }


def list_mondays_in_range(start_date: date, end_date: date) -> list[date]:
    """Return all Monday week-start dates overlapping [start_date, end_date]."""
    curr = get_monday_of_week(start_date)
    end_mon = get_monday_of_week(end_date)
    mondays: list[date] = []
    while curr <= end_mon:
        mondays.append(curr)
        curr += timedelta(days=7)
    return mondays
  
