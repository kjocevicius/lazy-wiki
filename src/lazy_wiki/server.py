"""lazy-wiki: serve agent-written markdown pages; ask the agent to write linked pages that don't exist yet."""

import asyncio
import hashlib
import html
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from . import agent
from .acp_writer import COMMANDS, DRAFT_LIMIT, Writer
from .agent import log, notify, open_viewer, wake_mode
from .pages import (
    NAME,
    add_dig_deeper,
    checked_page,
    is_stub,
    link_selection,
    links,
    lint,
    new_page_name,
    page_tree,
    stub_source,
    topic_dirs,
    topic_title,
)
from .search import collect, rank, warm_changes
from .wiki_request import PageRequest
from .wiki_roots import (
    active_context,
    can_generate,
    default_root,
    prepare_store,
    recorded_roots,
    related_stores,
    storage_root,
    wiki_store,
    wiki_stores,
)
from .wiki_status import read_pidfile

REWAKE_S = 300  # re-send a request if the page still doesn't exist after this long
QUESTION_LIMIT = 500
QUESTION_FILE = "_question"

ROOT = Path()
RELATED = {}
WIKIS = Path()  # every store lives here (~/.lazy-wiki); stores other than ROOT and RELATED are read-only
CONTEXT_ROOTS = ()
LAUNCH_WORKSPACE = Path()
URL = ""
pending: dict[str, tuple[PageRequest, float]] = {}
drafts: dict[str, str] = {}
failures: dict[str, tuple[str, PageRequest]] = {}
permissions = {}
writer = None
stream_stdin = False
agent_name = ""
adapter_name = ""
AGENT_NAMES = {"pi": "Pi", "omp": "omp", "claude": "Claude Code", "codex": "Codex", "opencode": "OpenCode"}
lock = threading.Lock()

WEB = Path(__file__).with_name("web")
# The token stops other websites from posting a stop request to this localhost port.
TOKEN = secrets.token_urlsafe(16)
# Two clicks instead of confirm(): terminal-browser disables JS dialogs, so confirm() returns false there.
STOP = (f'<form method="post" action="/_stop" onsubmit="if (this.dataset.armed) return true; this.dataset.armed = 1;'
        f' this.querySelector(\'button\').textContent = \'Click again to stop\'; return false">'
        f'<input type="hidden" name="token" value="{TOKEN}"><button>Stop server</button></form>')
COPY = ('<div class="copy-control"><button type="button" data-text="{text}" onclick="copyWikiText(this)">{label}</button>'
        '<textarea hidden readonly aria-label="{label} text"></textarea></div>')
COPY_SCRIPT = """<script>
async function copyWikiText(button) {
    const text = button.nextElementSibling;
    try {
        await navigator.clipboard.writeText(button.dataset.text);
        text.hidden = true;
        button.textContent = "Copied";
    } catch {
        text.value = button.dataset.text;
        text.hidden = false;
        text.focus();
        text.select();
    }
}
</script>"""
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


def current_wake():
    return "acp" if writer else agent.MODE


def wake_generation(path, request=None):
    """Send a chat request, or retry a pending one without losing its context."""
    key = str(path)
    with lock:
        now = time.monotonic()
        previous = pending.get(key)
        if previous:
            request, since = previous
            if now - since <= REWAKE_S:
                return previous
        if request is None or path.exists():
            return previous or (request, now)
        pending[key] = (request, now)
    notify(request.message())
    return request, now


def start_generation(request, store_key="", *, retry=False):
    path = request.path
    key = str(path)
    with lock:
        if retry:
            if key not in failures:
                return False
            _, request = failures.pop(key)
        if key in pending or (request.kind != "change" and (key in failures or path.exists())):
            return False
        failures.pop(key, None)
        pending[key] = (request, time.monotonic())
        drafts[key] = ""

    def update(markdown):
        with lock:
            if key in pending:
                drafts[key] = markdown

    def done(error):
        with lock:
            pending.pop(key, None)
            drafts.pop(key, None)
            if error and (request.kind == "change" or not path.is_file()):
                failures[key] = (error, request)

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
        writer.submit(request, update, done, permission, workspace)
    return True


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
    name = adapter_name if writer else agent_name
    label = f"{name} - {connection}" if name else connection
    return f'<span id="connection" title="{html.escape(detail)}">{html.escape(label)}</span>'


