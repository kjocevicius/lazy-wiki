#!/usr/bin/env python3
"""lazy-wiki: serve agent-written markdown pages; ask the agent to write linked pages that don't exist yet."""

import argparse
import html
import json
import os
import re
import secrets
import signal
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import agent
from agent import log, notify, open_viewer, wake_mode
from pages import NAME, add_dig_deeper, is_stub, lint, link_selection, new_page_name, page_tree

REWAKE_S = 300  # re-send a request if the page still doesn't exist after this long

ROOT = Path()
URL = ""
pending: dict[str, float] = {}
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


def generating(topic_dir):
    """Names of pages in the topic that were requested and aren't written yet."""
    with lock:
        return {Path(k).stem for k in pending if Path(k).parent == topic_dir}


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
            f'<div id="bar">{copy}{STOP}</div>{banner}'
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
        if not (NAME.match(topic) and NAME.match(page) and path.is_file() and text and kind in ("ask", "explain", "change")):
            return self.reply(400, "bad request", ctype="text/plain")
        result = {}
        if kind == "change":
            msg = f"change {path}: {text}"
        else:
            msg, href = self.link_new_page(path, kind, text)
            result["go"] = f"/{topic}/{href}"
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
        topic_dir, path = ROOT / topic, ROOT / topic / f"{page}.md"
        if path.is_file():
            return self.get_page(topic, page, path, query)
        if not topic_dir.is_dir() or not is_stub(topic_dir, page):
            return self.not_found("Not found. Only pages linked from an existing page are generated.")
        self.get_stub(topic, page, path)

    def get_topics(self, query):
        topics = sorted((d for d in ROOT.iterdir() if d.is_dir()), key=lambda d: -d.stat().st_mtime)
        # A new topic dir bumps ROOT; its first page bumps the topic dir.
        mtime = str(max([ROOT.stat().st_mtime_ns] + [d.stat().st_mtime_ns for d in topics]))
        if query == "mtime":
            return self.reply(200, mtime, ctype="text/plain")
        self.reply(200, doc("lazy-wiki", html.escape("# lazy-wiki\n" + ("\n".join(
            f"- [{d.name}]({d.name}/)" for d in topics) or "No topics yet.")), markdown=True, mtime=mtime))

    def get_page(self, topic, page, path, query):
        topic_dir = path.parent
        with lock:
            pending.pop(str(path), None)
        # Any page in the topic changing, or a new request, reloads open pages, so the tree stays current.
        mtime = f"{max(p.stat().st_mtime_ns for p in topic_dir.glob('*.md'))}-{len(generating(topic_dir))}"
        if query == "mtime":
            return self.reply(200, mtime, ctype="text/plain")
        md = path.read_text(errors="replace")
        self.reply(200, doc(f"{topic}/{page}", html.escape(md), markdown=True, mtime=mtime, nav=nav(topic_dir, page),
                            copy=("Copy path", str(path)), page=(topic, page), warnings=lint(md)))

    def get_stub(self, topic, page, path):
        """A linked page that isn't written yet: request it from the agent (again after REWAKE_S) and show a waiting page."""
        with lock:
            since = pending.get(str(path))
            send = since is None or time.time() - since > REWAKE_S
            if send:
                since = pending[str(path)] = time.time()
        if send:
            notify(f"generate {path}")
        request = f"[lazy-wiki] generate {path}"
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
    return ap.parse_args()


def main():
    global ROOT, URL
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
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    URL = f"http://127.0.0.1:{srv.server_port}/"
    pidfile = ROOT / "server.pid"
    write_pidfile(pidfile)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # run the cleanup below on kill
    log(f"url {URL} root {ROOT} wake {agent.MODE} pid {os.getpid()}")
    if not args.no_open:
        open_viewer(URL + (f"{args.topic}/" if args.topic else ""))
    try:
        srv.serve_forever()
    finally:
        if pidfile.is_file() and pidfile.read_text().startswith(f"{os.getpid()}\n"):  # another server may own it now
            pidfile.unlink()


if __name__ == "__main__":
    main()
