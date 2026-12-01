"""Migrate wiki metadata and discover stores associated with a checkout."""

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from agent import log


def main_checkout(workspace):
    if not workspace.is_dir():
        return None
    try:
        listing = subprocess.run(
            ["git", "-C", workspace, "worktree", "list", "--porcelain", "-z"],
            capture_output=True, check=True, text=True, timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    first = listing.split("\0\0", 1)[0].split("\0")
    if first[0].startswith("worktree ") and "bare" not in first:
        return Path(first[0].removeprefix("worktree ")).resolve()
    return None


def migrate(store, origin=None):
    """Keep the original workspace first so ACP continues to use it."""
    meta = store / "metadata.json"
    if meta.is_symlink():
        raise ValueError(f"{meta} is a symbolic link")
    before = json.loads(meta.read_text()) if meta.exists() else {}
    if not isinstance(before, dict):
        raise ValueError(f"{meta} must contain a JSON object")
    entries = before.get("context-roots", [])
    if not isinstance(entries, list) or not all(isinstance(value, str) and value for value in entries):
        raise ValueError(f"{meta} has an invalid context-roots list")
    legacy = before.get("context-root")
    if isinstance(legacy, str) and legacy:
        entries = [*entries, legacy]
    if not entries:
        if origin is None:
            return ()
        entries = [str(origin)]
    roots = list(dict.fromkeys(Path(entry).expanduser().resolve() for entry in entries))
    for workspace in tuple(roots):
        main = main_checkout(workspace)
        if main and main not in roots:
            roots.append(main)
    after = {**before, "context-roots": [str(path) for path in roots]}
    after.pop("context-root", None)
    if after != before:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=store, delete=False) as file:
            staged = Path(file.name)
            file.write(json.dumps(after, indent=2) + "\n")
        try:
            os.replace(staged, meta)
        finally:
            staged.unlink(missing_ok=True)
    return tuple(roots)


def related_stores(root, workspace, default_parent):
    """Only indexed stores can appear as related wikis."""
    if root.parent != default_parent:
        return {}
    related = {}
    for store in default_parent.iterdir():
        if store == root or store.is_symlink() or not store.is_dir():
            continue
        try:
            roots = migrate(store)
        except (OSError, ValueError, RuntimeError) as error:
            log(f"could not migrate {store}: {error}")
            continue
        if workspace in roots and re.fullmatch(r"[A-Za-z0-9_-]+", store.name):
            related[store.name] = (store, roots)
    return related


def active_context(roots):
    return next((root for root in roots if root.is_dir()), None)
