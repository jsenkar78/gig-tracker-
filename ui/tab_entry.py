from datetime import date
import pandas as pd
import streamlit as st

from data.supabase_repo import (
    get_or_create_category,
    insert_account_inflow,
    insert_personal_expense,
    insert_reserve_entry,
)


def render_entry_tab(
    entries: pd.DataFrame,
    last_odo: float,
    categories_df: pd.DataFrame | None = None,
    sb=None,
) -> None:
    """Render Personal & Bank Ledger Entry: Deposits, Reserve Transfers & Expenses."""
    st.subheader("🏦 Checking Account Deposit / Opening Balance (Non-Taxable)")
    st.caption(
        "Log your starting bank balance or non-taxable deposits (gifts, support, refunds, transfers) "
        "so your checking account balance reconciles without affecting Schedule C taxes."
    )

    with st.form("add_inflow_form", clear_on_submit=True):
        i1, i2, i3 = st.columns(3)
        inf_date = i1.date_input("Date", value=date.today(), key="inf_date_input")
        inf_type = i2.selectbox("Deposit Type", ["Non-Taxable Deposit", "Opening Balance"], key="inf_type_select")
        inf_amt = i3.number_input("Amount ($)", min_value=0.0, step=0.01, key="inf_amt_input")

        i4, i5 = st.columns(2)
        inf_source = i4.text_input("Source (optional)", placeholder="e.g. Nov 1 Checking Balance, Gift / Support")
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
    st.subheader("🛡️ Tax & Car Repair Reserve Ledger")
    st.caption(
        "Transfer In moves money from your main checking into Tax Reserve or Car Repair Reserve "
        "(reducing main checking spendable cash). Withdrawal lowers that reserve bucket when you pay taxes or car repairs."
    )

    with st.form("add_reserve_form", clear_on_submit=True):
        r1, r2, r3 = st.columns(3)
        res_date = r1.date_input("Date", value=date.today(), key="res_date_input")
        res_bucket = r2.selectbox("Reserve Bucket", ["Tax Reserve", "Car Repair Reserve"], key="res_bucket_select")
        res_dir = r3.selectbox("Action", ["Transfer In", "Withdrawal"], key="res_dir_select")

        r4, r5 = st.columns(2)
        res_amt = r4.number_input("Amount ($)", min_value=0.0, step=0.01, key="res_amt_input")
        res_notes = r5.text_input(
            "Notes (optional)",
            placeholder="e.g. Weekly set-aside, Brake pads, Quarterly tax",
            key="res_notes_input",
        )

        if st.form_submit_button("💾 Save Reserve Entry"):
            if float(res_amt) <= 0:
                st.error("❌ Please enter an amount greater than $0.00.")
            else:
                try:
                    insert_reserve_entry(
                        {
                            "entry_date": res_date.isoformat(),
                            "bucket": res_bucket,
                            "direction": res_dir,
                            "amount": float(res_amt),
                            "notes": (res_notes or "").strip(),
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Saved {res_dir} of ${float(res_amt):,.2f} for {res_bucket}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not save reserve entry: {exc}")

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
            placeholder="e.g. Groceries, Utilities, Entertainment",
            key="exp_new_main_txt",
        )
        chosen_sub = c_new2.text_input(
            "First Subcategory Name",
            placeholder="e.g. Meat & Protein, Electric, Bar & Restaurant",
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
                placeholder="e.g. Pantry & Dry Goods, Gas, Visa",
                key="exp_new_sub_txt",
            )
        else:
            chosen_sub = selected_sub

    with st.form("add_expense_form", clear_on_submit=True):
        e1, e2, e3 = st.columns(3)
        exp_date = e1.date_input("Expense Date", value=date.today())
        exp_amt = e2.number_input("Amount ($)", min_value=0.0, step=0.01)
        exp_merchant = e3.text_input("Merchant / Store (optional)", placeholder="e.g. Giant Eagle, Verizon")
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
