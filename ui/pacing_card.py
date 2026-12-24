from datetime import date
import streamlit as st

from core.pacing import (
    build_shift_scenarios,
    build_weekly_rolling_plan,
    compute_rolling_baseline,
)


def render_pacing_panel(
    period_budget: float,
    period_earned: float,
    period_start: date,
    period_end: date,
    week_ranges: list[tuple[date, date]],
    weekly_earned_map: dict[int, float],
    shifts_df=None,
) -> None:
    remaining = max(0.0, float(period_budget) - float(period_earned))
    today = date.today()
    days_left = max(0, (period_end - max(today, period_start)).days + 1)

    baseline = compute_rolling_baseline(shifts_df, today=today)
    if not baseline["has_data"]:
        st.caption("Showing default 5 days/wk, 6.5 hrs/shift until 1+ week of shifts are logged.")

    st.markdown("### 🏁 Period Pacing & Rolling Shift Targets")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Period Earned", f"${period_earned:,.2f}")
    m2.metric("Left to Earn", f"${remaining:,.2f}")
    m3.metric("Days Left in Period", f"{days_left}")
    m4.metric(
        "Rolling Pace (28d)",
        f"{baseline['days_per_week']:.1f} d/wk • {baseline['hours_per_shift']:.1f} h/sh",
    )

    mode = st.radio(
        "Plan my remaining shifts assuming:",
        ["5 days/wk", "6 days/wk", "7 days/wk", "Rolling Avg"],
        index=0,
        horizontal=True,
        key="pacing_mode_radio",
    )
    dpw_map = {
        "5 days/wk": 5.0,
        "6 days/wk": 6.0,
        "7 days/wk": 7.0,
        "Rolling Avg": float(baseline["days_per_week"]),
    }

    scen_df = build_shift_scenarios(
        remaining_to_earn=remaining,
        period_start=period_start,
        period_end=period_end,
        baseline=baseline,
        today=today,
    )
    wk_df = build_weekly_rolling_plan(
        week_ranges=week_ranges,
        weekly_earned_map=weekly_earned_map,
        period_budget=period_budget,
        days_per_week=dpw_map[mode],
        today=today,
    )

    st.markdown("**Compare Work-Week Schedules**")
    st.dataframe(scen_df, width="stretch", hide_index=True)

    with st.expander("📅 Rolling Week-by-Week Targets (Auto-Adjusts After Each Week)", expanded=True):
        if wk_df.empty:
            st.info("No week ranges available for this period yet.")
        else:
            st.dataframe(wk_df, width="stretch", hide_index=True)
