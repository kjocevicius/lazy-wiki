# lazy-wiki

Answer a question about an existing system as a short BLUF page with “dig deeper” links; linked pages are written on demand when the user opens them in a browser. Use when the user says “lazy-wiki”, “/lazy-wiki”, “wiki this”, or asks for an explanation they can drill into. Also handles “[lazy-wiki] ...” and “LAZYWIKI ...” generate/change requests.

## First wiki

Install the skill or the plugin for your agent below, then start a conversation in
the repository you want to explore. For example, ask:

> Use lazy-wiki to explain how this repository is organized.

The agent researches the question, writes a short starting page, and opens it in
your browser and reports the URL. Existing **Dig deeper** pages open directly;
opening an unwritten link requests a new page. If the toolbar says **Manual**,
copy the displayed `[lazy-wiki] ...` request into the same agent conversation.
The waiting page reloads after the agent writes it.

For a host without a listed plugin, install the skill into that host and invoke it
in a new session. The server may use the manual handoff above; keep the agent
conversation available while browsing.

## Layout

- `skills/lazy-wiki/` — skill instructions, references, and scripts
- `extensions/lazy-wiki.ts` + `package.json` — pi/omp extension (tool `lazy_wiki_start`, `/lazy-wiki`)
- `.claude-plugin/`, `monitors/` — Claude Code plugin
- `.codex-plugin/` — Codex plugin; shares the Claude marketplace catalog
- `.cursor-plugin/` — Cursor plugin (CLI: `agent`)

## Install

The page server requires Python 3.12 or later. If you are new to Skillshare, run `skillshare init`
first and configure your agent as a target. Then run
`skillshare install kjocevicius/lazy-wiki/skills/lazy-wiki -g`
(SSH access is needed because this repo is private) and `skillshare sync`. Start a
new agent session after syncing.

Skillshare may show audit findings for this skill. For example, Skillshare 0.18.3
flagged the phrase “Dig deeper” as potential DNS exfiltration, JavaScript regular
expression `.exec()` calls in the bundled `marked.min.js` as dynamic execution,
and Python subprocess calls used for agent integration, Git, and tests. The
install gate uses a severity threshold; the aggregate risk score is reported
separately. The threshold can vary with configuration or command.
Inspect the current output with `skillshare audit lazy-wiki`; findings and behavior
can change with the skill and the auditor. These examples are not a security audit
of every operation or dependency.

`./install.sh` installs or updates pi, omp, Claude Code, and Codex plugins found
on PATH. For Cursor it adds or updates the marketplace; install the plugin in a
Cursor session. The script installs from the remote repo, so push first. OpenCode
uses the separate setup below.

### Managed development environment

Install [mise](https://mise.jdx.dev/getting-started.html), then from this checkout:

```bash
mise trust
mise install
mise run setup
mise run test
```

`mise.toml` pins Node.js, Python, and uv. The setup task uses `uv.lock` to
create `.venv` with the optional ACP SDK and `package-lock.json` to install the
OpenCode plugin's JavaScript dependency. Use `mise exec -- <command>` to run
other commands with those tool versions. The ordinary session-based page server
uses only Python's standard library; the ACP SDK is needed for standalone mode.
The standalone skill's `acp_server.py` carries its own uv script lock, so it can
also run without this checkout's `.venv`. When updating ACP dependencies, refresh
both `uv.lock` and `skills/lazy-wiki/scripts/acp_server.py.lock`.

Agent plugins can be launched from other repositories, where this checkout's
mise configuration is not active. Those agents still need Python 3.12 or later
on their own `PATH`; activate mise or otherwise make a suitable Python available
when starting the agent.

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

Claude caches installs per version (cache path `plugins/cache/lazy-wiki/lazy-wiki/<version>/`); bump the plugin version when releasing an update.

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
When releasing shared changes, keep the Claude, Codex, and Cursor plugin manifests at the same version.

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

### OpenCode

OpenCode 1.x can use the skill with the native plugin. Keep a checkout of this
repository on disk, run `mise run setup` in that checkout, and install/sync the
skill to OpenCode with Skillshare as above. Add the
plugin to `~/.config/opencode/opencode.json` (merge it into an existing `plugin`
array if present):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "plugin": ["file:///absolute/path/to/lazy-wiki/extensions/opencode.mjs"]
}
```

Restart OpenCode, then ask it to use lazy-wiki. The plugin starts the wiki server
for the originating session, opens the topic, and queues browser requests while
that session is busy. Keep the checkout and its `node_modules` in place. A request
accepted by OpenCode still depends on the agent completing its turn; if generation
stalls, the waiting page offers a copyable request for manual recovery. Change
instructions are available under **Recover submitted changes**; check the agent
conversation before resubmitting because the original may still be queued.

OpenCode 2.x uses a different plugin API and is not supported by this plugin.

## Open a wiki without the original chat

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) or make the
mise-managed uv available on your `PATH`. From the repository the wiki documents,
run this with the path to the installed lazy-wiki skill (or the skill in a checkout):

```bash
uv run --locked --script \
  /path/to/installed/lazy-wiki/scripts/acp_server.py --acp omp --topic my-topic
```

uv selects Python and installs the script's locked ACP dependencies into an
isolated environment. It may download them on first use; subsequent runs can use
its cache. For a checkout, the script is under `skills/lazy-wiki/scripts/`.
The existing wiki topic must already have an `index.md` page.

Select an installed agent or adapter for `--acp`.

| Value | Command on PATH |
| --- | --- |
| `pi` | [`pi-acp`](https://zed.dev/acp/agent/pi) |
| `omp` | [`omp acp`](https://upd.dev/can1357/oh-my-pi/src/branch/main/docs/cli-reference.md) |
| `claude` | [`claude-agent-acp`](https://github.com/agentclientprotocol/claude-agent-acp) |
| `codex` | [`codex-acp`](https://github.com/agentclientprotocol/codex-acp) |
| `cursor` | [`agent acp`](https://cursor.com/docs/cli/using) |
| `opencode` | `opencode acp` |

Use `--acp-command 'command args'` if your adapter uses a different command. Use `--root` to open an existing wiki at a custom path.

Open an unwritten link to start generation. The viewer shows the draft as text arrives. The server saves the page after the turn succeeds. If the adapter cannot stream Markdown, add `--acp-completion-only` to display the page after the agent writes it.

If the agent requests tool access, review the request in the viewer. You can allow it once or deny it.

When you launch from an existing agent, the plugin sends requests to that session. Pi and Omp can preview partial Markdown writes when their provider exposes them. The viewer displays the saved page when a preview is unavailable. This mode uses the Python standard library.

## Test

`mise run test` runs the Python suite with the optional ACP dependencies and all
JavaScript tests. Run `mise run setup` first to install locked dependencies.

`LAZY_WIKI_NO_OPEN=1` keeps the server from opening a browser.

## Config

`LAZY_WIKI_ROOT` sets where pages live. The default is `~/.lazy-wiki/<cwd-with-dashes>`, one directory per repository or worktree. Relative paths start at the repository root.

The server stores an ordered `context-roots` list in `metadata.json`. The original workspace comes first. For a linked worktree, the list also includes the main checkout. At startup, the server converts old metadata and discovers related wikis in the default storage directory.

Open **Worktree wikis** from the main checkout to read saved pages. If the original worktree is gone, the wiki uses the first available context root, usually the main checkout. You can then generate pages from that checkout. The toolbar shows the active context path.
