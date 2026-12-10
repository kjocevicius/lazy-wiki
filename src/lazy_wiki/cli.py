"""The `lwiki` command: the package's only entry point.

Every subcommand and option is declared here; each subcommand's handler
lives in the module that does the work.
"""

import argparse
import os
from importlib.metadata import version
from pathlib import Path

from . import agent_setup, codex_status, page_commands, server
from .acp_writer import COMMANDS


def print_page_format(_args):
    print(Path(__file__).with_name("page-format.md").read_text(encoding="utf-8"), end="")


def print_skill(args):
    path = agent_setup.BUNDLE / "skills" / "lazy-wiki" / "SKILL.md" if args.stub else (
        Path(__file__).parent / "skill" / f"{args.host or 'body'}.md")
    print(path.read_text(encoding="utf-8"), end="")


def run_codex_status(args):
    if args.root is not None:
        raise SystemExit("lwiki: set LAZY_WIKI_ROOT to override storage for codex-status")
    codex_status.run()


def build_parser():
    parser = argparse.ArgumentParser(prog="lwiki", description="Local, on-demand repository wikis.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('lazy-wiki')}")
    root_help = "override LAZY_WIKI_ROOT (default: a workspace directory under ~/.lazy-wiki)"
    parser.add_argument("--root", help=root_help)
    # Lets --root also follow the subcommand without clobbering a value given before it.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=argparse.SUPPRESS, help=root_help)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, run, help):
        sub = commands.add_parser(name, parents=[common], help=help)
        sub.set_defaults(run=run)
        return sub

    command("list", page_commands.list_topics, "list local topics and titles")
    command("prepare", page_commands.prepare, "validate storage before the first write").add_argument("topic")
    resolve = command("resolve", page_commands.resolve, "validate a browser or pasted request")
    resolve.add_argument("request")
    resolve.add_argument("--edit", action="store_true", help="create a temporary editable copy of an existing page")
    publish = command("publish", page_commands.publish_draft, "validate and publish a Markdown draft")
    publish.add_argument("path")
    publish.add_argument("draft")
    publish.add_argument("--revision", help="revision returned by resolve for an existing page")
    publish.add_argument("--commit", help="research commit returned by prepare or resolve")
    status = command("status", page_commands.status, "check that the local server is ready")
    status.add_argument("topic", nargs="?", default="")
    status.add_argument("--pid", type=int, help="require the just-started PID")
    status.add_argument("--wait", type=int, default=0, help="maximum seconds to wait")
    command("resume", page_commands.resume, "locate notes, live servers, and possibly stale pages").add_argument("topic")
    search = command("search", page_commands.search, "search saved pages (default: this repo's wiki)")
    search.add_argument("query")
    scope = search.add_mutually_exclusive_group()
    scope.add_argument("--topic", help="search only this topic")
    scope.add_argument("--all", action="store_true", help="also search this repo's worktree wikis")

    serve = command("serve", server.serve, "start the local wiki server")
    serve.add_argument("--port", type=int, default=0, help="0 picks a free port")
    serve.add_argument("--topic", help="topic to open in the browser on startup (default: the topic list)")
    serve.add_argument("--no-open", action="store_true", default=bool(os.environ.get("LAZY_WIKI_NO_OPEN")),
                       help="don't open a browser (also set by env LAZY_WIKI_NO_OPEN)")
    serve.add_argument("--notify-stdout", action="store_true",
                       help="print requests to stdout; only when the harness watches it (omp service notify)")
    serve.add_argument("--stream-stdin", action="store_true", help=argparse.SUPPRESS)
    serve.add_argument("--host", "--agent", dest="host", choices=server.AGENT_NAMES,
                       help="identify the host in the toolbar")
    acp = serve.add_mutually_exclusive_group()
    acp.add_argument("--acp", choices=COMMANDS, help="start an ACP agent for missing wiki pages")
    acp.add_argument("--acp-command", help="override the ACP launch command, with arguments")
    serve.add_argument("--acp-completion-only", action="store_true",
                       help="wait for the agent to write a staged page instead of streaming its reply")

    command("page-format", print_page_format, "print the Markdown authoring rules")
    skill = command("skill", print_skill, "print the agent skill instructions")
    skill.add_argument("host", nargs="?", choices=("claude", "codex", "omp"), help="print host-specific notes")
    skill.add_argument("--stub", action="store_true", help="print the SKILL.md stub to install in an agent's skills dir")
    command("codex-status", run_codex_status, "run the Codex status-line MCP provider")
    setup = command("setup", agent_setup.setup, "install or update agent integrations")
    setup.add_argument("agents", nargs="+", choices=tuple(agent_setup.SETUP), metavar="AGENT",
                       help=f"one or more of: {', '.join(agent_setup.SETUP)}")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.run(args)
