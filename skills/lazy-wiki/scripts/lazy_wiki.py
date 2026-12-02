#!/usr/bin/env python3
"""lazy-wiki: serve agent-written markdown pages; ask the agent to write linked pages that don't exist yet."""

import argparse
import asyncio
import hashlib
import html
import json
import os
import re
import secrets
import shlex
import signal
import shutil
import stat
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
from pages import NAME, add_dig_deeper, is_stub, links, lint, link_selection, new_page_name, page_tree
from wiki_roots import active_context, migrate, related_stores

REWAKE_S = 300  # re-send a request if the page still doesn't exist after this long

ROOT = Path()
RELATED = {}
CONTEXT_ROOTS = ()
LAUNCH_WORKSPACE = Path()
URL = ""
pending: dict[str, float] = {}
drafts: dict[str, str] = {}
failures: dict[str, str] = {}
permissions = {}
writer = None
stream_stdin = False
agent_name = ""
AGENT_NAMES = {"pi": "Pi", "omp": "omp", "claude": "Claude Code", "codex": "Codex", "cursor": "Cursor", "opencode": "OpenCode"}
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
HANDOFF = (WEB / "handoff.html").read_text()
MARKED = Path(__file__).with_name("marked.min.js").read_text()
DRAFT = (WEB / "draft.js").read_text()
SEARCH = (WEB / "search.js").read_text()


def start_generation(path, instruction="", store_key=""):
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

    workspace = active_context(store_info(store_key)[1])
    if workspace is None:
        done("No context root is available.")
    else:
        writer.submit(path, instruction, update, done, permission, workspace)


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


def connection_indicator():
    if writer:
        connection = "ACP"
        detail = "Completed pages" if writer.completion_only else "Draft streaming"
    else:
        connection, detail = {
            "stdout": ("Live session", "Draft preview" if stream_stdin else "Follow-ups over stdout"),
            "codex": ("Live session", "Codex queue"),
            "hc": ("Herdr", "Follow-ups to the live session"),
            "none": ("Manual", "Copy and paste requests into chat"),
        }[agent.MODE]
    label = f"{agent_name} - {connection}" if agent_name else connection
    return f'<span id="connection" title="{html.escape(detail)}">{html.escape(label)}</span>'


def store_info(key):
    return RELATED.get(key) if key else (ROOT, CONTEXT_ROOTS)


def can_generate(key, roots):
    context = active_context(roots)
    if not key:
        return context is not None
    return not roots[0].is_dir() and context is not None and (writer or context == LAUNCH_WORKSPACE)


def topic_url(key, topic):
    return f"/_worktrees/{key}/{topic}/" if key else f"/{topic}/"


