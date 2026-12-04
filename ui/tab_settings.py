import pandas as pd
import streamlit as st

from config.irs_rules import FILING_STATUSES
from config.state_taxes import STATE_TAX_RULES, get_state_rule
from data.supabase_repo import (
    DEFAULT_TAX_PROFILE,
    delete_budget_bill,
    delete_expense_category,
    delete_writeoff,
    get_or_create_category,
    insert_budget_bill,
    insert_writeoff,
    save_tax_profile,
    update_budget_bill,
    update_writeoff,
)

SCHEDULE_TYPES = ["weekly", "specific_week", "per_period"]
WRITEOFF_FREQUENCIES = ["monthly", "weekly", "one_time"]


def _render_business_writeoffs_section(writeoffs: pd.DataFrame, sb=None) -> None:
    st.subheader("💼 Business Write-Offs (Schedule C Feed Only)")
    st.caption(
        "Schedule C and your tax waterfall pull exclusively from Business Mileage and Business Write-offs "
        "(including one-time business purchases). Personal budget items and daily expenses never feed Schedule C."
    )

    if writeoffs is not None and not writeoffs.empty:
        cols = [c for c in ["id", "name", "amount", "frequency", "writeoff_date", "active"] if c in writeoffs.columns]
        st.dataframe(writeoffs[cols], use_container_width=True, hide_index=True)

        st.markdown("#### Edit a business write-off")
        wo_ids = writeoffs["id"].tolist()
        edit_id = st.selectbox(
            "Choose a write-off to edit",
            options=wo_ids,
            format_func=lambda i: f"#{i} — {writeoffs.loc[writeoffs['id'] == i, 'name'].iloc[0]}",
            key="edit_wo_select",
        )
        row = writeoffs.loc[writeoffs["id"] == edit_id].iloc[0]

        with st.form("edit_writeoff_form"):
            e1, e2, e3, e4 = st.columns(4)
            new_name = e1.text_input("Name", value=str(row["name"]))
            new_amt = e2.number_input("Amount ($)", value=float(row["amount"]), min_value=0.0, step=0.01)
            cur_freq = str(row["frequency"]).lower()
            freq_idx = WRITEOFF_FREQUENCIES.index(cur_freq) if cur_freq in WRITEOFF_FREQUENCIES else 0
            new_freq = e3.selectbox("Frequency", WRITEOFF_FREQUENCIES, index=freq_idx)
            new_active = e4.checkbox("Active", value=bool(row["active"]))

            cur_wdate = row["writeoff_date"] if "writeoff_date" in row and pd.notna(row["writeoff_date"]) else None
            new_wdate = st.date_input("Date (used for one-time write-offs)", value=cur_wdate)

            if st.form_submit_button("💾 Save write-off changes"):
                try:
                    payload = {
                        "name": new_name.strip(),
                        "amount": float(new_amt),
                        "frequency": new_freq,
                        "active": bool(new_active),
                    }
                    if new_wdate is not None:
                        payload["writeoff_date"] = new_wdate.isoformat()
                    update_writeoff(int(edit_id), payload, sb=sb)
                    st.success(f"✅ Updated write-off #{edit_id}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Update failed: {exc}")

        st.markdown("#### Delete a business write-off")
        del_id = st.selectbox(
            "Choose a write-off to delete permanently",
            options=wo_ids,
            format_func=lambda i: f"#{i} — {writeoffs.loc[writeoffs['id'] == i, 'name'].iloc[0]}",
            key="del_wo_select",
        )
        if st.button("🗑️ Delete write-off permanently", key="del_wo_btn"):
            try:
                delete_writeoff(int(del_id), sb=sb)
                st.success(f"🗑️ Deleted write-off #{del_id}")
                st.rerun()
            except Exception as exc:
                st.error(f"Delete failed: {exc}")
    else:
        st.info("No business write-offs yet. Add a recurring or one-time business write-off below.")

    st.markdown("#### Add business write-off (recurring or one-time)")
    wfreq_pick = st.selectbox("Frequency", WRITEOFF_FREQUENCIES, key="add_wo_freq_pick")
    with st.form("add_writeoff_form", clear_on_submit=True):
        wcol1, wcol2, wcol3 = st.columns(3)
        wname = wcol1.text_input("Name", placeholder="e.g. Phone Mount / Gridwise Plus")
        wamount = wcol2.number_input("Amount ($)", min_value=0.0, step=0.01)
        wdate = wcol3.date_input("Date", disabled=(wfreq_pick != "one_time"))

        if st.form_submit_button("💾 Save write-off"):
            if not wname.strip():
                st.error("❌ Please enter a write-off name.")
            elif float(wamount) <= 0:
                st.error("❌ Please enter an amount greater than $0.00.")
            else:
                try:
                    insert_writeoff(
                        {
                            "name": wname.strip(),
                            "amount": float(wamount),
                            "frequency": wfreq_pick,
                            "writeoff_date": wdate.isoformat(),
                            "active": True,
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Added {wname.strip()} — ${float(wamount):.2f} ({wfreq_pick})")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Save failed: {exc}")


def _render_categories_manager(categories_df: pd.DataFrame, sb=None) -> None:
    st.subheader("🏷️ Categories & Subcategories")
    st.caption(
        "Only categories and subcategories saved here appear in your dropdowns. "
        "Add a Main Category and Subcategory below."
    )

    if categories_df is not None and not categories_df.empty:
        show_cols = [c for c in ["id", "category_name", "subcategory_name", "active"] if c in categories_df.columns]
        st.dataframe(
            categories_df[show_cols].rename(
                columns={"category_name": "Main Category", "subcategory_name": "Subcategory"}
            ),
            use_container_width=True,
            hide_index=True,
        )

        del_cat_id = st.selectbox(
            "Remove a category/subcategory pair",
            options=categories_df["id"].tolist(),
            format_func=lambda i: (
                f"{categories_df.loc[categories_df['id'] == i, 'category_name'].iloc[0]} → "
                f"{categories_df.loc[categories_df['id'] == i, 'subcategory_name'].iloc[0]}"
            ),
            key="del_cat_pair_select",
        )
        if st.button("🗑️ Remove Category Pair", key="del_cat_pair_btn"):
            try:
                delete_expense_category(int(del_cat_id), sb=sb)
                st.success("✅ Removed category pair.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not remove (it may already have expenses linked): {exc}")
    else:
        st.info("No custom categories created yet. Add your first Main Category and Subcategory below.")

    with st.form("add_category_pair_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        new_cat = c1.text_input("Main Category", placeholder="e.g. Groceries, Entertainment, Utility Bills")
        new_sub = c2.text_input("Subcategory", placeholder="e.g. Meat & Proteins, Fast Food, Electric")
        if st.form_submit_button("➕ Save Category & Subcategory"):
            if not new_cat.strip() or not new_sub.strip():
                st.error("❌ Enter both a Main Category and a Subcategory.")
            else:
                try:
                    get_or_create_category(new_cat, new_sub, sb=sb)
                    st.success(f"✅ Saved {new_cat.strip()} → {new_sub.strip()}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not save category: {exc}")


def _render_budget_bills_section(
    budget_bills: pd.DataFrame,
    categories_df: pd.DataFrame,
    sb=None,
) -> None:
    st.subheader("🏠 Budgeted Items (Weekly / Period Targets)")
    st.caption(
        "Anchored to Monday–Sunday weeks (`weekly`, `specific_week` 1–4, or `per_period` split evenly). "
        "Select from your saved Main Categories and Subcategories, or type a new one."
    )

    if budget_bills is not None and not budget_bills.empty:
        bcols = [c for c in ["id", "name", "category", "subcategory_name", "amount", "schedule_type", "week_of_period", "active"] if c in budget_bills.columns]
        st.dataframe(budget_bills[bcols], use_container_width=True, hide_index=True)

        bill_ids = budget_bills["id"].tolist()
        sel_bill_id = st.selectbox(
            "Choose a budgeted item to edit or delete",
            options=bill_ids,
            format_func=lambda i: f"#{i} — {budget_bills.loc[budget_bills['id'] == i, 'name'].iloc[0]}",
            key="edit_bill_select",
        )
        brow = budget_bills.loc[budget_bills["id"] == sel_bill_id].iloc[0]

        with st.form("edit_budget_bill_form"):
            b1, b2, b3 = st.columns(3)
            b_name = b1.text_input("Item Name", value=str(brow["name"]))
            b_cat = b2.text_input("Main Category", value=str(brow.get("category", "")))
            b_sub = b3.text_input("Subcategory", value=str(brow.get("subcategory_name", "")))

            b4, b5, b6, b7 = st.columns(4)
            b_amt = b4.number_input("Budgeted Amount ($)", value=float(brow["amount"]), min_value=0.0, step=0.01)
            cur_sched = str(brow.get("schedule_type", "weekly"))
            b_sched = b5.selectbox(
                "Schedule Type",
                SCHEDULE_TYPES,
                index=SCHEDULE_TYPES.index(cur_sched) if cur_sched in SCHEDULE_TYPES else 0,
            )
            b_wk = b6.number_input(
                "Week of Period (1–4)",
                min_value=1,
                max_value=5,
                value=int(brow.get("week_of_period", 1)),
                step=1,
            )
            b_active = b7.checkbox("Active", value=bool(brow.get("active", True)))

            c_save, c_del = st.columns(2)
            if c_save.form_submit_button("💾 Save item changes"):
                try:
                    if b_cat.strip() and b_sub.strip():
                        get_or_create_category(b_cat, b_sub, sb=sb)
                    update_budget_bill(
                        int(sel_bill_id),
                        {
                            "name": b_name.strip(),
                            "category": b_cat.strip(),
                            "subcategory_name": b_sub.strip(),
                            "amount": float(b_amt),
                            "schedule_type": b_sched,
                            "week_of_period": int(b_wk),
                            "active": bool(b_active),
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Updated budgeted item #{sel_bill_id}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not update item: {exc}")

            if c_del.form_submit_button("🗑️ Delete item"):
                try:
                    delete_budget_bill(int(sel_bill_id), sb=sb)
                    st.success(f"🗑️ Deleted item #{sel_bill_id}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not delete item: {exc}")
    else:
        st.info("No budgeted items saved yet. Add one below.")

    cat_df = categories_df if categories_df is not None and not categories_df.empty else pd.DataFrame()
    if not cat_df.empty and "active" in cat_df.columns:
        cat_df = cat_df[cat_df["active"] == True]

    main_cats = sorted(cat_df["category_name"].dropna().unique().tolist()) if not cat_df.empty else []
    main_opts = main_cats + ["➕ New Category"] if main_cats else ["➕ New Category"]
    pick_main = st.selectbox("Main Category for Budgeted Item", options=main_opts, key="bill_main_cat_pick")

    if pick_main == "➕ New Category":
        n1, n2 = st.columns(2)
        bill_cat_val = n1.text_input("New Main Category", key="bill_new_main_txt")
        bill_sub_val = n2.text_input("Subcategory", key="bill_new_sub_for_cat_txt")
    else:
        bill_cat_val = pick_main
        sub_list = sorted(
            cat_df[cat_df["category_name"] == pick_main]["subcategory_name"].dropna().unique().tolist()
        )
        sub_opts = sub_list + ["➕ New Subcategory"] if sub_list else ["➕ New Subcategory"]
        pick_sub = st.selectbox("Subcategory for Budgeted Item", options=sub_opts, key="bill_sub_cat_pick")
        if pick_sub == "➕ New Subcategory":
            bill_sub_val = st.text_input(f"New Subcategory under '{pick_main}'", key="bill_new_sub_txt")
        else:
            bill_sub_val = pick_sub

    with st.form("add_budget_bill_form", clear_on_submit=True):
        a1, a2, a3, a4 = st.columns(4)
        new_bname = a1.text_input("Item Name", placeholder="e.g. Electric / Groceries Cap")
        new_bamt = a2.number_input("Budgeted Amount ($)", min_value=0.0, step=0.01)
        new_bsched = a3.selectbox("Schedule Type", SCHEDULE_TYPES)
        new_bwk = a4.number_input("Week of Period (1–4)", min_value=1, max_value=5, value=1, step=1)

        if st.form_submit_button("💾 Add budgeted item"):
            if not new_bname.strip():
                st.error("❌ Please enter an item name.")
            elif not (bill_cat_val or "").strip() or not (bill_sub_val or "").strip():
                st.error("❌ Please select or enter both Main Category and Subcategory.")
            else:
                try:
                    get_or_create_category(bill_cat_val, bill_sub_val, sb=sb)
                    insert_budget_bill(
                        {
                            "name": new_bname.strip(),
                            "category": bill_cat_val.strip(),
                            "subcategory_name": bill_sub_val.strip(),
                            "amount": float(new_bamt),
                            "schedule_type": new_bsched,
                            "week_of_period": int(new_bwk),
                            "active": True,
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Added {new_bname.strip()} ({bill_cat_val.strip()} → {bill_sub_val.strip()})")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not save budgeted item: {exc}")


def _render_tax_profile_section(tax_profile: dict, sb=None) -> None:
    st.subheader("🧾 Tax Profile Settings (Federal, State & City)")
    st.caption(
        "Customize filing status, dependents, state, and city/local tax % so weekly tax set-asides "
        "match your household and location."
    )

    prof = dict(DEFAULT_TAX_PROFILE)
    if tax_profile:
        prof.update(tax_profile)

    state_codes = sorted(STATE_TAX_RULES.keys())
    cur_state = str(prof.get("state_code", "OH")).upper()
    state_idx = state_codes.index(cur_state) if cur_state in state_codes else state_codes.index("OH")

    with st.form("tax_profile_form"):
        t1, t2, t3 = st.columns(3)
        selected_state = t1.selectbox(
            "State",
            options=state_codes,
            index=state_idx,
            format_func=lambda code: f"{code} — {STATE_TAX_RULES[code].name}",
        )
        rule = get_state_rule(selected_state)

        cur_filing = str(prof.get("filing_status", "Married Filing Jointly"))
        filing_idx = FILING_STATUSES.index(cur_filing) if cur_filing in FILING_STATUSES else 0
        selected_filing = t2.selectbox("Filing Status", options=FILING_STATUSES, index=filing_idx)

        city_pct_default = float(prof.get("city_rate", 0.025)) * 100.0
        selected_city_pct = t3.number_input(
            "City / Local Tax (%)",
            min_value=0.0,
            max_value=15.0,
            value=round(city_pct_default, 3),
            step=0.05,
        )

        t4, t5, t6, t7 = st.columns(4)
        kids_under_17 = t4.number_input(
            "Dependents Under 17",
            min_value=0,
            max_value=15,
            value=int(prof.get("children_under_17", 0)),
            step=1,
        )
        other_deps = t5.number_input(
            "Other Dependents (17+)",
            min_value=0,
            max_value=15,
            value=int(prof.get("other_dependents", 0)),
            step=1,
        )
        other_inc = t6.number_input(
            "Other Annual Household Income ($)",
            min_value=0.0,
            value=float(prof.get("other_household_income", 0.0)),
            step=500.0,
        )

        use_override = prof.get("state_rate_override") is not None
        enable_state_override = t7.checkbox("Custom State Rate Override", value=bool(use_override))

        override_pct_val = (
            float(prof["state_rate_override"]) * 100.0
            if prof.get("state_rate_override") is not None
            else float(rule.default_rate) * 100.0
        )
        custom_state_pct = st.number_input(
            "Custom State Tax Rate (%)",
            min_value=0.0,
            max_value=20.0,
            value=round(override_pct_val, 3),
            step=0.05,
            disabled=not enable_state_override,
        )

        if rule.note:
            st.info(f"ℹ️ **{rule.name}:** {rule.note}")

        if st.form_submit_button("💾 Save Tax Profile"):
            payload = {
                "id": int(prof.get("id", 1)),
                "state_code": selected_state,
                "state_rate_override": (float(custom_state_pct) / 100.0) if enable_state_override else None,
                "city_rate": float(selected_city_pct) / 100.0,
                "filing_status": selected_filing,
                "children_under_17": int(kids_under_17),
                "other_dependents": int(other_deps),
                "other_household_income": float(other_inc),
            }
            try:
                save_tax_profile(payload, sb=sb)
                st.success("✅ Saved Tax Profile to Supabase.")
                st.rerun()
            except Exception as exc:
                st.session_state["local_tax_profile_override"] = payload
                st.warning(f"⚠️ Could not write to `user_tax_profiles` ({exc}). Applied for this session.")


def render_settings_tab(
    writeoffs: pd.DataFrame,
    budget_bills: pd.DataFrame,
    tax_profile: dict,
    categories_df: pd.DataFrame | None = None,
    sb=None,
) -> None:
    """Render Tab 4: Business Write-Offs, Categories, Budgeted Items & Tax Profile."""
    _render_business_writeoffs_section(writeoffs, sb=sb)
    st.divider()
    _render_categories_manager(categories_df if categories_df is not None else pd.DataFrame(), sb=sb)
    st.divider()
    _render_budget_bills_section(budget_bills, categories_df if categories_df is not None else pd.DataFrame(), sb=sb)
    st.divider()
    _render_tax_profile_section(tax_profile, sb=sb)