def acp_picker(back):
    """Without --acp: offer the installed ACP agents, so the browser can start generating pages."""
    names = [name for name, command in COMMANDS.items() if shutil.which(command[0])]
    if not names:
        return ""
    options = "".join(f'<option value="{name}">{html.escape(AGENT_NAMES[name])}</option>' for name in names)
    return (f'<form id="acp-start" method="post" action="/_acp"><input type="hidden" name="token" value="{TOKEN}">'
            f'<input type="hidden" name="next" value="{html.escape(back, quote=True)}">'
            '<label for="acp-agent">Or generate pages here with an ACP agent:</label> '
            f'<select id="acp-agent" name="agent">{options}</select> <button>Start</button></form>')


def store_info(key):
    """(store, context roots) for a URL store key: "" is ROOT, then worktree wikis, then any other local wiki."""
    if not key:
        return ROOT, CONTEXT_ROOTS
    if key in RELATED:
        return RELATED[key]
    store = wiki_store(WIKIS, key)
    return (store, recorded_roots(store)) if store and store != ROOT else None


def store_writable(key, roots):
    if key and key not in RELATED:  # other repos' wikis: browse and search only
        return False
    return can_generate(roots, LAUNCH_WORKSPACE, related=bool(key), acp=writer is not None)


def topic_url(key, topic):
    if not key:
        return f"/{topic}/"
    return f"/{'_worktrees' if key in RELATED else '_wikis'}/{key}/{topic}/"


def wiki_label(key):
    info = store_info(key)
    roots = info[1] if info else ()
    return roots[0].name if roots else key


def topic_question(topic):
    marker = topic / QUESTION_FILE
    try:
        if not marker.is_symlink() and marker.is_file():
            with marker.open(encoding="utf-8") as file:
                question = file.read(QUESTION_LIMIT + 1)
            if len(question) <= QUESTION_LIMIT:
                return question.strip()
    except (OSError, UnicodeError):
        pass
    return ""


def first_saved_page(topic):
    return next((p.name for p in sorted(topic.glob("*.md")) if not p.is_symlink() and p.is_file()
                 and checked_page(topic.parent, topic.name, p.stem) == p), "")


def waiting_heading(request):
    question = request.question.strip()
    if not question and (source := stub_source(request.path)):
        question = source[1].strip()
    return f'<h1 class="pending-question">{html.escape(question or "Generating page")}</h1>'


def search_form(store_key, topic, scope):
    options = [("topic", "This topic")] if topic else []
    options += [("repo", "This repo"), ("all", "All wikis")]
    choices = "".join(f'<option value="{value}"{" selected" if value == scope else ""}>{label}</option>' for value, label in options)
    hidden = "".join(f'<input type="hidden" name="{name}" value="{html.escape(value, quote=True)}">'
                     for name, value in (("store", store_key), ("topic", topic)) if value)
    return (f'<form id="search" action="/_search"><label for="search-q">Search saved pages</label> '
            f'<input id="search-q" name="q" type="search" required> '
            f'<select name="scope" aria-label="Search scope">{choices}</select>{hidden} <button>Search</button></form>')


