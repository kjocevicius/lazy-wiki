"""`lwiki` page subcommands: deterministic filesystem steps for chat-driven sessions.

Each command prints one JSON object, or exits with a `lazy-wiki:` message.
"""

import functools
import json
import re
import secrets
import subprocess
import sys
from pathlib import Path

from .pages import (
    FOOTER,
    checked_page,
    lint,
    page_revision,
    publish,
    stub_source,
    topic_dirs,
    topic_title,
)
from .search import collect, rank
from .wiki_request import PageRequest
from .wiki_roots import (
    can_generate,
    check_not_tracked,
    default_root,
    migrate,
    prepare_store,
    related_stores,
    storage_root,
    wiki_stores,
    workspace_commit,
)
from .wiki_status import server_status, source_drift


def json_command(handler):
    """Run `handler(root, workspace, args)` from the current directory and print its result as JSON."""
    @functools.wraps(handler)
    def run(args):
        workspace = Path.cwd().resolve()
        try:
            result = handler(storage_root(workspace, args.root), workspace, args)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            sys.exit(f"lazy-wiki: {error}")
        print(json.dumps(result, default=str))
    return run


def notes_path(path):
    notes = path.with_name("_notes.md")
    if notes.resolve() != notes:
        raise ValueError(f"Invalid notes path: {notes}")
    check_not_tracked(notes)
    return notes


def draft_path(path):
    draft = path.with_name(f".{path.stem}.draft-{secrets.token_hex(8)}.md")
    check_not_tracked(draft)
    return draft


def resolve_path(root, workspace, target):
    path = Path(target).expanduser()
    if not path.is_absolute():
        path = workspace / path
    store = path.parent.parent
    if path.suffix != ".md" or checked_page(store, path.parent.name, path.stem) != path:
        raise ValueError(f"Invalid wiki page path: {path}")
    related = store != root
    if related:
        entry = related_stores(root, workspace, default_root(workspace).parent.resolve(), write=False).get(store.name)
        roots = entry[1] if entry and entry[0] == store else ()
    else:
        roots = migrate(root, write=False) or (workspace,)
    if not can_generate(roots, workspace, related=related):
        raise ValueError(f"Wiki is not writable from {workspace}: {store}")
    check_not_tracked(store, directory=True)
    check_not_tracked(path)
    return path


def resolve_request(root, workspace, request):
    request = PageRequest.parse(request)
    path = resolve_path(root, workspace, request.path)
    action = "change" if request.kind == "change" else "generate"
    result = {"action": action, "path": path, "notes": notes_path(path)}
    if action == "change":
        if not path.is_file():
            raise ValueError("Expected an existing page to change.")
        return {**result, "instruction": request.text, "revision": page_revision(path)}
    if path.is_file():
        return {**result, "already_written": True}
    source = stub_source(path)
    if not source or path.exists():
        raise ValueError("Expected a missing page linked from an existing page.")
    parent, question = source
    if request.parent:
        parent = checked_page(path.parent.parent, path.parent.name, Path(request.parent).stem)
        if parent is None or not parent.is_file():
            raise ValueError("Request parent is not an existing page in this topic.")
        question = request.question
    return {**result, "parent": parent, "question": question, "needs_parent_context": request.kind == "explain",
            "commit": workspace_commit(workspace), "draft": draft_path(path)}


@json_command
def list_topics(root, _workspace, _args):
    return [{"topic": d.name, "title": topic_title(d)} for d in topic_dirs(root)]


@json_command
def prepare(root, workspace, args):
    page = checked_page(root, args.topic, "index")
    if page is None or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", args.topic):
        raise ValueError("Expected a kebab-case topic slug.")
    if not can_generate(prepare_store(root, workspace), workspace):
        raise ValueError("The wiki has a different active context root.")
    check_not_tracked(page)
    notes = notes_path(page)
    page.parent.mkdir(exist_ok=True)
    return {"root": root, "page": page, "notes": notes, "commit": workspace_commit(workspace),
            "draft": draft_path(page)}


@json_command
def resolve(root, workspace, args):
    result = resolve_request(root, workspace, args.request)
    if args.edit:
        if result["action"] != "change":
            raise ValueError("--edit applies only to change requests.")
        original = result["path"].read_bytes()
        result["draft"] = draft_path(result["path"])
        with result["draft"].open("xb") as file:
            file.write(original)
    return result


@json_command
def publish_draft(root, workspace, args):
    path = resolve_path(root, workspace, args.path)
    if not path.parent.is_dir() or (args.revision is None and path.stem != "index" and not stub_source(path)):
        raise ValueError("Prepare the topic or resolve the linked stub before publishing.")
    if args.commit and not FOOTER.fullmatch(f"commit {args.commit}"):
        raise ValueError("Invalid draft commit.")
    draft = Path(args.draft)
    saved = publish(path, draft.read_text(), commit=args.commit or workspace_commit(workspace),
                    revision=args.revision)
    if draft.parent == path.parent and re.fullmatch(rf"\.{re.escape(path.stem)}\.draft-[a-f0-9]{{16}}\.md", draft.name):
        draft.unlink(missing_ok=True)
    return {"path": path, "published": saved, "warnings": lint(path.read_text()) if saved else []}


@json_command
def status(root, _workspace, args):
    result = server_status(root, args.topic, args.pid, args.wait)
    if result is None:
        raise ValueError("Server or topic is not ready; check the server startup output.")
    return result


@json_command
def resume(root, workspace, args):
    page = checked_page(root, args.topic, "index")
    if page is None or not page.is_file():
        raise ValueError("No saved index for that topic.")
    notes = page.with_name("_notes.md")
    if notes.is_symlink() or not notes.is_file():
        notes = None
    return {"page": page, "notes": notes, "server": server_status(root),
            "possibly_stale": source_drift(page.parent, workspace, notes)}


@json_command
def search(root, workspace, args):
    query = args.query.strip()
    if not query:
        raise ValueError("Enter a search term.")
    stores = wiki_stores(default_root(workspace).parent.resolve(), root) if args.all else [("", root)]
    pages, incomplete = collect(stores, args.topic)
    results, semantic = rank(query, pages)
    return {"semantic": semantic, "incomplete": incomplete,
            "results": [{"path": path, "topic": topic, "title": title, "snippet": text}
                        for (_, topic, path), title, text in results]}