def doc(title, body, refresh=False, markdown=False, mtime=None, copy=None, page=None, warnings=(), nav="", topics=False,
        store_key="", stubs=None, content=None):
    """page: (topic, name) of a written page; adds the ask box, selection button and limit banner."""
    meta = ('<noscript><meta http-equiv="refresh" content="3"></noscript>'
            '<script>setInterval(async () => { const r = await fetch(location.pathname + "?ready").catch(() => null); if (r?.ok && await r.text() === "ready") location.reload(); }, 3000);</script>' if refresh else "")
    copy = COPY.format(label=copy[0], text=html.escape(copy[1])) if copy else ""
    extra = banner = ""
    if page or topics:
        copy = '<button onclick="location.href=\'/\'">Topics</button>' + copy
    if page:
        lw = json.dumps({"token": TOKEN, "topic": page[0], "page": page[1], "store": store_key})
        extra = f"<script>const LW = {lw};</script>{ACTIONS}"
    if warnings:
        w = html.escape("; ".join(warnings))
        banner = f'<div id="lint">Page format: {w} <button class="fix" data-text="{w}">Fix</button></div>'
    _, roots = store_info(store_key)
    context = active_context(roots)
    context_label = f'<span id="context-root">Context root <code>{html.escape(str(context) if context else "Unavailable")}</code></span>'
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">{meta}<title>{html.escape(title)}</title>{STYLE}'
            f'<div id="bar">{context_label}{connection_indicator()}{copy}{STOP}</div>'
            f'<form id="search" action="/_search"><label for="search-q">Search saved pages</label> <input id="search-q" name="q" type="search" required> <button>Search</button></form><script>{SEARCH}</script>{banner}'
            f'{content if content is not None else f'<pre id="md" data-stubs="{html.escape(json.dumps(stubs or {}), quote=True)}">{body}</pre>'}{f'<pre id="nav">{nav}</pre>' if nav else ""}{RENDER if markdown else ""}{LIVE.replace('__MTIME__', mtime) if mtime else ""}{HANDOFF}{extra}')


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

    def action_path(self, form):
        key, topic, page = (form.get(field, "") for field in ("store", "topic", "page"))
        store = store_info(key)
        if not (store and NAME.fullmatch(topic) and NAME.fullmatch(page) and can_generate(key, store[1])):
            return None
        path = store[0] / topic / f"{page}.md"
        return path if path.resolve() == path else None

    def do_POST(self):
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()).items()}
        if form.get("token") != TOKEN:
            return self.reply(403, doc("forbidden", "Forbidden."))
        if self.path == "/_act":
            return self.act(form)
        if self.path == "/_permission" and writer:
            path = self.action_path(form)
            if path is None:
                return self.not_found()
            option = form.get("option")
            with lock:
                request = permissions.get(str(path), {}).get(form.get("request"))
                if not request or (option is not None and option not in request[2]):
                    return self.reply(409, "Permission request expired.")
                if request[3].done() or not request[3].set_running_or_notify_cancel():
                    return self.reply(409, "Permission request expired.")
                request[3].set_result(option)
            return self.reply(200, "")
        if self.path == "/_retry" and writer:
            path = self.action_path(form)
            if path is None or (not path.is_file() and not self.valid_stub(path)):
                return self.not_found()
            with lock:
                failures.pop(str(path), None)
            location = topic_url(form.get("store", ""), form["topic"]) + path.name
            return self.reply(303, "", [("Location", location)])
        if self.path != "/_stop":
            return self.not_found()
        log("stopped from the browser")
        self.reply(200, doc("stopped", "lazy-wiki server stopped. You can close this pane."))
        threading.Thread(target=self.server.shutdown).start()  # shutdown() blocks until serve_forever returns

    def act(self, form):
        """Ask box and selection: 'ask'/'explain' link a new page and request it; 'change' requests an edit."""
        kind = form.get("kind")
        text = " ".join(form.get("text", "").split())[:500]
        path = self.action_path(form)
        if not (path and path.is_file() and text and kind in ("ask", "explain", "change")):
            return self.reply(400, "bad request", ctype="text/plain")
        result = {}
        if kind == "change":
            msg = f"change {path}: {text}"
        else:
            msg, href = self.link_new_page(path, kind, text)
            result["go"] = topic_url(form.get("store", ""), form["topic"]) + href
            if writer:
                start_generation(path.parent / href, f"{kind} from {path.name}: {text}", form.get("store", ""))
                return self.reply(200, json.dumps(result), ctype="application/json")
        notify(msg)
        if agent.MODE == "none":
            result.update(manual=True, msg=f"[lazy-wiki] {msg}")
        elif agent_name == "OpenCode" and kind == "change":
            result["recovery"] = f"[lazy-wiki] {msg}"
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
        if raw == "/_search":
            return self.search(parse_qs(query).get("q", [""])[0].strip()[:200])
        parts = [p for p in raw.split("/") if p]
        if not parts:
            return self.get_topics(query)
        store_key = ""
        if parts[0] == "_worktrees":
            if len(parts) < 3 or parts[1] not in RELATED:
                return self.not_found()
            store_key, parts = parts[1], parts[2:]
        topic, page = parts[0], (parts[1] if len(parts) > 1 else "index").removesuffix(".md")
        if len(parts) > 2 or not NAME.match(topic) or not NAME.match(page):
            return self.not_found()
        if len(parts) == 1 and not raw.endswith("/"):  # relative links need the trailing slash
            return self.reply(301, "", [("Location", topic_url(store_key, topic))])
        store, roots = store_info(store_key)
        path = store / topic / f"{page}.md"
        if path.resolve() != path:
            return self.not_found()
        if query == "ready":
            if not path.is_file() and not self.valid_stub(path):
                return self.not_found()
            with lock:
                since = pending.get(str(path))
                resend = not path.is_file() and since is not None and time.time() - since > REWAKE_S
                if resend:
                    pending[str(path)] = time.time()
            if resend:
                notify(f"generate {path}")
            return self.reply(200, "ready" if path.is_file() else "waiting", [("Cache-Control", "no-store")], ctype="text/plain")
        writable = can_generate(store_key, roots)
        if query == "draft" and writable and (writer or stream_stdin):
            if not path.is_file() and not self.valid_stub(path):
                return self.not_found()
            return self.draft_status(path)
        if path.is_file():
            return self.get_page(topic, page, path, query, store_key, writable)
        if not self.valid_stub(path):
            return self.not_found("Not found. Only pages linked from an existing page are generated.")
        if not writable:
            return self.reply(404, doc("Context root", "Open this wiki from its context root to generate missing pages.",
                                       store_key=store_key))
        self.get_stub(topic, page, path, store_key)

    def search(self, query):
        results, incomplete = [], False
        def visible(text):
            text = re.sub(r"!?\[([^]]+)\]\([^)]+\)", r"\1", text)
            text = re.sub(r"(?m)^\s*#{1,6}\s+", "", text)
            text = re.sub(r"(?<!\w)(\*\*|__|\*|_)(\S(?:.*?\S)?)\1(?!\w)", r"\2", text)
            return text.replace("`", "")

        def normalized(text):
            return " ".join(text.casefold().split())

        if query:
            for key, store in [("", ROOT), *((key, info[0]) for key, info in RELATED.items())]:
                try:
                    topics = sorted(store.iterdir())
                except OSError:
                    incomplete = True
                    continue
                for topic in topics:
                    try:
                        if not stat.S_ISDIR(topic.lstat().st_mode) or not NAME.fullmatch(topic.name):
                            continue
                        paths = sorted(topic.iterdir())
                        for path in paths:
                            if path.suffix != ".md" or not NAME.fullmatch(path.stem):
                                continue
                            try:
                                if not stat.S_ISREG(path.lstat().st_mode):
                                    continue
                                raw = path.read_text(errors="replace")
                            except OSError:
                                incomplete = True
                                continue
                            text = visible(raw)
                            if normalized(query) not in normalized(text) and normalized(query) not in normalized(raw):
                                continue
                            title = text.partition("\n")[0].strip() or path.stem
                            href = topic_url(key, topic.name) + path.name
                            results.append(f'<li><a href="{html.escape(href, quote=True)}">{html.escape(title)}</a> '
                                           f'<small>{html.escape(topic.name)}{f" ({html.escape(key)})" if key else ""}</small></li>')
                    except OSError:
                        incomplete = True
        message = f"Results for {query}" if query else "Enter a search term."
        content = f'<h1>{html.escape(message)}</h1>' + (f'<ul>{"".join(results)}</ul>' if results else '<p>No saved pages found.</p>' if query else '')
        if incomplete:
            content += "<p>Some pages could not be searched; results may be incomplete.</p>"
        self.reply(200, doc("Search", "", content=content, topics=True), [("Cache-Control", "no-store")])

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

    def draft_page(self, topic, page, path, store_key, copy=None):
        retry = ""
        if writer:
            retry = (f'<form method="post" action="/_retry">'
                     f'<input type="hidden" name="token" value="{TOKEN}">'
                     f'<input type="hidden" name="topic" value="{topic}">'
                     f'<input type="hidden" name="page" value="{page}">'
                     f'<input type="hidden" name="store" value="{store_key}">'
                     '<button id="draft-retry" hidden>Retry</button></form>')
        controls = (f'<p id="draft-status" role="status">Generating…</p>'
                    f'<article id="draft-preview" hidden></article>{retry}'
                    f'<div id="draft-permissions" data-token="{TOKEN}" data-topic="{topic}" data-page="{page}" data-store="{store_key}"></div>'
                    f'<script type="module">{DRAFT}</script>')
        self.reply(202, doc(f"Generating {page}", f"# {page}", markdown=True,
                            nav=nav(path.parent, page), copy=copy, store_key=store_key) + controls)

    def get_topics(self, query):
        topics = sorted((d for d in ROOT.iterdir() if d.is_dir()), key=lambda d: -d.stat().st_mtime)
        shared = [(key, roots[0], path) for key, (store, roots) in RELATED.items()
                  for path in store.iterdir()
                  if NAME.fullmatch(path.name) and not path.is_symlink() and (path / "index.md").is_file()]
        shared.sort(key=lambda item: (str(item[1]), item[2].name))
        # A new topic dir bumps ROOT; its first page bumps the topic dir.
        directories = [ROOT, *topics, *(store for store, _ in RELATED.values()), *(p for _, _, p in shared)]
        mtime = f"{max(d.stat().st_mtime_ns for d in directories)}-{agent.MODE}"
        if query == "mtime":
            return self.reply(200, mtime, ctype="text/plain")
        lines = [f"- [{d.name}]({d.name}/)" for d in topics]
        if shared:
            lines.extend(("", "## Worktree wikis", ""))
            for key, workspace, path in shared:
                worktree = workspace.name.replace("[", "(").replace("]", ")").replace("\n", " ")
                lines.append(f"- [{path.name}](/_worktrees/{key}/{path.name}/) ({worktree})")
        self.reply(200, doc("lazy-wiki", html.escape("# lazy-wiki\n" + ("\n".join(lines) or "No topics yet.")),
                            markdown=True, mtime=mtime))

    def get_page(self, topic, page, path, query, store_key, writable):
        topic_dir = path.parent
        with lock:
            pending.pop(str(path), None)
            drafts.pop(str(path), None)
            failures.pop(str(path), None)
        # Any page in the topic changing, or a new request, reloads open pages, so the tree stays current.
        context = active_context(store_info(store_key)[1])
        context_version = hashlib.sha256(os.fsencode(context)).hexdigest()[:12] if context else "unavailable"
        md = path.read_text(errors="replace")
        with lock:
            stubs = {name: ("failed; retry" if str(topic_dir / f"{name}.md") in failures else
                            "manual request" if not writer and agent.MODE == "none" else
                            "awaiting agent" if str(topic_dir / f"{name}.md") in pending else "generate page")
                     for name in links(md) if not (topic_dir / f"{name}.md").is_file()} if writable else {}
        state_version = hashlib.sha256(json.dumps(stubs, sort_keys=True).encode()).hexdigest()[:12]
        mtime = f"{max(p.stat().st_mtime_ns for p in topic_dir.glob('*.md'))}-{len(generating(topic_dir))}-{agent.MODE}-{context_version}-{state_version}"
        if query == "mtime":
            return self.reply(200, mtime, ctype="text/plain")
        self.reply(200, doc(f"{topic}/{page}", html.escape(md), markdown=True, mtime=mtime, nav=nav(topic_dir, page),
                            copy=("Copy path", str(path)), page=(topic, page) if writable else None,
                            warnings=lint(md) if writable else (), topics=not writable, store_key=store_key, stubs=stubs))

    def get_stub(self, topic, page, path, store_key):
        """A linked page that isn't written yet: request it from the agent (again after REWAKE_S) and show a waiting page."""
        if writer:
            start_generation(path, store_key=store_key)
            return self.draft_page(topic, page, path, store_key)
        with lock:
            since = pending.get(str(path))
            send = since is None or time.time() - since > REWAKE_S
            if send:
                since = pending[str(path)] = time.time()
        if send:
            notify(f"generate {path}")
        request = f"[lazy-wiki] generate {path}"
        if stream_stdin:
            return self.draft_page(topic, page, path, store_key, copy=("Copy request", request))
        hint = (f"No agent connection: click Copy request and paste it into the agent chat:\n{request}" if agent.MODE == "none"
                else f"Requested from the agent {int(time.time() - since)} s ago. "
                     f"Re-sent every {REWAKE_S // 60} min; if nothing comes, Copy request and paste it into the agent chat.")
        self.reply(202, doc(f"generating {page}", html.escape(
            f"Generating `{topic}/{page}.md`\n\n{hint}\n\nThis page checks every 3 s and reloads when the page is ready."),
            refresh=True, markdown=True, nav=nav(path.parent, page), copy=("Copy request", request),
            store_key=store_key))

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
    ap.add_argument("--agent", choices=AGENT_NAMES, help="identify the host or adapter in the toolbar")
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
    global ROOT, RELATED, CONTEXT_ROOTS, LAUNCH_WORKSPACE, URL, writer, stream_stdin, agent_name
    args = parse_args()
    ROOT = args.root.expanduser().resolve()
    check_not_tracked(ROOT)
    ROOT.mkdir(parents=True, exist_ok=True)
    workspace = Path.cwd().resolve()
    LAUNCH_WORKSPACE = workspace
    try:
        CONTEXT_ROOTS = migrate(ROOT, workspace)
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit(f"lazy-wiki: could not read or migrate metadata: {error}")
    if ROOT == default_root().resolve():  # only when not overridden
        migrate_local_docs()
    RELATED = related_stores(ROOT, workspace, default_root().expanduser().resolve().parent)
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
            writer = Writer(command, args.acp_completion_only)
            agent_name = AGENT_NAMES.get(args.acp or args.agent) or Path(command[0]).name
        except ImportError:
            entry = shlex.quote(str(Path(__file__).with_name("acp_server.py")))
            sys.exit(f"lazy-wiki: ACP SDK unavailable; use uv run --locked --script {entry} with the same options")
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
