"""Command-line interface for lazy-wiki."""

import argparse
from importlib.metadata import version
from pathlib import Path

from . import server, wiki_cli


def main(argv=None):
    parser = argparse.ArgumentParser(prog="lwiki", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('lazy-wiki')}")
    parser.add_argument("--root", help="override LAZY_WIKI_ROOT (default: a workspace directory under ~/.lazy-wiki)")
    commands = parser.add_subparsers(dest="command", required=True)
    wiki_cli.add_commands(commands)
    server.add_options(commands.add_parser("serve", help="start the local wiki server"))
    commands.add_parser("page-format", help="print the Markdown authoring rules")
    commands.add_parser("codex-status", help="run the Codex status-line MCP provider")
    args = parser.parse_args(argv)
    if args.command == "serve":
        server.serve(args)
    elif args.command == "page-format":
        print(Path(__file__).with_name("page-format.md").read_text(encoding="utf-8"), end="")
    elif args.command == "codex-status":
        from .codex_status import main as codex_status

        if args.root is not None:
            parser.error("set LAZY_WIKI_ROOT to override storage for codex-status")
        codex_status()
    else:
        wiki_cli.run(args)
