from datetime import date, timedelta
import pandas as pd
import streamlit as st
from supabase import Client, create_client

from config.irs_rules import get_mileage_rate

DEFAULT_TAX_PROFILE: dict = {
    "id": 1,
    "state_code": "OH",
    "state_rate_override": None,
    "city_rate": 0.025,
    "filing_status": "Married Filing Jointly",
    "children_under_17": 0,
    "other_dependents": 0,
    "other_household_income": 0.0,
}


@st.cache_resource
def get_supabase_client() -> Client:
    """Create and cache the Supabase client from Streamlit secrets."""
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])


def _week_start_monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def load_entries(sb: Client | None = None) -> pd.DataFrame:
    client = sb or get_supabase_client()
    res = client.table("entries").select("*").order("entry_date").order("id").execute()
    df = pd.DataFrame(res.data)
    if df.empty:
        return df

    df["entry_date"] = pd.to_datetime(df["entry_date"]).dt.date
    if "entry_type" not in df.columns:
        df["entry_type"] = "Business"
    else:
        df["entry_type"] = df["entry_type"].fillna("Business")

    if "hours_worked" not in df.columns:
        df["hours_worked"] = 0.0
    else:
        df["hours_worked"] = pd.to_numeric(df["hours_worked"], errors="coerce").fillna(0.0)

    df["income"] = pd.to_numeric(df["income"], errors="coerce").fillna(0.0)
    df["odo_start"] = pd.to_numeric(df["odo_start"], errors="coerce").fillna(0.0)
    df["odo_end"] = pd.to_numeric(df["odo_end"], errors="coerce").fillna(0.0)
    df["miles"] = (df["odo_end"] - df["odo_start"]).clip(lower=0.0)

    is_biz = df["entry_type"] == "Business"
    df["rate"] = df["entry_date"].apply(get_mileage_rate).where(is_biz, 0.0)
    df["mileage_ded"] = (df["miles"] * df["rate"]).round(2)
    df["taxable_profit"] = (df["income"] - df["mileage_ded"]).round(2)
    df["week_start"] = df["entry_date"].apply(_week_start_monday)
    return df


