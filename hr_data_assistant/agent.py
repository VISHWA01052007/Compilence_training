import os
import sys
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_groq import ChatGroq

# Ensure project root is importable when run directly
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv(ROOT / ".env", override=False)

from hr_data_assistant.tools import TOOLS  # noqa: E402

SYSTEM_PROMPT = """You are a helpful Compliance Training Assistant.
Use the provided tools to answer questions about employee counts,
available departments, and available compliance courses.
Never guess database numbers—always call the relevant tool first.
If a question is outside the available tools, state clearly what you can check."""


@lru_cache(maxsize=4)
def get_llm_with_tools(model_name: str | None = None):
    """Build and cache a Groq LLM bound with HR tools."""
    api_key = (os.getenv("GROQ_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("Missing GROQ_API_KEY in environment or .env.")

    selected_model = (
        model_name or os.getenv("GROQ_MODEL") or "llama-3.3-70b-versatile"
    ).strip()

    llm = ChatGroq(model=selected_model, api_key=api_key, temperature=0)
    return llm.bind_tools(TOOLS)


def run_agent_turn(
    messages: list,
    model_name: str | None = None,
    max_rounds: int = 6,
) -> tuple[str, list[dict]]:
    """
    Run one conversational turn with tool calling.

    Mutates `messages` in place by appending AI and Tool messages.
    Returns (final_answer_text, tool_logs).
    """
    llm_with_tools = get_llm_with_tools(model_name)
    tool_map = {t.name: t for t in TOOLS}
    tool_logs: list[dict] = []

    for _ in range(max_rounds):
        ai_msg = llm_with_tools.invoke(messages)
        messages.append(ai_msg)

        tool_calls = getattr(ai_msg, "tool_calls", None) or []
        if not tool_calls:
            break

        for call in tool_calls:
            name = call["name"]
            args = call.get("args") or {}
            call_id = call["id"]

            selected_tool = tool_map.get(name)
            if selected_tool is None:
                result = f"Error: unknown tool '{name}'"
            else:
                try:
                    result = selected_tool.invoke(args)
                except Exception as exc:
                    result = f"Error running {name}: {exc}"

            tool_logs.append({"tool": name, "args": args, "result": result})
            messages.append(ToolMessage(content=str(result), tool_call_id=call_id))

    last_ai = next(
        (m for m in reversed(messages) if isinstance(m, AIMessage)),
        None,
    )
    answer = (last_ai.content if last_ai else "") or "No response generated."
    return answer, tool_logs


def run_cli() -> None:
    """Optional standalone CLI chat loop."""
    messages = [SystemMessage(content=SYSTEM_PROMPT)]
    print("HR Data Assistant CLI ready. Type 'exit' or 'quit' to stop.\n")

    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break

        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit"}:
            print("Goodbye.")
            break

        messages.append(HumanMessage(content=user_input))
        answer, tool_logs = run_agent_turn(messages)

        if tool_logs:
            called = ", ".join(log["tool"] for log in tool_logs)
            print(f"[tools: {called}]")
        print(f"Agent: {answer}\n")


if __name__ == "__main__":
    try:
        run_cli()
    except Exception as exc:
        print(f"[FAIL] {type(exc).__name__}: {exc}")
        sys.exit(1)
