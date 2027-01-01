"""invoice-agent demo | serve | check FILE | mcp | eval"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="invoice-agent", description="Reads and checks UAE supplier invoices.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("demo", "try it with invented data"), ("serve", "run it with your REVIEWERS")):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--host", default="127.0.0.1")
        sub.add_argument("--port", type=int, default=8000)
    sub = commands.add_parser("check", help="check one file and print the result")
    sub.add_argument("file", type=Path)
    sub.add_argument("--model")
    commands.add_parser("mcp", help="run the MCP server over stdio")
    sub = commands.add_parser("eval", help="measure accuracy on the labelled invoices")
    sub.add_argument("--model")
    sub.add_argument("--limit", type=int, help="only the first N invoices")
    sub.add_argument("--save", type=Path, help="write the full results to this file")
    sub.add_argument("--gate", action="store_true", help="fail when a score is below the agreed limit")
    args = parser.parse_args(argv)

    if args.command in ("demo", "serve"):
        import uvicorn

        from .api import create_app

        app = create_app(demo=args.command == "demo" or os.environ.get("DEMO") == "1")
        uvicorn.run(app, host=args.host, port=args.port)
        return 0
    if args.command == "mcp":
        from .mcp_server import main as run_mcp

        run_mcp()
        return 0
    if args.command == "check":
        return _check(args.file, args.model)
    from .evaluate import run

    return run(args.model, args.limit, args.save, args.gate)


def _check(path: Path, model: str | None) -> int:
    from .agent import process
    from .llm import make_model
    from .readers import UnreadableDocument
    from .store import Store

    store = Store()
    store.seed()
    try:
        result = process(store, make_model(model), path.name, path.read_bytes())
    except (OSError, UnreadableDocument) as err:
        print(err, file=sys.stderr)
        return 2
    print(f"{result.route.value.upper()}  {result.invoice.supplier_name}  {result.invoice.total}\n")
    for c in result.checks:
        print(f"  {c.level.value:6}  {c.title}" + (f": {c.detail}" if c.level != "pass" else ""))
    print(f"\n{result.report.summary}")
    for step in result.report.next_steps:
        print(f"  - {step}")
    return 0 if result.route == "ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
