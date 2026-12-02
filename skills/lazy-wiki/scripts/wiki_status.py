"""Readiness and source-drift checks used when starting or resuming a wiki."""

import http.client
import json
import re
import subprocess
import time
from urllib.parse import urlencode

from pages import FOOTER, NAME, checked_page


def probe(pid, url, topic=""):
    match = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})/", url)
    if not match or not 1 <= int(match[1]) <= 65535 or pid <= 0:
        return None
    conn = http.client.HTTPConnection("127.0.0.1", int(match[1]), timeout=0.5)
    try:
        conn.request("GET", "/_status" + ("?" + urlencode({"topic": topic}) if topic else ""))
        response = conn.getresponse()
        if response.status == 200 and response.headers.get_content_type() == "application/json":
            data = json.loads(response.read(4096))
            if isinstance(data, dict) and data.get("pid") == pid and data.get("wake") in ("stdout", "codex", "hc", "none", "acp"):
                return {"pid": pid, "wake": data["wake"], "url": url + (f"{topic}/" if topic else "")}
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return None


def server_status(root, topic="", pid=None, wait=0):
    if topic and not NAME.fullmatch(topic):
        raise ValueError("Invalid topic name.")
    deadline = time.monotonic() + wait
    while True:
        try:
            current, url, *rest = (root / "server.pid").read_text().splitlines()
            if (pid is None or pid == int(current)) and (ready := probe(int(current), url, topic)):
                if rest and (old := re.fullmatch(r"previous ([0-9]+) (\S+)", rest[0])):
                    ready["previous"] = probe(int(old[1]), old[2])
                return ready
        except (OSError, ValueError):
            pass
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.1)


def source_drift(topic, workspace, notes):
    """Report pages citing changed tracked files, at each page's recorded revision."""
    notes_commit = None
    if notes and notes.is_file():
        for line in notes.read_text(errors="replace").splitlines():
            if baseline := re.fullmatch(r"commit:? ([a-f0-9]{4,64})", line.strip(), re.I):
                notes_commit = baseline[1]
                break
    changed = {}
    stale = {}
    for candidate in sorted(topic.glob("*.md")):
        path = checked_page(topic.parent, topic.name, candidate.stem)
        if path is None or not path.is_file():
            continue
        text = path.read_text(errors="replace").rstrip()
        footer = FOOTER.fullmatch(text.rpartition("\n")[2])
        base = footer[1] if footer and footer[1] != "unavailable" else notes_commit
        if not base:
            continue
        if base not in changed:
            try:
                result = subprocess.run(["git", "-C", workspace, "diff", "--name-only", "--no-renames", "-z", base, "HEAD", "--"],
                                        capture_output=True, check=True, timeout=5)
                changed[base] = result.stdout.decode(errors="surrogateescape").split("\0")[:-1]
            except (OSError, subprocess.SubprocessError):
                changed[base] = []
        matches = [file for file in changed[base] if re.search(rf"(?<![\w./-]){re.escape(file)}:\d+\b", text)]
        if matches:
            stale[path.name] = matches
    return stale
