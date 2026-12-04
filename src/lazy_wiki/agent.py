"""Tell the agent what to generate (notify) and open the wiki for the user (open_viewer)."""

import json
import os
import shutil
import subprocess
import sys
import webbrowser

MODE = "none"  # set by server.serve(); notify() downgrades it to "none" when codex queue fails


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
                capture_output=True, text=True, timeout=10, check=False)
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
