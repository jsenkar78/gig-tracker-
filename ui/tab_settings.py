from datetime import date, timedelta
import pandas as pd
import streamlit as st

from data.supabase_repo import (
    delete_budget_bill,
    delete_writeoff,
    get_or_create_category,
    insert_budget_bill,
    insert_writeoff,
    save_tax_profile,
    update_budget_bill,
    update_writeoff,
)


def _safe_date(val, fallback: date | None) -> date | None:
    if val is None:
        return fallback
    try:
        if pd.isna(val):
            return fallback
    except Exception:
        pass
    if isinstance(val, date):
        return val
    try:
        ts = pd.to_datetime(val, errors="coerce")
        if pd.notna(ts):
            return ts.date()
    except Exception:
        pass
    return fallback


def _bill_status(row: pd.Series, today: date) -> str:
    if not bool(row.get("active", True)):
        return "Inactive"
    es = _safe_date(row.get("effective_start"), None)
    ee = _safe_date(row.get("effective_end"), None)
    if es is not None and today < es:
        return "Scheduled"
    if ee is not None and today > ee:
        return "Ended"
    return "Active"


def _clean_bill_payload(payload: dict) -> dict:
    out = dict(payload)
    for k in ("effective_start", "effective_end"):
        if k in out and isinstance(out[k], date):
            out[k] = out[k].isoformat()
    return out


def _save_budget_bill(bill_id: int, payload: dict, sb=None) -> None:
    update_budget_bill(int(bill_id), _clean_bill_payload(payload), sb=sb)


def _insert_budget_bill_safe(payload: dict, sb=None) -> None:
    insert_budget_bill(_clean_bill_payload(payload), sb=sb)


def _delete_budget_bill(bill_id: int, sb=None) -> None:
    delete_budget_bill(int(bill_id), sb=sb)


def _save_tax_profile(payload: dict, sb=None) -> None:
    save_tax_profile(payload, sb=sb)


