import streamlit as st

from data.supabase_repo import (
    get_supabase_client,
    load_account_inflows,
    load_budget_bills,
    load_entries,
    load_expense_categories,
    load_personal_expenses,
    load_reserve_ledger,
    load_tax_profile,
    load_writeoffs,
)
from ui.tab_assistant import render_assistant_tab
from ui.tab_breakdown import render_breakdown_tab
from ui.tab_budget import render_budget_tab
from ui.tab_entry import render_entry_tab
from ui.tab_mileage import render_mileage_tab
from ui.tab_settings import (
    render_business_settings_tab,
    render_personal_settings_tab,
)

st.set_page_config(page_title="Gig & Personal Ledger", page_icon="🚗", layout="wide")
st.title("🚗 Personal Bank Ledger & Business Tax Tracker")

if "workspace" not in st.session_state:
    st.session_state["workspace"] = "Personal"

b_col1, b_col2 = st.columns(2)
if b_col1.button(
    "🏠 Personal & Bank Ledger",
    type="primary" if st.session_state["workspace"] == "Personal" else "secondary",
    use_container_width=True,
):
    st.session_state["workspace"] = "Personal"
    st.rerun()

if b_col2.button(
    "🚗 Business & Taxes",
    type="primary" if st.session_state["workspace"] == "Business" else "secondary",
    use_container_width=True,
):
    st.session_state["workspace"] = "Business"
    st.rerun()

st.divider()

sb = get_supabase_client()
entries = load_entries(sb=sb)
writeoffs = load_writeoffs(sb=sb)
budget_bills = load_budget_bills(sb=sb)
categories_df = load_expense_categories(sb=sb)
personal_expenses = load_personal_expenses(sb=sb)
account_inflows = load_account_inflows(sb=sb)
reserve_ledger = load_reserve_ledger(sb=sb)

tax_profile = load_tax_profile(sb=sb)
if "local_tax_profile_override" in st.session_state:
    tax_profile.update(st.session_state["local_tax_profile_override"])

last_odo = float(entries.sort_values("entry_date").iloc[-1]["odo_end"]) if not entries.empty else 0.0

if st.session_state["workspace"] == "Personal":
    tab_p_entry, tab_p_budget, tab_p_settings, tab_p_ai = st.tabs(
        [
            "➕ Deposits, Reserves & Expenses",
            "🏦 Period Budget & Ledger",
            "🏷️ Categories & Budget Setup",
            "🤖 Ask AI",
        ]
    )

    with tab_p_entry:
        render_entry_tab(
            entries=entries,
            last_odo=last_odo,
            categories_df=categories_df,
            sb=sb,
        )

    with tab_p_budget:
        render_budget_tab(
            entries=entries,
            writeoffs=writeoffs,
            budget_bills=budget_bills,
            tax_profile=tax_profile,
            personal_expenses=personal_expenses,
            account_inflows=account_inflows,
            reserve_ledger=reserve_ledger,
            sb=sb,
        )

    with tab_p_settings:
        render_personal_settings_tab(
            budget_bills=budget_bills,
            categories_df=categories_df,
            sb=sb,
        )

    with tab_p_ai:
        render_assistant_tab(
            entries=entries,
            personal_expenses=personal_expenses,
            budget_bills=budget_bills,
            writeoffs=writeoffs,
            account_inflows=account_inflows,
            reserve_ledger=reserve_ledger,
        )

else:
    tab_b_mileage, tab_b_breakdown, tab_b_settings = st.tabs(
        [
            "🚗 Mileage & Time",
            "📊 Schedule C & Tax Breakdown",
            "💼 Business Write-Offs & Tax Profile",
        ]
    )

    with tab_b_mileage:
        render_mileage_tab(
            entries=entries,
            last_odo=last_odo,
            sb=sb,
        )

    with tab_b_breakdown:
        render_breakdown_tab(
            entries=entries,
            writeoffs=writeoffs,
            tax_profile=tax_profile,
            sb=sb,
        )

    with tab_b_settings:
        render_business_settings_tab(
            writeoffs=writeoffs,
            tax_profile=tax_profile,
            sb=sb,
        )
