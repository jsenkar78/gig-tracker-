from config.irs_rules import (
    ACTC_EARNED_INCOME_FLOOR,
    ACTC_MAX_REFUNDABLE_PER_CHILD,
    ACTC_PHASE_IN_RATE,
    CHILD_TAX_CREDIT_UNDER_17,
    FED_BRACKETS_2026,
    OTHER_DEPENDENT_CREDIT,
    QBI_MIN_DEDUCTION,
    QBI_MIN_ELIGIBLE_PROFIT,
    QBI_PHASE_RANGE_JOINT,
    QBI_PHASE_RANGE_OTHER,
    QBI_RATE,
    QBI_THRESHOLD_JOINT,
    QBI_THRESHOLD_OTHER,
    SE_DEDUCTION_SHARE,
    SE_MIN_NET_PROFIT,
    SE_NET_EARNINGS_FACTOR,
    SE_TAX_RATE,
    STANDARD_DEDUCTIONS_2026,
)
from config.state_taxes import get_state_rule


def calc_progressive_fed_tax(taxable_income: float, filing_status: str) -> float:
    """Calculate progressive federal income tax from annual taxable income."""
    if taxable_income <= 0:
        return 0.0

    brackets = FED_BRACKETS_2026.get(filing_status, FED_BRACKETS_2026["Single"])
    tax = 0.0
    prev_upper = 0.0

    for upper_bound, rate in brackets:
        if upper_bound == float("inf"):
            tax += max(0.0, taxable_income - prev_upper) * rate
            break
        if taxable_income > upper_bound:
            tax += (upper_bound - prev_upper) * rate
            prev_upper = upper_bound
        else:
            tax += max(0.0, taxable_income - prev_upper) * rate
            break

    return max(0.0, tax)


def _calc_qbi_deduction(
    ann_qbi_eligible: float,
    ann_taxable_before_qbi: float,
    filing_status: str,
) -> float:
    """Calculate Section 199A / Form 8995 QBI deduction with 2026 rules."""
    if ann_qbi_eligible <= 0 or ann_taxable_before_qbi <= 0:
        return 0.0

    if ann_qbi_eligible >= QBI_MIN_ELIGIBLE_PROFIT:
        raw_qbi = max(QBI_MIN_DEDUCTION, ann_qbi_eligible * QBI_RATE)
    else:
        raw_qbi = ann_qbi_eligible * QBI_RATE

    is_joint = filing_status in ("Married Filing Jointly", "Qualifying Surviving Spouse")
    threshold = QBI_THRESHOLD_JOINT if is_joint else QBI_THRESHOLD_OTHER
    phase_range = QBI_PHASE_RANGE_JOINT if is_joint else QBI_PHASE_RANGE_OTHER

    if ann_taxable_before_qbi > threshold:
        excess = ann_taxable_before_qbi - threshold
        reduction_factor = min(1.0, excess / phase_range)
        raw_qbi = raw_qbi * (1.0 - reduction_factor)

    overall_cap = ann_taxable_before_qbi * QBI_RATE
    return max(0.0, min(raw_qbi, overall_cap))


def _calc_state_tax(
    ann_net_profit: float,
    state_code: str,
    filing_status: str,
    state_rate_override: float | None = None,
) -> float:
    """Calculate annualized state business/income tax using config/state_taxes.py."""
    if ann_net_profit <= 0:
        return 0.0

    rule = get_state_rule(state_code)

    if rule.mode == "no_income_tax":
        return 0.0

    if rule.mode == "oh_business_deduction":
        limit = (
            rule.business_deduction_mfs_limit
            if filing_status == "Married Filing Separately"
            else rule.business_deduction_limit
        )
        taxable_oh_biz = max(0.0, ann_net_profit - limit)
        effective_rate = rule.default_rate if state_rate_override is None else state_rate_override
        return taxable_oh_biz * max(0.0, effective_rate)

    rate = rule.default_rate if state_rate_override is None else state_rate_override
    return ann_net_profit * max(0.0, rate)


