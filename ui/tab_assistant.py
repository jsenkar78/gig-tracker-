from datetime import date, timedelta
import re
import pandas as pd
import streamlit as st

from core.budget_engine import (
    compute_monthly_budget_target,
    compute_weekly_necessities_target,
)
from core.periods import format_period_label, get_period_key, list_period_weeks

try:
    from google import genai
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False


def _to_date_series(df: pd.DataFrame, col: str) -> pd.Series:
    if df is None or df.empty or col not in df.columns:
        return pd.Series(dtype="object")
    return pd.to_datetime(df[col], errors="coerce").dt.date


def _add_period_columns(df: pd.DataFrame, date_col: str) -> pd.DataFrame:
    out = df.copy()
    parsed = _to_date_series(out, date_col)
    out["_date"] = parsed
    out = out[out["_date"].notna()].copy()
    if out.empty:
        return out
    out["month"] = out["_date"].apply(lambda d: d.strftime("%Y-%m"))
    out["year"] = out["_date"].apply(lambda d: d.year)
    out["period_num"] = out["_date"].apply(lambda d: get_period_key(d)[1])
    out["period_key"] = out["_date"].apply(lambda d: f"{get_period_key(d)[0]}-P{get_period_key(d)[1]:02d}")
    out["weekday"] = out["_date"].apply(lambda d: d.strftime("%A"))
    return out


def _compute_monthly_budget_baseline(budget_bills: pd.DataFrame, ref_date: date | None = None) -> pd.DataFrame:
    """Monthly outflow baseline from active budget_bills for the reference year."""
    if budget_bills is None or budget_bills.empty:
        return pd.DataFrame()
    anchor = ref_date or date.today()
    rows: list[dict] = []
    for mo in range(1, 13):
        yr = anchor.year
        target = compute_monthly_budget_target(budget_bills, yr, mo)
        p_weeks = list_period_weeks(yr, mo)
        wk_sum = 0.0
        for idx, wk_start in enumerate(p_weeks, start=1):
            wk_sum += compute_weekly_necessities_target(
                budget_bills=budget_bills,
                week_index_in_period=idx,
                weeks_in_period=max(len(p_weeks), 1),
                week_start=wk_start,
                year=yr,
                month=mo,
            )
        rows.append({
            "year": yr,
            "month": f"{yr}-{mo:02d}",
            "period_label": format_period_label(yr, mo),
            "monthly_budget_target": round(target, 2),
            "period_weeks_budget_sum": round(wk_sum, 2),
            "diff_month_vs_period_weeks": round(target - wk_sum, 2),
        })
    return pd.DataFrame(rows)


def _compute_writeoffs_summary(writeoffs: pd.DataFrame | None) -> pd.DataFrame:
    if writeoffs is None or writeoffs.empty:
        return pd.DataFrame()
    wo = writeoffs.copy()
    wo["amount"] = pd.to_numeric(wo.get("amount", 0.0), errors="coerce").fillna(0.0)
    if "active" in wo.columns:
        wo["active_bool"] = wo["active"].fillna(True).astype(bool)
    else:
        wo["active_bool"] = True
    freq_col = "frequency" if "frequency" in wo.columns else None
    rows: list[dict] = []
    for _, r in wo.iterrows():
        freq = str(r[freq_col]).strip().lower() if freq_col else "one_time"
        amt = float(r["amount"])
        monthly_equiv = amt if freq == "monthly" else (amt * 4.33 if freq == "weekly" else 0.0)
        rows.append({
            "id": r.get("id"),
            "active": bool(r["active_bool"]),
            "category": r.get("category", r.get("category_name", "Write-Off")),
            "description": r.get("description", r.get("name", "")),
            "frequency": freq,
            "amount": round(amt, 2),
            "est_monthly_equiv": round(monthly_equiv, 2),
        })
    return pd.DataFrame(rows)


def _extract_period_pair(question: str, available_periods: list[int]) -> tuple[int | None, int | None]:
    q = question.lower()
    matches = re.findall(r"\bperiod\s*(\d{1,2})\b|\b(?:p|per)\s*(\d{1,2})\b", q)
    nums = [int(a or b) for a, b in matches if (a or b)]
    if len(nums) >= 2:
        return nums[0], nums[1]
    if "period 1" in q and "5" in q:
        return 1, 5
    if 1 in available_periods and 5 in available_periods and ("compare" in q or "vs" in q or "versus" in q):
        return 1, 5
    return None, None


def _extract_specific_dates(question: str) -> list[str]:
    return re.findall(r"\b\d{4}-\d{2}-\d{2}\b", question)


