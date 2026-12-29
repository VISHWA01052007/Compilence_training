import os
from dotenv import load_dotenv
from langchain_core.tools import tool
from supabase import Client, create_client

load_dotenv()


def _get_supabase() -> Client:
    url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_SECRET_KEY")
        or os.getenv("SUPABASE_ANON_KEY")
        or os.getenv("SUPABASE_PUBLISHABLE_KEY")
        or ""
    ).strip()

    if not url or not key:
        raise RuntimeError(
            "Missing SUPABASE_URL or Supabase API key in environment/.env."
        )
    if "/dashboard" in url or not url.endswith(".supabase.co"):
        raise ValueError(
            f"Invalid SUPABASE_URL '{url}'. Expected https://<project-ref>.supabase.co"
        )

    return create_client(url, key)


@tool
def get_people_count() -> int:
    """Return the total number of employees in the employees table."""
    supabase = _get_supabase()
    response = (
        supabase.table("employees")
        .select("employee_id", count="exact")
        .limit(1)
        .execute()
    )
    return int(response.count or 0)


@tool
def get_available_departments() -> list[str]:
    """Return a sorted list of unique departments available in the employees table."""
    supabase = _get_supabase()
    response = supabase.table("employees").select("department").execute()
    departments = {
        row["department"].strip()
        for row in (response.data or [])
        if isinstance(row.get("department"), str) and row["department"].strip()
    }
    return sorted(departments)


@tool
def get_available_courses() -> list[dict[str, str]]:
    """Return all available compliance courses (course_id and course_name) from the courses table."""
    supabase = _get_supabase()
    response = (
        supabase.table("courses")
        .select("course_id, course_name")
        .order("course_id")
        .execute()
    )
    return response.data or []


TOOLS = [
    get_people_count,
    get_available_departments,
    get_available_courses,
]
