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
    get_period_key,
    list_period_weeks,
)
from data.supabase_repo import (
    get_or_create_category,
    update_personal_expense,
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
            status = "🔗 Included in Main" if p_budget > 0 else "⚪ Unbudgeted"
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
    """Monday-anchored Period Budget with Pacing, expandable Category Trees & expandable Weeks."""
    exp_df = personal_expenses if personal_expenses is not None else pd.DataFrame()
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

    period_budget_map: dict[tuple[str, str], float] = {}
    weekly_budget_maps: dict[date, dict[tuple[str, str], float]] = {}
    weekly_reports: list[dict] = []
    pacing_week_ranges: list[tuple[date, date]] = []
    pacing_weekly_earned: dict[int, float] = {}

    for wk_idx, wk_start in enumerate(period_weeks, start=1):
        wk_end = wk_start + timedelta(days=6)
        pacing_week_ranges.append((wk_start, wk_end))

        wk_bmap = category_budget_map_for_week(budget_bills, wk_start, wk_idx=wk_idx, weeks_in_period=total_weeks)
        weekly_budget_maps[wk_start] = wk_bmap
        for k, v in wk_bmap.items():
            period_budget_map[k] = round(period_budget_map.get(k, 0.0) + v, 2)

        wk_gross = 0.0
        if not period_biz.empty:
            wk_gross = float(
                period_biz[(period_biz["entry_date"] >= wk_start) & (period_biz["entry_date"] <= wk_end)]["income"].sum()
            )
        pacing_weekly_earned[wk_idx] = round(wk_gross, 2)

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
        ev["week_start"] = wk_start
        ev["week_end"] = wk_end
        ev["week_label"] = f"Wk {wk_idx} ({wk_start.strftime('%b %d')}–{wk_end.strftime('%b %d')})"
        weekly_reports.append(ev)

    p_sum = summarize_period_budget(weekly_reports)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Period Budgeted", f"${p_sum['total_necessities']:,.2f}")
    m2.metric("Actual Spent", f"${p_sum['total_actual_spent']:,.2f}")
    m3.metric(
        "Remaining / Variance",
        f"${p_sum['total_variance']:+,.2f}",
        delta=f"${p_sum['total_variance']:+,.2f}",
    )
    m4.metric("Gross Gig Income", f"${p_sum['total_gross']:,.2f}")

    pacing_period_earned = float(sum(pacing_weekly_earned.values()))
    pacing_shifts = (
        entries[entries["entry_type"] == "Business"]
        if (entries is not None and not entries.empty and "entry_type" in entries.columns)
        else entries
    )
    render_pacing_panel(
        period_budget=float(p_sum["total_necessities"]),
        period_earned=pacing_period_earned,
        period_start=p_start,
        period_end=p_end,
        week_ranges=pacing_week_ranges,
        weekly_earned_map=pacing_weekly_earned,
        shifts_df=pacing_shifts,
    )

    st.divider()
    st.subheader("🌳 Category Budgets (Tap to Expand)")

    period_comp = _build_comparison_df(period_budget_map, period_exp)
    if period_comp.empty:
        st.info("No budgeted items or expenses logged for this period yet.")
    else:
        parent_rollup = _build_parent_rollup_df(period_comp)
        for _, prow in parent_rollup.iterrows():
            cat_name = str(prow["Main Category"])
            cat_budget = float(prow["Budgeted"])
            cat_spent = float(prow["Actual Spent"])
            cat_var = float(prow["Variance"])
            sub_view = period_comp[period_comp["Main Category"] == cat_name][
                ["Subcategory", "Budgeted", "Actual Spent", "Variance", "Status"]
            ].copy()

            header = (
                f"{cat_name}  |  Budget: ${cat_budget:,.2f}  •  "
                f"Spent: ${cat_spent:,.2f}  •  Var: ${cat_var:+,.2f}"
            )
            with st.expander(header, expanded=False):
                if len(sub_view) <= 1:
                    st.caption("Single-line budget — rolls directly into the main total.")
                elif int((sub_view["Budgeted"] > 0).sum()) > 1:
                    st.caption("Auto-summed from active branches below (no double-counting).")
                else:
                    st.caption("Shared pool — branches roll up into this total (no double-counting).")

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
    st.subheader("📅 Week-by-Week Breakdown (Tap to Expand)")

    for r in weekly_reports:
        wk_start = r["week_start"]
        wk_end = r["week_end"]
        wk_header = (
            f"{r['week_label']}  |  Budget: ${r['necessities_target']:,.2f}  •  "
            f"Spent: ${r['actual_spent']:,.2f}  •  Var: ${r['budget_variance']:+,.2f}  •  "
            f"Gross: ${r['actual_gross']:,.2f}"
        )
        with st.expander(wk_header, expanded=False):
            wk_bmap = weekly_budget_maps.get(wk_start, {})
            wk_exp = (
                period_exp[(period_exp["expense_date"] >= wk_start) & (period_exp["expense_date"] <= wk_end)].copy()
                if not period_exp.empty
                else pd.DataFrame()
            )
            wk_comp = _build_comparison_df(wk_bmap, wk_exp)
            if wk_comp.empty:
                st.caption("No budgeted items or expenses in this week.")
            else:
                wk_rollup = _build_parent_rollup_df(wk_comp)
                st.dataframe(
                    wk_rollup.style.format(
                        {
                            "Budgeted": "${:,.2f}",
                            "Actual Spent": "${:,.2f}",
                            "Variance": "${:+,.2f}",
                        }
                    ),
                    use_container_width=True,
                    hide_index=True,
                )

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

    if not res_df.empty:
        st.divider()
        r1, r2 = st.columns(2)
        r1.metric("Tax Reserve Balance", f"${_bucket_balance(res_df, 'Tax Reserve'):,.2f}")
        r2.metric("Car Repair Reserve Balance", f"${_bucket_balance(res_df, 'Car Repair Reserve'):,.2f}")
