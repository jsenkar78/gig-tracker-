from calendar import monthrange
from datetime import date, datetime, timedelta
import pandas as pd
import streamlit as st

from core.budget_engine import (
    evaluate_weekly_necessities,
    monday_of_week,
    summarize_period_budget,
)
from core.tax_engine import calculate_tax_waterfall


def _bucket_balance(res_df: pd.DataFrame, bucket_name: str) -> float:
    if res_df.empty:
        return 0.0
    sub = res_df[res_df["bucket"] == bucket_name]
    if sub.empty:
        return 0.0
    ins = float(sub[sub["direction"] == "Transfer In"]["amount"].sum())
    outs = float(sub[sub["direction"] == "Withdrawal"]["amount"].sum())
    return round(ins - outs, 2)


def render_budget_tab(
    entries: pd.DataFrame,
    writeoffs: pd.DataFrame,
    budget_bills: pd.DataFrame,
    tax_profile: dict,
    personal_expenses: pd.DataFrame | None = None,
    account_inflows: pd.DataFrame | None = None,
    reserve_ledger: pd.DataFrame | None = None,
) -> None:
    """Render Budget vs. Actual, Expandable Weekly Spend, Monthly Register & Bank/Reserve Ledger."""
    st.subheader("💰 Budget vs. Actual Spending & Variance Report")
    st.caption(
        "Anchored to Monday–Sunday weeks. Positive variance = Under Budget (surplus); "
        "Negative variance = Over Budget (shortfall)."
    )

    exp_df = personal_expenses if personal_expenses is not None else pd.DataFrame()
    inf_df = account_inflows if account_inflows is not None else pd.DataFrame()
    res_df = reserve_ledger if reserve_ledger is not None else pd.DataFrame()

    today = date.today()
    date_pool: list[date] = [today]
    if not entries.empty and "entry_date" in entries.columns:
        date_pool.extend(entries["entry_date"].tolist())
    if not exp_df.empty and "expense_date" in exp_df.columns:
        date_pool.extend(exp_df["expense_date"].tolist())
    if not inf_df.empty and "inflow_date" in inf_df.columns:
        date_pool.extend(inf_df["inflow_date"].tolist())
    if not res_df.empty and "entry_date" in res_df.columns:
        date_pool.extend(res_df["entry_date"].tolist())

    for offset in range(0, 6):
        m_val = ((today.month - 1 + offset) % 12) + 1
        y_val = today.year + ((today.month - 1 + offset) // 12)
        date_pool.append(date(y_val, m_val, 1))

    months_available = sorted({(d.year, d.month) for d in date_pool}, reverse=True)
    month_labels = [datetime(y, m, 1).strftime("%B %Y") for y, m in months_available]
    default_idx = month_labels.index(today.strftime("%B %Y")) if today.strftime("%B %Y") in month_labels else 0
    picked_label = st.selectbox("Select month window", month_labels, index=default_idx, key="budget_month_select")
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

    weeks_in_month: list[date] = []
    scan_day = month_start_date
    while scan_day <= month_end_date:
        wk_mon = monday_of_week(scan_day)
        if wk_mon not in weeks_in_month:
            weeks_in_month.append(wk_mon)
        scan_day += timedelta(days=1)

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
            week_start=wk_start,
            year=picked_year,
            month=picked_month,
        )
        wk_eval["week_start"] = wk_start
        wk_eval["week_label"] = f"Wk {wk_idx} ({wk_start.strftime('%b %d')}–{wk_end.strftime('%b %d')})"
        weekly_reports.append(wk_eval)

    period_summary = summarize_period_budget(weekly_reports)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Budgeted Target", f"${period_summary['total_necessities']:,.2f}")
    m2.metric("Actual Spent", f"${period_summary['total_actual_spent']:,.2f}")
    m3.metric("Gig Earned", f"${period_summary['total_gross']:,.2f}")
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
                "Gig Earned": f"${r['actual_gross']:,.2f}",
                "Est. Tax": f"-${r['actual_tax']:,.2f}",
                "Net Cash Left": f"${r['net_cash_after_outflow']:+,.2f}",
            }
        )

    st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)

    with st.expander("🔽 Expand Weekly Spend Details (What & How You Spent Each Week)", expanded=False):
        for r in weekly_reports:
            wk_s = r["week_start"]
            st.markdown(
                f"**{r['week_label']}** — Budgeted: `${r['necessities_target']:,.2f}` | Spent: `${r['actual_spent']:,.2f}`"
            )
            if month_exp.empty:
                st.caption("No expenses logged for this week.")
            else:
                wk_items = month_exp[month_exp["week_start"] == wk_s]
                if wk_items.empty:
                    st.caption("No expenses logged for this week.")
                else:
                    show_wk = wk_items[
                        ["expense_date", "category_name", "subcategory_name", "merchant", "amount", "notes"]
                    ].rename(
                        columns={
                            "expense_date": "Date",
                            "category_name": "Category",
                            "subcategory_name": "Subcategory",
                            "merchant": "Merchant",
                            "amount": "Spent",
                            "notes": "Notes",
                        }
                    )
                    st.dataframe(show_wk.style.format({"Spent": "${:,.2f}"}), use_container_width=True, hide_index=True)

    st.divider()
    st.subheader(f"🗂️ {picked_label} — Spending by Category & Subcategory")
    if month_exp.empty:
        st.info("No expenses logged for this month yet.")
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
    st.subheader(f"📒 {picked_label} — Continuous Monthly Register (Credits & Expenses)")

    ledger_rows = []
    if not month_df.empty:
        for _, r in month_df[month_df["entry_type"] == "Business"].iterrows():
            if float(r["income"]) > 0:
                ledger_rows.append(
                    {
                        "Date": r["entry_date"],
                        "Kind": "Credit (Gig)",
                        "Category / Source": str(r.get("platform", "Gig Income")),
                        "Details": str(r.get("notes", "")),
                        "Amount": float(r["income"]),
                    }
                )

    month_inf = (
        inf_df[
            (inf_df["inflow_date"].apply(lambda d: d.year) == picked_year)
            & (inf_df["inflow_date"].apply(lambda d: d.month) == picked_month)
        ].copy()
        if not inf_df.empty
        else pd.DataFrame()
    )
    if not month_inf.empty:
        for _, r in month_inf.iterrows():
            ledger_rows.append(
                {
                    "Date": r["inflow_date"],
                    "Kind": f"Credit ({r.get('inflow_type', 'Deposit')})",
                    "Category / Source": str(r.get("source_name", "Deposit")) or "Deposit",
                    "Details": str(r.get("notes", "")),
                    "Amount": float(r["amount"]),
                }
            )

    if not month_exp.empty:
        for _, r in month_exp.iterrows():
            merch = str(r.get("merchant", "")).strip()
            note_txt = str(r.get("notes", "")).strip()
            detail = f"{r['subcategory_name']}" + (f" — {merch}" if merch else "") + (f" ({note_txt})" if note_txt else "")
            ledger_rows.append(
                {
                    "Date": r["expense_date"],
                    "Kind": "Expense (Debit)",
                    "Category / Source": str(r["category_name"]),
                    "Details": detail,
                    "Amount": -float(r["amount"]),
                }
            )

    if not ledger_rows:
        st.info(f"No credits or expenses logged for {picked_label} yet.")
    else:
        ledger_df = pd.DataFrame(ledger_rows).sort_values("Date", ascending=True)
        ledger_df["Running Net"] = ledger_df["Amount"].cumsum()
        st.dataframe(
            ledger_df.style.format({"Amount": "${:+,.2f}", "Running Net": "${:,.2f}"}),
            use_container_width=True,
            hide_index=True,
        )

    st.divider()
    st.subheader(f"🏦 {picked_year} Checking Account Ledger & Reserve Balances")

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
    yr_inf = (
        inf_df[inf_df["inflow_date"].apply(lambda d: d.year) == picked_year].copy()
        if not inf_df.empty
        else pd.DataFrame()
    )
    yr_res = (
        res_df[res_df["entry_date"].apply(lambda d: d.year) == picked_year].copy()
        if not res_df.empty
        else pd.DataFrame()
    )

    yr_biz = yr_entries[yr_entries["entry_type"] == "Business"] if not yr_entries.empty else pd.DataFrame()
    yr_gig_inflow = float(yr_biz["income"].sum()) if not yr_biz.empty else 0.0
    yr_other_inflow = float(yr_inf["amount"].sum()) if not yr_inf.empty else 0.0
    yr_total_inflow = yr_gig_inflow + yr_other_inflow

    yr_transfers_to_res = (
        float(yr_res[yr_res["direction"] == "Transfer In"]["amount"].sum()) if not yr_res.empty else 0.0
    )
    yr_total_outflow = float(yr_exp["amount"].sum()) if not yr_exp.empty else 0.0

    checking_balance = yr_total_inflow - yr_total_outflow - yr_transfers_to_res
    tax_res_bal = _bucket_balance(yr_res, "Tax Reserve")
    car_res_bal = _bucket_balance(yr_res, "Car Repair Reserve")
    total_res_bal = round(tax_res_bal + car_res_bal, 2)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Main Checking Balance", f"${checking_balance:,.2f}")
    c2.metric("Tax Reserve Balance", f"${tax_res_bal:,.2f}")
    c3.metric("Car Repair Reserve", f"${car_res_bal:,.2f}")
    c4.metric("Total Reserves Saved", f"${total_res_bal:,.2f}")

    if not yr_res.empty:
        with st.expander("🛡️ Reserve Account Activity Log", expanded=False):
            r_cols = [col for col in ["entry_date", "bucket", "direction", "amount", "notes"] if col in yr_res.columns]
            st.dataframe(
                yr_res[r_cols].style.format({"amount": "${:,.2f}"}),
                use_container_width=True,
                hide_index=True,
            )

    monthly_rows = []
    running_bal = 0.0
    for m in range(1, 13):
        m_biz = yr_biz[yr_biz["entry_date"].apply(lambda d: d.month) == m] if not yr_biz.empty else pd.DataFrame()
        m_i = yr_inf[yr_inf["inflow_date"].apply(lambda d: d.month) == m] if not yr_inf.empty else pd.DataFrame()
        m_e = yr_exp[yr_exp["expense_date"].apply(lambda d: d.month) == m] if not yr_exp.empty else pd.DataFrame()
        m_r_in = (
            yr_res[(yr_res["entry_date"].apply(lambda d: d.month) == m) & (yr_res["direction"] == "Transfer In")]
            if not yr_res.empty
            else pd.DataFrame()
        )

        m_gig = float(m_biz["income"].sum()) if not m_biz.empty else 0.0
        m_other = float(m_i["amount"].sum()) if not m_i.empty else 0.0
        m_in = m_gig + m_other
        m_res_xfer = float(m_r_in["amount"].sum()) if not m_r_in.empty else 0.0
        m_out = (float(m_e["amount"].sum()) if not m_e.empty else 0.0) + m_res_xfer
        m_net = m_in - m_out
        running_bal += m_net

        if m_in > 0 or m_out > 0:
            monthly_rows.append(
                {
                    "Month": datetime(picked_year, m, 1).strftime("%B"),
                    "Gig Income": m_gig,
                    "Other / Opening": m_other,
                    "Total Inflow": m_in,
                    "Outflow + Reserve Xfers": m_out,
                    "Net Change": m_net,
                    "Running Checking": running_bal,
                }
            )

    if monthly_rows:
        st.dataframe(
            pd.DataFrame(monthly_rows).style.format(
                {
                    "Gig Income": "${:,.2f}",
                    "Other / Opening": "${:,.2f}",
                    "Total Inflow": "${:,.2f}",
                    "Outflow + Reserve Xfers": "${:,.2f}",
                    "Net Change": "${:+,.2f}",
                    "Running Checking": "${:,.2f}",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )
