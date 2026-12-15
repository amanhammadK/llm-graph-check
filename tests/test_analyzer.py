"""Tests for the static verification analyzer rules."""

from __future__ import annotations

from llm_graph_check import (
    AnalyzerConfig,
    Severity,
    load_graph_text,
    verify_graph,
)


def _rule_ids(report) -> list[str]:
    return [diag.rule_id for diag in report.diagnostics]


def test_clean_bounded_workflow_passes() -> None:
    spec = """
    {
      "name": "verified_agent",
      "entry": "plan",
      "initial_state": ["prompt"],
      "state_schema": {
        "prompt": "str",
        "plan": "str",
        "draft": "str",
        "approved": "bool"
      },
      "nodes": [
        {
          "id": "plan", "kind": "llm", "reads": ["prompt"],
          "writes": ["plan"], "timeout_seconds": 10
        },
        {
          "id": "execute", "kind": "tool", "reads": ["plan"],
          "writes": ["draft"], "max_iterations": 4
        },
        {"id": "review", "kind": "router", "reads": ["draft"], "writes": ["approved"]},
        {"id": "finish", "kind": "terminal", "reads": ["draft", "approved"]},
        {"id": "recover", "kind": "fallback", "terminal": true}
      ],
      "edges": [
        {"source": "plan", "target": "execute"},
        {"source": "plan", "target": "recover", "kind": "fallback"},
        {"source": "execute", "target": "review"},
        {"source": "execute", "target": "recover", "kind": "error"},
        {"source": "review", "target": "execute", "kind": "conditional", "condition": "retry"},
        {"source": "review", "target": "finish", "kind": "exit", "condition": "approved"}
      ]
    }
    """
    graph = load_graph_text(spec, fmt="json")
    report = verify_graph(graph)
    assert report.passed(strict=True)
    assert report.diagnostics == []
    assert report.metrics["cycle_count"] == 1


def test_detects_unbounded_cycle_without_exit_LGC030() -> None:
    spec = """
    {
      "entry": "a",
      "nodes": [
        {"id": "a"},
        {"id": "b"}
      ],
      "edges": [
        {"source": "a", "target": "b"},
        {"source": "b", "target": "a"}
      ]
    }
    """
    report = verify_graph(load_graph_text(spec, fmt="json"))
    assert "LGC030" in _rule_ids(report)
    assert not report.passed()


def test_detects_cycle_with_exit_but_no_max_iterations_LGC031() -> None:
    spec = """
    {
      "entry": "draft",
      "nodes": [
        {"id": "draft"},
        {"id": "critique"},
        {"id": "done", "terminal": true}
      ],
      "edges": [
        {"source": "draft", "target": "critique"},
        {"source": "critique", "target": "draft", "kind": "conditional", "condition": "revise"},
        {"source": "critique", "target": "done", "kind": "exit", "condition": "ok"}
      ]
    }
    """
    report = verify_graph(load_graph_text(spec, fmt="json"))
    assert "LGC031" in _rule_ids(report)
    assert "LGC030" not in _rule_ids(report)


def test_nested_cycle_partially_guarded_still_caught() -> None:
    """An outer cycle has max_iterations, but an inner sub-cycle does not."""
    spec = """
    {
      "entry": "a",
      "nodes": [
        {"id": "a", "max_iterations": 5},
        {"id": "b"},
        {"id": "c"},
        {"id": "done", "terminal": true}
      ],
      "edges": [
        {"source": "a", "target": "b"},
        {"source": "b", "target": "c"},
        {"source": "c", "target": "b"},
        {"source": "c", "target": "a"},
        {"source": "a", "target": "done", "kind": "exit"}
      ]
    }
    """
    report = verify_graph(load_graph_text(spec, fmt="json"))
    lgc031 = [d for d in report.diagnostics if d.rule_id == "LGC031"]
    assert len(lgc031) == 1
    assert set(lgc031[0].node_ids) == {"b", "c"}


def test_self_loop_requires_max_iterations_and_exit() -> None:
    spec = """
    {
      "entry": "poll",
      "nodes": [
        {"id": "poll"},
        {"id": "done", "terminal": true}
      ],
      "edges": [
        {"source": "poll", "target": "poll", "condition": "pending"},
        {"source": "poll", "target": "done", "kind": "exit"}
      ]
    }
    """
    report = verify_graph(load_graph_text(spec, fmt="json"))
    assert "LGC031" in _rule_ids(report)

    # Guarding the self-loop edge resolves LGC031
    bounded_spec = spec.replace(
        '"condition": "pending"', '"condition": "pending", "max_iterations": 5'
    )
    bounded_report = verify_graph(load_graph_text(bounded_spec, fmt="json"))
    assert bounded_report.passed(strict=True)


def test_detects_unreachable_and_dead_end_nodes() -> None:
    spec = """
    {
      "entry": "start",
      "nodes": [
        {"id": "start"},
        {"id": "dead_end"},
        {"id": "orphan", "terminal": true}
      ],
      "edges": [
        {"source": "start", "target": "dead_end"}
      ]
    }
    """
    report = verify_graph(load_graph_text(spec, fmt="json"))
    ids = _rule_ids(report)
    assert "LGC010" in ids
    assert "LGC020" in ids
    assert "LGC021" in ids


def test_detects_undefined_edge_target_with_typo_suggestion() -> None:
    spec = """
    {
      "entry": "classify",
      "nodes": [
        {"id": "classify"},
        {"id": "summarize", "terminal": true}
      ],
      "edges": [
        {"source": "classify", "target": "sumarize"}
      ]
    }
    """
    report = verify_graph(load_graph_text(spec, fmt="json"))
    lgc001 = [d for d in report.diagnostics if d.rule_id == "LGC001"]
    assert len(lgc001) == 1
    assert lgc001[0].suggestion == "Did you mean 'summarize'?"


