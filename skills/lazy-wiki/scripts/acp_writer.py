"""Generate wiki pages through an ACP subprocess owned by the wiki server."""

import asyncio
import os
import re
import tempfile
import threading
from concurrent.futures import CancelledError
from pathlib import Path

from pages import LINK, lint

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
SKILL = Path(__file__).resolve().parents[1] / "SKILL.md"


def page_prompt(path, instruction):
    """Use the originating link and the topic's notes as research context."""
    sections = [
        f"Research the linked wiki page {path.name} in the current repository.",
        instruction,
        "Use these lazy-wiki page format rules:\n" +
        SKILL.read_text().split("Write order:", 1)[1].split("## 3.", 1)[0],
    ]
    for parent in sorted(path.parent.glob("*.md")):
        if parent.is_symlink() or not parent.is_file():
            continue
        text = parent.read_text(errors="replace")
        labels = [label for label, href in LINK.findall(text) if href.removeprefix("./") == path.name]
        if labels:
            sections.append(f"Link text in {parent.name}: {labels[0]}\n\n{text}")
            break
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
            def __init__(self, update, permission):
                self.update = update
                self.permission = permission
                self.session_id = None
                self.markdown = ""
                self.overflow = False

            async def session_update(self, session_id, update, **kwargs):
                if session_id != self.session_id or update.session_update != "agent_message_chunk":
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
                selected = await self.permission(tool_call.title, tool_call.raw_input, allowed) if allowed else None
                outcome = AllowedOutcome(option_id=selected) if selected in allowed else DeniedOutcome()
                return RequestPermissionResponse(outcome=outcome)

            async def auth_status_update(self, state, accounts=None, **kwargs):
                pass

        self.client = WikiClient
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.active = asyncio.Lock()

    def submit(self, path, instruction, update, done, permission, workspace):
        future = asyncio.run_coroutine_threadsafe(self.generate(path, instruction, update, permission, workspace), self.loop)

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

    async def generate(self, path, instruction, update, permission, workspace):
        async with self.active:
            if path.exists():
                return
            await asyncio.wait_for(self.write_page(path, instruction, update, permission, workspace), TIMEOUT)

    async def write_page(self, path, instruction, update, permission, workspace):
        with tempfile.TemporaryDirectory(prefix="lazy-wiki-") as folder:
            staged = Path(folder) / "page.md"
            prompt = page_prompt(path, instruction)
            if self.completion_only:
                prompt += f"\n\nWrite the complete Markdown to {staged}. Leave the wiki files alone."
            else:
                prompt += ("\n\nReturn only the complete Markdown page as plain assistant text, "
                           "starting with its # title. Leave the wiki files alone.")
            client = self.client((lambda _: None) if self.completion_only else update, permission)
            async with self.spawn(client, *self.command, cwd=workspace,
                                  env=os.environ.copy(), transport_kwargs={"stderr": None},
                                  use_unstable_protocol=True) as (conn, _):
                initialized = await conn.initialize(protocol_version=self.protocol_version)
                if any(method.id == "cursor_login" for method in initialized.auth_methods or ()):
                    await conn.authenticate(method_id="cursor_login")
                session = await conn.new_session(cwd=str(workspace), mcp_servers=[])
                client.session_id = session.session_id
                response = await conn.prompt(session_id=session.session_id, prompt=[self.text_block(text=prompt)])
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
            publish(path, markdown)

    def close(self):
        async def shutdown():
            tasks = asyncio.all_tasks() - {asyncio.current_task()}
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        cleanup = asyncio.run_coroutine_threadsafe(shutdown(), self.loop)
        try:
            cleanup.result(timeout=5)
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join()
            self.loop.close()


def publish(path, markdown):
    markdown = markdown.strip()
    if path.exists():
        return
    if path.parent.resolve() != path.parent:
        raise ValueError("The wiki page directory changed during generation.")
    if not markdown.startswith("# ") or lint(markdown):
        raise ValueError("The agent returned a page that did not follow the wiki format.")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent) as staged:
        staged.write(markdown + "\n")
        staged.flush()
        try:
            os.link(staged.name, path)
        except FileExistsError:
            pass  # The first completed writer owns the destination.
