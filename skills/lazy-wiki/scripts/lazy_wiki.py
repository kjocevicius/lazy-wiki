#!/usr/bin/env python3
"""lazy-wiki: serve agent-written markdown pages; ask the agent to write linked pages that don't exist yet."""

import argparse
import asyncio
import html
import json
import os
import re
import secrets
import shlex
import signal
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import agent
from acp_writer import COMMANDS, DRAFT_LIMIT, Writer
from agent import log, notify, open_viewer, wake_mode
from pages import NAME, add_dig_deeper, is_stub, lint, link_selection, new_page_name, page_tree

REWAKE_S = 300  # re-send a request if the page still doesn't exist after this long

ROOT = Path()
URL = ""
pending: dict[str, float] = {}
drafts: dict[str, str] = {}
failures: dict[str, str] = {}
permissions = {}
writer = None
stream_stdin = False
agent_name = ""
AGENT_NAMES = {"pi": "Pi", "omp": "Omp", "claude": "Claude Code", "codex": "Codex", "cursor": "Cursor"}
lock = threading.Lock()

WEB = Path(__file__).with_name("web")
# The token stops other websites from posting a stop request to this localhost port.
TOKEN = secrets.token_urlsafe(16)
STOP = (f'<form method="post" action="/_stop" onsubmit="return confirm(\'Stop the lazy-wiki server?\')">'
        f'<input type="hidden" name="token" value="{TOKEN}"><button>Stop server</button></form>')
# Copies a page path or request text, so the user can paste it into the agent chat.
COPY = ('<button data-text="{text}" onclick="navigator.clipboard.writeText(this.dataset.text)'
        '.then(() => this.textContent = \'Copied\', () => prompt(\'Copy this:\', this.dataset.text))">{label}</button>')
STYLE = f"<style>\n{(WEB / 'style.css').read_text()}</style>"
# Renders the escaped markdown in <pre id="md"> client-side; raw HTML in pages is shown as text, not run.
# shortcut: mermaid (3.5 MB) loads from a CDN only on pages that use it; vendor it if pages must work offline.
RENDER = f'<script src="/_marked.js"></script><script type="module">\n{(WEB / "render.js").read_text()}</script>'
# Polls the page's file mtime; reloads, keeping the scroll position, when the agent rewrites the file.
LIVE = f'<script>\n{(WEB / "live.js").read_text()}</script>'
# Ask box, "Create page" on text selection, and the limit banner's Fix button; all post to /_act.
ACTIONS = (WEB / "actions.html").read_text()
MARKED = Path(__file__).with_name("marked.min.js").read_text()
DRAFT = (WEB / "draft.js").read_text()


def start_generation(path, instruction=""):
    key = str(path)
    with lock:
        if key in pending or key in failures or path.exists():
            return
        pending[key] = time.time()
        drafts[key] = ""

    def update(markdown):
        with lock:
            if key in pending:
                drafts[key] = markdown

    def done(error):
        with lock:
            pending.pop(key, None)
            drafts.pop(key, None)
            if error and not path.is_file():
                failures[key] = error

    async def permission(title, details, options):
        request = secrets.token_urlsafe(12)
        decision = Future()
        with lock:
            permissions.setdefault(key, {})[request] = (title, details, options, decision)
        try:
            return await asyncio.wrap_future(decision)
        finally:
            with lock:
                del permissions[key][request]
                if not permissions[key]:
                    del permissions[key]

    writer.submit(path, instruction, update, done, permission)


def read_live_drafts():
    """Receive write-tool previews from the extension that owns this server."""
    with open(sys.stdin.fileno(), "rb", closefd=False) as pipe:
        for line in pipe:
            try:
                payload = json.loads(line)
                key, markdown = payload["path"], payload["draft"]
                if not isinstance(key, str) or not isinstance(markdown, str) or len(markdown) > DRAFT_LIMIT:
                    continue
            except (ValueError, KeyError, TypeError):
                continue
            with lock:
                if key in pending:
                    drafts[key] = markdown


def generating(topic_dir):
    """Names of pages in the topic that were requested and aren't written yet."""
    with lock:
        return {Path(k).stem for k in pending if Path(k).parent == topic_dir}


