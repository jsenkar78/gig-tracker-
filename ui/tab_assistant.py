from datetime import date, timedelta
import pandas as pd
import streamlit as st

try:
    from google import genai
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False


def _canonical_deductions_summary(
    business_write_offs: pd.DataFrame | None,
    recurring_write_offs: pd.DataFrame | None = None,
    cutoff: date | None = None,
) -> tuple[float, float, float, pd.DataFrame]:
    """Normalize one-off and recurring business write-offs into one total."""
    one_off_total = 0.0
    recurring_total = 0.0
    rows: list[dict] = []

    if business_write_offs is not None and not business_write_offs.empty:
        wo = business_write_offs.copy()
        date_col = next((c for c in ("expense_date", "entry_date", "created_at") if c in wo.columns), None)
        if cutoff is not None and date_col is not None:
            parsed = pd.to_datetime(wo[date_col], errors="coerce").dt.date
            wo = wo[parsed.isna() | (parsed >= cutoff)]
        amt_col = next((c for c in ("amount", "deduction_amount", "write_off_amount") if c in wo.columns), None)
        if amt_col is not None:
            wo[amt_col] = pd.to_numeric(wo[amt_col], errors="coerce").fillna(0.0)
            one_off_total = float(wo[amt_col].sum())
            label_col = next((c for c in ("category_name", "category", "description", "name") if c in wo.columns), None)
            for _, r in wo.iterrows():
                rows.append({
                    "type": "one_off_write_off",
                    "item": str(r[label_col]) if label_col else "Business Write-Off",
                    "amount": float(r[amt_col]),
                })

    if recurring_write_offs is not None and not recurring_write_offs.empty:
        rec = recurring_write_offs.copy()
        if "active" in rec.columns:
            rec = rec[rec["active"] == True]
        amt_col = next((c for c in ("amount", "monthly_amount", "deduction_amount") if c in rec.columns), None)
        if amt_col is not None:
            rec[amt_col] = pd.to_numeric(rec[amt_col], errors="coerce").fillna(0.0)
            if "business_use_pct" in rec.columns:
                pct = pd.to_numeric(rec["business_use_pct"], errors="coerce").fillna(100.0) / 100.0
                rec["_effective_amount"] = rec[amt_col] * pct
            else:
                rec["_effective_amount"] = rec[amt_col]
            recurring_total = float(rec["_effective_amount"].sum())
            label_col = next((c for c in ("name", "subcategory_name", "category", "description") if c in rec.columns), None)
            for _, r in rec.iterrows():
                rows.append({
                    "type": "recurring_write_off",
                    "item": str(r[label_col]) if label_col else "Recurring Write-Off",
                    "amount": float(r["_effective_amount"]),
                })

    total_write_offs = one_off_total + recurring_total
    breakdown_df = pd.DataFrame(rows)
    return one_off_total, recurring_total, total_write_offs, breakdown_df


