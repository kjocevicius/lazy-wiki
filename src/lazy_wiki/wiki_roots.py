"""Migrate wiki metadata and discover stores associated with a checkout."""

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .agent import log


def default_root(workspace):
    return Path.home() / ".lazy-wiki" / re.sub(r"[^A-Za-z0-9-]", "-", str(workspace))


def storage_root(workspace, configured=None):
    configured = configured or os.environ.get("LAZY_WIKI_ROOT")
    return (workspace / Path(configured).expanduser() if configured else default_root(workspace)).resolve()


def check_not_tracked(path, *, directory=False):
    near = next((d for d in path.parents if d.is_dir()), path)
    try:
        inside = subprocess.run(["git", "-C", near, "rev-parse", "--is-inside-work-tree"],
                                capture_output=True, text=True, timeout=5, check=False)
        if inside.stdout.strip() != "true":
            return
        ignored = subprocess.run(["git", "-C", near, "check-ignore", "-q", "--", str(path) + ("/" if directory else "")],
                                 capture_output=True, timeout=5, check=False)
    except FileNotFoundError:
        return
    if ignored.returncode != 0:
        raise ValueError(f"{path} is in the repo but not git-ignored; ignore it or set LAZY_WIKI_ROOT")


def prepare_store(root, workspace):
    check_not_tracked(root, directory=True)
    root.mkdir(parents=True, exist_ok=True)
    return migrate(root, workspace)


def workspace_commit(workspace):
    try:
        return subprocess.run(["git", "-C", workspace, "rev-parse", "--short", "HEAD"],
                              capture_output=True, check=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unavailable"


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


def migrate(store, origin=None, *, write=True):
    """Keep the original workspace first so ACP continues to use it."""
    meta = store / "metadata.json"
    if meta.is_symlink():
        raise ValueError(f"{meta} is a symbolic link")
    before = json.loads(meta.read_text()) if meta.exists() else {}
    if not isinstance(before, dict):
        raise ValueError(f"{meta} must contain a JSON object")  # noqa: TRY004 -- callers report ValueError as bad config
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
    if write and after != before:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=store, delete=False) as file:
            staged = Path(file.name)
            file.write(json.dumps(after, indent=2) + "\n")
        try:
            os.replace(staged, meta)
        finally:
            staged.unlink(missing_ok=True)
    return tuple(roots)


def related_stores(root, workspace, default_parent, *, write=True):
    """Only indexed stores can appear as related wikis."""
    if root.parent != default_parent or not default_parent.is_dir():
        return {}
    related = {}
    for store in default_parent.iterdir():
        if store == root or store.is_symlink() or not store.is_dir():
            continue
        try:
            roots = migrate(store, write=write)
        except (OSError, ValueError, RuntimeError) as error:
            log(f"could not migrate {store}: {error}")
            continue
        if workspace in roots and STORE_NAME.fullmatch(store.name):
            related[store.name] = (store, roots)
    return related


STORE_NAME = re.compile(r"[A-Za-z0-9_-]+")


def wiki_store(parent, name):
    """The store `name` under `parent` (normally ~/.lazy-wiki), or None."""
    store = parent / name
    if STORE_NAME.fullmatch(name) and not store.is_symlink() and store.is_dir():
        return store
    return None


def wiki_stores(parent, root):
    """Current store first, then other local stores sorted by name."""
    yield "", root
    try:
        entries = sorted(parent.iterdir())
    except OSError:
        return
    for entry in entries:
        if entry != root and (store := wiki_store(parent, entry.name)):
            yield entry.name, store


def recorded_roots(store):
    """Context roots from metadata.json as recorded, without git calls or writes."""
    path = store / "metadata.json"
    if path.is_symlink() or not path.is_file():
        return ()
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    if not isinstance(meta, dict):
        return ()
    entries = meta.get("context-roots")
    roots = [Path(entry) for entry in entries if isinstance(entry, str) and entry] if isinstance(entries, list) else []
    if isinstance(legacy := meta.get("context-root"), str) and legacy:
        roots.append(Path(legacy))
    return tuple(roots)


def active_context(roots):
    return next((root for root in roots if root.is_dir()), None)


def can_generate(roots, workspace, *, related=False, acp=False):
    context = active_context(roots)
    return context is not None and (not related or not roots[0].is_dir()) and (acp or context == workspace)