def connection_label():
    if writer:
        connection = "ACP · Completed pages" if writer.completion_only else "ACP · Draft streaming"
    else:
        connection = {
            "stdout": "Live session · Draft preview" if stream_stdin else "Live session · Follow-ups",
            "codex": "Live session · Codex queue",
            "hc": "Live session · Herdr",
            "none": "Manual copy/paste",
        }[agent.MODE]
    return f"{agent_name or 'Agent'} · {connection}"


def doc(title, body, refresh=False, markdown=False, mtime=None, copy=None, page=None, warnings=(), nav=""):
    """page: (topic, name) of a written page; adds the ask box, selection button and limit banner."""
    meta = '<meta http-equiv="refresh" content="3">' if refresh else ""
    copy = COPY.format(label=copy[0], text=html.escape(copy[1])) if copy else ""
    extra = banner = ""
    if page:
        copy = '<button onclick="location.href=\'/\'">Topics</button>' + copy
        lw = json.dumps({"token": TOKEN, "topic": page[0], "page": page[1]})
        extra = f"<script>const LW = {lw};</script>{ACTIONS}"
    if warnings:
        w = html.escape("; ".join(warnings))
        banner = f'<div id="lint">Page format: {w} <button class="fix" data-text="{w}">Fix</button></div>'
    return (f'<!doctype html><meta charset="utf-8">{meta}<title>{html.escape(title)}</title>{STYLE}'
            f'<div id="bar"><span id="connection">{html.escape(connection_label())}</span>{copy}{STOP}</div>{banner}'
            f'<pre id="md">{body}</pre>{f'<pre id="nav">{nav}</pre>' if nav else ""}{RENDER if markdown else ""}{LIVE.replace('__MTIME__', mtime) if mtime else ""}{extra}')


def nav(topic_dir, page):
    tree = page_tree(topic_dir, page, generating(topic_dir))
    return html.escape(f"**Pages**\n\n{tree}\n") if "\n" in tree else ""  # only once there is more than one page




