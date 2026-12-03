from datetime import date, datetime, timedelta
from calendar import monthrange
import io
import pandas as pd
import streamlit as st

from config.irs_rules import PLATFORMS
from core.tax_engine import calculate_tax_waterfall
from data.supabase_repo import (
    delete_entry,
    load_writeoffs,
    update_entry,
)


def _per_platform(df: pd.DataFrame) -> dict[str, dict[str, float]]:
    if df.empty or "entry_type" not in df.columns:
        return {p: {"income": 0.0, "miles": 0.0} for p in PLATFORMS}
    df_biz = df[df["entry_type"] == "Business"]
    return {
        p: {
            "income": float(df_biz[df_biz["platform"] == p]["income"].sum()),
            "miles": float(df_biz[df_biz["platform"] == p]["miles"].sum()),
        }
        for p in PLATFORMS
    }


def _recurring_writeoffs_total(writeoffs: pd.DataFrame, weeks: float, months: float) -> float:
    if writeoffs.empty:
        return 0.0
    active = writeoffs[writeoffs["active"] == True]
    total = 0.0
    for _, w in active.iterrows():
        amt = float(w["amount"])
        freq = str(w["frequency"]).lower()
        total += amt * (months if freq == "monthly" else weeks)
    return float(total)


def _render_tax_waterfall_box(
    label: str,
    net_profit: float,
    weeks_in_window: float,
    tax_profile: dict,
) -> float:
    tax_res = calculate_tax_waterfall(
        period_net_profit=net_profit,
        weeks_in_period=weeks_in_window,
        state_code=tax_profile.get("state_code", "OH"),
        state_rate_override=tax_profile.get("state_rate_override"),
        city_rate=tax_profile.get("city_rate", 0.025),
        filing_status=tax_profile.get("filing_status", "Married Filing Jointly"),
        children_under_17=tax_profile.get("children_under_17", 0),
        other_dependents=tax_profile.get("other_dependents", 0),
        other_household_income=tax_profile.get("other_household_income", 0.0),
    )

    if net_profit <= 0 or not tax_res.get("annual"):
        st.caption(f"🧾 **{label} Tax Set-Aside:** `$0.00` (no positive Schedule C net profit)")
        return 0.0

    p = tax_res["period"]
    a = tax_res["annual"]
    eff_pct = (p["total_tax"] / p["net_profit"] * 100.0) if p["net_profit"] > 0 else 0.0
    state_code = tax_profile.get("state_code", "OH")
    city_pct = float(tax_profile.get("city_rate", 0.025)) * 100.0
    filing_status = tax_profile.get("filing_status", "Married Filing Jointly")

    with st.expander(f"🧾 {label} — Tax Waterfall (${p['total_tax']:,.2f} | {eff_pct:.1f}% effective)"):
        st.caption(
            "Shows how your Schedule C profit flows through Schedule SE, deductions, QBI, and local tax "
            "so you can cross-check your own return."
        )
        waterfall_rows = [
            ("1. Net Schedule C Profit", f"${p['net_profit']:,.2f}", f"${a['net_profit']:,.2f}", "Gross income minus business mileage & write-offs"),
            ("2. Self-Employment Tax (15.3% on 92.35%)", f"${p['se_tax']:,.2f}", f"${a['se_tax']:,.2f}", "Schedule SE: Social Security + Medicare"),
            ("3. Deductible Half of SE Tax (50%)", f"-${p['half_se_ded']:,.2f}", f"-${a['half_se_ded']:,.2f}", "Form 1040 Sch 1: Reduces Adjusted Gross Income"),
            (f"4. Standard Deduction ({filing_status})", f"-${p['std_ded']:,.2f}", f"-${a['std_ded']:,.2f}", "2026 standard deduction (federal income tax only)"),
            ("5. QBI Deduction (20% Sec. 199A)", f"-${p['qbi_ded']:,.2f}", f"-${a['qbi_ded']:,.2f}", "Form 8995: 20% QBI deduction ($400 min if QBI ≥ $1,000)"),
            ("6. Federal Income Tax (after credits)", f"${p['fed_tax']:,.2f}", f"${a['fed_tax']:,.2f}", f"On ${a['fed_taxable']:,.2f} projected federal taxable income"),
            (f"7. State Tax ({state_code})", f"${p['state_tax']:,.2f}", f"${a['state_tax']:,.2f}", "$0 in no-tax states & OH business income up to $250k"),
            (f"8. City / Local Tax ({city_pct:.2f}%)", f"${p['city_tax']:,.2f}", f"${a['city_tax']:,.2f}", "Applied directly to net Schedule C profit"),
            ("TOTAL ESTIMATED TAX SET-ASIDE", f"${p['total_tax']:,.2f}", f"${a['total_tax']:,.2f}", f"Effective rate: {eff_pct:.1f}% of Net Profit"),
        ]
        st.dataframe(
            pd.DataFrame(waterfall_rows, columns=["Step", "This Window", "Annualized Pace", "IRS / Tax Rule"]),
            use_container_width=True,
            hide_index=True,
        )

    return float(p["total_tax"])


