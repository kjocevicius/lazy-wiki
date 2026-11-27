#!/usr/bin/env python3
"""lazy-wiki: serve agent-written markdown pages; ask the agent to write linked pages that don't exist yet."""

import argparse
import html
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
REWAKE_S = 300  # re-send a request if the page still doesn't exist after this long

ROOT = Path()
MODE = "none"
URL = ""
pending: dict[str, float] = {}
lock = threading.Lock()


def log(msg):
    print(f"lazy-wiki: {msg}", file=sys.stderr, flush=True)


def wake_mode(notify_stdout):
    # Only an explicit flag picks stdout: env vars can't tell whether anyone reads it.
    if notify_stdout:
        return "stdout"
    if os.environ.get("CODEX_THREAD_ID") and shutil.which("codex"):
        return "codex"
    if os.environ.get("HC_TERMINAL_ID"):
        return "hc"
    return "none"


def notify(msg):
    """Send the agent a request: 'generate <path> ...' or 'change <path>: ...'."""
    global MODE
    if MODE == "stdout":
        print(f"LAZYWIKI {msg}", flush=True)
    elif MODE == "codex":
        try:
            result = subprocess.run(
                ["codex", "queue", "--thread", os.environ["CODEX_THREAD_ID"],
                 "--message", f"[lazy-wiki] {msg}", "--resume"],
                capture_output=True, text=True, timeout=10)
            if result.returncode:
                raise RuntimeError(result.stderr.strip() or f"exit {result.returncode}")
            if result.stderr.strip():
                log(f"codex queue: {result.stderr.strip()}")
        except (OSError, subprocess.TimeoutExpired, RuntimeError) as e:
            log(f"codex queue failed; copy the request from the browser: {e}")
            MODE = "none"
    elif MODE == "hc":
        # Popen: hc send can wait up to 60 s for the user's unfinished draft.
        subprocess.Popen(["hc", "send", os.environ["HC_TERMINAL_ID"], f"[lazy-wiki] {msg}"],
                         stdout=subprocess.DEVNULL, stderr=sys.stderr)
    log(f"requested via {MODE}: {msg}")


