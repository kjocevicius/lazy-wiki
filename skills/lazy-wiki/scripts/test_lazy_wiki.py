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

SCRIPT = Path(__file__).with_name("lazy_wiki.py")
ENV = {k: v for k, v in os.environ.items() if k not in ("OMPCODE", "HC_TERMINAL_ID")}


def get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read().decode()


class LazyWiki(unittest.TestCase):
    def start(self, *args):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "t").mkdir()
        (self.root / "t" / "index.md").write_text("# T\n[deeper](a.md) [ext](https://x.dev)\n")
        p = subprocess.Popen([sys.executable, SCRIPT, "--root", self.root, "--no-open", *args], env=ENV, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.communicate)  # runs after kill: reaps and closes pipes
        self.addCleanup(p.kill)
        self.url = p.stderr.readline().split()[2]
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
        while not p.stderr.readline().startswith("lazy-wiki: url"):  # url line: root set up
            pass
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


if __name__ == "__main__":
    unittest.main()