class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body, headers=(), ctype="text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def not_found(self, msg="Not found."):
        self.reply(404, doc("not found", msg))

    def do_POST(self):
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()).items()}
        if form.get("token") != TOKEN:
            return self.reply(403, doc("forbidden", "Forbidden."))
        if self.path == "/_act":
            return self.act(form)
        if self.path == "/_permission" and writer:
            topic, page = form.get("topic", ""), form.get("page", "")
            if not (NAME.fullmatch(topic) and NAME.fullmatch(page)):
                return self.not_found()
            key = str(ROOT / topic / f"{page}.md")
            option = form.get("option")
            with lock:
                request = permissions.get(key, {}).get(form.get("request"))
                if not request or (option is not None and option not in request[2]):
                    return self.reply(409, "Permission request expired.")
                if request[3].done() or not request[3].set_running_or_notify_cancel():
                    return self.reply(409, "Permission request expired.")
                request[3].set_result(option)
            return self.reply(200, "")
        if self.path == "/_retry" and writer:
            topic, page = form.get("topic", ""), form.get("page", "")
            if not (NAME.fullmatch(topic) and NAME.fullmatch(page)):
                return self.not_found()
            path = ROOT / topic / f"{page}.md"
            if not path.is_file() and not self.valid_stub(path):
                return self.not_found()
            with lock:
                failures.pop(str(path), None)
            return self.reply(303, "", [("Location", f"/{topic}/{page}.md")])
        if self.path != "/_stop":
            return self.not_found()
        log("stopped from the browser")
        self.reply(200, doc("stopped", "lazy-wiki server stopped. You can close this pane."))
        threading.Thread(target=self.server.shutdown).start()  # shutdown() blocks until serve_forever returns

    def act(self, form):
        """Ask box and selection: 'ask'/'explain' link a new page and request it; 'change' requests an edit."""
        topic, page, kind = form.get("topic", ""), form.get("page", ""), form.get("kind")
        text = " ".join(form.get("text", "").split())[:500]
        path = ROOT / topic / f"{page}.md"
        if not (NAME.match(topic) and NAME.match(page) and path.resolve() == path
                and path.is_file() and text and kind in ("ask", "explain", "change")):
            return self.reply(400, "bad request", ctype="text/plain")
        result = {}
        if kind == "change":
            msg = f"change {path}: {text}"
        else:
            msg, href = self.link_new_page(path, kind, text)
            result["go"] = f"/{topic}/{href}"
            if writer:
                start_generation(path.parent / href, f"{kind} from {path.name}: {text}")
                return self.reply(200, json.dumps(result), ctype="application/json")
        notify(msg)
        if agent.MODE == "none":
            result.update(manual=True, msg=f"[lazy-wiki] {msg}")
        self.reply(200, json.dumps(result), ctype="application/json")

    def link_new_page(self, path, kind, text):
        """Link a not-yet-written page from `path` and mark it pending; returns (request, href)."""
        name = new_page_name(path.parent, text)
        new, href = path.parent / f"{name}.md", f"{name}.md"
        md = path.read_text(errors="replace")
        label = text.replace("[", "(").replace("]", ")")
        if kind == "explain":
            msg = f'generate {new} (explain "{text}" as used in {path.name})'
            md = link_selection(md, text, href) or add_dig_deeper(md, f"Explain: {label}", href)
        else:
            msg = f"generate {new} (question from {path.name}: {text})"
            md = add_dig_deeper(md, label, href)
        path.write_text(md)
        if not writer:
            with lock:
                pending[str(new)] = time.time()  # so opening the new page doesn't send a second request
        return msg, href

    def do_GET(self):
        raw, _, query = self.path.partition("?")
        if raw == "/_marked.js":
            return self.reply(200, MARKED, [("Cache-Control", "max-age=86400")], ctype="text/javascript; charset=utf-8")
        parts = [p for p in raw.split("/") if p]
        if not parts:
            return self.get_topics(query)
        topic, page = parts[0], (parts[1] if len(parts) > 1 else "index").removesuffix(".md")
        if len(parts) > 2 or not NAME.match(topic) or not NAME.match(page):
            return self.not_found()
        if len(parts) == 1 and not raw.endswith("/"):  # relative links need the trailing slash
            return self.reply(301, "", [("Location", f"/{topic}/")])
        path = ROOT / topic / f"{page}.md"
        if query == "draft" and (writer or stream_stdin):
            if not path.is_file() and not self.valid_stub(path):
                return self.not_found()
            return self.draft_status(path)
        if path.is_file():
            return self.get_page(topic, page, path, query)
        if not self.valid_stub(path):
            return self.not_found("Not found. Only pages linked from an existing page are generated.")
        self.get_stub(topic, page, path)

    def valid_stub(self, path):
        return (path.resolve() == path and path.parent.is_dir()
                and is_stub(path.parent, path.stem))

    def draft_status(self, path):
        key = str(path)
        with lock:
            error = failures.get(key, "")
            draft = drafts.get(key, "")
            state = "ready" if path.is_file() else "failed" if error else "generating"
            requests = [{"id": request, "title": title, "details": details, "options": options}
                        for request, (title, details, options, decision) in permissions.get(key, {}).items()
                        if not decision.done()]
            resend = (stream_stdin and state == "generating" and key in pending
                      and time.time() - pending[key] > REWAKE_S)
            if resend:
                pending[key] = time.time()
        if resend:
            notify(f"generate {path}")
        self.reply(200, json.dumps({"state": state, "draft": draft, "error": error, "permissions": requests}),
                   [("Cache-Control", "no-store")], ctype="application/json")

    def draft_page(self, topic, page, path, copy=None):
        retry = ""
        if writer:
            retry = (f'<form method="post" action="/_retry">'
                     f'<input type="hidden" name="token" value="{TOKEN}">'
                     f'<input type="hidden" name="topic" value="{topic}">'
                     f'<input type="hidden" name="page" value="{page}">'
                     '<button id="draft-retry" hidden>Retry</button></form>')
        controls = (f'<p id="draft-status" role="status">Generating…</p>'
                    f'<article id="draft-preview" hidden></article>{retry}'
                    f'<div id="draft-permissions" data-token="{TOKEN}" data-topic="{topic}" data-page="{page}"></div>'
                    f'<script type="module">{DRAFT}</script>')
        self.reply(202, doc(f"Generating {page}", f"# {page}", markdown=True,
                            nav=nav(path.parent, page), copy=copy) + controls)

    def get_topics(self, query):
        topics = sorted((d for d in ROOT.iterdir() if d.is_dir()), key=lambda d: -d.stat().st_mtime)
        # A new topic dir bumps ROOT; its first page bumps the topic dir.
        mtime = f"{max([ROOT.stat().st_mtime_ns] + [d.stat().st_mtime_ns for d in topics])}-{agent.MODE}"
        if query == "mtime":
            return self.reply(200, mtime, ctype="text/plain")
        self.reply(200, doc("lazy-wiki", html.escape("# lazy-wiki\n" + ("\n".join(
            f"- [{d.name}]({d.name}/)" for d in topics) or "No topics yet.")), markdown=True, mtime=mtime))

    def get_page(self, topic, page, path, query):
        topic_dir = path.parent
        with lock:
            pending.pop(str(path), None)
            drafts.pop(str(path), None)
            failures.pop(str(path), None)
        # Any page in the topic changing, or a new request, reloads open pages, so the tree stays current.
        mtime = f"{max(p.stat().st_mtime_ns for p in topic_dir.glob('*.md'))}-{len(generating(topic_dir))}-{agent.MODE}"
        if query == "mtime":
            return self.reply(200, mtime, ctype="text/plain")
        md = path.read_text(errors="replace")
        self.reply(200, doc(f"{topic}/{page}", html.escape(md), markdown=True, mtime=mtime, nav=nav(topic_dir, page),
                            copy=("Copy path", str(path)), page=(topic, page), warnings=lint(md)))

    def get_stub(self, topic, page, path):
        """A linked page that isn't written yet: request it from the agent (again after REWAKE_S) and show a waiting page."""
        if writer:
            start_generation(path)
            return self.draft_page(topic, page, path)
        with lock:
            since = pending.get(str(path))
            send = since is None or time.time() - since > REWAKE_S
            if send:
                since = pending[str(path)] = time.time()
        if send:
            notify(f"generate {path}")
        request = f"[lazy-wiki] generate {path}"
        if stream_stdin:
            return self.draft_page(topic, page, path, copy=("Copy request", request))
        hint = (f"No agent connection: click Copy request and paste it into the agent chat:\n{request}" if agent.MODE == "none"
                else f"Requested from the agent {int(time.time() - since)} s ago. "
                     f"Re-sent every {REWAKE_S // 60} min; if nothing comes, Copy request and paste it into the agent chat.")
        self.reply(202, doc(f"generating {page}", html.escape(
            f"Generating `{topic}/{page}.md`\n\n{hint}\n\nThis page reloads every 3 s. Reload by hand if your browser ignores refresh."),
            refresh=True, markdown=True, nav=nav(path.parent, page), copy=("Copy request", request)))

    def log_message(self, fmt, *args):
        pass