def test_state_key_typo_and_read_before_write_detection() -> None:
    spec = """
    {
      "entry": "fetch",
      "initial_state": ["user_query"],
      "state_schema": {
        "user_query": "str",
        "search_results": "list",
        "final_answer": "str"
      },
      "nodes": [
        {"id": "fetch", "reads": ["user_query"], "writes": ["search_results"]},
        {
          "id": "answer",
          "reads": ["serch_results", "final_answer"],
          "writes": ["final_answer"],
          "terminal": true
        }
      ],
      "edges": [
        {"source": "fetch", "target": "answer"}
      ]
    }
    """
    report = verify_graph(load_graph_text(spec, fmt="json"))
    lgc040 = [d for d in report.diagnostics if d.rule_id == "LGC040"]
    lgc041 = [d for d in report.diagnostics if d.rule_id == "LGC041"]
    assert len(lgc040) == 1
    assert "serch_results" in lgc040[0].message
    assert lgc040[0].suggestion == "Did you mean 'search_results'?"
    assert len(lgc041) == 1
    assert "final_answer" in lgc041[0].message


def test_may_read_before_write_emits_witness_path_LGC042() -> None:
    spec = """
    {
      "entry": "route",
      "initial_state": ["query"],
      "nodes": [
        {"id": "route", "kind": "router", "reads": ["query"]},
        {"id": "enrich", "writes": ["context"]},
        {"id": "fast_path"},
        {"id": "answer", "reads": ["context"], "terminal": true}
      ],
      "edges": [
        {"source": "route", "target": "enrich", "kind": "conditional", "condition": "deep"},
        {"source": "route", "target": "fast_path", "kind": "conditional", "condition": "fast"},
        {"source": "enrich", "target": "answer"},
        {"source": "fast_path", "target": "answer"}
      ]
    }
    """
    report = verify_graph(load_graph_text(spec, fmt="json"))
    lgc042 = [d for d in report.diagnostics if d.rule_id == "LGC042"]
    assert len(lgc042) == 1
    assert lgc042[0].severity == Severity.WARNING
    assert lgc042[0].details["witness_path"] == ["route", "fast_path", "answer"]


def test_missing_error_and_timeout_fallbacks_LGC050_LGC051() -> None:
    spec = """
    {
      "entry": "call_llm",
      "nodes": [
        {"id": "call_llm", "kind": "llm", "timeout_seconds": 30},
        {"id": "done", "terminal": true}
      ],
      "edges": [
        {"source": "call_llm", "target": "done"}
      ]
    }
    """
    graph = load_graph_text(spec, fmt="json")
    default_report = verify_graph(graph)
    assert set(_rule_ids(default_report)) == {"LGC050", "LGC051"}
    assert default_report.passed(strict=False)
    assert not default_report.passed(strict=True)

    strict_fb_report = verify_graph(graph, AnalyzerConfig(strict_fallbacks=True))
    assert not strict_fb_report.passed(strict=False)
    assert all(d.severity == Severity.ERROR for d in strict_fb_report.diagnostics)


def test_parallel_fan_out_join_valid_and_mismatches() -> None:
    valid_spec = """
    {
      "entry": "dispatch",
      "nodes": [
        {"id": "dispatch", "kind": "fan_out", "join_id": "merge"},
        {"id": "web_search"},
        {"id": "db_lookup"},
        {"id": "merge", "kind": "join", "expected_branches": 2},
        {"id": "done", "terminal": true}
      ],
      "edges": [
        {"source": "dispatch", "target": "web_search", "kind": "parallel", "branch": "web"},
        {"source": "dispatch", "target": "db_lookup", "kind": "parallel", "branch": "db"},
        {"source": "web_search", "target": "merge"},
        {"source": "db_lookup", "target": "merge"},
        {"source": "merge", "target": "done"}
      ]
    }
    """
    valid_report = verify_graph(load_graph_text(valid_spec, fmt="json"))
    assert valid_report.passed(strict=True)
    assert valid_report.metrics["fan_out_pairs"] == 1

    # Now make db_lookup bypass the join straight to done, and expect 3 branches at merge
    broken_spec = """
    {
      "entry": "dispatch",
      "nodes": [
        {"id": "dispatch", "kind": "fan_out", "join_id": "merge"},
        {"id": "web_search"},
        {"id": "db_lookup"},
        {"id": "merge", "kind": "join", "expected_branches": 3},
        {"id": "done", "terminal": true}
      ],
      "edges": [
        {"source": "dispatch", "target": "web_search", "kind": "parallel", "branch": "web"},
        {"source": "dispatch", "target": "db_lookup", "kind": "parallel", "branch": "db"},
        {"source": "web_search", "target": "merge"},
        {"source": "db_lookup", "target": "done"},
        {"source": "merge", "target": "done"}
      ]
    }
    """
    broken_report = verify_graph(load_graph_text(broken_spec, fmt="json"))
    ids = _rule_ids(broken_report)
    assert "LGC062" in ids
    assert "LGC063" in ids


def test_disable_rule_config() -> None:
    spec = """
    {
      "entry": "call_llm",
      "nodes": [
        {"id": "call_llm", "kind": "llm"},
        {"id": "done", "terminal": true}
      ],
      "edges": [
        {"source": "call_llm", "target": "done"}
      ]
    }
    """
    report = verify_graph(
        load_graph_text(spec, fmt="json"),
        AnalyzerConfig(disabled_rules=frozenset({"LGC050"})),
    )
    assert report.diagnostics == []