def render_business_settings_tab(
    writeoffs: pd.DataFrame,
    tax_profile: dict,
    sb=None,
) -> None:
    """Manage recurring/one-off Schedule C write-offs and tax profile."""
    st.subheader("💼 Tax Profile")
    with st.form("tax_profile_form"):
        c1, c2, c3 = st.columns(3)
        filing_status = c1.selectbox(
            "Filing Status",
            ["single", "married_joint", "married_separate", "head_of_household"],
            index=0
            if str(tax_profile.get("filing_status", "single")) == "single"
            else 1,
        )
        state_rate = c2.number_input(
            "State Tax Rate (%)",
            min_value=0.0,
            max_value=20.0,
            value=float(tax_profile.get("state_tax_rate", 3.5)),
            step=0.1,
        )
        local_rate = c3.number_input(
            "Local / City Tax Rate (%)",
            min_value=0.0,
            max_value=10.0,
            value=float(tax_profile.get("local_tax_rate", 2.5)),
            step=0.1,
        )
        if st.form_submit_button("💾 Save Tax Profile"):
            payload = dict(tax_profile)
            payload["filing_status"] = filing_status
            payload["state_tax_rate"] = float(state_rate)
            payload["local_tax_rate"] = float(local_rate)
            try:
                _save_tax_profile(payload, sb=sb)
                st.session_state["local_tax_profile_override"] = payload
                st.success("✅ Tax profile saved.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not save tax profile: {exc}")

    st.divider()
    st.subheader("🧾 Business Write-Offs / Deductions")
    with st.form("add_writeoff_form", clear_on_submit=True):
        w1, w2, w3, w4 = st.columns(4)
        w_name = w1.text_input("Item / Description", placeholder="e.g. Gridwise, Phone %")
        w_cat = w2.text_input("Category", value="Software & Apps")
        w_amt = w3.number_input("Amount ($)", min_value=0.0, step=0.01)
        w_freq = w4.selectbox("Frequency", ["monthly", "weekly", "one_time"])
        if st.form_submit_button("➕ Add Write-Off"):
            if not w_name.strip() or float(w_amt) <= 0:
                st.error("Enter a description and an amount greater than $0.00.")
            else:
                try:
                    insert_writeoff(
                        {
                            "name": w_name.strip(),
                            "category": w_cat.strip() or "Write-Off",
                            "amount": float(w_amt),
                            "frequency": w_freq,
                            "active": True,
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Added write-off: {w_name.strip()}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not save write-off: {exc}")

    if writeoffs is not None and not writeoffs.empty:
        st.dataframe(writeoffs, use_container_width=True, hide_index=True)
        del_id = st.selectbox(
            "Delete write-off by ID",
            [None] + writeoffs["id"].tolist(),
            key="del_wo_id",
        )
        if del_id is not None and st.button("🗑️ Delete Selected Write-Off"):
            delete_writeoff(int(del_id), sb=sb)
            st.success("Deleted write-off.")
            st.rerun()


def render_personal_settings_tab(
    budget_bills: pd.DataFrame,
    categories_df: pd.DataFrame | None = None,
    sb=None,
) -> None:
    """Streamlined Category-Tree Budget Setup with Step-Change Price Updates."""
    today = date.today()
    st.subheader("🌳 Category Trees & Budget Setup")
    st.caption(
        "Create one **Main Category** tree (like Utilities, Groceries, or Entertainment), then add as many "
        "branches/subcategories inside it as you want. Subcategories roll up automatically—nothing is double-counted."
    )

    # 1. Create a New Main Category Tree (or single-line flat budget)
    with st.expander("➕ Create New Main Category Tree", expanded=False):
        with st.form("new_tree_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            new_cat = c1.text_input("Main Category Name", placeholder="e.g. Utilities, Groceries, Entertainment")
            new_sub = c2.text_input(
                "First Subcategory / Branch (optional)",
                value="General",
                help="Leave as 'General' for a single flat pool, or name a specific branch like 'Electric'.",
            )
            c3, c4, c5 = st.columns(3)
            new_amt = c3.number_input("Budget Amount ($)", min_value=0.0, step=1.0, value=0.0)
            new_sched = c4.selectbox(
                "Schedule",
                ["monthly_due_day", "weekly", "specific_week", "per_period"],
            )
            new_due = c5.number_input("Due Day (1–31)", min_value=1, max_value=31, value=1)
            c6, c7 = st.columns(2)
            new_start = c6.date_input("Effective Start", value=date(today.year, today.month, 1))
            has_end = c7.checkbox("Temporary / promo end date?", value=False)
            new_end = st.date_input("Effective End", value=date(today.year, 12, 31)) if has_end else None

            if st.form_submit_button("💾 Create Category Tree"):
                cat_clean = new_cat.strip()
                sub_clean = new_sub.strip() or "General"
                if not cat_clean:
                    st.error("Please enter a Main Category name.")
                elif float(new_amt) <= 0:
                    st.error("Please enter a budget amount greater than $0.00.")
                else:
                    try:
                        get_or_create_category(cat_clean, sub_clean, sb=sb)
                        _insert_budget_bill_safe(
                            {
                                "name": sub_clean,
                                "category": cat_clean,
                                "subcategory_name": sub_clean,
                                "amount": float(new_amt),
                                "schedule_type": new_sched,
                                "due_day": int(new_due),
                                "week_of_period": 1,
                                "effective_start": new_start,
                                "effective_end": new_end,
                                "active": True,
                            },
                            sb=sb,
                        )
                        st.success(f"✅ Created {cat_clean} → {sub_clean} (${float(new_amt):,.2f})")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not create budget item: {exc}")

    # 2. Render Existing Trees
    if budget_bills is None or budget_bills.empty:
        st.info("No budgeted items yet. Use **Create New Main Category Tree** above to start fresh.")
        return

    df = budget_bills.copy()
    df["category"] = df.get("category", "Uncategorized").fillna("Uncategorized").astype(str).str.strip()
    df["subcategory_name"] = df.get("subcategory_name", "General").fillna("General").astype(str).str.strip()
    df["amount"] = pd.to_numeric(df.get("amount", 0.0), errors="coerce").fillna(0.0)
    df["_status"] = df.apply(lambda r: _bill_status(r, today), axis=1)

    tree_names = sorted(df["category"].unique().tolist())

    for cat_name in tree_names:
        tree_df = df[df["category"] == cat_name].copy().sort_values(["subcategory_name", "effective_start"])
        active_rows = tree_df[tree_df["_status"] == "Active"]
        tree_total = round(float(active_rows["amount"].sum()), 2)
        branch_count = int(active_rows["subcategory_name"].nunique())

        with st.expander(
            f"🌳 {cat_name}  —  Active Total: ${tree_total:,.2f}  ({branch_count} branch{'es' if branch_count != 1 else ''})",
            expanded=False,
        ):
            if branch_count <= 1:
                st.caption(
                    f"**{cat_name}** — **${tree_total:,.2f} target.** Everything logged under {cat_name} "
                    f"counts directly against this total."
                )
            else:
                st.caption(
                    f"**{cat_name}** — **${tree_total:,.2f} (auto-summed).** Your active branches roll up into "
                    f"this total automatically—nothing is double-counted."
                )

            show_cols = [
                "id",
                "subcategory_name",
                "amount",
                "schedule_type",
                "due_day",
                "effective_start",
                "effective_end",
                "_status",
            ]
            avail = [c for c in show_cols if c in tree_df.columns]
            st.dataframe(
                tree_df[avail].rename(columns={"_status": "status", "subcategory_name": "branch"}),
                use_container_width=True,
                hide_index=True,
            )

            # Inline Add Branch to this Tree
            st.markdown(f"**➕ Add Branch / Subcategory to `{cat_name}`**")
            with st.form(f"add_branch_{cat_name}", clear_on_submit=True):
                b1, b2, b3, b4 = st.columns(4)
                b_sub = b1.text_input("Branch Name", placeholder="e.g. Electric, Produce, Bars")
                b_amt = b2.number_input("Amount ($)", min_value=0.0, step=1.0, value=0.0)
                b_sched = b3.selectbox(
                    "Schedule",
                    ["monthly_due_day", "weekly", "specific_week", "per_period"],
                    key=f"bsched_{cat_name}",
                )
                b_due = b4.number_input("Due Day", min_value=1, max_value=31, value=1, key=f"bdue_{cat_name}")
                b5, b6 = st.columns(2)
                b_start = b5.date_input("Effective Start", value=date(today.year, today.month, 1), key=f"bstart_{cat_name}")
                b_has_end = b6.checkbox("Has end date?", value=False, key=f"bhase_{cat_name}")
                b_end = st.date_input("Effective End", value=date(today.year, 12, 31), key=f"bend_{cat_name}") if b_has_end else None

                if st.form_submit_button(f"Add Branch to {cat_name}"):
                    sub_clean = b_sub.strip()
                    if not sub_clean or float(b_amt) <= 0:
                        st.error("Enter a branch name and amount greater than $0.00.")
                    else:
                        try:
                            get_or_create_category(cat_name, sub_clean, sb=sb)
                            _insert_budget_bill_safe(
                                {
                                    "name": sub_clean,
                                    "category": cat_name,
                                    "subcategory_name": sub_clean,
                                    "amount": float(b_amt),
                                    "schedule_type": b_sched,
                                    "due_day": int(b_due),
                                    "week_of_period": 1,
                                    "effective_start": b_start,
                                    "effective_end": b_end,
                                    "active": True,
                                },
                                sb=sb,
                            )
                            st.success(f"✅ Added {cat_name} → {sub_clean} (${float(b_amt):,.2f})")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Could not add branch: {exc}")

            # Step-Change Price Adjustment (preserves history!)
            st.markdown(f"**🔄 Step-Change a Bill Price in `{cat_name}` (History-Safe)**")
            st.caption(
                "Closes the old row with an `effective_end` date and starts a new row at the new price "
                "so past months stay locked at their original amount."
            )
            bill_options = {
                int(r["id"]): f"ID {int(r['id'])}: {r['subcategory_name']} — ${float(r['amount']):,.2f} ({r['_status']})"
                for _, r in tree_df.iterrows()
            }
            sel_id = st.selectbox(
                "Select branch row to adjust",
                list(bill_options.keys()),
                format_func=lambda i: bill_options[i],
                key=f"step_sel_{cat_name}",
            )
            sel_row = tree_df[tree_df["id"] == sel_id].iloc[0]

            s1, s2, s3 = st.columns(3)
            new_price = s1.number_input(
                "New Amount ($)",
                min_value=0.0,
                value=float(sel_row["amount"]),
                step=1.0,
                key=f"step_amt_{cat_name}_{sel_id}",
            )
            new_eff_start = s2.date_input(
                "New Price Starts On",
                value=date(today.year, today.month, 1),
                key=f"step_start_{cat_name}_{sel_id}",
            )
            use_step_end = s3.checkbox("Temporary / promo end date?", value=False, key=f"step_he_{cat_name}_{sel_id}")
            new_eff_end = (
                st.date_input(
                    "New Price Ends On",
                    value=new_eff_start + timedelta(days=150),
                    key=f"step_end_{cat_name}_{sel_id}",
                )
                if use_step_end
                else None
            )

            col_btn1, col_btn2 = st.columns(2)
            if col_btn1.button("🔄 Apply Step-Change (Keep History)", key=f"apply_step_{cat_name}_{sel_id}"):
                close_date = new_eff_start - timedelta(days=1)
                try:
                    _save_budget_bill(
                        int(sel_id),
                        {
                            "effective_end": close_date,
                        },
                        sb=sb,
                    )
                    _insert_budget_bill_safe(
                        {
                            "name": str(sel_row["subcategory_name"]),
                            "category": cat_name,
                            "subcategory_name": str(sel_row["subcategory_name"]),
                            "amount": float(new_price),
                            "schedule_type": str(sel_row.get("schedule_type", "monthly_due_day")),
                            "due_day": int(sel_row.get("due_day", 1) or 1),
                            "week_of_period": int(sel_row.get("week_of_period", 1) or 1),
                            "effective_start": new_eff_start,
                            "effective_end": new_eff_end,
                            "active": True,
                        },
                        sb=sb,
                    )
                    st.success(
                        f"✅ Closed ID {sel_id} on {close_date.isoformat()} and started "
                        f"${float(new_price):,.2f} on {new_eff_start.isoformat()}."
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not apply step-change: {exc}")

            if col_btn2.button("🗑️ Delete Selected Row", key=f"del_bill_{cat_name}_{sel_id}"):
                try:
                    _delete_budget_bill(int(sel_id), sb=sb)
                    st.success(f"Deleted row ID {sel_id}.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not delete row: {exc}")