def open_viewer(url):
    """terminal-browser beside the agent (herdr: split the agent's own pane), else the default browser."""
    term = os.environ.get("HC_TERMINAL_ID")
    try:
        if shutil.which("terminal-browser") and term and shutil.which("herdr-app"):
            ls = json.loads(subprocess.run(["herdr-app", "ls"], capture_output=True, text=True, check=True).stdout)
            pane = next(t["pane"] for s in ls["spaces"] for tab in s["tabs"] for t in tab["terminals"]
                        if t["terminal"] == term)
            subprocess.run(["herdr-app", "do", "pane.split", "--pane", pane, "--direction", "right",
                            "--argv", json.dumps(["terminal-browser", "open", url])], capture_output=True, check=True)
            return log(f"opened {url} beside {term}")
        if shutil.which("terminal-browser") and not term:
            # shortcut: untested outside herdr; new-tab opens a split when run without a TTY (per its --help).
            p = subprocess.Popen(["terminal-browser", "new-tab", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                if p.wait(timeout=5) == 0:
                    return log(f"opened {url} in terminal-browser")
            except subprocess.TimeoutExpired:
                return log(f"opened {url} in terminal-browser")
    except (OSError, subprocess.CalledProcessError, StopIteration, KeyError, ValueError) as e:
        log(f"terminal-browser failed: {e}")
    webbrowser.open(url)
    log(f"opened {url} in the default browser")


def links(md):
    """Same-folder page names a page links to, in order."""
    out = []
    for _, href in LINK.findall(md):
        name = href.removeprefix("./")
        if name.endswith(".md") and NAME.match(name := name.removesuffix(".md")) and name not in out:
            out.append(name)
    return out


def is_stub(topic_dir, page):
    """A missing page may be generated only if an existing page in the topic links to it."""
    return any(page in links(md.read_text(errors="replace")) for md in topic_dir.glob("*.md"))


def generating(topic_dir):
    """Names of pages in the topic that were requested and aren't written yet."""
    with lock:
        return {Path(k).stem for k in pending if Path(k).parent == topic_dir}


def page_tree(topic_dir, current):
    """Markdown list of written and generating pages, nested under the page that first links to them."""
    lines, seen, gen = [], set(), generating(topic_dir)

    def walk(name, depth):
        path = topic_dir / f"{name}.md"
        if name in seen or not (path.is_file() or name in gen):
            return
        seen.add(name)
        if not path.is_file():  # "#gen" makes the CSS add a spinner
            link = f"[{name}]({name}.md#gen)"
            return lines.append("  " * depth + (f"- **{link}**" if name == current else f"- {link}"))
        text = path.read_text(errors="replace")
        title = text.partition("\n")[0].lstrip("# ").replace("[", "").replace("]", "").strip() or name
        lines.append("  " * depth + (f"- **{title}**" if name == current else f"- [{title}]({name}.md)"))
        for child in links(text):
            walk(child, depth + 1)

    walk("index", 0)
    return "\n".join(lines)


def lint(md):
    """Page-format limit violations (see SKILL.md), shown as a banner on the page."""
    fence = False
    sec, counts, sections = None, {}, set()
    for line in md.splitlines():
        if line.startswith("```"):
            fence = not fence
        elif fence:
            continue
        elif line.startswith("## "):
            sec = line[3:].strip().lower()
            sections.add(sec)
        elif line.strip() and not line.startswith(("# ", "commit ")) and sec != "dig deeper":
            counts[sec] = counts.get(sec, 0) + 1
    out = [] if "answer" in sections else ["no ## Answer section"]
    for name, limit in (("answer", 5), ("details", 5), ("caveats", 4)):
        if counts.get(name, 0) > limit:
            out.append(f"{name.capitalize()}: {counts[name]} lines (max {limit})")
    if (total := sum(counts.values())) > 15:
        out.append(f"{total} text lines (max 15)")
    return out


def new_page_name(topic_dir, text):
    """Next free '<n>-<slug>' name in the topic, numbered after every written or linked page."""
    names = {p.stem for p in topic_dir.glob("*.md")}
    for md in topic_dir.glob("*.md"):
        names.update(links(md.read_text(errors="replace")))
    n = max((int(m[1]) for x in names if (m := re.match(r"(\d+)-", x))), default=0) + 1
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-") or "page"
    return f"{n}-{slug}"


def link_selection(md, sel, href):
    """Turn the first occurrence of selected text (outside code fences) into a link; None if not found."""
    pattern = re.compile(r"\s+".join(map(re.escape, sel.split())))
    parts = re.split(r"(^```.*?^```[^\n]*$)", md, flags=re.S | re.M)  # odd indexes are fenced blocks
    for i in range(0, len(parts), 2):
        m = pattern.search(parts[i])
        if m and not re.search(r"[\[\]`]", m[0]):  # don't nest links or split inline code
            parts[i] = f"{parts[i][:m.start()]}[{m[0]}]({href}){parts[i][m.end():]}"
            return "".join(parts)
    return None


def add_dig_deeper(md, label, href):
    """Append a numbered link to the page's Dig deeper section (created if missing)."""
    lines = md.rstrip("\n").split("\n")
    if "## Dig deeper" not in lines:
        end = len(lines) - (lines[-1].startswith("commit ") if lines else 0)
        lines[end:end] = ["## Dig deeper", ""]
    start = lines.index("## Dig deeper") + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith(("## ", "commit "))), len(lines))
    while end > start and not lines[end - 1].strip():
        end -= 1
    n = sum(bool(re.match(r"\d+\. ", x)) for x in lines[start:end]) + 1
    lines[end:end] = [f"{n}. [{label}]({href})"] + ([""] if end < len(lines) and lines[end].strip() else [])
    return "\n".join(lines) + "\n"


