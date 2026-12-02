# Develop lazy-wiki

## Setup, linting, and tests

Install [mise](https://mise.jdx.dev/getting-started.html), then run from the checkout:

```bash
mise trust
mise install
mise run setup
mise run lint
mise run test
```

[`mise.toml`](../mise.toml) pins Node.js, Python, and uv. `mise run setup` uses
`uv.lock` to install Python dependencies (including the optional ACP SDK) into
`.venv`, and `package-lock.json` to install the OpenCode plugin's JavaScript
dependency. `mise run test` runs the Python suite with ACP enabled and the
JavaScript suites. Use `mise exec -- <command>` for other commands that need the
pinned tools.

`mise run lint` checks Python with Ruff, JavaScript and TypeScript with Oxlint
(excluding the vendored `marked.min.js`), and `install.sh` with ShellCheck.
Run `mise run fix` to apply safe Ruff and Oxlint fixes, then rerun lint to check
for findings that need manual changes.

The server uses only the Python standard library when ACP is unavailable or
disabled. The ACP runtime ships with its own uv script lock and can run without `.venv`. When
updating ACP dependencies, refresh both [`uv.lock`](../uv.lock) and
[`acp_server.py.lock`](../skills/lazy-wiki/scripts/acp_server.py.lock).

If you launch an agent from outside this checkout, this repo's mise config may
not be active. Make sure the agent still has Python 3.12 or later on its `PATH`.

## Install from a local checkout

Replace `~/code/lazy-wiki` with your checkout path.

| Agent | Local setup |
| --- | --- |
| pi | `pi install ~/code/lazy-wiki` |
| omp | Add `extensions: [~/code/lazy-wiki]` to `~/.omp/agent/config.yml`. |
| Claude Code | `claude --plugin-dir ~/code/lazy-wiki` |
| Codex | Pass the checkout path to `codex plugin marketplace add`, then run `codex plugin add lazy-wiki@lazy-wiki`. |
| Cursor | `agent --plugin-dir ~/code/lazy-wiki` |
| OpenCode | Follow the [OpenCode installation steps](install.md#opencode). |

## Repository layout

- [`skills/lazy-wiki/`](../skills/lazy-wiki/) — skill instructions, agent
  references, server and CLI scripts, and browser assets.
- [`extensions/`](../extensions/) — pi/omp extension (`lazy_wiki_start`,
  `/lazy-wiki`) and OpenCode plugin.
- [`.claude-plugin/`](../.claude-plugin/) and [`monitors/`](../monitors/) —
  Claude Code plugin and monitor. Codex shares the Claude marketplace catalog.
- [`.codex-plugin/`](../.codex-plugin/) and [`.cursor-plugin/`](../.cursor-plugin/) —
  Codex and Cursor plugin manifests.

## Plugin releases

- Keep the Claude, Codex, and Cursor plugin manifest versions aligned for shared
  releases. Claude caches installs by version, so bump the version for updates.
- Keep `"hooks": {}` in [Cursor's plugin manifest](../.cursor-plugin/plugin.json)
  so Cursor doesn't load Claude's hooks. A root `plugin.json` would take precedence
  over `.codex-plugin/` in Codex.
