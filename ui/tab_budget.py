from datetime import date, datetime, timedelta
from calendar import monthrange
import pandas as pd
import streamlit as st

from core.budget_engine import (
    evaluate_weekly_necessities,
    summarize_period_budget,
)
from core.tax_engine import calculate_tax_waterfall


def render_budget_tab(
    entries: pd.DataFrame,
    writeoffs: pd.DataFrame,
    budget_bills: pd.DataFrame,
    tax_profile: dict,
) -> None:
    """Render Phase 2 Tab: Weekly Necessities, Income Needed & Over/Under Budget Variance."""
    st.subheader("💰 Weekly Necessities & Budget Variance Report")
    st.caption(
        "Anchored to Monday–Sunday weeks so shifting calendar dates or 31-day months never throw off your bills. "
        "Positive variance = Under Budget (surplus); Negative variance = Over Budget (shortfall)."
    )

    if entries.empty:
        st.info("Log some entries first to see actual earnings vs. weekly necessities.")
        return

    months_available = sorted({(d.year, d.month) for d in entries["entry_date"]}, reverse=True)
    month_labels = [datetime(y, m, 1).strftime("%B %Y") for y, m in months_available]
    picked_label = st.selectbox("Select month window", month_labels, index=0, key="budget_month_select")
    picked_year, picked_month = months_available[month_labels.index(picked_label)]

    days_in_month = monthrange(picked_year, picked_month)[1]
    month_start_date = date(picked_year, picked_month, 1)
    month_end_date = date(picked_year, picked_month, days_in_month)

    month_df = entries[
        (entries["entry_date"].apply(lambda d: d.year) == picked_year)
        & (entries["entry_date"].apply(lambda d: d.month) == picked_month)
    ].copy()

    curr_date = month_start_date
    while curr_date.weekday() != 0:
        curr_date += timedelta(days=1)

    weeks_in_month: list[date] = []
    while curr_date.month == picked_month:
        weeks_in_month.append(curr_date)
        curr_date += timedelta(days=7)

    total_weeks_count = max(len(weeks_in_month), 1)
    weekly_reports: list[dict] = []

    for wk_idx, wk_start in enumerate(weeks_in_month, start=1):
        wk_end = wk_start + timedelta(days=6)
        in_month_start = max(wk_start, month_start_date)
        in_month_end = min(wk_end, month_end_date)
        days_in_bucket = (in_month_end - in_month_start).days + 1
        wk_fraction = days_in_bucket / 7.0

        wk_df = month_df[month_df["week_start"] == wk_start]
        wk_biz = wk_df[wk_df["entry_type"] == "Business"]

        wk_gross = float(wk_biz["income"].sum()) if not wk_biz.empty else 0.0
        wk_mileage_ded = float(wk_biz["mileage_ded"].sum()) if not wk_biz.empty else 0.0

        wk_biz_wo = 0.0
        if writeoffs is not None and not writeoffs.empty:
            active_wo = writeoffs[writeoffs["active"] == True]
            for _, w in active_wo.iterrows():
                amt = float(w["amount"])
                freq = str(w["frequency"]).lower()
                wk_biz_wo += amt * ((days_in_bucket / float(days_in_month)) if freq == "monthly" else wk_fraction)

        wk_net_profit = wk_gross - wk_mileage_ded - wk_biz_wo
        wk_tax = calculate_tax_waterfall(
            period_net_profit=wk_net_profit,
            weeks_in_period=wk_fraction,
            state_code=tax_profile.get("state_code", "OH"),
            state_rate_override=tax_profile.get("state_rate_override"),
            city_rate=tax_profile.get("city_rate", 0.025),
            filing_status=tax_profile.get("filing_status", "Married Filing Jointly"),
            children_under_17=tax_profile.get("children_under_17", 0),
            other_dependents=tax_profile.get("other_dependents", 0),
            other_household_income=tax_profile.get("other_household_income", 0.0),
        )["total_tax"]

        wk_eval = evaluate_weekly_necessities(
            budget_bills=budget_bills,
            week_index_in_period=wk_idx,
            weeks_in_period=total_weeks_count,
            actual_gross_income=wk_gross,
            actual_tax_set_aside=wk_tax,
            actual_business_writeoffs=wk_biz_wo,
        )
        wk_eval["week_label"] = f"Wk {wk_idx} ({wk_start.strftime('%b %d')}–{wk_end.strftime('%b %d')})"
        weekly_reports.append(wk_eval)

    period_summary = summarize_period_budget(weekly_reports)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Necessities Target", f"${period_summary['total_necessities']:,.2f}")
    m2.metric("Actual Gross Earned", f"${period_summary['total_gross']:,.2f}")
    m3.metric("Net Spendable Cash", f"${period_summary['total_spendable']:,.2f}")
    m4.metric(
        "Budget Variance",
        f"${period_summary['total_variance']:+,.2f}",
        delta="Under Budget" if period_summary["total_variance"] >= 0 else "Over Budget",
    )

    st.divider()
    st.subheader(f"📊 {picked_label} — Week-by-Week Budget Breakdown")

    table_rows = []
    for r in weekly_reports:
        var_val = r["budget_variance"]
        status_label = "✅ Under Budget" if var_val >= 0 else "⚠️ Over Budget"
        table_rows.append(
            {
                "Week": r["week_label"],
                "Necessities": f"${r['necessities_target']:,.2f}",
                "Gross Earned": f"${r['actual_gross']:,.2f}",
                "Est. Tax": f"-${r['actual_tax']:,.2f}",
                "Spendable Cash": f"${r['spendable_cash']:,.2f}",
                "Variance": f"${var_val:+,.2f}",
                "Status": status_label,
                "Still Needed": f"${r['remaining_gross_needed']:,.2f}",
            }
        )

    st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)

    with st.expander("📋 How Weekly Necessities & Variance Are Computed"):
        st.markdown(
            "- **Weekly Necessities:** Sums active `weekly` bills, bills scheduled for that `week_of_period` (1–4), and `per_period` bills split evenly across weeks in the period.\n"
            "- **Spendable Cash:** `Actual Gross Income − Est. Tax Set-Aside − Active Business Write-offs`.\n"
            "- **Budget Variance:** `Spendable Cash − Weekly Necessities` (positive means surplus / under budget; negative means shortfall / over budget).\n"
            "- **Still Needed:** Remaining gross earnings required in that week to clear necessities plus taxes and business write-offs."
        )
