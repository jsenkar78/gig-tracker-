from datetime import date, timedelta
import pandas as pd
import streamlit as st

from data.supabase_repo import (
    delete_writeoff,
    get_supabase_client,
    insert_budget_bill,
    insert_writeoff,
    update_writeoff,
)

US_STATES = [
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
]

ALLOWED_BILL_COLUMNS = {
    "name",
    "category",
    "subcategory_name",
    "amount",
    "schedule_type",
    "due_day",
    "active",
    "effective_start",
    "effective_end",
    "notes",
}


def _safe_date(val, fallback: date | None) -> date | None:
    if val is None or (isinstance(val, float) and pd.isna(val)) or pd.isna(val):
        return fallback
    if isinstance(val, date):
        return val
    try:
        return pd.to_datetime(val).date()
    except Exception:
        return fallback


def _bill_status(row: pd.Series, today: date) -> str:
    if not bool(row.get("active", True)):
        return "Off"
    eff_s = _safe_date(row.get("effective_start"), None)
    eff_e = _safe_date(row.get("effective_end"), None)
    if eff_s is not None and today < eff_s:
        return "Scheduled"
    if eff_e is not None and today > eff_e:
        return "Ended"
    return "Active"


def _clean_bill_payload(payload: dict) -> dict:
    return {k: v for k, v in payload.items() if k in ALLOWED_BILL_COLUMNS}


def _save_budget_bill(bill_id: int, payload: dict, sb=None) -> None:
    client = sb or get_supabase_client()
    clean = _clean_bill_payload(payload)
    client.table("budget_bills").update(clean).eq("id", int(bill_id)).execute()


def _insert_budget_bill_safe(payload: dict, sb=None) -> None:
    clean = _clean_bill_payload(payload)
    try:
        insert_budget_bill(clean, sb=sb)
    except Exception:
        # Fallback if the budget_bills table does not have a `notes` column yet.
        no_notes = {k: v for k, v in clean.items() if k != "notes"}
        insert_budget_bill(no_notes, sb=sb)


def _delete_budget_bill(bill_id: int, sb=None) -> None:
    client = sb or get_supabase_client()
    client.table("budget_bills").delete().eq("id", int(bill_id)).execute()


def _save_tax_profile(payload: dict, sb=None) -> None:
    client = sb or get_supabase_client()
    existing = client.table("tax_profile").select("id").limit(1).execute()
    rows = existing.data or []
    if rows:
        client.table("tax_profile").update(payload).eq("id", rows[0]["id"]).execute()
    else:
        client.table("tax_profile").insert(payload).execute()


