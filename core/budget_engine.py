from calendar import monthrange
from datetime import date, datetime, timedelta
import pandas as pd

from core.periods import list_period_weeks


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


def _months_touched_by_week(wk_start: date) -> list[tuple[int, int]]:
    wk_end = wk_start + timedelta(days=6)
    months: list[tuple[int, int]] = []
    cur = wk_start
    while cur <= wk_end:
        ym = (cur.year, cur.month)
        if ym not in months:
            months.append(ym)
        cur += timedelta(days=1)
    return months


def category_budget_map_for_week(
    budget_bills: pd.DataFrame,
    wk_start: date,
    wk_idx: int = 1,
    weeks_in_period: int = 4,
) -> dict[tuple[str, str], float]:
    """Return {(category, subcategory): amount} for ALL bills due inside [wk_start, wk_start + 6]."""
    out: dict[tuple[str, str], float] = {}
    if budget_bills is None or budget_bills.empty:
        return out

    active = budget_bills[budget_bills["active"] == True].copy()
    if active.empty:
        return out

    wk_end = wk_start + timedelta(days=6)
    touched_months = _months_touched_by_week(wk_start)

    for _, row in active.iterrows():
        cat = str(row.get("category", "Uncategorized") or "Uncategorized").strip()
        sub = str(row.get("subcategory_name", row.get("name", "General")) or "General").strip()
        amt = float(row["amount"])
        sched = str(row.get("schedule_type", "weekly")).strip().lower()
        eff_start = _parse_date(row.get("effective_start"))
        eff_end = _parse_date(row.get("effective_end"))

        applies = 0.0
        if sched == "monthly_due_day":
            due_day = int(row.get("due_day", 1) or 1)
            for y_m, m_m in touched_months:
                actual_due = resolved_due_date_in_month(y_m, m_m, due_day)
                if wk_start <= actual_due <= wk_end:
                    if (eff_start is None or actual_due >= eff_start) and (
                        eff_end is None or actual_due <= eff_end
                    ):
                        applies += amt
        else:
            if (eff_start is None or wk_end >= eff_start) and (eff_end is None or wk_start <= eff_end):
                if sched == "weekly":
                    applies = amt
                elif sched == "specific_week":
                    if int(row.get("week_of_period", 1)) == wk_idx:
                        applies = amt
                elif sched == "per_period":
                    applies = amt / max(int(weeks_in_period), 1)
                else:
                    applies = amt

        if applies > 0:
            key = (cat, sub)
            out[key] = round(out.get(key, 0.0) + applies, 2)
    return out


def category_budget_map_for_month(budget_bills: pd.DataFrame, year: int, month: int) -> dict[tuple[str, str], float]:
    """Return {(category, subcategory): amount} for a calendar (year, month) without double-counting."""
    out: dict[tuple[str, str], float] = {}
    if budget_bills is None or budget_bills.empty:
        return out

    active = budget_bills[budget_bills["active"] == True].copy()
    if active.empty:
        return out

    month_start = date(year, month, 1)
    month_end = date(year, month, monthrange(year, month)[1])
    period_weeks = list_period_weeks(year, month)
    weeks_in_period = max(len(period_weeks), 1)

    for _, row in active.iterrows():
        cat = str(row.get("category", "Uncategorized") or "Uncategorized").strip()
        sub = str(row.get("subcategory_name", row.get("name", "General")) or "General").strip()
        amt = float(row["amount"])
        sched = str(row.get("schedule_type", "weekly")).strip().lower()
        eff_start = _parse_date(row.get("effective_start"))
        eff_end = _parse_date(row.get("effective_end"))

        applies = 0.0
        if sched == "monthly_due_day":
            due_day = int(row.get("due_day", 1) or 1)
            actual_due = resolved_due_date_in_month(year, month, due_day)
            if (eff_start is None or actual_due >= eff_start) and (
                eff_end is None or actual_due <= eff_end
            ):
                applies = amt
        elif sched == "per_period":
            if (eff_start is None or month_end >= eff_start) and (eff_end is None or month_start <= eff_end):
                applies = amt
        else:
            for wk_idx, wk_start in enumerate(period_weeks, start=1):
                wk_end = wk_start + timedelta(days=6)
                if eff_start is not None and wk_end < eff_start:
                    continue
                if eff_end is not None and wk_start > eff_end:
                    continue
                if sched == "weekly":
                    applies += amt
                elif sched == "specific_week":
                    if int(row.get("week_of_period", 1)) == wk_idx:
                        applies += amt
                else:
                    applies += amt / weeks_in_period

        if applies > 0:
            key = (cat, sub)
            out[key] = round(out.get(key, 0.0) + applies, 2)
    return out


def compute_monthly_budget_target(budget_bills: pd.DataFrame, year: int, month: int) -> float:
    """Calculate total budgeted target for a calendar (year, month)."""
    bmap = category_budget_map_for_month(budget_bills=budget_bills, year=year, month=month)
    return round(sum(bmap.values()), 2)


def compute_weekly_necessities_target(
    budget_bills: pd.DataFrame,
    week_index_in_period: int = 1,
    weeks_in_period: int = 4,
    week_start: date | None = None,
    year: int | None = None,
    month: int | None = None,
) -> float:
    """Calculate total budgeted target for a specific Monday-Sunday week (cross-month safe)."""
    wk_start = _parse_date(week_start)
    if wk_start is None and year is not None and month is not None:
        first_day = date(year, month, 1)
        while first_day.weekday() != 0:
            first_day += timedelta(days=1)
        wk_start = first_day + timedelta(days=7 * (week_index_in_period - 1))
    if wk_start is None:
        return 0.0
    bmap = category_budget_map_for_week(
        budget_bills=budget_bills,
        wk_start=wk_start,
        wk_idx=week_index_in_period,
        weeks_in_period=weeks_in_period,
    )
    return round(sum(bmap.values()), 2)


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
    """Evaluate weekly budget target vs. actual logged expenses & income."""
    target = compute_weekly_necessities_target(
        budget_bills=budget_bills,
        week_index_in_period=week_index_in_period,
        weeks_in_period=weeks_in_period,
        week_start=week_start,
        year=year,
        month=month,
    )
    budget_variance = round(target - actual_personal_expenses, 2)
    remaining_to_earn = round(max(0.0, target - actual_gross_income), 2)
    net_cash_after_outflow = round(actual_gross_income - actual_tax_set_aside - actual_personal_expenses, 2)
    return {
        "necessities_target": target,
        "actual_spent": round(actual_personal_expenses, 2),
        "budget_variance": budget_variance,
        "actual_gross": round(actual_gross_income, 2),
        "remaining_to_earn": remaining_to_earn,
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
        "remaining_to_earn": round(max(0.0, tot_target - tot_gross), 2),
    }
