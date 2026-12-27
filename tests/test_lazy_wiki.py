"""Runtime and host-session regression tests."""

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

from lazy_wiki import agent, codex_status, search
from lazy_wiki import server as lazy_wiki
from lazy_wiki.pages import link_selection, lint, publish

DEPTH = "\n## Details\n1. Evidence.\n\n## Dig deeper\n1. [Why?](stub)\n2. [How?](stub)\n"

CLI = [sys.executable, "-m", "lazy_wiki"]
ENV = {k: v for k, v in os.environ.items() if k not in ("OMPCODE", "HC_TERMINAL_ID", "CODEX_THREAD_ID", "CLAUDECODE", "OPENCODE")}


def offline_cli(immediate_rewake=False):
    """Run the CLI without downloading an embedding model."""
    setup = "from lazy_wiki import search; search._model = False; "
    if immediate_rewake:
        setup += "from lazy_wiki import server; server.REWAKE_S = 0; "
    return [sys.executable, "-c", setup + "from lazy_wiki.cli import main; main()"]


def get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read().decode()


def server_url(process):
    output = []
    for line in process.stderr:
        if line.startswith("lazy-wiki: url "):
            return line.split()[2]
        output.append(line)
    raise RuntimeError("Server failed to start:\n" + "".join(output))


