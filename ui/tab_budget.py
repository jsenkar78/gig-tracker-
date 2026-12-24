from ui.pacing_card import render_pacing_panel
from calendar import monthrange
from datetime import date, timedelta
import pandas as pd
import streamlit as st

from core.budget_engine import (
    category_budget_map_for_week,
    evaluate_weekly_necessities,
    summarize_period_budget,
)
from core.periods import (
    format_period_label,
    get_monday_of_week,
    get_period_key,
    list_period_weeks,
)
from core.tax_engine import calculate_tax_waterfall
from data.supabase_repo import (
    delete_account_inflow,
    delete_personal_expense,
    delete_reserve_entry,
    get_or_create_category,
    update_account_inflow,
    update_personal_expense,
    update_reserve_entry,
)


def _bucket_balance(res_df: pd.DataFrame, bucket_name: str) -> float:
    if res_df is None or res_df.empty:
        return 0.0
    sub = res_df[res_df["bucket"] == bucket_name]
    if sub.empty:
        return 0.0
    ins = float(sub[sub["direction"] == "Transfer In"]["amount"].sum())
    outs = float(sub[sub["direction"] == "Withdrawal"]["amount"].sum())
    return round(ins - outs, 2)


def _build_comparison_df(
    budget_map: dict[tuple[str, str], float],
    actual_df: pd.DataFrame,
) -> pd.DataFrame:
    actual_map: dict[tuple[str, str], float] = {}
    if actual_df is not None and not actual_df.empty:
        grp = actual_df.groupby(["category_name", "subcategory_name"], as_index=False)["amount"].sum()
        for _, r in grp.iterrows():
            key = (str(r["category_name"]).strip(), str(r["subcategory_name"]).strip())
            actual_map[key] = round(float(r["amount"]), 2)

    all_keys = sorted(set(budget_map.keys()) | set(actual_map.keys()))
    rows = []
    for cat, sub in all_keys:
        b_amt = float(budget_map.get((cat, sub), 0.0))
        a_amt = float(actual_map.get((cat, sub), 0.0))
        var = round(b_amt - a_amt, 2)
        if b_amt == 0 and a_amt > 0:
            status = "⚪ Unbudgeted"
        elif var >= 0:
            status = "✅ Under / On"
        else:
            status = "⚠️ Over Budget"
        rows.append(
            {
                "Main Category": cat,
                "Subcategory": sub,
                "Budgeted": b_amt,
                "Actual Spent": a_amt,
                "Variance": var,
                "Status": status,
            }
        )
    return pd.DataFrame(rows)


