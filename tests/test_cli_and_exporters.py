"""Tests for Mermaid/DOT exporters, formatters, and CLI subcommands."""

from __future__ import annotations

import json
from pathlib import Path

from llm_graph_check import export_dot, export_mermaid, load_graph_text, verify_graph
from llm_graph_check.cli import main

SAMPLE_JSON = """
{
  "name": "research_agent",
  "entry": "plan",
  "initial_state": ["topic"],
  "state_schema": {
    "topic": "str",
    "notes": "list[str]",
    "report": "str"
  },
  "nodes": [
    {"id": "plan", "kind": "llm", "reads": ["topic"], "writes": ["notes"]},
    {"id": "write", "kind": "llm", "reads": ["notes"], "writes": ["report"]},
    {"id": "done", "kind": "terminal", "reads": ["report"]},
    {"id": "fallback", "kind": "fallback", "terminal": true}
  ],
  "edges": [
    {"source": "plan", "target": "write"},
    {"source": "plan", "target": "fallback", "kind": "fallback"},
    {"source": "write", "target": "done"},
    {"source": "write", "target": "fallback", "kind": "error"}
  ]
}
"""

BROKEN_JSON = """
{
  "name": "broken_agent",
  "entry": "loop_a",
  "nodes": [
    {"id": "loop_a", "kind": "llm"},
    {"id": "loop_b"},
    {"id": "ghost", "terminal": true}
  ],
  "edges": [
    {"source": "loop_a", "target": "loop_b"},
    {"source": "loop_b", "target": "loop_a"}
  ]
}
"""


def test_export_mermaid_and_dot_with_annotations() -> None:
    graph = load_graph_text(BROKEN_JSON, fmt="json")
    report = verify_graph(graph)

    mmd = export_mermaid(graph, report=report)
    assert mmd.startswith("flowchart TD")
    assert "loop_a" in mmd
    assert "classDef errorNode" in mmd
    assert "class " in mmd

    dot = export_dot(graph, report=report)
    assert 'digraph "broken_agent"' in dot
    assert '"loop_a" -> "loop_b"' in dot
    assert 'fillcolor="#fde8e8"' in dot


def test_cli_check_pass_json_and_text(tmp_path: Path, capsys) -> None:
    spec_file = tmp_path / "valid.json"
    spec_file.write_text(SAMPLE_JSON, encoding="utf-8")

    exit_code = main(["check", str(spec_file)])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "PASS" in captured.out

    exit_code_json = main(["check", str(spec_file), "--output", "json"])
    captured_json = capsys.readouterr()
    assert exit_code_json == 0
    payload = json.loads(captured_json.out)
    assert payload["status"] == "passed"
    assert payload["summary"]["errors"] == 0
    assert payload["summary"]["nodes"] == 4


def test_cli_check_fail_and_out_file(tmp_path: Path, capsys) -> None:
    spec_file = tmp_path / "broken.json"
    spec_file.write_text(BROKEN_JSON, encoding="utf-8")
    out_file = tmp_path / "report.json"

    exit_code = main(["check", str(spec_file), "--output", "json", "--out", str(out_file)])
    assert exit_code == 1
    payload = json.loads(out_file.read_text(encoding="utf-8"))
    assert payload["status"] == "failed"
    rule_ids = {item["rule_id"] for item in payload["diagnostics"]}
    assert "LGC010" in rule_ids
    assert "LGC030" in rule_ids


def test_cli_parse_error_returns_exit_2(tmp_path: Path, capsys) -> None:
    bad_file = tmp_path / "bad.json"
    bad_file.write_text("{broken", encoding="utf-8")

    exit_code = main(["check", str(bad_file)])
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "parse error" in captured.err


def test_cli_export_inspect_and_rules(tmp_path: Path, capsys) -> None:
    spec_file = tmp_path / "valid.json"
    spec_file.write_text(SAMPLE_JSON, encoding="utf-8")

    assert main(["export", str(spec_file), "--to", "mermaid"]) == 0
    assert "flowchart TD" in capsys.readouterr().out

    assert main(["export", str(spec_file), "--to", "dot", "--annotate"]) == 0
    assert 'digraph "research_agent"' in capsys.readouterr().out

    assert main(["inspect", str(spec_file), "--output", "json"]) == 0
    inspected = json.loads(capsys.readouterr().out)
    assert inspected["entry"] == "plan"

    assert main(["rules", "--output", "json"]) == 0
    rules = json.loads(capsys.readouterr().out)
    assert any(rule["rule_id"] == "LGC031" for rule in rules)
