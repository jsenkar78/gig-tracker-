from calendar import monthrange
from datetime import date, datetime, timedelta
import pandas as pd


def resolved_due_date_in_month(year: int, month: int, due_day: int) -> date:
    """Resolve due_day (1-31) to a valid date in (year, month), clamping e.g. 30 -> Feb 28."""
    last_day = monthrange(year, month)[1]
    safe_day = max(1, min(int(due_day), last_day))
    return date(year, month, safe_day)


def monday_of_week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _parse_date(val) -> date | None:
    """Convert pandas Timestamps/NaT, strings, or dates into a plain date or None."""
    if val is None:
        return None
    try:
        if pd.isna(val):
            return None
    except Exception:
        pass
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError:
            pass
    try:
        ts = pd.to_datetime(val, errors="coerce")
        if pd.notna(ts):
            return ts.date()
    except Exception:
        pass
    return None


def compute_weekly_necessities_target(
    budget_bills: pd.DataFrame,
    week_index_in_period: int = 1,
    weeks_in_period: int = 4,
    week_start: date | None = None,
    year: int | None = None,
    month: int | None = None,
) -> float:
    """Calculate total budgeted target for a specific Monday-Sunday week."""
    if budget_bills is None or budget_bills.empty:
        return 0.0

    active = budget_bills[budget_bills["active"] == True].copy()
    if active.empty:
        return 0.0

    wk_start = _parse_date(week_start)
    if wk_start is None and year is not None and month is not None:
        first_day = date(year, month, 1)
        while first_day.weekday() != 0:
            first_day += timedelta(days=1)
        wk_start = first_day + timedelta(days=7 * (week_index_in_period - 1))

    wk_end = (wk_start + timedelta(days=6)) if wk_start is not None else None

    total = 0.0
    for _, row in active.iterrows():
        amt = float(row["amount"])
        sched = str(row.get("schedule_type", "weekly")).strip().lower()
        eff_start = _parse_date(row.get("effective_start"))
        eff_end = _parse_date(row.get("effective_end"))

        if sched == "monthly_due_day" and year is not None and month is not None and wk_start is not None:
            due_day = int(row.get("due_day", 1) or 1)
            actual_due = resolved_due_date_in_month(year, month, due_day)
            if eff_start is not None and actual_due < eff_start:
                continue
            if eff_end is not None and actual_due > eff_end:
                continue
            if monday_of_week(actual_due) == wk_start:
                total += amt
        else:
            if wk_start is not None and wk_end is not None:
                if eff_start is not None and wk_end < eff_start:
                    continue
                if eff_end is not None and wk_start > eff_end:
                    continue

            if sched == "weekly":
                total += amt
            elif sched == "specific_week":
                if int(row.get("week_of_period", 1)) == week_index_in_period:
                    total += amt
            elif sched == "per_period":
                total += amt / max(int(weeks_in_period), 1)
            else:
                total += amt

    return round(total, 2)


def evaluate_weekly_necessities(
    budget_bills: pd.DataFrame,
    week_index_in_period: int,
    weeks_in_period: int,
    actual_gross_income: float,
    actual_tax_set_aside: float,
    actual_personal_expenses: float = 0.0,
    week_start: date | None = None,
    year: int | None = None,
    month: int | None = None,
) -> dict:
    """Evaluate weekly budget target vs. actual logged expenses."""
    target = compute_weekly_necessities_target(
        budget_bills=budget_bills,
        week_index_in_period=week_index_in_period,
        weeks_in_period=weeks_in_period,
        week_start=week_start,
        year=year,
        month=month,
    )
    budget_variance = round(target - actual_personal_expenses, 2)
    net_cash_after_outflow = round(actual_gross_income - actual_tax_set_aside - actual_personal_expenses, 2)
    return {
        "necessities_target": target,
        "actual_spent": round(actual_personal_expenses, 2),
        "budget_variance": budget_variance,
        "actual_gross": round(actual_gross_income, 2),
        "actual_tax": round(actual_tax_set_aside, 2),
        "net_cash_after_outflow": net_cash_after_outflow,
        "shortfall": round(max(0.0, actual_personal_expenses - target), 2),
    }


def summarize_period_budget(weekly_reports: list[dict]) -> dict:
    """Aggregate weekly budget vs. actual evaluations into period totals."""
    tot_target = sum(r["necessities_target"] for r in weekly_reports)
    tot_spent = sum(r["actual_spent"] for r in weekly_reports)
    tot_gross = sum(r["actual_gross"] for r in weekly_reports)
    tot_tax = sum(r["actual_tax"] for r in weekly_reports)
    tot_var = sum(r["budget_variance"] for r in weekly_reports)
    tot_net = sum(r["net_cash_after_outflow"] for r in weekly_reports)
    return {
        "total_necessities": round(tot_target, 2),
        "total_actual_spent": round(tot_spent, 2),
        "total_variance": round(tot_var, 2),
        "total_gross": round(tot_gross, 2),
        "total_tax": round(tot_tax, 2),
        "total_net_cash": round(tot_net, 2),
    }
