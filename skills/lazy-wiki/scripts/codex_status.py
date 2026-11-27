#!/usr/bin/env python3
"""Expose lazy-wiki server status to the Codex CLI footer over stdio MCP."""

import json
import os
import re
import sys
from pathlib import Path

URI = "ui://lazy-wiki/status"
TOOL = {
    "name": "lazy_wiki_status",
    "title": "lazy-wiki server",
    "description": "Show the active workspace's lazy-wiki server in the Codex status line.",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {"openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}},
}


def server_status(cwd):
    """Use the displayed thread's workspace, not the MCP process's plugin directory."""
    if not cwd:
        return None
    cwd = Path(cwd).resolve()
    configured = os.environ.get("LAZY_WIKI_ROOT")
    root = (cwd / Path(configured).expanduser() if configured else
            Path.home() / ".lazy-wiki" / re.sub(r"[^A-Za-z0-9-]", "-", str(cwd)))
    try:
        pid, url = (root / "server.pid").read_text().splitlines()[:2]
        if int(pid) <= 0 or not re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/", url):
            return None
        os.kill(int(pid), 0)
    except (OSError, ValueError):
        return None
    return url


def render(state):
    thread = state.get("thread", {})
    children = [{"type": "text", "props": {"color": "status-model"},
                 "children": [thread.get("model", {}).get("display_name") or "Codex"]}]
    context = thread.get("usage", {}).get("context", {}).get("used_percentage")
    if context is not None:
        children.append(f"context {context:g}%")
    url = server_status(thread.get("workspace", {}).get("cwd"))
    if url:
        children.extend([
            {"type": "text", "props": {"color": "green"}, "children": ["wiki ●"]},
            {"type": "link", "props": {"href": url}, "children": [url]},
        ])
    return {"type": "row", "props": {"gap": 1, "wrap": "wrap"}, "children": children}


def respond(method, params):
    if method == "initialize":
        return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "lazy-wiki-status", "version": "0.7.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call" and params.get("name") == TOOL["name"]:
        return {"content": [{"type": "text", "text": "Select lazy-wiki server in /statusline to show the server URL."}]}
    if method == "resources/list":
        return {"resources": [{"name": "lazy-wiki status", "uri": URI, "mimeType": "application/json"}]}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        if params.get("uri") != URI:
            raise ValueError("Unknown resource URI")
        state = params.get("_meta", {}).get("com.openai/codex-statusline-state", {})
        return {"contents": [{"uri": URI, "mimeType": "application/json", "text": json.dumps(render(state))}]}
    raise KeyError(method)


def main():
    for line in sys.stdin:
        request = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or not isinstance(request.get("method"), str):
                raise ValueError("Invalid request")
            if "id" not in request:
                continue  # MCP notifications need no response
            reply = {"result": respond(request["method"], request.get("params", {}))}
        except json.JSONDecodeError:
            reply = {"error": {"code": -32700, "message": "Parse error"}}
        except KeyError:
            reply = {"error": {"code": -32601, "message": "Method not found"}}
        except (TypeError, ValueError, AttributeError) as e:
            reply = {"error": {"code": -32602, "message": str(e)}}
        print(json.dumps({"jsonrpc": "2.0", "id": request.get("id") if isinstance(request, dict) else None,
                          **reply}), flush=True)


if __name__ == "__main__":
    main()