STYLE = """<style>
:root{color-scheme:dark}
body{background:#0d1117;color:#e6edf3;font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;max-width:860px;margin:0 auto;padding:24px}
a{color:#4493f8}
h1,h2{border-bottom:1px solid #30363d;padding-bottom:.3em}
code,pre{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;background:#161b22;border-radius:6px}
code{padding:.2em .4em;font-size:85%}
pre{padding:16px;overflow:auto;white-space:pre-wrap}
pre code{padding:0;font-size:inherit}
table{border-collapse:collapse}th,td{border:1px solid #30363d;padding:6px 13px}
blockquote{margin:0;padding:0 1em;color:#9198a1;border-left:.25em solid #30363d}
body{padding-bottom:72px}
button{background:#21262d;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:3px 10px;cursor:pointer}
#bar{position:fixed;top:8px;right:8px;display:flex;gap:6px}#bar form{margin:0}
#ask{position:fixed;bottom:0;left:0;right:0;display:flex;gap:6px;margin:0;padding:10px max(12px,calc(50vw - 430px));background:#0d1117;border-top:1px solid #30363d}
#ask input{flex:1;background:#161b22;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:6px 10px}
#sel{position:absolute;z-index:9}
#lint{background:#3b2e00;border:1px solid #9e6a03;border-radius:6px;padding:6px 10px;margin:8px 0}
nav{font-size:13px;margin-top:24px;border-top:1px solid #30363d}nav ul{padding-left:1.2em}
nav a[href$="#gen"]::after{content:"";display:inline-block;width:.7em;height:.7em;margin-left:.4em;border:2px solid #9198a1;border-top-color:transparent;border-radius:50%;animation:spin 1s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
@media(min-width:1360px){nav{position:fixed;top:48px;left:16px;width:calc(50vw - 470px);max-width:320px;max-height:calc(100vh - 140px);overflow:auto;margin:0;border:0}}
</style>"""
# The token stops other websites from posting a stop request to this localhost port.
TOKEN = secrets.token_urlsafe(16)
STOP = (f'<form method="post" action="/_stop" onsubmit="return confirm(\'Stop the lazy-wiki server?\')">'
        f'<input type="hidden" name="token" value="{TOKEN}"><button>Stop server</button></form>')
# Copies a page path or request text, so the user can paste it into the agent chat.
COPY = ('<button data-text="{text}" onclick="navigator.clipboard.writeText(this.dataset.text)'
        '.then(() => this.textContent = \'Copied\', () => prompt(\'Copy this:\', this.dataset.text))">{label}</button>')
# Renders the escaped markdown in <pre id="md"> client-side; raw HTML in pages is shown as text, not run.
# shortcut: mermaid (3.5 MB) loads from a CDN only on pages that use it; vendor it if pages must work offline.
RENDER = """<script src="/_marked.js"></script><script type="module">
marked.use({renderer: {html: ({text}) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;")}});
const src = document.getElementById("md"), out = document.createElement("article");
out.innerHTML = marked.parse(src.textContent);
src.replaceWith(out);
const tree = document.getElementById("nav");  // page tree: sidebar on wide screens, below the page otherwise
if (tree) { const nav = document.createElement("nav"); nav.innerHTML = marked.parse(tree.textContent); tree.replaceWith(nav); }
const blocks = out.querySelectorAll("code.language-mermaid");
if (blocks.length) {
  try {
    const {default: mermaid} = await import("https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs");
    mermaid.initialize({startOnLoad: false, theme: "dark", securityLevel: "strict"});
    for (const code of blocks) {
      const div = document.createElement("div");
      div.className = "mermaid";
      div.textContent = code.textContent;
      code.parentElement.replaceWith(div);
    }
    await mermaid.run();
  } catch (e) { console.error("mermaid failed; blocks stay as code", e); }
}
const y = sessionStorage.getItem(location.pathname);  // set by the live reload below
if (y) { sessionStorage.removeItem(location.pathname); scrollTo(0, +y); }
</script>"""
# Polls the page's file mtime; reloads, keeping the scroll position, when the agent rewrites the file.
LIVE = """<script>
setInterval(async () => {{
  const r = await fetch(location.pathname + "?mtime").catch(() => null);
  const typing = document.querySelector("#ask input")?.value;  // don't drop a half-written question
  if (r?.ok && !typing && await r.text() !== "{mtime}") {{ sessionStorage.setItem(location.pathname, scrollY); location.reload(); }}
}}, 2000);
</script>"""
# Ask box, "Create page" on text selection, and the limit banner's Fix button; all post to /_act.
ACTIONS = """<form id="ask"><input name="q" autocomplete="off" placeholder="Ask a follow-up, or describe a change to this page">
<button name="kind" value="ask">Ask</button><button name="kind" value="change">Change page</button></form>
<button id="sel" hidden>Create page</button>
<script>
async function act(kind, text) {
  const r = await fetch("/_act", {method: "POST", body: new URLSearchParams({...LW, kind, text})});
  if (!r.ok) return alert(await r.text());
  const j = await r.json();
  if (j.manual) prompt("No agent connection. Copy this into the agent chat:", j.msg);
  if (j.go) location.href = j.go;
  else document.querySelector("#ask input").placeholder = "Requested: " + text;
}
const ask = document.getElementById("ask"), sel = document.getElementById("sel");
ask.addEventListener("submit", e => {
  e.preventDefault();
  const q = ask.q.value.trim();
  if (q) { act(e.submitter?.value || "ask", q); ask.q.value = ""; }
});
document.addEventListener("mouseup", e => {
  if (e.target === sel) return;
  const s = getSelection(), text = s.toString().trim();
  const article = document.querySelector("article");
  if (!text || text.length > 200 || !article?.contains(s.anchorNode)) return void (sel.hidden = true);
  const r = s.getRangeAt(0).getBoundingClientRect();
  Object.assign(sel.style, {left: `${r.left + scrollX}px`, top: `${r.bottom + scrollY + 4}px`});
  sel.dataset.text = text;
  sel.hidden = false;
});
sel.addEventListener("mousedown", e => e.preventDefault());  // keep the selection while clicking
sel.addEventListener("click", () => { sel.hidden = true; act("explain", sel.dataset.text); });
document.querySelectorAll(".fix").forEach(b => b.onclick = () => act("change", "fix page format: " + b.dataset.text));
</script>"""
MARKED = (Path(__file__).with_name("marked.min.js")).read_text()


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
            f'<pre id="md">{body}</pre>{f'<pre id="nav">{nav}</pre>' if nav else ""}{RENDER if markdown else ""}{LIVE.format(mtime=mtime) if mtime else ""}{extra}')


