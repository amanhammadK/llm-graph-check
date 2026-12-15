"""End-to-end verification tests against bundled workflow examples."""

from __future__ import annotations

from pathlib import Path

from llm_graph_check import load_graph_file, verify_graph

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"


def test_bundled_json_example_passes_strict() -> None:
    graph = load_graph_file(EXAMPLES_DIR / "research_agent.json")
    report = verify_graph(graph)
    assert report.passed(strict=True), report.diagnostics
    assert report.metrics["fan_out_pairs"] == 1
    assert report.metrics["cycle_count"] == 1


def test_bundled_python_example_passes_strict() -> None:
    graph = load_graph_file(EXAMPLES_DIR / "support_agent.py")
    report = verify_graph(graph)
    assert report.passed(strict=True), report.diagnostics
    assert report.metrics["cycle_count"] == 1
