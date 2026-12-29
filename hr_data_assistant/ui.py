import os

import streamlit as st
from langchain_core.messages import HumanMessage, SystemMessage

from hr_data_assistant.agent import SYSTEM_PROMPT, run_agent_turn


def render() -> None:
    st.header("HR Data Assistant")
    st.caption("Ask about employee counts, departments, and compliance courses.")

    default_model = (os.getenv("GROQ_MODEL") or "llama-3.3-70b-versatile").strip()

    # Module-level controls
    col1, col2, col3 = st.columns([3, 2, 1])
    with col1:
        model_name = st.text_input("Groq Model", value=default_model, key="hr_model")
    with col2:
        show_tools = st.checkbox("Show tool calls", value=True, key="hr_show_tools")
    with col3:
        st.write("")
        if st.button("Clear chat", key="hr_clear", use_container_width=True):
            st.session_state.pop("hr_lc_messages", None)
            st.session_state.pop("hr_ui_history", None)
            st.rerun()

    # Quick prompts
    qp_cols = st.columns(3)
    quick_prompts = [
        "How many employees do we have?",
        "Which departments are available?",
        "List all compliance courses.",
    ]
    for col, qp in zip(qp_cols, quick_prompts):
        if col.button(qp, key=f"hr_qp_{qp}", use_container_width=True):
            st.session_state["hr_queued_prompt"] = qp

    # Namespaced session state
    if "hr_lc_messages" not in st.session_state:
        st.session_state.hr_lc_messages = [SystemMessage(content=SYSTEM_PROMPT)]
    if "hr_ui_history" not in st.session_state:
        st.session_state.hr_ui_history = []

    # Render conversation history
    for entry in st.session_state.hr_ui_history:
        with st.chat_message(entry["role"]):
            st.markdown(entry["content"])
            if show_tools and entry.get("tool_logs"):
                with st.expander("Tool calls", expanded=False):
                    st.json(entry["tool_logs"])

    prompt = st.chat_input(
        "Ask about employees, departments, or courses...",
        key="hr_chat_input",
    )
    if "hr_queued_prompt" in st.session_state:
        prompt = st.session_state.pop("hr_queued_prompt")

    if not prompt:
        return

    # User turn
    st.session_state.hr_lc_messages.append(HumanMessage(content=prompt))
    st.session_state.hr_ui_history.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    # Assistant turn (delegated to agent.py)
    with st.chat_message("assistant"):
        try:
            with st.spinner("Checking database & generating answer..."):
                answer, tool_logs = run_agent_turn(
                    messages=st.session_state.hr_lc_messages,
                    model_name=model_name.strip(),
                )
            st.markdown(answer)

            if show_tools and tool_logs:
                with st.expander("Tool calls", expanded=False):
                    st.json(tool_logs)

            st.session_state.hr_ui_history.append(
                {"role": "assistant", "content": answer, "tool_logs": tool_logs}
            )
        except Exception as exc:
            err_text = f"**Error:** `{type(exc).__name__}: {exc}`"
            st.error(err_text)
            st.session_state.hr_ui_history.append(
                {"role": "assistant", "content": err_text}
            )