def doc(title, body, refresh=False, markdown=False, mtime=None, page=None, warnings=(), nav="", topics=False,
        store_key="", stubs=None, content=None, editable=False, copy_path=False, search=None):
    meta = ('<noscript><meta http-equiv="refresh" content="3"></noscript>'
            '<script>setInterval(async () => { const r = await fetch(location.pathname + "?ready").catch(() => null); if (r?.ok && await r.text() === "ready") location.reload(); }, 3000);</script>' if refresh else "")
    extra = banner = breadcrumbs = ""
    info = store_info(store_key)
    if search is None:
        search = (page.parent.name, "topic") if page else ("", "repo")
    topic = page.parent if page else None
    if topic is None and info and search[0]:
        topic = info[0] / search[0]
    if page or topics:
        trail = '<a href="/">Topics</a>'
        if topic is not None:
            index = checked_page(topic.parent, topic.name, "index")
            has_index = (page and page.name == "index.md") or (index and index.is_file())
            first = "" if has_index else first_saved_page(topic)
            if page or has_index or first:
                url = topic_url(store_key, topic.name) + first
                label = topic_title(topic) or topic.name
                trail += f' <span aria-hidden="true">/</span> <a id="current-topic" href="{html.escape(url)}">{html.escape(label)}</a>'
        breadcrumbs = f'<div id="breadcrumbs" role="navigation" aria-label="Wiki">{trail}</div>'
    if editable:
        lw = json.dumps({"token": TOKEN, "topic": page.parent.name, "page": page.stem, "store": store_key})
        extra = f"<script>const LW = {lw};</script>{ACTIONS}"
    if warnings:
        w = html.escape("; ".join(warnings))
        banner = f'<div id="lint">Page format: {w} <button class="fix" data-text="{w}">Fix</button></div>'
    context = active_context(info[1]) if info else None
    context_label = f'<span id="context-root">Context root <code>{html.escape(str(context) if context else "Unavailable")}</code></span>'
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">{meta}<title>{html.escape(title)}</title>{STYLE}'
            f'<header id="bar">{breadcrumbs}{context_label}{connection_indicator()}'
            f'<details id="tools"><summary>Tools</summary><div>{COPY.format(label="Copy path", text=html.escape(str(page))) if copy_path else ""}{STOP}</div></details></header>{COPY_SCRIPT}'
            f'{search_form(store_key, *search)}<script>{SEARCH}</script>{banner}'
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
        if not (store and store_writable(key, store[1])):
            return None
        return checked_page(store[0], topic, page)

    def do_POST(self):
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()).items()}
        if form.get("token") != TOKEN:
            return self.reply(403, doc("forbidden", "Forbidden."))
        if self.path == "/_act":
            return self.act(form)
        if self.path == "/_topic":
            return self.create_topic(form)
        if self.path == "/_acp":
            return self.start_acp(form)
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
            if path is None or (not path.is_file() and self.stub_request(path) is None):
                return self.not_found()
            start_generation(PageRequest(path), form.get("store", ""), retry=True)
            location = topic_url(form.get("store", ""), form["topic"]) + path.name
            return self.reply(303, "", [("Location", location + ("?edit" if path.is_file() else ""))])
        if self.path != "/_stop":
            return self.not_found()
        log("stopped from the browser")
        self.reply(200, doc("stopped", "lazy-wiki server stopped. You can close this pane."))
        threading.Thread(target=self.server.shutdown).start()  # shutdown() blocks until serve_forever returns

    def start_acp(self, form):
        global writer, adapter_name
        name = form.get("agent", "")
        if name not in COMMANDS or not shutil.which(COMMANDS[name][0]):
            return self.reply(400, doc("ACP agent", "That ACP agent is not installed.", topics=True))
        with lock:
            if writer is None:
                writer, adapter_name = Writer(COMMANDS[name]), AGENT_NAMES[name]
                # Requests sent to the chat would block ACP; the next visit to a waiting page regenerates them.
                pending.clear()
                drafts.clear()
                log(f"wake acp via {name}")
        back = form.get("next", "")
        if not back.startswith("/") or back[1:2] in ("/", "\\"):  # local paths only, never another site
            back = "/"
        self.reply(303, "", [("Location", back)])

    def create_topic(self, form):
        if not (writer and store_writable("", CONTEXT_ROOTS)):
            return self.not_found()
        question = form.get("question", "").strip()
        if not question or len(question) > QUESTION_LIMIT:
            return self.reply(400, doc("Question required", "Enter a question of up to 500 characters.", topics=True))
        slug = re.sub(r"[^a-z0-9]+", "-", question.lower()).strip("-")[:40].rstrip("-") or "topic"
        topic, number = slug, 1
        try:
            while True:
                directory = ROOT / topic  # slug and suffix contain only URL-safe NAME characters
                try:
                    directory.mkdir()
                    break
                except FileExistsError:
                    number += 1
                    topic = f"{slug}-{number}"
            with (directory / QUESTION_FILE).open("x", encoding="utf-8") as file:
                file.write(question)
        except OSError as error:
            log(f"could not save topic: {error}")
            return self.reply(500, doc("Topic not saved", "Could not save your question.", topics=True))
        self.reply(303, "", [("Location", topic_url("", topic))])

    def act(self, form):
        """Ask box and selection: 'ask'/'explain' link a new page and request it; 'change' requests an edit."""
        kind = form.get("kind")
        text = " ".join(form.get("text", "").split())[:500]
        path = self.action_path(form)
        if not (path and path.is_file() and text and kind in ("ask", "explain", "change")):
            return self.reply(400, "bad request", ctype="text/plain")
        result = {}
        if kind == "change":
            request = PageRequest(path, kind, text)
            if writer:
                if not start_generation(request, form.get("store", "")):
                    return self.reply(409, "This page already has a pending edit", ctype="text/plain")
                result["go"] = topic_url(form.get("store", ""), form["topic"]) + path.name + "?edit"
                return self.reply(200, json.dumps(result), ctype="application/json")
            msg = request.message()
            notify(msg)
        else:
            request = self.link_new_page(path, kind, text)
            result["go"] = topic_url(form.get("store", ""), form["topic"]) + request.path.name
            if writer:
                start_generation(request, form.get("store", ""))
                return self.reply(200, json.dumps(result), ctype="application/json")
            wake_generation(request.path, request)
            msg = request.message()
        if agent.MODE == "none":
            result.update(manual=True, msg=f"[lazy-wiki] {msg}")
        elif agent_name == "OpenCode" and kind == "change":
            result["recovery"] = f"[lazy-wiki] {msg}"
        self.reply(200, json.dumps(result), ctype="application/json")

    def link_new_page(self, path, kind, text):
        """Link a not-yet-written page from `path` and describe the request."""
        name = new_page_name(path.parent, text)
        new, href = path.parent / f"{name}.md", f"{name}.md"
        md = path.read_text(errors="replace")
        label = text.replace("[", "(").replace("]", ")")
        if kind == "explain":
            md = link_selection(md, text, href) or add_dig_deeper(md, f"Explain: {label}", href)
        else:
            md = add_dig_deeper(md, label, href)
        path.write_text(md)
        return PageRequest(new, kind, text, path.name)

    def do_GET(self):
        raw, _, query = self.path.partition("?")
        if raw == "/_status":
            topic = parse_qs(query).get("topic", [""])[0]
            if topic:
                path = checked_page(ROOT, topic, "index")
                if path is None or not path.is_file():
                    return self.not_found()
            return self.reply(200, json.dumps({"pid": os.getpid(), "wake": current_wake()}),
                              [("Cache-Control", "no-store")], ctype="application/json")
        if raw == "/_marked.js":
            return self.reply(200, MARKED, [("Cache-Control", "max-age=86400")], ctype="text/javascript; charset=utf-8")
        if raw == "/_search":
            params = {k: v[0] for k, v in parse_qs(query).items()}
            return self.search(params.get("q", "").strip()[:200], params.get("scope", "repo"),
                               params.get("store", ""), params.get("topic", ""))
        parts = [p for p in raw.split("/") if p]
        if not parts:
            return self.get_topics(query)
        store_key = ""
        if parts[0] in ("_worktrees", "_wikis"):
            if len(parts) < 3:
                return self.not_found()
            route, store_key, *parts = parts
            if (route == "_worktrees") != (store_key in RELATED):
                return self.not_found()
        topic, page = parts[0], (parts[1] if len(parts) > 1 else "index").removesuffix(".md")
        if len(parts) > 2 or not NAME.match(topic) or not NAME.match(page):
            return self.not_found()
        if (info := store_info(store_key)) is None:
            return self.not_found()
        if len(parts) == 1 and not raw.endswith("/"):  # relative links need the trailing slash
            return self.reply(301, "", [("Location", topic_url(store_key, topic))])
        store, roots = info
        path = checked_page(store, topic, page)
        if path is None:
            return self.not_found()
        writable = store_writable(store_key, roots)
        if query == "ready":
            if not path.is_file() and self.stub_request(path) is None:
                return self.not_found()
            if writable and not writer:
                wake_generation(path)
            return self.reply(200, "ready" if path.is_file() else "waiting", [("Cache-Control", "no-store")], ctype="text/plain")
        if query == "draft":
            if not writable or not (writer or stream_stdin):
                return self.not_found()
            if not path.is_file() and self.stub_request(path) is None:
                return self.not_found()
            return self.draft_status(path)
        if query == "edit" and writable and writer and path.is_file():
            request = self.active_request(path)
            if request:
                return self.draft_page(request, store_key)
            return self.reply(303, "", [("Location", raw)])
        if path.is_file():
            return self.get_page(topic, page, path, query, store_key, writable)
        if (request := self.stub_request(path)) is None:
            return self.not_found("Not found. Only requested topics and pages linked from an existing page are generated.")
        if not writable:
            return self.reply(404, doc("Context root", "Open this wiki from its context root to generate missing pages.",
                                       page=path, store_key=store_key))
        self.get_stub(request, store_key)

    def search(self, query, scope, store_key, topic):
        info = store_info(store_key)
        if (info is None or scope not in ("topic", "repo", "all")
                or (topic and not NAME.fullmatch(topic)) or (scope == "topic" and not topic)):
            return self.reply(400, doc("Search", "Unknown search scope.", topics=True))
        stores = wiki_stores(WIKIS, ROOT) if scope == "all" else [(store_key, info[0])]
        pages, incomplete = collect(stores, topic if scope == "topic" else None) if query else ([], False)
        try:
            results, semantic = rank(query, pages)
        except OSError as error:
            return self.reply(500, doc("Search", str(error), topics=True, store_key=store_key, search=(topic, scope)))
        labels = {key: wiki_label(key) for key in {item[0] for item, _, _ in results} if key}
        items = "".join(
            f'<li><a href="{html.escape(topic_url(key, name) + path.name, quote=True)}">{html.escape(title)}</a> '
            f'<small>{html.escape(name)}{f" ({html.escape(labels[key])})" if key else ""}</small>'
            f'<p class="snippet">{html.escape(text)}</p></li>'
            for (key, name, path), title, text in results)
        message = f"Results for {query}" if query else "Enter a search term."
        content = f'<h1>{html.escape(message)}</h1>' + (f'<ul id="search-results">{items}</ul>' if items else '<p>No saved pages found.</p>' if query else '')
        if pages and not semantic:
            content += "<p><small>Semantic search unavailable. Matching words only.</small></p>"
        if incomplete:
            content += "<p>Some pages could not be searched; results may be incomplete.</p>"
        self.reply(200, doc("Search", "", content=content, topics=True, store_key=store_key, search=(topic, scope)),
                   [("Cache-Control", "no-store")])

    def stub_request(self, path):
        if path.resolve() != path or not path.parent.is_dir():
            return None
        if writer and path.name == "index.md" and (question := topic_question(path.parent)):
            return PageRequest(path, "topic", question)
        if is_stub(path.parent, path.stem):
            return PageRequest(path)

    @staticmethod
    def active_request(path):
        key = str(path)
        with lock:
            if active := pending.get(key):
                return active[0]
            if failed := failures.get(key):
                return failed[1]
        return None

    def draft_status(self, path):
        key = str(path)
        with lock:
            error, _ = failures.get(key, ("", None))
            draft = drafts.get(key, "")
            running = writer is not None and key in pending
            state = "failed" if error else "ready" if path.is_file() and not running else "generating"
            requests = [{"id": request, "title": title, "details": details, "options": options}
                        for request, (title, details, options, decision) in permissions.get(key, {}).items()
                        if not decision.done()]
        if stream_stdin and state == "generating":
            wake_generation(path)
        self.reply(200, json.dumps({"state": state, "draft": draft, "error": error, "permissions": requests}),
                   [("Cache-Control", "no-store")], ctype="application/json")

    def draft_page(self, request, store_key, copy_request=""):
        path = request.path
        topic, page = path.parent.name, path.stem
        retry = ""
        if writer:
            retry = (f'<form method="post" action="/_retry">'
                     f'<input type="hidden" name="token" value="{TOKEN}">'
                     f'<input type="hidden" name="topic" value="{topic}">'
                     f'<input type="hidden" name="page" value="{page}">'
                     f'<input type="hidden" name="store" value="{store_key}">'
                     '<button id="draft-retry" hidden>Retry</button></form>')
        copy = COPY.format(label="Copy request", text=html.escape(copy_request)) if copy_request else ""
        content = (f'<main class="waiting">{waiting_heading(request)}<p id="draft-status" role="status">Generating…</p>'
                   f'{copy}<div id="draft-permissions" data-token="{TOKEN}" data-topic="{topic}" data-page="{page}" data-store="{store_key}"></div>'
                   f'{retry}<article id="draft-preview" hidden></article></main>'
                   f'<script type="module">{DRAFT}</script>')
        self.reply(202, doc("Generating page", "", markdown=True, content=content,
                            nav=nav(path.parent, page), page=path, store_key=store_key))

    def get_topics(self, query):
        topics = topic_dirs(ROOT)
        shared = [(key, roots[0], path) for key, (store, roots) in RELATED.items()
                   for path in topic_dirs(store) if (path / "index.md").is_file()]
        shared.sort(key=lambda item: (str(item[1]), item[2].name))
        # A new topic dir bumps ROOT; its first page bumps the topic dir.
        directories = [ROOT, *topics, *(store for store, _ in RELATED.values()), *(p for _, _, p in shared)]
        mtime = f"{max(d.stat().st_mtime_ns for d in directories)}-{agent.MODE}"
        if query == "mtime":
            return self.reply(200, mtime, ctype="text/plain")
        context = active_context(CONTEXT_ROOTS)
        title = f"{context.name} wiki" if context and context.name else "Repository wiki"
        example = "How is this repository organized?"
        if writer and store_writable("", CONTEXT_ROOTS):
            intro = ('<form id="topic-start" method="post" action="/_topic">'
                     f'<input type="hidden" name="token" value="{TOKEN}">'
                     '<label for="topic-question">What would you like to know?</label>'
                     f'<div><input id="topic-question" name="question" type="text" maxlength="{QUESTION_LIMIT}" '
                     'aria-describedby="topic-example" required><button>Ask</button></div>'
                     f'<p id="topic-example">Example: {example}</p></form>')
        elif writer:
            intro = "<p>No repository context is available to start a topic.</p>"
        else:
            host = html.escape(agent_name) if agent_name else "your coding agent"
            command = {
                "Claude Code": "/lazy-wiki:lazy-wiki",
                "Codex": "$lazy-wiki:lazy-wiki",
                "Pi": "/skill:lazy-wiki",
                "omp": "/skill:lazy-wiki",
            }.get(agent_name)
            invocation = f'<code>{command}</code> {example}' if command else "Use lazy-wiki to explain how this repository is organized."
            intro = (f"<p>To start a new topic, send this to {host} in chat:</p><blockquote>{invocation}</blockquote>"
                     + acp_picker("/"))

        def item(path, key="", workspace=None):
            url = topic_url(key, path.name)
            label = topic_title(path)
            if not label and not ((index := checked_page(path.parent, path.name, "index")) and index.is_file()):
                label = topic_question(path)
                if not (label and writer and store_writable(key, store_info(key)[1])):
                    first = first_saved_page(path)
                    url = url + first if first else ""
            label = html.escape(label or path.name)
            link = f'<a href="{html.escape(url)}">{label}</a>' if url else f"{label} <small>(no index yet)</small>"
            return f'<li>{link}{f" <small>({html.escape(workspace.name)})</small>" if workspace else ""}</li>'

        saved = f'<ul>{"".join(item(path) for path in topics)}</ul>' if topics else "<p>No topics yet.</p>"
        worktrees = "".join(item(path, key, workspace) for key, workspace, path in shared)
        if worktrees:
            worktrees = f"<h2>Worktree wikis</h2><ul>{worktrees}</ul>"
        content = f'<main id="topic-home"><h1>{html.escape(title)}</h1>{intro}<h2>Saved topics</h2>{saved}{worktrees}</main>'
        self.reply(200, doc(title, "", content=content, mtime=mtime))

    def get_page(self, topic, page, path, query, store_key, writable):
        topic_dir = path.parent
        if not writer:
            with lock:
                pending.pop(str(path), None)
                drafts.pop(str(path), None)
        # Any page in the topic changing, or a new request, reloads open pages, so the tree stays current.
        context = active_context(store_info(store_key)[1])
        context_version = hashlib.sha256(os.fsencode(context)).hexdigest()[:12] if context else "unavailable"
        md = path.read_text(errors="replace")
        with lock:
            stubs = {name: ("failed; retry" if str(topic_dir / f"{name}.md") in failures else
                             "manual request" if current_wake() == "none" else
                            "awaiting agent" if str(topic_dir / f"{name}.md") in pending else "generate page")
                     for name in links(md) if not (topic_dir / f"{name}.md").is_file()} if writable else {}
        state_version = hashlib.sha256(json.dumps(stubs, sort_keys=True).encode()).hexdigest()[:12]
        mtime = f"{max(p.stat().st_mtime_ns for p in topic_dir.glob('*.md'))}-{len(generating(topic_dir))}-{agent.MODE}-{context_version}-{state_version}"
        if query == "mtime":
            return self.reply(200, mtime, ctype="text/plain")
        self.reply(200, doc(f"{topic}/{page}", html.escape(md), markdown=True, mtime=mtime, nav=nav(topic_dir, page),
                            copy_path=True, page=path, editable=writable,
                            warnings=lint(md) if writable else (), store_key=store_key, stubs=stubs))

    def get_stub(self, request, store_key):
        """Generate a requested page and show a waiting page."""
        path = request.path
        page = path.stem
        if writer:
            start_generation(request, store_key)
            request = self.active_request(path) or request
            return self.draft_page(request, store_key)
        request, since = wake_generation(path, request)
        message = f"[lazy-wiki] {request.message()}"
        if stream_stdin:
            return self.draft_page(request, store_key, copy_request=message)
        hint = ("No agent connection. Copy the request and paste it into the agent chat." if agent.MODE == "none"
                else f"Requested from the agent {int(time.monotonic() - since)} s ago. "
                     f"Re-sent every {REWAKE_S // 60} min; if nothing comes, copy the request and paste it into the agent chat.")
        copy = COPY.format(label="Copy request", text=html.escape(message))
        picker = acp_picker(topic_url(store_key, path.parent.name) + path.name)
        content = (f'<main class="waiting">{waiting_heading(request)}<p>{hint}</p>{copy}{picker}'
                   '<p>This page checks every 3 s and reloads when the page is ready.</p></main>')
        self.reply(202, doc("Generating page", "", refresh=True, markdown=True, content=content,
                            nav=nav(path.parent, page), page=path, store_key=store_key))

    def log_message(self, fmt, *args):
        pass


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



