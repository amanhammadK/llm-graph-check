"""Human-readable text and structured JSON formatters for reports and inspections."""

from __future__ import annotations

import json
from typing import Any

from llm_graph_check.models import VerificationReport, WorkflowGraph


def format_report_json(report: VerificationReport, strict: bool = False) -> str:
    """Serialize a VerificationReport to indented JSON."""
    return json.dumps(report.to_dict(strict=strict), indent=2, sort_keys=False) + "\n"


def format_report_text(report: VerificationReport, strict: bool = False) -> str:
    """Format a VerificationReport as concise compiler-style terminal output."""
    status = "PASS" if report.passed(strict=strict) else "FAIL"
    origin = report.source_path or "<memory>"
    lines: list[str] = [
        f"llm-graph-check: {status} ({report.graph_name} [{report.source_format}])",
        f"Source: {origin}",
        (
            f"Graph: {report.node_count} nodes, {report.edge_count} edges, "
            f"{report.metrics.get('cycle_count', 0)} cycle(s), "
            f"{report.metrics.get('fan_out_pairs', 0)} verified fan-out pair(s)"
        ),
    ]

    if not report.diagnostics:
        lines.append("Diagnostics: 0 errors, 0 warnings")
        return "\n".join(lines) + "\n"

    lines.append("")
    for diag in report.diagnostics:
        loc = f" (line {diag.line})" if diag.line is not None else ""
        lines.append(f"  {diag.severity.value.upper():7s} [{diag.rule_id}]{loc} {diag.message}")
        if diag.suggestion:
            lines.append(f"          hint: {diag.suggestion}")

    lines.append("")
    lines.append(
        f"Summary: {report.error_count} error(s), {report.warning_count} warning(s), "
        f"{report.info_count} info"
    )
    return "\n".join(lines) + "\n"


def format_inspection_text(graph: WorkflowGraph) -> str:
    """Format a WorkflowGraph IR summary for human inspection."""
    lines: list[str] = [
        f"Workflow: {graph.name} ({graph.source_format})",
        f"Entry: {graph.entry}",
        f"Nodes ({len(graph.nodes)}):",
    ]
    for node_id, spec in graph.nodes.items():
        flags: list[str] = [spec.kind.value]
        if spec.is_terminal:
            flags.append("terminal")
        if spec.max_iterations is not None:
            flags.append(f"max_iterations={spec.max_iterations}")
        if spec.timeout_seconds is not None:
            flags.append(f"timeout={spec.timeout_seconds}s")
        io_parts: list[str] = []
        if spec.reads:
            io_parts.append(f"reads={list(spec.reads)}")
        if spec.writes:
            io_parts.append(f"writes={list(spec.writes)}")
        suffix = f" | {', '.join(io_parts)}" if io_parts else ""
        lines.append(f"  - {node_id} ({', '.join(flags)}){suffix}")

    lines.append(f"Edges ({len(graph.edges)}):")
    for edge in graph.edges:
        meta: list[str] = [edge.kind.value]
        if edge.condition:
            meta.append(f"when={edge.condition}")
        if edge.max_iterations is not None:
            meta.append(f"max_iterations={edge.max_iterations}")
        lines.append(f"  - {edge.source} -> {edge.target} ({', '.join(meta)})")

    if graph.state_schema:
        lines.append(f"State Schema ({len(graph.state_schema)}):")
        for name, field_spec in sorted(graph.state_schema.items()):
            default_note = " [default]" if field_spec.default_provided else ""
            lines.append(f"  - {name}: {field_spec.type_name}{default_note}")

    if graph.initial_state:
        lines.append(f"Initial State: {', '.join(sorted(graph.initial_state))}")

    return "\n".join(lines) + "\n"


def format_inspection_json(graph: WorkflowGraph) -> str:
    """Serialize a WorkflowGraph IR to indented JSON."""
    payload: dict[str, Any] = graph.to_dict()
    return json.dumps(payload, indent=2, sort_keys=False) + "\n"
