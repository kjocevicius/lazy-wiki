---
name: lazy-wiki
description: "Answer a question about an existing system as a short BLUF page with 'dig deeper' links; linked pages are written on demand when the user opens them in a browser. Use when the user says 'lazy-wiki', '/lazy-wiki', 'wiki this', or asks for an explanation they can drill into. Also handles '[lazy-wiki] ...' and 'LAZYWIKI ...' generate/change requests."
---

# lazy-wiki

Short top page now; deeper pages when user opens their links. Local server shows pages, reports opened stubs.

## 1. Investigate, write topic

**No question:** List topic subdirs in `<root>` (ignore files); show each `index.md`’s `# title` if present. If any exist, ask whether to start a new lazy-wiki (then ask its question) or load one (**Resume**); otherwise ask for the question. Use the ask tool if available, else ask in chat.

**Browse:** If the user asks to browse existing or worktree wikis, start the server without a topic (§3). The index shows saved pages from related worktrees under **Worktree wikis**.

Investigate fully first; format rules limit pages, not reading.

`<root>` = `$LAZY_WIKI_ROOT` if set (relative to repo root), else `~/.lazy-wiki/<cwd-with-dashes>/`: `echo ~/.lazy-wiki/$(pwd -P | sed 's/[^A-Za-z0-9-]/-/g')`, run from repo root. Each repo or worktree has its own `<root>`. In `<root>/metadata.json`, `context-roots` lists the original workspace first and the main checkout when applicable. Topic dir: `<root>/<topic>/` (kebab-case); later sessions resume it. If `<root>` is inside the repo, before first write `git check-ignore -q <root>/` must succeed, else stop and tell user (the server also refuses to start). Never commit there.

Write:

- `_notes.md`: terse raw findings: commit (`git rev-parse --short HEAD`), files, functions, call paths, open questions. Your memory across compaction and sessions.
- `index.md`: top page, format below.

**Resume** in new session: start server (§3) with the topic. A live old server (`kill -0 <pid>`) sends requests to its own session: offer to `kill <pid>` it. Find it in `<root>/server.pid`: first line before you start one, `previous <pid> <url>` line after (Claude starts one on invoke). Read `_notes.md` before writing. If `git diff --stat <notes commit> HEAD` touches cited files, name possibly stale pages.

## 2. Page format

Short = whole point; user drills down via links. Detail the answer doesn't need → deeper page or nowhere.

Tokens: page text goes only into the file, written once in one write call. Never draft, echo, summarize, or narrate it in chat. Don't re-read a page you just wrote. `change` → edit only the affected lines, not a full rewrite.

Write order:

1. **Answer first.** Write `## Answer` before anything else: ≤5 lines, plain words, no file names, config keys, `(confirmed)` tags. Shape to question: "what should change" → the changes; "how does X work" → flow in 1–2 sentences; "why" → the reason.
2. **Evidence under it.** Everything below supports the answer; no new conclusions.
3. **Cut before writing.** Drop what doesn't change reader's answer; interesting extras → `Dig deeper` stub.

Layout:

1. `# <title>`
2. `## Answer`.
3. Optional ```` ```mermaid ```` diagram, only if it shows structure prose can't: branching flow, multi-component sequence, states, dependencies. Never for a single fact, a text/config change, or what the Answer already says in a sentence. ≤~12 nodes, real names. Numbers to compare → markdown table; if a visual helps, mermaid `xychart-beta` (bar/line) or `pie`, few points, real values.
4. `## Details`: ≤5 numbered one-line steps with evidence: files, functions, conditions, values. Never repeat diagram or answer. Verbatim quotes (prompts, messages, code, config) → fenced code block under the citing step (`text` for prose, language tag for code). Cite `file:line` in the step, quote only needed part (trim with `…`), and prefer exact quotes over paraphrase when wording is the answer.
5. `## Caveats`: ≤4 lines: inconsistencies, surprises, unknowns, each `(confirmed)` or `(inferred)`. Omit if none.
6. `## Dig deeper`: 2–4 links `[<question>](<n>-<slug>.md)` from caveats and non-obvious details.
7. Last line: `commit <sha>`.

