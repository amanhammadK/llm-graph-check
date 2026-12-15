"""Static DAG and state-machine verification engine for AI agent workflows."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from llm_graph_check.models import (
    ERROR_HANDLING_EDGE_KINDS,
    FALLIBLE_NODE_KINDS,
    TIMEOUT_HANDLING_EDGE_KINDS,
    Diagnostic,
    EdgeKind,
    EdgeSpec,
    NodeKind,
    Severity,
    VerificationReport,
    WorkflowGraph,
)


@dataclass(frozen=True)
class RuleInfo:
    """Metadata describing a built-in verification rule."""

    rule_id: str
    default_severity: Severity
    summary: str


RULE_CATALOG: tuple[RuleInfo, ...] = (
    RuleInfo("LGC001", Severity.ERROR, "Missing entry node or edge referencing undefined node"),
    RuleInfo("LGC002", Severity.WARNING, "Duplicate edge definition"),
    RuleInfo("LGC010", Severity.ERROR, "Unreachable node not connected from workflow entry"),
    RuleInfo("LGC020", Severity.ERROR, "Dead-end non-terminal node with no outgoing edges"),
    RuleInfo("LGC021", Severity.WARNING, "Reachable node cannot reach any terminal state"),
    RuleInfo("LGC030", Severity.ERROR, "Unbounded cycle with no exit path"),
    RuleInfo("LGC031", Severity.ERROR, "Unbounded cycle missing max_iterations guard"),
    RuleInfo("LGC032", Severity.ERROR, "Invalid max_iterations value (must be >= 1)"),
    RuleInfo("LGC040", Severity.ERROR, "Undeclared state schema key (possible typo)"),
    RuleInfo("LGC041", Severity.ERROR, "State key read before being written on any path"),
    RuleInfo("LGC042", Severity.WARNING, "State key may be read before write on some path"),
    RuleInfo("LGC050", Severity.WARNING, "Missing error/fallback edge on fallible node"),
    RuleInfo(
        "LGC051", Severity.WARNING, "Missing timeout/fallback edge on timeout-configured node"
    ),
    RuleInfo("LGC060", Severity.WARNING, "Fan-out node defines fewer than 2 parallel branches"),
    RuleInfo("LGC061", Severity.ERROR, "Fan-out join_id references missing or non-join node"),
    RuleInfo("LGC062", Severity.ERROR, "Parallel fan-out branch does not converge at join node"),
    RuleInfo("LGC063", Severity.ERROR, "Join node incoming branch count mismatch"),
)


@dataclass(frozen=True)
class AnalyzerConfig:
    """Configuration options controlling verification policies."""

    strict_fallbacks: bool = False
    disabled_rules: frozenset[str] = field(default_factory=frozenset)


def _levenshtein(left: str, right: str) -> int:
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    prev = list(range(len(right) + 1))
    for i, lch in enumerate(left, start=1):
        curr = [i]
        for j, rch in enumerate(right, start=1):
            cost = 0 if lch == rch else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _closest_match(target: str, candidates: set[str] | list[str]) -> str | None:
    best_candidate: str | None = None
    best_dist: int | None = None
    max_dist = max(2, len(target) // 3)
    target_lower = target.lower()

    for candidate in sorted(set(candidates)):
        if candidate == target:
            continue
        dist = _levenshtein(target_lower, candidate.lower())
        if dist <= max_dist and (best_dist is None or dist < best_dist):
            best_dist = dist
            best_candidate = candidate
    return best_candidate


def _tarjan_sccs(nodes: set[str], edges: list[EdgeSpec]) -> list[list[str]]:
    """Compute strongly connected components using Tarjan's linear-time algorithm."""
    adj: dict[str, list[str]] = {n: [] for n in nodes}
    for edge in edges:
        if edge.source in nodes and edge.target in nodes:
            adj[edge.source].append(edge.target)

    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    sccs: list[list[str]] = []

    def strongconnect(start: str) -> None:
        nonlocal index_counter
        # Iterative Tarjan to avoid Python recursion limits on deep graphs
        call_stack: list[tuple[str, int]] = [(start, 0)]
        indices[start] = index_counter
        lowlink[start] = index_counter
        index_counter += 1
        stack.append(start)
        on_stack.add(start)

        while call_stack:
            v, neighbor_idx = call_stack[-1]
            neighbors = adj[v]
            if neighbor_idx < len(neighbors):
                call_stack[-1] = (v, neighbor_idx + 1)
                w = neighbors[neighbor_idx]
                if w not in indices:
                    indices[w] = index_counter
                    lowlink[w] = index_counter
                    index_counter += 1
                    stack.append(w)
                    on_stack.add(w)
                    call_stack.append((w, 0))
                elif w in on_stack:
                    lowlink[v] = min(lowlink[v], indices[w])
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    lowlink[parent] = min(lowlink[parent], lowlink[v])
                if lowlink[v] == indices[v]:
                    component: list[str] = []
                    while True:
                        member = stack.pop()
                        on_stack.remove(member)
                        component.append(member)
                        if member == v:
                            break
                    sccs.append(sorted(component))

    for node_id in sorted(nodes):
        if node_id not in indices:
            strongconnect(node_id)
    return sccs


