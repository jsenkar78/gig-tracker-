from datetime import timedelta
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

SCHEDULE_TYPES = ["monthly_due_day", "weekly"]
WRITEOFF_FREQUENCIES = ["monthly", "weekly", "one_time"]


def render_business_settings_tab(
    writeoffs: pd.DataFrame,
    tax_profile: dict,
    sb=None,
) -> None:
    """Business Mode Settings: Business Write-Offs & Tax Profile."""
    st.subheader("💼 Business Write-Offs (Schedule C Feed Only)")
    st.caption(
        "Schedule C and your tax waterfall pull exclusively from Business Mileage and Business Write-offs "
        "(including one-time business purchases). Personal budget items and daily expenses never feed Schedule C."
    )

    if writeoffs is not None and not writeoffs.empty:
        cols = [
            c
            for c in ["id", "name", "amount", "frequency", "writeoff_date", "active"]
            if c in writeoffs.columns
        ]
        st.dataframe(writeoffs[cols], use_container_width=True, hide_index=True)

        with st.expander("✏️ Edit or Delete a Business Write-Off", expanded=False):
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
        st.info("No business write-offs yet. Add one below.")

    with st.expander("➕ Add Business Write-Off", expanded=False):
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

    st.divider()
    with st.expander("🧾 Tax Profile Settings (Federal, State & City)", expanded=False):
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