def _build_data_summary(
    entries: pd.DataFrame,
    personal_expenses: pd.DataFrame,
    budget_bills: pd.DataFrame,
    lookback_days: int = 180,
    business_write_offs: pd.DataFrame | None = None,
    recurring_write_offs: pd.DataFrame | None = None,
    compliance_summary: dict | None = None,
) -> tuple[str, pd.DataFrame]:
    """Use pandas to pre-compute exact metrics so the AI never hallucinates math."""
    cutoff = date.today() - timedelta(days=lookback_days)
    lines: list[str] = [f"Analysis window: {cutoff} to {date.today()} ({lookback_days} days)"]

    # 1. Spending by month + category + subcategory
    export_df = pd.DataFrame()
    if personal_expenses is not None and not personal_expenses.empty:
        exp = personal_expenses.copy()
        if "expense_date" in exp.columns:
            parsed_exp = pd.to_datetime(exp["expense_date"], errors="coerce").dt.date
            exp = exp[parsed_exp.notna() & (parsed_exp >= cutoff)].copy()
            exp["expense_date"] = parsed_exp[exp.index]
        if not exp.empty:
            exp["month"] = exp["expense_date"].apply(lambda d: d.strftime("%Y-%m"))
            exp["weekday"] = exp["expense_date"].apply(lambda d: d.strftime("%A"))
            group_cols = [c for c in ("month", "category_name", "subcategory_name") if c in exp.columns]
            if group_cols and "amount" in exp.columns:
                exp["amount"] = pd.to_numeric(exp["amount"], errors="coerce").fillna(0.0)
                cat_month = (
                    exp.groupby(group_cols, as_index=False)["amount"]
                    .sum()
                    .sort_values(group_cols[:1] + ["amount"], ascending=[False, False])
                )
                lines.append("\n### Personal Expenses by Month / Category / Subcategory")
                lines.append(cat_month.to_csv(index=False))
                export_df = cat_month

    # 2. Active budget targets
    if budget_bills is not None and not budget_bills.empty:
        act_b = budget_bills.copy()
        if "active" in act_b.columns:
            act_b = act_b[act_b["active"] == True]
        if not act_b.empty:
            cols = [c for c in ["category", "subcategory_name", "amount", "schedule_type", "due_day"] if c in act_b.columns]
            lines.append("\n### Active Budget Targets")
            lines.append(act_b[cols].to_csv(index=False))

    # 3. Gig income & productivity by day of week + calendar month
    total_gross = 0.0
    total_mileage_ded = 0.0
    if entries is not None and not entries.empty:
        biz = entries.copy()
        if "entry_type" in biz.columns:
            biz = biz[biz["entry_type"] == "Business"]
        if "entry_date" in biz.columns:
            parsed_biz = pd.to_datetime(biz["entry_date"], errors="coerce").dt.date
            biz = biz[parsed_biz.notna() & (parsed_biz >= cutoff)].copy()
            biz["entry_date"] = parsed_biz[biz.index]
        if not biz.empty:
            biz["weekday"] = biz["entry_date"].apply(lambda d: d.strftime("%A"))
            biz["month"] = biz["entry_date"].apply(lambda d: d.strftime("%Y-%m"))
            for col in ("income", "miles", "mileage_ded", "hours_worked"):
                if col in biz.columns:
                    biz[col] = pd.to_numeric(biz[col], errors="coerce").fillna(0.0)
                else:
                    biz[col] = 0.0

            total_gross = float(biz["income"].sum())
            total_mileage_ded = float(biz["mileage_ded"].sum())

            by_day = biz.groupby("weekday", as_index=False).agg(
                shifts=("id", "count") if "id" in biz.columns else ("income", "count"),
                income=("income", "sum"),
                miles=("miles", "sum"),
                hours=("hours_worked", "sum"),
            )
            by_day["$/hr"] = (by_day["income"] / by_day["hours"].replace(0, pd.NA)).round(2)
            by_day["$/mi"] = (by_day["income"] / by_day["miles"].replace(0, pd.NA)).round(2)
            lines.append("\n### Business Driving Productivity by Day of Week")
            lines.append(by_day.to_csv(index=False))

            by_month = biz.groupby("month", as_index=False).agg(
                income=("income", "sum"),
                miles=("miles", "sum"),
                mileage_ded=("mileage_ded", "sum"),
                hours=("hours_worked", "sum"),
            )
            lines.append("\n### Business Summary by Calendar Month")
            lines.append(by_month.to_csv(index=False))

    # 4. Canonical Deductions / Write-Offs & Schedule C Reconciliation
    one_off_wo, recurring_wo, total_wo, wo_df = _canonical_deductions_summary(
        business_write_offs=business_write_offs,
        recurring_write_offs=recurring_write_offs,
        cutoff=cutoff,
    )
    if compliance_summary:
        gross = float(compliance_summary.get("gross_income", total_gross))
        mileage = float(compliance_summary.get("mileage_deduction", total_mileage_ded))
        table_wo = float(compliance_summary.get("business_write_offs", total_wo))
        est_net = float(compliance_summary.get("est_schedule_c_net_profit", gross - mileage - table_wo))
        lines.append("\n### Canonical Schedule C / Deductions Summary (Single Source of Truth)")
        lines.append(
            pd.DataFrame([{
                "gross_income": round(gross, 2),
                "mileage_deduction": round(mileage, 2),
                "one_off_write_offs": round(one_off_wo, 2),
                "recurring_write_offs": round(recurring_wo, 2),
                "table_business_write_offs": round(table_wo, 2),
                "total_deductions_and_write_offs": round(mileage + max(total_wo, table_wo), 2),
                "est_schedule_c_net_profit": round(est_net, 2),
            }]).to_csv(index=False)
        )
    else:
        est_net = total_gross - total_mileage_ded - total_wo
        lines.append("\n### Canonical Deductions & Write-Offs Summary")
        lines.append(
            pd.DataFrame([{
                "gross_income": round(total_gross, 2),
                "mileage_deduction": round(total_mileage_ded, 2),
                "one_off_write_offs": round(one_off_wo, 2),
                "recurring_write_offs": round(recurring_wo, 2),
                "total_write_offs": round(total_wo, 2),
                "est_schedule_c_net_profit": round(est_net, 2),
            }]).to_csv(index=False)
        )

    if not wo_df.empty:
        lines.append("\n### Deduction & Write-Off Line Items (Deductions == Write-Offs)")
        lines.append(wo_df.to_csv(index=False))

    return "\n".join(lines), export_df


