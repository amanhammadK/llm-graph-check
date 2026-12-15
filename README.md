# llm-graph-check

Static DAG and state-machine verifier for AI agent workflows. `llm-graph-check` parses declarative workflow specifications (JSON, TOML, or Python AST builder scripts without executing user code) and verifies structural soundness, loop termination bounds, shared-state dataflow, fallback coverage, and parallel fan-out/join topology before deployment.

Zero third-party runtime dependencies. Runs on Python 3.10+ using only the standard library.

## Architecture

```
  Workflow Spec (.json / .toml / .py AST)
                    |
                    v
            +---------------+
            |    Parsers    |  (JSON, TOML 3.10+ compat, safe Python AST)
            +---------------+
                    |
                    v
          +-------------------+
          |   WorkflowGraph   |  (Nodes, Edges, State Schema, Initial State)
          +-------------------+
                    |
        +-----------+-----------+
        |                       |
        v                       v
+---------------+      +------------------+
|   Verifier    |      | Diagram Exporter |
|  - Tarjan SCC |      |  - Mermaid TD    |
|  - Dataflow   |      |  - Graphviz DOT  |
|  - Fanout/Join|      |  - Diagnostics   |
|  - Fallbacks  |      +------------------+
+---------------+
        |
        v
  Text / JSON Report (exit 0 pass, 1 fail, 2 parse error)
```

## Checks Implemented

| Rule | Default Severity | Description |
| --- | --- | --- |
| `LGC001` | error | Missing entry node or edge referencing undefined node (with closest-match typo hint) |
| `LGC002` | warning | Duplicate edge definition |
| `LGC010` | error | Unreachable node not connected from workflow entry |
| `LGC020` | error | Dead-end non-terminal node with no outgoing edges |
| `LGC021` | warning | Reachable node that cannot reach any terminal state |
| `LGC030` | error | Unbounded cycle with no exit edge or terminal state (Tarjan SCC) |
| `LGC031` | error | Cycle with exit path but missing `max_iterations` guard (residual SCC check) |
| `LGC032` | error | Invalid `max_iterations` value (`<= 0`) |
| `LGC040` | error | Undeclared state schema key read/write with Levenshtein typo suggestion |
| `LGC041` | error | State key read before being written on any reachable path |
| `LGC042` | warning | State key may be read before write on at least one path (includes witness path) |
| `LGC050` | warning | Missing error/fallback edge on fallible (`llm` or `tool`) node |
| `LGC051` | warning | Missing timeout/fallback edge on node with `timeout_seconds` configured |
| `LGC060` | warning | Fan-out node defines fewer than 2 parallel branches |
| `LGC061` | error | Fan-out `join_id` points to a missing or non-join node |
| `LGC062` | error | Parallel fan-out branch misses or bypasses its join node |
| `LGC063` | error | Join node incoming branch count does not match `expected_branches` (or `< 2`) |

## Installation

```bash
pip install git+https://github.com/amanhammadK/llm-graph-check.git
```

For local development:

```bash
git clone https://github.com/amanhammadK/llm-graph-check.git
cd llm-graph-check
pip install -e ".[dev]"
```

## Usage

### Verify a workflow

```bash
llm-graph-check check examples/research_agent.json
```

Sample output:

```text
llm-graph-check: PASS (parallel_research_agent [json])
Source: examples/research_agent.json
Graph: 8 nodes, 11 edges, 1 cycle(s), 1 verified fan-out pair(s)
Diagnostics: 0 errors, 0 warnings
```

### Verify a Python LangGraph-style module statically (no code execution)

```bash
llm-graph-check check examples/support_agent.py --strict
```

### Emit structured JSON diagnostics in CI

```bash
llm-graph-check check workflow.toml --output json --strict-fallbacks
```

Sample failure output (text mode):

```text
llm-graph-check: FAIL (triage_agent [json])
Source: triage_agent.json
Graph: 5 nodes, 5 edges, 1 cycle(s), 0 verified fan-out pair(s)

  ERROR   [LGC031] Cycle [critique, draft] has an exit path but no max_iterations guard.
          hint: Set max_iterations on a node or back-edge in [critique, draft].
  ERROR   [LGC040] Node 'critique' reads undeclared state key 'drft_text'.
          hint: Did you mean 'draft_text'?
  WARNING [LGC050] Fallible llm node 'draft' has no error or fallback edge.
          hint: Add an outgoing edge with kind='error' or kind='fallback' from 'draft'.

Summary: 2 error(s), 1 warning(s), 0 info
```

### Export Mermaid or Graphviz DOT diagrams

```bash
llm-graph-check export examples/research_agent.json --to mermaid --annotate
llm-graph-check export examples/research_agent.json --to dot --annotate --out graph.dot
```

## CLI Reference

| Command | Flags | Description |
| --- | --- | --- |
| `llm-graph-check check <path>` | `--format auto\|json\|toml\|python`, `--output text\|json`, `--strict`, `--strict-fallbacks`, `--disable RULE`, `--out FILE` | Run static verification. Exits `0` on pass, `1` on failed checks, `2` on parse/IO errors. |
| `llm-graph-check export <path>` | `--to mermaid\|dot`, `--format ...`, `--annotate`, `--strict-fallbacks`, `--out FILE` | Render Mermaid or Graphviz DOT diagram, optionally highlighting diagnostic findings. |
| `llm-graph-check inspect <path>` | `--format ...`, `--output text\|json` | Print the normalized workflow graph IR (nodes, edges, inferred reads/writes, state schema). |
| `llm-graph-check rules` | `--output text\|json` | List all built-in rule IDs and default severities. |

## Python API

```python
from llm_graph_check import AnalyzerConfig, export_mermaid, load_graph_file, verify_graph

graph = load_graph_file("examples/research_agent.json")
report = verify_graph(graph, AnalyzerConfig(strict_fallbacks=True))

if not report.passed():
    for diag in report.diagnostics:
        print(diag.rule_id, diag.severity.value, diag.message)

diagram = export_mermaid(graph, report=report)
```

## Development

```bash
ruff format --check src tests
ruff check src tests
pytest -q
```

## License

MIT License. Copyright (c) 2026 Aman Hammad.
