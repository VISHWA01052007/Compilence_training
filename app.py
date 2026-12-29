import os
import sys
from pathlib import Path

from dotenv import load_dotenv
import streamlit as st

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Load shared environment variables once for all modules
load_dotenv(ROOT / ".env", override=False)

st.set_page_config(
    page_title="Compliance Training Hub",
    page_icon="🛡️",
    layout="wide",
)

from hr_data_assistant.ui import render as render_hr_assistant  # noqa: E402

# Register each module folder's render() function here
MODULES: dict[str, callable] = {
    "HR Data Assistant": render_hr_assistant,
    # "Compliance Monitor": render_compliance_monitor,
    # "Offboarding Queue": render_offboarding,
}


def main() -> None:
    with st.sidebar:
        st.title("Compliance Hub")
        selected_module = st.radio("Modules", list(MODULES.keys()), key="hub_nav")

        st.divider()
        supabase_url = (os.getenv("SUPABASE_URL") or "").strip()
        groq_configured = bool((os.getenv("GROQ_API_KEY") or "").strip())
        st.caption(f"DB: {supabase_url or 'Not configured'}")
        st.caption(f"Groq API Key: {'Configured' if groq_configured else 'Missing'}")

    MODULES[selected_module]()


if __name__ == "__main__":
    main()