def default_root():
    """One dir per context root (where the agent runs), so agents in other repos or worktrees don't collide."""
    return Path.home() / ".lazy-wiki" / re.sub(r"[^A-Za-z0-9-]", "-", os.getcwd())


def migrate_local_docs():
    """Move topics from the old default root (local_docs/lazy-wiki in the repo) into ROOT."""
    old = Path("local_docs/lazy-wiki").resolve()
    if not old.is_dir():
        return
    for d in old.iterdir():
        if not d.is_dir():
            continue  # server.pid of an old server: leave it, that server may still run
        if (ROOT / d.name).exists():
            log(f"not moved, {ROOT / d.name} exists: {d}")
            continue
        shutil.move(d, ROOT / d.name)
        log(f"moved {d} to {ROOT / d.name}")
    try:
        old.rmdir()
    except OSError:
        pass  # not empty



def check_not_tracked(root):
    """Exit if root is inside a git repo without being ignored, so pages can't be committed by mistake."""
    try:  # exit 1 = inside the repo and not ignored; 128 = outside any repo
        near = next(d for d in (root, *root.parents) if d.is_dir())  # git compares real paths; root may not exist yet
        if subprocess.run(["git", "-C", near, "check-ignore", "-q", root], capture_output=True).returncode == 1:
            sys.exit(f"lazy-wiki: {root} is in the repo but not git-ignored; ignore it or set LAZY_WIKI_ROOT")
    except OSError:
        pass  # no git: nothing to commit by mistake