def _is_cyclic_scc(component: list[str], edges: list[EdgeSpec]) -> bool:
    if len(component) > 1:
        return True
    if len(component) == 1:
        only = component[0]
        return any(edge.source == only and edge.target == only for edge in edges)
    return False


def _bfs_reachable(start: str, adj: dict[str, list[str]]) -> set[str]:
    if start not in adj:
        return set()
    visited: set[str] = {start}
    queue: deque[str] = deque([start])
    while queue:
        curr = queue.popleft()
        for nxt in adj.get(curr, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return visited


def _reverse_reachable(starts: set[str], rev_adj: dict[str, list[str]]) -> set[str]:
    visited = set(starts)
    queue: deque[str] = deque(starts)
    while queue:
        curr = queue.popleft()
        for prev in rev_adj.get(curr, ()):
            if prev not in visited:
                visited.add(prev)
                queue.append(prev)
    return visited


def _find_missing_write_witness(
    graph: WorkflowGraph,
    target_node: str,
    key: str,
    adj: dict[str, list[str]],
) -> list[str] | None:
    """Return a shortest path from entry to target_node that never writes key before target_node."""
    if graph.entry not in graph.nodes:
        return None
    queue: deque[list[str]] = deque([[graph.entry]])
    visited: set[str] = {graph.entry}
    while queue:
        path = queue.popleft()
        curr = path[-1]
        if curr == target_node:
            return path
        if key in graph.nodes[curr].writes:
            continue
        for nxt in adj.get(curr, ()):
            if nxt == target_node:
                return [*path, nxt]
            if nxt not in visited:
                visited.add(nxt)
                queue.append([*path, nxt])
    return None


def verify_graph(
    graph: WorkflowGraph,
    config: AnalyzerConfig | None = None,
) -> VerificationReport:
    """Run all static checks against a WorkflowGraph and return a VerificationReport."""
    cfg = config or AnalyzerConfig()
    disabled = {rule.upper() for rule in cfg.disabled_rules}
    diagnostics: list[Diagnostic] = []

    def emit(diag: Diagnostic) -> None:
        if diag.rule_id.upper() not in disabled:
            diagnostics.append(diag)

    node_ids = set(graph.nodes)

    # 1. Structural integrity: entry node, edge endpoints, duplicate edges, invalid max_iterations
    if graph.entry not in graph.nodes:
        suggestion = _closest_match(graph.entry, node_ids)
        emit(
            Diagnostic(
                rule_id="LGC001",
                severity=Severity.ERROR,
                message=f"Entry node {graph.entry!r} is not defined in workflow nodes.",
                node_ids=(graph.entry,),
                suggestion=f"Did you mean {suggestion!r}?" if suggestion else None,
            )
        )

    valid_edges: list[EdgeSpec] = []
    seen_edges: set[tuple[str, str, EdgeKind, str | None]] = set()
    for edge in graph.edges:
        missing_endpoints = False
        if edge.source not in graph.nodes:
            missing_endpoints = True
            suggestion = _closest_match(edge.source, node_ids)
            emit(
                Diagnostic(
                    rule_id="LGC001",
                    severity=Severity.ERROR,
                    message=(
                        f"Edge source {edge.source!r} (to {edge.target!r}) is not a defined node."
                    ),
                    edge=(edge.source, edge.target),
                    line=edge.source_line,
                    suggestion=f"Did you mean {suggestion!r}?" if suggestion else None,
                )
            )
        if edge.target not in graph.nodes:
            missing_endpoints = True
            suggestion = _closest_match(edge.target, node_ids)
            emit(
                Diagnostic(
                    rule_id="LGC001",
                    severity=Severity.ERROR,
                    message=(
                        f"Edge target {edge.target!r} (from {edge.source!r}) is not a defined node."
                    ),
                    edge=(edge.source, edge.target),
                    line=edge.source_line,
                    suggestion=f"Did you mean {suggestion!r}?" if suggestion else None,
                )
            )
        if not missing_endpoints:
            valid_edges.append(edge)
            sig = (edge.source, edge.target, edge.kind, edge.condition)
            if sig in seen_edges:
                emit(
                    Diagnostic(
                        rule_id="LGC002",
                        severity=Severity.WARNING,
                        message=(
                            f"Duplicate {edge.kind.value} edge {edge.source!r} -> {edge.target!r}."
                        ),
                        node_ids=(edge.source, edge.target),
                        edge=(edge.source, edge.target),
                        line=edge.source_line,
                    )
                )
            seen_edges.add(sig)

        if edge.max_iterations is not None and edge.max_iterations <= 0:
            emit(
                Diagnostic(
                    rule_id="LGC032",
                    severity=Severity.ERROR,
                    message=(
                        f"Edge {edge.source!r} -> {edge.target!r} has invalid "
                        f"max_iterations={edge.max_iterations}; must be >= 1."
                    ),
                    edge=(edge.source, edge.target),
                    line=edge.source_line,
                )
            )

    for spec in graph.nodes.values():
        if spec.max_iterations is not None and spec.max_iterations <= 0:
            emit(
                Diagnostic(
                    rule_id="LGC032",
                    severity=Severity.ERROR,
                    message=(
                        f"Node {spec.id!r} has invalid max_iterations={spec.max_iterations}; "
                        "must be >= 1."
                    ),
                    node_ids=(spec.id,),
                    line=spec.source_line,
                )
            )

    adj = graph.adjacency()
    rev_adj = graph.reverse_adjacency()
    reachable = _bfs_reachable(graph.entry, adj) if graph.entry in graph.nodes else set()

    # 2. Unreachable nodes
    for node_id in sorted(node_ids - reachable):
        spec = graph.nodes[node_id]
        emit(
            Diagnostic(
                rule_id="LGC010",
                severity=Severity.ERROR,
                message=f"Node {node_id!r} is unreachable from entry node {graph.entry!r}.",
                node_ids=(node_id,),
                line=spec.source_line,
                suggestion=f"Add a path from {graph.entry!r} to {node_id!r} or remove the node.",
            )
        )

    # 3. Dead-end non-terminal states and non-terminating nodes
    terminal_ids = graph.terminal_nodes()
    can_reach_terminal = _reverse_reachable(terminal_ids, rev_adj)
    dead_ends: set[str] = set()

    for node_id in sorted(reachable):
        spec = graph.nodes[node_id]
        outgoing_targets = adj.get(node_id, [])
        if not spec.is_terminal and not outgoing_targets:
            dead_ends.add(node_id)
            emit(
                Diagnostic(
                    rule_id="LGC020",
                    severity=Severity.ERROR,
                    message=(
                        f"Non-terminal node {node_id!r} is a dead end with no outgoing edges."
                    ),
                    node_ids=(node_id,),
                    line=spec.source_line,
                    suggestion=(
                        f"Mark {node_id!r} with terminal=true or add an outgoing transition."
                    ),
                )
            )

    # 4. Cycle detection (Tarjan's SCC + residual unguarded cycle check)
    all_sccs = _tarjan_sccs(node_ids, valid_edges)
    cyclic_sccs = [scc for scc in all_sccs if _is_cyclic_scc(scc, valid_edges)]
    cycle_trap_nodes: set[str] = set()

    for scc in cyclic_sccs:
        scc_set = set(scc)
        internal_edges = [
            edge for edge in valid_edges if edge.source in scc_set and edge.target in scc_set
        ]
        exit_edges = [
            edge for edge in valid_edges if edge.source in scc_set and edge.target not in scc_set
        ]
        has_terminal = any(graph.nodes[nid].is_terminal for nid in scc)

        if not exit_edges and not has_terminal:
            cycle_trap_nodes.update(scc_set)
            emit(
                Diagnostic(
                    rule_id="LGC030",
                    severity=Severity.ERROR,
                    message=(
                        f"Unbounded cycle [{', '.join(scc)}] has no exit edge or terminal state."
                    ),
                    node_ids=tuple(scc),
                    suggestion=(
                        "Add a conditional exit edge leaving the cycle and set max_iterations."
                    ),
                    details={"cycle_nodes": scc, "reachable": bool(scc_set & reachable)},
                )
            )
            continue

        # Check whether every cycle within this SCC passes through at least one
        # positive max_iterations guard on a node or edge.
        unguarded_nodes = {
            nid
            for nid in scc_set
            if graph.nodes[nid].max_iterations is None or graph.nodes[nid].max_iterations <= 0
        }
        unguarded_edges = [
            edge
            for edge in internal_edges
            if edge.source in unguarded_nodes
            and edge.target in unguarded_nodes
            and (edge.max_iterations is None or edge.max_iterations <= 0)
        ]
        residual_sccs = _tarjan_sccs(unguarded_nodes, unguarded_edges)
        unguarded_cycles = [comp for comp in residual_sccs if _is_cyclic_scc(comp, unguarded_edges)]
        for ucycle in unguarded_cycles:
            emit(
                Diagnostic(
                    rule_id="LGC031",
                    severity=Severity.ERROR,
                    message=(
                        f"Cycle [{', '.join(ucycle)}] has an exit path but no max_iterations guard."
                    ),
                    node_ids=tuple(ucycle),
                    suggestion=(
                        f"Set max_iterations on a node or back-edge in [{', '.join(ucycle)}]."
                    ),
                    details={
                        "cycle_nodes": ucycle,
                        "exit_targets": sorted({e.target for e in exit_edges}),
                    },
                )
            )

    # Report reachable non-dead-end, non-trap nodes that still cannot reach any terminal state
    for node_id in sorted(reachable):
        if node_id in dead_ends or node_id in cycle_trap_nodes:
            continue
        if node_id not in can_reach_terminal:
            spec = graph.nodes[node_id]
            emit(
                Diagnostic(
                    rule_id="LGC021",
                    severity=Severity.WARNING,
                    message=(f"Node {node_id!r} cannot reach any terminal state in the workflow."),
                    node_ids=(node_id,),
                    line=spec.source_line,
                    suggestion="Ensure a path leads to a node marked terminal=true.",
                )
            )

    # 5. State schema validation & forward dataflow analysis (must-write / may-write)
    declared_keys = set(graph.state_schema.keys())
    all_written_keys: set[str] = set(graph.initial_state)
    for field_name, field_spec in graph.state_schema.items():
        if field_spec.default_provided:
            all_written_keys.add(field_name)
    for spec in graph.nodes.values():
        all_written_keys.update(spec.writes)

    if declared_keys:
        for init_key in sorted(graph.initial_state - declared_keys):
            suggestion = _closest_match(init_key, declared_keys)
            emit(
                Diagnostic(
                    rule_id="LGC040",
                    severity=Severity.ERROR,
                    message=f"initial_state key {init_key!r} is not declared in state_schema.",
                    suggestion=f"Did you mean {suggestion!r}?" if suggestion else None,
                    details={"key": init_key, "context": "initial_state"},
                )
            )

        for node_id in sorted(graph.nodes):
            spec = graph.nodes[node_id]
            for key in spec.reads:
                if key not in declared_keys:
                    suggestion = _closest_match(key, declared_keys)
                    emit(
                        Diagnostic(
                            rule_id="LGC040",
                            severity=Severity.ERROR,
                            message=(f"Node {node_id!r} reads undeclared state key {key!r}."),
                            node_ids=(node_id,),
                            line=spec.source_line,
                            suggestion=f"Did you mean {suggestion!r}?" if suggestion else None,
                            details={"key": key, "access": "read"},
                        )
                    )
            for key in spec.writes:
                if key not in declared_keys:
                    suggestion = _closest_match(key, declared_keys)
                    emit(
                        Diagnostic(
                            rule_id="LGC040",
                            severity=Severity.ERROR,
                            message=(f"Node {node_id!r} writes undeclared state key {key!r}."),
                            node_ids=(node_id,),
                            line=spec.source_line,
                            suggestion=f"Did you mean {suggestion!r}?" if suggestion else None,
                            details={"key": key, "access": "write"},
                        )
                    )

    if graph.entry in graph.nodes and reachable:
        seed_keys = set(graph.initial_state) | {
            key for key, spec in graph.state_schema.items() if spec.default_provided
        }
        universe_keys = set(seed_keys) | set(declared_keys)
        for nid in reachable:
            universe_keys.update(graph.nodes[nid].reads)
            universe_keys.update(graph.nodes[nid].writes)

        reachable_preds: dict[str, list[str]] = {
            nid: [p for p in rev_adj.get(nid, ()) if p in reachable] for nid in reachable
        }

        must_in: dict[str, set[str]] = {
            nid: (set(seed_keys) if nid == graph.entry else set(universe_keys)) for nid in reachable
        }
        may_in: dict[str, set[str]] = {
            nid: (set(seed_keys) if nid == graph.entry else set()) for nid in reachable
        }

        join_post_reachable: dict[str, set[str]] = {
            nid: _bfs_reachable(nid, adj)
            for nid in reachable
            if graph.nodes[nid].kind == NodeKind.JOIN
        }

        changed = True
        while changed:
            changed = False
            for nid in sorted(reachable):
                if nid == graph.entry:
                    continue
                preds = reachable_preds[nid]
                if not preds:
                    continue
                if graph.nodes[nid].kind == NodeKind.JOIN:
                    post_join = join_post_reachable[nid]
                    fwd_preds = [p for p in preds if p not in post_join]
                    back_preds = [p for p in preds if p in post_join]
                    if fwd_preds:
                        fwd_must = set.union(
                            *(must_in[p] | set(graph.nodes[p].writes) for p in fwd_preds)
                        )
                        if back_preds:
                            back_musts = [
                                must_in[p] | set(graph.nodes[p].writes) for p in back_preds
                            ]
                            new_must = set.intersection(fwd_must, *back_musts)
                        else:
                            new_must = fwd_must
                    else:
                        new_must = set.intersection(
                            *(must_in[p] | set(graph.nodes[p].writes) for p in preds)
                        )
                    new_may = set.union(*(may_in[p] | set(graph.nodes[p].writes) for p in preds))
                else:
                    pred_must_outs = [must_in[p] | set(graph.nodes[p].writes) for p in preds]
                    pred_may_outs = [may_in[p] | set(graph.nodes[p].writes) for p in preds]
                    new_must = set.intersection(*pred_must_outs)
                    new_may = set.union(*pred_may_outs)
                if new_must != must_in[nid]:
                    must_in[nid] = new_must
                    changed = True
                if new_may != may_in[nid]:
                    may_in[nid] = new_may
                    changed = True

        known_key_pool = all_written_keys | declared_keys
        for nid in sorted(reachable):
            spec = graph.nodes[nid]
            for key in spec.reads:
                # Skip duplicate LGC041/LGC042 if already flagged as undeclared schema key
                if declared_keys and key not in declared_keys:
                    continue
                if nid == graph.entry:
                    if key not in seed_keys:
                        suggestion = _closest_match(key, known_key_pool)
                        emit(
                            Diagnostic(
                                rule_id="LGC041",
                                severity=Severity.ERROR,
                                message=(
                                    f"Entry node {nid!r} reads state key {key!r}, which is not "
                                    "provided in initial_state or schema defaults."
                                ),
                                node_ids=(nid,),
                                line=spec.source_line,
                                suggestion=(
                                    f"Did you mean {suggestion!r}? Or add {key!r} to initial_state."
                                    if suggestion
                                    else (
                                        f"Add {key!r} to initial_state or provide a schema default."
                                    )
                                ),
                                details={"key": key},
                            )
                        )
                    continue

                if key not in may_in[nid]:
                    suggestion = _closest_match(key, known_key_pool)
                    emit(
                        Diagnostic(
                            rule_id="LGC041",
                            severity=Severity.ERROR,
                            message=(
                                f"Node {nid!r} reads state key {key!r} before it is written on "
                                "any reachable path."
                            ),
                            node_ids=(nid,),
                            line=spec.source_line,
                            suggestion=(
                                f"Did you mean {suggestion!r}?"
                                if suggestion
                                else f"Write {key!r} in an upstream node or add to initial_state."
                            ),
                            details={"key": key},
                        )
                    )
                elif key not in must_in[nid]:
                    witness = _find_missing_write_witness(graph, nid, key, adj)
                    path_text = " -> ".join(witness) if witness else "an upstream path"
                    emit(
                        Diagnostic(
                            rule_id="LGC042",
                            severity=Severity.WARNING,
                            message=(
                                f"Node {nid!r} may read state key {key!r} before it is written "
                                f"(unwritten along path: {path_text})."
                            ),
                            node_ids=(nid,),
                            line=spec.source_line,
                            suggestion=(
                                f"Ensure all branches reaching {nid!r} write {key!r} or provide "
                                "a default in state_schema."
                            ),
                            details={"key": key, "witness_path": witness or []},
                        )
                    )

    # 6. Missing error/timeout fallback edges
    for nid in sorted(reachable):
        spec = graph.nodes[nid]
        if spec.is_terminal or spec.kind == NodeKind.FALLBACK:
            continue

        outgoing = [edge for edge in valid_edges if edge.source == nid]
        has_error_fallback = any(
            edge.kind in ERROR_HANDLING_EDGE_KINDS
            or graph.nodes[edge.target].kind == NodeKind.FALLBACK
            for edge in outgoing
        )
        has_timeout_fallback = any(
            edge.kind in TIMEOUT_HANDLING_EDGE_KINDS
            or graph.nodes[edge.target].kind == NodeKind.FALLBACK
            for edge in outgoing
        )

        needs_error_fb = spec.requires_fallback is True or (
            spec.requires_fallback is None and spec.kind in FALLIBLE_NODE_KINDS
        )
        if needs_error_fb and not has_error_fallback:
            sev = (
                Severity.ERROR
                if (cfg.strict_fallbacks or spec.requires_fallback is True)
                else Severity.WARNING
            )
            emit(
                Diagnostic(
                    rule_id="LGC050",
                    severity=sev,
                    message=(
                        f"Fallible {spec.kind.value} node {nid!r} has no error or fallback edge."
                    ),
                    node_ids=(nid,),
                    line=spec.source_line,
                    suggestion=(
                        f"Add an outgoing edge with kind='error' or kind='fallback' from {nid!r}."
                    ),
                )
            )

        if spec.timeout_seconds is not None and not has_timeout_fallback:
            sev = Severity.ERROR if cfg.strict_fallbacks else Severity.WARNING
            emit(
                Diagnostic(
                    rule_id="LGC051",
                    severity=sev,
                    message=(
                        f"Node {nid!r} sets timeout_seconds={spec.timeout_seconds} but has no "
                        "timeout or fallback edge."
                    ),
                    node_ids=(nid,),
                    line=spec.source_line,
                    suggestion=(
                        f"Add an outgoing edge with kind='timeout' or kind='fallback' from {nid!r}."
                    ),
                )
            )

    # 7. Parallel fan-out / join consistency checks
    fan_out_pairs = _check_parallel_fan_out_joins(graph, valid_edges, reachable, emit)

    # Sort diagnostics deterministically: severity (ERROR -> WARNING -> INFO), rule_id, nodes
    sev_rank = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}
    diagnostics.sort(key=lambda d: (sev_rank[d.severity], d.rule_id, d.node_ids, d.message))

    state_keys_referenced: set[str] = set(graph.initial_state)
    for spec in graph.nodes.values():
        state_keys_referenced.update(spec.reads)
        state_keys_referenced.update(spec.writes)

    metrics: dict[str, Any] = {
        "reachable_nodes": len(reachable),
        "unreachable_nodes": len(node_ids - reachable),
        "terminal_nodes": len(terminal_ids),
        "scc_count": len(all_sccs),
        "cycle_count": len(cyclic_sccs),
        "fan_out_pairs": fan_out_pairs,
        "state_keys_declared": len(declared_keys),
        "state_keys_referenced": len(state_keys_referenced),
    }

    return VerificationReport(
        graph_name=graph.name,
        source_path=graph.source_path,
        source_format=graph.source_format,
        node_count=len(graph.nodes),
        edge_count=len(graph.edges),
        diagnostics=diagnostics,
        metrics=metrics,
    )


