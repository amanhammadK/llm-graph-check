"""Static DAG and state-machine verifier for AI agent workflows."""

from __future__ import annotations

__version__ = "0.1.0"

from llm_graph_check.analyzer import RULE_CATALOG, AnalyzerConfig, RuleInfo, verify_graph
from llm_graph_check.exporters import export_dot, export_mermaid
from llm_graph_check.models import (
    Diagnostic,
    EdgeKind,
    EdgeSpec,
    NodeKind,
    NodeSpec,
    Severity,
    StateFieldSpec,
    VerificationReport,
    WorkflowGraph,
)
from llm_graph_check.parsers import ParseError, load_graph_file, load_graph_text
from llm_graph_check.reporters import format_report_json, format_report_text

__all__ = [
    "__version__",
    "AnalyzerConfig",
    "Diagnostic",
    "EdgeKind",
    "EdgeSpec",
    "NodeKind",
    "NodeSpec",
    "ParseError",
    "RULE_CATALOG",
    "RuleInfo",
    "Severity",
    "StateFieldSpec",
    "VerificationReport",
    "WorkflowGraph",
    "export_dot",
    "export_mermaid",
    "format_report_json",
    "format_report_text",
    "load_graph_file",
    "load_graph_text",
    "verify_graph",
]
