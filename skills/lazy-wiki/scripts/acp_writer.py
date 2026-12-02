"""Generate wiki pages through an ACP subprocess owned by the wiki server."""

import asyncio
import hashlib
import os
import re
import tempfile
import threading
from concurrent.futures import CancelledError
from contextlib import AsyncExitStack
from pathlib import Path

from pages import publish, stub_source
from wiki_roots import workspace_commit

COMMANDS = {
    "pi": ("pi-acp",),
    "omp": ("omp", "acp"),
    "claude": ("claude-agent-acp",),
    "codex": ("codex-acp",),
    "cursor": ("agent", "acp"),
    "opencode": ("opencode", "acp"),
}
TIMEOUT = 300
DRAFT_LIMIT = 128 * 1024
PAGE_START = re.compile(r"(?m)^# ")
FORMAT = Path(__file__).resolve().parents[1] / "references" / "page-format.md"


def page_prompt(request, original=None):
    """Use the originating link and the topic's notes as research context."""
    path = request.path
    sections = [
        (f"Edit the wiki page {path.name} in the current repository. Change only what the instruction requires."
         if original is not None else f"Research the linked wiki page {path.name} in the current repository."),
        "Use these lazy-wiki page format rules:\n" + FORMAT.read_text(),
    ]
    if original is not None:
        sections.extend([f"Change instruction: {request.text}", f"Saved page:\n\n{original.decode('utf-8', errors='replace')}"])
    elif request.parent:
        sections.append(request.question)
        parent = path.with_name(request.parent)
        if parent.is_file() and not parent.is_symlink():
            sections.append(f"Parent page {parent.name}:\n\n{parent.read_text(errors='replace')}")
    elif source := stub_source(path):
        parent, label = source
        sections.append(f"Link text in {parent.name}: {label}\n\n{parent.read_text(errors='replace')}")
    notes = path.parent / "_notes.md"
    if notes.is_file() and not notes.is_symlink():
        sections.append("Prior research notes:\n" + notes.read_text(errors="replace"))
    return "\n\n".join(filter(None, sections))


