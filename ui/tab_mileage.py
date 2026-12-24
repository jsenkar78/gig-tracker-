from datetime import date, datetime
import pandas as pd
import streamlit as st

from config.irs_rules import PLATFORMS, get_mileage_rate
from data.supabase_repo import delete_entry, insert_entry, update_entry


def _elapsed_session_hours(now_dt: datetime) -> float:
    banked_sec = float(st.session_state.get("timer_banked_seconds", 0.0))
    running_since = st.session_state.get("timer_running_since")
    if running_since is not None:
        banked_sec += max(0.0, (now_dt - running_since).total_seconds())
    return round(banked_sec / 3600.0, 2)


def render_mileage_tab(entries: pd.DataFrame, last_odo: float, sb=None) -> None:
    """Dedicated Mileage & Shift Hours tab with Pause/Resume timer."""
    st.subheader("⏱️ Shift Hours Tracker (Pause & Resume)")
    st.caption(
        "Start your shift, pause during breaks, and resume later—it keeps one running total "
        "so you don't have to add split blocks together by hand."
    )

    now_dt = datetime.now()
    st.session_state.setdefault("timer_status", "Stopped")
    st.session_state.setdefault("timer_banked_seconds", 0.0)
    st.session_state.setdefault("timer_running_since", None)

    status = st.session_state["timer_status"]
    live_hours = _elapsed_session_hours(now_dt)

    c_stat, c_hrs, c_b1, c_b2, c_b3 = st.columns([1.2, 1.2, 1, 1, 1])
    c_stat.metric("Timer Status", status)
    c_hrs.metric("Total Shift Hours", f"{live_hours:.2f} hrs")

    if c_b1.button("▶️ Start / Resume", use_container_width=True, disabled=(status == "Running")):
        st.session_state["timer_running_since"] = datetime.now()
        st.session_state["timer_status"] = "Running"
        st.rerun()

    if c_b2.button("⏸️ Pause", use_container_width=True, disabled=(status != "Running")):
        started_at = st.session_state.get("timer_running_since")
        if started_at is not None:
            st.session_state["timer_banked_seconds"] = float(st.session_state["timer_banked_seconds"]) + max(
                0.0, (datetime.now() - started_at).total_seconds()
            )
        st.session_state["timer_running_since"] = None
        st.session_state["timer_status"] = "Paused"
        st.rerun()

    if c_b3.button("🔄 Reset Timer", use_container_width=True):
        st.session_state["timer_banked_seconds"] = 0.0
        st.session_state["timer_running_since"] = None
        st.session_state["timer_status"] = "Stopped"
        st.rerun()

    apply_col1, apply_col2 = st.columns([2, 1])
    manual_override = apply_col1.number_input(
        "Hours to apply to next Business shift",
        min_value=0.0,
        step=0.05,
        value=float(live_hours),
        key="shift_hours_to_apply",
    )
    if apply_col2.button("📥 Send Hours to Form Below", use_container_width=True):
        st.session_state["prefill_hours_worked"] = float(manual_override)
        st.success(f"✅ Ready to log {float(manual_override):.2f} hours below.")

    st.divider()
    st.subheader("🚗 Log Mileage & Gig Shift (Business & Personal)")

    pending_warning = st.session_state.pop("pending_odo_warning", None)
    if pending_warning:
        st.warning(pending_warning)

    default_hrs = float(st.session_state.pop("prefill_hours_worked", live_hours))

    with st.form("add_mileage_entry_form", clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            entry_type = st.selectbox("Entry Type", ["Business", "Personal"])
            if entry_type == "Business":
                entry_date = st.date_input("Date", value=date.today())
                platform = st.selectbox("Platform", PLATFORMS)
                income = st.number_input("Gig Income ($)", min_value=0.0, step=0.01)
                hours_worked = st.number_input("Hours Worked", min_value=0.0, step=0.05, value=default_hrs)
                start_date = end_date = entry_date
            else:
                date_range = st.date_input("Date Range", value=(date.today(), date.today()))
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
        if st.form_submit_button("💾 Save Mileage Entry"):
            if odo_end <= odo_start:
                st.error("❌ End odometer must be greater than start.")
            elif entry_type == "Business" and hours_worked <= 0:
                st.error("❌ Enter Hours Worked (or use the timer above) for Business entries.")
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
                                    f"but you started at {float(odo_start):,.1f}."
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

                    if entry_type == "Business":
                        st.session_state["timer_banked_seconds"] = 0.0
                        st.session_state["timer_running_since"] = None
                        st.session_state["timer_status"] = "Stopped"

                    miles = float(odo_end) - float(odo_start)
                    _ = get_mileage_rate(entry_date)
                    st.success(f"✅ Saved {entry_type} entry on {entry_date} ({miles:.1f} mi).")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Save failed: {exc}")

    st.divider()
    st.subheader("📋 Recent Driving Log")
    if entries.empty:
        st.info("No driving entries logged yet.")
    else:
        show_cols = [
            c
            for c in [
                "entry_date",
                "entry_type",
                "platform",
                "odo_start",
                "odo_end",
                "miles",
                "hours_worked",
                "income",
                "notes",
            ]
            if c in entries.columns
        ]
        st.dataframe(
            entries.sort_values(["entry_date", "id"], ascending=[False, False])[show_cols].style.format(
                {
                    "odo_start": "{:,.1f}",
                    "odo_end": "{:,.1f}",
                    "miles": "{:,.1f}",
                    "hours_worked": "{:.2f}",
                    "income": "${:,.2f}",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    with st.expander("✏️ Inline Edit Mileage & Shifts", expanded=False):
        if entries is None or entries.empty:
            st.info("No mileage entries logged yet.")
        else:
            m_cols = [
                c
                for c in [
                    "id",
                    "entry_date",
                    "entry_type",
                    "platform",
                    "odo_start",
                    "odo_end",
                    "hours_worked",
                    "income",
                    "notes",
                ]
                if c in entries.columns
            ]
            recent_entries = entries.sort_values(["entry_date", "id"], ascending=[False, False]).reset_index(drop=True)
            edited_m = st.data_editor(
                recent_entries[m_cols],
                use_container_width=True,
                hide_index=True,
                disabled=["id"],
                key="mileage_editor",
            )
            if st.button("💾 Save Mileage Edits"):
                for _, row in edited_m.iterrows():
                    update_entry(
                        int(row["id"]),
                        {
                            "entry_date": pd.to_datetime(row["entry_date"]).date().isoformat(),
                            "entry_type": str(row.get("entry_type", "Business")),
                            "platform": str(row.get("platform") or "").strip(),
                            "odo_start": float(row.get("odo_start") or 0.0),
                            "odo_end": float(row.get("odo_end") or 0.0),
                            "hours_worked": float(row.get("hours_worked") or 0.0),
                            "income": float(row.get("income") or 0.0),
                            "notes": str(row.get("notes") or "").strip(),
                        },
                        sb=sb,
                    )
                st.success("Saved mileage edits.")
                st.rerun()
            del_mid = st.selectbox("Delete shift ID", options=recent_entries["id"].tolist(), key="del_mileage_id")
            if st.button("🗑️ Delete Selected Shift"):
                delete_entry(int(del_mid), sb=sb)
                st.rerun()
