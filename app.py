import streamlit as st
import pandas as pd
from datetime import date, datetime, timedelta
from calendar import monthrange
from supabase import create_client, ClientOptions
import io

# Connect to Supabase
sb = create_client(
    st.secrets["SUPABASE_URL"],
    st.secrets["SUPABASE_KEY"],
    options=ClientOptions(schema="public", auto_refresh_token=False, persist_session=False)
)

PLATFORMS = ["DoorDash", "Uber", "Other"]
TAX_RATE = 0.30 # 15.3% SE Tax + ~12% Fed + 2.5% City ≈ 30%

st.set_page_config(page_title="Gig Tracker", page_icon="🚗", layout="wide")
st.title("🚗 Gig Income & Mileage Tracker")


# ---------------- Helpers ----------------
def get_mileage_rate(d: date) -> float:
    if d >= date(2026, 7, 1): return 0.76
    elif d >= date(2026, 1, 1): return 0.725
    elif d >= date(2025, 1, 1): return 0.70
    return 0.67

def monday_of_week(d: date) -> date:
    return d - timedelta(days=d.weekday())

def load_entries() -> pd.DataFrame:
    res = sb.table("entries").select("*").order("entry_date").order("id").execute()
    df = pd.DataFrame(res.data)
    if df.empty:
        return df
    
    df["entry_date"] = pd.to_datetime(df["entry_date"]).dt.date
    if "miles" not in df.columns or df["miles"].isna().any():
        df["miles"] = df["odo_end"].astype(float) - df["odo_start"].astype(float)
    if "entry_type" not in df.columns:
        df["entry_type"] = "Business"
    df["entry_type"] = df["entry_type"].fillna("Business")
    if "hours_worked" not in df.columns:
        df["hours_worked"] = 0.0
    df["hours_worked"] = df["hours_worked"].fillna(0.0)

    df["week_start"] = df["entry_date"].apply(monday_of_week)
    df["rate"] = df["entry_date"].apply(get_mileage_rate)
    
    df["mileage_ded"] = df.apply(lambda row: row["miles"] * row["rate"] if row["entry_type"] == "Business" else 0.0, axis=1)
    df["taxable_profit"] = df.apply(lambda row: row["income"] - row["mileage_ded"] if row["entry_type"] == "Business" else 0.0, axis=1)
    return df

def load_writeoffs() -> pd.DataFrame:
    res = sb.table("writeoffs").select("*").order("id").execute()
    return pd.DataFrame(res.data)

def recurring_total(writeoffs: pd.DataFrame, weeks: float, months: float) -> float:
    if writeoffs.empty: return 0.0
    active = writeoffs[writeoffs["active"] == True]
    return sum(float(w["amount"]) * (months if w["frequency"] == "monthly" else weeks) for _, w in active.iterrows())

def per_platform(df: pd.DataFrame) -> dict:
    df_biz = df[df["entry_type"] == "Business"]
    return {p: {"income": df_biz[df_biz["platform"] == p]["income"].sum(), "miles": df_biz[df_biz["platform"] == p]["miles"].sum()} for p in PLATFORMS}

entries = load_entries()
writeoffs = load_writeoffs()
last_odo = float(entries.sort_values("entry_date").iloc[-1]["odo_end"]) if not entries.empty else 0.0


# ---------------- Tabs ----------------
tab_entry, tab_view, tab_writeoffs = st.tabs(
    ["➕ Add Entry", "📊 View / Weekly Breakdown", "⚙️ Recurring Write-offs"]
)


