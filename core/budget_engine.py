
import pandas as pd


def compute_weekly_necessities(
    budget_bills: pd.DataFrame | None,
    week_index_in_period: int = 1,
    weeks_in_period: int = 4,
) -> float:
    """
    Calculate total personal necessities due for a specific Monday-Sunday week
    within a period:
      - 'weekly': full amount every week
      - 'specific_week': full amount when week_of_period == week_index_in_period
      - 'per_period': amount split evenly across weeks_in_period
    """
    if budget_bills is None or budget_bills.empty:
        return 0.0

    df = budget_bills.copy()
    if "active" in df.columns:
        df = df[df["active"] == True]
    if df.empty:
        return 0.0

    safe_weeks = max(int(weeks_in_period), 1)
    total = 0.0

    for _, row in df.iterrows():
        amt = float(row.get("amount", 0.0) or 0.0)
        sched = str(row.get("schedule_type", "weekly")).strip().lower()
        wk_num = int(row.get("week_of_period", 1) or 1)

        if sched == "weekly":
            total += amt
        elif sched == "specific_week":
            if wk_num == int(week_index_in_period):
                total += amt
        elif sched == "per_period":
            total += amt / float(safe_weeks)
        else:
            total += amt

    return round(total, 2)


def evaluate_weekly_necessities(
    budget_bills: pd.DataFrame | None,
    week_index_in_period: int,
    weeks_in_period: int,
    actual_gross_income: float,
    actual_tax_set_aside: float,
    actual_business_writeoffs: float = 0.0,
) -> dict:
    """
    Compare weekly take-home spendable cash against weekly personal necessities.
    Positive budget_variance = Under Budget (surplus).
    Negative budget_variance = Over Budget (shortfall).
    """
    necessities = compute_weekly_necessities(
        budget_bills=budget_bills,
        week_index_in_period=week_index_in_period,
        weeks_in_period=weeks_in_period,
    )

    gross = float(actual_gross_income or 0.0)
    tax = float(actual_tax_set_aside or 0.0)
    biz_wo = float(actual_business_writeoffs or 0.0)

    spendable = gross - tax - biz_wo
    variance = spendable - necessities
    remaining_needed = max(0.0, (necessities + tax + biz_wo) - gross)

    return {
        "week_index": int(week_index_in_period),
        "necessities_target": round(necessities, 2),
        "actual_gross": round(gross, 2),
        "actual_tax": round(tax, 2),
        "actual_business_writeoffs": round(biz_wo, 2),
        "spendable_cash": round(spendable, 2),
        "budget_variance": round(variance, 2),
        "remaining_gross_needed": round(remaining_needed, 2),
    }


def summarize_period_budget(weekly_reports: list[dict]) -> dict:
    """Aggregate weekly budget evaluations across an entire period/month."""
    if not weekly_reports:
        return {
            "total_necessities": 0.0,
            "total_gross": 0.0,
            "total_tax": 0.0,
            "total_business_writeoffs": 0.0,
            "total_spendable": 0.0,
            "total_variance": 0.0,
            "total_remaining_needed": 0.0,
        }

    total_nec = sum(float(r.get("necessities_target", 0.0)) for r in weekly_reports)
    total_gross = sum(float(r.get("actual_gross", 0.0)) for r in weekly_reports)
    total_tax = sum(float(r.get("actual_tax", 0.0)) for r in weekly_reports)
    total_wo = sum(float(r.get("actual_business_writeoffs", 0.0)) for r in weekly_reports)
    total_spend = sum(float(r.get("spendable_cash", 0.0)) for r in weekly_reports)
    total_var = sum(float(r.get("budget_variance", 0.0)) for r in weekly_reports)
    total_rem = max(0.0, (total_nec + total_tax + total_wo) - total_gross)

    return {
        "total_necessities": round(total_nec, 2),
        "total_gross": round(total_gross, 2),
        "total_tax": round(total_tax, 2),
        "total_business_writeoffs": round(total_wo, 2),
        "total_spendable": round(total_spend, 2),
        "total_variance": round(total_var, 2),
        "total_remaining_needed": round(total_rem, 2),
    }
  
