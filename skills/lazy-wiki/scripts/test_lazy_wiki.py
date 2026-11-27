#!/usr/bin/env python3
"""Run: python3 test_lazy_wiki.py"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

import codex_status
import agent
import lazy_wiki

SCRIPT = Path(__file__).with_name("lazy_wiki.py")
ENV = {k: v for k, v in os.environ.items() if k not in ("OMPCODE", "HC_TERMINAL_ID", "CODEX_THREAD_ID")}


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
    def start(self, *args, env=ENV):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "t").mkdir()
        (self.root / "t" / "index.md").write_text("# T\n[deeper](a.md) [ext](https://x.dev)\n")
        p = subprocess.Popen([sys.executable, SCRIPT, "--root", self.root, "--no-open", *args], env=env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.communicate)  # runs after kill: reaps and closes pipes
        self.addCleanup(p.kill)
        self.url = server_url(p)
        return p

    def test_pages_and_stubs(self):
        self.start()
        code, body = get(self.url + "t/")
        self.assertEqual(code, 200)
        self.assertEqual(get(self.url + "_marked.js")[0], 200)  # pages render with it
        code, body = get(self.url + "t/a.md")
        self.assertEqual(code, 202)
        self.assertIn('http-equiv="refresh"', body)
        self.assertIn(f'data-text="[lazy-wiki] generate {(self.root / "t" / "a.md").resolve()}"', body)  # wake none: user pastes it
        self.assertEqual(get(self.url + "t/b.md")[0], 404)  # not linked: never generated
        self.assertEqual(get(self.url + "t/..%2fx")[0], 404)
        before = get(self.url + "?mtime")[1]
        (self.root / "u").mkdir()
        self.assertNotEqual(get(self.url + "?mtime")[1], before)  # topic list reloads on a new topic
        (self.root / "t" / "a.md").write_text("# A <b>\n")
        code, body = get(self.url + "t/a")
        self.assertEqual(code, 200)
        self.assertIn("# A &lt;b&gt;", body)
        before = get(self.url + "t/a.md?mtime")[1]
        os.utime(self.root / "t" / "a.md", ns=(0, int(before.split("-")[0]) + 1))  # an agent rewrite changes mtime
        self.assertNotEqual(get(self.url + "t/a.md?mtime")[1], before)  # open pages reload on this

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

    def test_stop(self):
        p = self.start()
        post = lambda token: urllib.request.urlopen(urllib.request.Request(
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
        p = subprocess.Popen([sys.executable, SCRIPT, "--root", self.root, "--no-open"], env=ENV, text=True,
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
        r = subprocess.run([sys.executable, SCRIPT, "--root", "local_docs/lazy-wiki", "--no-open"], cwd=repo, env=env, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not git-ignored", r.stderr)
        self.assertFalse((repo / "local_docs").exists())

    def test_default_root_per_cwd(self):
        home, cwd = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()).resolve()
        (cwd / "local_docs/lazy-wiki/old").mkdir(parents=True)  # old default root: moved over
        (cwd / "local_docs/lazy-wiki/old/index.md").write_text("# Old\n")
        p = subprocess.Popen([sys.executable, SCRIPT, "--no-open"], cwd=cwd, env={**ENV, "HOME": str(home)},
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        server_url(p)  # root set up; report startup failures instead of looping at EOF
        root = home / ".lazy-wiki" / str(cwd).replace("/", "-").replace(".", "-").replace("_", "-")
        self.assertEqual(json.loads((root / "metadata.json").read_text()), {"context-root": str(cwd)})
        self.assertTrue((root / "server.pid").is_file())
        self.assertEqual((root / "old" / "index.md").read_text(), "# Old\n")
        self.assertFalse((cwd / "local_docs/lazy-wiki").exists())

    def test_notify_stdout(self):
        p = self.start("--notify-stdout")
        get(self.url + "t/a.md")
        get(self.url + "t/a.md")  # deduplicated
        p.terminate()
        self.assertEqual(p.communicate(timeout=5)[0], f"LAZYWIKI generate {(self.root / 't' / 'a.md').resolve()}\n")
        self.assertFalse((self.root / "server.pid").exists())  # cleaned up on kill too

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
        act = lambda kind, text, tok=token: json.load(urllib.request.urlopen(urllib.request.Request(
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
            process = subprocess.Popen([sys.executable, SCRIPT.with_name("codex_status.py")],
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
            with patch.object(codex_status.os, "kill", side_effect=ProcessLookupError):
                self.assertIsNone(codex_status.server_status(cwd))
            for content in ("broken", "0\nhttp://127.0.0.1:12345/", f"{os.getpid()}\nhttps://example.com/"):
                pidfile.write_text(content)
                self.assertIsNone(codex_status.server_status(cwd))

    def test_codex_requires_cli_and_thread(self):
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "thread"}, clear=True), patch.object(agent.shutil, "which", return_value=None):
            self.assertEqual(agent.wake_mode(False), "none")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "pane"}, clear=True):
            self.assertEqual(agent.wake_mode(False), "hc")


if __name__ == "__main__":
    unittest.main()