def _build_data_summary(
    entries: pd.DataFrame,
    personal_expenses: pd.DataFrame,
    budget_bills: pd.DataFrame,
    writeoffs: pd.DataFrame | None = None,
    account_inflows: pd.DataFrame | None = None,
    reserve_ledger: pd.DataFrame | None = None,
    lookback_days: int = 365,
    user_question: str = "",
) -> tuple[str, pd.DataFrame, dict[str, pd.DataFrame]]:
    """Build deterministic pandas tables so Gemini can answer monthly, period, date, utility, and deduction questions."""
    today = date.today()
    cutoff = None if lookback_days <= 0 else (today - timedelta(days=lookback_days))
    window_label = "ALL TIME" if cutoff is None else f"{cutoff} to {today} ({lookback_days} days)"
    lines: list[str] = [f"Analysis window: {window_label}"]
    tables: dict[str, pd.DataFrame] = {}

    exp_period = pd.DataFrame()
    if personal_expenses is not None and not personal_expenses.empty and "expense_date" in personal_expenses.columns:
        exp = personal_expenses.copy()
        exp["amount"] = pd.to_numeric(exp.get("amount", 0.0), errors="coerce").fillna(0.0)
        if "category_name" not in exp.columns:
            exp["category_name"] = exp.get("category", "Uncategorized")
        if "subcategory_name" not in exp.columns:
            exp["subcategory_name"] = "General"
        exp_period = _add_period_columns(exp, "expense_date")
        if cutoff is not None and not exp_period.empty:
            exp_period = exp_period[exp_period["_date"] >= cutoff].copy()

    # 1. Monthly Outflow vs. Period Outflow (Actuals + Budget Baseline)
    budget_baseline = _compute_monthly_budget_baseline(budget_bills, ref_date=today)
    if not budget_baseline.empty:
        lines.append("\n### Monthly Budget Baseline vs. Period-Weeks Sum")
        lines.append(budget_baseline.to_csv(index=False))
        tables["budget_baseline"] = budget_baseline

    if not exp_period.empty:
        by_month = (
            exp_period.groupby("month", as_index=False)["amount"]
            .sum()
            .rename(columns={"amount": "monthly_actual_outflow"})
            .sort_values("month", ascending=False)
        )
        by_period = (
            exp_period.groupby(["year", "period_num", "period_key"], as_index=False)
            .agg(
                period_actual_outflow=("amount", "sum"),
                min_date=("_date", "min"),
                max_date=("_date", "max"),
                tx_count=("amount", "count"),
            )
            .sort_values(["year", "period_num"], ascending=[False, False])
        )
        lines.append("\n### Actual Outflow by Calendar Month")
        lines.append(by_month.to_csv(index=False))
        lines.append("\n### Actual Outflow by Monday-Anchored Period (with Period Dates)")
        lines.append(by_period.to_csv(index=False))
        tables["monthly_outflow"] = by_month
        tables["period_outflow"] = by_period

        cat_month = (
            exp_period.groupby(["month", "category_name", "subcategory_name"], as_index=False)["amount"]
            .sum()
            .sort_values(["month", "amount"], ascending=[False, False])
        )
        lines.append("\n### Spending by Month / Category / Subcategory")
        lines.append(cat_month.to_csv(index=False))
        tables["spending_by_month"] = cat_month

        cat_period = (
            exp_period.groupby(["year", "period_num", "category_name", "subcategory_name"], as_index=False)["amount"]
            .sum()
            .sort_values(["year", "period_num", "amount"], ascending=[False, False, False])
        )
        tables["spending_by_period"] = cat_period

        # 2. Period-vs-Period Comparison (e.g., Period 1 vs Period 5)
        avail_periods = sorted(exp_period["period_num"].unique().tolist())
        p_a, p_b = _extract_period_pair(user_question, avail_periods)
        if p_a is not None and p_b is not None:
            df_a = (
                exp_period[exp_period["period_num"] == p_a]
                .groupby(["category_name", "subcategory_name"], as_index=False)["amount"]
                .sum()
                .rename(columns={"amount": f"period_{p_a}_spent"})
            )
            df_b = (
                exp_period[exp_period["period_num"] == p_b]
                .groupby(["category_name", "subcategory_name"], as_index=False)["amount"]
                .sum()
                .rename(columns={"amount": f"period_{p_b}_spent"})
            )
            comp = pd.merge(df_a, df_b, on=["category_name", "subcategory_name"], how="outer").fillna(0.0)
            col_a = f"period_{p_a}_spent"
            col_b = f"period_{p_b}_spent"
            comp["diff_b_minus_a"] = (comp[col_b] - comp[col_a]).round(2)
            comp["pct_change"] = comp.apply(
                lambda r: round(((r[col_b] - r[col_a]) / r[col_a]) * 100.0, 1) if r[col_a] > 0 else None,
                axis=1,
            )
            comp = comp.sort_values("diff_b_minus_a", ascending=False)
            lines.append(f"\n### Comparison: Period {p_a} vs. Period {p_b} (Category / Subcategory)")
            lines.append(comp.to_csv(index=False))
            tables["period_comparison"] = comp

        # 3. Last 12 Months Utilities Summary
        yr_cutoff = today - timedelta(days=365)
        util = exp_period[
            (exp_period["_date"] >= yr_cutoff)
            & (exp_period["category_name"].astype(str).str.lower().str.contains("utilit"))
        ]
        if not util.empty:
            util_sum = (
                util.groupby(["month", "subcategory_name"], as_index=False)["amount"]
                .sum()
                .sort_values(["month", "amount"], ascending=[False, False])
            )
            lines.append("\n### Utilities Spending (Last 365 Days)")
            lines.append(f"Total Utilities (365d): {util['amount'].sum():.2f}")
            lines.append(util_sum.to_csv(index=False))
            tables["utilities_365d"] = util_sum

    # 4. Gig Income (Daily, Period, Calendar Month)
    if entries is not None and not entries.empty and "entry_date" in entries.columns:
        biz = entries.copy()
        if "entry_type" in biz.columns:
            biz = biz[biz["entry_type"] == "Business"]
        biz_p = _add_period_columns(biz, "entry_date")
        if cutoff is not None and not biz_p.empty:
            biz_p = biz_p[biz_p["_date"] >= cutoff].copy()
        if not biz_p.empty:
            for col in ("income", "miles", "mileage_ded", "hours_worked"):
                biz_p[col] = pd.to_numeric(biz_p.get(col, 0.0), errors="coerce").fillna(0.0)

            specific_dates = _extract_specific_dates(user_question)
            if specific_dates:
                day_matches = biz_p[biz_p["_date"].astype(str).isin(specific_dates)]
                if not day_matches.empty:
                    cols = [c for c in ["_date", "platform", "income", "miles", "mileage_ded", "hours_worked", "notes"] if c in day_matches.columns]
                    lines.append("\n### Exact Date Income Lookup")
                    lines.append(day_matches[cols].to_csv(index=False))

            inc_period = (
                biz_p.groupby(["year", "period_num", "period_key"], as_index=False)
                .agg(
                    gross_income=("income", "sum"),
                    miles=("miles", "sum"),
                    mileage_ded=("mileage_ded", "sum"),
                    hours=("hours_worked", "sum"),
                )
                .sort_values(["year", "period_num"], ascending=[False, False])
            )
            inc_month = (
                biz_p.groupby("month", as_index=False)
                .agg(
                    gross_income=("income", "sum"),
                    miles=("miles", "sum"),
                    mileage_ded=("mileage_ded", "sum"),
                    hours=("hours_worked", "sum"),
                )
                .sort_values("month", ascending=False)
            )
            lines.append("\n### Business Income by Period")
            lines.append(inc_period.to_csv(index=False))
            lines.append("\n### Business Income by Calendar Month")
            lines.append(inc_month.to_csv(index=False))
            tables["income_by_period"] = inc_period
            tables["income_by_month"] = inc_month

    # 5. Business Write-Offs / Deductions (One-Off + Recurring)
    wo_summary = _compute_writeoffs_summary(writeoffs)
    if not wo_summary.empty:
        lines.append("\n### Business Write-Offs / Deductions (Active & Historical)")
        lines.append(wo_summary.to_csv(index=False))
        tables["writeoffs"] = wo_summary

    # 6. Optional Inflows & Reserves
    if account_inflows is not None and not account_inflows.empty:
        inf = account_inflows.copy()
        inf["amount"] = pd.to_numeric(inf.get("amount", 0.0), errors="coerce").fillna(0.0)
        lines.append(f"\n### Account Inflows Total: {inf['amount'].sum():.2f} ({len(inf)} rows)")
    if reserve_ledger is not None and not reserve_ledger.empty:
        res_df = reserve_ledger.copy()
        res_df["amount"] = pd.to_numeric(res_df.get("amount", 0.0), errors="coerce").fillna(0.0)
        lines.append(f"\n### Reserve Ledger Total: {res_df['amount'].sum():.2f} ({len(res_df)} rows)")

    export_df = tables.get("period_comparison")
    if export_df is None or export_df.empty:
        export_df = tables.get("spending_by_month", pd.DataFrame())

    return "\n".join(lines), export_df, tables


