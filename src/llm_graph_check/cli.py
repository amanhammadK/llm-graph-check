"""Command-line interface for llm-graph-check."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from llm_graph_check import __version__
from llm_graph_check.analyzer import RULE_CATALOG, AnalyzerConfig, verify_graph
from llm_graph_check.exporters import export_dot, export_mermaid
from llm_graph_check.parsers import ParseError, load_graph_file
from llm_graph_check.reporters import (
    format_inspection_json,
    format_inspection_text,
    format_report_json,
    format_report_text,
)


def _write_output(content: str, out_path: str | None) -> None:
    if out_path:
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    else:
        sys.stdout.write(content)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="llm-graph-check",
        description=(
            "Static DAG and state-machine verifier for AI agent workflows "
            "(JSON, TOML, and Python AST specs)."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # check subcommand
    check_parser = subparsers.add_parser(
        "check",
        help="Verify a workflow graph specification and report diagnostics.",
    )
    check_parser.add_argument("path", help="Path to workflow specification (.json, .toml, .py)")
    check_parser.add_argument(
        "--format",
        choices=["auto", "json", "toml", "python"],
        default="auto",
        help="Input specification format (default: auto-detect by file extension).",
    )
    check_parser.add_argument(
        "--output",
        choices=["text", "json"],
        default="text",
        help="Diagnostic output format (default: text).",
    )
    check_parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero on warnings in addition to errors.",
    )
    check_parser.add_argument(
        "--strict-fallbacks",
        action="store_true",
        help="Promote missing error/timeout fallback warnings (LGC050/LGC051) to errors.",
    )
    check_parser.add_argument(
        "--disable",
        action="append",
        default=[],
        metavar="RULE",
        help="Disable one or more rule IDs (comma-separated or repeatable, e.g. LGC050,LGC051).",
    )
    check_parser.add_argument(
        "--out",
        metavar="FILE",
        help="Write report output to FILE instead of stdout.",
    )

    # export subcommand
    export_parser = subparsers.add_parser(
        "export",
        help="Export a workflow graph as a Mermaid or Graphviz DOT diagram.",
    )
    export_parser.add_argument("path", help="Path to workflow specification (.json, .toml, .py)")
    export_parser.add_argument(
        "--to",
        choices=["mermaid", "dot"],
        required=True,
        help="Target diagram format.",
    )
    export_parser.add_argument(
        "--format",
        choices=["auto", "json", "toml", "python"],
        default="auto",
        help="Input specification format (default: auto-detect by file extension).",
    )
    export_parser.add_argument(
        "--annotate",
        action="store_true",
        help="Run verification and highlight nodes with errors or warnings in the diagram.",
    )
    export_parser.add_argument(
        "--strict-fallbacks",
        action="store_true",
        help="Use strict fallback policy when --annotate is enabled.",
    )
    export_parser.add_argument(
        "--out",
        metavar="FILE",
        help="Write diagram output to FILE instead of stdout.",
    )

    # inspect subcommand
    inspect_parser = subparsers.add_parser(
        "inspect",
        help="Display the parsed normalized intermediate representation of a workflow.",
    )
    inspect_parser.add_argument("path", help="Path to workflow specification (.json, .toml, .py)")
    inspect_parser.add_argument(
        "--format",
        choices=["auto", "json", "toml", "python"],
        default="auto",
        help="Input specification format (default: auto-detect by file extension).",
    )
    inspect_parser.add_argument(
        "--output",
        choices=["text", "json"],
        default="text",
        help="Inspection output format (default: text).",
    )

    # rules subcommand
    rules_parser = subparsers.add_parser(
        "rules",
        help="List all built-in verification rules and default severities.",
    )
    rules_parser.add_argument(
        "--output",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text).",
    )

    return parser


def _parse_disabled_rules(raw_items: list[str]) -> frozenset[str]:
    disabled: set[str] = set()
    for item in raw_items:
        for token in item.split(","):
            cleaned = token.strip().upper()
            if cleaned:
                disabled.add(cleaned)
    return frozenset(disabled)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning exit code 0 (pass), 1 (verification fail), or 2 (parse/IO error)."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "rules":
        if args.output == "json":
            import json

            payload = [
                {
                    "rule_id": rule.rule_id,
                    "default_severity": rule.default_severity.value,
                    "summary": rule.summary,
                }
                for rule in RULE_CATALOG
            ]
            sys.stdout.write(json.dumps(payload, indent=2) + "\n")
        else:
            for rule in RULE_CATALOG:
                sys.stdout.write(
                    f"{rule.rule_id}  {rule.default_severity.value.upper():7s}  {rule.summary}\n"
                )
        return 0

    try:
        graph = load_graph_file(args.path, fmt=args.format)
    except ParseError as exc:
        sys.stderr.write(f"llm-graph-check: parse error: {exc}\n")
        return 2

    if args.command == "inspect":
        content = (
            format_inspection_json(graph)
            if args.output == "json"
            else format_inspection_text(graph)
        )
        sys.stdout.write(content)
        return 0

    if args.command == "export":
        report = None
        if args.annotate:
            report = verify_graph(graph, AnalyzerConfig(strict_fallbacks=args.strict_fallbacks))
        content = (
            export_mermaid(graph, report=report)
            if args.to == "mermaid"
            else export_dot(graph, report=report)
        )
        try:
            _write_output(content, args.out)
        except OSError as exc:
            sys.stderr.write(f"llm-graph-check: failed to write output: {exc}\n")
            return 2
        return 0

    if args.command == "check":
        config = AnalyzerConfig(
            strict_fallbacks=args.strict_fallbacks,
            disabled_rules=_parse_disabled_rules(args.disable),
        )
        report = verify_graph(graph, config=config)
        content = (
            format_report_json(report, strict=args.strict)
            if args.output == "json"
            else format_report_text(report, strict=args.strict)
        )
        try:
            _write_output(content, args.out)
        except OSError as exc:
            sys.stderr.write(f"llm-graph-check: failed to write output: {exc}\n")
            return 2
        return 0 if report.passed(strict=args.strict) else 1

    return 2