def nav(topic_dir, page):
    tree = page_tree(topic_dir, page)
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

    def do_POST(self):
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()).items()}
        if form.get("token") != TOKEN:
            return self.reply(403, doc("forbidden", "Forbidden."))
        if self.path == "/_act":
            return self.act(form)
        if self.path != "/_stop":
            return self.reply(404, doc("not found", "Not found."))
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
            result["go"] = f"/{topic}/{href}"
        notify(msg)
        if MODE == "none":
            result.update(manual=True, msg=f"[lazy-wiki] {msg}")
        self.reply(200, json.dumps(result), ctype="application/json")

    def do_GET(self):
        raw, _, query = self.path.partition("?")
        if raw == "/_marked.js":
            return self.reply(200, MARKED, ctype="text/javascript; charset=utf-8")
        parts = [p for p in raw.split("/") if p]
        if not parts:
            topics = sorted((d for d in ROOT.iterdir() if d.is_dir()), key=lambda d: -d.stat().st_mtime)
            # A new topic dir bumps ROOT; its first page bumps the topic dir.
            mtime = str(max([ROOT.stat().st_mtime_ns] + [d.stat().st_mtime_ns for d in topics]))
            if query == "mtime":
                return self.reply(200, mtime, ctype="text/plain")
            return self.reply(200, doc("lazy-wiki", html.escape("# lazy-wiki\n" + ("\n".join(
                f"- [{d.name}]({d.name}/)" for d in topics) or "No topics yet.")), markdown=True, mtime=mtime))
        topic, page = parts[0], (parts[1] if len(parts) > 1 else "index").removesuffix(".md")
        if len(parts) > 2 or not NAME.match(topic) or not NAME.match(page):
            return self.reply(404, doc("not found", "Not found."))
        if len(parts) == 1 and not raw.endswith("/"):  # relative links need the trailing slash
            return self.reply(301, "", [("Location", f"/{topic}/")])
        topic_dir, path = ROOT / topic, ROOT / topic / f"{page}.md"
        if path.is_file():
            with lock:
                pending.pop(str(path), None)
            # Any page in the topic changing, or a new request, reloads open pages, so the tree stays current.
            mtime = f"{max(p.stat().st_mtime_ns for p in topic_dir.glob('*.md'))}-{len(generating(topic_dir))}"
            if query == "mtime":
                return self.reply(200, mtime, ctype="text/plain")
            md = path.read_text(errors="replace")
            return self.reply(200, doc(f"{topic}/{page}", html.escape(md), markdown=True, mtime=mtime, nav=nav(topic_dir, page),
                                       copy=("Copy path", str(path)), page=(topic, page), warnings=lint(md)))
        if not topic_dir.is_dir() or not is_stub(topic_dir, page):
            return self.reply(404, doc("not found", "Not found. Only pages linked from an existing page are generated."))
        with lock:
            since = pending.get(str(path))
            send = since is None or time.time() - since > REWAKE_S
            if send:
                since = pending[str(path)] = time.time()
        if send:
            notify(f"generate {path}")
        request = f"[lazy-wiki] generate {path}"
        hint = (f"No agent connection: click Copy request and paste it into the agent chat:\n{request}" if MODE == "none"
                else f"Requested from the agent {int(time.time() - since)} s ago. "
                     f"Re-sent every {REWAKE_S // 60} min; if nothing comes, Copy request and paste it into the agent chat.")
        self.reply(202, doc(f"generating {page}", html.escape(
            f"Generating `{topic}/{page}.md`\n\n{hint}\n\nThis page reloads every 3 s. Reload by hand if your browser ignores refresh."),
            refresh=True, markdown=True, nav=nav(topic_dir, page), copy=("Copy request", request)))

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


