from datetime import date, timedelta
from typing import Any
import numpy as np
import pandas as pd
import streamlit as st
from supabase import Client, ClientOptions, create_client

from config.irs_rules import get_mileage_rate


DEFAULT_TAX_PROFILE: dict[str, Any] = {
    "id": 1,
    "state_code": "OH",
    "state_rate_override": None,
    "city_rate": 0.025,
    "filing_status": "Married Filing Jointly",
    "children_under_17": 0,
    "other_dependents": 0,
    "other_household_income": 0.0,
}


def monday_of_week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def get_supabase_client() -> Client:
    """Create a Supabase client using Streamlit secrets."""
    return create_client(
        st.secrets["SUPABASE_URL"],
        st.secrets["SUPABASE_KEY"],
        options=ClientOptions(
            schema="public",
            auto_refresh_token=False,
            persist_session=False,
        ),
    )


def load_entries(sb: Client | None = None) -> pd.DataFrame:
    """Safely load and normalize existing gig tracker entries."""
    client = sb or get_supabase_client()
    res = client.table("entries").select("*").order("entry_date").order("id").execute()
    df = pd.DataFrame(res.data or [])
    if df.empty:
        return pd.DataFrame(
            columns=[
                "id",
                "entry_date",
                "entry_type",
                "platform",
                "income",
                "odo_start",
                "odo_end",
                "miles",
                "hours_worked",
                "notes",
                "week_start",
                "rate",
                "mileage_ded",
                "taxable_profit",
            ]
        )

    df["entry_date"] = pd.to_datetime(df["entry_date"]).dt.date

    if "odo_start" not in df.columns:
        df["odo_start"] = 0.0
    if "odo_end" not in df.columns:
        df["odo_end"] = df["odo_start"]
    df["odo_start"] = pd.to_numeric(df["odo_start"], errors="coerce").fillna(0.0)
    df["odo_end"] = pd.to_numeric(df["odo_end"], errors="coerce").fillna(0.0)

    if "miles" not in df.columns:
        df["miles"] = df["odo_end"] - df["odo_start"]
    else:
        computed_miles = df["odo_end"] - df["odo_start"]
        df["miles"] = pd.to_numeric(df["miles"], errors="coerce").fillna(computed_miles)

    if "income" not in df.columns:
        df["income"] = 0.0
    df["income"] = pd.to_numeric(df["income"], errors="coerce").fillna(0.0)

    if "entry_type" not in df.columns:
        df["entry_type"] = "Business"
    df["entry_type"] = df["entry_type"].fillna("Business").astype(str)

    if "platform" not in df.columns:
        df["platform"] = "Other"
    df["platform"] = df["platform"].fillna("Other").astype(str)

    if "hours_worked" not in df.columns:
        df["hours_worked"] = 0.0
    df["hours_worked"] = pd.to_numeric(df["hours_worked"], errors="coerce").fillna(0.0)

    if "notes" not in df.columns:
        df["notes"] = ""
    df["notes"] = df["notes"].fillna("").astype(str)

    df["week_start"] = df["entry_date"].apply(monday_of_week)
    df["rate"] = df["entry_date"].apply(get_mileage_rate)

    is_business = df["entry_type"] == "Business"
    df["mileage_ded"] = np.where(is_business, df["miles"] * df["rate"], 0.0)
    df["taxable_profit"] = np.where(is_business, df["income"] - df["mileage_ded"], 0.0)

    return df


def insert_entry(payload: dict[str, Any], sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("entries").insert(payload).execute()


def update_entry(entry_id: int, payload: dict[str, Any], sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("entries").update(payload).eq("id", int(entry_id)).execute()


def delete_entry(entry_id: int, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("entries").delete().eq("id", int(entry_id)).execute()


def load_writeoffs(sb: Client | None = None) -> pd.DataFrame:
    """Load recurring business write-offs from existing writeoffs table."""
    client = sb or get_supabase_client()
    res = client.table("writeoffs").select("*").order("id").execute()
    df = pd.DataFrame(res.data or [])
    if df.empty:
        return pd.DataFrame(columns=["id", "name", "amount", "frequency", "active"])

    df["amount"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0)
    df["frequency"] = df["frequency"].fillna("monthly").astype(str)
    if "active" not in df.columns:
        df["active"] = True
    df["active"] = df["active"].fillna(True).astype(bool)
    return df


def insert_writeoff(payload: dict[str, Any], sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("writeoffs").insert(payload).execute()


def update_writeoff(writeoff_id: int, payload: dict[str, Any], sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("writeoffs").update(payload).eq("id", int(writeoff_id)).execute()


def delete_writeoff(writeoff_id: int, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("writeoffs").delete().eq("id", int(writeoff_id)).execute()


def load_tax_profile(sb: Client | None = None) -> dict[str, Any]:
    """Load user_tax_profiles row if present; safely fall back to defaults."""
    client = sb or get_supabase_client()
    try:
        res = client.table("user_tax_profiles").select("*").order("id").limit(1).execute()
        if res.data:
            merged = dict(DEFAULT_TAX_PROFILE)
            merged.update({k: v for k, v in res.data[0].items() if v is not None})
            return merged
    except Exception:
        pass
    return dict(DEFAULT_TAX_PROFILE)


def save_tax_profile(profile: dict[str, Any], sb: Client | None = None) -> None:
    """Upsert user_tax_profiles row #1."""
    client = sb or get_supabase_client()
    payload = {
        "id": int(profile.get("id", 1)),
        "state_code": str(profile.get("state_code", "OH")).upper(),
        "state_rate_override": profile.get("state_rate_override"),
        "city_rate": float(profile.get("city_rate", 0.025)),
        "filing_status": str(profile.get("filing_status", "Married Filing Jointly")),
        "children_under_17": int(profile.get("children_under_17", 0)),
        "other_dependents": int(profile.get("other_dependents", 0)),
        "other_household_income": float(profile.get("other_household_income", 0.0)),
    }
    client.table("user_tax_profiles").upsert(payload, on_conflict="id").execute()


def load_budget_bills(sb: Client | None = None) -> pd.DataFrame:
    """Load personal weekly/period budget bills if table exists; safely fall back to empty DataFrame."""
    client = sb or get_supabase_client()
    try:
        res = client.table("budget_bills").select("*").order("id").execute()
        df = pd.DataFrame(res.data or [])
        if df.empty:
            return pd.DataFrame(
                columns=["id", "name", "category", "amount", "schedule_type", "week_of_period", "active"]
            )
        df["amount"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0)
        df["schedule_type"] = df["schedule_type"].fillna("weekly").astype(str)
        df["week_of_period"] = pd.to_numeric(df.get("week_of_period", 1), errors="coerce").fillna(1).astype(int)
        df["active"] = df.get("active", True)
        df["active"] = pd.Series(df["active"]).fillna(True).astype(bool)
        return df
    except Exception:
        return pd.DataFrame(
            columns=["id", "name", "category", "amount", "schedule_type", "week_of_period", "active"]
        )


def insert_budget_bill(payload: dict[str, Any], sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("budget_bills").insert(payload).execute()


def update_budget_bill(bill_id: int, payload: dict[str, Any], sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("budget_bills").update(payload).eq("id", int(bill_id)).execute()


def delete_budget_bill(bill_id: int, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("budget_bills").delete().eq("id", int(bill_id)).execute()
  