def render_personal_settings_tab(
    budget_bills: pd.DataFrame,
    categories_df: pd.DataFrame | None = None,
    sb=None,
) -> None:
    """Personal Mode Settings: Collapsible Categories/Subcategories & Calendar-Day Budget Targets."""
    cat_df = categories_df if categories_df is not None else pd.DataFrame()

    with st.expander("🏷️ Categories & Subcategories (Expand to Manage)", expanded=False):
        st.caption("Only categories and subcategories saved here appear in your dropdowns.")

        if not cat_df.empty:
            show_cols = [c for c in ["id", "category_name", "subcategory_name", "active"] if c in cat_df.columns]
            st.dataframe(
                cat_df[show_cols].rename(
                    columns={"category_name": "Main Category", "subcategory_name": "Subcategory"}
                ),
                use_container_width=True,
                hide_index=True,
            )

            del_cat_id = st.selectbox(
                "Remove a category/subcategory pair",
                options=cat_df["id"].tolist(),
                format_func=lambda i: (
                    f"{cat_df.loc[cat_df['id'] == i, 'category_name'].iloc[0]} → "
                    f"{cat_df.loc[cat_df['id'] == i, 'subcategory_name'].iloc[0]}"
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
            st.info("No custom categories created yet.")

        with st.form("add_category_pair_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            new_cat = c1.text_input("Main Category", placeholder="e.g. Groceries, Utilities, Entertainment")
            new_sub = c2.text_input("Subcategory", placeholder="e.g. Meat & Protein, Electric, Bar & Restaurant")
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

    st.divider()
    st.subheader("🏠 Budgeted Items (Calendar Day 1–31 & Weekly Targets)")
    st.caption(
        "• `monthly_due_day`: Pick a day of the calendar month (1–31)—e.g. 30 for Verizon; February automatically uses the 28th/29th.\n"
        "• `weekly`: Repeats every Monday–Sunday week (e.g. $100/wk Social & Entertainment, $50/wk Groceries)."
    )

    if budget_bills is not None and not budget_bills.empty:
        bcols = [
            c
            for c in [
                "id",
                "category",
                "subcategory_name",
                "amount",
                "schedule_type",
                "due_day",
                "effective_start",
                "effective_end",
                "active",
            ]
            if c in budget_bills.columns
        ]
        st.dataframe(
            budget_bills[bcols].rename(
                columns={"category": "Main Category", "subcategory_name": "Subcategory"}
            ),
            use_container_width=True,
            hide_index=True,
        )

        bill_ids = budget_bills["id"].tolist()
        sel_bill_id = st.selectbox(
            "Select a budgeted item to adjust going forward or edit",
            options=bill_ids,
            format_func=lambda i: (
                f"#{i} — {budget_bills.loc[budget_bills['id'] == i, 'category'].iloc[0]} → "
                f"{budget_bills.loc[budget_bills['id'] == i, 'subcategory_name'].iloc[0]} "
                f"(${float(budget_bills.loc[budget_bills['id'] == i, 'amount'].iloc[0]):,.2f})"
            ),
            key="edit_bill_select",
        )
        brow = budget_bills.loc[budget_bills["id"] == sel_bill_id].iloc[0]

        with st.expander("🔄 Change Amount Going Forward (Keeps Past Months Unchanged)", expanded=False):
            with st.form("forward_rate_change_form"):
                f1, f2 = st.columns(2)
                new_fwd_amt = f1.number_input(
                    "New Amount ($)",
                    min_value=0.0,
                    value=float(brow["amount"]),
                    step=0.01,
                    key="fwd_new_amt",
                )
                fwd_start_date = f2.date_input("Effective Start Date (for new amount)", key="fwd_start_dt")
                if st.form_submit_button("✅ Apply New Amount Going Forward"):
                    try:
                        prev_end = fwd_start_date - timedelta(days=1)
                        update_budget_bill(
                            int(sel_bill_id),
                            {"effective_end": prev_end.isoformat()},
                            sb=sb,
                        )
                        sub_val = str(brow.get("subcategory_name", "")).strip() or str(brow.get("name", "")).strip()
                        insert_budget_bill(
                            {
                                "name": sub_val,
                                "category": str(brow.get("category", "")).strip(),
                                "subcategory_name": sub_val,
                                "amount": float(new_fwd_amt),
                                "schedule_type": str(brow.get("schedule_type", "monthly_due_day")),
                                "due_day": int(brow.get("due_day", 1) or 1),
                                "week_of_period": 1,
                                "effective_start": fwd_start_date.isoformat(),
                                "effective_end": None,
                                "active": True,
                            },
                            sb=sb,
                        )
                        st.success(
                            f"✅ Locked ${float(brow['amount']):,.2f} through {prev_end} and set "
                            f"${float(new_fwd_amt):,.2f} starting {fwd_start_date}."
                        )
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not apply forward change: {exc}")

        with st.expander("✏️ Edit Row or Delete Item", expanded=False):
            with st.form("edit_budget_bill_form"):
                b1, b2 = st.columns(2)
                b_cat = b1.text_input("Main Category", value=str(brow.get("category", "")))
                b_sub = b2.text_input("Subcategory", value=str(brow.get("subcategory_name", brow.get("name", ""))))

                b3, b4, b5, b6 = st.columns(4)
                b_amt = b3.number_input("Amount ($)", value=float(brow["amount"]), min_value=0.0, step=0.01)
                cur_sched = str(brow.get("schedule_type", "monthly_due_day"))
                sched_idx = SCHEDULE_TYPES.index(cur_sched) if cur_sched in SCHEDULE_TYPES else 0
                b_sched = b4.selectbox("Schedule Type", SCHEDULE_TYPES, index=sched_idx)
                b_due = b5.number_input(
                    "Calendar Day (1–31)",
                    min_value=1,
                    max_value=31,
                    value=int(brow.get("due_day", 1) or 1),
                    step=1,
                )
                b_active = b6.checkbox("Active", value=bool(brow.get("active", True)))

                d1, d2 = st.columns(2)
                cur_eff_s = brow["effective_start"] if pd.notna(brow.get("effective_start")) else None
                cur_eff_e = brow["effective_end"] if pd.notna(brow.get("effective_end")) else None
                b_eff_start = d1.date_input("Effective Start", value=cur_eff_s)
                clear_end = d2.checkbox("Ongoing (No End Date)", value=(cur_eff_e is None))
                b_eff_end = st.date_input("Effective End", value=cur_eff_e, disabled=clear_end)

                c_save, c_del = st.columns(2)
                if c_save.form_submit_button("💾 Save item changes"):
                    try:
                        cat_clean = b_cat.strip()
                        sub_clean = b_sub.strip()
                        if cat_clean and sub_clean:
                            get_or_create_category(cat_clean, sub_clean, sb=sb)
                        update_budget_bill(
                            int(sel_bill_id),
                            {
                                "name": sub_clean,
                                "category": cat_clean,
                                "subcategory_name": sub_clean,
                                "amount": float(b_amt),
                                "schedule_type": b_sched,
                                "due_day": int(b_due),
                                "effective_start": b_eff_start.isoformat() if b_eff_start else "2026-01-01",
                                "effective_end": None if clear_end else (b_eff_end.isoformat() if b_eff_end else None),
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

    st.markdown("#### Add Budgeted Item")
    active_cats = cat_df[cat_df["active"] == True] if (not cat_df.empty and "active" in cat_df.columns) else cat_df
    main_cats = sorted(active_cats["category_name"].dropna().unique().tolist()) if not active_cats.empty else []
    main_opts = main_cats + ["➕ New Category"] if main_cats else ["➕ New Category"]
    pick_main = st.selectbox("Main Category", options=main_opts, key="bill_main_cat_pick")

    if pick_main == "➕ New Category":
        n1, n2 = st.columns(2)
        bill_cat_val = n1.text_input("New Main Category", key="bill_new_main_txt")
        bill_sub_val = n2.text_input("Subcategory", key="bill_new_sub_for_cat_txt")
    else:
        bill_cat_val = pick_main
        sub_list = sorted(
            active_cats[active_cats["category_name"] == pick_main]["subcategory_name"].dropna().unique().tolist()
        )
        sub_opts = sub_list + ["➕ New Subcategory"] if sub_list else ["➕ New Subcategory"]
        pick_sub = st.selectbox("Subcategory", options=sub_opts, key="bill_sub_cat_pick")
        if pick_sub == "➕ New Subcategory":
            bill_sub_val = st.text_input(f"New Subcategory under '{pick_main}'", key="bill_new_sub_txt")
        else:
            bill_sub_val = pick_sub

    with st.form("add_budget_bill_form", clear_on_submit=True):
        a1, a2, a3, a4 = st.columns(4)
        new_bamt = a1.number_input("Amount ($)", min_value=0.0, step=0.01)
        new_bsched = a2.selectbox("Schedule Type", SCHEDULE_TYPES)
        new_bdue = a3.number_input("Calendar Day (1–31)", min_value=1, max_value=31, value=1, step=1)
        new_bstart = a4.date_input("Effective Start", key="new_bill_eff_start")

        if st.form_submit_button("💾 Add budgeted item"):
            if not (bill_cat_val or "").strip() or not (bill_sub_val or "").strip():
                st.error("❌ Please select or enter both Main Category and Subcategory.")
            elif float(new_bamt) <= 0:
                st.error("❌ Please enter an amount greater than $0.00.")
            else:
                try:
                    cat_clean = bill_cat_val.strip()
                    sub_clean = bill_sub_val.strip()
                    get_or_create_category(cat_clean, sub_clean, sb=sb)
                    insert_budget_bill(
                        {
                            "name": sub_clean,
                            "category": cat_clean,
                            "subcategory_name": sub_clean,
                            "amount": float(new_bamt),
                            "schedule_type": new_bsched,
                            "due_day": int(new_bdue),
                            "week_of_period": 1,
                            "effective_start": new_bstart.isoformat(),
                            "effective_end": None,
                            "active": True,
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Added {cat_clean} → {sub_clean} (${float(new_bamt):,.2f})")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not save budgeted
                        
