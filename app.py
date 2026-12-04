import streamlit as st

from data.supabase_repo import (
    get_supabase_client,
    load_budget_bills,
    load_entries,
    load_expense_categories,
    load_personal_expenses,
    load_tax_profile,
    load_writeoffs,
)
from ui.tab_breakdown import render_breakdown_tab
from ui.tab_budget import render_budget_tab
from ui.tab_entry import render_entry_tab
from ui.tab_settings import render_settings_tab

st.set_page_config(page_title="Gig Tracker", page_icon="🚗", layout="wide")
st.title("🚗 Gig Income, Tax & Budget Tracker")

sb = get_supabase_client()
entries = load_entries(sb=sb)
writeoffs = load_writeoffs(sb=sb)
budget_bills = load_budget_tab_bills = load_budget_bills(sb=sb)
categories_df = load_expense_categories(sb=sb)
personal_expenses = load_personal_expenses(sb=sb)

tax_profile = load_tax_profile(sb=sb)
if "local_tax_profile_override" in st.session_state:
    tax_profile.update(st.session_state["local_tax_profile_override"])

last_odo = float(entries.sort_values("entry_date").iloc[-1]["odo_end"]) if not entries.empty else 0.0

tab_entry, tab_view, tab_budget, tab_settings = st.tabs(
    [
        "➕ Add Entry",
        "📊 View / Weekly Breakdown",
        "💰 Weekly Budget & Variance",
        "⚙️ Write-offs, Bills & Tax Profile",
    ]
)

with tab_entry:
    render_entry_tab(
        entries=entries,
        last_odo=last_odo,
        categories_df=categories_df,
        sb=sb,
    )

with tab_view:
    render_breakdown_tab(entries=entries, writeoffs=writeoffs, tax_profile=tax_profile, sb=sb)

with tab_budget:
    render_budget_tab(
        entries=entries,
        writeoffs=writeoffs,
        budget_bills=budget_bills,
        tax_profile=tax_profile,
        personal_expenses=personal_expenses,
    )

with tab_settings:
    render_settings_tab(
        writeoffs=writeoffs,
        budget_bills=budget_bills,
        tax_profile=tax_profile,
        categories_df=categories_df,
        sb=sb,
    )