def render_breakdown_tab(
    entries: pd.DataFrame,
    writeoffs: pd.DataFrame | None = None,
    tax_profile: dict | None = None,
    sb=None,
) -> None:
    """Render Tab 2: Monthly/Weekly Breakdown, Mileage, Business Write-offs & Tax Waterfall."""
    if entries.empty:
        st.info("No entries yet. Add one in the ➕ tab.")
        return

    wo_df = writeoffs if writeoffs is not None else load_writeoffs(sb=sb)
    profile = tax_profile or {}

    months_available = sorted({(d.year, d.month) for d in entries["entry_date"]}, reverse=True)
    month_labels = [datetime(y, m, 1).strftime("%B %Y") for y, m in months_available]
    picked_label = st.selectbox("Select month", month_labels, index=0)
    picked_year, picked_month = months_available[month_labels.index(picked_label)]

    days_in_month = monthrange(picked_year, picked_month)[1]
    month_start_date = date(picked_year, picked_month, 1)
    month_end_date = date(picked_year, picked_month, days_in_month)

    month_df = entries[
        (entries["entry_date"].apply(lambda d: d.year) == picked_year)
        & (entries["entry_date"].apply(lambda d: d.month) == picked_month)
    ].copy()
    month_df_biz = month_df[month_df["entry_type"] == "Business"]
    month_df_pers = month_df[month_df["entry_type"] == "Personal"]

    month_income = float(month_df_biz["income"].sum())
    month_biz_miles = float(month_df_biz["miles"].sum())
    month_pers_miles = float(month_df_pers["miles"].sum())
    month_total_miles = month_biz_miles + month_pers_miles
    month_mileage = float(month_df_biz["mileage_ded"].sum())
    month_rec = _recurring_writeoffs_total(wo_df, weeks=days_in_month / 7.0, months=1.0)
    month_total_writeoffs = month_mileage + month_rec
    month_net_profit = month_income - month_total_writeoffs
    month_hours = float(month_df_biz["hours_worked"].sum())
    month_hourly = month_income / month_hours if month_hours > 0 else 0.0

    st.subheader(f"📅 {picked_label} — Monthly Summary")

    month_tax_est = calculate_tax_waterfall(
        period_net_profit=month_net_profit,
        weeks_in_period=days_in_month / 7.0,
        state_code=profile.get("state_code", "OH"),
        state_rate_override=profile.get("state_rate_override"),
        city_rate=profile.get("city_rate", 0.025),
        filing_status=profile.get("filing_status", "Married Filing Jointly"),
        children_under_17=profile.get("children_under_17", 0),
        other_dependents=profile.get("other_dependents", 0),
        other_household_income=profile.get("other_household_income", 0.0),
    )["total_tax"]

    summary_data = {
        "Gross Income": [f"${month_income:,.2f}"],
        "Mileage Shield": [f"-${month_mileage:,.2f}"],
        "Business Write-offs": [f"-${month_rec:,.2f}"],
        "Total Write-offs": [f"${month_total_writeoffs:,.2f}"],
        "Net Profit (Sch C)": [f"${month_net_profit:,.2f}"],
        "Est. Tax Set-Aside": [f"${month_tax_est:,.2f}"],
    }
    st.dataframe(pd.DataFrame(summary_data), hide_index=True, use_container_width=True)

    _render_tax_waterfall_box(
        label=f"{picked_label} Pace",
        net_profit=month_net_profit,
        weeks_in_window=days_in_month / 7.0,
        tax_profile=profile,
    )

    st.subheader("🚙 Mileage & Platforms (this month)")
    pp = _per_platform(month_df)
    platform_data = {
        "DoorDash": [f"${pp['DoorDash']['income']:,.2f}", f"{pp['DoorDash']['miles']:,.1f} mi"],
        "Uber": [f"${pp['Uber']['income']:,.2f}", f"{pp['Uber']['miles']:,.1f} mi"],
        "Other": [f"${pp['Other']['income']:,.2f}", f"{pp['Other']['miles']:,.1f} mi"],
        "TOTALS": [f"${month_income:,.2f}", f"{month_biz_miles:,.1f} mi"],
    }
    st.dataframe(pd.DataFrame(platform_data, index=["Income", "Miles"]), use_container_width=True)

    st.markdown(
        f"""
        <div style="background-color: #e6f3ff; color: #0f172a; padding: 10px; border-radius: 5px; font-weight: bold; font-size: 14px; margin-top: -10px; margin-bottom: 20px;">
            <div style="display: flex; justify-content: space-between;">
                <span>Total Biz Miles: {month_biz_miles:,.1f}</span>
                <span>Total Pers Miles: {month_pers_miles:,.1f}</span>
                <span>Overall Total: {month_total_miles:,.1f} mi</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.divider()
    st.subheader("📆 Week-by-week breakdown (Monday–Sunday)")

    curr_date = month_start_date
    while curr_date.weekday() != 0:
        curr_date += timedelta(days=1)

    weeks_present: list[date] = []
    while curr_date.month == picked_month:
        weeks_present.append(curr_date)
        curr_date += timedelta(days=7)

    run_income = run_writeoffs = run_profit = 0.0

    for idx, wk_start in enumerate(weeks_present, start=1):
        wk_end = wk_start + timedelta(days=6)
        in_month_start = max(wk_start, month_start_date)
        in_month_end = min(wk_end, month_end_date)
        days_in_wk_bucket = (in_month_end - in_month_start).days + 1

        wk_df = month_df[month_df["week_start"] == wk_start]
        wk_df_biz = wk_df[wk_df["entry_type"] == "Business"]
        wk_df_pers = wk_df[wk_df["entry_type"] == "Personal"]

        wk_income = float(wk_df_biz["income"].sum())
        wk_biz_miles = float(wk_df_biz["miles"].sum())
        wk_pers_miles = float(wk_df_pers["miles"].sum())
        wk_mileage = float(wk_df_biz["mileage_ded"].sum())
        wk_rec = _recurring_writeoffs_total(
            wo_df,
            weeks=days_in_wk_bucket / 7.0,
            months=days_in_wk_bucket / float(days_in_month),
        )
        wk_total_wo = wk_mileage + wk_rec
        wk_net_profit = wk_income - wk_total_wo

        run_income += wk_income
        run_writeoffs += wk_total_wo
        run_profit += wk_net_profit

        wk_label = f"{wk_start.strftime('%b %d')} – {wk_end.strftime('%b %d')}"
        expander_title = f"**Week {idx}** ({wk_label}) — Gross ${wk_income:.2f} | Net ${wk_net_profit:.2f}"

        with st.expander(expander_title):
            if wk_df.empty:
                st.info("No entries logged for this week.")
            else:
                st.caption(
                    f"📈 **Running total through Week {idx}:** Gross ${run_income:,.2f} | "
                    f"Write-offs ${run_writeoffs:,.2f} | Net ${run_profit:,.2f}"
                )

                wk_table = wk_df[
                    ["entry_date", "entry_type", "platform", "income", "hours_worked", "miles", "mileage_ded", "taxable_profit", "notes"]
                ].rename(
                    columns={
                        "entry_date": "Date",
                        "entry_type": "Type",
                        "platform": "Platform",
                        "income": "Income",
                        "hours_worked": "Hours",
                        "miles": "Miles",
                        "mileage_ded": "Mileage Shield",
                        "taxable_profit": "Pre-Bill Net",
                        "notes": "Notes",
                    }
                )

                st.dataframe(
                    wk_table.style.format(
                        {
                            "Income": "${:,.2f}",
                            "Miles": "{:,.1f}",
                            "Hours": "{:,.1f}",
                            "Mileage Shield": "${:,.2f}",
                            "Pre-Bill Net": "${:,.2f}",
                        }
                    ),
                    use_container_width=True,
                    hide_index=True,
                )

                _render_tax_waterfall_box(
                    label=f"Week {idx}",
                    net_profit=wk_net_profit,
                    weeks_in_window=days_in_wk_bucket / 7.0,
                    tax_profile=profile,
                )

                st.markdown(
                    f"""
                    <div style="background-color: #f0f2f6; color: #0f172a; padding: 10px; border-radius: 5px; font-weight: bold; font-size: 14px; margin-top: 8px;">
                        <div style="display: flex; justify-content: space-between; margin-bottom: 5px;">
                            <span>Income:</span> <span>${wk_income:,.2f}</span>
                        </div>
                        <div style="display: flex; justify-content: space-between; margin-bottom: 5px; color: #334155;">
                            <span>Mileage Shield:</span> <span>-${wk_mileage:,.2f}</span>
                        </div>
                        <div style="display: flex; justify-content: space-between; margin-bottom: 5px; color: #334155;">
                            <span>Recurring Write-offs:</span> <span>-${wk_rec:,.2f}</span>
                        </div>
                        <hr style="margin: 5px 0; border-top: 1px solid #cbd5e1;">
                        <div style="display: flex; justify-content: space-between; color: #0068c9;">
                            <span>Net Profit (Sch C):</span> <span>${wk_net_profit:,.2f}</span>
                        </div>
                        <div style="font-size: 12px; color: #475569; margin-top: 10px; border-top: 1px solid #cbd5e1; padding-top: 5px;">
                            Biz Miles: {wk_biz_miles:,.1f} | Pers Miles: {wk_pers_miles:,.1f} | Total: {wk_biz_miles + wk_pers_miles:,.1f}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    st.divider()
    st.subheader("🗂️ All entries this month")
    display_df = (
        month_df[
            ["entry_date", "entry_type", "platform", "income", "hours_worked", "miles", "mileage_ded", "taxable_profit", "notes"]
        ]
        .rename(
            columns={
                "entry_date": "Date",
                "entry_type": "Type",
                "platform": "Platform",
                "income": "Income",
                "hours_worked": "Hours",
                "miles": "Miles",
                "mileage_ded": "Mileage Shield",
                "taxable_profit": "Pre-Bill Net",
                "notes": "Notes",
            }
        )
        .sort_values("Date", ascending=False)
    )

    st.dataframe(
        display_df.style.format(
            {
                "Income": "${:,.2f}",
                "Miles": "{:,.1f}",
                "Hours": "{:,.1f}",
                "Mileage Shield": "${:,.2f}",
                "Pre-Bill Net": "${:,.2f}",
            }
        ),
        use_container_width=True,
        hide_index=True,
    )

    st.markdown(
        f"""
        <div style="background-color: #f0f2f6; color: #0f172a; padding: 10px; border-radius: 5px; font-weight: bold; font-size: 14px;">
            <div style="display: flex; justify-content: space-between; margin-bottom: 5px;">
                <span>Month Income:</span> <span>${month_income:,.2f}</span>
            </div>
            <div style="display: flex; justify-content: space-between; margin-bottom: 5px; color: #334155;">
                <span>Total Mileage Shield:</span> <span>-${month_mileage:,.2f}</span>
            </div>
            <div style="display: flex; justify-content: space-between; margin-bottom: 5px; color: #334155;">
                <span>Total Recurring Write-offs:</span> <span>-${month_rec:,.2f}</span>
            </div>
            <hr style="margin: 5px 0; border-top: 1px solid #cbd5e1;">
            <div style="display: flex; justify-content: space-between; color: #0068c9;">
                <span>Net Schedule C Profit:</span> <span>${month_net_profit:,.2f}</span>
            </div>
            <div style="font-size: 12px; color: #475569; margin-top: 10px; border-top: 1px solid #cbd5e1; padding-top: 5px; display: flex; justify-content: space-between;">
                <span>Biz Miles: {month_biz_miles:,.1f}</span>
                <span>Pers Miles: {month_pers_miles:,.1f}</span>
                <span>Total: {month_total_miles:,.1f}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.expander("✏️ Edit or delete an entry from this month"):
        entry_ids = month_df["id"].tolist()
        selected_entry_id = st.selectbox(
            "Select entry to edit or delete",
            options=entry_ids,
            format_func=lambda i: (
                f"#{i} — {month_df.loc[month_df['id'] == i, 'entry_date'].iloc[0]} | "
                f"{month_df.loc[month_df['id'] == i, 'entry_type'].iloc[0]} | "
                f"${month_df.loc[month_df['id'] == i, 'income'].iloc[0]:.2f}"
            ),
        )
        erow = month_df.loc[month_df["id"] == selected_entry_id].iloc[0]

        with st.form("edit_entry_form"):
            ec1, ec2, ec3 = st.columns(3)
            ed_date = ec1.date_input("Date", value=erow["entry_date"], max_value=date.today())
            ed_type = ec2.selectbox(
                "Type",
                ["Business", "Personal"],
                index=0 if erow["entry_type"] == "Business" else 1,
            )

            if ed_type == "Business":
                plat_idx = PLATFORMS.index(erow["platform"]) if erow["platform"] in PLATFORMS else 0
                ed_plat = ec3.selectbox("Platform", PLATFORMS, index=plat_idx)
            else:
                ed_plat = "N/A"
                ec3.write("*(Personal Drive)*")

            ec4, ec5, ec6 = st.columns(3)
            ed_inc = ec4.number_input("Income ($)", value=float(erow["income"]), min_value=0.0, step=0.01, disabled=(ed_type == "Personal"))
            ed_hrs = ec5.number_input("Hours Worked", value=float(erow["hours_worked"]), min_value=0.0, step=0.1, disabled=(ed_type == "Personal"))
            ed_notes = ec6.text_input("Notes", value=erow["notes"] or "")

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
                    update_entry(
                        int(selected_entry_id),
                        {
                            "entry_date": ed_date.isoformat(),
                            "entry_type": ed_type,
                            "platform": ed_plat,
                            "income": final_inc,
                            "hours_worked": final_hrs,
                            "odo_start": float(ed_start),
                            "odo_end": float(ed_end),
                            "notes": ed_notes,
                        },
                        sb=sb,
                    )
                    st.success(f"✅ Updated entry #{selected_entry_id}")
                    st.rerun()

            if del_entry_btn:
                delete_entry(int(selected_entry_id), sb=sb)
                st.success(f"🗑️ Deleted entry #{selected_entry_id}")
                st.rerun()

    st.divider()
    st.subheader("🖨️ Export / Print")
    ec1, ec2 = st.columns(2)

    with ec1:
        csv_buf = io.StringIO()
        month_df[
            ["entry_date", "entry_type", "week_start", "platform", "income", "hours_worked", "miles", "rate", "mileage_ded", "taxable_profit", "notes"]
        ].rename(
            columns={
                "entry_date": "Date",
                "entry_type": "Type",
                "week_start": "Week Starting",
                "platform": "Platform",
                "income": "Income",
                "hours_worked": "Hours",
                "miles": "Miles",
                "rate": "IRS Rate",
                "mileage_ded": "Mileage Shield",
                "taxable_profit": "Pre-Bill Net",
                "notes": "Notes",
            }
        ).sort_values("Date").to_csv(csv_buf, index=False)

        st.download_button(
            label="⬇️ Download this month as CSV",
            data=csv_buf.getvalue(),
            file_name=f"gig_{picked_year}_{picked_month:02d}.csv",
            mime="text/csv",
        )

    with ec2:
        if st.button("🖨️ Show printable report"):
            st.session_state["show_print"] = True

    if st.session_state.get("show_print"):
        st.markdown("---")
        st.markdown(f"### Monthly Income & Mileage Report — {picked_label}")
        st.markdown(
            f"**Gross income:** ${month_income:,.2f}  \n"
            f"**Mileage Shield:** ${month_mileage:,.2f}  \n"
            f"**Business Write-offs:** ${month_rec:,.2f}  \n"
            f"**Total Write-offs:** ${month_total_writeoffs:,.2f}  \n"
            f"**Net Schedule C Profit:** ${month_net_profit:,.2f}  \n"
            f"**Estimated Tax Set-Aside:** ${month_tax_est:,.2f}  \n"
            f"**Total Hours Worked:** {month_hours:,.1f} (${month_hourly:,.2f}/hr avg)  \n"
            f"**Miles Logged:** {month_biz_miles:,.1f} Biz / {month_pers_miles:,.1f} Pers / {month_total_miles:,.1f} Total"
        )
        st.caption("Press Ctrl+P (or Cmd+P on Mac) to print this report.")
