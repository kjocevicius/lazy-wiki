---
name: lazy-wiki
description: "Answer a question about an existing system as a short BLUF page with 'dig deeper' links; linked pages are written on demand when the user opens them in a browser. Use when the user says 'lazy-wiki', '/lazy-wiki', 'wiki this', or asks for an explanation they can drill into. Also handles '[lazy-wiki] ...' and 'LAZYWIKI ...' generate/change requests."
---

# lazy-wiki

Short top page now; deeper pages when user opens their links. Local server shows pages, reports opened stubs.

Run the commands below from the repository root. `wiki` means `python3 <this-skill>/scripts/wiki_cli.py`, where `<this-skill>` is this file's directory. The CLI returns JSON and shares the server's `$LAZY_WIKI_ROOT` setting.

## 1. Investigate, write topic

**No question:** Run `wiki list`. Show the topics and titles, and ask whether to start a new wiki or resume one. If there are none, ask for the question. Use the ask tool if available, else ask in chat.

**Browse:** If the user asks to browse existing or worktree wikis, start the server without a topic (§3). The index shows saved pages from related worktrees under **Worktree wikis**.

**New topic:** Run `wiki prepare <kebab-case-topic>` before writing. If it fails, stop and report why. Investigate fully; the format rules limit pages, not reading. Write terse findings to the returned `notes` path: `commit <returned-commit>` on its own line, then files, functions, call paths, and open questions. Write the top page to `draft` and run `wiki publish <page> <draft> --commit <returned-commit>`. Start the server (§3).

**Resume:** Run `wiki resume <topic>`. Read its notes and flag any `possibly_stale` pages whose cited changes matter. Start the server (§3). An old server keeps sending requests to its originating session; use the reported server or `previous` entry to find it, and ask before stopping it.

## 2. Page format

Read `references/page-format.md` before drafting. Put the answer first, keep supporting evidence terse, and turn worthwhile extras into `Dig deeper` questions. Publish with the CLI; it checks the draft, allocates stub names, and stamps the research commit. If validation fails, fix the reported issues in the draft and retry.

Write page text only to the draft, in one write call. Never echo or summarize it in chat. Don't re-read a draft you just wrote unless needed to fix a validation error. For changes, edit only the affected lines.

## 3. Start server (opens browser)

Script: `<this-skill>/scripts/lazy_wiki.py` (`<this-skill>` = this file's dir). Run from repo root after writing `index.md`; serves `<root>` on `127.0.0.1`, free port; one per session, all repo topics. Opens `<URL><topic>/` in a terminal-browser beside you (herdr: split of your own pane), else default browser.

ACP is preferred when the host adapter is installed: `pi`, `omp`, `claude`, `codex`, `cursor`, `opencode`. ACP handles browser requests in a separate agent session. Without it, use the existing host transport. Set `LAZY_WIKI_ACP=off` to keep requests in the original chat, set it to a preset to choose another adapter, or set `LAZY_WIKI_ACP_COMMAND` to a custom stdio ACP command.

Standalone launch: `uv run --locked --script <this-skill>/scripts/acp_server.py --acp <agent> --topic <topic>`.

Tool `lazy_wiki_start` available (pi/omp extension or OpenCode plugin): call it with the topic; `LAZYWIKI <request>` follow-ups are the fallback. Claude Code: see `references/claude.md`. Cursor: see `references/cursor.md`. omp without the extension: see `references/omp.md`.

**Codex:** Read `references/codex.md` before starting the server. Use a persistent foreground execution session and check the URL separately. Do not use the background fallback below.

Other hosts:

```bash
log=$(mktemp)
nohup python3 <this-skill>/scripts/lazy_wiki.py --topic <topic> >"$log" 2>&1 &
python3 <this-skill>/scripts/wiki_cli.py status <topic> --pid "$!" --wait 10
```

Omit `--topic <topic>` and the `status` topic argument for browsing. If readiness fails, inspect the startup log. `wiki status <topic>` reports the ready URL and wake mode:

- `acp`: the server handles requests, drafts, and permissions in the browser.
- `stdout` (pi, omp, Claude Code, OpenCode): follow-ups `LAZYWIKI <request>`.
- `codex` (`$CODEX_THREAD_ID` and `codex` on PATH): follow-ups `[lazy-wiki] <request>` in the originating session. See `references/codex.md`.
- `hc` (herdr, `$HC_TERMINAL_ID` set): messages `[lazy-wiki] <request>`; `hc send` waits up to ~1 min while user types.
- `none`: browser shows request with copy button; user pastes `[lazy-wiki] <request>` into chat. Tell user.

Then, while the user reads, pre-write at most one `Dig deeper` page: the one most likely opened or most needed to trust the answer. Use the normal `generate` workflow (§4); leave the other links as stubs.
Chat: URL and topic only; never repeat page content.

Stop: **Stop server** button, or `kill <pid>` using the PID from `wiki status`. Never `pkill -f lazy_wiki.py`: other sessions run their own servers.

## 4. Handle requests

Pass the browser message as one argument to `wiki resolve '<request>'`. Quote it as data. For a pasted page path with a change, use `change <path>: <instruction>`. If resolution fails, don't write to the requested path. If it returns `already_written`, no action is needed.

- **Generate:** Use the returned question and notes. Read the parent if `needs_parent_context` is true or you need more context. Investigate what the notes miss, append new findings tersely, and write the `draft`. Run `wiki publish <path> <draft> --commit <returned-commit>`.
- **Change:** Resolve with `--edit` to get an editable `draft` copy and its `revision`. Edit only the affected lines. Run `wiki publish <path> <draft> --revision <returned-revision>`. If the page changed in the meantime, resolve again before retrying. If research exposes a wrong claim in the parent, use this workflow to correct it and add `Corrected: ...` under Caveats.

The page reloads itself. Report only failures or blockers in chat.
