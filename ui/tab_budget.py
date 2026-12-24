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
from ui.pacing_card import render_pacing_panel


def _bucket_balance(res_df: pd.DataFrame, bucket_name: str) -> float:
    if res_df is None or res_df.empty:
        return 0.0
    sub = res_df[res_df["bucket"] == bucket_name]
    if sub.empty:
        return 0.0
    ins = float(sub[sub["direction"] == "Transfer In"]["amount"].sum())
    outs = float(sub[sub["direction"] == "Withdrawal"]["amount"].sum())
    return round(ins - outs, 2)


def _norm_label(val: object, fallback: str = "General") -> str:
    s = str(val or "").strip()
    return s if s else fallback


def _build_comparison_df(
    budget_map: dict[tuple[str, str], float],
    actual_df: pd.DataFrame,
) -> pd.DataFrame:
    """Build normalized (Main Category, Subcategory) comparison rows."""
    norm_budget: dict[tuple[str, str], float] = {}
    for (cat, sub), amt in budget_map.items():
        key = (_norm_label(cat, "Uncategorized"), _norm_label(sub, "General"))
        norm_budget[key] = round(norm_budget.get(key, 0.0) + float(amt), 2)

    actual_map: dict[tuple[str, str], float] = {}
    if actual_df is not None and not actual_df.empty:
        tmp = actual_df.copy()
        tmp["category_name"] = tmp.get("category_name", "Uncategorized").apply(
            lambda x: _norm_label(x, "Uncategorized")
        )
        tmp["subcategory_name"] = tmp.get("subcategory_name", "General").apply(
            lambda x: _norm_label(x, "General")
        )
        tmp["amount"] = pd.to_numeric(tmp.get("amount", 0.0), errors="coerce").fillna(0.0)
        grp = tmp.groupby(["category_name", "subcategory_name"], as_index=False)["amount"].sum()
        for _, r in grp.iterrows():
            key = (str(r["category_name"]), str(r["subcategory_name"]))
            actual_map[key] = round(float(r["amount"]), 2)

    all_keys = sorted(set(norm_budget.keys()) | set(actual_map.keys()))
    parent_totals: dict[str, float] = {}
    for (cat, _sub), amt in norm_budget.items():
        parent_totals[cat] = round(parent_totals.get(cat, 0.0) + amt, 2)

    rows = []
    for cat, sub in all_keys:
        b_amt = float(norm_budget.get((cat, sub), 0.0))
        a_amt = float(actual_map.get((cat, sub), 0.0))
        var = round(b_amt - a_amt, 2)
        p_budget = parent_totals.get(cat, 0.0)

        if b_amt == 0 and a_amt > 0:
            if p_budget > 0:
                status = "🔗 Included in Main"
            else:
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


