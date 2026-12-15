"""Allow running the package via ``python -m llm_graph_check``."""

from __future__ import annotations

import sys

from llm_graph_check.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
