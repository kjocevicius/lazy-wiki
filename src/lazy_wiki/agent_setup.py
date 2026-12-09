"""`lwiki setup`: install agent integrations from the plugin files bundled with this package.

Agents never clone the repository: the bundle is copied to a stable data directory and each
agent's own plugin command points at that directory.
"""

import json
import os
import shutil
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

BUNDLE = Path(__file__).with_name("integrations")
# Claude and Codex cache plugins by version, so every release must carry the package version.
MANIFESTS = ("package.json", ".claude-plugin/plugin.json", ".codex-plugin/plugin.json")
NAME = "lazy-wiki"
PLUGIN = "lazy-wiki@lazy-wiki"


def bundle_dir():
    """Outside the tool's virtualenv, whose path changes with the Python version."""
    data = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(data, NAME, "integrations").resolve()


def stage():
    dest = bundle_dir()
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(BUNDLE, dest)
    for name in MANIFESTS:
        path = dest / name
        manifest = json.loads(path.read_text())
        manifest["version"] = version(NAME)
        path.write_text(json.dumps(manifest, indent=2) + "\n")
    return dest


def run(*command):
    print("+", " ".join(command), flush=True)
    subprocess.run(command, check=True)


def output(*command):
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def marketplace_root(listing, bundle):
    """Whether the `lazy-wiki` marketplace exists, and whether it already reads `bundle`."""
    lines = [line for line in listing.splitlines() if NAME in line]
    return bool(lines), any(str(bundle) in line for line in lines)


def setup_pi(bundle):
    if str(bundle) not in output("pi", "list"):
        run("pi", "install", str(bundle))  # pi reads the directory, so restaging updates it


def setup_omp(bundle):
    run("omp", "plugin", "install", str(bundle))  # links the directory; idempotent


def setup_claude(bundle):
    exists, current = marketplace_root(output("claude", "plugin", "marketplace", "list"), bundle)
    if current:
        return run("claude", "plugin", "update", PLUGIN)
    if exists:
        run("claude", "plugin", "marketplace", "remove", NAME)
    run("claude", "plugin", "marketplace", "add", str(bundle))
    run("claude", "plugin", "install", PLUGIN)


def setup_codex(bundle):
    exists, current = marketplace_root(output("codex", "plugin", "marketplace", "list"), bundle)
    if not current:
        if exists:
            run("codex", "plugin", "marketplace", "remove", NAME)
        run("codex", "plugin", "marketplace", "add", str(bundle))
    run("codex", "plugin", "add", PLUGIN)  # copies the current version into Codex's cache


def setup_opencode(bundle):
    dest = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config", "opencode", "skills", NAME)
    # A symlinked skill belongs to a skill manager; writing through it would change that manager's copy.
    if dest.is_symlink():
        return print(f"OpenCode: skill at {dest} is managed elsewhere (symlink); update it with its skill manager.")
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(bundle / "skills" / NAME / "SKILL.md", dest / "SKILL.md")
    print(f"OpenCode: skill installed at {dest} (manual browser handoff).")


SETUP = {"pi": setup_pi, "omp": setup_omp, "claude": setup_claude, "codex": setup_codex, "opencode": setup_opencode}


def setup(args):
    """Handle `lwiki setup AGENT...`; one agent failing doesn't stop the others."""
    bundle = stage()
    failed = []
    for agent in dict.fromkeys(args.agents):
        try:
            SETUP[agent](bundle)
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"lazy-wiki: {agent} setup failed: {error}", file=sys.stderr)
            failed.append(agent)
    if failed:
        sys.exit(f"lazy-wiki: agent setup failed for: {' '.join(failed)}")
    print("Start a new agent session to load lazy-wiki.")