def write_pidfile(pidfile):
    """Record this server so a later session can find and stop it; note a server that is still running."""
    previous = ""
    try:  # a server still running keeps sending its browser's requests to its own session
        old_pid, old_url = pidfile.read_text().split("\n")[:2]
        os.kill(int(old_pid), 0)
        previous = f"previous {old_pid} {old_url}\n"
        log(f"another server is still running: pid {old_pid} {old_url}")
    except (OSError, ValueError):
        pass
    pidfile.write_text(f"{os.getpid()}\n{URL}\n{previous}")


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(os.environ.get("LAZY_WIKI_ROOT") or default_root()),
                    help="default: env LAZY_WIKI_ROOT, else ~/.lazy-wiki/<cwd-with-dashes>; relative to cwd (the repo root)")
    ap.add_argument("--port", type=int, default=0, help="0 picks a free port")
    ap.add_argument("--topic", help="topic to open in the browser on startup (default: the topic list)")
    ap.add_argument("--no-open", action="store_true", default=bool(os.environ.get("LAZY_WIKI_NO_OPEN")),
                    help="don't open a browser (also set by env LAZY_WIKI_NO_OPEN)")
    ap.add_argument("--notify-stdout", action="store_true",
                    help="print requests to stdout; only when the harness watches it (omp service notify)")
    ap.add_argument("--stream-stdin", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--agent", choices=AGENT_NAMES, help="identify the host for existing-session or manual requests")
    acp = ap.add_mutually_exclusive_group()
    acp.add_argument("--acp", choices=COMMANDS, help="start an ACP agent for missing wiki pages")
    acp.add_argument("--acp-command", help="override the ACP launch command, with arguments")
    ap.add_argument("--acp-completion-only", action="store_true",
                    help="wait for the agent to write a staged page instead of streaming its reply")
    args = ap.parse_args()
    if args.acp_completion_only and not (args.acp or args.acp_command):
        ap.error("--acp-completion-only requires --acp or --acp-command")
    return args


def main():
    global ROOT, URL, writer, stream_stdin, agent_name
    args = parse_args()
    ROOT = args.root.expanduser().resolve()
    check_not_tracked(ROOT)
    ROOT.mkdir(parents=True, exist_ok=True)
    meta = ROOT / "metadata.json"  # lets a later session or app find where to resume
    if not meta.exists():
        meta.write_text(json.dumps({"context-root": os.getcwd()}, indent=2) + "\n")
    if ROOT == default_root().resolve():  # only when not overridden
        migrate_local_docs()
    agent.MODE = wake_mode(args.notify_stdout)
    stream_stdin = args.stream_stdin and args.notify_stdout
    host = args.agent or ("codex" if os.environ.get("CODEX_THREAD_ID") else
                          "omp" if os.environ.get("OMPCODE") else
                          "cursor" if os.environ.get("CURSOR_AGENT") else "")
    agent_name = AGENT_NAMES.get(host, "")
    if args.acp or args.acp_command:
        if args.notify_stdout:
            sys.exit("lazy-wiki: choose either ACP or the existing agent connection")
        try:
            command = COMMANDS[args.acp] if args.acp else shlex.split(args.acp_command)
            if not command or not shutil.which(command[0]):
                raise ValueError(f"ACP command not found: {command[0] if command else '(empty)'}")
            workspace = Path(json.loads(meta.read_text())["context-root"]).resolve(strict=True)
            if not workspace.is_dir():
                raise ValueError("the wiki workspace is not a directory")
            writer = Writer(command, workspace, args.acp_completion_only)
            agent_name = AGENT_NAMES[args.acp] if args.acp else Path(command[0]).name
        except ImportError:
            sys.exit("lazy-wiki: install the optional ACP SDK with python3 -m pip install 'agent-client-protocol>=1,<2'")
        except (OSError, KeyError, TypeError, ValueError) as error:
            sys.exit(f"lazy-wiki: {error}")
        agent.MODE = "none"
    if stream_stdin:
        threading.Thread(target=read_live_drafts, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    URL = f"http://127.0.0.1:{srv.server_port}/"
    pidfile = ROOT / "server.pid"
    write_pidfile(pidfile)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # run the cleanup below on kill
    log(f"url {URL} root {ROOT} wake {'acp' if writer else agent.MODE} pid {os.getpid()}")
    if not args.no_open:
        open_viewer(URL + (f"{args.topic}/" if args.topic else ""))
    try:
        srv.serve_forever()
    finally:
        if writer:
            writer.close()
        if pidfile.is_file() and pidfile.read_text().startswith(f"{os.getpid()}\n"):  # another server may own it now
            pidfile.unlink()


if __name__ == "__main__":
    main()