class Writer:
    def __init__(self, command, completion_only=False):
        from acp import PROTOCOL_VERSION, Client, spawn_agent_process
        from acp.schema import AllowedOutcome, DeniedOutcome, RequestPermissionResponse, TextContentBlock

        self.command = command
        self.completion_only = completion_only
        self.spawn = spawn_agent_process
        self.protocol_version = PROTOCOL_VERSION
        self.text_block = TextContentBlock

        class WikiClient(Client):
            def __init__(self):
                self.session_id = None
                self.begin_turn(None, None)

            def begin_turn(self, update, permission):
                self.update = update
                self.permission = permission
                self.markdown = ""
                self.overflow = False

            async def session_update(self, session_id, update, **kwargs):
                if self.update is None or session_id != self.session_id or update.session_update != "agent_message_chunk":
                    return
                if update.content.type == "text" and not self.overflow:
                    text = update.content.text
                    if not self.markdown and re.match(r"^pi v\d", text):
                        return  # The Pi adapter announces its startup before the reply.
                    if len(self.markdown) + len(text) > DRAFT_LIMIT:
                        self.overflow = True
                        return
                    self.markdown += text
                    # Some agents announce tool use before the Markdown starts.
                    if match := PAGE_START.search(self.markdown):
                        self.update(self.markdown[match.start():])

            async def request_permission(self, session_id, tool_call, options, **kwargs):
                allowed = {option.option_id: option.name for option in options if option.kind == "allow_once"}
                selected = (await self.permission(tool_call.title, tool_call.raw_input, allowed)
                            if allowed and self.permission and session_id == self.session_id else None)
                outcome = AllowedOutcome(option_id=selected) if selected in allowed else DeniedOutcome()
                return RequestPermissionResponse(outcome=outcome)

            async def auth_status_update(self, state, accounts=None, **kwargs):
                pass

        self.client = WikiClient
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.active = asyncio.Lock()
        self.sessions = {}
        self.expired = set()
        self.turns = set()

    def submit(self, request, update, done, permission, workspace, origin=None):
        future = asyncio.run_coroutine_threadsafe(self.generate(request, update, permission, workspace, origin), self.loop)

        def finish(result):
            try:
                result.result()
            except CancelledError:
                done("Generation cancelled.")
            except Exception as error:
                done(str(error) or "The ACP agent stopped responding.")
            else:
                done("")

        future.add_done_callback(finish)

    async def generate(self, request, update, permission, workspace, origin):
        task = asyncio.current_task()
        self.turns.add(task)
        try:
            async with self.active:
                if request.path.exists() and request.kind != "change":
                    return
                try:
                    await asyncio.wait_for(self.write_page(request, update, permission, workspace, origin), TIMEOUT)
                except TimeoutError:
                    key = workspace, origin
                    if session := self.sessions.pop(key, None):
                        self.expired.add(key)
                        await self.close_session(session)
                        raise RuntimeError("The ACP turn timed out. Restart the wiki to reconnect.") from None
                    raise RuntimeError("The ACP adapter timed out while opening the session.") from None
        finally:
            self.turns.discard(task)

    async def connection(self, workspace, origin):
        key = workspace, origin
        if key in self.expired:
            raise RuntimeError("The previous ACP turn timed out. Restart the wiki to reconnect.")
        if key in self.sessions:
            _, conn, client, process = self.sessions[key]
            if process.returncode is not None:
                raise RuntimeError("The ACP session has closed. Restart the wiki to reconnect.")
            return conn, client
        env = os.environ.copy()
        if Path(self.command[0]).name == "claude-agent-acp":
            env.pop("CLAUDECODE", None)
        client = self.client()
        async with AsyncExitStack() as stack:
            conn, process = await stack.enter_async_context(self.spawn(
                client, *self.command, cwd=workspace, env=env, transport_kwargs={"stderr": None},
                use_unstable_protocol=True))
            initialized = await conn.initialize(protocol_version=self.protocol_version)
            if any(method.id == "cursor_login" for method in initialized.auth_methods or ()):
                await conn.authenticate(method_id="cursor_login")
            params = {"cwd": str(workspace), "mcp_servers": []}
            if origin:
                capabilities = initialized.agent_capabilities
                lifecycle = capabilities.session_capabilities if capabilities else None
                try:
                    if lifecycle and lifecycle.resume is not None:
                        await conn.resume_session(session_id=origin, **params)
                    elif capabilities and capabilities.load_session:
                        await conn.load_session(session_id=origin, **params)
                    else:
                        raise RuntimeError("The adapter does not support resuming or loading sessions.")
                except Exception as error:
                    raise RuntimeError(f"Could not reuse the original chat: {error}. Choose Original chat or New session.") from error
                client.session_id = origin
            else:
                client.session_id = (await conn.new_session(**params)).session_id
            self.sessions[key] = stack.pop_all(), conn, client, process
        return conn, client

    async def write_page(self, request, update, permission, workspace, origin):
        commit = workspace_commit(workspace)
        original = request.path.read_bytes() if request.kind == "change" else None
        revision = hashlib.sha256(original).hexdigest() if original is not None else None
        with tempfile.TemporaryDirectory(prefix="lazy-wiki-") as folder:
            staged = Path(folder) / "page.md"
            prompt = page_prompt(request, original)
            if self.completion_only:
                prompt += f"\n\nWrite the complete Markdown to {staged}. Leave the wiki files alone."
            else:
                prompt += ("\n\nReturn only the complete Markdown page as plain assistant text, "
                           "starting with its # title. Leave the wiki files alone.")
            conn, client = await self.connection(workspace, origin)
            client.begin_turn((lambda _: None) if self.completion_only else update, permission)
            try:
                response = await conn.prompt(session_id=client.session_id, prompt=[self.text_block(text=prompt)])
                if response.stop_reason != "end_turn":
                    raise RuntimeError(f"The agent stopped before completing the page ({response.stop_reason}).")
                if self.completion_only:
                    if not staged.is_file() or staged.is_symlink() or staged.stat().st_size > DRAFT_LIMIT:
                        raise ValueError("The agent did not produce a complete Markdown file.")
                    markdown = staged.read_text()
                else:
                    if client.overflow:
                        raise ValueError("The draft exceeded the page size limit.")
                    match = PAGE_START.search(client.markdown)
                    if match is None:
                        raise ValueError("No Markdown page arrived. Check the agent login or try completion-only mode.")
                    markdown = client.markdown[match.start():]
            finally:
                client.begin_turn(None, None)
            publish(request.path, markdown, commit=commit, revision=revision)

    async def close_session(self, session):
        stack, _, _, process = session
        try:
            await asyncio.wait_for(stack.aclose(), 4)
        finally:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass

    async def clear_sessions(self):
        async with self.active:
            sessions = tuple(self.sessions.values())
            self.sessions.clear()
            self.expired.clear()
            await asyncio.gather(*(self.close_session(session) for session in sessions), return_exceptions=True)

    def close(self):
        async def shutdown():
            # Cancel turns before closing their connections; leave SDK reader tasks alone.
            tasks = tuple(self.turns)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.clear_sessions()

        cleanup = asyncio.run_coroutine_threadsafe(shutdown(), self.loop)
        try:
            cleanup.result(timeout=10)
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join()
            self.loop.close()
