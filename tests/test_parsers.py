"""Tests for JSON, TOML (including 3.10 fallback), and Python AST parsers."""

from __future__ import annotations

import textwrap

import pytest

from llm_graph_check import EdgeKind, NodeKind, ParseError, load_graph_text, toml_compat


def test_parse_json_valid_workflow() -> None:
    raw = """
    {
      "name": "rag_pipeline",
      "entry": "ingest",
      "initial_state": ["user_query"],
      "state_schema": {
        "user_query": {"type": "str", "required": true},
        "context": "list[str]",
        "answer": "str"
      },
      "nodes": [
        {"id": "ingest", "kind": "standard", "reads": ["user_query"], "writes": ["context"]},
        {
          "id": "generate",
          "kind": "llm",
          "reads": ["user_query", "context"],
          "writes": ["answer"],
          "timeout_seconds": 15
        },
        {"id": "fallback", "kind": "fallback", "writes": ["answer"], "terminal": true},
        {"id": "done", "kind": "terminal", "reads": ["answer"]}
      ],
      "edges": [
        {"source": "ingest", "target": "generate"},
        {"source": "generate", "target": "done"},
        {"source": "generate", "target": "fallback", "kind": "fallback"}
      ]
    }
    """
    graph = load_graph_text(raw, fmt="json")
    assert graph.name == "rag_pipeline"
    assert graph.entry == "ingest"
    assert set(graph.nodes) == {"ingest", "generate", "fallback", "done"}
    assert graph.nodes["generate"].kind == NodeKind.LLM
    assert graph.nodes["generate"].timeout_seconds == 15.0
    assert graph.nodes["done"].is_terminal is True
    assert graph.state_schema["user_query"].required is True


def test_parse_toml_and_fallback_parity() -> None:
    toml_spec = textwrap.dedent(
        """
        # Support-ticket routing workflow
        [workflow]
        name = "ticket_triage"
        entry = "classify"
        initial_state = ["ticket_text"]

        [state_schema]
        ticket_text = "str"
        category = "str"
        reply = { type = "str", default = "" }

        [[nodes]]
        id = "classify"
        kind = "llm"
        reads = ["ticket_text"]
        writes = ["category"]

        [[nodes]]
        id = "respond"
        kind = "terminal"
        reads = [
            "category",
            "reply",
        ]

        [[nodes]]
        id = "escalate"
        kind = "fallback"
        terminal = true

        [[edges]]
        from = "classify"
        to = "respond"

        [[edges]]
        from = "classify"
        to = "escalate"
        kind = "error"
        """
    )
    graph = load_graph_text(toml_spec, fmt="toml")
    assert graph.name == "ticket_triage"
    assert graph.entry == "classify"
    assert graph.nodes["respond"].reads == ("category", "reply")
    assert graph.state_schema["reply"].default_provided is True

    # Verify Python 3.10 pure-Python TOML fallback produces identical mapping
    native_parsed = toml_compat.loads(toml_spec)
    fallback_parsed = toml_compat._fallback_loads(toml_spec)
    assert fallback_parsed == native_parsed


def test_parse_python_ast_stategraph_and_io_inference() -> None:
    py_spec = textwrap.dedent(
        """
        from typing import TypedDict

        class AgentState(TypedDict):
            query: str
            draft: str
            verified: bool

        INITIAL_STATE = ["query"]

        def planner(state: AgentState) -> dict:
            q = state["query"]
            return {"draft": f"plan:{q}"}

        def reviewer(state: AgentState) -> dict:
            _ = state.get("draft")
            return {"verified": True}

        def responder(state: AgentState) -> dict:
            _ = state["verified"]
            return {}

        graph = StateGraph(AgentState, name="review_loop")
        graph.add_node("planner", planner, kind="llm")
        graph.add_node("reviewer", reviewer, kind="llm", max_iterations=3)
        graph.add_node("responder", responder)
        graph.add_node("error_handler", kind="fallback", terminal=True)

        graph.set_entry_point("planner")
        graph.add_edge("planner", "reviewer")
        graph.add_edge("planner", "error_handler", kind="fallback")
        graph.add_conditional_edges(
            "reviewer",
            route_review,
            {"retry": "planner", "done": "responder", "error": "error_handler"},
        )
        graph.add_edge("responder", END)
        """
    )
    graph = load_graph_text(py_spec, fmt="python")
    assert graph.name == "review_loop"
    assert graph.entry == "planner"
    assert graph.initial_state == {"query"}
    assert set(graph.state_schema) == {"query", "draft", "verified"}
    assert graph.nodes["planner"].reads == ("query",)
    assert graph.nodes["planner"].writes == ("draft",)
    assert graph.nodes["reviewer"].max_iterations == 3
    assert graph.nodes["responder"].is_terminal is True
    edge_kinds = {(e.source, e.target): e.kind for e in graph.edges}
    assert edge_kinds[("reviewer", "error_handler")] == EdgeKind.ERROR
    assert edge_kinds[("reviewer", "responder")] == EdgeKind.EXIT


def test_parse_python_declarative_dict_literal() -> None:
    py_spec = textwrap.dedent(
        """
        WORKFLOW = {
            "name": "literal_flow",
            "entry": "start",
            "nodes": [
                {"id": "start", "writes": ["x"]},
                {"id": "end", "reads": ["x"], "terminal": True},
            ],
            "edges": [{"source": "start", "target": "end"}],
        }
        """
    )
    graph = load_graph_text(py_spec, fmt="python")
    assert graph.name == "literal_flow"
    assert graph.source_format == "python"
    assert graph.nodes["end"].is_terminal is True


@pytest.mark.parametrize(
    ("raw", "fmt"),
    [
        ("{not valid json", "json"),
        ("[]", "json"),
        ('{"entry": "a"}', "json"),
        ("invalid toml line without equals", "toml"),
        ("def broken(:\n    pass\n", "python"),
        ("x = 1 + 2\n", "python"),
    ],
)
def test_malformed_specs_raise_parse_error(raw: str, fmt: str) -> None:
    with pytest.raises(ParseError):
        load_graph_text(raw, fmt=fmt)


def test_invalid_node_or_edge_kind_raises_parse_error() -> None:
    raw = '{"entry": "a", "nodes": [{"id": "a", "kind": "unknown_kind"}], "edges": []}'
    with pytest.raises(ParseError, match="invalid kind"):
        load_graph_text(raw, fmt="json")