def write_pidfile(pidfile):
    """Record this server so a later session can find and stop it; note a server that is still running."""
    previous = ""
    old, _ = read_pidfile(pidfile)
    if old and old.is_alive():
        previous = f"previous {old.pid} {old.url}\n"
        log(f"another server is still running: pid {old.pid} {old.url}")
    pidfile.write_text(f"{os.getpid()}\n{URL}\n{previous}")


def open_writer(args):
    command = shlex.split(args.acp_command) if args.acp_command is not None else COMMANDS[args.acp]
    if not command or not shutil.which(command[0]):
        raise ValueError(f"ACP command not found: {command[0] if command else '(empty)'}")
    return Writer(command, args.acp_completion_only), args.acp or args.host or Path(command[0]).name


def serve(args):
    """Handle `lwiki serve` (options in cli.py); blocks until the server stops."""
    global ROOT, RELATED, WIKIS, CONTEXT_ROOTS, LAUNCH_WORKSPACE, URL, writer, stream_stdin, agent_name, adapter_name
    workspace = Path.cwd().resolve()
    LAUNCH_WORKSPACE = workspace
    host = args.host or next((host for env, host in (
        ("CODEX_THREAD_ID", "codex"), ("OMPCODE", "omp"),
        ("CLAUDECODE", "claude"), ("OPENCODE", "opencode"),
    ) if os.environ.get(env)), "")
    if args.acp or args.acp_command is not None:
        try:
            writer, adapter = open_writer(args)
        except (OSError, ValueError) as error:
            sys.exit(f"lazy-wiki: {error}")
        adapter_name = AGENT_NAMES.get(adapter, adapter)
    elif args.acp_completion_only:
        sys.exit("lazy-wiki: --acp-completion-only requires an ACP adapter")
    agent_name = AGENT_NAMES.get(host, "")
    ROOT = storage_root(workspace, args.root)
    try:
        CONTEXT_ROOTS = prepare_store(ROOT, workspace)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"lazy-wiki: {error}")
    default = default_root(workspace).resolve()
    if ROOT == default:  # only when not overridden
        migrate_local_docs()
    WIKIS = default.parent
    RELATED = related_stores(ROOT, workspace, WIKIS)
    if not writer:
        agent.MODE = wake_mode(args.notify_stdout)
        stream_stdin = args.stream_stdin and args.notify_stdout
    if stream_stdin:
        threading.Thread(target=read_live_drafts, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    URL = f"http://127.0.0.1:{srv.server_port}/"
    pidfile = ROOT / "server.pid"
    write_pidfile(pidfile)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # run the cleanup below on kill
    log(f"url {URL} root {ROOT} wake {current_wake()} pid {os.getpid()}")
    if not args.no_open:
        open_viewer(URL + (f"{args.topic}/" if args.topic else ""))
    stop_warming = threading.Event()
    threading.Thread(target=warm_changes, args=(ROOT, stop_warming), daemon=True).start()
    try:
        srv.serve_forever()
    finally:
        stop_warming.set()
        try:
            if writer:
                writer.close()
        finally:
            current, _ = read_pidfile(pidfile)
            if current and current.pid == os.getpid():  # another server may own it now
                pidfile.unlink(missing_ok=True)
