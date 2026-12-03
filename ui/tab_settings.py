import pandas as pd
import streamlit as st

from config.irs_rules import FILING_STATUSES
from config.state_taxes import STATE_TAX_RULES, get_state_rule
from data.supabase_repo import (
    DEFAULT_TAX_PROFILE,
    delete_budget_bill,
    delete_writeoff,
    insert_budget_bill,
    insert_writeoff,
    save_tax_profile,
    update_budget_bill,
    update_writeoff,
)

SCHEDULE_TYPES = ["weekly", "specific_week", "per_period"]
BILL_CATEGORIES = ["Housing / Utilities", "Groceries / Household", "Auto / Fuel", "Insurance / Debt", "Other"]


def _render_business_writeoffs_section(writeoffs: pd.DataFrame, sb=None) -> None:
    st.subheader("💼 Recurring Business Write-Offs (Schedule C)")
    st.caption(
        "Business deductions lower your Schedule C net profit and estimated tax set-aside. "
        "Keep personal household bills in the section below."
    )

    if writeoffs is not None and not writeoffs.empty:
        st.dataframe(
            writeoffs[["id", "name", "amount", "frequency", "active"]],
            use_container_width=True,
            hide_index=True,
        )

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
            freq_opts = ["monthly", "weekly"]
            cur_freq = str(row["frequency"]).lower()
            new_freq = e3.selectbox("Frequency", freq_opts, index=0 if cur_freq == "monthly" else 1)
            new_active = e4.checkbox("Active", value=bool(row["active"]))

            if st.form_submit_button("💾 Save write-off changes"):
                try:
                    update_writeoff(
                        int(edit_id),
                        {
                            "name": new_name.strip(),
                            "amount": float(new_amt),
                            "frequency": new_freq,
                            "active": bool(new_active),
                        },
                        sb=sb,
                    )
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
        st.info("No business write-offs yet. Add one below.")

    st.markdown("#### Add new business write-off")
    with st.form("add_writeoff_form", clear_on_submit=True):
        wcol1, wcol2, wcol3 = st.columns(3)
        wname = wcol1.text_input("Name", placeholder="e.g. Business Phone Line")
        wamount = wcol2.number_input("Amount ($)", min_value=0.0, step=0.01)
        wfreq = wcol3.selectbox("Frequency", ["monthly", "weekly"])

        if st.form_submit_button("💾 Save write-off"):
            if not wname.strip():
                st.error("❌ Please enter a write-off name.")
            else:
                try:
                    insert_writeoff(
                        {
                            "name": wname.strip(),
                            "amount": float(wamount),
                            "frequency": wfreq,
                            "active": True,
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Added {wname.strip()} — ${float(wamount):.2f}/{wfreq}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Save failed: {exc}")


def _render_personal_bills_section(budget_bills: pd.DataFrame, sb=None) -> None:
    st.subheader("🏠 Weekly Personal Necessities (Phase 2 Budget)")
    st.caption(
        "Anchored to Monday–Sunday weeks (`weekly`, `specific_week` 1–4, or `per_period` split evenly) "
        "so shifting calendar dates or 31-day months never break your weekly target."
    )

    if budget_bills is not None and not budget_bills.empty:
        st.dataframe(
            budget_bills[["id", "name", "category", "amount", "schedule_type", "week_of_period", "active"]],
            use_container_width=True,
            hide_index=True,
        )

        st.markdown("#### Edit or delete a personal bill")
        bill_ids = budget_bills["id"].tolist()
        sel_bill_id = st.selectbox(
            "Choose a personal bill",
            options=bill_ids,
            format_func=lambda i: f"#{i} — {budget_bills.loc[budget_bills['id'] == i, 'name'].iloc[0]}",
            key="edit_bill_select",
        )
        brow = budget_bills.loc[budget_bills["id"] == sel_bill_id].iloc[0]

        with st.form("edit_budget_bill_form"):
            b1, b2, b3 = st.columns(3)
            b_name = b1.text_input("Bill Name", value=str(brow["name"]))
            b_cat = b2.selectbox(
                "Category",
                BILL_CATEGORIES,
                index=BILL_CATEGORIES.index(brow["category"]) if brow.get("category") in BILL_CATEGORIES else 0,
            )
            b_amt = b3.number_input("Amount ($)", value=float(brow["amount"]), min_value=0.0, step=0.01)

            b4, b5, b6 = st.columns(3)
            cur_sched = str(brow.get("schedule_type", "weekly"))
            b_sched = b4.selectbox(
                "Schedule Type",
                SCHEDULE_TYPES,
                index=SCHEDULE_TYPES.index(cur_sched) if cur_sched in SCHEDULE_TYPES else 0,
            )
            b_wk = b5.number_input(
                "Week of Period (1–4, if specific_week)",
                min_value=1,
                max_value=5,
                value=int(brow.get("week_of_period", 1)),
                step=1,
            )
            b_active = b6.checkbox("Active", value=bool(brow.get("active", True)))

            c_save, c_del = st.columns(2)
            if c_save.form_submit_button("💾 Save bill changes"):
                try:
                    update_budget_bill(
                        int(sel_bill_id),
                        {
                            "name": b_name.strip(),
                            "category": b_cat,
                            "amount": float(b_amt),
                            "schedule_type": b_sched,
                            "week_of_period": int(b_wk),
                            "active": bool(b_active),
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Updated bill #{sel_bill_id}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not update bill (ensure `budget_bills` table exists in Supabase): {exc}")

            if c_del.form_submit_button("🗑️ Delete bill"):
                try:
                    delete_budget_bill(int(sel_bill_id), sb=sb)
                    st.success(f"🗑️ Deleted bill #{sel_bill_id}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not delete bill: {exc}")
    else:
        st.info("No personal budget bills saved yet (or `budget_bills` table not created yet). Add one below.")

    st.markdown("#### Add new personal necessity bill")
    with st.form("add_budget_bill_form", clear_on_submit=True):
        a1, a2, a3 = st.columns(3)
        new_bname = a1.text_input("Bill Name", placeholder="e.g. Electric / Mortgage / Groceries")
        new_bcat = a2.selectbox("Category", BILL_CATEGORIES)
        new_bamt = a3.number_input("Amount ($)", min_value=0.0, step=0.01)

        a4, a5 = st.columns(2)
        new_bsched = a4.selectbox("Schedule Type", SCHEDULE_TYPES)
        new_bwk = a5.number_input("Week of Period (1–4, if specific_week)", min_value=1, max_value=5, value=1, step=1)

        if st.form_submit_button("💾 Add personal bill"):
            if not new_bname.strip():
                st.error("❌ Please enter a bill name.")
            else:
                try:
                    insert_budget_bill(
                        {
                            "name": new_bname.strip(),
                            "category": new_bcat,
                            "amount": float(new_bamt),
                            "schedule_type": new_bsched,
                            "week_of_period": int(new_bwk),
                            "active": True,
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Added {new_bname.strip()} ({new_bsched})")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not save bill (create `budget_bills` table in Supabase first): {exc}")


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
            help="Example: 2.5% for Parma, OH; 0.0% if your city/locality has no income tax.",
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
                st.warning(
                    f"⚠️ Could not write to `user_tax_profiles` table yet ({exc}). "
                    "Applied for this session—create `user_tax_profiles` in Supabase to persist permanently."
                )


def render_settings_tab(
    writeoffs: pd.DataFrame,
    budget_bills: pd.DataFrame,
    tax_profile: dict,
    sb=None,
) -> None:
    """Render Tab 3: Business Write-Offs, Weekly Personal Bills & Tax Profile."""
    _render_business_writeoffs_section(writeoffs, sb=sb)
    st.divider()
    _render_personal_bills_section(budget_bills, sb=sb)
    st.divider()
    _render_tax_profile_section(tax_profile, sb=sb)
      