def render_assistant_tab(
    entries: pd.DataFrame,
    personal_expenses: pd.DataFrame | None = None,
    budget_bills: pd.DataFrame | None = None,
    writeoffs: pd.DataFrame | None = None,
    account_inflows: pd.DataFrame | None = None,
    reserve_ledger: pd.DataFrame | None = None,
) -> None:
    """Interactive on-demand AI analyst backed by deterministic period, monthly, date, and write-off tables."""
    st.subheader("🤖 Ask AI — On-Demand Budget, Period & Driving Analyst")
    st.caption(
        "Python computes monthly vs. period baselines, period comparisons, utilities, and write-offs first, "
        "then Gemini explains them in plain English."
    )

    api_key = st.secrets.get("GEMINI_API_KEY", "")
    if not HAS_GENAI:
        st.warning("Add `google-genai` to `requirements.txt` and reboot the app to enable Ask AI.")
        return
    if not api_key:
        st.info(
            "To activate Ask AI, open **Streamlit Cloud → App Settings → Secrets** and add:\n\n"
            '```toml\nGEMINI_API_KEY = "your-gemini-api-key"\n```'
        )
        return

    lookback = st.selectbox(
        "Data window to analyze",
        [30, 90, 180, 365, 0],
        index=3,
        format_func=lambda d: "All time" if d == 0 else f"Last {d} days",
        key="ai_lookback_days",
    )

    st.caption("Quick prompts:")
    q1, q2, q3 = st.columns(3)
    preset = None
    if q1.button("Monthly vs. Period Outflow", use_container_width=True):
        preset = "Compare my monthly budget baseline and monthly actual outflow against my Monday-anchored period totals and dates."
    if q2.button("Compare Period 1 vs. 5", use_container_width=True):
        preset = "Compare my spending analysis of Period 1 vs. Period 5 and explain why expenses were higher or lower by category."
    if q3.button("Utilities (12m) & Sch. C", use_container_width=True):
        preset = "Summarize my utilities over the last 365 days and my Schedule C income, mileage, and recurring write-offs."

    user_q = st.chat_input("Ask anything: monthly outflow, Period 1 vs 5, specific date income, utilities, deductions...")
    prompt = preset or user_q

    if "ai_history" not in st.session_state:
        st.session_state["ai_history"] = []

    for msg in st.session_state["ai_history"]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    if prompt:
        st.session_state["ai_history"].append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        exp_df = personal_expenses if personal_expenses is not None else pd.DataFrame()
        b_df = budget_bills if budget_bills is not None else pd.DataFrame()
        summary_text, export_df, tables = _build_data_summary(
            entries=entries,
            personal_expenses=exp_df,
            budget_bills=b_df,
            writeoffs=writeoffs,
            account_inflows=account_inflows,
            reserve_ledger=reserve_ledger,
            lookback_days=lookback,
            user_question=prompt,
        )

        full_prompt = (
            "You are a concise, accurate personal finance and gig-driving analyst. "
            "Treat 'deductions' and 'write-offs' consistently for Schedule C. "
            "Clearly distinguish calendar-month outflows from Monday-anchored period dates. "
            "When comparing two periods (like Period 1 vs Period 5), cite the exact dollar and % differences "
            "and highlight the top category/subcategory drivers. Use ONLY the verified CSV tables below.\n\n"
            f"{summary_text}\n\n"
            f"User question: {prompt}"
        )

        with st.chat_message("assistant"):
            with st.spinner("Analyzing your periods, months, and write-offs..."):
                try:
                    client = genai.Client(api_key=api_key)
                    resp = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=full_prompt,
                    )
                    answer = resp.text or "No response returned."
                except Exception as exc:
                    answer = f"⚠️ AI request failed: {exc}"

            st.markdown(answer)
            st.session_state["ai_history"].append({"role": "assistant", "content": answer})

            if "period_comparison" in tables and not tables["period_comparison"].empty:
                with st.expander("📊 Period Comparison Table (CSV Source)"):
                    st.dataframe(tables["period_comparison"], hide_index=True, use_container_width=True)

            if not export_df.empty:
                st.download_button(
                    "📥 Download Underlying Data (CSV)",
                    data=export_df.to_csv(index=False).encode("utf-8"),
                    file_name="ai_analysis_data.csv",
                    mime="text/csv",
                )
