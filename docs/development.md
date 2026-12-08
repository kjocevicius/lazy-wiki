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

`uv run lwiki --help` exercises the editable CLI. `uv build` builds a source
distribution and wheel. The base CLI has no third-party runtime dependencies;
install the `acp` extra for standalone generation. Update `uv.lock` when Python
dependencies change.

## Install from a local checkout

Replace `~/code/lazy-wiki` with your checkout path. Put the editable CLI on your
agent's `PATH` with `uv tool install --editable ~/code/lazy-wiki`, or launch
the agent with the checkout's `.venv/bin` on `PATH`.

| Agent | Local setup |
| --- | --- |
| pi | `pi install ~/code/lazy-wiki` |
| omp | Add `extensions: [~/code/lazy-wiki]` to `~/.omp/agent/config.yml`. |
| Claude Code | `claude --plugin-dir ~/code/lazy-wiki` |
| Codex | Pass the checkout path to `codex plugin marketplace add`, then run `codex plugin add lazy-wiki@lazy-wiki`. |
| Cursor | `agent --plugin-dir ~/code/lazy-wiki` |
| OpenCode | Follow the [OpenCode installation steps](install.md#opencode). |

## Repository layout

- [`src/lazy_wiki/`](../src/lazy_wiki/) — installable CLI, server, browser assets,
  the page-format rules, and the skill instructions and host notes in `skill/`
  (printed by `lwiki skill`).
- [`skills/lazy-wiki/`](../skills/lazy-wiki/) — the skill stub that agents load;
  `src/lazy_wiki/skill/SKILL.md` symlinks to it for `lwiki skill --stub`.
- [`tests/`](../tests/) — CLI, installer, server, and host regression tests.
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

## PyPI releases

The [release workflow](../.github/workflows/release.yml) publishes `lazy-wiki`
to PyPI with trusted publishing when a `v*` tag is pushed. The tag must match
the `pyproject.toml` version, for example `v0.9.0`.

One-time setup: on PyPI, add a trusted publisher for repository
`kjocevicius/lazy-wiki`, workflow `release.yml`, environment `pypi`. In GitHub,
create the `pypi` environment.

Bump the version in `pyproject.toml`, `package.json`, and the three plugin
manifests together, run `uv lock`, then tag and push.