# ================= TAB 1: ADD ENTRY =================
with tab_entry:
    st.subheader("Add a daily entry")
    with st.form("add_entry", clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            entry_type = st.selectbox("Entry Type", ["Business", "Personal"])
            
            if entry_type == "Business":
                entry_date = st.date_input("Date", value=date.today(), max_value=date.today())
                platform = st.selectbox("Platform", PLATFORMS)
                income = st.number_input("Income ($)", min_value=0.0, step=0.01)
                hours_worked = st.number_input("Hours Worked (Active)", min_value=0.0, step=0.1)
            else:
                # Date Range for Personal Entries
                date_range = st.date_input("Date Range", value=(date.today(), date.today()), max_value=date.today())
                if isinstance(date_range, tuple) and len(date_range) == 2:
                    start_date, end_date = date_range
                else:
                    start_date = end_date = date_range
                entry_date = start_date
                
        with col2:
            odo_start = st.number_input("Odometer start", min_value=0.0, step=0.1, value=last_odo)
            odo_end = st.number_input("Odometer end", min_value=0.0, step=0.1, value=last_odo)
            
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
                    
                    # Check for Odometer Mismatch (Only for Business entries to avoid warning when logging a lump personal trip)
                    if entry_type == "Business":
                        past_entries = entries[entries["entry_date"] < entry_date].sort_values("entry_date")
                        if not past_entries.empty:
                            prev_odo = float(past_entries.iloc[-1]["odo_end"])
                            if odo_start != prev_odo and odo_start != 0:
                                st.warning(f"⚠️ Odometer mismatch: Last logged entry ended at {prev_odo:,.1f}, but you started at {odo_start:,.1f}. Did you forget to log a personal trip?")

                    # Format notes for Personal Date Ranges
                    if entry_type == "Personal" and start_date != end_date:
                        notes = f"Personal Trip: {start_date} to {end_date}. {notes}".strip()
                    
                    sb.table("entries").insert({
                        "entry_date": entry_date.isoformat(), "entry_type": entry_type,
                        "platform": final_platform, "income": final_income,
                        "odo_start": float(odo_start), "odo_end": float(odo_end), 
                        "hours_worked": final_hours, "notes": notes,
                    }).execute()
                    
                    miles = odo_end - odo_start
                    rate = get_mileage_rate(entry_date) if entry_type == "Business" else 0.0
                    
                    msg = f"✅ Saved {entry_type} on {entry_date} | {miles:.1f} miles."
                    if entry_type == "Business":
                        hourly = final_income / final_hours if final_hours > 0 else 0
                        msg += f" | Income: ${final_income:.2f} | Hours: {final_hours:.1f} | Hourly: ${hourly:.2f}/hr"
                        
                    st.success(msg)
                    st.rerun()
                except Exception as e:
                    st.error(f"Save failed: {e}")


              # ================= TAB 2: VIEW / BREAKDOWN =================
with tab_view:
    if entries.empty:
        st.info("No entries yet. Add one in the ➕ tab.")
    else:
        months_available = sorted({(e.year, e.month) for e in entries["entry_date"]}, reverse=True)
        month_labels = [datetime(y, m, 1).strftime("%B %Y") for y, m in months_available]
        picked_label = st.selectbox("Select month", month_labels, index=0)
        picked_year, picked_month = months_available[month_labels.index(picked_label)]

        days_in_month = monthrange(picked_year, picked_month)[1]
        month_start_date = date(picked_year, picked_month, 1)
        month_end_date = date(picked_year, picked_month, days_in_month)

        month_df = entries[(entries["entry_date"].apply(lambda d: d.year) == picked_year) & (entries["entry_date"].apply(lambda d: d.month) == picked_month)].copy()
        month_df_biz = month_df[month_df["entry_type"] == "Business"]
        month_df_pers = month_df[month_df["entry_type"] == "Personal"]

        month_income = month_df_biz["income"].sum()
        month_biz_miles = month_df_biz["miles"].sum()
        month_pers_miles = month_df_pers["miles"].sum()
        month_total_miles = month_biz_miles + month_pers_miles
        month_mileage = month_df_biz["mileage_ded"].sum()
        month_rec = recurring_total(writeoffs, weeks=days_in_month / 7, months=1.0)
        month_total_writeoffs = month_mileage + month_rec
        month_net_profit = month_income - month_total_writeoffs
        month_tax_savings = month_net_profit * TAX_RATE if month_net_profit > 0 else 0
        month_hours = month_df_biz["hours_worked"].sum()
        month_hourly = month_income / month_hours if month_hours > 0 else 0

        st.subheader(f"📅 {picked_label} — Monthly Summary")
        
        # --- COMPACT SUMMARY TABLE WITH CLEAR MATH FLOW ---
        summary_data = {
            "Gross Income": [f"${month_income:,.2f}"],
            "Mileage Shield": [f"-${month_mileage:,.2f}"],
            "Recurring Bills": [f"-${month_rec:,.2f}"],
            "Total Write-offs": [f"${month_total_writeoffs:,.2f}"],
            "Net Profit (Sch C)": [f"${month_net_profit:,.2f}"],
            "Set Aside Tax": [f"${month_tax_savings:,.2f}"]
        }
        st.dataframe(pd.DataFrame(summary_data), hide_index=True, use_container_width=True)

        st.subheader("🚙 Mileage & Platforms (this month)")
        pp = per_platform(month_df)
        
        platform_data = {
            "DoorDash": [f"${pp['DoorDash']['income']:,.2f}", f"{pp['DoorDash']['miles']:,.1f} mi"],
            "Uber": [f"${pp['Uber']['income']:,.2f}", f"{pp['Uber']['miles']:,.1f} mi"],
            "Other": [f"${pp['Other']['income']:,.2f}", f"{pp['Other']['miles']:,.1f} mi"],
            "TOTALS": [f"${month_income:,.2f}", f"{month_biz_miles:,.1f} mi"]
        }
        st.dataframe(pd.DataFrame(platform_data, index=["Income", "Miles"]), use_container_width=True)
        
        st.markdown(f"""
        <div style="background-color: #e6f3ff; padding: 10px; border-radius: 5px; font-weight: bold; font-size: 14px; margin-top: -10px; margin-bottom: 20px;">
            <div style="display: flex; justify-content: space-between;">
                <span>Total Biz Miles: {month_biz_miles:,.1f}</span>
                <span>Total Pers Miles: {month_pers_miles:,.1f}</span>
                <span>Overall Total: {month_total_miles:,.1f} mi</span>
            </div>
        </div>
        """, unsafe_allow_html=True)

        st.divider()

        st.subheader("📆 Week-by-week breakdown (Monday–Sunday)")
        
        curr_date = month_start_date
        while curr_date.weekday() != 0: 
            curr_date += timedelta(days=1)
            
        weeks_present = []
        while curr_date.month == picked_month:
            weeks_present.append(curr_date)
            curr_date += timedelta(days=7)

        run_income = run_writeoffs = run_profit = run_hours = 0.0

        for idx, wk_start in enumerate(weeks_present, start=1):
            wk_end = wk_start + timedelta(days=6)
            in_month_start = max(wk_start, month_start_date)
            in_month_end = min(wk_end, month_end_date)
            days_in_wk_bucket = (in_month_end - in_month_start).days + 1

            wk_df = month_df[month_df["week_start"] == wk_start]
            wk_df_biz = wk_df[wk_df["entry_type"] == "Business"]
            wk_df_pers = wk_df[wk_df["entry_type"] == "Personal"]
            
            wk_income = wk_df_biz["income"].sum()
            wk_biz_miles = wk_df_biz["miles"].sum()
            wk_pers_miles = wk_df_pers["miles"].sum()
            wk_mileage = wk_df_biz["mileage_ded"].sum()
            wk_hours = wk_df_biz["hours_worked"].sum()
            wk_hourly = wk_income / wk_hours if wk_hours > 0 else 0
            
            wk_rec = recurring_total(writeoffs, weeks=days_in_wk_bucket / 7, months=days_in_wk_bucket / days_in_month)
            wk_total_wo = wk_mileage + wk_rec
            wk_net_profit = wk_income - wk_total_wo
            wk_tax_savings = wk_net_profit * TAX_RATE if wk_net_profit > 0 else 0

            run_income += wk_income
            run_writeoffs += wk_total_wo
            run_profit += wk_net_profit
            run_hours += wk_hours

            wk_label = f"{wk_start.strftime('%b %d')} – {wk_end.strftime('%b %d')}"
            expander_title = f"**Week {idx}** ({wk_label}) — Gross ${wk_income:.2f} | Net ${wk_net_profit:.2f}"
            
            with st.expander(expander_title):
                if wk_df.empty:
                    st.info("No entries logged for this week.")
                else:
                    st.caption(f"📈 **Running total through Week {idx}:** Gross ${run_income:,.2f} | Write-offs ${run_writeoffs:,.2f} | Net ${run_profit:,.2f}")

                    wk_table = wk_df[["entry_date", "entry_type", "platform", "income", "hours_worked", "miles", "mileage_ded", "taxable_profit", "notes"]].rename(columns={
                        "entry_date": "Date", "entry_type": "Type", "platform": "Platform", "income": "Income", 
                        "hours_worked": "Hours", "miles": "Miles", 
                        "mileage_ded": "Mileage Shield", "taxable_profit": "Net Profit", "notes": "Notes"
                    })
                    
                    st.dataframe(wk_table.style.format({
                        "Income": "${:,.2f}", "Miles": "{:,.1f}", "Hours": "{:,.1f}",
                        "Mileage Shield": "${:,.2f}", "Net Profit": "${:,.2f}"
                    }), use_container_width=True, hide_index=True)
                    
                    # LOCKED TOTAL ROW
                    st.markdown(f"""
                    <div style="background-color: #f0f2f6; padding: 10px; border-radius: 5px; font-weight: bold; font-size: 14px;">
                        <div style="display: flex; justify-content: space-between; margin-bottom: 5px;">
                            <span>Income:</span> <span>${wk_income:,.2f}</span>
                        </div>
                        <div style="display: flex; justify-content: space-between; margin-bottom: 5px; color: #555;">
                            <span>Mileage Shield:</span> <span>-${wk_mileage:,.2f}</span>
                        </div>
                        <div style="display: flex; justify-content: space-between; margin-bottom: 5px; color: #555;">
                            <span>Recurring Write-offs:</span> <span>-${wk_rec:,.2f}</span>
                        </div>
                        <hr style="margin: 5px 0; border-top: 1px solid #ccc;">
                        <div style="display: flex; justify-content: space-between; color: #0068c9;">
                            <span>Net Profit:</span> <span>${wk_net_profit:,.2f}</span>
                        </div>
                        <div style="font-size: 12px; color: #888; margin-top: 10px; border-top: 1px solid #ddd; padding-top: 5px;">
                            Biz Miles: {wk_biz_miles:,.1f} | Pers Miles: {wk_pers_miles:,.1f} | Total: {wk_biz_miles + wk_pers_miles:,.1f}
                        </div>
                    </div>
                    """, unsafe_allow_html=True)

        st.divider()

        st.subheader("🗂️ All entries this month")
        display_df = month_df[["entry_date", "entry_type", "platform", "income", "hours_worked", "miles", "mileage_ded", "taxable_profit", "notes"]].rename(columns={
            "entry_date": "Date", "entry_type": "Type", "platform": "Platform", "income": "Income", 
            "hours_worked": "Hours", "miles": "Miles", 
            "mileage_ded": "Mileage Shield", "taxable_profit": "Net Profit", "notes": "Notes"
        }).sort_values("Date", ascending=False)

        st.dataframe(display_df.style.format({
            "Income": "${:,.2f}", "Miles": "{:,.1f}", "Hours": "{:,.1f}",
            "Mileage Shield": "${:,.2f}", "Net Profit": "${:,.2f}"
        }), use_container_width=True, hide_index=True)

        st.markdown(f"""
        <div style="background-color: #f0f2f6; padding: 10px; border-radius: 5px; font-weight: bold; font-size: 14px;">
            <div style="display: flex; justify-content: space-between; margin-bottom: 5px;">
                <span>Month Income:</span> <span>${month_income:,.2f}</span>
            </div>
            <div style="display: flex; justify-content: space-between; margin-bottom: 5px; color: #555;">
                <span>Total Mileage Shield:</span> <span>-${month_mileage:,.2f}</span>
            </div>
            <div style="display: flex; justify-content: space-between; margin-bottom: 5px; color: #555;">
                <span>Total Recurring Write-offs:</span> <span>-${month_rec:,.2f}</span>
            </div>
            <hr style="margin: 5px 0; border-top: 1px solid #ccc;">
            <div style="display: flex; justify-content: space-between; color: #0068c9;">
                <span>Net Schedule C Profit:</span> <span>${month_net_profit:,.2f}</span>
            </div>
            <div style="font-size: 12px; color: #888; margin-top: 10px; border-top: 1px solid #ddd; padding-top: 5px; display: flex; justify-content: space-between;">
                <span>Biz Miles: {month_biz_miles:,.1f}</span>
                <span>Pers Miles: {month_pers_miles:,.1f}</span>
                <span>Total: {month_total_miles:,.1f}</span>
            </div>
        </div>
        """, unsafe_allow_html=True)

        with st.expander("✏️ Edit or delete an entry from this month"):
            entry_ids = month_df["id"].tolist()
            selected_entry_id = st.selectbox(
                "Select entry to edit or delete", options=entry_ids,
                format_func=lambda i: f"#{i} — {month_df.loc[month_df['id']==i, 'entry_date'].iloc[0]} | {month_df.loc[month_df['id']==i, 'entry_type'].iloc[0]} | ${month_df.loc[month_df['id']==i, 'income'].iloc[0]:.2f}",
            )
            erow = month_df.loc[month_df["id"] == selected_entry_id].iloc[0]

            with st.form("edit_entry_form"):
                ec1, ec2, ec3 = st.columns(3)
                ed_date = ec1.date_input("Date", value=erow["entry_date"], max_value=date.today())
                ed_type = ec2.selectbox("Type", ["Business", "Personal"], index=0 if erow["entry_type"]=="Business" else 1)
                
                if ed_type == "Business":
                    ed_plat = ec3.selectbox("Platform", PLATFORMS, index=PLATFORMS.index(erow["platform"]) if erow["platform"] in PLATFORMS else 0)
                else:
                    ed_plat = "N/A"
                    ec3.write("*(Personal Drive)*")
                
                ec4, ec5, ec6 = st.columns(3)
                ed_inc = ec4.number_input("Income ($)", value=float(erow["income"]), min_value=0.0, step=0.01, disabled=(ed_type=="Personal"))
                ed_hrs = ec5.number_input("Hours Worked", value=float(erow["hours_worked"]), min_value=0.0, step=0.1, disabled=(ed_type=="Personal"))
                ed_notes = st.text_input("Notes", value=erow["notes"] or "")

                ec7, ec8 = st.columns(2)
                ed_start = ec7.number_input("Odometer start", value=float(erow["odo_start"]), min_value=0.0, step=0.1)
                ed_end = ec8.number_input("Odometer end", value=float(erow["odo_end"]), min_value=0.0, step=0.1)

                b1, b2 = st.columns(2)
                save_entry_btn = b1.form_submit_button("💾 Save changes")
                del_entry_btn = b2.form_submit_button("🗑️ Delete this entry")

                if save_entry_btn:
                    if ed_end <= ed_start:
                        st.error("❌ End odometer must be greater than start odometer.")
                    else:
                        final_inc = float(ed_inc) if ed_type == "Business" else 0.0
                        final_hrs = float(ed_hrs) if ed_type == "Business" else 0.0
                        sb.table("entries").update({
                            "entry_date": ed_date.isoformat(), "entry_type": ed_type, "platform": ed_plat,
                            "income": final_inc, "hours_worked": final_hrs, "odo_start": float(ed_start), "odo_end": float(ed_end), "notes": ed_notes,
                        }).eq("id", int(selected_entry_id)).execute()
                        st.success(f"✅ Updated entry #{selected_entry_id}")
                        st.rerun()

                if del_entry_btn:
                    sb.table("entries").delete().eq("id", int(selected_entry_id)).execute()
                    st.success(f"🗑️ Deleted entry #{selected_entry_id}")
                    st.rerun()

        st.divider()
        st.subheader("🖨️ Export / Print")
        ec1, ec2 = st.columns(2)

        with ec1:
            csv_buf = io.StringIO()
            month_df[["entry_date", "entry_type", "week_start", "platform", "income", "hours_worked", "miles", "rate", "mileage_ded", "taxable_profit", "notes"]] \
                .rename(columns={"entry_date": "Date", "entry_type": "Type", "week_start": "Week Starting", "platform": "Platform", "income": "Income", "hours_worked": "Hours", "miles": "Miles", "rate": "IRS Rate", "mileage_ded": "Mileage Shield", "taxable_profit": "Net Profit", "notes": "Notes"}) \
                .sort_values("Date").to_csv(csv_buf, index=False)
            st.download_button(label="⬇️ Download this month as CSV", data=csv_buf.getvalue(), file_name=f"gig_{picked_year}_{picked_month:02d}.csv", mime="text/csv")

        with ec2:
            if st.button("🖨️ Show printable report"):
                st.session_state["show_print"] = True

        if st.session_state.get("show_print"):
            st.markdown("---")
            st.markdown(f"### Monthly Income & Mileage Report — {picked_label}")
            st.markdown(
                f"**Gross income:** ${month_income:,.2f}  \n"
                f"**Mileage Shield:** ${month_mileage:,.2f}  \n"
                f"**Recurring Write-offs:** ${month_rec:,.2f}  \n"
                f"**Total Write-offs:** ${month_total_writeoffs:,.2f}  \n"
                f"**Net Schedule C Profit:** ${month_net_profit:,.2f}  \n"
                f"**Suggested Tax Set-Aside:** ${month_tax_savings:,.2f}  \n"
                f"**Total Hours Worked:** {month_hours:,.1f} (${month_hourly:,.2f}/hr avg)  \n"
                f"**Miles Logged:** {month_biz_miles:,.1f} Biz / {month_pers_miles:,.1f} Pers / {month_total_miles:,.1f} Total"
            )
            st.caption("Press Ctrl+P (or Cmd+P on Mac) to print this report.")


# ================= TAB 3: MANAGE WRITE-OFFS =================
with tab_writeoffs:
    st.subheader("Your recurring write-offs")
    if not writeoffs.empty:
        st.dataframe(writeoffs[["id", "name", "amount", "frequency", "active"]], use_container_width=True, hide_index=True)
        st.divider()
        st.subheader("Edit a write-off")
        edit_id = st.selectbox("Choose a write-off to edit", options=writeoffs["id"].tolist(), format_func=lambda i: f"#{i} — {writeoffs.loc[writeoffs['id']==i,'name'].iloc[0]}")
        row = writeoffs.loc[writeoffs["id"] == edit_id].iloc[0]

        with st.form("edit_writeoff"):
            e1, e2, e3, e4 = st.columns(4)
            new_name = e1.text_input("Name", value=row["name"])
            new_amt = e2.number_input("Amount ($)", value=float(row["amount"]), step=0.01)
            new_freq = e3.selectbox("Frequency", ["monthly", "weekly"], index=0 if row["frequency"] == "monthly" else 1)
            new_active = e4.checkbox("Active", value=bool(row["active"]))
            save_edit = st.form_submit_button("💾 Save changes")

            if save_edit:
                sb.table("writeoffs").update({"name": new_name, "amount": float(new_amt), "frequency": new_freq, "active": bool(new_active)}).eq("id", int(edit_id)).execute()
                st.success(f"✅ Updated write-off #{edit_id}")
                st.rerun()

        st.divider()
        st.subheader("Delete a write-off")
        del_id = st.selectbox("Choose a write-off to delete permanently", options=writeoffs["id"].tolist(), format_func=lambda i: f"#{i} — {writeoffs.loc[writeoffs['id']==i,'name'].iloc[0]}", key="del_wo")
        if st.button("🗑️ Delete permanently"):
            sb.table("writeoffs").delete().eq("id", int(del_id)).execute()
            st.success(f"Deleted write-off #{del_id}")
            st.rerun()
    else:
        st.info("No write-offs yet. Add one below.")

    st.divider()
    st.subheader("Add new write-off")
    with st.form("add_writeoff", clear_on_submit=True):
        wcol1, wcol2, wcol3 = st.columns(3)
        wname = wcol1.text_input("Name", placeholder="e.g. Business Phone Line")
        wamount = wcol2.number_input("Amount ($)", min_value=0.0, step=0.01)
        wfreq = wcol3.selectbox("Frequency", ["monthly", "weekly"])
        wsub = st.form_submit_button("💾 Save write-off")
        if wsub and wname:
            sb.table("writeoffs").insert({"name": wname, "amount": float(wamount), "frequency": wfreq, "active": True}).execute()
            st.success(f"✅ Added {wname} — ${wamount:.2f}/{wfreq}")
            st.rerun()                   
