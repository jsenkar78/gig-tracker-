from datetime import date, timedelta
import pandas as pd
import streamlit as st

try:
    from google import genai
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False


def _build_data_summary(
    entries: pd.DataFrame,
    personal_expenses: pd.DataFrame,
    budget_bills: pd.DataFrame,
    lookback_days: int = 180,
) -> tuple[str, pd.DataFrame]:
    """Use pandas to pre-compute exact metrics so the AI never hallucinates math."""
    cutoff = date.today() - timedelta(days=lookback_days)
    lines: list[str] = [f"Analysis window: {cutoff} to {date.today()} ({lookback_days} days)"]

    # 1. Spending by month + category + subcategory
    export_df = pd.DataFrame()
    if personal_expenses is not None and not personal_expenses.empty:
        exp = personal_expenses.copy()
        exp = exp[exp["expense_date"] >= cutoff]
        if not exp.empty:
            exp["month"] = exp["expense_date"].apply(lambda d: d.strftime("%Y-%m"))
            exp["weekday"] = exp["expense_date"].apply(lambda d: d.strftime("%A"))
            cat_month = (
                exp.groupby(["month", "category_name", "subcategory_name"], as_index=False)["amount"]
                .sum()
                .sort_values(["month", "amount"], ascending=[False, False])
            )
            lines.append("\n### Personal Expenses by Month / Category / Subcategory")
            lines.append(cat_month.to_csv(index=False))
            export_df = cat_month

    # 2. Active budget targets
    if budget_bills is not None and not budget_bills.empty:
        act_b = budget_bills[budget_bills["active"] == True].copy()
        if not act_b.empty:
            cols = [c for c in ["category", "subcategory_name", "amount", "schedule_type", "due_day"] if c in act_b.columns]
            lines.append("\n### Active Budget Targets")
            lines.append(act_b[cols].to_csv(index=False))

    # 3. Gig income & productivity by day of week
    if entries is not None and not entries.empty:
        biz = entries[(entries["entry_type"] == "Business") & (entries["entry_date"] >= cutoff)].copy()
        if not biz.empty:
            biz["weekday"] = biz["entry_date"].apply(lambda d: d.strftime("%A"))
            biz["month"] = biz["entry_date"].apply(lambda d: d.strftime("%Y-%m"))
            by_day = biz.groupby("weekday", as_index=False).agg(
                shifts=("id", "count"),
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

    return "\n".join(lines), export_df


def render_assistant_tab(
    entries: pd.DataFrame,
    personal_expenses: pd.DataFrame | None = None,
    budget_bills: pd.DataFrame | None = None,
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
        summary_text, export_df = _build_data_summary(entries, exp_df, b_df, lookback_days=lookback)

        full_prompt = (
            "You are a concise, practical personal finance and gig-driving analyst. "
            "Use ONLY the exact verified CSV numbers below. Never invent numbers.\n\n"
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