def render_business_settings_tab(
    writeoffs: pd.DataFrame,
    tax_profile: dict,
    sb=None,
) -> None:
    """Business write-offs and tax profile configuration."""
    st.subheader("💼 Business Write-Offs")
    if writeoffs is not None and not writeoffs.empty:
        show_cols = [
            c
            for c in ["id", "name", "category", "amount", "frequency", "writeoff_date", "active"]
            if c in writeoffs.columns
        ]
        st.dataframe(writeoffs[show_cols], width="stretch", hide_index=True)

        wo_ids = writeoffs["id"].tolist()
        sel_wo_id = st.selectbox("Select Write-Off ID to Edit/Delete", wo_ids, key="sel_wo_id")
        wrow = writeoffs[writeoffs["id"] == sel_wo_id].iloc[0]

        with st.expander("✏️ Edit or Delete Write-Off", expanded=False):
            with st.form("edit_writeoff_form"):
                e1, e2, e3 = st.columns(3)
                new_name = e1.text_input("Name", value=str(wrow.get("name", "")))
                new_cat = e2.text_input("Category", value=str(wrow.get("category", "")))
                new_amt = e3.number_input("Amount ($)", min_value=0.0, step=1.0, value=float(wrow.get("amount", 0.0)))

                f1, f2, f3 = st.columns(3)
                freq_opts = ["weekly", "monthly", "one_time"]
                cur_freq = str(wrow.get("frequency", "weekly")).lower()
                freq_idx = freq_opts.index(cur_freq) if cur_freq in freq_opts else 0
                new_freq = f1.selectbox("Frequency", freq_opts, index=freq_idx)
                new_active = f2.checkbox("Active", value=bool(wrow.get("active", True)))
                cur_wdate = _safe_date(wrow.get("writeoff_date"), date.today())
                new_wdate = f3.date_input("Date (for one-time write-offs)", value=cur_wdate)

                s_col, d_col = st.columns(2)
                if s_col.form_submit_button("💾 Save Write-Off"):
                    update_writeoff(
                        int(sel_wo_id),
                        {
                            "name": new_name.strip(),
                            "category": new_cat.strip(),
                            "amount": float(new_amt),
                            "frequency": new_freq,
                            "active": bool(new_active),
                            "writeoff_date": new_wdate.isoformat(),
                        },
                        sb=sb,
                    )
                    st.success("Saved write-off.")
                    st.rerun()
                if d_col.form_submit_button("🗑️ Delete Write-Off"):
                    delete_writeoff(int(sel_wo_id), sb=sb)
                    st.success("Deleted write-off.")
                    st.rerun()
    else:
        st.info("No business write-offs configured yet.")

    with st.expander("➕ Add Business Write-Off", expanded=False):
        with st.form("add_writeoff_form", clear_on_submit=True):
            a1, a2, a3 = st.columns(3)
            wname = a1.text_input("Name")
            wcat = a2.text_input("Category", value="Supplies")
            wamt = a3.number_input("Amount ($)", min_value=0.0, step=1.0)

            b1, b2, b3 = st.columns(3)
            wfreq = b1.selectbox("Frequency", ["weekly", "monthly", "one_time"])
            wactive = b2.checkbox("Active", value=True)
            wdate = b3.date_input("Date", value=date.today())

            if st.form_submit_button("💾 Add Write-Off"):
                insert_writeoff(
                    {
                        "name": wname.strip(),
                        "category": wcat.strip(),
                        "amount": float(wamt),
                        "frequency": wfreq,
                        "active": bool(wactive),
                        "writeoff_date": wdate.isoformat(),
                    },
                    sb=sb,
                )
                st.success("Added write-off.")
                st.rerun()

    st.divider()
    st.subheader("🧾 Tax Profile")
    cur_state = str(tax_profile.get("state_code", "OH")).upper()
    state_idx = US_STATES.index(cur_state) if cur_state in US_STATES else US_STATES.index("OH")
    cur_override = tax_profile.get("state_rate_override")
    use_override = cur_override is not None

    enable_override = st.checkbox("Custom State Rate Override", value=bool(use_override), key="tax_override_toggle")

    with st.form("tax_profile_form"):
        t1, t2, t3 = st.columns(3)
        state_code = t1.selectbox("State", US_STATES, index=state_idx)
        city_rate = t2.number_input(
            "City / Local Tax Rate",
            min_value=0.0,
            max_value=0.15,
            step=0.001,
            format="%.4f",
            value=float(tax_profile.get("city_rate", 0.025)),
        )
        override_val = t3.number_input(
            "Override State Rate",
            min_value=0.0,
            max_value=0.20,
            step=0.001,
            format="%.4f",
            value=float(cur_override if cur_override is not None else 0.035),
            disabled=not enable_override,
        )

        f_opts = ["Single", "Married Filing Jointly", "Head of Household"]
        cur_filing = str(tax_profile.get("filing_status", "Married Filing Jointly"))
        f_idx = f_opts.index(cur_filing) if cur_filing in f_opts else 1

        t4, t5, t6, t7 = st.columns(4)
        filing_status = t4.selectbox("Filing Status", f_opts, index=f_idx)
        children_u17 = t5.number_input("Children Under 17", min_value=0, step=1, value=int(tax_profile.get("children_under_17", 0)))
        other_deps = t6.number_input("Other Dependents", min_value=0, step=1, value=int(tax_profile.get("other_dependents", 0)))
        other_inc = t7.number_input("Other Household Income ($)", min_value=0.0, step=100.0, value=float(tax_profile.get("other_household_income", 0.0)))

        if st.form_submit_button("💾 Save Tax Profile"):
            payload = {
                "state_code": state_code,
                "city_rate": float(city_rate),
                "state_rate_override": float(override_val) if enable_override else None,
                "filing_status": filing_status,
                "children_under_17": int(children_u17),
                "other_dependents": int(other_deps),
                "other_household_income": float(other_inc),
            }
            _save_tax_profile(payload, sb=sb)
            st.session_state["local_tax_profile_override"] = payload
            st.success("Saved tax profile.")
            st.rerun()


