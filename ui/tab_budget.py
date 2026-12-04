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
    personal_expenses: pd.DataFrame | None = None,
) -> None:
    """Render Budget vs. Actual Spending Report & Category -> Subcategory Drill-Down."""
    st.subheader("💰 Budget vs. Actual Spending & Variance Report")
    st.caption(
        "Anchored to Monday–Sunday weeks. Compares your budgeted targets against actual logged spending. "
        "Positive variance = Under Budget (surplus); Negative variance = Over Budget (shortfall)."
    )

    exp_df = personal_expenses if personal_expenses is not None else pd.DataFrame()
    if entries.empty and exp_df.empty:
        st.info("Log entries or expenses first to view budget vs. actual variance.")
        return

    date_pool: list[date] = []
    if not entries.empty and "entry_date" in entries.columns:
        date_pool.extend(entries["entry_date"].tolist())
    if not exp_df.empty and "expense_date" in exp_df.columns:
        date_pool.extend(exp_df["expense_date"].tolist())

    months_available = sorted({(d.year, d.month) for d in date_pool}, reverse=True)
    month_labels = [datetime(y, m, 1).strftime("%B %Y") for y, m in months_available]
    picked_label = st.selectbox("Select month window", month_labels, index=0, key="budget_month_select")
    picked_year, picked_month = months_available[month_labels.index(picked_label)]

    days_in_month = monthrange(picked_year, picked_month)[1]
    month_start_date = date(picked_year, picked_month, 1)
    month_end_date = date(picked_year, picked_month, days_in_month)

    month_df = (
        entries[
            (entries["entry_date"].apply(lambda d: d.year) == picked_year)
            & (entries["entry_date"].apply(lambda d: d.month) == picked_month)
        ].copy()
        if not entries.empty
        else pd.DataFrame()
    )

    month_exp = (
        exp_df[
            (exp_df["expense_date"].apply(lambda d: d.year) == picked_year)
            & (exp_df["expense_date"].apply(lambda d: d.month) == picked_month)
        ].copy()
        if not exp_df.empty
        else pd.DataFrame()
    )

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

        wk_gross = 0.0
        wk_net_profit = 0.0
        if not month_df.empty:
            wk_df = month_df[month_df["week_start"] == wk_start]
            wk_biz = wk_df[wk_df["entry_type"] == "Business"]
            wk_gross = float(wk_biz["income"].sum()) if not wk_biz.empty else 0.0
            wk_mileage_ded = float(wk_biz["mileage_ded"].sum()) if not wk_biz.empty else 0.0

            wk_biz_wo = 0.0
            if writeoffs is not None and not writeoffs.empty:
                active_wo = writeoffs[writeoffs["active"] == True]
                for _, w in active_wo.iterrows():
                    amt = float(w["amount"])
                    freq = str(w["frequency"]).strip().lower()
                    if freq == "monthly":
                        wk_biz_wo += amt * (days_in_bucket / float(days_in_month))
                    elif freq == "one_time":
                        w_dt = w.get("writeoff_date")
                        if isinstance(w_dt, date) and in_month_start <= w_dt <= in_month_end:
                            wk_biz_wo += amt
                    else:
                        wk_biz_wo += amt * wk_fraction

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

        wk_spent = (
            float(month_exp[month_exp["week_start"] == wk_start]["amount"].sum())
            if not month_exp.empty
            else 0.0
        )

        wk_eval = evaluate_weekly_necessities(
            budget_bills=budget_bills,
            week_index_in_period=wk_idx,
            weeks_in_period=total_weeks_count,
            actual_gross_income=wk_gross,
            actual_tax_set_aside=wk_tax,
            actual_personal_expenses=wk_spent,
        )
        wk_eval["week_label"] = f"Wk {wk_idx} ({wk_start.strftime('%b %d')}–{wk_end.strftime('%b %d')})"
        weekly_reports.append(wk_eval)

    period_summary = summarize_period_budget(weekly_reports)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Budgeted Target", f"${period_summary['total_necessities']:,.2f}")
    m2.metric("Actual Spent", f"${period_summary['total_actual_spent']:,.2f}")
    m3.metric("Gross Earned", f"${period_summary['total_gross']:,.2f}")
    m4.metric(
        "Budget vs. Actual",
        f"${period_summary['total_variance']:+,.2f}",
        delta="Under Budget" if period_summary["total_variance"] >= 0 else "Over Budget",
    )

    st.divider()
    st.subheader(f"📊 {picked_label} — Week-by-Week Budget vs. Actual")

    table_rows = []
    for r in weekly_reports:
        var_val = r["budget_variance"]
        status_label = "✅ Under Budget" if var_val >= 0 else "⚠️ Over Budget"
        table_rows.append(
            {
                "Week": r["week_label"],
                "Budgeted": f"${r['necessities_target']:,.2f}",
                "Actual Spent": f"${r['actual_spent']:,.2f}",
                "Variance": f"${var_val:+,.2f}",
                "Status": status_label,
                "Gross Earned": f"${r['actual_gross']:,.2f}",
                "Est. Tax": f"-${r['actual_tax']:,.2f}",
                "Net Cash Left": f"${r['net_cash_after_outflow']:+,.2f}",
            }
        )

    st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)

    st.divider()
    st.subheader(f"🗂️ {picked_label} — Spending by Category & Subcategory")
    if month_exp.empty:
        st.info("No expenses logged for this month yet. Add expenses in the ➕ tab.")
    else:
        cat_summary = (
            month_exp.groupby(["category_name", "subcategory_name"], as_index=False)["amount"]
            .sum()
            .sort_values(["category_name", "amount"], ascending=[True, False])
        )
        cat_totals = (
            cat_summary.groupby("category_name", as_index=False)["amount"]
            .sum()
            .sort_values("amount", ascending=False)
        )

        st.markdown("#### Main Category Totals")
        st.dataframe(
            cat_totals.rename(columns={"category_name": "Main Category", "amount": "Total Spent"}).style.format(
                {"Total Spent": "${:,.2f}"}
            ),
            use_container_width=True,
            hide_index=True,
        )

        st.markdown("#### Subcategory Breakdown")
        st.dataframe(
            cat_summary.rename(
                columns={
                    "category_name": "Main Category",
                    "subcategory_name": "Subcategory",
                    "amount": "Spent",
                }
            ).style.format({"Spent": "${:,.2f}"}),
            use_container_width=True,
            hide_index=True,
        ) 
            st.divider()
    st.subheader(f"📅 {picked_year} Full-Year / Year-to-Date Roll-Up")

    yr_entries = (
        entries[entries["entry_date"].apply(lambda d: d.year) == picked_year].copy()
        if not entries.empty
        else pd.DataFrame()
    )
    yr_exp = (
        exp_df[exp_df["expense_date"].apply(lambda d: d.year) == picked_year].copy()
        if not exp_df.empty
        else pd.DataFrame()
    )

    yr_biz = yr_entries[yr_entries["entry_type"] == "Business"] if not yr_entries.empty else pd.DataFrame()
    yr_gross = float(yr_biz["income"].sum()) if not yr_biz.empty else 0.0
    yr_miles = float(yr_biz["miles"].sum()) if not yr_biz.empty else 0.0
    yr_mileage_ded = float(yr_biz["mileage_ded"].sum()) if not yr_biz.empty else 0.0
    yr_spent = float(yr_exp["amount"].sum()) if not yr_exp.empty else 0.0

    # Active recurring write-offs annualized/pro-rated or one-time items in picked_year
    yr_wo_total = 0.0
    if writeoffs is not None and not writeoffs.empty:
        active_wo = writeoffs[writeoffs["active"] == True]
        for _, w in active_wo.iterrows():
            amt = float(w["amount"])
            freq = str(w["frequency"]).strip().lower()
            if freq == "monthly":
                yr_wo_total += amt * 12.0
            elif freq == "weekly":
                yr_wo_total += amt * 52.0
            elif freq == "one_time":
                w_dt = w.get("writeoff_date")
                if isinstance(w_dt, date) and w_dt.year == picked_year:
                    yr_wo_total += amt

    yr_net_profit = yr_gross - yr_mileage_ded - yr_wo_total
    yr_tax_est = calculate_tax_waterfall(
        period_net_profit=yr_net_profit,
        weeks_in_period=52.0,
        state_code=tax_profile.get("state_code", "OH"),
        state_rate_override=tax_profile.get("state_rate_override"),
        city_rate=tax_profile.get("city_rate", 0.025),
        filing_status=tax_profile.get("filing_status", "Married Filing Jointly"),
        children_under_17=tax_profile.get("children_under_17", 0),
        other_dependents=tax_profile.get("other_dependents", 0),
        other_household_income=tax_profile.get("other_household_income", 0.0),
    )["total_tax"]

    y1, y2, y3, y4 = st.columns(4)
    y1.metric(f"{picked_year} Gross Income", f"${yr_gross:,.2f}")
    y2.metric(f"{picked_year} Business Miles", f"{yr_miles:,.1f} mi")
    y3.metric(f"{picked_year} Logged Expenses", f"${yr_spent:,.2f}")
    y4.metric(f"{picked_year} Est. Total Tax", f"${yr_tax_est:,.2f}")

    monthly_rows = []
    for m in range(1, 13):
        m_biz = yr_biz[yr_biz["entry_date"].apply(lambda d: d.month) == m] if not yr_biz.empty else pd.DataFrame()
        m_e = yr_exp[yr_exp["expense_date"].apply(lambda d: d.month) == m] if not yr_exp.empty else pd.DataFrame()
        m_gross = float(m_biz["income"].sum()) if not m_biz.empty else 0.0
        m_miles = float(m_biz["miles"].sum()) if not m_biz.empty else 0.0
        m_ded = float(m_biz["mileage_ded"].sum()) if not m_biz.empty else 0.0
        m_spend = float(m_e["amount"].sum()) if not m_e.empty else 0.0
        if m_gross > 0 or m_miles > 0 or m_spend > 0:
            monthly_rows.append(
                {
                    "Month": datetime(picked_year, m, 1).strftime("%B"),
                    "Gross Income": m_gross,
                    "Biz Miles": m_miles,
                    "Mileage Ded.": m_ded,
                    "Logged Expenses": m_spend,
                }
            )

    if monthly_rows:
        st.dataframe(
            pd.DataFrame(monthly_rows).style.format(
                {
                    "Gross Income": "${:,.2f}",
                    "Biz Miles": "{:,.1f}",
                    "Mileage Ded.": "${:,.2f}",
                    "Logged Expenses": "${:,.2f}",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )
        