def render_budget_tab(
    entries: pd.DataFrame,
    writeoffs: pd.DataFrame,
    budget_bills: pd.DataFrame,
    tax_profile: dict,
    personal_expenses: pd.DataFrame | None = None,
    account_inflows: pd.DataFrame | None = None,
    reserve_ledger: pd.DataFrame | None = None,
    sb=None,
) -> None:
    """Monday-anchored Period Budget, Drill-Down Categories, Inline Editing & Calendar Compliance."""
    exp_df = personal_expenses if personal_expenses is not None else pd.DataFrame()
    inf_df = account_inflows if account_inflows is not None else pd.DataFrame()
    res_df = reserve_ledger if reserve_ledger is not None else pd.DataFrame()

    today = date.today()
    period_pool: set[tuple[int, int]] = {get_period_key(today)}
    if entries is not None and not entries.empty and "entry_date" in entries.columns:
        period_pool.update(get_period_key(d) for d in entries["entry_date"].tolist())
    if not exp_df.empty and "expense_date" in exp_df.columns:
        period_pool.update(get_period_key(d) for d in exp_df["expense_date"].tolist())
    for offset in range(0, 4):
        m_val = ((today.month - 1 + offset) % 12) + 1
        y_val = today.year + ((today.month - 1 + offset) // 12)
        period_pool.add((y_val, m_val))

    periods_sorted = sorted(period_pool, reverse=True)
    period_labels = [format_period_label(y, m) for y, m in periods_sorted]
    cur_label = format_period_label(*get_period_key(today))
    default_idx = period_labels.index(cur_label) if cur_label in period_labels else 0

    picked_label = st.selectbox("Select Period (Monday-Anchored)", period_labels, index=default_idx, key="period_pick")
    picked_year, picked_month = periods_sorted[period_labels.index(picked_label)]

    period_weeks = list_period_weeks(picked_year, picked_month)
    total_weeks = max(len(period_weeks), 1)

    exp_with_period = exp_df.copy()
    if not exp_with_period.empty:
        exp_with_period["week_start"] = exp_with_period["expense_date"].apply(get_monday_of_week)
        exp_with_period["period_key"] = exp_with_period["expense_date"].apply(get_period_key)
        period_exp = exp_with_period[exp_with_period["period_key"] == (picked_year, picked_month)].copy()
    else:
        period_exp = pd.DataFrame()

    entries_with_period = entries.copy() if entries is not None else pd.DataFrame()
    if not entries_with_period.empty:
        entries_with_period["week_start"] = entries_with_period["entry_date"].apply(get_monday_of_week)
        entries_with_period["period_key"] = entries_with_period["entry_date"].apply(get_period_key)
        period_entries = entries_with_period[entries_with_period["period_key"] == (picked_year, picked_month)].copy()
    else:
        period_entries = pd.DataFrame()

    weekly_reports: list[dict] = []
    weekly_budget_maps: dict[date, dict[tuple[str, str], float]] = {}
    period_budget_map: dict[tuple[str, str], float] = {}

    for wk_idx, wk_start in enumerate(period_weeks, start=1):
        wk_end = wk_start + timedelta(days=6)
        wk_bmap = category_budget_map_for_week(budget_bills, wk_start, wk_idx=wk_idx, weeks_in_period=total_weeks)
        weekly_budget_maps[wk_start] = wk_bmap
        for k, v in wk_bmap.items():
            period_budget_map[k] = round(period_budget_map.get(k, 0.0) + v, 2)

        wk_exp = period_exp[period_exp["week_start"] == wk_start] if not period_exp.empty else pd.DataFrame()
        wk_spent = round(float(wk_exp["amount"].sum()), 2) if not wk_exp.empty else 0.0

        wk_ent = period_entries[period_entries["week_start"] == wk_start] if not period_entries.empty else pd.DataFrame()
        wk_biz = wk_ent[wk_ent["entry_type"] == "Business"] if not wk_ent.empty else pd.DataFrame()
        wk_gross = round(float(wk_biz["income"].sum()), 2) if not wk_biz.empty else 0.0

        ev = evaluate_weekly_necessities(
            budget_bills=budget_bills,
            week_index_in_period=wk_idx,
            weeks_in_period=total_weeks,
            actual_gross_income=wk_gross,
            actual_tax_set_aside=0.0,
            actual_personal_expenses=wk_spent,
            week_start=wk_start,
        )
        ev["week_start"] = wk_start
        ev["week_label"] = f"Wk {wk_idx} ({wk_start.strftime('%b %d')}–{wk_end.strftime('%b %d')})"
        weekly_reports.append(ev)

    summary = summarize_period_budget(weekly_reports)

    yr_res = res_df[res_df["entry_date"].apply(lambda d: d.year) == picked_year].copy() if not res_df.empty else pd.DataFrame()
    yr_inf = inf_df[inf_df["inflow_date"].apply(lambda d: d.year) == picked_year].copy() if not inf_df.empty else pd.DataFrame()
    yr_exp = exp_df[exp_df["expense_date"].apply(lambda d: d.year) == picked_year].copy() if not exp_df.empty else pd.DataFrame()
    yr_biz = (
        entries[(entries["entry_date"].apply(lambda d: d.year) == picked_year) & (entries["entry_type"] == "Business")]
        if (entries is not None and not entries.empty)
        else pd.DataFrame()
    )
    yr_xfer_in = float(yr_res[yr_res["direction"] == "Transfer In"]["amount"].sum()) if not yr_res.empty else 0.0
    checking_bal = (
        (float(yr_biz["income"].sum()) if not yr_biz.empty else 0.0)
        + (float(yr_inf["amount"].sum()) if not yr_inf.empty else 0.0)
        - (float(yr_exp["amount"].sum()) if not yr_exp.empty else 0.0)
        - yr_xfer_in
    )
    tax_res_bal = _bucket_balance(yr_res, "Tax Reserve")
    car_res_bal = _bucket_balance(yr_res, "Car Repair Reserve")

    c1, c2, c3 = st.columns(3)
    c1.metric("Main Checking", f"${checking_bal:,.2f}")
    c2.metric("Tax Reserve", f"${tax_res_bal:,.2f}")
    c3.metric("Car Repair Reserve", f"${car_res_bal:,.2f}")

    p1, p2, p3 = st.columns(3)
    p1.metric("Period Budget", f"${summary['total_necessities']:,.2f}")
    p2.metric("Period Actual Spent", f"${summary['total_actual_spent']:,.2f}")
    p3.metric(
        "Period Budget Variance",
        f"${summary['total_variance']:+,.2f}",
        delta=f"${summary['remaining_to_earn']:,.2f} left to earn vs. budget",
    )
        if period_weeks:
        pacing_week_ranges = [(ws, ws + timedelta(days=6)) for ws in period_weeks]
        pacing_weekly_earned = {
            idx: float(r.get("actual_gross", 0.0))
            for idx, r in enumerate(weekly_reports, start=1)
        }
        pacing_period_earned = float(sum(pacing_weekly_earned.values()))
        pacing_shifts = (
            entries[entries["entry_type"] == "Business"]
            if (entries is not None and not entries.empty and "entry_type" in entries.columns)
            else entries
        )
        render_pacing_panel(
            period_budget=float(summary["total_necessities"]),
            period_earned=pacing_period_earned,
            period_start=period_weeks[0],
            period_end=period_weeks[-1] + timedelta(days=6),
            week_ranges=pacing_week_ranges,
            weekly_earned_map=pacing_weekly_earned,
            shifts_df=pacing_shifts,
        )


    st.divider()
    st.subheader(f"🗂️ {picked_label} — Category Budget vs. Actual")
    period_comp = _build_comparison_df(period_budget_map, period_exp)
    if period_comp.empty:
        st.info("No budgeted items or expenses in this period yet.")
    else:
        cat_df = (
            period_comp.groupby("Main Category", as_index=False)[["Budgeted", "Actual Spent", "Variance"]]
            .sum()
            .sort_values("Actual Spent", ascending=False)
        )
        cat_df["Status"] = cat_df.apply(
            lambda x: "⚪ Unbudgeted"
            if (x["Budgeted"] == 0 and x["Actual Spent"] > 0)
            else ("✅ Under / On" if x["Variance"] >= 0 else "⚠️ Over Budget"),
            axis=1,
        )
        st.dataframe(
            cat_df.style.format({"Budgeted": "${:,.2f}", "Actual Spent": "${:,.2f}", "Variance": "${:+,.2f}"}),
            use_container_width=True,
            hide_index=True,
        )
        for cat_name in cat_df["Main Category"].tolist():
            sub_view = period_comp[period_comp["Main Category"] == cat_name][
                ["Subcategory", "Budgeted", "Actual Spent", "Variance", "Status"]
            ]
            with st.expander(f"▸ {cat_name} subcategories", expanded=False):
                st.dataframe(
                    sub_view.style.format({"Budgeted": "${:,.2f}", "Actual Spent": "${:,.2f}", "Variance": "${:+,.2f}"}),
                    use_container_width=True,
                    hide_index=True,
                )

    st.divider()
    st.subheader("📊 Weekly Earning Targets & Drill-Downs")
    for r in weekly_reports:
        wk_s = r["week_start"]
        header = (
            f"{r['week_label']} — Budget ${r['necessities_target']:,.2f} | "
            f"Spent ${r['actual_spent']:,.2f} | Earned ${r['actual_gross']:,.2f} | "
            f"Need ${r['remaining_to_earn']:,.2f}"
        )
        with st.expander(header, expanded=False):
            wk_exp = period_exp[period_exp["week_start"] == wk_s] if not period_exp.empty else pd.DataFrame()
            wk_comp = _build_comparison_df(weekly_budget_maps.get(wk_s, {}), wk_exp)
            if wk_comp.empty:
                st.caption("No items in this week.")
            else:
                st.dataframe(
                    wk_comp.style.format({"Budgeted": "${:,.2f}", "Actual Spent": "${:,.2f}", "Variance": "${:+,.2f}"}),
                    use_container_width=True,
                    hide_index=True,
                )

    with st.expander("✏️ Inline Edit Expenses, Deposits & Reserves", expanded=False):
        mode = st.radio(
            "Ledger table",
            ["Expenses", "Deposits", "Reserves"],
            horizontal=True,
            key="inline_ledger_mode",
        )
        if mode == "Expenses":
            if period_exp.empty:
                st.info("No expenses in this period.")
            else:
                cat_opts = sorted(
                    set(period_exp["category_name"].dropna().astype(str).tolist())
                    | (
                        set(budget_bills["category"].dropna().astype(str).tolist())
                        if (budget_bills is not None and not budget_bills.empty and "category" in budget_bills.columns)
                        else set()
                    )
                )
                sub_opts = sorted(
                    set(period_exp["subcategory_name"].dropna().astype(str).tolist())
                    | (
                        set(budget_bills["subcategory_name"].dropna().astype(str).tolist())
                        if (budget_bills is not None and not budget_bills.empty and "subcategory_name" in budget_bills.columns)
                        else set()
                    )
                )

                cols = ["id", "expense_date", "category_name", "subcategory_name", "merchant", "amount", "notes"]
                avail = [c for c in cols if c in period_exp.columns]
                edited = st.data_editor(
                    period_exp[avail].reset_index(drop=True),
                    use_container_width=True,
                    hide_index=True,
                    disabled=["id"],
                    column_config={
                        "category_name": st.column_config.SelectboxColumn(
                            "Category", options=cat_opts, required=True
                        ),
                        "subcategory_name": st.column_config.SelectboxColumn(
                            "Subcategory", options=sub_opts, required=True
                        ),
                    },
                    key="exp_editor",
                )
                if st.button("💾 Save Expense Edits"):
                    for _, row in edited.iterrows():
                        cat_id = get_or_create_category(
                            str(row["category_name"]),
                            str(row["subcategory_name"]),
                            sb=sb,
                        )
                        update_personal_expense(
                            int(row["id"]),
                            {
                                "expense_date": pd.to_datetime(row["expense_date"]).date().isoformat(),
                                "category_id": int(cat_id),
                                "merchant": str(row.get("merchant") or "").strip(),
                                "amount": float(row["amount"]),
                                "notes": str(row.get("notes") or "").strip(),
                            },
                            sb=sb,
                        )
                    st.success("Saved expense edits.")
                    st.rerun()
                del_id = st.selectbox("Delete expense ID", options=period_exp["id"].tolist(), key="del_exp_id")
                if st.button("🗑️ Delete Selected Expense"):
                    delete_personal_expense(int(del_id), sb=sb)
                    st.rerun()

        elif mode == "Deposits":
            m_inf = (
                inf_df[
                    (inf_df["inflow_date"].apply(lambda d: d.year) == picked_year)
                    & (inf_df["inflow_date"].apply(lambda d: d.month) == picked_month)
                ]
                if not inf_df.empty
                else pd.DataFrame()
            )
            if m_inf.empty:
                st.info("No deposits in this month.")
            else:
                cols = [c for c in ["id", "inflow_date", "inflow_type", "source_name", "amount", "notes"] if c in m_inf.columns]
                edited = st.data_editor(
                    m_inf[cols].reset_index(drop=True),
                    use_container_width=True,
                    hide_index=True,
                    disabled=["id"],
                    key="inf_editor",
                )
                if st.button("💾 Save Deposit Edits"):
                    for _, row in edited.iterrows():
                        update_account_inflow(
                            int(row["id"]),
                            {
                                "inflow_date": pd.to_datetime(row["inflow_date"]).date().isoformat(),
                                "inflow_type": str(row["inflow_type"]),
                                "source_name": str(row.get("source_name") or "").strip(),
                                "amount": float(row["amount"]),
                                "notes": str(row.get("notes") or "").strip(),
                            },
                            sb=sb,
                        )
                    st.success("Saved deposit edits.")
                    st.rerun()
                del_id = st.selectbox("Delete deposit ID", options=m_inf["id"].tolist(), key="del_inf_id")
                if st.button("🗑️ Delete Selected Deposit"):
                    delete_account_inflow(int(del_id), sb=sb)
                    st.rerun()

        else:
            m_res = (
                res_df[
                    (res_df["entry_date"].apply(lambda d: d.year) == picked_year)
                    & (res_df["entry_date"].apply(lambda d: d.month) == picked_month)
                ]
                if not res_df.empty
                else pd.DataFrame()
            )
            if m_res.empty:
                st.info("No reserve entries in this month.")
            else:
                cols = [c for c in ["id", "entry_date", "bucket", "direction", "amount", "notes"] if c in m_res.columns]
                edited = st.data_editor(
                    m_res[cols].reset_index(drop=True),
                    use_container_width=True,
                    hide_index=True,
                    disabled=["id"],
                    key="res_editor",
                )
                if st.button("💾 Save Reserve Edits"):
                    for _, row in edited.iterrows():
                        update_reserve_entry(
                            int(row["id"]),
                            {
                                "entry_date": pd.to_datetime(row["entry_date"]).date().isoformat(),
                                "bucket": str(row["bucket"]),
                                "direction": str(row["direction"]),
                                "amount": float(row["amount"]),
                                "notes": str(row.get("notes") or "").strip(),
                            },
                            sb=sb,
                        )
                    st.success("Saved reserve edits.")
                    st.rerun()
                del_id = st.selectbox("Delete reserve ID", options=m_res["id"].tolist(), key="del_res_id")
                if st.button("🗑️ Delete Selected Reserve"):
                    delete_reserve_entry(int(del_id), sb=sb)
                    st.rerun()

    with st.expander("📄 Calendar-Month Compliance Report (Taxes, Medicaid & Assistance)", expanded=False):
        c_col1, c_col2 = st.columns(2)
        rep_year = c_col1.selectbox("Calendar Year", sorted({picked_year, today.year}, reverse=True), key="comp_yr")
        rep_month = c_col2.selectbox("Calendar Month", list(range(1, 13)), index=picked_month - 1, key="comp_mo")

        days_cnt = monthrange(rep_year, rep_month)[1]
        m_start, m_end = date(rep_year, rep_month, 1), date(rep_year, rep_month, days_cnt)

        cal_biz = (
            entries[
                (entries["entry_type"] == "Business")
                & (entries["entry_date"] >= m_start)
                & (entries["entry_date"] <= m_end)
            ]
            if (entries is not None and not entries.empty)
            else pd.DataFrame()
        )
        cal_gross = float(cal_biz["income"].sum()) if not cal_biz.empty else 0.0
        cal_miles = float(cal_biz["miles"].sum()) if not cal_biz.empty else 0.0
        cal_mile_ded = float(cal_biz["mileage_ded"].sum()) if not cal_biz.empty else 0.0

        cal_wo = 0.0
        if writeoffs is not None and not writeoffs.empty:
            for _, w in writeoffs[writeoffs["active"] == True].iterrows():
                amt = float(w["amount"])
                freq = str(w["frequency"]).strip().lower()
                if freq == "monthly":
                    cal_wo += amt
                elif freq == "one_time":
                    w_dt = w.get("writeoff_date")
                    if isinstance(w_dt, date) and m_start <= w_dt <= m_end:
                        cal_wo += amt
                else:
                    cal_wo += amt * (days_cnt / 7.0)

        cal_net = cal_gross - cal_mile_ded - cal_wo
        cal_tax = calculate_tax_waterfall(
            period_net_profit=cal_net,
            weeks_in_period=days_cnt / 7.0,
            state_code=tax_profile.get("state_code", "OH"),
            state_rate_override=tax_profile.get("state_rate_override"),
            city_rate=tax_profile.get("city_rate", 0.025),
            filing_status=tax_profile.get("filing_status", "Married Filing Jointly"),
            children_under_17=tax_profile.get("children_under_17", 0),
            other_dependents=tax_profile.get("other_dependents", 0),
            other_household_income=tax_profile.get("other_household_income", 0.0),
        )["total_tax"]

        rep_df = pd.DataFrame(
            [
                {"Line Item": "Gross Gig Income (Calendar Month)", "Amount": cal_gross},
                {"Line Item": "Business Miles Driven", "Amount": cal_miles},
                {"Line Item": "IRS Mileage Deduction", "Amount": -cal_mile_ded},
                {"Line Item": "Business Write-Offs", "Amount": -cal_wo},
                {"Line Item": "Est. Schedule C Net Profit", "Amount": cal_net},
                {"Line Item": "Est. Tax Set-Aside (Calendar Month)", "Amount": cal_tax},
            ]
        )
        st.dataframe(rep_df.style.format({"Amount": "{:,.2f}"}), use_container_width=True, hide_index=True)
        st.download_button(
            "📥 Download Compliance CSV",
            data=rep_df.to_csv(index=False).encode("utf-8"),
            file_name=f"compliance_{rep_year}_{rep_month:02d}.csv",
            mime="text/csv",
        )