def main():
    global ROOT, MODE, URL
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(os.environ.get("LAZY_WIKI_ROOT") or default_root()),
                    help="default: env LAZY_WIKI_ROOT, else ~/.lazy-wiki/<cwd-with-dashes>; relative to cwd (the repo root)")
    ap.add_argument("--port", type=int, default=0, help="0 picks a free port")
    ap.add_argument("--topic", help="topic to open in the browser on startup (default: the topic list)")
    ap.add_argument("--no-open", action="store_true", default=bool(os.environ.get("LAZY_WIKI_NO_OPEN")),
                    help="don't open a browser (also set by env LAZY_WIKI_NO_OPEN)")
    ap.add_argument("--notify-stdout", action="store_true",
                    help="print requests to stdout; only when the harness watches it (omp service notify)")
    args = ap.parse_args()
    ROOT = args.root.expanduser().resolve()
    try:  # exit 1 = inside the repo and not ignored; 128 = outside any repo
        near = next(d for d in (ROOT, *ROOT.parents) if d.is_dir())  # git compares real paths; ROOT may not exist yet
        if subprocess.run(["git", "-C", near, "check-ignore", "-q", ROOT], capture_output=True).returncode == 1:
            sys.exit(f"lazy-wiki: {ROOT} is in the repo but not git-ignored; ignore it or set LAZY_WIKI_ROOT")
    except OSError:
        pass  # no git: nothing to commit by mistake
    ROOT.mkdir(parents=True, exist_ok=True)
    meta = ROOT / "metadata.json"  # lets a later session or app find where to resume
    if not meta.exists():
        meta.write_text(json.dumps({"context-root": os.getcwd()}, indent=2) + "\n")
    if ROOT == default_root().resolve():  # only when not overridden
        migrate_local_docs()
    MODE = wake_mode(args.notify_stdout)
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    URL = f"http://127.0.0.1:{srv.server_port}/"
    pidfile = ROOT / "server.pid"  # lets a later session find and stop this server
    previous = ""
    try:  # a server still running keeps sending its browser's requests to its own session
        old_pid, old_url = pidfile.read_text().split("\n")[:2]
        os.kill(int(old_pid), 0)
        previous = f"previous {old_pid} {old_url}\n"
        log(f"another server is still running: pid {old_pid} {old_url}")
    except (OSError, ValueError):
        pass
    pidfile.write_text(f"{os.getpid()}\n{URL}\n{previous}")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # run the cleanup below on kill
    log(f"url {URL} root {ROOT} wake {MODE} pid {os.getpid()}")
    if not args.no_open:
        open_viewer(URL + (f"{args.topic}/" if args.topic else ""))
    try:
        srv.serve_forever()
    finally:
        if pidfile.is_file() and pidfile.read_text().startswith(f"{os.getpid()}\n"):  # another server may own it now
            pidfile.unlink()


if __name__ == "__main__":
    main()
