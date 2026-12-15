"""Core data models for workflow graphs and verification diagnostics."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """Severity level for a verification diagnostic."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class NodeKind(str, Enum):
    """Semantic role of a node within an agent workflow."""

    STANDARD = "standard"
    START = "start"
    TERMINAL = "terminal"
    LLM = "llm"
    TOOL = "tool"
    ROUTER = "router"
    FAN_OUT = "fan_out"
    JOIN = "join"
    FALLBACK = "fallback"


class EdgeKind(str, Enum):
    """Transition category between two workflow nodes."""

    NORMAL = "normal"
    CONDITIONAL = "conditional"
    ERROR = "error"
    TIMEOUT = "timeout"
    FALLBACK = "fallback"
    EXIT = "exit"
    PARALLEL = "parallel"


FALLIBLE_NODE_KINDS = frozenset({NodeKind.LLM, NodeKind.TOOL})
ERROR_HANDLING_EDGE_KINDS = frozenset({EdgeKind.ERROR, EdgeKind.FALLBACK})
TIMEOUT_HANDLING_EDGE_KINDS = frozenset({EdgeKind.TIMEOUT, EdgeKind.FALLBACK})


@dataclass(frozen=True)
class StateFieldSpec:
    """Declarative field in a workflow's shared state schema."""

    name: str
    type_name: str = "any"
    required: bool = False
    default_provided: bool = False


@dataclass(frozen=True)
class NodeSpec:
    """Definition of a single state or step in a workflow graph."""

    id: str
    kind: NodeKind = NodeKind.STANDARD
    terminal: bool = False
    reads: tuple[str, ...] = ()
    writes: tuple[str, ...] = ()
    max_iterations: int | None = None
    requires_fallback: bool | None = None
    timeout_seconds: float | None = None
    join_id: str | None = None
    expected_branches: int | None = None
    source_line: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_terminal(self) -> bool:
        return self.terminal or self.kind == NodeKind.TERMINAL


@dataclass(frozen=True)
class EdgeSpec:
    """Directed transition between two workflow nodes."""

    source: str
    target: str
    kind: EdgeKind = EdgeKind.NORMAL
    condition: str | None = None
    max_iterations: int | None = None
    branch: str | None = None
    source_line: int | None = None


@dataclass
class WorkflowGraph:
    """Normalized intermediate representation of an agent workflow."""

    name: str
    entry: str
    nodes: dict[str, NodeSpec]
    edges: list[EdgeSpec]
    state_schema: dict[str, StateFieldSpec] = field(default_factory=dict)
    initial_state: set[str] = field(default_factory=set)
    source_path: str | None = None
    source_format: str = "unknown"

    def outgoing(self, node_id: str) -> list[EdgeSpec]:
        return [edge for edge in self.edges if edge.source == node_id]

    def incoming(self, node_id: str) -> list[EdgeSpec]:
        return [edge for edge in self.edges if edge.target == node_id]

    def terminal_nodes(self) -> set[str]:
        return {node_id for node_id, spec in self.nodes.items() if spec.is_terminal}

    def adjacency(self) -> dict[str, list[str]]:
        adj: dict[str, list[str]] = {node_id: [] for node_id in self.nodes}
        for edge in self.edges:
            if edge.source in adj and edge.target in self.nodes:
                adj[edge.source].append(edge.target)
        return adj

    def reverse_adjacency(self) -> dict[str, list[str]]:
        rev: dict[str, list[str]] = {node_id: [] for node_id in self.nodes}
        for edge in self.edges:
            if edge.source in self.nodes and edge.target in rev:
                rev[edge.target].append(edge.source)
        return rev

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "entry": self.entry,
            "source_path": self.source_path,
            "source_format": self.source_format,
            "initial_state": sorted(self.initial_state),
            "state_schema": {
                name: {
                    "type": spec.type_name,
                    "required": spec.required,
                    "default_provided": spec.default_provided,
                }
                for name, spec in sorted(self.state_schema.items())
            },
            "nodes": [
                {
                    "id": spec.id,
                    "kind": spec.kind.value,
                    "terminal": spec.is_terminal,
                    "reads": list(spec.reads),
                    "writes": list(spec.writes),
                    "max_iterations": spec.max_iterations,
                    "requires_fallback": spec.requires_fallback,
                    "timeout_seconds": spec.timeout_seconds,
                    "join_id": spec.join_id,
                    "expected_branches": spec.expected_branches,
                    "source_line": spec.source_line,
                }
                for spec in self.nodes.values()
            ],
            "edges": [
                {
                    "source": edge.source,
                    "target": edge.target,
                    "kind": edge.kind.value,
                    "condition": edge.condition,
                    "max_iterations": edge.max_iterations,
                    "branch": edge.branch,
                    "source_line": edge.source_line,
                }
                for edge in self.edges
            ],
        }


@dataclass(frozen=True)
class Diagnostic:
    """Single static-analysis finding emitted by the verifier."""

    rule_id: str
    severity: Severity
    message: str
    node_ids: tuple[str, ...] = ()
    edge: tuple[str, str] | None = None
    suggestion: str | None = None
    line: int | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "rule_id": self.rule_id,
            "severity": self.severity.value,
            "message": self.message,
            "node_ids": list(self.node_ids),
        }
        if self.edge is not None:
            payload["edge"] = {"source": self.edge[0], "target": self.edge[1]}
        if self.suggestion is not None:
            payload["suggestion"] = self.suggestion
        if self.line is not None:
            payload["line"] = self.line
        if self.details:
            payload["details"] = self.details
        return payload


@dataclass
class VerificationReport:
    """Aggregate result of verifying a WorkflowGraph."""

    graph_name: str
    source_path: str | None
    source_format: str
    node_count: int
    edge_count: int
    diagnostics: list[Diagnostic]
    metrics: dict[str, Any] = field(default_factory=dict)

    @property
    def error_count(self) -> int:
        return sum(1 for item in self.diagnostics if item.severity == Severity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for item in self.diagnostics if item.severity == Severity.WARNING)

    @property
    def info_count(self) -> int:
        return sum(1 for item in self.diagnostics if item.severity == Severity.INFO)

    def passed(self, strict: bool = False) -> bool:
        if strict:
            return self.error_count == 0 and self.warning_count == 0
        return self.error_count == 0

    def to_dict(self, strict: bool = False) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "graph_name": self.graph_name,
            "source_path": self.source_path,
            "source_format": self.source_format,
            "status": "passed" if self.passed(strict=strict) else "failed",
            "summary": {
                "nodes": self.node_count,
                "edges": self.edge_count,
                "errors": self.error_count,
                "warnings": self.warning_count,
                "info": self.info_count,
            },
            "metrics": self.metrics,
            "diagnostics": [item.to_dict() for item in self.diagnostics],
        }