class LazyWiki(unittest.TestCase):
    def test_agent_launch_uses_chat_even_with_an_adapter_on_path(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "opencode").symlink_to(sys.executable)
            p = self.start("--notify-stdout", "--agent", "opencode", env={**ENV, "PATH": folder})
            self.assertEqual(json.loads(get(self.url + "_status")[1])["wake"], "stdout")
            self.assertEqual(get(self.url + "t/a.md")[0], 202)
            p.terminate()
            self.assertIn("LAZYWIKI generate", p.communicate(timeout=5)[0])

    def test_preflight_refuses_unignored_storage_before_creating_it(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["git", "init", "-q", folder], check=True)
            root = Path(folder) / "wiki"
            result = subprocess.run([*CLI,
                                     "--root", str(root), "prepare", "a-topic"],
                                    cwd=folder, capture_output=True, text=True, check=False)
            self.assertIn("not git-ignored", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertFalse(root.exists())

    def test_cli_resolves_a_linked_stub_to_its_question(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            command = [*CLI, "--root", folder]
            def cli(*args, check=True):
                return subprocess.run([*command, *args], cwd=root, capture_output=True, text=True, check=check)

            cli("prepare", "topic")
            topic = root / "topic"
            (topic / "index.md").write_text("# A topic\n[Why?](1-why.md)\n")
            request = json.loads(cli("resolve", f"[lazy-wiki] generate {topic / '1-why.md'}").stdout)
            self.assertEqual(request["question"], "Why?")
            self.assertEqual(request["parent"], str(topic / "index.md"))
            self.assertNotEqual(cli("resolve", f"generate {topic / 'unlinked.md'}", check=False).returncode, 0)
            self.assertEqual(json.loads(cli("list").stdout), [{"topic": "topic", "title": "A topic"}])

    def test_cli_searches_saved_pages_by_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for topic, title in (("t", "In t"), ("u", "In u")):
                (root / topic).mkdir()
                (root / topic / "index.md").write_text(f"# {title}\n\nA needle here.\n")
            def search(*args, query="needle", check=True):
                result = subprocess.run([*offline_cli(), "--root", folder, "search", query, *args], cwd=root,
                                        capture_output=True, text=True, check=check)
                return json.loads(result.stdout) if check else result
            self.assertEqual({r["title"] for r in search()["results"]}, {"In t", "In u"})
            self.assertEqual(search("--topic", "t")["results"], [{
                "path": str(root / "t" / "index.md"), "topic": "t", "title": "In t", "snippet": "A needle here."}])
            self.assertIn("Invalid topic", search("--topic", "../u", check=False).stderr)
            self.assertIn("Enter a search term", search(query=" \t ", check=False).stderr)

    def test_cli_publishes_new_and_edited_drafts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            def cli(*args, check=True):
                result = subprocess.run([*CLI, "--root", str(root / "wiki.md store"),
                                         *args], cwd=root, capture_output=True, text=True, check=check)
                return json.loads(result.stdout) if check else result

            prepared = cli("prepare", "topic")
            page, draft = Path(prepared["page"]), Path(prepared["draft"])
            draft.write_text("# A topic\n\n## Answer\nOriginal answer.\n" + DEPTH)
            self.assertTrue(cli("publish", page, draft, "--commit", prepared["commit"])["published"])
            self.assertFalse(draft.exists())
            request = f"change {page}: Clarify the answer."
            edit = cli("resolve", "--edit", request)
            edited = Path(edit["draft"])
            page.write_text(page.read_text().replace("Original answer.", "A newer answer."))
            edited.write_text(edited.read_text().replace("Original answer.", "Edited answer."))
            stale = cli("publish", page, edited, "--revision", edit["revision"], check=False)
            self.assertIn("changed while you were editing", stale.stderr)
            self.assertIn("A newer answer.", page.read_text())
            edit = cli("resolve", "--edit", request)
            edited = Path(edit["draft"])
            edited.write_text(edited.read_text().replace("A newer answer.", "Edited answer.\n" * 6))
            saved = cli("publish", page, edited, "--revision", edit["revision"])
            self.assertTrue(saved["published"])
            self.assertEqual(saved["warnings"], ["Answer: 6 lines (max 5)"])
            self.assertIn("Edited answer.", page.read_text())

    def test_publisher_stamps_commit_and_allocates_distinct_stub_names(self):
        with tempfile.TemporaryDirectory() as folder:
            topic = Path(folder).resolve()
            (topic / "1-used.md").touch()
            target = topic / "index.md"
            publish(target, "# Title\n\n## Answer\nAn answer.\n\n## Details\n1. Evidence.\n\n"
                            "## Dig deeper\n1. [Why?](stub)\n2. [Why?](stub)", commit="1234567")
            self.assertIn("[Why?](2-why.md)\n2. [Why?](3-why.md)", target.read_text())
            self.assertTrue(target.read_text().endswith("commit 1234567\n"))

    def test_publisher_rejects_an_invalid_initial_page(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder).resolve() / "index.md"
            with self.assertRaisesRegex(ValueError, "section order"):
                publish(target, "# Title\n## Details\n1. Evidence.\n## Answer\nAn answer.\n"
                                "## Dig deeper\n1. [Why?](stub)\n2. [How?](stub)")
            self.assertFalse(target.exists())

    def test_publisher_keeps_an_over_limit_page_but_lenient_mode_alone_skips_structure(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder).resolve() / "index.md"
            page = "# Title\n\n## Answer\n" + "Line.\n" * 6 + "\n## Dig deeper\n- Just text\n"
            with self.assertRaisesRegex(ValueError, "Dig deeper") as rejected:
                publish(target, page)
            self.assertNotIn("Answer: 6 lines", str(rejected.exception))
            self.assertFalse(target.exists())
            self.assertTrue(publish(target, page, commit="1234567", strict=False))
            self.assertIn("Line.\n" * 6, target.read_text())
            self.assertIn("Answer: 6 lines (max 5)", lint(target.read_text()))

    def test_status_returns_the_ready_topic_url_and_wake_mode(self):
        p = self.start("--notify-stdout")
        result = subprocess.run([*CLI, "--root", str(self.root),
                                 "status", "t", "--pid", str(p.pid)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["url"], self.url + "t/")
        self.assertEqual(json.loads(result.stdout)["wake"], "stdout")

    def test_resume_reports_pages_that_cite_changed_files(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder)
            root = workspace / "wiki"
            def git(*args):
                return subprocess.check_output(["git", "-C", workspace, *args], text=True).strip()

            git("init", "-q")
            (workspace / "source.py").write_text("old\n")
            git("add", "source.py")
            git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "start")
            before = git("rev-parse", "--short", "HEAD")
            (workspace / "source.py").write_text("new\n")
            git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qam", "change")
            topic = root / "topic"
            topic.mkdir(parents=True)
            (topic / "index.md").write_text(f"# Topic\nSee `source.py:1`.\n\ncommit {before}\n")
            result = subprocess.run([*CLI, "--root", str(root),
                                     "resume", "topic"], cwd=workspace, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["possibly_stale"], {"index.md": ["source.py"]})

    def test_cli_generates_a_page_with_acp_outside_the_checkout(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "wiki"
            (root / "topic").mkdir(parents=True)
            (root / "topic" / "index.md").write_text("# Topic\n[detail](detail.md)\n")
            adapter = base / "adapter.py"
            adapter.write_text(f"DEPTH = {DEPTH!r}\n" + '''import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request: continue
    method = request["method"]
    if method == "initialize": result = {"protocolVersion": request["params"]["protocolVersion"]}
    elif method == "session/new": result = {"sessionId": "test"}
    elif method == "session/prompt":
        print(json.dumps({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "test", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "# Detail\\n\\n## Answer\\nA page.\\n" + DEPTH}}}}), flush=True)
        result = {"stopReason": "end_turn"}
    else: result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
''')
            process = subprocess.Popen([*CLI, "serve", "--root", str(root), "--no-open", "--acp-command",
                                        shlex.join([sys.executable, str(adapter)])], cwd=base, env=ENV,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                url = server_url(process)
                self.assertEqual(get(url + "topic/detail.md")[0], 202)
                for _ in range(160):
                    state = json.loads(get(url + "topic/detail.md?draft")[1])
                    if state["state"] != "generating":
                        break
                    time.sleep(0.05)
                self.assertEqual(state["state"], "ready", state.get("error"))
                self.assertEqual((root / "topic" / "detail.md").read_text(), "# Detail\n\n## Answer\nA page.\n" +
                                 DEPTH.replace("[Why?](stub)", "[Why?](1-why.md)").replace("[How?](stub)", "[How?](2-how.md)") +
                                 "\ncommit unavailable\n")
            finally:
                process.terminate()
                try:
                    process.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()

    def test_opencode_acp_is_available_by_name(self):
        from lazy_wiki.acp_writer import COMMANDS
        self.assertIn("opencode", COMMANDS)
        self.assertEqual(COMMANDS["opencode"], ("opencode", "acp"))
        self.assertEqual(lazy_wiki.AGENT_NAMES["opencode"], "OpenCode")

    def test_opencode_change_exposes_request_for_recovery(self):
        self.start("--notify-stdout", "--agent", "opencode")
        body = get(self.url + "t/")[1]
        token = re.search(r'"token": "([^\"]+)"', body)[1]
        form = urllib.parse.urlencode({"token": token, "topic": "t", "page": "index", "kind": "change", "text": "Clarify the flow"}).encode()
        with urllib.request.urlopen(urllib.request.Request(self.url + "_act", data=form)) as response:
            result = json.load(response)
        self.assertIn("recovery", result)
        self.assertIn("Clarify the flow", result["recovery"])

    def start(self, *args, env=ENV, context_roots=None, immediate_rewake=False, root=None):
        self.root = root or Path(tempfile.mkdtemp())
        if root is None:
            (self.root / "t").mkdir()
            (self.root / "t" / "index.md").write_text("# T\n[deeper](a.md) [ext](https://x.dev)\n")
        if context_roots:
            (self.root / "metadata.json").write_text(json.dumps({"context-roots": [str(root) for root in context_roots]}))
        entry = [*offline_cli(immediate_rewake), "serve"]
        p = subprocess.Popen([*entry, "--root", self.root, "--no-open", *args], env=env, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.communicate)  # runs after kill: reaps and closes pipes
        self.addCleanup(p.kill)
        self.url = server_url(p)
        return p

    def test_pages_and_stubs(self):
        self.start()
        code, body = get(self.url + "t/")
        self.assertEqual(code, 200)
        self.assertIn('name="viewport" content="width=device-width, initial-scale=1"', body)
        self.assertIn('title="Copy and paste requests into chat">Manual</span>', body)
        self.assertIn('<a href="/">Topics</a>', body)
        self.assertIn('<a id="current-topic" href="/t/">T</a>', body)
        self.assertRegex(body, r'<details id="tools"><summary>Tools</summary><div>.*>Copy path</button>.*>Stop server</button>')
        self.assertIn('data-stubs="{&quot;a&quot;: &quot;manual request&quot;}"', body)
        self.assertEqual(get(self.url + "_marked.js")[0], 200)  # pages render with it
        code, body = get(self.url + "t/a.md")
        self.assertEqual(code, 202)
        self.assertIn('<a id="current-topic" href="/t/">T</a>', body)
        self.assertIn('<h1 class="pending-question">deeper</h1>', body)
        self.assertIn('>Copy request</button><textarea hidden readonly aria-label="Copy request text"', body)
        self.assertIn('http-equiv="refresh"', body)
        self.assertIn(f'data-text="[lazy-wiki] generate {(self.root / "t" / "a.md").resolve()}"', body)  # wake none: user pastes it
        self.assertEqual(get(self.url + "t/b.md")[0], 404)  # not linked: never generated
        self.assertEqual(get(self.url + "t/..%2fx")[0], 404)
        before = get(self.url + "?mtime")[1]
        (self.root / "u").mkdir()
        self.assertNotEqual(get(self.url + "?mtime")[1], before)  # topic list reloads on a new topic
        (self.root / "t" / "a.md").write_text("# A <b>\n")
        self.assertNotIn('&quot;a&quot;', re.search(r'data-stubs="([^"]*)"', get(self.url + "t/")[1])[1])
        code, body = get(self.url + "t/a")
        self.assertEqual(code, 200)
        self.assertIn("# A &lt;b&gt;", body)
        before = get(self.url + "t/a.md?mtime")[1]
        os.utime(self.root / "t" / "a.md", ns=(0, int(before.split("-")[0]) + 1))  # an agent rewrite changes mtime
        self.assertNotEqual(get(self.url + "t/a.md?mtime")[1], before)  # open pages reload on this

    def test_manual_home_shows_how_to_start_and_lists_saved_topics(self):
        self.start("--host", "codex")
        (self.root / "t" / "index.md").write_text("# Topics [with] <brackets>\n")
        fallback = self.root / "unfinished"
        fallback.mkdir()
        (fallback / "child.md").write_text("# Saved child\n")
        code, body = get(self.url)
        self.assertEqual(code, 200)
        self.assertIn(f"<h1>{Path.cwd().name} wiki</h1>", body)
        self.assertIn("<code>$lazy-wiki:lazy-wiki</code> How is this repository organized?", body)
        self.assertNotIn('id="topic-start"', body)
        self.assertIn('<a href="/t/">Topics [with] &lt;brackets&gt;</a>', body)
        self.assertIn('<a href="/unfinished/child.md">unfinished</a>', body)
        self.assertIn('<a id="current-topic" href="/unfinished/child.md">unfinished</a>',
                      get(self.url + "unfinished/child.md")[1])
        token = re.search(r'name="token" value="([^"]+)"', body)[1]
        request = urllib.request.Request(self.url + "_topic", data=urllib.parse.urlencode(
            {"token": token, "question": "Can manual mode create a topic?"}).encode())
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request)
        self.assertEqual(error.exception.code, 404)
        error.exception.close()

    def test_page_tree(self):
        self.start()
        (self.root / "t" / "a.md").write_text("# A\n[B](b.md) [back](index.md)\n")
        (self.root / "t" / "b.md").write_text("# B\n[top](./index.md)\n")  # cycles must not repeat pages
        self.assertIn("- [T](index.md)\n  - [A](a.md)\n    - **B**\n", get(self.url + "t/b.md")[1])
        (self.root / "t" / "b.md").write_text("# B\n[C](c.md)\n")
        before = get(self.url + "t/a.md?mtime")[1]
        self.assertIn("    - **[c](c.md#gen)**\n", get(self.url + "t/c.md")[1])  # generating page shows the tree
        self.assertIn("    - [c](c.md#gen)\n", get(self.url + "t/a.md")[1])  # with a spinner on other pages
        self.assertNotEqual(get(self.url + "t/a.md?mtime")[1], before)  # open pages reload to show it

    def test_waiting_page_can_check_completion_without_triggering_generation(self):
        p = self.start("--notify-stdout")
        self.assertEqual(get(self.url + "t/a.md?ready"), (200, "waiting"))
        self.assertEqual(get(self.url + "t/missing.md?ready")[0], 404)
        (self.root / "t" / "a.md").write_text("# Done\n")
        self.assertEqual(get(self.url + "t/a.md?ready"), (200, "ready"))
        p.terminate()
        self.assertEqual(p.communicate(timeout=5)[0], "")

    def test_polls_resend_the_original_explain_request(self):
        p = self.start("--notify-stdout", "--stream-stdin", immediate_rewake=True)
        body = get(self.url + "t/")[1]
        token = re.search(r'"token": "([^"]+)"', body)[1]
        form = urllib.parse.urlencode({"token": token, "topic": "t", "page": "index", "kind": "explain",
                                       "text": 'a "quoted" phrase'}).encode()
        with urllib.request.urlopen(urllib.request.Request(self.url + "_act", data=form)) as response:
            route = json.load(response)["go"].lstrip("/")
        waiting = get(self.url + route)[1]
        self.assertIn('<h1 class="pending-question">Explain &quot;a &quot;quoted&quot; phrase&quot;</h1>', waiting)
        self.assertIn('<a id="current-topic" href="/t/">T</a>', waiting)
        self.assertEqual(get(self.url + route + "?ready"), (200, "waiting"))
        self.assertEqual(get(self.url + route + "?draft")[0], 200)
        p.terminate()
        requests = p.communicate(timeout=5)[0].splitlines()
        self.assertEqual(len(requests), 4)
        self.assertIn('explain "a "quoted" phrase" as used in index.md', requests[0])
        self.assertEqual(requests, [requests[0]] * 4)

    def test_link_selection_skips_tilde_fences(self):
        self.assertEqual(link_selection("~~~text\nphrase\n~~~\n\nphrase\n", "phrase", "1.md"),
                         "~~~text\nphrase\n~~~\n\n[phrase](1.md)\n")

    def test_search_saved_pages(self):
        self.start()
        (self.root / "t" / "a.md").write_text("# Findable **title**\n\nA unique **needle** here.\n`LAZY_WIKI_ROOT`\n")
        (self.root / "t" / "_notes.md").write_text("# Private notes\nneedle\n")
        code, body = get(self.url + "_search?q=needle")
        self.assertEqual(code, 200)
        self.assertIn("Findable title", body)
        self.assertIn('/t/a.md', body)
        self.assertIn('<p class="snippet">A unique needle here. LAZY_WIKI_ROOT</p>', body)
        self.assertNotIn("Private notes", body)
        self.assertNotIn("_notes.md", body)
        self.assertIn("Findable title", get(self.url + "_search?q=needle+unique")[1])
        self.assertIn("Findable title", get(self.url + "_search?q=LAZY_WIKI_ROOT")[1])

    def test_search_preserves_code_identifiers_and_matches_soft_line_breaks(self):
        self.start()
        (self.root / "t" / "a.md").write_text("# Use `foo_bar_baz`\nA unique\n**needle** here.\n")
        self.assertIn("Use foo_bar_baz", get(self.url + "_search?q=foo_bar_baz")[1])
        self.assertIn("Use foo_bar_baz", get(self.url + "_search?q=unique+needle")[1])

    def test_search_scopes(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.start(env={**ENV, "HOME": home})
        (self.root / "t" / "a.md").write_text("# In t\nneedle\n")
        (self.root / "u").mkdir()
        (self.root / "u" / "b.md").write_text("# In u\nneedle\n")
        page = get(self.url + "t/a.md")[1]
        self.assertIn('<option value="topic" selected>', page)
        self.assertIn('<input type="hidden" name="topic" value="t">', page)
        topic = get(self.url + "_search?q=needle&scope=topic&topic=t")[1]
        self.assertIn("In t", topic)
        self.assertNotIn("In u", topic)
        self.assertIn('<option value="topic" selected>', topic)  # the next search keeps the scope
        self.assertIn('<a id="current-topic" href="/t/">T</a>', topic)
        repo = get(self.url + "_search?q=needle&scope=repo")[1]
        self.assertIn("In t", repo)
        self.assertIn("In u", repo)
        self.assertNotIn('id="current-topic"', repo)
        for scope in ("repo", "all"):
            result = get(self.url + f"_search?q=needle&scope={scope}&topic=u")[1]
            self.assertIn('<a id="current-topic" href="/u/b.md">u</a>', result)
        missing = get(self.url + "_search?q=needle&scope=topic&topic=missing")[1]
        self.assertNotIn('id="current-topic"', missing)
        self.assertEqual(get(self.url + "_search?q=needle&scope=topic&topic=../u")[0], 400)
        self.assertIn("Enter a search term.", get(self.url + "_search?q=++")[1])
        self.assertEqual(get(self.url + "_search?q=needle&store=nope")[0], 400)

    def test_search_ranks_semantic_hits_and_centers_snippets(self):
        long = "filler " * 60 + "the needle sits here " + "tail " * 60
        self.assertIn("the needle sits here", search.snippet("needle", long))
        self.assertLessEqual(len(search.snippet("needle", long)), search.SNIPPET + 2)
        self.assertTrue(search.snippet("needle", "filler " * 60 + "the needle sits here").endswith("needle sits here"))
        pages = [("exact", "# Exact\n\nneedle\n", "exact"), ("close", "# Close\n\nsynonym\n", "close"),
                 ("far", "# Far\n\nunrelated\n", "far")]
        with patch.object(search, "semantic_scores", lambda query, texts: [0.5, 0.9, 0.1]):
            results, semantic = search.rank("needle", pages)
        self.assertTrue(semantic)
        self.assertEqual([item for item, _, _ in results], ["exact", "close", "far"])
        with patch.object(search, "semantic_scores", lambda query, texts: None):
            self.assertEqual(search.rank("needle", pages), ([("exact", "Exact", "needle")], False))
            tied = [("one", "# Test\n\nFirst needle.\n\nSecond needle.", "one")]
            self.assertEqual(search.rank("needle", tied)[0], [("one", "Test", "First needle.")])

    def test_search_uses_page_content_instead_of_commit_footer(self):
        prose = "A map connects each page to its children."
        for footer in ("commit 104eab0", "commit unavailable"):
            with self.subTest(footer=footer):
                pages = [("tree", f"# Page tree\n\n{prose}\n\n{footer}\n\n", "tree")]
                with patch.object(search, "semantic_scores",
                                  lambda _query, texts: [0.9 if "\ncommit " in text else 0.1 for text in texts]):
                    self.assertEqual(search.rank("diagram", pages), ([("tree", "Page tree", prose)], True))
                with patch.object(search, "semantic_scores", return_value=None):
                    self.assertEqual(search.rank(footer.split()[-1], pages), ([], False))

    def test_search_previews_the_answer_unless_a_passage_matches_the_query(self):
        answer = "Pages are organized by their same-folder links."
        detail = "`page_tree` walks the links in document order."
        markdown = (
            f"# Page tree\n\n## Answer\n\n{answer}\n\n## Details\n\n{detail}\n\n"
            "```text\n## Dig deeper\nfenced_identifier\n```\n\n"
            "## Caveats\n\nCitations reflect the working tree.\n\n"
            "## Dig deeper\n\n[Topic about marmots](more.md)\n"
        )
        pages = [("tree", markdown, "tree")]
        with patch.object(search, "semantic_scores",
                          lambda _query, texts: [0.9 if "Citations" in text else 0.1 for text in texts]):
            self.assertEqual(search.rank("diagram", pages), ([("tree", "Page tree", answer)], True))
            self.assertEqual(search.rank("page_tree", pages), ([("tree", "Page tree", detail.replace("`", ""))], True))
        with patch.object(search, "semantic_scores", return_value=None):
            self.assertEqual(search.rank("marmots", pages), ([], False))
            self.assertIn("fenced_identifier", search.rank("fenced_identifier", pages)[0][0][2])

    def test_search_falls_back_when_the_model_cannot_initialize(self):
        pages = [("exact", "# Found\n\nneedle\n", "exact")]
        backend = Mock()
        backend.TextEmbedding.side_effect = ValueError("model unavailable")
        with (patch.dict(sys.modules, {"fastembed": backend}),
              patch.object(search, "_model", None),
              patch.object(search, "log") as log):
            self.assertEqual(search.rank("needle", pages), ([("exact", "Found", "needle")], False))
            log.assert_called_once_with("semantic search unavailable: model unavailable")

    def test_search_reuses_persisted_vectors(self):
        import numpy as np

        model = Mock()
        model.embed.side_effect = [[np.array([1., 0.])], [np.array([0., 1.])]]
        model.query_embed.side_effect = lambda _: iter([np.array([1., 0.])])
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
            search, VECTOR_DB=Path(folder) / ".lazy-wiki" / "vectors.sqlite3", _model=model
        ):
            self.assertEqual(search.semantic_scores("question", ["first"]), [1.])
            model.embed.reset_mock()
            texts = ["second", "first", "second"]
            self.assertEqual(search.semantic_scores("question", texts), [0., 1., 0.])
            model.embed.assert_called_once_with(["second"], batch_size=search.BATCH_SIZE)

    def test_warming_embeds_only_changed_passages(self):
        import numpy as np

        model = Mock()
        model.embed.side_effect = lambda texts, **kwargs: [np.ones(2) for _ in texts]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            topic = root / "topic"
            topic.mkdir()
            page = topic / "page.md"
            page.write_text("# Title\n\nOriginal.")
            (topic / "unchanged.md").write_text("# Other\n\nUnchanged.")
            with patch.multiple(search, VECTOR_DB=root / "vectors.sqlite3", _model=model):
                search.warm_page(page)
                model.embed.reset_mock()

                def polling_steps():
                    page.write_text("# Title\n\nOriginal.\n\nNew passage.")
                    yield False  # Scan the edit.
                    yield True   # Stop polling.

                stop = Mock()
                stop.wait.side_effect = polling_steps()
                search.warm_changes(root, stop)
                model.embed.assert_called_once_with(["Title\nNew passage."], batch_size=search.BATCH_SIZE)
                model.embed.reset_mock()
                search.passage_vectors(model, ["Title\nOriginal.", "Title\nNew passage."])
                model.embed.assert_not_called()

    def test_search_reports_unusable_cache(self):
        model = Mock()
        with (tempfile.TemporaryDirectory() as folder,
              patch.multiple(search, VECTOR_DB=Path(folder), _model=model),
              self.assertRaisesRegex(OSError, "Could not use search cache")):
            search.semantic_scores("question", ["uncached"])
        model.embed.assert_not_called()

    def test_stop(self):
        p = self.start()

        def post(token):
            return urllib.request.urlopen(urllib.request.Request(
                self.url + "_stop", data=f"token={token}".encode()))

        with self.assertRaises(urllib.error.HTTPError) as e:  # other sites can't know the token
            post("guess")
        e.exception.close()
        token = re.search(r'name="token" value="([^"]+)"', get(self.url + "t/")[1])[1]
        self.assertEqual((self.root / "server.pid").read_text().split()[0], str(p.pid))  # later sessions stop it by pid
        post(token).close()
        self.assertEqual(p.wait(timeout=5), 0)
        self.assertFalse((self.root / "server.pid").exists())

    def test_previous_server(self):
        self.start()
        first = (self.root / "server.pid").read_text().split("\n")[:2]
        p = subprocess.Popen([*CLI, "serve", "--root", self.root, "--no-open"], env=ENV, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        self.assertIn("another server is still running", p.stderr.readline())
        p.stderr.readline()  # url line: pidfile written
        self.assertEqual((self.root / "server.pid").read_text().split("\n")[2], f"previous {first[0]} {first[1]}")

    def test_not_ignored_root(self):
        repo = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", repo], check=True)
        env = {**ENV, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "XDG_CONFIG_HOME": str(repo)}  # no user ignores
        r = subprocess.run([*CLI, "serve", "--root", "local_docs/lazy-wiki", "--no-open"], cwd=repo, env=env, capture_output=True, text=True, timeout=10, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not git-ignored", r.stderr)
        self.assertFalse((repo / "local_docs").exists())

    def test_default_root_per_cwd(self):
        home, cwd = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()).resolve()
        (cwd / "local_docs/lazy-wiki/old").mkdir(parents=True)  # old default root: moved over
        (cwd / "local_docs/lazy-wiki/old/index.md").write_text("# Old\n")
        p = subprocess.Popen([*CLI, "serve", "--no-open"], cwd=cwd, env={**ENV, "HOME": str(home)},
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        server_url(p)  # root set up; report startup failures instead of looping at EOF
        root = home / ".lazy-wiki" / str(cwd).replace("/", "-").replace(".", "-").replace("_", "-")
        self.assertEqual(json.loads((root / "metadata.json").read_text()), {"context-roots": [str(cwd)]})
        self.assertTrue((root / "server.pid").is_file())
        self.assertEqual((root / "old" / "index.md").read_text(), "# Old\n")
        self.assertFalse((cwd / "local_docs/lazy-wiki").exists())

    def test_notify_stdout(self):
        p = self.start("--notify-stdout", "--agent", "omp")
        self.assertIn('title="Follow-ups over stdout">omp - Live session</span>', get(self.url + "t/a.md")[1])
        get(self.url + "t/a.md")  # deduplicated
        p.terminate()
        self.assertEqual(p.communicate(timeout=5)[0], f"LAZYWIKI generate {(self.root / 't' / 'a.md').resolve()}\n")
        self.assertFalse((self.root / "server.pid").exists())  # cleaned up on kill too

    def test_main_checkout_discovers_and_migrates_worktree_wikis(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            main, worktree = base / "main checkout", base / "linked checkout"
            subprocess.run(["git", "init", "-q", main], check=True)
            subprocess.run(["git", "-C", main, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                            "commit", "-qm", "Initial", "--allow-empty"], check=True)
            subprocess.run(["git", "-C", main, "worktree", "add", "-q", "--detach", worktree], check=True)
            storage = base / "home" / ".lazy-wiki"
            store = storage / re.sub(r"[^A-Za-z0-9-]", "-", str(worktree))
            topic = store / "shared"
            topic.mkdir(parents=True)
            metadata = store / "metadata.json"
            metadata.write_text(json.dumps({"context-root": str(worktree), "extra": True}))
            (topic / "index.md").write_text("# Worktree index\n[Child](child.md) [Missing](missing.md)\n")
            (topic / "child.md").write_text("# Worktree child\n")
            local = storage / re.sub(r"[^A-Za-z0-9-]", "-", str(main)) / "shared"
            local.mkdir(parents=True)
            (local / "index.md").write_text("# Main index\n")
            other = storage / "-elsewhere-repo"
            (other / "notes").mkdir(parents=True)
            (other / "metadata.json").write_text(json.dumps({"context-roots": [str(base / "elsewhere repo")]}))
            (other / "notes" / "index.md").write_text("# Elsewhere index\n\nA unique zebra fact.\n[Gone](gone.md)\n")
            env = {**ENV, "HOME": str(storage.parent)}
            for key in ("LAZY_WIKI_ROOT", "XDG_CONFIG_HOME"):
                env.pop(key, None)
            with subprocess.Popen([*offline_cli(), "serve", "--no-open"], cwd=main, env=env, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                try:
                    url = server_url(process)
                    route = f"_worktrees/{store.name}/shared/"
                    self.assertIn(f'<a href="/{route}">Worktree index</a>', get(url)[1])
                    self.assertIn("# Main index", get(url + "shared/")[1])
                    self.assertNotIn("Worktree child", get(url + "_search?q=child&scope=repo")[1])
                    self.assertIn(f'href="/{route}child.md"', get(url + "_search?q=child&scope=all")[1])
                    zebra = "_wikis/-elsewhere-repo/notes/"
                    self.assertNotIn("Elsewhere index", get(url + "_search?q=zebra&scope=repo")[1])
                    found = get(url + "_search?q=zebra&scope=all")[1]
                    self.assertIn(f'href="/{zebra}index.md"', found)
                    self.assertIn("<small>notes (elsewhere repo)</small>", found)
                    other_page = get(url + zebra)[1]
                    self.assertIn("# Elsewhere index", other_page)
                    self.assertNotIn('"token":', other_page)  # read-only: no ask box or edits
                    self.assertEqual(get(url + zebra + "gone.md")[0], 404)
                    self.assertEqual(get(url + "_worktrees/-elsewhere-repo/notes/")[0], 404)
                    self.assertEqual(get(url + f"_wikis/{store.name}/shared/")[0], 404)
                    scoped = get(url + "_search?q=zebra&scope=repo&store=-elsewhere-repo&topic=notes")[1]
                    self.assertIn("Elsewhere index", scoped)
                    self.assertNotIn("Worktree child", get(url + "_search?q=child&scope=repo&store=-elsewhere-repo")[1])
                    self.assertIn('name="store" value="-elsewhere-repo"', scoped)
                    self.assertIn(f'<a id="current-topic" href="/{zebra}">Elsewhere index</a>', scoped)
                    (other / "metadata.json").write_text(json.dumps({"context-roots": "invalid"}))
                    found = get(url + "_search?q=zebra&scope=all")[1]
                    self.assertIn("<small>notes (-elsewhere-repo)</small>", found)
                    cli = json.loads(subprocess.check_output([*offline_cli(), "search", "zebra", "--all"],
                                                            cwd=main, env=env, text=True))
                    self.assertEqual(cli["results"][0]["path"], str(other / "notes" / "index.md"))
                    self.assertIn("# Worktree index", get(url + route)[1])
                    self.assertIn(f"Context root <code>{worktree}</code>", get(url + route)[1])
                    child = get(url + route + "child.md")[1]
                    self.assertIn("# Worktree child", child)
                    self.assertIn(f'<a id="current-topic" href="/{route}">Worktree index</a>', child)
                    code, blocked_page = get(url + route + "missing.md")
                    self.assertEqual(code, 404)
                    self.assertIn(f'<a id="current-topic" href="/{route}">Worktree index</a>', blocked_page)
                    resolve = [*CLI, "resolve", f"generate {topic / 'missing.md'}"]
                    blocked = subprocess.run(resolve, cwd=main, env=env, capture_output=True, text=True, check=False)
                    self.assertIn("Wiki is not writable", blocked.stderr)
                    self.assertEqual(json.loads(metadata.read_text()), {
                        "context-roots": [str(worktree), str(main)], "extra": True,
                    })
                    subprocess.run(["git", "-C", main, "worktree", "remove", worktree], check=True)
                    body = get(url + route)[1]
                    self.assertIn(f"Context root <code>{main}</code>", body)
                    token = re.search(r'"token": "([^"]+)"', body)[1]
                    code, waiting = get(url + route + "missing.md")
                    self.assertEqual(code, 202)
                    self.assertIn(f'<a id="current-topic" href="/{route}">Worktree index</a>', waiting)
                    self.assertIn('<h1 class="pending-question">Missing</h1>', waiting)
                    allowed = subprocess.check_output(resolve, cwd=main, env=env, text=True)
                    self.assertEqual(json.loads(allowed)["question"], "Missing")
                    request = urllib.request.Request(url + "_act", data=urllib.parse.urlencode({
                        "token": token, "store": store.name, "topic": "shared", "page": "index",
                        "kind": "ask", "text": "Why?",
                    }).encode())
                    with urllib.request.urlopen(request) as response:
                        self.assertEqual(json.load(response)["go"], f"/{route}1-why.md")
                    self.assertIn("[Why?](1-why.md)", (topic / "index.md").read_text())
                finally:
                    process.terminate()
                    process.communicate(timeout=5)

    def wait_for_draft(self, predicate, page="a", topic="t"):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            code, body = get(self.url + f"{topic}/{page}.md?draft")
            self.assertEqual(code, 200)
            snapshot = json.loads(body)
            if predicate(snapshot):
                return snapshot
            time.sleep(0.03)
        self.fail(f"Draft did not reach the expected state: {snapshot}")

    def test_live_session_can_preview_and_publish_its_own_file(self):
        p = self.start("--notify-stdout", "--stream-stdin", "--agent", "omp")
        body = get(self.url + "t/a.md")[1]
        self.assertIn("draft-preview", body)
        self.assertIn('title="Draft preview">omp - Live session</span>', body)
        self.assertIn('<a id="current-topic" href="/t/">T</a>', body)
        self.assertIn('<h1 class="pending-question">deeper</h1>', body)
        target = self.root.resolve() / "t" / "a.md"
        self.assertEqual(p.stdout.readline().strip(), f"LAZYWIKI generate {target}")
        p.stdin.write(json.dumps({"path": str(target), "draft": "# A draft"}) + "\n")
        p.stdin.flush()
        self.wait_for_draft(lambda snapshot: snapshot["draft"] == "# A draft")
        self.assertFalse(target.exists())
        target.write_text("# A finished page\n")
        self.wait_for_draft(lambda snapshot: snapshot["state"] == "ready")
        self.assertIn("# A finished page", get(self.url + "t/a.md")[1])
        p.terminate()
        self.assertEqual(p.wait(timeout=5), 0)

    def start_acp(self, *args, context_roots=None, root=None):
        folder, script = self.fake_acp_agent()
        self.start("--acp-command", shlex.join([sys.executable, str(script)]), *args,
                   context_roots=context_roots, root=root)
        return folder

    def test_manual_server_switches_to_an_installed_acp_agent(self):
        folder, script = self.fake_acp_agent()
        bin_dir = folder / "bin"
        bin_dir.mkdir()
        adapter = bin_dir / "pi-acp"
        adapter.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(script))}\n")
        adapter.chmod(0o755)
        self.start(env={**ENV, "PATH": f"{bin_dir}{os.pathsep}{ENV['PATH']}"})
        home = get(self.url)[1]
        self.assertIn('<option value="pi">Pi</option>', home)
        token = re.search(r'name="token" value="([^"]+)"', home)[1]
        code, waiting = get(self.url + "t/a.md")  # a chat request is now pending
        self.assertEqual(code, 202)
        self.assertIn('<input type="hidden" name="next" value="/t/a.md">', waiting)

        def pick(agent, back):
            data = urllib.parse.urlencode({"token": token, "agent": agent, "next": back}).encode()
            return urllib.request.urlopen(urllib.request.Request(self.url + "_acp", data=data))

        with self.assertRaises(urllib.error.HTTPError) as error:
            pick("missing", "/")
        self.assertEqual(error.exception.code, 400)
        error.exception.close()
        folder.joinpath("finish").write_text("end_turn")
        with pick("pi", "//evil.example/") as response:  # never redirects off the server
            self.assertEqual(response.geturl(), self.url)
            self.assertIn('id="topic-start"', response.read().decode())
        self.assertEqual(get(self.url + "t/a.md")[0], 202)
        self.wait_for_draft(lambda snapshot: snapshot["state"] == "ready")
        self.assertIn("This is the answer.", (self.root / "t" / "a.md").read_text())
        self.assertIn(">Pi - ACP</span>", get(self.url + "t/a.md")[1])

    def fake_acp_agent(self):
        agent_dir = tempfile.TemporaryDirectory()
        self.addCleanup(agent_dir.cleanup)
        folder = Path(agent_dir.name)
        script = folder / "agent.py"
        script.write_text(f"DEPTH = {DEPTH!r}\n" + r"""
import json
import re
import sys
import time
from pathlib import Path

folder = Path(__file__).parent
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    result = {}
    if request["method"] == "initialize":
        result = {"protocolVersion": request["params"]["protocolVersion"]}
    elif request["method"] == "session/new":
        (folder / "cwd").write_text(request["params"]["cwd"])
        with (folder / "sessions").open("a") as log:
            log.write("new\n")
        result = {"sessionId": "test"}
    elif request["method"] == "session/prompt":
        prompt = request["params"]["prompt"][0]["text"]
        with (folder / "calls").open("a") as log:
            log.write("prompt\n")
        if question := re.search(r"(?m)^First question: (.+)$", prompt):
            (folder / "question").write_text(question[1])
        else:
            assert "Link text in index.md: deeper" in prompt or "Clarify the answer" in prompt or "Second question" in prompt
        if (folder / "permission").exists():
            params = {"sessionId": "test", "toolCall": {"toolCallId": "tool", "title": "Read fixture"},
                      "options": [{"optionId": "once", "kind": "allow_once", "name": "Allow once"}]}
            print(json.dumps({"jsonrpc": "2.0", "id": 99, "method": "session/request_permission",
                              "params": params}), flush=True)
            decision = json.loads(sys.stdin.readline())
            assert decision["result"]["outcome"]["optionId"] == "once", decision
        staged = re.search(r"Write the complete Markdown to (.+)\. Leave the wiki", prompt)
        def chunk(text, message_id=None):
            payload = {"sessionId": "test", "update": {"sessionUpdate": "agent_message_chunk",
                       "content": {"type": "text", "text": text}}}
            if message_id is not None:
                payload["update"]["messageId"] = message_id
            print(json.dumps({"jsonrpc": "2.0", "method": "session/update", "params": payload}), flush=True)
        codex_progress = (folder / "codex-progress").exists()
        if not staged:
            if codex_progress:
                chunk("I will check the ", "progress")
                chunk("# heading rules.", "progress")
                chunk("#", "page")
                chunk(" A", "page")
            else:
                chunk("# A")
        deadline = time.monotonic() + 10
        while not (folder / "finish").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        stop = (folder / "finish").read_text()
        if stop == "end_turn":
            page = "# A\n\n## Answer\nThis is the answer.\n" + DEPTH
            if staged:
                Path(staged[1]).write_text(page)
            else:
                chunk(page[3:], "page" if codex_progress else None)
        result = {"stopReason": "end_turn" if stop == "invalid" else stop}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
""")
        return folder, script

    def test_acp_home_starts_and_reopens_a_topic(self):
        def post(url, token, question):
            return urllib.request.urlopen(urllib.request.Request(url + "_topic", data=urllib.parse.urlencode(
                {"token": token, "question": question, "topic": "../outside"}).encode()))

        folder = self.start_acp()
        code, body = get(self.url)
        self.assertEqual(code, 200)
        self.assertIn('id="topic-start" method="post" action="/_topic"', body)
        self.assertIn("Example: How is this repository organized?", body)
        token = re.search(r'name="token" value="([^"]+)"', body)[1]
        question = "../??  & 🧭"
        for bad_token, bad_question, expected in (("", question, 403), (token, "  ", 400)):
            with self.assertRaises(urllib.error.HTTPError) as error:
                post(self.url, bad_token, bad_question)
            self.assertEqual(error.exception.code, expected)
            error.exception.close()
        with post(self.url, token, question) as response:
            self.assertEqual(response.geturl(), self.url + "topic/")
            self.assertEqual(response.status, 202)
            waiting = response.read().decode()
            self.assertIn('<a id="current-topic" href="/topic/">topic</a>', waiting)
            self.assertIn('<h1 class="pending-question">../??  &amp; 🧭</h1>', waiting)
        self.wait_for_draft(lambda snapshot: snapshot["draft"] == "# A", page="index", topic="topic")
        self.assertEqual((folder / "question").read_text(), question)
        self.assertFalse((self.root / "topic" / "index.md").exists())
        self.assertIn('<a href="/topic/">../??  &amp; 🧭</a>', get(self.url)[1])
        self.assertEqual(get(self.url + "topic/unknown.md")[0], 404)
        self.assertEqual(get(self.url + "%2e%2e%2foutside/")[0], 404)
        folder.joinpath("finish").write_text("cancelled")
        self.wait_for_draft(lambda snapshot: snapshot["state"] == "failed", page="index", topic="topic")
        with urllib.request.urlopen(urllib.request.Request(
                self.url + "_stop", data=urllib.parse.urlencode({"token": token}).encode())):
            pass

        restarted = self.start_acp(root=self.root)
        restarted.joinpath("finish").write_text("end_turn")
        token = re.search(r'name="token" value="([^"]+)"', get(self.url)[1])[1]
        self.assertEqual(get(self.url + "topic/")[0], 202)
        self.wait_for_draft(lambda snapshot: snapshot["state"] == "ready", page="index", topic="topic")
        self.assertEqual((restarted / "question").read_text(), question)
        self.assertIn('<a href="/topic/">A</a>', get(self.url)[1])
        with post(self.url, token, question) as response:
            self.assertEqual(response.geturl(), self.url + "topic-2/")
        self.assertEqual({p.name for p in self.root.iterdir() if p.is_dir()}, {"t", "topic", "topic-2"})

    def test_standalone_acp_keeps_one_session_for_followups(self):
        folder = self.start_acp("--notify-stdout", "--agent", "opencode")
        self.assertEqual(json.loads(get(self.url + "_status")[1])["wake"], "acp")
        (folder / "finish").write_text("end_turn")
        (self.root / "t" / "index.md").write_text("# T\n[deeper](a.md) [Second question](b.md)\n")
        for page in ("a", "b"):
            self.assertEqual(get(self.url + f"t/{page}.md")[0], 202)
            self.wait_for_draft(lambda snapshot: snapshot["state"] == "ready", page=page)
        self.assertEqual((folder / "sessions").read_text(), "new\n")
        self.assertEqual((folder / "calls").read_text(), "prompt\nprompt\n")

    def test_acp_change_page_keeps_saved_content_until_the_edit_finishes(self):
        folder = self.start_acp()
        page = self.root / "t" / "index.md"
        original = page.read_text()
        token = re.search(r'"token": "([^"]+)"', get(self.url + "t/")[1])[1]
        form = urllib.parse.urlencode({"token": token, "topic": "t", "page": "index", "kind": "change",
                                       "text": "Clarify the answer"}).encode()
        with urllib.request.urlopen(urllib.request.Request(self.url + "_act", data=form)) as response:
            self.assertEqual(json.load(response)["go"], "/t/index.md?edit")
        code, waiting = get(self.url + "t/index.md?edit")
        self.assertEqual(code, 202)
        self.assertIn('<h1 class="pending-question">Clarify the answer</h1>', waiting)
        self.assertIn('<a id="current-topic" href="/t/">T</a>', waiting)
        self.assertEqual(json.loads(get(self.url + "t/index.md?draft")[1])["state"], "generating")
        self.assertEqual(get(self.url + "t/")[0], 200)
        self.assertEqual(page.read_text(), original)
        (folder / "finish").write_text("end_turn")
        for _ in range(100):
            state = json.loads(get(self.url + "t/index.md?draft")[1])
            if state["state"] != "generating":
                break
            time.sleep(0.05)
        self.assertEqual(state["state"], "ready", state["error"])
        self.assertIn("This is the answer.", page.read_text())

    def test_acp_streams_once_and_only_saves_after_success(self):
        folder = self.start_acp("--agent", "codex")
        (folder / "codex-progress").touch()
        target = self.root / "t" / "a.md"
        for _ in range(2):
            code, body = get(self.url + "t/a.md")
            self.assertEqual(code, 202)
            self.assertIn('title="Draft streaming">Codex - ACP</span>', body)
            self.assertIn('<a id="current-topic" href="/t/">T</a>', body)
            self.assertIn('<h1 class="pending-question">deeper</h1>', body)
        draft = self.wait_for_draft(lambda snapshot: snapshot["draft"] != "")
        self.assertEqual((draft["state"], draft["draft"]), ("generating", "# A"))
        self.assertFalse(target.exists())
        (folder / "finish").write_text("end_turn")
        self.wait_for_draft(lambda snapshot: snapshot["state"] == "ready")
        self.assertEqual((folder / "calls").read_text().splitlines(), ["prompt"])
        self.assertEqual(target.read_text(), "# A\n\n## Answer\nThis is the answer.\n" +
                         DEPTH.replace("[Why?](stub)", "[Why?](1-why.md)").replace("[How?](stub)", "[How?](2-how.md)") +
                         "\ncommit " + subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True))

    def test_acp_runs_in_the_first_available_context_root(self):
        with tempfile.TemporaryDirectory() as folder:
            main = Path(folder).resolve()
            agent = self.start_acp(context_roots=[main / "missing-worktree", main])
            (agent / "finish").write_text("end_turn")
            code, body = get(self.url + "t/a.md")
            self.assertEqual(code, 202)
            self.assertIn(f"Context root <code>{main}</code>", body)
            self.assertIn(f"<h1>{main.name} wiki</h1>", get(self.url)[1])
            self.wait_for_draft(lambda snapshot: snapshot["state"] == "ready")
            self.assertEqual((agent / "cwd").read_text(), str(main))

    def test_acp_completion_only_and_interrupted_retry(self):
        folder = self.start_acp("--acp-completion-only")
        code, body = get(self.url + "t/a.md")
        self.assertEqual(code, 202)
        self.assertIn(f'title="Completed pages">{Path(sys.executable).name} - ACP</span>', body)
        token = re.search(r'name="token" value="([^"]+)"', body)[1]
        self.assertEqual(self.wait_for_draft(lambda _: True)["draft"], "")
        (folder / "finish").write_text("cancelled")
        self.wait_for_draft(lambda snapshot: snapshot["state"] == "failed")
        target = self.root / "t" / "a.md"
        self.assertFalse(target.exists())
        (folder / "finish").write_text("end_turn")
        with urllib.request.urlopen(urllib.request.Request(
                self.url + "_retry", data=urllib.parse.urlencode(
                    {"token": token, "topic": "t", "page": "a"}).encode())) as response:
            self.assertIn(response.status, (200, 202))
        self.wait_for_draft(lambda snapshot: snapshot["state"] == "ready")
        self.assertTrue(target.is_file())
        self.assertEqual((folder / "calls").read_text().splitlines(), ["prompt", "prompt"])

    def test_acp_rejects_an_incomplete_page(self):
        folder = self.start_acp()
        (folder / "finish").write_text("invalid")
        self.assertEqual(get(self.url + "t/a.md")[0], 202)
        failure = self.wait_for_draft(lambda snapshot: snapshot["state"] == "failed")
        self.assertIn("wiki format", failure["error"])
        self.assertFalse((self.root / "t" / "a.md").exists())

    def test_acp_permission_requires_a_browser_decision(self):
        folder = self.start_acp()
        (folder / "permission").touch()
        (folder / "finish").write_text("end_turn")
        _, body = get(self.url + "t/a.md")
        token = re.search(r'data-token="([^"]+)"', body)[1]
        snapshot = self.wait_for_draft(lambda snapshot: snapshot["permissions"])
        permission = snapshot["permissions"][0]
        self.assertEqual(permission["title"], "Read fixture")
        self.assertFalse((self.root / "t" / "a.md").exists())
        with urllib.request.urlopen(urllib.request.Request(
                self.url + "_permission", data=urllib.parse.urlencode(
                    {"token": token, "topic": "t", "page": "a",
                     "request": permission["id"], "option": "once"}).encode())) as response:
            self.assertEqual(response.status, 200)
        self.wait_for_draft(lambda snapshot: snapshot["state"] == "ready")

    def test_acp_publish_preserves_an_existing_page(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder).resolve() / "a.md"
            target.write_text("# Published elsewhere\n")
            publish(target, "# A\n\n## Answer\nThis is the answer.")
            self.assertEqual(target.read_text(), "# Published elsewhere\n")

    def codex_env(self, exit_code=0):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        folder = Path(directory.name)
        executable = folder / "codex"
        executable.write_text(
            f"#!{sys.executable}\nimport json, sys\nfrom pathlib import Path\n"
            f"with Path({str(folder / 'calls')!r}).open('a') as f: f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
            f"sys.exit({exit_code})\n")
        executable.chmod(0o755)
        return {**ENV, "PATH": f"{folder}{os.pathsep}{ENV.get('PATH', '')}", "CODEX_THREAD_ID": "origin-thread"}, folder / "calls"

    def test_notify_codex(self):
        env, calls = self.codex_env()
        self.start(env=env)
        get(self.url + "t/a.md")
        get(self.url + "t/a.md")  # one queue entry despite browser reloads
        body = get(self.url + "t/")[1]
        self.assertIn('title="Codex queue">Codex - Live session</span>', body)
        token = re.search(r'"token": "([^\"]+)"', body)[1]
        instruction = "keep 'quotes' and $(literal) text"
        with urllib.request.urlopen(urllib.request.Request(self.url + "_act", data=urllib.parse.urlencode(
                {"token": token, "topic": "t", "page": "index", "kind": "change", "text": instruction}).encode())) as response:
            self.assertNotIn("manual", json.load(response))
        commands = [json.loads(line) for line in calls.read_text().splitlines()]
        self.assertEqual(commands, [
            ["queue", "--thread", "origin-thread", "--message", f"[lazy-wiki] generate {self.root.resolve()}/t/a.md", "--resume"],
            ["queue", "--thread", "origin-thread", "--message", f"[lazy-wiki] change {self.root.resolve()}/t/index.md: {instruction}", "--resume"],
        ])

    def test_codex_failure_offers_manual_request(self):
        env, calls = self.codex_env(exit_code=1)
        self.start(env=env)
        body = get(self.url + "t/a.md")[1]
        self.assertIn("No agent connection", body)
        self.assertIn("Codex - Manual</span>", body)
        self.assertIn(f"[lazy-wiki] generate {self.root.resolve()}/t/a.md", body)
        self.assertEqual(len(calls.read_text().splitlines()), 1)

    def test_stdout_takes_precedence_over_codex(self):
        env, calls = self.codex_env()
        p = self.start("--notify-stdout", env=env)
        get(self.url + "t/a.md")
        self.assertTrue(p.stdout.readline().startswith("LAZYWIKI generate "))
        self.assertFalse(calls.exists())

    def test_ask_explain_and_lint(self):
        self.start()
        index = self.root / "t" / "index.md"
        index.write_text("# T\n\n## Answer\nThe cache serves **stale** prompts.\n\n## Dig deeper\n\n1. [deeper](a.md)\n\ncommit abc\n")
        body = get(self.url + "t/")[1]
        token = re.search(r'"token": "([^"]+)"', body)[1]

        def act(kind, text, tok=token):
            return json.load(urllib.request.urlopen(urllib.request.Request(
                self.url + "_act", data=urllib.parse.urlencode(
                    {"token": tok, "topic": "t", "page": "index", "kind": kind, "text": text}).encode())))

        r = act("explain", "The cache\n serves")  # selection spans a line break in the browser
        self.assertEqual(r["go"], "/t/1-the-cache-serves.md")
        self.assertIn('explain "The cache serves" as used in index.md', r["msg"])  # wake none: user pastes it
        self.assertIn("[The cache serves](1-the-cache-serves.md) **stale**", index.read_text())
        act("explain", "stale prompts")  # crosses markdown formatting: falls back to a Dig deeper link
        act("ask", "why stale?")
        self.assertTrue(index.read_text().endswith(
            "1. [deeper](a.md)\n2. [Explain: stale prompts](2-stale-prompts.md)\n3. [why stale?](3-why-stale.md)\n\ncommit abc\n"))
        self.assertEqual(get(self.url + "t/3-why-stale.md")[0], 202)  # linked stub, being generated
        with self.assertRaises(urllib.error.HTTPError) as e:
            act("ask", "x", tok="guess")
        e.exception.close()


class CodexStatus(unittest.TestCase):
    def test_workspace_and_lifecycle_over_mcp(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder) / "repo"
            root = workspace / "wiki"
            root.mkdir(parents=True)
            (root / "server.pid").write_text(f"{os.getpid()}\nhttp://127.0.0.1:12345/\n")
            process = subprocess.Popen([*CLI, "codex-status"],
                                       env={**ENV, "LAZY_WIKI_ROOT": "wiki"}, text=True,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.addCleanup(process.communicate)
            self.addCleanup(process.kill)

            def rpc(method, params=None):
                process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}) + "\n")
                process.stdin.flush()
                return json.loads(process.stdout.readline())["result"]

            self.assertIn("resources", rpc("initialize")["capabilities"])
            tool = rpc("tools/list")["tools"][0]
            uri = tool["_meta"]["openai/ui"]["entrypoints"][0]["resourceUri"]

            def footer(cwd):
                return json.loads(rpc("resources/read", {"uri": uri, "_meta": {
                    "com.openai/codex-statusline-state": {"thread": {"workspace": {"cwd": str(cwd)},
                        "model": {"display_name": "Test model"}, "usage": {"context": {"used_percentage": 25}}}}
                }})["contents"][0]["text"])

            rendered = json.dumps(footer(workspace))
            self.assertIn("http://127.0.0.1:12345/", rendered)
            self.assertIn('"type": "link"', rendered)
            self.assertIn("Test model", rendered)
            self.assertIn("context 25%", rendered)
            self.assertNotIn("12345", json.dumps(footer(Path(folder) / "other-repo")))
            (root / "server.pid").unlink()
            self.assertNotIn("12345", json.dumps(footer(workspace)))
            self.assertNotIn("error", rpc("ping"))  # provider remains alive after server stops

    def test_default_root_and_stale_pid(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"HOME": folder}, clear=True):
            cwd = Path(folder).resolve()
            root = Path(folder) / ".lazy-wiki" / re.sub(r"[^A-Za-z0-9-]", "-", str(cwd))
            root.mkdir(parents=True)
            pidfile = root / "server.pid"
            pidfile.write_text(f"{os.getpid()}\nhttp://127.0.0.1:12345/\n")
            self.assertEqual(codex_status.server_status(cwd), "http://127.0.0.1:12345/")
            with patch("lazy_wiki.wiki_status.os.kill", side_effect=ProcessLookupError):
                self.assertIsNone(codex_status.server_status(cwd))
            for content in ("broken", "0\nhttp://127.0.0.1:12345/", f"{os.getpid()}\nhttps://example.com/",
                            f"{os.getpid()}\nhttp://127.0.0.1:65536/"):
                pidfile.write_text(content)
                self.assertIsNone(codex_status.server_status(cwd))

    def test_codex_requires_cli_and_thread(self):
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "thread"}, clear=True), patch.object(agent.shutil, "which", return_value=None):
            self.assertEqual(agent.wake_mode(False), "none")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "pane"}, clear=True):
            self.assertEqual(agent.wake_mode(False), "hc")


if __name__ == "__main__":
    unittest.main()