def insert_entry(payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("entries").insert(payload).execute()


def update_entry(entry_id: int, payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("entries").update(payload).eq("id", entry_id).execute()


def delete_entry(entry_id: int, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("entries").delete().eq("id", entry_id).execute()


def load_writeoffs(sb: Client | None = None) -> pd.DataFrame:
    client = sb or get_supabase_client()
    res = client.table("writeoffs").select("*").order("id").execute()
    df = pd.DataFrame(res.data)
    if not df.empty:
        df["amount"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0)
        if "writeoff_date" in df.columns:
            df["writeoff_date"] = pd.to_datetime(df["writeoff_date"], errors="coerce").dt.date
        else:
            df["writeoff_date"] = date.today()
    return df


def insert_writeoff(payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("writeoffs").insert(payload).execute()


def update_writeoff(writeoff_id: int, payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("writeoffs").update(payload).eq("id", writeoff_id).execute()


def delete_writeoff(writeoff_id: int, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("writeoffs").delete().eq("id", writeoff_id).execute()


def load_expense_categories(sb: Client | None = None) -> pd.DataFrame:
    client = sb or get_supabase_client()
    try:
        res = (
            client.table("expense_categories")
            .select("*")
            .order("category_name")
            .order("subcategory_name")
            .execute()
        )
        return pd.DataFrame(res.data)
    except Exception:
        return pd.DataFrame()


def get_or_create_category(
    category_name: str,
    subcategory_name: str,
    sb: Client | None = None,
) -> int:
    """Look up an existing (category_name, subcategory_name) pair or create and save it."""
    client = sb or get_supabase_client()
    cat_clean = category_name.strip()
    sub_clean = subcategory_name.strip() or "General"

    existing = (
        client.table("expense_categories")
        .select("id, active")
        .ilike("category_name", cat_clean)
        .ilike("subcategory_name", sub_clean)
        .limit(1)
        .execute()
    )
    if existing.data:
        row = existing.data[0]
        if not row.get("active", True):
            client.table("expense_categories").update({"active": True}).eq("id", row["id"]).execute()
        return int(row["id"])

    inserted = (
        client.table("expense_categories")
        .insert(
            {
                "category_name": cat_clean,
                "subcategory_name": sub_clean,
                "active": True,
            }
        )
        .execute()
    )
    return int(inserted.data[0]["id"])


def delete_expense_category(category_id: int, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("expense_categories").delete().eq("id", category_id).execute()


def load_personal_expenses(sb: Client | None = None) -> pd.DataFrame:
    client = sb or get_supabase_client()
    try:
        res = (
            client.table("personal_expenses")
            .select("*, expense_categories(category_name, subcategory_name)")
            .order("expense_date", desc=True)
            .order("id", desc=True)
            .execute()
        )
        df = pd.DataFrame(res.data)
        if df.empty:
            return df

        df["expense_date"] = pd.to_datetime(df["expense_date"]).dt.date
        df["amount"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0)
        df["week_start"] = df["expense_date"].apply(_week_start_monday)
        df["category_name"] = df["expense_categories"].apply(
            lambda x: x.get("category_name", "Uncategorized") if isinstance(x, dict) else "Uncategorized"
        )
        df["subcategory_name"] = df["expense_categories"].apply(
            lambda x: x.get("subcategory_name", "General") if isinstance(x, dict) else "General"
        )
        return df
    except Exception:
        return pd.DataFrame()


def insert_personal_expense(payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("personal_expenses").insert(payload).execute()


def update_personal_expense(expense_id: int, payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("personal_expenses").update(payload).eq("id", expense_id).execute()


def delete_personal_expense(expense_id: int, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("personal_expenses").delete().eq("id", expense_id).execute()


def load_account_inflows(sb: Client | None = None) -> pd.DataFrame:
    client = sb or get_supabase_client()
    try:
        res = (
            client.table("account_inflows")
            .select("*")
            .order("inflow_date", desc=True)
            .order("id", desc=True)
            .execute()
        )
        df = pd.DataFrame(res.data)
        if not df.empty:
            df["inflow_date"] = pd.to_datetime(df["inflow_date"]).dt.date
            df["amount"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0)
        return df
    except Exception:
        return pd.DataFrame()


def insert_account_inflow(payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("account_inflows").insert(payload).execute()


def update_account_inflow(inflow_id: int, payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("account_inflows").update(payload).eq("id", inflow_id).execute()


def delete_account_inflow(inflow_id: int, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("account_inflows").delete().eq("id", inflow_id).execute()


def load_reserve_ledger(sb: Client | None = None) -> pd.DataFrame:
    client = sb or get_supabase_client()
    try:
        res = (
            client.table("reserve_ledger")
            .select("*")
            .order("entry_date", desc=True)
            .order("id", desc=True)
            .execute()
        )
        df = pd.DataFrame(res.data)
        if not df.empty:
            df["entry_date"] = pd.to_datetime(df["entry_date"]).dt.date
            df["amount"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0)
        return df
    except Exception:
        return pd.DataFrame()


def insert_reserve_entry(payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("reserve_ledger").insert(payload).execute()


def update_reserve_entry(entry_id: int, payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("reserve_ledger").update(payload).eq("id", entry_id).execute()


def delete_reserve_entry(entry_id: int, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("reserve_ledger").delete().eq("id", entry_id).execute()


def load_budget_bills(sb: Client | None = None) -> pd.DataFrame:
    client = sb or get_supabase_client()
    try:
        res = client.table("budget_bills").select("*").order("id").execute()
        df = pd.DataFrame(res.data)
        if not df.empty:
            df["amount"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0)
            if "subcategory_name" not in df.columns:
                df["subcategory_name"] = ""
            if "due_day" not in df.columns:
                df["due_day"] = 1
            else:
                df["due_day"] = pd.to_numeric(df["due_day"], errors="coerce").fillna(1).astype(int)
            if "effective_start" in df.columns:
                df["effective_start"] = pd.to_datetime(df["effective_start"], errors="coerce").dt.date
            else:
                df["effective_start"] = date(2026, 1, 1)
            if "effective_end" in df.columns:
                df["effective_end"] = pd.to_datetime(df["effective_end"], errors="coerce").dt.date
            else:
                df["effective_end"] = None
        return df
    except Exception:
        return pd.DataFrame()


def insert_budget_bill(payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("budget_bills").insert(payload).execute()


def update_budget_bill(bill_id: int, payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("budget_bills").update(payload).eq("id", bill_id).execute()


def delete_budget_bill(bill_id: int, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    client.table("budget_bills").delete().eq("id", bill_id).execute()


def load_tax_profile(sb: Client | None = None) -> dict:
    client = sb or get_supabase_client()
    profile = dict(DEFAULT_TAX_PROFILE)
    try:
        res = client.table("user_tax_profiles").select("*").eq("id", 1).limit(1).execute()
        if res.data:
            row = res.data[0]
            profile.update({k: v for k, v in row.items() if v is not None or k == "state_rate_override"})
    except Exception:
        pass
    return profile


def save_tax_profile(payload: dict, sb: Client | None = None) -> None:
    client = sb or get_supabase_client()
    row = dict(DEFAULT_TAX_PROFILE)
    row.update(payload)
    row["id"] = 1
    client.table("user_tax_profiles").upsert(row).execute()