def render_assistant_tab(
    entries: pd.DataFrame,
    personal_expenses: pd.DataFrame | None = None,
    budget_bills: pd.DataFrame | None = None,
    business_write_offs: pd.DataFrame | None = None,
    recurring_write_offs: pd.DataFrame | None = None,
    compliance_summary: dict | None = None,
) -> None:
    """Interactive on-demand AI analyst backed by exact pandas summaries."""
    st.subheader("🤖 Ask AI — On-Demand Budget & Driving Analyst")
    st.caption(
        "Python calculates your exact totals from Supabase first, then Gemini analyzes them. "
        "Nothing is saved permanently unless you download it."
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
        [30, 90, 180, 365],
        index=1,
        format_func=lambda d: f"Last {d} days",
        key="ai_lookback_days",
    )

    st.caption("Quick prompts:")
    q1, q2, q3 = st.columns(3)
    preset = None
    if q1.button("Cutbacks (Groceries / Ent.)", use_container_width=True):
        preset = "Break down what I spent in Entertainment and Groceries compared to my budget and suggest where I can cut costs."
    if q2.button("Most Productive Day", use_container_width=True):
        preset = "Which day of the week is consistently my most productive based on $/hr, $/mi, and total income?"
    if q3.button("Overall Spending Check", use_container_width=True):
        preset = "Summarize my biggest spending categories, any unbudgeted leaks, and how my gig income compares."

    user_q = st.chat_input("Ask anything about your budget, expenses, or driving...")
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
        summary_text, export_df = _build_data_summary(
            entries=entries,
            personal_expenses=exp_df,
            budget_bills=b_df,
            lookback_days=lookback,
            business_write_offs=business_write_offs,
            recurring_write_offs=recurring_write_offs,
            compliance_summary=compliance_summary,
        )

        full_prompt = (
            "You are a concise, practical personal finance and gig-driving analyst. "
            "Treat 'deductions' and 'write-offs' as the same bucket in Schedule C reporting. "
            "Use ONLY the exact verified CSV numbers below. Never invent numbers or omit "
            "mileage, one-off write-offs, or recurring write-offs when reporting net profit.\n\n"
            f"{summary_text}\n\n"
            f"User question: {prompt}"
        )

        with st.chat_message("assistant"):
            with st.spinner("Analyzing your numbers..."):
                try:
                    client = genai.Client(api_key=api_key)
                    resp = client.models.generate_content(
                        model="gemini-3.5-flash-lite",
                        contents=full_prompt,
                    )
                    answer = resp.text or "No response returned."
                except Exception as exc:
                    answer = f"⚠️ AI request failed: {exc}"

            st.markdown(answer)
            st.session_state["ai_history"].append({"role": "assistant", "content": answer})

            if not export_df.empty:
                st.download_button(
                    "📥 Download Underlying Data (CSV)",
                    data=export_df.to_csv(index=False).encode("utf-8"),
                    file_name="ai_analysis_data.csv",
                    mime="text/csv",
                )