def _build_parent_rollup_df(comp_df: pd.DataFrame) -> pd.DataFrame:
    """Roll subcategory budgets and actuals up into each Main Category tree."""
    if comp_df is None or comp_df.empty:
        return pd.DataFrame()

    grp = (
        comp_df.groupby("Main Category", as_index=False)
        .agg(
            Budgeted=("Budgeted", "sum"),
            **{"Actual Spent": ("Actual Spent", "sum")},
            Branches=("Subcategory", "nunique"),
        )
        .sort_values("Main Category")
    )
    grp["Variance"] = (grp["Budgeted"] - grp["Actual Spent"]).round(2)

    def _status(row) -> str:
        if row["Budgeted"] == 0 and row["Actual Spent"] > 0:
            return "⚪ Unbudgeted"
        return "✅ Under / On" if row["Variance"] >= 0 else "⚠️ Over Budget"

    grp["Status"] = grp.apply(_status, axis=1)
    return grp[["Main Category", "Branches", "Budgeted", "Actual Spent", "Variance", "Status"]]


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
    """Monday-anchored Period Budget, Category-Tree Roll-Ups, Weekly Breakdowns & Inline Editing."""
    exp_df = personal_expenses if personal_expenses is not None else pd.DataFrame()
    inf_df = account_inflows if account_inflows is not None else pd.DataFrame()
    res_df = reserve_ledger if reserve_ledger is not None else pd.DataFrame()

    today = date.today()
    cur_yr, cur_mo = get_period_key(today)

    c_sel1, c_sel2 = st.columns(2)
    sel_year = c_sel1.number_input("Year", min_value=2024, max_value=2035, value=int(cur_yr), step=1)
    sel_month = c_sel2.selectbox(
        "Period Month",
        list(range(1, 13)),
        index=int(cur_mo) - 1,
        format_func=lambda m: format_period_label(int(sel_year), m),
    )

    period_weeks = list_period_weeks(int(sel_year), int(sel_month))
    total_weeks = max(len(period_weeks), 1)
    p_start = period_weeks[0]
    p_end = period_weeks[-1] + timedelta(days=6)

    st.caption(
        f"**{format_period_label(int(sel_year), int(sel_month))}** — "
        f"{p_start.strftime('%b %d, %Y')} through {p_end.strftime('%b %d, %Y')} ({total_weeks} Mon–Sun weeks)"
    )

    # Filter entries & expenses for this Monday-anchored period
    biz_df = entries.copy() if entries is not None and not entries.empty else pd.DataFrame()
    if not biz_df.empty:
        if "entry_type" in biz_df.columns:
            biz_df = biz_df[biz_df["entry_type"] == "Business"].copy()
        biz_df["entry_date"] = pd.to_datetime(biz_df["entry_date"], errors="coerce").dt.date
        biz_df["income"] = pd.to_numeric(biz_df.get("income", 0.0), errors="coerce").fillna(0.0)
        period_biz = biz_df[(biz_df["entry_date"] >= p_start) & (biz_df["entry_date"] <= p_end)].copy()
    else:
        period_biz = pd.DataFrame()

    if not exp_df.empty:
        exp_work = exp_df.copy()
        exp_work["expense_date"] = pd.to_datetime(exp_work["expense_date"], errors="coerce").dt.date
        exp_work["amount"] = pd.to_numeric(exp_work.get("amount", 0.0), errors="coerce").fillna(0.0)
        exp_work["category_name"] = exp_work.get("category_name", "Uncategorized").apply(
            lambda x: _norm_label(x, "Uncategorized")
        )
        exp_work["subcategory_name"] = exp_work.get("subcategory_name", "General").apply(
            lambda x: _norm_label(x, "General")
        )
        period_exp = exp_work[(exp_work["expense_date"] >= p_start) & (exp_work["expense_date"] <= p_end)].copy()
    else:
        period_exp = pd.DataFrame()

    # Weekly budget evaluations & combined period budget map
    period_budget_map: dict[tuple[str, str], float] = {}
    weekly_budget_maps: dict[date, dict[tuple[str, str], float]] = {}
    weekly_reports: list[dict] = []
    week_labels: list[str] = []

    for wk_idx, wk_start in enumerate(period_weeks, start=1):
        wk_end = wk_start + timedelta(days=6)
        wk_bmap = category_budget_map_for_week(budget_bills, wk_start, wk_idx=wk_idx, weeks_in_period=total_weeks)
        weekly_budget_maps[wk_start] = wk_bmap
        for k, v in wk_bmap.items():
            period_budget_map[k] = round(period_budget_map.get(k, 0.0) + v, 2)

        wk_gross = 0.0
        if not period_biz.empty:
            wk_gross = float(
                period_biz[(period_biz["entry_date"] >= wk_start) & (period_biz["entry_date"] <= wk_end)]["income"].sum()
            )
        wk_spent = 0.0
        if not period_exp.empty:
            wk_spent = float(
                period_exp[(period_exp["expense_date"] >= wk_start) & (period_exp["expense_date"] <= wk_end)]["amount"].sum()
            )

        ev = evaluate_weekly_necessities(
            budget_bills=budget_bills,
            week_index_in_period=wk_idx,
            weeks_in_period=total_weeks,
            actual_gross_income=wk_gross,
            actual_tax_set_aside=0.0,
            actual_personal_expenses=wk_spent,
            week_start=wk_start,
        )
        wk_label = f"Wk {wk_idx} ({wk_start.strftime('%b %d')}–{wk_end.strftime('%b %d')})"
        ev["week_start"] = wk_start
        ev["week_end"] = wk_end
        ev["week_label"] = wk_label
        weekly_reports.append(ev)
        week_labels.append(wk_label)

    p_sum = summarize_period_budget(weekly_reports)

    # Top-line metrics
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Period Budgeted", f"${p_sum['total_necessities']:,.2f}")
    m2.metric("Actual Spent", f"${p_sum['total_actual_spent']:,.2f}")
    m3.metric(
        "Remaining / Variance",
        f"${p_sum['total_variance']:+,.2f}",
        delta=f"${p_sum['total_variance']:+,.2f}",
    )
    m4.metric("Gross Gig Income", f"${p_sum['total_gross']:,.2f}")

    # Optional Pacing Panel
    try:
        render_pacing_panel(
            period_reports=weekly_reports,
            period_summary=p_sum,
            period_start=p_start,
            period_end=p_end,
        )
    except Exception:
        pass

    st.divider()
    st.subheader("🌳 Category Trees — Period Totals & Branch Drill-Down")
    st.caption(
        "Each Main Category rolls up all of its branches automatically so nothing is double-counted "
        "and parent totals never read $0.00 when spending is logged in subcategories."
    )

    period_comp = _build_comparison_df(period_budget_map, period_exp)
    if period_comp.empty:
        st.info("No budgeted items or expenses logged for this period yet.")
    else:
        parent_rollup = _build_parent_rollup_df(period_comp)
        st.dataframe(
            parent_rollup.style.format(
                {
                    "Budgeted": "${:,.2f}",
                    "Actual Spent": "${:,.2f}",
                    "Variance": "${:+,.2f}",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

        st.markdown("#### Drill-Down by Category Tree")
        for _, prow in parent_rollup.iterrows():
            cat_name = str(prow["Main Category"])
            cat_budget = float(prow["Budgeted"])
            cat_spent = float(prow["Actual Spent"])
            cat_var = float(prow["Variance"])
            sub_view = period_comp[period_comp["Main Category"] == cat_name][
                ["Subcategory", "Budgeted", "Actual Spent", "Variance", "Status"]
            ].copy()

            header = (
                f"▸ {cat_name}  |  Budget: ${cat_budget:,.2f}  •  "
                f"Spent: ${cat_spent:,.2f}  •  Remaining: ${cat_var:+,.2f}"
            )
            with st.expander(header, expanded=False):
                budgeted_branches = int((sub_view["Budgeted"] > 0).sum())
                if len(sub_view) == 1:
                    st.caption(
                        f"**{cat_name}** — single-line budget (${cat_budget:,.2f}). "
                        f"Everything logged under {cat_name} counts directly against this total."
                    )
                elif budgeted_branches > 1:
                    st.caption(
                        f"**{cat_name}** — **${cat_budget:,.2f}** auto-summed from your active branches below. "
                        f"Nothing is double-counted."
                    )
                else:
                    st.caption(
                        f"**{cat_name}** — **${cat_budget:,.2f}** shared pool. "
                        f"Your subcategories roll up into this total—nothing is double-counted."
                    )

                st.dataframe(
                    sub_view.style.format(
                        {
                            "Budgeted": "${:,.2f}",
                            "Actual Spent": "${:,.2f}",
                            "Variance": "${:+,.2f}",
                        }
                    ),
                    use_container_width=True,
                    hide_index=True,
                )

    st.divider()
    st.subheader("📅 Week-by-Week Summary & Category Breakdown")
    wk_df = pd.DataFrame(
        [
            {
                "Week": r["week_label"],
                "Budgeted": r["necessities_target"],
                "Actual Spent": r["actual_spent"],
                "Variance": r["budget_variance"],
                "Gross Income": r["actual_gross"],
            }
            for r in weekly_reports
        ]
    )
    st.dataframe(
        wk_df.style.format(
            {
                "Budgeted": "${:,.2f}",
                "Actual Spent": "${:,.2f}",
                "Variance": "${:+,.2f}",
                "Gross Income": "${:,.2f}",
            }
        ),
        use_container_width=True,
        hide_index=True,
    )

    # Weekly Category / Branch Breakdown Selector
    selected_wk_label = st.selectbox(
        "Inspect weekly budget & spending breakdown",
        week_labels,
        index=0,
        key="weekly_breakdown_select",
    )
    sel_report = next((r for r in weekly_reports if r["week_label"] == selected_wk_label), weekly_reports[0])
    sel_wk_start = sel_report["week_start"]
    sel_wk_end = sel_report["week_end"]
    sel_bmap = weekly_budget_maps.get(sel_wk_start, {})
    sel_exp = (
        period_exp[(period_exp["expense_date"] >= sel_wk_start) & (period_exp["expense_date"] <= sel_wk_end)].copy()
        if not period_exp.empty
        else pd.DataFrame()
    )
    sel_comp = _build_comparison_df(sel_bmap, sel_exp)
    if sel_comp.empty:
        st.info(f"No budgeted items or expenses for {selected_wk_label}.")
    else:
        sel_rollup = _build_parent_rollup_df(sel_comp)
        st.markdown(f"**{selected_wk_label} — Main Category Breakdown**")
        st.dataframe(
            sel_rollup.style.format(
                {
                    "Budgeted": "${:,.2f}",
                    "Actual Spent": "${:,.2f}",
                    "Variance": "${:+,.2f}",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )
        with st.expander(f"▸ {selected_wk_label} — Subcategory / Branch Breakdown", expanded=False):
            st.dataframe(
                sel_comp[["Main Category", "Subcategory", "Budgeted", "Actual Spent", "Variance", "Status"]].style.format(
                    {
                        "Budgeted": "${:,.2f}",
                        "Actual Spent": "${:,.2f}",
                        "Variance": "${:+,.2f}",
                    }
                ),
                use_container_width=True,
                hide_index=True,
            )

    # Actual Spend by Category across Weeks (Matrix)
    if not period_exp.empty:
        mat_src = period_exp.copy()
        mat_src["Week"] = mat_src["expense_date"].apply(
            lambda d: next(
                (r["week_label"] for r in weekly_reports if r["week_start"] <= d <= r["week_end"]),
                "Other",
            )
        )
        pivot_spent = mat_src.pivot_table(
            index="category_name",
            columns="Week",
            values="amount",
            aggfunc="sum",
            fill_value=0.0,
        )
        ordered_cols = [lbl for lbl in week_labels if lbl in pivot_spent.columns]
        if ordered_cols:
            pivot_spent = pivot_spent[ordered_cols]
            pivot_spent["Period Total"] = pivot_spent.sum(axis=1).round(2)
            with st.expander("📊 Actual Spending Matrix (Category × Week)", expanded=False):
                st.dataframe(
                    pivot_spent.style.format("${:,.2f}"),
                    use_container_width=True,
                )

    # Inline Expense Editor
    if not period_exp.empty:
        with st.expander("✏️ Edit / Delete Logged Expenses in This Period", expanded=False):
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
                    if (
                        budget_bills is not None
                        and not budget_bills.empty
                        and "subcategory_name" in budget_bills.columns
                    )
                    else set()
                )
            )

            cols = ["id", "expense_date", "category_name", "subcategory_name", "merchant", "amount", "notes"]
            avail = [c for c in cols if c in period_exp.columns]
            edited = st.data_editor(
                period_exp[avail].reset_index(drop=True),
                use_container_width=True,
                hide_index=True,
                num_rows="fixed",
                column_config={
                    "id": st.column_config.NumberColumn("ID", disabled=True),
                    "category_name": st.column_config.SelectboxColumn(
                        "Main Category", options=cat_opts, required=True
                    ),
                    "subcategory_name": st.column_config.SelectboxColumn(
                        "Subcategory", options=sub_opts, required=True
                    ),
                },
                key="exp_editor",
            )
            if st.button("💾 Save Expense Edits", key="save_exp_edits_btn"):
                orig = period_exp[avail].reset_index(drop=True)
                updated_cnt = 0
                for i in range(len(edited)):
                    row = edited.iloc[i]
                    orow = orig.iloc[i]
                    if not row.equals(orow):
                        cat_id = get_or_create_category(
                            str(row["category_name"]),
                            str(row["subcategory_name"]),
                            sb=sb,
                        )
                        update_personal_expense(
                            int(row["id"]),
                            {
                                "expense_date": str(row["expense_date"])[:10],
                                "category_id": cat_id,
                                "merchant": str(row.get("merchant", "") or ""),
                                "amount": float(row["amount"]),
                                "notes": str(row.get("notes", "") or ""),
                            },
                            sb=sb,
                        )
                        updated_cnt += 1
                st.success(f"Updated {updated_cnt} expense row(s).")
                st.rerun()

    # Reserve balances summary
    if not res_df.empty:
        st.divider()
        r1, r2 = st.columns(2)
        r1.metric("Tax Reserve Balance", f"${_bucket_balance(res_df, 'Tax Reserve'):,.2f}")
        r2.metric("Car Repair Reserve Balance", f"${_bucket_balance(res_df, 'Car Repair Reserve'):,.2f}")
