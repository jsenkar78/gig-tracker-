from dataclasses import dataclass


@dataclass(frozen=True)
class StateTaxRule:
    code: str
    name: str
    mode: str  # "no_income_tax" | "oh_business_deduction" | "flat_rate" | "progressive_est"
    default_rate: float  # decimal, e.g. 0.025 = 2.5%
    business_deduction_limit: float = 0.0
    business_deduction_mfs_limit: float = 0.0
    note: str = ""


STATE_TAX_RULES: dict[str, StateTaxRule] = {
    "AL": StateTaxRule("AL", "Alabama", "progressive_est", 0.045, note="Estimated effective state rate; adjust if needed."),
    "AK": StateTaxRule("AK", "Alaska", "no_income_tax", 0.0, note="No personal state income tax."),
    "AZ": StateTaxRule("AZ", "Arizona", "flat_rate", 0.025, note="2.5% flat individual income tax."),
    "AR": StateTaxRule("AR", "Arkansas", "progressive_est", 0.035, note="Estimated effective state rate; adjust if needed."),
    "CA": StateTaxRule("CA", "California", "progressive_est", 0.060, note="Progressive state brackets; adjust to match income."),
    "CO": StateTaxRule("CO", "Colorado", "flat_rate", 0.044, note="Flat state income tax rate."),
    "CT": StateTaxRule("CT", "Connecticut", "progressive_est", 0.050, note="Estimated effective state rate; adjust if needed."),
    "DE": StateTaxRule("DE", "Delaware", "progressive_est", 0.050, note="Estimated effective state rate; adjust if needed."),
    "DC": StateTaxRule("DC", "District of Columbia", "progressive_est", 0.060, note="Estimated effective local/district rate."),
    "FL": StateTaxRule("FL", "Florida", "no_income_tax", 0.0, note="No personal state income tax."),
    "GA": StateTaxRule("GA", "Georgia", "flat_rate", 0.0519, note="Flat state income tax rate."),
    "HI": StateTaxRule("HI", "Hawaii", "progressive_est", 0.065, note="Estimated effective state rate; adjust if needed."),
    "ID": StateTaxRule("ID", "Idaho", "flat_rate", 0.05695, note="Flat state income tax rate."),
    "IL": StateTaxRule("IL", "Illinois", "flat_rate", 0.0495, note="Flat state income tax rate."),
    "IN": StateTaxRule("IN", "Indiana", "flat_rate", 0.030, note="Flat state rate; county tax can be added via City/Local %."),
    "IA": StateTaxRule("IA", "Iowa", "flat_rate", 0.038, note="Flat state income tax rate."),
    "KS": StateTaxRule("KS", "Kansas", "progressive_est", 0.050, note="Estimated effective state rate; adjust if needed."),
    "KY": StateTaxRule("KY", "Kentucky", "flat_rate", 0.040, note="Flat state income tax rate."),
    "LA": StateTaxRule("LA", "Louisiana", "flat_rate", 0.030, note="Flat state income tax rate."),
    "ME": StateTaxRule("ME", "Maine", "progressive_est", 0.058, note="Estimated effective state rate; adjust if needed."),
    "MD": StateTaxRule("MD", "Maryland", "progressive_est", 0.0475, note="State rate; county local tax can be added via City/Local %."),
    "MA": StateTaxRule("MA", "Massachusetts", "flat_rate", 0.050, note="Flat state income tax rate."),
    "MI": StateTaxRule("MI", "Michigan", "flat_rate", 0.0425, note="Flat state rate; city income tax can be added via City/Local %."),
    "MN": StateTaxRule("MN", "Minnesota", "progressive_est", 0.068, note="Estimated effective state rate; adjust if needed."),
    "MS": StateTaxRule("MS", "Mississippi", "flat_rate", 0.044, note="Flat state income tax rate (first $10k exempt)."),
    "MO": StateTaxRule("MO", "Missouri", "progressive_est", 0.045, note="Estimated effective state rate; adjust if needed."),
    "MT": StateTaxRule("MT", "Montana", "progressive_est", 0.050, note="Estimated effective state rate; adjust if needed."),
    "NE": StateTaxRule("NE", "Nebraska", "progressive_est", 0.045, note="Estimated effective state rate; adjust if needed."),
    "NV": StateTaxRule("NV", "Nevada", "no_income_tax", 0.0, note="No personal state income tax."),
    "NH": StateTaxRule("NH", "New Hampshire", "no_income_tax", 0.0, note="No state earned-income tax."),
    "NJ": StateTaxRule("NJ", "New Jersey", "progressive_est", 0.035, note="Estimated effective state rate; adjust if needed."),
    "NM": StateTaxRule("NM", "New Mexico", "progressive_est", 0.045, note="Estimated effective state rate; adjust if needed."),
    "NY": StateTaxRule("NY", "New York", "progressive_est", 0.055, note="State rate; NYC/Yonkers tax can be added via City/Local %."),
    "NC": StateTaxRule("NC", "North Carolina", "flat_rate", 0.0399, note="Flat state income tax rate."),
    "ND": StateTaxRule("ND", "North Dakota", "progressive_est", 0.0195, note="Low state brackets; adjust if needed."),
    "OH": StateTaxRule(
        "OH",
        "Ohio",
        "oh_business_deduction",
        0.0275,
        business_deduction_limit=250000.0,
        business_deduction_mfs_limit=125000.0,
        note="OH Business Income Deduction exempts up to $250k ($125k MFS) of net business income; City/Local % still applies.",
    ),
    "OK": StateTaxRule("OK", "Oklahoma", "progressive_est", 0.040, note="Estimated effective state rate; adjust if needed."),
    "OR": StateTaxRule("OR", "Oregon", "progressive_est", 0.075, note="High state brackets; adjust to match income."),
    "PA": StateTaxRule("PA", "Pennsylvania", "flat_rate", 0.0307, note="Flat 3.07% PA tax; local EIT can be added via City/Local %."),
    "RI": StateTaxRule("RI", "Rhode Island", "progressive_est", 0.045, note="Estimated effective state rate; adjust if needed."),
    "SC": StateTaxRule("SC", "South Carolina", "progressive_est", 0.050, note="Estimated effective state rate; adjust if needed."),
    "SD": StateTaxRule("SD", "South Dakota", "no_income_tax", 0.0, note="No personal state income tax."),
    "TN": StateTaxRule("TN", "Tennessee", "no_income_tax", 0.0, note="No personal state income tax."),
    "TX": StateTaxRule("TX", "Texas", "no_income_tax", 0.0, note="No personal state income tax."),
    "UT": StateTaxRule("UT", "Utah", "flat_rate", 0.0455, note="Flat state income tax rate."),
    "VT": StateTaxRule("VT", "Vermont", "progressive_est", 0.050, note="Estimated effective state rate; adjust if needed."),
    "VA": StateTaxRule("VA", "Virginia", "progressive_est", 0.050, note="Estimated effective state rate; adjust if needed."),
    "WA": StateTaxRule("WA", "Washington", "no_income_tax", 0.0, note="No personal state income tax."),
    "WV": StateTaxRule("WV", "West Virginia", "progressive_est", 0.035, note="Estimated effective state rate; adjust if needed."),
    "WI": StateTaxRule("WI", "Wisconsin", "progressive_est", 0.045, note="Estimated effective state rate; adjust if needed."),
    "WY": StateTaxRule("WY", "Wyoming", "no_income_tax", 0.0, note="No personal state income tax."),
}


def get_state_rule(state_code: str) -> StateTaxRule:
    return STATE_TAX_RULES.get(state_code.upper(), STATE_TAX_RULES["OH"])
  