def render_personal_settings_tab(
    budget_bills: pd.DataFrame,
    categories_df: pd.DataFrame | None = None,
    sb=None,
) -> None:
    """Budgeted items setup with Status filter, reactive Effective End, and rate-change notes."""
    st.subheader("📅 Budgeted Bills & Recurring Items")

    if budget_bills is None or budget_bills.empty:
        st.info("No budgeted items yet.")
        return

    today = date.today()
    bills_df = budget_bills.copy()
    bills_df["Status"] = bills_df.apply(lambda r: _bill_status(r, today), axis=1)

    show_history = st.checkbox(
        "Show ended / scheduled / off rows (keeps table focused on current items by default)",
        value=False,
        key="show_bill_history",
    )
    visible_df = bills_df if show_history else bills_df[bills_df["Status"] == "Active"].copy()
    if visible_df.empty:
        visible_df = bills_df.copy()

    show_cols = [
        c
        for c in [
            "id",
            "Status",
            "name",
            "category",
            "subcategory_name",
            "amount",
            "schedule_type",
            "due_day",
            "effective_start",
            "effective_end",
            "active",
        ]
        if c in visible_df.columns
    ]
    st.dataframe(visible_df[show_cols], width="stretch", hide_index=True)

    bill_ids = bills_df["id"].tolist()
    sel_bill_id = st.selectbox("Select Budgeted Item ID", bill_ids, key="sel_bill_id")
    brow = bills_df[bills_df["id"] == sel_bill_id].iloc[0]

    with st.expander("🔄 Change Amount Going Forward (Keeps Past Months Unchanged)", expanded=False):
        with st.form(f"fwd_amount_form_{sel_bill_id}"):
            f1, f2 = st.columns(2)
            new_fwd_amt = f1.number_input(
                "New Amount ($)",
                min_value=0.0,
                step=0.01,
                value=float(brow.get("amount", 0.0)),
            )
            fwd_start_date = f2.date_input("Effective Start Date (for new amount)", value=today)
            series_note = st.text_input(
                "Rate-change note (optional)",
                value=f"Rate change from ${float(brow.get('amount', 0.0)):.2f}",
            )

            if st.form_submit_button("💾 Apply Forward Amount Change"):
                prev_end = fwd_start_date - timedelta(days=1)
                prev_start = _safe_date(brow.get("effective_start"), None)
                if prev_start is not None and prev_end < prev_start:
                    st.error("New start date must be on or after the current item's start date.")
                else:
                    _save_budget_bill(int(sel_bill_id), {"effective_end": prev_end.isoformat()}, sb=sb)
                    _insert_budget_bill_safe(
                        {
                            "name": str(brow.get("name", "")).strip(),
                            "category": str(brow.get("category", "")).strip(),
                            "subcategory_name": str(brow.get("subcategory_name", "")).strip(),
                            "amount": float(new_fwd_amt),
                            "schedule_type": str(brow.get("schedule_type", "monthly_due_day")),
                            "due_day": int(brow.get("due_day", 1) or 1),
                            "active": True,
                            "effective_start": fwd_start_date.isoformat(),
                            "effective_end": None,
                            "notes": series_note.strip(),
                        },
                        sb=sb,
                    )
                    st.success(f"Closed prior row on {prev_end} and started ${float(new_fwd_amt):.2f} on {fwd_start_date}.")
                    st.rerun()

    with st.expander("✏️ Edit Row or Delete Item", expanded=True):
        cur_eff_s = _safe_date(brow.get("effective_start"), today) or today
        raw_end = brow.get("effective_end")
        has_end = _safe_date(raw_end, None) is not None
        cur_eff_e = _safe_date(raw_end, cur_eff_s) or cur_eff_s

        ongoing_key = f"bill_ongoing_{sel_bill_id}"
        end_key = f"bill_eff_end_{sel_bill_id}"
        if ongoing_key not in st.session_state:
            st.session_state[ongoing_key] = not has_end
        if end_key not in st.session_state:
            st.session_state[end_key] = cur_eff_e

        d1, d2, d3 = st.columns([1.2, 1.2, 1.6])
        b_eff_start = d1.date_input("Effective Start", value=cur_eff_s, key=f"bill_eff_start_{sel_bill_id}")
        is_ongoing = d2.checkbox("Ongoing (No End Date)", key=ongoing_key)
        b_eff_end = d3.date_input("Effective End", key=end_key, disabled=is_ongoing)

        with st.form(f"edit_bill_form_{sel_bill_id}"):
            c1, c2 = st.columns(2)
            b_name = c1.text_input("Item Name", value=str(brow.get("name", "")))
            b_amt = c2.number_input("Amount ($)", min_value=0.0, step=0.01, value=float(brow.get("amount", 0.0)))

            c3, c4 = st.columns(2)
            b_cat = c3.text_input("Main Category", value=str(brow.get("category", "")))
            b_sub = c4.text_input("Subcategory", value=str(brow.get("subcategory_name", "")))

            sched_opts = ["monthly_due_day", "weekly"]
            cur_sched = str(brow.get("schedule_type", "monthly_due_day")).lower()
            s_idx = sched_opts.index(cur_sched) if cur_sched in sched_opts else 0

            c5, c6, c7 = st.columns([1.4, 1, 1])
            b_sched = c5.selectbox("Schedule Type", sched_opts, index=s_idx)
            b_due = c6.number_input(
                "Calendar Day (1-31)",
                min_value=1,
                max_value=31,
                step=1,
                value=int(brow.get("due_day", 1) or 1),
            )
            b_active = c7.checkbox("Active", value=bool(brow.get("active", True)))

            save_col, del_col = st.columns(2)
            if save_col.form_submit_button("💾 Save item changes"):
                if not is_ongoing and b_eff_end < b_eff_start:
                    st.error("Effective End must be on or after Effective Start.")
                else:
                    payload = {
                        "name": b_name.strip(),
                        "category": b_cat.strip(),
                        "subcategory_name": b_sub.strip(),
                        "amount": float(b_amt),
                        "schedule_type": b_sched,
                        "due_day": int(b_due),
                        "active": bool(b_active),
                        "effective_start": b_eff_start.isoformat(),
                        "effective_end": None if is_ongoing else b_eff_end.isoformat(),
                    }
                    _save_budget_bill(int(sel_bill_id), payload, sb=sb)
                    st.session_state.pop(ongoing_key, None)
                    st.session_state.pop(end_key, None)
                    st.success("Saved budgeted item.")
                    st.rerun()

            if del_col.form_submit_button("🗑️ Delete item"):
                _delete_budget_bill(int(sel_bill_id), sb=sb)
                st.session_state.pop(ongoing_key, None)
                st.session_state.pop(end_key, None)
                st.success("Deleted budgeted item.")
                st.rerun()

    st.divider()
    st.subheader("➕ Add Budgeted Item")
    with st.form("add_budget_bill_form", clear_on_submit=True):
        a1, a2, a3 = st.columns(3)
        n_name = a1.text_input("Item Name")
        n_cat = a2.text_input("Main Category")
        n_sub = a3.text_input("Subcategory")

        a4, a5, a6, a7 = st.columns([1.2, 1.3, 1, 1])
        n_amt = a4.number_input("Amount ($)", min_value=0.0, step=0.01)
        n_sched = a5.selectbox("Schedule Type", ["monthly_due_day", "weekly"])
        n_due = a6.number_input("Calendar Day (1-31)", min_value=1, max_value=31, step=1, value=1)
        n_start = a7.date_input("Effective Start", value=today)

        if st.form_submit_button("💾 Add Item"):
            _insert_budget_bill_safe(
                {
                    "name": n_name.strip(),
                    "category": n_cat.strip(),
                    "subcategory_name": n_sub.strip(),
                    "amount": float(n_amt),
                    "schedule_type": n_sched,
                    "due_day": int(n_due),
                    "active": True,
                    "effective_start": n_start.isoformat(),
                    "effective_end": None,
                },
                sb=sb,
            )
            st.success("Added budgeted item.")
            st.rerun()