def _trace_branch_to_joins(
    graph: WorkflowGraph,
    start_node: str,
    valid_edges: list[EdgeSpec],
) -> tuple[set[str], bool]:
    """Trace a parallel branch forward until hitting JOIN node(s) or exiting without a join.

    Returns ``(joins_hit, bypasses_join)``.
    """
    normal_adj: dict[str, list[str]] = {nid: [] for nid in graph.nodes}
    for edge in valid_edges:
        if edge.kind not in {EdgeKind.ERROR, EdgeKind.TIMEOUT, EdgeKind.FALLBACK}:
            normal_adj[edge.source].append(edge.target)

    joins_hit: set[str] = set()
    bypasses_join = False
    visited: set[str] = set()
    queue: deque[str] = deque([start_node])

    while queue:
        curr = queue.popleft()
        if curr in visited:
            continue
        visited.add(curr)
        spec = graph.nodes[curr]
        if spec.kind == NodeKind.JOIN:
            joins_hit.add(curr)
            continue
        outgoing = normal_adj.get(curr, [])
        if spec.is_terminal or not outgoing:
            bypasses_join = True
            continue
        for nxt in outgoing:
            if nxt not in visited:
                queue.append(nxt)

    return joins_hit, bypasses_join


def _check_parallel_fan_out_joins(
    graph: WorkflowGraph,
    valid_edges: list[EdgeSpec],
    reachable: set[str],
    emit: Any,
) -> int:
    fan_out_pairs = 0
    join_nodes = {nid for nid, spec in graph.nodes.items() if spec.kind == NodeKind.JOIN}

    fan_out_nodes: list[str] = []
    for nid in sorted(reachable):
        spec = graph.nodes[nid]
        parallel_out = [e for e in valid_edges if e.source == nid and e.kind == EdgeKind.PARALLEL]
        if spec.kind == NodeKind.FAN_OUT or len(parallel_out) >= 2:
            fan_out_nodes.append(nid)

    for fid in fan_out_nodes:
        fspec = graph.nodes[fid]
        parallel_out = [e for e in valid_edges if e.source == fid and e.kind == EdgeKind.PARALLEL]
        branch_edges = (
            parallel_out
            if parallel_out
            else [
                e
                for e in valid_edges
                if e.source == fid
                and e.kind not in {EdgeKind.ERROR, EdgeKind.TIMEOUT, EdgeKind.FALLBACK}
            ]
        )

        if len(branch_edges) < 2:
            emit(
                Diagnostic(
                    rule_id="LGC060",
                    severity=Severity.WARNING,
                    message=(
                        f"Fan-out node {fid!r} defines only {len(branch_edges)} parallel "
                        "branch(es); expected at least 2."
                    ),
                    node_ids=(fid,),
                    line=fspec.source_line,
                )
            )

        branch_results: list[tuple[EdgeSpec, set[str], bool]] = []
        for edge in branch_edges:
            joins_hit, bypasses = _trace_branch_to_joins(graph, edge.target, valid_edges)
            branch_results.append((edge, joins_hit, bypasses))

        if fspec.join_id is not None:
            if fspec.join_id not in graph.nodes or graph.nodes[fspec.join_id].kind != NodeKind.JOIN:
                emit(
                    Diagnostic(
                        rule_id="LGC061",
                        severity=Severity.ERROR,
                        message=(
                            f"Fan-out node {fid!r} declares join_id={fspec.join_id!r}, which "
                            "does not reference a node with kind='join'."
                        ),
                        node_ids=(fid, fspec.join_id) if fspec.join_id in graph.nodes else (fid,),
                        line=fspec.source_line,
                    )
                )
            else:
                all_converge = True
                for edge, joins_hit, bypasses in branch_results:
                    if fspec.join_id not in joins_hit or bypasses:
                        all_converge = False
                        label = edge.branch or edge.target
                        emit(
                            Diagnostic(
                                rule_id="LGC062",
                                severity=Severity.ERROR,
                                message=(
                                    f"Parallel branch {label!r} from fan-out {fid!r} fails to "
                                    f"converge cleanly at join node {fspec.join_id!r}."
                                ),
                                node_ids=(fid, edge.target, fspec.join_id),
                                edge=(fid, edge.target),
                                line=edge.source_line or fspec.source_line,
                                suggestion=(
                                    f"Route branch {label!r} into {fspec.join_id!r} without "
                                    "bypassing the join."
                                ),
                            )
                        )
                if all_converge and len(branch_edges) >= 2:
                    fan_out_pairs += 1
        else:
            all_joins_seen: set[str] = set()
            for _, joins_hit, _ in branch_results:
                all_joins_seen.update(joins_hit)

            if len(all_joins_seen) > 1:
                emit(
                    Diagnostic(
                        rule_id="LGC062",
                        severity=Severity.ERROR,
                        message=(
                            f"Parallel branches from fan-out {fid!r} diverge into multiple join "
                            f"nodes: {sorted(all_joins_seen)}."
                        ),
                        node_ids=(fid, *sorted(all_joins_seen)),
                        line=fspec.source_line,
                        suggestion="Route all branches of a fan-out to a single join node.",
                    )
                )
            elif len(all_joins_seen) == 1:
                target_join = next(iter(all_joins_seen))
                all_converge = True
                for edge, joins_hit, bypasses in branch_results:
                    if target_join not in joins_hit or bypasses:
                        all_converge = False
                        label = edge.branch or edge.target
                        emit(
                            Diagnostic(
                                rule_id="LGC062",
                                severity=Severity.ERROR,
                                message=(
                                    f"Parallel branch {label!r} from fan-out {fid!r} does not "
                                    f"converge at join node {target_join!r}."
                                ),
                                node_ids=(fid, edge.target, target_join),
                                edge=(fid, edge.target),
                                line=edge.source_line or fspec.source_line,
                            )
                        )
                if all_converge and len(branch_edges) >= 2:
                    fan_out_pairs += 1
            elif len(branch_edges) >= 2:
                emit(
                    Diagnostic(
                        rule_id="LGC062",
                        severity=Severity.ERROR,
                        message=(
                            f"Fan-out node {fid!r} launches {len(branch_edges)} parallel branches "
                            "with no downstream join node."
                        ),
                        node_ids=(fid,),
                        line=fspec.source_line,
                        suggestion="Add a downstream node with kind='join' to merge branches.",
                    )
                )

    adj = graph.adjacency()
    for jid in sorted(join_nodes & reachable):
        jspec = graph.nodes[jid]
        post_join = _bfs_reachable(jid, adj)
        incoming_normal = [
            e
            for e in valid_edges
            if e.target == jid
            and e.source in reachable
            and e.source not in post_join
            and e.kind not in {EdgeKind.ERROR, EdgeKind.TIMEOUT, EdgeKind.FALLBACK}
        ]
        distinct_sources = {e.source for e in incoming_normal}
        actual_branches = len(distinct_sources)

        if jspec.expected_branches is not None:
            if actual_branches != jspec.expected_branches:
                emit(
                    Diagnostic(
                        rule_id="LGC063",
                        severity=Severity.ERROR,
                        message=(
                            f"Join node {jid!r} expects {jspec.expected_branches} incoming "
                            f"branch(es), but receives {actual_branches}."
                        ),
                        node_ids=(jid,),
                        line=jspec.source_line,
                        details={
                            "expected_branches": jspec.expected_branches,
                            "actual_branches": actual_branches,
                            "incoming_sources": sorted(distinct_sources),
                        },
                    )
                )
        elif actual_branches < 2:
            emit(
                Diagnostic(
                    rule_id="LGC063",
                    severity=Severity.ERROR,
                    message=(
                        f"Join node {jid!r} receives only {actual_branches} incoming branch(es); "
                        "expected at least 2."
                    ),
                    node_ids=(jid,),
                    line=jspec.source_line,
                    details={
                        "actual_branches": actual_branches,
                        "incoming_sources": sorted(distinct_sources),
                    },
                )
            )

    return fan_out_pairs
