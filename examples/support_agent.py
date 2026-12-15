"""Example LangGraph-style Python workflow parsed statically via Python AST."""

from typing import TypedDict


class SupportState(TypedDict):
    ticket: str
    intent: str
    draft_reply: str


INITIAL_STATE = ["ticket"]


def classify(state: SupportState) -> dict:
    _ = state["ticket"]
    return {"intent": "billing"}


def draft(state: SupportState) -> dict:
    _ = state["intent"]
    return {"draft_reply": "Draft response"}


def send_reply(state: SupportState) -> dict:
    _ = state["draft_reply"]
    return {}


def build_graph():
    graph = StateGraph(SupportState, name="support_agent")  # noqa: F821
    graph.add_node("classify", classify, kind="llm", timeout_seconds=10)
    graph.add_node("draft", draft, kind="llm", max_iterations=2)
    graph.add_node("send_reply", send_reply)
    graph.add_node("human_handoff", kind="fallback", terminal=True)

    graph.set_entry_point("classify")
    graph.add_edge("classify", "draft")
    graph.add_edge("classify", "human_handoff", kind="fallback")
    graph.add_conditional_edges(
        "draft",
        check_quality,  # noqa: F821
        {
            "retry": "draft",
            "send": "send_reply",
            "error": "human_handoff",
        },
    )
    graph.add_edge("send_reply", END)  # noqa: F821
    return graph
