from datetime import date
import pandas as pd
import streamlit as st

from config.irs_rules import PLATFORMS, get_mileage_rate
from data.supabase_repo import (
    get_or_create_category,
    insert_account_inflow,
    insert_entry,
    insert_personal_expense,
)


def render_entry_tab(
    entries: pd.DataFrame,
    last_odo: float,
    categories_df: pd.DataFrame | None = None,
    sb=None,
) -> None:
    """Render Personal & Bank Ledger Entry: Unified Driving Log, Deposits & Expenses."""
    st.subheader("🚗 Log Daily Driving (Business & Personal Odometer)")

    pending_warning = st.session_state.pop("pending_odo_warning", None)
    if pending_warning:
        st.warning(pending_warning)

    with st.form("add_entry", clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            entry_type = st.selectbox("Entry Type", ["Business", "Personal"])

            if entry_type == "Business":
                entry_date = st.date_input("Date", value=date.today(), max_value=date.today())
                platform = st.selectbox("Platform", PLATFORMS)
                income = st.number_input("Gig Income ($)", min_value=0.0, step=0.01)
                hours_worked = st.number_input("Hours Worked (Active)", min_value=0.0, step=0.1)
                start_date = end_date = entry_date
            else:
                date_range = st.date_input(
                    "Date Range",
                    value=(date.today(), date.today()),
                    max_value=date.today(),
                )
                if isinstance(date_range, tuple) and len(date_range) == 2:
                    start_date, end_date = date_range
                elif isinstance(date_range, (list, tuple)) and len(date_range) == 1:
                    start_date = end_date = date_range[0]
                else:
                    start_date = end_date = date_range
                entry_date = start_date
                platform = "N/A"
                income = 0.0
                hours_worked = 0.0

        with col2:
            odo_start = st.number_input("Odometer start", min_value=0.0, step=0.1, value=float(last_odo))
            odo_end = st.number_input("Odometer end", min_value=0.0, step=0.1, value=float(last_odo))

        notes = st.text_input("Notes (optional)")
        submitted = st.form_submit_button("💾 Save Driving Entry")

        if submitted:
            if odo_end <= odo_start:
                st.error("❌ End odometer must be greater than start.")
            elif entry_type == "Business" and hours_worked <= 0:
                st.error("❌ Error: You must enter Hours Worked for Business entries to keep your hourly wage accurate.")
            else:
                try:
                    final_income = float(income) if entry_type == "Business" else 0.0
                    final_platform = platform if entry_type == "Business" else "N/A"
                    final_hours = float(hours_worked) if entry_type == "Business" else 0.0
                    final_notes = (notes or "").strip()

                    if entry_type == "Business" and not entries.empty:
                        past_entries = entries[entries["entry_date"] < entry_date].sort_values("entry_date")
                        if not past_entries.empty:
                            prev_odo = float(past_entries.iloc[-1]["odo_end"])
                            if float(odo_start) != prev_odo and float(odo_start) != 0.0:
                                st.session_state["pending_odo_warning"] = (
                                    f"⚠️ Odometer mismatch: Last logged entry ended at {prev_odo:,.1f}, "
                                    f"but you started at {float(odo_start):,.1f}. Did you forget to log a personal trip?"
                                )

                    if entry_type == "Personal" and start_date != end_date:
                        prefix = f"Personal Trip: {start_date} to {end_date}."
                        final_notes = f"{prefix} {final_notes}".strip()

                    insert_entry(
                        {
                            "entry_date": entry_date.isoformat(),
                            "entry_type": entry_type,
                            "platform": final_platform,
                            "income": final_income,
                            "odo_start": float(odo_start),
                            "odo_end": float(odo_end),
                            "hours_worked": final_hours,
                            "notes": final_notes,
                        },
                        sb=sb,
                    )

                    miles = float(odo_end) - float(odo_start)
                    _ = get_mileage_rate(entry_date)
                    msg = f"✅ Saved {entry_type} on {entry_date} | {miles:.1f} miles."
                    if entry_type == "Business":
                        hourly = final_income / final_hours if final_hours > 0 else 0.0
                        msg += f" | Income: ${final_income:.2f} | Hours: {final_hours:.1f} | Hourly: ${hourly:.2f}/hr"

                    st.success(msg)
                    st.rerun()
                except Exception as exc:
                    st.error(f"Save failed: {exc}")

    st.divider()
    st.subheader("🏦 Checking Account Deposit / Opening Balance (Non-Taxable)")
    st.caption(
        "Log your starting bank balance or non-taxable deposits (gifts, support, refunds, transfers) "
        "so your checking account balance reconciles without affecting Schedule C taxes."
    )

    with st.form("add_inflow_form", clear_on_submit=True):
        i1, i2, i3 = st.columns(3)
        inf_date = i1.date_input("Date", value=date.today(), max_value=date.today(), key="inf_date_input")
        inf_type = i2.selectbox("Deposit Type", ["Non-Taxable Deposit", "Opening Balance"], key="inf_type_select")
        inf_amt = i3.number_input("Amount ($)", min_value=0.0, step=0.01, key="inf_amt_input")

        i4, i5 = st.columns(2)
        inf_source = i4.text_input("Source (optional)", placeholder="e.g. Jan 1 Starting Balance, Gift / Support")
        inf_notes = i5.text_input("Notes (optional)", key="inf_notes_input")

        if st.form_submit_button("💾 Save Bank Inflow"):
            if float(inf_amt) <= 0:
                st.error("❌ Please enter an amount greater than $0.00.")
            else:
                try:
                    insert_account_inflow(
                        {
                            "inflow_date": inf_date.isoformat(),
                            "inflow_type": inf_type,
                            "source_name": (inf_source or "").strip(),
                            "amount": float(inf_amt),
                            "notes": (inf_notes or "").strip(),
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Saved {inf_type}: ${float(inf_amt):,.2f}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not save bank inflow: {exc}")

    st.divider()
    st.subheader("💳 Log Outgoing Expense (Category → Subcategory)")
    st.caption(
        "Dropdowns only show categories and subcategories you have created. "
        "Choose '➕ New Category' or '➕ New Subcategory' to save a new one automatically."
    )

    cat_df = categories_df if categories_df is not None and not categories_df.empty else pd.DataFrame()
    if not cat_df.empty and "active" in cat_df.columns:
        cat_df = cat_df[cat_df["active"] == True]

    main_cats = sorted(cat_df["category_name"].dropna().unique().tolist()) if not cat_df.empty else []
    main_options = main_cats + ["➕ New Category"] if main_cats else ["➕ New Category"]

    selected_main = st.selectbox("Main Category", options=main_options, key="exp_main_cat")

    if selected_main == "➕ New Category":
        c_new1, c_new2 = st.columns(2)
        chosen_main = c_new1.text_input(
            "New Main Category Name",
            placeholder="e.g. Groceries, Entertainment, Bills",
            key="exp_new_main_txt",
        )
        chosen_sub = c_new2.text_input(
            "First Subcategory Name",
            placeholder="e.g. Meat & Proteins, Fast Food",
            key="exp_new_sub_for_cat_txt",
        )
    else:
        chosen_main = selected_main
        sub_cats = sorted(
            cat_df[cat_df["category_name"] == selected_main]["subcategory_name"].dropna().unique().tolist()
        )
        sub_options = sub_cats + ["➕ New Subcategory"] if sub_cats else ["➕ New Subcategory"]
        selected_sub = st.selectbox("Subcategory", options=sub_options, key="exp_sub_cat")

        if selected_sub == "➕ New Subcategory":
            chosen_sub = st.text_input(
                f"New Subcategory under '{selected_main}'",
                placeholder="e.g. Paper Products, Sit-Down Dinner",
                key="exp_new_sub_txt",
            )
        else:
            chosen_sub = selected_sub

    with st.form("add_expense_form", clear_on_submit=True):
        e1, e2, e3 = st.columns(3)
        exp_date = e1.date_input("Expense Date", value=date.today(), max_value=date.today())
        exp_amt = e2.number_input("Amount ($)", min_value=0.0, step=0.01)
        exp_merchant = e3.text_input("Merchant / Store (optional)", placeholder="e.g. Giant Eagle, Ale Mary's")
        exp_notes = st.text_input("Notes (optional)")

        if st.form_submit_button("💾 Save Expense"):
            if not (chosen_main or "").strip():
                st.error("❌ Please select or enter a Main Category.")
            elif not (chosen_sub or "").strip():
                st.error("❌ Please select or enter a Subcategory.")
            elif float(exp_amt) <= 0:
                st.error("❌ Please enter an amount greater than $0.00.")
            else:
                try:
                    cat_id = get_or_create_category(chosen_main, chosen_sub, sb=sb)
                    insert_personal_expense(
                        {
                            "expense_date": exp_date.isoformat(),
                            "category_id": int(cat_id),
                            "merchant": (exp_merchant or "").strip(),
                            "amount": float(exp_amt),
                            "notes": (exp_notes or "").strip(),
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Saved ${float(exp_amt):,.2f} under {chosen_main.strip()} → {chosen_sub.strip()}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not save expense: {exc}")
