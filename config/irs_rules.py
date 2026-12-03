from datetime import date

PLATFORMS = ["DoorDash", "Uber", "Other"]

FILING_STATUSES = [
    "Single",
    "Married Filing Jointly",
    "Married Filing Separately",
    "Head of Household",
    "Qualifying Surviving Spouse",
]

# IRS business standard mileage rates by effective date
MILEAGE_RATE_SCHEDULE = [
    (date(2026, 7, 1), 0.76),   # Jul 1 – Dec 31, 2026
    (date(2026, 1, 1), 0.725),  # Jan 1 – Jun 30, 2026
    (date(2025, 1, 1), 0.70),   # 2025
    (date(2024, 1, 1), 0.67),   # 2024 and earlier fallback
]

# Self-Employment (Schedule SE) constants
SE_NET_EARNINGS_FACTOR = 0.9235
SE_TAX_RATE = 0.153
SE_MIN_NET_PROFIT = 400.0
SE_DEDUCTION_SHARE = 0.50

# 2026 Federal Standard Deductions
STANDARD_DEDUCTIONS_2026 = {
    "Single": 16100.0,
    "Married Filing Jointly": 32200.0,
    "Married Filing Separately": 16100.0,
    "Head of Household": 24150.0,
    "Qualifying Surviving Spouse": 32200.0,
}

# 2026 QBI (Section 199A / Form 8995) rules
QBI_RATE = 0.20
QBI_MIN_ELIGIBLE_PROFIT = 1000.0
QBI_MIN_DEDUCTION = 400.0
QBI_THRESHOLD_JOINT = 403500.0
QBI_THRESHOLD_OTHER = 201750.0
QBI_PHASE_RANGE_JOINT = 150000.0
QBI_PHASE_RANGE_OTHER = 75000.0

# 2026 Dependent Credits
CHILD_TAX_CREDIT_UNDER_17 = 2200.0
ACTC_MAX_REFUNDABLE_PER_CHILD = 1700.0
ACTC_EARNED_INCOME_FLOOR = 2500.0
ACTC_PHASE_IN_RATE = 0.15
OTHER_DEPENDENT_CREDIT = 500.0

# 2026 Federal Ordinary Tax Brackets: list of (upper_bound, rate)
FED_BRACKETS_2026 = {
    "Single": [
        (12400.0, 0.10),
        (50400.0, 0.12),
        (105700.0, 0.22),
        (201775.0, 0.24),
        (256225.0, 0.32),
        (640600.0, 0.35),
        (float("inf"), 0.37),
    ],
    "Married Filing Jointly": [
        (24800.0, 0.10),
        (100800.0, 0.12),
        (211400.0, 0.22),
        (403550.0, 0.24),
        (512450.0, 0.32),
        (768700.0, 0.35),
        (float("inf"), 0.37),
    ],
    "Married Filing Separately": [
        (12400.0, 0.10),
        (50400.0, 0.12),
        (105700.0, 0.22),
        (201775.0, 0.24),
        (256225.0, 0.32),
        (384350.0, 0.35),
        (float("inf"), 0.37),
    ],
    "Head of Household": [
        (17700.0, 0.10),
        (67450.0, 0.12),
        (105700.0, 0.22),
        (201775.0, 0.24),
        (256200.0, 0.32),
        (640600.0, 0.35),
        (float("inf"), 0.37),
    ],
    "Qualifying Surviving Spouse": [
        (24800.0, 0.10),
        (100800.0, 0.12),
        (211400.0, 0.22),
        (403550.0, 0.24),
        (512450.0, 0.32),
        (768700.0, 0.35),
        (float("inf"), 0.37),
    ],
}


def get_mileage_rate(d: date) -> float:
    for effective_start, rate in MILEAGE_RATE_SCHEDULE:
        if d >= effective_start:
            return rate
    return 0.67
  
