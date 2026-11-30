# lazy-wiki

Answer a question about an existing system as a short BLUF page with “dig deeper” links; linked pages are written on demand when the user opens them in a browser. Use when the user says “lazy-wiki”, “/lazy-wiki”, “wiki this”, or asks for an explanation they can drill into. Also handles “[lazy-wiki] ...” and “LAZYWIKI ...” generate/change requests.

## Layout

- `skills/lazy-wiki/` — skill instructions, references, and scripts
- `extensions/lazy-wiki.ts` + `package.json` — pi/omp extension (tool `lazy_wiki_start`, `/lazy-wiki`)
- `.claude-plugin/`, `monitors/` — Claude Code plugin
- `.codex-plugin/` — Codex plugin; shares the Claude marketplace catalog
- `.cursor-plugin/` — Cursor plugin (CLI: `agent`)

## Install

`skillshare install kjocevicius/lazy-wiki/skills/lazy-wiki -g` (SSH access is needed because this repo is private).

`./install.sh` installs or updates the plugin in every agent below that is on PATH. It installs from the remote repo, so push first.

The pi, omp, Claude Code, Codex, and Cursor installs below include the skill.
If you install a plugin, do not also sync lazy-wiki to that agent via skillshare.
In Claude, the plugin skill is `/lazy-wiki:lazy-wiki`. Only that skill starts the monitor.

### pi

`pi install git:git@github.com:kjocevicius/lazy-wiki`

Dev: `pi install ~/code/lazy-wiki`

### omp

`omp plugin install git:git@github.com:kjocevicius/lazy-wiki`

Dev: add `extensions: [~/code/lazy-wiki]` to `~/.omp/agent/config.yml`.

### Claude Code

```bash
claude plugin marketplace add git@github.com:kjocevicius/lazy-wiki
claude plugin install lazy-wiki@lazy-wiki
```

Dev: `claude --plugin-dir ~/code/lazy-wiki`

Bump `version` in `.claude-plugin/plugin.json` with every change: installs are cached per version (cache path `plugins/cache/lazy-wiki/lazy-wiki/<version>/`).

### Codex

```bash
codex plugin marketplace add git@github.com:kjocevicius/lazy-wiki
codex plugin add lazy-wiki@lazy-wiki
```

For local development, replace the Git URL with the local repository path in `marketplace add`.
After installation, invoke `$lazy-wiki:lazy-wiki` in a new session.

Codex runs the page server in a persistent foreground execution session and checks its URL before sharing it.
The skill requires this startup check. Detached shell processes can stop when their launch command finishes.

Use a CLI with `codex queue --resume` support (checked with 0.172.0).
The server uses the inherited `CODEX_THREAD_ID` to deliver browser requests to the originating session.
If delivery fails, copy the request from the browser into chat.

Update with `codex plugin marketplace upgrade lazy-wiki`, then `codex plugin add lazy-wiki@lazy-wiki`.
When changing shared files, bump the Claude, Codex, and Cursor plugin manifests to the same version.

#### Server status and URL

The plugin includes an optional status-line provider for Codex CLI:

1. In `/experimental`, enable **Custom status line**.
2. Restart the CLI and start a new conversation to connect the plugin's provider.
3. In `/statusline`, select **Choose a status line provider**, then **lazy-wiki server**.

The footer shows the model, context usage, and `wiki ● <URL>` while a server runs in the displayed workspace.
The URL is clickable. The wiki indicator disappears when the server stops.
This provider replaces the standard footer. Select the built-in provider in `/statusline` to restore it.
The custom footer is an experimental Codex CLI feature; the desktop app does not use it.

### Cursor

```bash
agent plugin marketplace add git@github.com:kjocevicius/lazy-wiki
```

Then `/plugin` in an `agent` session and install `lazy-wiki`. The CLI has no `plugin install`.

Dev: `agent --plugin-dir ~/code/lazy-wiki`

Invoke `/lazy-wiki`. No monitor; start the server as in SKILL.md (Other hosts). Browser requests are copy-paste (`[lazy-wiki] <request>`).

Keep `"hooks": {}` in `.cursor-plugin/plugin.json` so Cursor does not load Claude's hooks. Do not add a root `plugin.json` (Codex would take that over `.codex-plugin/`).

## Test

`python3 skills/lazy-wiki/scripts/test_lazy_wiki.py`

`LAZY_WIKI_NO_OPEN=1` keeps the server from opening a browser.

## Config

`LAZY_WIKI_ROOT` sets where pages live (default `~/.lazy-wiki/<cwd-with-dashes>`, one per repo or worktree; a relative path is relative to the repo root). The server writes `metadata.json` there with `context-root`: the dir the agent was started in, so a later session or app knows where to resume. Set it where the agent and its plugin monitor both see it, e.g. your shell profile.
