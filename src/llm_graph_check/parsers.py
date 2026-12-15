"""Parsers for JSON, TOML, and Python AST workflow graph specifications."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

from llm_graph_check import toml_compat
from llm_graph_check.models import (
    EdgeKind,
    EdgeSpec,
    NodeKind,
    NodeSpec,
    StateFieldSpec,
    WorkflowGraph,
)

START_SENTINELS = frozenset({"__start__", "START"})
END_SENTINELS = frozenset({"__end__", "END"})
ERROR_BRANCH_KEYWORDS = ("error", "err", "fail", "failure", "exception")
TIMEOUT_BRANCH_KEYWORDS = ("timeout", "timed_out", "deadline")
FALLBACK_BRANCH_KEYWORDS = ("fallback", "recover", "recovery", "default")
EXIT_BRANCH_KEYWORDS = ("exit", "done", "finish", "end", "stop", "complete")


class ParseError(ValueError):
    """Raised when a workflow specification cannot be parsed into a WorkflowGraph."""


def detect_format(path: Path) -> str:
    """Infer workflow specification format from file extension."""
    suffix = path.suffix.lower()
    if suffix == ".json":
        return "json"
    if suffix == ".toml":
        return "toml"
    if suffix == ".py":
        return "python"
    raise ParseError(
        f"Unsupported file extension {suffix!r} for {path}. "
        "Use --format with one of: json, toml, python."
    )


def load_graph_file(path: str | Path, fmt: str = "auto") -> WorkflowGraph:
    """Load a WorkflowGraph from a file on disk."""
    file_path = Path(path)
    if not file_path.exists():
        raise ParseError(f"Workflow file not found: {file_path}")
    if not file_path.is_file():
        raise ParseError(f"Expected a file path, got directory: {file_path}")

    resolved_fmt = detect_format(file_path) if fmt == "auto" else fmt.lower()
    try:
        text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ParseError(f"Unable to read {file_path}: {exc}") from exc

    return load_graph_text(text, fmt=resolved_fmt, source_path=str(file_path))


def load_graph_text(
    text: str,
    fmt: str,
    source_path: str | None = None,
) -> WorkflowGraph:
    """Parse workflow specification text in json, toml, or python format."""
    normalized_fmt = fmt.lower()
    if normalized_fmt == "json":
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ParseError(
                f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
            ) from exc
        if not isinstance(payload, dict):
            raise ParseError("JSON workflow root must be an object.")
        return _build_graph_from_mapping(payload, source_path=source_path, source_format="json")

    if normalized_fmt == "toml":
        try:
            payload = toml_compat.loads(text)
        except toml_compat.TOMLDecodeError as exc:
            raise ParseError(f"Invalid TOML: {exc}") from exc
        return _build_graph_from_mapping(payload, source_path=source_path, source_format="toml")

    if normalized_fmt == "python":
        return _parse_python_ast(text, source_path=source_path)

    raise ParseError(f"Unknown format {fmt!r}. Expected one of: json, toml, python.")


def _parse_node_kind(raw: Any, node_id: str) -> NodeKind:
    if raw is None:
        return NodeKind.STANDARD
    if not isinstance(raw, str):
        raise ParseError(f"Node {node_id!r} has non-string kind: {raw!r}")
    normalized = raw.strip().lower().replace("-", "_")
    try:
        return NodeKind(normalized)
    except ValueError as exc:
        valid = ", ".join(k.value for k in NodeKind)
        raise ParseError(f"Node {node_id!r} has invalid kind {raw!r}. Expected: {valid}") from exc


def _parse_edge_kind(raw: Any, source: str, target: str) -> EdgeKind:
    if raw is None:
        return EdgeKind.NORMAL
    if not isinstance(raw, str):
        raise ParseError(f"Edge {source!r} -> {target!r} has non-string kind: {raw!r}")
    normalized = raw.strip().lower().replace("-", "_")
    try:
        return EdgeKind(normalized)
    except ValueError as exc:
        valid = ", ".join(k.value for k in EdgeKind)
        raise ParseError(
            f"Edge {source!r} -> {target!r} has invalid kind {raw!r}. Expected: {valid}"
        ) from exc


def _as_str_tuple(raw: Any, field_name: str, context: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, str):
        return (raw,)
    if isinstance(raw, (list, tuple)):
        items: list[str] = []
        for entry in raw:
            if not isinstance(entry, str) or not entry.strip():
                raise ParseError(f"{context}: {field_name} entries must be non-empty strings")
            items.append(entry)
        return tuple(items)
    raise ParseError(f"{context}: {field_name} must be a list of strings")


def _as_optional_int(raw: Any, field_name: str, context: str) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ParseError(f"{context}: {field_name} must be an integer, got {raw!r}")
    return raw


def _as_optional_float(raw: Any, field_name: str, context: str) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ParseError(f"{context}: {field_name} must be a number, got {raw!r}")
    return float(raw)


def _parse_state_schema(raw: Any) -> dict[str, StateFieldSpec]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ParseError("'state_schema' must be a mapping of field name to type or spec.")

    schema: dict[str, StateFieldSpec] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.strip():
            raise ParseError("State schema keys must be non-empty strings.")
        if isinstance(value, str):
            schema[key] = StateFieldSpec(name=key, type_name=value)
        elif isinstance(value, dict):
            type_name = str(value.get("type", "any"))
            required = bool(value.get("required", False))
            default_provided = bool(value.get("default_provided", "default" in value))
            schema[key] = StateFieldSpec(
                name=key,
                type_name=type_name,
                required=required,
                default_provided=default_provided,
            )
        else:
            raise ParseError(f"Invalid state_schema definition for key {key!r}: {value!r}")
    return schema


def _build_graph_from_mapping(
    data: dict[str, Any],
    source_path: str | None,
    source_format: str,
) -> WorkflowGraph:
    # Support optional [workflow] wrapper table in TOML/JSON
    if "workflow" in data and isinstance(data["workflow"], dict):
        meta = data["workflow"]
        merged = dict(data)
        for key in ("name", "entry", "initial_state"):
            if key in meta and key not in merged:
                merged[key] = meta[key]
        data = merged

    name = str(data.get("name") or (Path(source_path).stem if source_path else "workflow"))
    entry = data.get("entry")
    if not isinstance(entry, str) or not entry.strip():
        raise ParseError("Workflow specification must define a non-empty string 'entry' node.")

    raw_nodes = data.get("nodes")
    if raw_nodes is None:
        raise ParseError("Workflow specification must define 'nodes'.")

    nodes: dict[str, NodeSpec] = {}
    if isinstance(raw_nodes, dict):
        node_items: list[tuple[str, dict[str, Any]]] = []
        for node_id, cfg in raw_nodes.items():
            if not isinstance(cfg, dict):
                raise ParseError(f"Node {node_id!r} definition must be a mapping/object.")
            node_items.append((str(node_id), cfg))
    elif isinstance(raw_nodes, list):
        node_items = []
        for idx, cfg in enumerate(raw_nodes):
            if isinstance(cfg, str):
                node_items.append((cfg, {}))
            elif isinstance(cfg, dict):
                node_id = cfg.get("id") or cfg.get("name")
                if not isinstance(node_id, str) or not node_id.strip():
                    raise ParseError(f"Node at index {idx} is missing string 'id'.")
                node_items.append((node_id, cfg))
            else:
                raise ParseError(f"Node at index {idx} must be a string or object.")
    else:
        raise ParseError("'nodes' must be a list or mapping.")

    for node_id, cfg in node_items:
        if node_id in nodes:
            raise ParseError(f"Duplicate node id {node_id!r}.")
        ctx = f"Node {node_id!r}"
        kind = _parse_node_kind(cfg.get("kind") or cfg.get("type"), node_id)
        terminal = bool(cfg.get("terminal", False)) or kind == NodeKind.TERMINAL
        reads = _as_str_tuple(cfg.get("reads"), "reads", ctx)
        writes = _as_str_tuple(cfg.get("writes"), "writes", ctx)
        max_iter = _as_optional_int(cfg.get("max_iterations"), "max_iterations", ctx)
        req_fb = cfg.get("requires_fallback")
        if req_fb is not None and not isinstance(req_fb, bool):
            raise ParseError(f"{ctx}: requires_fallback must be a boolean")
        timeout = _as_optional_float(cfg.get("timeout_seconds"), "timeout_seconds", ctx)
        join_id = cfg.get("join_id")
        if join_id is not None and not isinstance(join_id, str):
            raise ParseError(f"{ctx}: join_id must be a string")
        expected_branches = _as_optional_int(cfg.get("expected_branches"), "expected_branches", ctx)
        known_keys = {
            "id",
            "name",
            "kind",
            "type",
            "terminal",
            "reads",
            "writes",
            "max_iterations",
            "requires_fallback",
            "timeout_seconds",
            "join_id",
            "expected_branches",
        }
        metadata = {k: v for k, v in cfg.items() if k not in known_keys}
        nodes[node_id] = NodeSpec(
            id=node_id,
            kind=kind,
            terminal=terminal,
            reads=reads,
            writes=writes,
            max_iterations=max_iter,
            requires_fallback=req_fb,
            timeout_seconds=timeout,
            join_id=join_id,
            expected_branches=expected_branches,
            metadata=metadata,
        )

    raw_edges = data.get("edges", [])
    if not isinstance(raw_edges, list):
        raise ParseError("'edges' must be a list of edge objects.")

    edges: list[EdgeSpec] = []
    for idx, cfg in enumerate(raw_edges):
        if not isinstance(cfg, dict):
            raise ParseError(f"Edge at index {idx} must be an object.")
        source = cfg.get("source") or cfg.get("from")
        target = cfg.get("target") or cfg.get("to")
        if not isinstance(source, str) or not source.strip():
            raise ParseError(f"Edge at index {idx} is missing string 'source' (or 'from').")
        if not isinstance(target, str) or not target.strip():
            raise ParseError(f"Edge at index {idx} is missing string 'target' (or 'to').")
        ctx = f"Edge {source!r} -> {target!r}"
        kind = _parse_edge_kind(cfg.get("kind") or cfg.get("type"), source, target)
        condition = cfg.get("condition") or cfg.get("when")
        if condition is not None and not isinstance(condition, str):
            raise ParseError(f"{ctx}: condition must be a string")
        max_iter = _as_optional_int(cfg.get("max_iterations"), "max_iterations", ctx)
        branch = cfg.get("branch")
        if branch is not None and not isinstance(branch, str):
            raise ParseError(f"{ctx}: branch must be a string")
        edges.append(
            EdgeSpec(
                source=source,
                target=target,
                kind=kind,
                condition=condition,
                max_iterations=max_iter,
                branch=branch,
            )
        )

    state_schema = _parse_state_schema(data.get("state_schema") or data.get("state"))
    initial_state = set(_as_str_tuple(data.get("initial_state"), "initial_state", "Workflow"))

    return WorkflowGraph(
        name=name,
        entry=entry,
        nodes=nodes,
        edges=edges,
        state_schema=state_schema,
        initial_state=initial_state,
        source_path=source_path,
        source_format=source_format,
    )


# ---------------------------------------------------------------------------
# Python AST Workflow Parser (safe static parsing; never executes user code)
# ---------------------------------------------------------------------------


def _extract_const_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in (START_SENTINELS | END_SENTINELS):
        return node.id
    return None


def _extract_literal(node: ast.AST) -> Any:
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError):
        return None


def _classify_branch_kind(label: str | None, target: str) -> EdgeKind:
    lowered = f"{label or ''} {target}".lower()
    if any(kw in lowered for kw in TIMEOUT_BRANCH_KEYWORDS):
        return EdgeKind.TIMEOUT
    if any(kw in lowered for kw in ERROR_BRANCH_KEYWORDS):
        return EdgeKind.ERROR
    if any(kw in lowered for kw in FALLBACK_BRANCH_KEYWORDS):
        return EdgeKind.FALLBACK
    if any(kw in lowered for kw in EXIT_BRANCH_KEYWORDS):
        return EdgeKind.EXIT
    return EdgeKind.CONDITIONAL


def _infer_function_state_io(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
) -> tuple[list[str], list[str]]:
    """Statically inspect a Python node function for state dict reads and writes."""
    reads: list[str] = []
    writes: list[str] = []

    state_param = func.args.args[0].arg if func.args.args else "state"

    def record(bucket: list[str], key: str) -> None:
        if key not in bucket:
            bucket.append(key)

    class _StateVisitor(ast.NodeVisitor):
        def visit_Subscript(self, node: ast.Subscript) -> None:
            if isinstance(node.value, ast.Name) and node.value.id == state_param:
                key = _extract_const_str(node.slice)
                if key is not None:
                    if isinstance(node.ctx, ast.Store):
                        record(writes, key)
                    else:
                        record(reads, key)
            self.generic_visit(node)

        def visit_Call(self, node: ast.Call) -> None:
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == state_param
                and node.func.attr in {"get", "pop"}
                and node.args
            ):
                key = _extract_const_str(node.args[0])
                if key is not None:
                    record(reads, key)
            self.generic_visit(node)

        def visit_Return(self, node: ast.Return) -> None:
            if isinstance(node.value, ast.Dict):
                for key_node in node.value.keys:
                    if key_node is not None:
                        key = _extract_const_str(key_node)
                        if key is not None:
                            record(writes, key)
            self.generic_visit(node)

    _StateVisitor().visit(func)
    return reads, writes


def _infer_send_targets(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """Detect LangGraph-style Send('target', ...) parallel fan-out targets inside a router."""
    targets: list[str] = []
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            callee = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else node.func.attr
                if isinstance(node.func, ast.Attribute)
                else None
            )
            if callee == "Send" and node.args:
                target = _extract_const_str(node.args[0])
                if target and target not in targets:
                    targets.append(target)
    return targets


def _extract_typed_state_classes(tree: ast.Module) -> dict[str, dict[str, StateFieldSpec]]:
    """Collect TypedDict / dataclass state schemas declared in a Python module."""
    schemas: dict[str, dict[str, StateFieldSpec]] = {}
    for stmt in tree.body:
        if not isinstance(stmt, ast.ClassDef):
            continue
        is_typed_dict = any(
            (isinstance(base, ast.Name) and base.id == "TypedDict")
            or (isinstance(base, ast.Attribute) and base.attr == "TypedDict")
            for base in stmt.bases
        )
        is_dataclass = any(
            (isinstance(dec, ast.Name) and dec.id == "dataclass")
            or (isinstance(dec, ast.Attribute) and dec.attr == "dataclass")
            or (
                isinstance(dec, ast.Call)
                and (
                    (isinstance(dec.func, ast.Name) and dec.func.id == "dataclass")
                    or (isinstance(dec.func, ast.Attribute) and dec.func.attr == "dataclass")
                )
            )
            for dec in stmt.decorator_list
        )
        if not (is_typed_dict or is_dataclass):
            continue
        fields: dict[str, StateFieldSpec] = {}
        for item in stmt.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                type_name = ast.unparse(item.annotation) if item.annotation else "any"
                has_default = item.value is not None
                fields[item.target.id] = StateFieldSpec(
                    name=item.target.id,
                    type_name=type_name,
                    required=not has_default,
                    default_provided=has_default,
                )
        if fields:
            schemas[stmt.name] = fields
    return schemas


def _parse_python_ast(text: str, source_path: str | None) -> WorkflowGraph:
    try:
        tree = ast.parse(text, filename=source_path or "<workflow.py>")
    except SyntaxError as exc:
        raise ParseError(f"Python syntax error at line {exc.lineno}: {exc.msg}") from exc

    # 1. Check for a declarative WORKFLOW / GRAPH dict literal first.
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id in {"WORKFLOW", "GRAPH", "SPEC"}:
                    literal = _extract_literal(stmt.value)
                    if isinstance(literal, dict) and "nodes" in literal:
                        return _build_graph_from_mapping(
                            literal,
                            source_path=source_path,
                            source_format="python",
                        )

    # 2. Parse imperative graph builder calls (LangGraph / StateGraph style).
    functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {
        stmt.name: stmt
        for stmt in tree.body
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    state_classes = _extract_typed_state_classes(tree)

    graph_vars: set[str] = set()
    state_schema: dict[str, StateFieldSpec] = {}
    initial_state: set[str] = set()
    workflow_name = Path(source_path).stem if source_path else "workflow"
    entry: str | None = None
    explicit_finish: set[str] = set()
    nodes_map: dict[str, dict[str, Any]] = {}
    edges: list[EdgeSpec] = []

    for node in ast.walk(tree):
        # Detect INITIAL_STATE = [...] module constant
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "INITIAL_STATE":
                    lit = _extract_literal(node.value)
                    if isinstance(lit, (list, tuple, set)):
                        initial_state.update(str(item) for item in lit)
                elif isinstance(target, ast.Name) and isinstance(node.value, ast.Call):
                    callee = (
                        node.value.func.id
                        if isinstance(node.value.func, ast.Name)
                        else node.value.func.attr
                        if isinstance(node.value.func, ast.Attribute)
                        else None
                    )
                    if callee in {"StateGraph", "WorkflowGraph", "Graph", "MessageGraph"}:
                        graph_vars.add(target.id)
                        if node.value.args and isinstance(node.value.args[0], ast.Name):
                            schema_name = node.value.args[0].id
                            if schema_name in state_classes:
                                state_schema.update(state_classes[schema_name])
                        for kw in node.value.keywords:
                            if kw.arg == "name":
                                val = _extract_const_str(kw.value)
                                if val:
                                    workflow_name = val
                            elif kw.arg == "initial_state":
                                lit = _extract_literal(kw.value)
                                if isinstance(lit, (list, tuple, set)):
                                    initial_state.update(str(item) for item in lit)

    if not state_schema and len(state_classes) == 1:
        state_schema.update(next(iter(state_classes.values())))

    # Walk calls in statement order for deterministic edge/node ordering
    for stmt in ast.walk(tree):
        if not isinstance(stmt, ast.Call):
            continue
        if not isinstance(stmt.func, ast.Attribute):
            continue
        if not isinstance(stmt.func.value, ast.Name):
            continue
        obj_name = stmt.func.value.id
        method = stmt.func.attr
        if graph_vars and obj_name not in graph_vars:
            continue
        if not graph_vars and method not in {
            "add_node",
            "add_edge",
            "add_conditional_edges",
            "add_parallel_edges",
            "set_entry_point",
            "set_finish_point",
        }:
            continue

        kw_map = {kw.arg: kw.value for kw in stmt.keywords if kw.arg is not None}

        if method == "add_node" and stmt.args:
            node_id = _extract_const_str(stmt.args[0])
            fn_name: str | None = None
            if node_id is None and isinstance(stmt.args[0], ast.Name):
                node_id = stmt.args[0].id
                fn_name = stmt.args[0].id
            if len(stmt.args) >= 2 and isinstance(stmt.args[1], ast.Name):
                fn_name = stmt.args[1].id
            if not node_id:
                continue

            reads: list[str] = []
            writes: list[str] = []
            if fn_name and fn_name in functions:
                fn_reads, fn_writes = _infer_function_state_io(functions[fn_name])
                reads.extend(fn_reads)
                writes.extend(fn_writes)

            explicit_reads = _extract_literal(kw_map["reads"]) if "reads" in kw_map else None
            explicit_writes = _extract_literal(kw_map["writes"]) if "writes" in kw_map else None
            if isinstance(explicit_reads, (list, tuple)):
                reads = [str(x) for x in explicit_reads]
            if isinstance(explicit_writes, (list, tuple)):
                writes = [str(x) for x in explicit_writes]

            kind_val = _extract_const_str(kw_map["kind"]) if "kind" in kw_map else None
            terminal_val = _extract_literal(kw_map["terminal"]) if "terminal" in kw_map else False
            max_iter_val = (
                _extract_literal(kw_map["max_iterations"]) if "max_iterations" in kw_map else None
            )
            req_fb_val = (
                _extract_literal(kw_map["requires_fallback"])
                if "requires_fallback" in kw_map
                else None
            )
            timeout_val = (
                _extract_literal(kw_map["timeout_seconds"]) if "timeout_seconds" in kw_map else None
            )
            join_id_val = _extract_const_str(kw_map["join_id"]) if "join_id" in kw_map else None
            exp_branches_val = (
                _extract_literal(kw_map["expected_branches"])
                if "expected_branches" in kw_map
                else None
            )

            nodes_map[node_id] = {
                "kind": _parse_node_kind(kind_val, node_id),
                "terminal": bool(terminal_val),
                "reads": tuple(reads),
                "writes": tuple(writes),
                "max_iterations": max_iter_val if isinstance(max_iter_val, int) else None,
                "requires_fallback": req_fb_val if isinstance(req_fb_val, bool) else None,
                "timeout_seconds": float(timeout_val)
                if isinstance(timeout_val, (int, float)) and not isinstance(timeout_val, bool)
                else None,
                "join_id": join_id_val,
                "expected_branches": exp_branches_val
                if isinstance(exp_branches_val, int)
                else None,
                "source_line": stmt.lineno,
            }

        elif method == "set_entry_point" and stmt.args:
            target = _extract_const_str(stmt.args[0])
            if target:
                entry = target

        elif method == "set_finish_point" and stmt.args:
            target = _extract_const_str(stmt.args[0])
            if target:
                explicit_finish.add(target)

        elif method == "add_edge" and len(stmt.args) >= 2:
            src = _extract_const_str(stmt.args[0])
            dst = _extract_const_str(stmt.args[1])
            if not src or not dst:
                continue
            if src in START_SENTINELS:
                entry = dst
                continue
            if dst in END_SENTINELS:
                explicit_finish.add(src)
                continue
            kind_str = _extract_const_str(kw_map["kind"]) if "kind" in kw_map else None
            edge_kind = _parse_edge_kind(kind_str, src, dst)
            cond = _extract_const_str(kw_map["condition"]) if "condition" in kw_map else None
            max_iter = (
                _extract_literal(kw_map["max_iterations"]) if "max_iterations" in kw_map else None
            )
            branch = _extract_const_str(kw_map["branch"]) if "branch" in kw_map else None
            edges.append(
                EdgeSpec(
                    source=src,
                    target=dst,
                    kind=edge_kind,
                    condition=cond,
                    max_iterations=max_iter if isinstance(max_iter, int) else None,
                    branch=branch,
                    source_line=stmt.lineno,
                )
            )

        elif method == "add_conditional_edges" and len(stmt.args) >= 2:
            src = _extract_const_str(stmt.args[0])
            if not src:
                continue
            router_fn_name = stmt.args[1].id if isinstance(stmt.args[1], ast.Name) else None
            path_map_node = stmt.args[2] if len(stmt.args) >= 3 else kw_map.get("path_map")
            max_iter = (
                _extract_literal(kw_map["max_iterations"]) if "max_iterations" in kw_map else None
            )

            if isinstance(path_map_node, ast.Dict):
                for k_node, v_node in zip(path_map_node.keys, path_map_node.values, strict=True):
                    label = _extract_const_str(k_node) if k_node is not None else None
                    dst = _extract_const_str(v_node)
                    if not dst:
                        continue
                    if dst in END_SENTINELS:
                        explicit_finish.add(src)
                        continue
                    edges.append(
                        EdgeSpec(
                            source=src,
                            target=dst,
                            kind=_classify_branch_kind(label, dst),
                            condition=label,
                            max_iterations=max_iter if isinstance(max_iter, int) else None,
                            source_line=stmt.lineno,
                        )
                    )
            elif isinstance(path_map_node, (ast.List, ast.Tuple)):
                for elem in path_map_node.elts:
                    dst = _extract_const_str(elem)
                    if not dst:
                        continue
                    if dst in END_SENTINELS:
                        explicit_finish.add(src)
                        continue
                    edges.append(
                        EdgeSpec(
                            source=src,
                            target=dst,
                            kind=_classify_branch_kind(None, dst),
                            max_iterations=max_iter if isinstance(max_iter, int) else None,
                            source_line=stmt.lineno,
                        )
                    )
            elif router_fn_name and router_fn_name in functions:
                send_targets = _infer_send_targets(functions[router_fn_name])
                for dst in send_targets:
                    edges.append(
                        EdgeSpec(
                            source=src,
                            target=dst,
                            kind=EdgeKind.PARALLEL,
                            branch=dst,
                            source_line=stmt.lineno,
                        )
                    )

        elif method == "add_parallel_edges" and len(stmt.args) >= 2:
            src = _extract_const_str(stmt.args[0])
            targets = _extract_literal(stmt.args[1])
            join_target = _extract_const_str(kw_map["join"]) if "join" in kw_map else None
            if src and isinstance(targets, (list, tuple)):
                if src in nodes_map:
                    nodes_map[src]["kind"] = NodeKind.FAN_OUT
                    if join_target:
                        nodes_map[src]["join_id"] = join_target
                for target in targets:
                    if isinstance(target, str):
                        edges.append(
                            EdgeSpec(
                                source=src,
                                target=target,
                                kind=EdgeKind.PARALLEL,
                                branch=target,
                                source_line=stmt.lineno,
                            )
                        )

    if not nodes_map:
        raise ParseError(
            "No workflow nodes found in Python AST. Define WORKFLOW = {...} or use "
            "StateGraph/WorkflowGraph add_node(...) calls."
        )

    if entry is None:
        entry = next(iter(nodes_map))

    nodes: dict[str, NodeSpec] = {}
    for node_id, info in nodes_map.items():
        is_term = bool(info["terminal"]) or (node_id in explicit_finish)
        nodes[node_id] = NodeSpec(
            id=node_id,
            kind=info["kind"],
            terminal=is_term,
            reads=info["reads"],
            writes=info["writes"],
            max_iterations=info["max_iterations"],
            requires_fallback=info["requires_fallback"],
            timeout_seconds=info["timeout_seconds"],
            join_id=info["join_id"],
            expected_branches=info["expected_branches"],
            source_line=info["source_line"],
        )

    return WorkflowGraph(
        name=workflow_name,
        entry=entry,
        nodes=nodes,
        edges=edges,
        state_schema=state_schema,
        initial_state=initial_state,
        source_path=source_path,
        source_format="python",
    )
