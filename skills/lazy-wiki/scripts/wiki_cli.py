#!/usr/bin/env python3
"""Deterministic filesystem operations for chat-driven lazy-wiki sessions."""

import argparse
import json
import re
import secrets
import subprocess
from pathlib import Path

from pages import FOOTER, checked_page, page_revision, publish, stub_source, topic_dirs, topic_title
from wiki_request import PageRequest
from wiki_roots import can_generate, check_not_tracked, default_root, migrate, prepare_store, related_stores, storage_root, workspace_commit
from wiki_status import server_status, source_drift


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
    return {"path": path, "published": saved}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", help="override LAZY_WIKI_ROOT")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list local topics and titles")
    commands.add_parser("prepare", help="validate storage before the first write").add_argument("topic")
    resolve = commands.add_parser("resolve", help="validate a browser or pasted request")
    resolve.add_argument("request")
    resolve.add_argument("--edit", action="store_true", help="create a temporary editable copy of an existing page")
    write = commands.add_parser("publish", help="validate and publish a Markdown draft")
    write.add_argument("path")
    write.add_argument("draft")
    write.add_argument("--revision", help="revision returned by resolve for an existing page")
    write.add_argument("--commit", help="research commit returned by prepare or resolve")
    status = commands.add_parser("status", help="check that the local server is ready")
    status.add_argument("topic", nargs="?", default="")
    status.add_argument("--pid", type=int, help="require the just-started PID")
    status.add_argument("--wait", type=int, default=0, help="maximum seconds to wait")
    commands.add_parser("resume", help="locate notes, live servers, and possibly stale pages").add_argument("topic")
    args = parser.parse_args()
    workspace = Path.cwd().resolve()
    try:
        root = storage_root(workspace, args.root)
        if args.command == "list":
            result = [{"topic": d.name, "title": topic_title(d)} for d in topic_dirs(root)]
        elif args.command == "prepare":
            page = checked_page(root, args.topic, "index")
            if page is None or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", args.topic):
                raise ValueError("Expected a kebab-case topic slug.")
            if not can_generate(prepare_store(root, workspace), workspace):
                raise ValueError("The wiki has a different active context root.")
            check_not_tracked(page)
            notes = notes_path(page)
            page.parent.mkdir(exist_ok=True)
            result = {"root": root, "page": page, "notes": notes, "commit": workspace_commit(workspace),
                      "draft": draft_path(page)}
        elif args.command == "publish":
            result = publish_draft(root, workspace, args)
        elif args.command == "status":
            result = server_status(root, args.topic, args.pid, args.wait)
            if result is None:
                raise ValueError("Server or topic is not ready; check the server startup output.")
        elif args.command == "resume":
            page = checked_page(root, args.topic, "index")
            if page is None or not page.is_file():
                raise ValueError("No saved index for that topic.")
            notes = page.with_name("_notes.md")
            if notes.is_symlink() or not notes.is_file():
                notes = None
            result = {"page": page, "notes": notes, "server": server_status(root),
                      "possibly_stale": source_drift(page.parent, workspace, notes)}
        else:
            result = resolve_request(root, workspace, args.request)
            if args.edit:
                if result["action"] != "change":
                    raise ValueError("--edit applies only to change requests.")
                original = result["path"].read_bytes()
                result["draft"] = draft_path(result["path"])
                with result["draft"].open("xb") as file:
                    file.write(original)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"lazy-wiki: {error}\n")
    print(json.dumps(result, default=str))


if __name__ == "__main__":
    main()
