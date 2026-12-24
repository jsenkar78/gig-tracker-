from __future__ import annotations

from datetime import date, timedelta
import math
import pandas as pd


def _to_date(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, errors="coerce").dt.date


def _pick_hours_column(df: pd.DataFrame, preferred: str = "hours") -> str | None:
    for col in ("wall_hours", "online_hours", preferred, "active_hours"):
        if col in df.columns:
            return col
    return None


def compute_rolling_baseline(
    shifts_df: pd.DataFrame | None,
    date_col: str = "date",
    hours_col: str = "hours",
    earnings_col: str = "amount",
    break_col: str = "break_hours",
    lookback_days: int = 28,
    today: date | None = None,
) -> dict:
    today = today or date.today()
    fallback = {
        "has_data": False,
        "hours_source": "default",
        "days_per_week": 5.0,
        "hours_per_shift": 6.5,
        "avg_per_shift": 0.0,
        "avg_per_hour": 0.0,
        "shifts_logged": 0,
    }
    if shifts_df is None or shifts_df.empty or not {date_col, earnings_col}.issubset(shifts_df.columns):
        return fallback

    df = shifts_df.copy()
    resolved_hours_col = _pick_hours_column(df, preferred=hours_col)
    df["_d"] = _to_date(df[date_col])
    df["_amt"] = pd.to_numeric(df[earnings_col], errors="coerce").fillna(0.0)
    raw_hrs = pd.to_numeric(df[resolved_hours_col], errors="coerce").fillna(0.0) if resolved_hours_col else pd.Series(0.0, index=df.index)
    breaks = pd.to_numeric(df[break_col], errors="coerce").fillna(0.0).clip(lower=0.0) if break_col in df.columns else pd.Series(0.0, index=df.index)
    df["_hrs"] = (raw_hrs - breaks).clip(lower=0.0)

    cutoff = today - timedelta(days=lookback_days)
    recent = df[(df["_d"].notna()) & (df["_d"] >= cutoff) & (df["_d"] <= today)]
    if recent.empty:
        return fallback

    daily = recent.groupby("_d", as_index=False).agg(amt=("_amt", "sum"), hrs=("_hrs", "sum"))
    daily = daily[(daily["amt"] > 0) | (daily["hrs"] > 0)]
    if daily.empty:
        return fallback

    span_days = max(7, (today - daily["_d"].min()).days + 1)
    weeks_observed = min(lookback_days, span_days) / 7.0
    days_per_week = min(7.0, max(1.0, len(daily) / max(1.0, weeks_observed)))
    hrs_sum = float(daily["hrs"].sum())
    amt_sum = float(daily["amt"].sum())
    hrs_per_shift = (hrs_sum / len(daily)) if hrs_sum > 0 else 6.5

    return {
        "has_data": True,
        "hours_source": resolved_hours_col or "none",
        "days_per_week": round(days_per_week, 1),
        "hours_per_shift": round(hrs_per_shift, 2),
        "avg_per_shift": round(amt_sum / len(daily), 2),
        "avg_per_hour": round(amt_sum / hrs_sum, 2) if hrs_sum > 0 else 0.0,
        "shifts_logged": int(len(daily)),
    }


def build_shift_scenarios(
    remaining_to_earn: float,
    period_start: date,
    period_end: date,
    baseline: dict,
    today: date | None = None,
) -> pd.DataFrame:
    today = today or date.today()
    eff_start = max(today, period_start)
    days_left = max(0, (period_end - eff_start).days + 1)
    remaining = max(0.0, float(remaining_to_earn))
    hrs_per_shift = float(baseline.get("hours_per_shift") or 6.5)
    roll_dpw = float(baseline.get("days_per_week") or 5.0)

    options = [
        ("5 days/wk", 5.0),
        ("6 days/wk", 6.0),
        ("7 days/wk", 7.0),
        (f"Rolling Avg ({roll_dpw:.1f}/wk)", roll_dpw),
    ]

    rows = []
    for label, dpw in options:
        est_shifts = max(1, math.ceil(days_left * (dpw / 7.0))) if days_left > 0 else 0
        per_shift = (remaining / est_shifts) if (est_shifts > 0 and remaining > 0) else 0.0
        per_hour = (per_shift / hrs_per_shift) if hrs_per_shift > 0 else 0.0
        rows.append({
            "Schedule": label,
            "Est. Shifts Left": est_shifts,
            "Target / Shift": round(per_shift, 2),
            "Implied $/hr": round(per_hour, 2),
            "Est. Hours / Shift": round(hrs_per_shift, 1),
        })
    return pd.DataFrame(rows)


def build_weekly_rolling_plan(
    week_ranges: list[tuple[date, date]],
    weekly_earned_map: dict[int, float],
    period_budget: float,
    days_per_week: float = 5.0,
    today: date | None = None,
) -> pd.DataFrame:
    today = today or date.today()
    if not week_ranges:
        return pd.DataFrame()

    benchmark_per_week = float(period_budget) / len(week_ranges)
    total_earned = sum(float(v) for v in weekly_earned_map.values())
    remaining_global = max(0.0, float(period_budget) - total_earned)

    open_week_indices = [i for i, (_, we) in enumerate(week_ranges, 1) if we >= today]
    per_open_week = (remaining_global / len(open_week_indices)) if open_week_indices else 0.0

    rows = []
    for idx, (ws, we) in enumerate(week_ranges, 1):
        earned = round(float(weekly_earned_map.get(idx, 0.0)), 2)
        if we < today:
            status = "Closed"
            rolling_target = 0.0
            left = 0.0
            shifts_left = 0
            per_shift = 0.0
            pace = "On/Ahead" if earned >= benchmark_per_week * 0.98 else "Behind"
        else:
            status = "Current" if ws <= today <= we else "Upcoming"
            rolling_target = round(per_open_week, 2)
            left = round(max(0.0, rolling_target - earned), 2) if status == "Current" else rolling_target
            eff_start = max(today, ws)
            d_left = max(1, (we - eff_start).days + 1)
            shifts_left = max(1, math.ceil(d_left * (days_per_week / 7.0)))
            per_shift = round(left / shifts_left, 2) if shifts_left > 0 else 0.0
            pace = "Tracking" if status == "Current" else "Open"

        rows.append({
            "Week": f"Wk {idx} ({ws.strftime('%b %d')}–{we.strftime('%b %d')})",
            "Status": status,
            "Pace": pace,
            "Earned": earned,
            "Rolling Target": rolling_target,
            "Left in Wk": left,
            "Est. Shifts": shifts_left,
            "Target / Shift": per_shift,
        })
    return pd.DataFrame(rows)
