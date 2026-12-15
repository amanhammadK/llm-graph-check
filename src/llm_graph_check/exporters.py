"""Mermaid and Graphviz DOT diagram exporters for WorkflowGraph."""

from __future__ import annotations

import re

from llm_graph_check.models import (
    EdgeKind,
    EdgeSpec,
    NodeKind,
    NodeSpec,
    Severity,
    VerificationReport,
    WorkflowGraph,
)


def _mermaid_id(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw)
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"n_{cleaned}"
    return cleaned


def _escape_mermaid_label(text: str) -> str:
    return text.replace('"', "'").replace("\n", " ")


def _mermaid_node_shape(mid: str, spec: NodeSpec, is_entry: bool) -> str:
    label_parts = [spec.id]
    if spec.kind != NodeKind.STANDARD:
        label_parts.append(f"[{spec.kind.value}]")
    if spec.max_iterations is not None:
        label_parts.append(f"max={spec.max_iterations}")
    label = _escape_mermaid_label(" ".join(label_parts))

    if spec.is_terminal:
        return f'    {mid}(["{label}"])'
    if is_entry:
        return f'    {mid}(("{label}"))'
    if spec.kind == NodeKind.ROUTER:
        return f'    {mid}{{"{label}"}}'
    if spec.kind == NodeKind.FAN_OUT:
        return f'    {mid}[/"{label}"\\]'
    if spec.kind == NodeKind.JOIN:
        return f'    {mid}[\\"{label}"/]'
    return f'    {mid}["{label}"]'


def _mermaid_edge_line(edge: EdgeSpec, id_map: dict[str, str]) -> str:
    src = id_map.get(edge.source, _mermaid_id(edge.source))
    dst = id_map.get(edge.target, _mermaid_id(edge.target))

    label_parts: list[str] = []
    if edge.kind != EdgeKind.NORMAL:
        label_parts.append(edge.kind.value)
    if edge.condition:
        label_parts.append(edge.condition)
    if edge.max_iterations is not None:
        label_parts.append(f"max={edge.max_iterations}")
    label = _escape_mermaid_label(": ".join(label_parts))

    if edge.kind == EdgeKind.PARALLEL:
        return f'    {src} ==>|"{label}"| {dst}' if label else f"    {src} ==> {dst}"
    if edge.kind in {EdgeKind.ERROR, EdgeKind.TIMEOUT, EdgeKind.FALLBACK}:
        return f'    {src} -. "{label}" .-> {dst}' if label else f"    {src} -.-> {dst}"
    if label:
        return f'    {src} -->|"{label}"| {dst}'
    return f"    {src} --> {dst}"


def export_mermaid(
    graph: WorkflowGraph,
    report: VerificationReport | None = None,
) -> str:
    """Export a WorkflowGraph as a Mermaid flowchart (TD)."""
    lines: list[str] = ["flowchart TD"]
    id_map: dict[str, str] = {}
    used_ids: set[str] = set()

    for node_id in graph.nodes:
        base = _mermaid_id(node_id)
        candidate = base
        counter = 1
        while candidate in used_ids:
            counter += 1
            candidate = f"{base}_{counter}"
        used_ids.add(candidate)
        id_map[node_id] = candidate

    for node_id, spec in graph.nodes.items():
        lines.append(_mermaid_node_shape(id_map[node_id], spec, is_entry=(node_id == graph.entry)))

    for edge in graph.edges:
        lines.append(_mermaid_edge_line(edge, id_map))

    if report is not None:
        error_nodes: set[str] = set()
        warn_nodes: set[str] = set()
        for diag in report.diagnostics:
            for nid in diag.node_ids:
                if nid not in id_map:
                    continue
                if diag.severity == Severity.ERROR:
                    error_nodes.add(nid)
                elif diag.severity == Severity.WARNING:
                    warn_nodes.add(nid)
        warn_nodes -= error_nodes

        if error_nodes or warn_nodes:
            lines.append("    classDef errorNode fill:#fde8e8,stroke:#b91c1c,stroke-width:2px;")
            lines.append("    classDef warnNode fill:#fef3c7,stroke:#b45309,stroke-width:2px;")
        if error_nodes:
            err_list = ",".join(id_map[nid] for nid in sorted(error_nodes))
            lines.append(f"    class {err_list} errorNode;")
        if warn_nodes:
            warn_list = ",".join(id_map[nid] for nid in sorted(warn_nodes))
            lines.append(f"    class {warn_list} warnNode;")

    return "\n".join(lines) + "\n"


def _escape_dot(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _dot_shape(spec: NodeSpec, is_entry: bool) -> str:
    if spec.is_terminal:
        return "doublecircle"
    if is_entry:
        return "ellipse"
    if spec.kind == NodeKind.ROUTER:
        return "diamond"
    if spec.kind == NodeKind.FAN_OUT:
        return "trapezium"
    if spec.kind == NodeKind.JOIN:
        return "invtrapezium"
    return "box"


def export_dot(
    graph: WorkflowGraph,
    report: VerificationReport | None = None,
) -> str:
    """Export a WorkflowGraph as a Graphviz DOT digraph."""
    error_nodes: set[str] = set()
    warn_nodes: set[str] = set()
    if report is not None:
        for diag in report.diagnostics:
            for nid in diag.node_ids:
                if diag.severity == Severity.ERROR:
                    error_nodes.add(nid)
                elif diag.severity == Severity.WARNING:
                    warn_nodes.add(nid)
        warn_nodes -= error_nodes

    lines: list[str] = [
        f'digraph "{_escape_dot(graph.name)}" {{',
        '    rankdir="TB";',
        '    node [fontname="Helvetica", fontsize=11];',
        '    edge [fontname="Helvetica", fontsize=10];',
    ]

    for node_id, spec in graph.nodes.items():
        label_lines = [spec.id]
        if spec.kind != NodeKind.STANDARD:
            label_lines.append(f"<{spec.kind.value}>")
        if spec.max_iterations is not None:
            label_lines.append(f"max_iterations={spec.max_iterations}")
        attrs = [
            f'label="{_escape_dot(chr(10).join(label_lines))}"',
            f'shape="{_dot_shape(spec, is_entry=(node_id == graph.entry))}"',
        ]
        if node_id in error_nodes:
            attrs.extend(['style="filled"', 'fillcolor="#fde8e8"', 'color="#b91c1c"'])
        elif node_id in warn_nodes:
            attrs.extend(['style="filled"', 'fillcolor="#fef3c7"', 'color="#b45309"'])
        lines.append(f'    "{_escape_dot(node_id)}" [{", ".join(attrs)}];')

    for edge in graph.edges:
        label_parts: list[str] = []
        if edge.kind != EdgeKind.NORMAL:
            label_parts.append(edge.kind.value)
        if edge.condition:
            label_parts.append(edge.condition)
        if edge.max_iterations is not None:
            label_parts.append(f"max={edge.max_iterations}")

        attrs: list[str] = []
        if label_parts:
            attrs.append(f'label="{_escape_dot(": ".join(label_parts))}"')
        if edge.kind in {EdgeKind.ERROR, EdgeKind.TIMEOUT, EdgeKind.FALLBACK}:
            attrs.extend(['style="dashed"', 'color="#b91c1c"'])
        elif edge.kind == EdgeKind.PARALLEL:
            attrs.extend(['style="bold"', 'color="#1d4ed8"'])

        attr_str = f" [{', '.join(attrs)}]" if attrs else ""
        lines.append(f'    "{_escape_dot(edge.source)}" -> "{_escape_dot(edge.target)}"{attr_str};')

    lines.append("}")
    return "\n".join(lines) + "\n"