def calculate_tax_waterfall(
    period_net_profit: float,
    weeks_in_period: float = 1.0,
    state_code: str = "OH",
    state_rate_override: float | None = None,
    city_rate: float = 0.025,
    filing_status: str = "Single",
    children_under_17: int = 0,
    other_dependents: int = 0,
    other_household_income: float = 0.0,
) -> dict:
    """
    Compute Schedule SE, 50% SE deduction, Standard Deduction, QBI,
    Federal income tax, State tax, and City/Local tax for a period/week
    alongside its annualized projection.
    """
    safe_weeks = max(float(weeks_in_period), 0.1)
    scale = 52.0 / safe_weeks

    if period_net_profit <= 0:
        empty = {
            "net_profit": round(float(period_net_profit), 2),
            "se_base": 0.0,
            "se_tax": 0.0,
            "half_se_ded": 0.0,
            "agi": round(float(other_household_income), 2),
            "std_ded": 0.0,
            "qbi_ded": 0.0,
            "fed_taxable": 0.0,
            "fed_tax": 0.0,
            "state_tax": 0.0,
            "city_tax": 0.0,
            "total_tax": 0.0,
        }
        return {"total_tax": 0.0, "period": empty, "annual": empty}

    ann_net = float(period_net_profit) * scale
    ann_other_inc = float(other_household_income)

    # 1. Self-Employment Tax (Schedule SE: 92.35% * 15.3% if annual net >= $400)
    ann_se_base = ann_net * SE_NET_EARNINGS_FACTOR if ann_net >= SE_MIN_NET_PROFIT else 0.0
    ann_se_tax = ann_se_base * SE_TAX_RATE
    ann_half_se_ded = ann_se_tax * SE_DEDUCTION_SHARE

    # 2. AGI & Standard Deduction
    ann_agi = ann_other_inc + max(0.0, ann_net - ann_half_se_ded)
    std_ded = STANDARD_DEDUCTIONS_2026.get(filing_status, STANDARD_DEDUCTIONS_2026["Single"])
    taxable_before_qbi = max(0.0, ann_agi - std_ded)

    # 3. QBI Deduction (Form 8995)
    qbi_eligible = max(0.0, ann_net - ann_half_se_ded)
    qbi_ded = _calc_qbi_deduction(qbi_eligible, taxable_before_qbi, filing_status)

    # 4. Federal Income Tax & Dependent Credits
    fed_taxable_income = max(0.0, taxable_before_qbi - qbi_ded)
    fed_before_credits = calc_progressive_fed_tax(fed_taxable_income, filing_status)

    kids = max(0, int(children_under_17))
    other_deps = max(0, int(other_dependents))

    raw_ctc = kids * CHILD_TAX_CREDIT_UNDER_17
    other_credit = other_deps * OTHER_DEPENDENT_CREDIT
    nonrefundable_applied = min(fed_before_credits, raw_ctc + other_credit)
    fed_after_nonref = max(0.0, fed_before_credits - nonrefundable_applied)

    # Refundable Additional Child Tax Credit (ACTC)
    unused_ctc = max(0.0, raw_ctc - min(fed_before_credits, raw_ctc))
    earned_income_above_floor = max(0.0, (ann_net + ann_other_inc) - ACTC_EARNED_INCOME_FLOOR)
    actc_earned_cap = earned_income_above_floor * ACTC_PHASE_IN_RATE
    actc_per_child_cap = kids * ACTC_MAX_REFUNDABLE_PER_CHILD
    refundable_actc = min(unused_ctc, actc_earned_cap, actc_per_child_cap)

    ann_fed_tax = max(0.0, fed_after_nonref - refundable_actc)

    # 5. State & City / Local Tax
    ann_state_tax = _calc_state_tax(
        ann_net_profit=ann_net,
        state_code=state_code,
        filing_status=filing_status,
        state_rate_override=state_rate_override,
    )
    ann_city_tax = ann_net * max(0.0, float(city_rate))
    ann_total_tax = ann_se_tax + ann_fed_tax + ann_state_tax + ann_city_tax

    annual_dict = {
        "net_profit": round(ann_net, 2),
        "se_base": round(ann_se_base, 2),
        "se_tax": round(ann_se_tax, 2),
        "half_se_ded": round(ann_half_se_ded, 2),
        "agi": round(ann_agi, 2),
        "std_ded": round(std_ded, 2),
        "qbi_ded": round(qbi_ded, 2),
        "fed_taxable": round(fed_taxable_income, 2),
        "fed_tax": round(ann_fed_tax, 2),
        "state_tax": round(ann_state_tax, 2),
        "city_tax": round(ann_city_tax, 2),
        "total_tax": round(ann_total_tax, 2),
    }

    period_dict = {
        "net_profit": round(float(period_net_profit), 2),
        "se_base": round(ann_se_base / scale, 2),
        "se_tax": round(ann_se_tax / scale, 2),
        "half_se_ded": round(ann_half_se_ded / scale, 2),
        "agi": round(ann_agi / scale, 2),
        "std_ded": round(std_ded / scale, 2),
        "qbi_ded": round(qbi_ded / scale, 2),
        "fed_taxable": round(fed_taxable_income / scale, 2),
        "fed_tax": round(ann_fed_tax / scale, 2),
        "state_tax": round(ann_state_tax / scale, 2),
        "city_tax": round(ann_city_tax / scale, 2),
        "total_tax": round(ann_total_tax / scale, 2),
    }

    return {
        "total_tax": period_dict["total_tax"],
        "period": period_dict,
        "annual": annual_dict,
    }
  