Hard limits: ≤15 text lines outside diagram and `Dig deeper`; sentences ≤20 words; terse fragments OK. No investigation story, restated question, or closing summary.

Link to missing page = stub; server generates only linked stubs, so targets are plain `<name>.md` in same folder. Pages render GitHub-style markdown (tables, code, mermaid).

## 3. Start server (opens browser)

Script: `<this-skill>/scripts/lazy_wiki.py` (`<this-skill>` = this file's dir). Run from repo root after writing `index.md`; serves `<root>` on `127.0.0.1`, free port; one per session, all repo topics. Opens `<URL><topic>/` in a terminal-browser beside you (herdr: split of your own pane), else default browser.

Standalone ACP mode: `uv run --locked --script <this-skill>/scripts/acp_server.py --acp <agent> --topic <topic>`. Agent choices: `pi`, `omp`, `claude`, `codex`, `cursor`, `opencode`.

Tool `lazy_wiki_start` available (pi/omp extension or OpenCode plugin): call it with the topic; requests arrive as `LAZYWIKI <request>` follow-ups. Claude Code: see `references/claude.md`. Cursor: see `references/cursor.md`. omp without the extension: see `references/omp.md`.

**Codex:** Read `references/codex.md` before starting the server. Use a persistent foreground execution session and check the URL separately. Do not use the background fallback below.

Other hosts:

```bash
log=$(mktemp); nohup python3 <this-skill>/scripts/lazy_wiki.py --topic <topic> >"$log" 2>&1 & sleep 1; cat "$log"
```

Output `lazy-wiki: url <URL> root <dir> wake <mode> pid <pid>`. Wake mode = how requests reach you:

- `stdout` (omp): follow-ups `LAZYWIKI <request>`.
- `codex` (`$CODEX_THREAD_ID` and `codex` on PATH): follow-ups `[lazy-wiki] <request>` in the originating session. See `references/codex.md`.
- `hc` (herdr, `$HC_TERMINAL_ID` set): messages `[lazy-wiki] <request>`; `hc send` waits up to ~1 min while user types.
- `none`: browser shows request with copy button; user pastes `[lazy-wiki] <request>` into chat. Tell user.

Then, while user reads, pre-write at most 1 `Dig deeper` page: the one most likely opened or most needed to trust the answer. Rest stay stubs, generated on demand.
Chat: URL and topic only; never repeat page content.

Stop: **Stop server** button, or `kill <pid>` (pid and URL in `<root>/server.pid`). Never `pkill -f lazy_wiki.py`: other sessions run own servers.

## 4. Handle requests

Pages have **Ask**, **Change page**, **Explain selected text** (select or enter text) and **Fix** (limits banner). Server adds the parent link itself, then sends one of:

- `generate <path>`: user opened a stub; its link text in the parent is the question.
- `generate <path> (question from <parent>: <q>)`: answer `<q>`.
- `generate <path> (explain "<text>" as used in <parent>)`: explain that text in the parent's context.
- `change <path>: <instruction>`: edit in place, keep format and limits. Same when user pastes a page path (**Copy path**) with a change.

For `generate`:

1. Request already carries the question: don't re-read pages you don't need; read parent only to fix it or for context you lack. Read `_notes.md`; investigate only what it misses; append new findings tersely.
2. Write `<path>` in page format. Its `Dig deeper` = new stubs.
3. Parent wrong → fix parent, add `Corrected: ...` under its Caveats.
4. No chat reply; the open page reloads itself. Report only failures or blockers in chat.

For a related wiki outside `<root>`, handle the request only if the page is inside that wiki's storage directory under `~/.lazy-wiki/`. Read its `metadata.json`. Its original context root must be missing, and its first available context root must be the current checkout. Ignore other paths outside `<root>`.
