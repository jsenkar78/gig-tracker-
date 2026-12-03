from datetime import date
import pandas as pd
import streamlit as st

from config.irs_rules import PLATFORMS, get_mileage_rate
from data.supabase_repo import insert_entry


def render_entry_tab(entries: pd.DataFrame, last_odo: float, sb=None) -> None:
    """Render Tab 1: Add a daily Business or Personal entry."""
    st.subheader("Add a daily entry")

    # Display persistent warning across st.rerun() if set on previous submission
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
                income = st.number_input("Income ($)", min_value=0.0, step=0.01)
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
        submitted = st.form_submit_button("💾 Save")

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
                  
