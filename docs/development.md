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

Install the editable CLI, then set up agents from it; `lwiki setup` copies the
checkout's `src/lazy_wiki/integrations/`, so rerun it after editing those files:

```bash
uv tool install --editable ~/code/lazy-wiki
lwiki setup pi omp claude codex
```

To load the checkout's plugin without installing, run
`claude --plugin-dir ~/code/lazy-wiki/src/lazy_wiki/integrations`. For OpenCode's
native plugin, follow the [OpenCode installation steps](install.md#opencode).

## Repository layout

- [`src/lazy_wiki/`](../src/lazy_wiki/) — installable CLI, server, browser assets,
  the page-format rules, and the skill instructions and host notes in `skill/`
  (printed by `lwiki skill`).
- [`src/lazy_wiki/integrations/`](../src/lazy_wiki/integrations/) — the agent
  plugin that `lwiki setup` installs: skill stub, pi/omp extension, Claude Code
  plugin, monitor, and hooks, and the Codex manifest. Codex shares the Claude
  marketplace catalog.
- [`tests/`](../tests/) — CLI, installer, setup, server, and host regression tests.
- [`extensions/`](../extensions/) — OpenCode plugin (loaded from a checkout).

## Plugin releases

- `lwiki setup` stamps the package version into the bundled `package.json` and
  plugin manifests; Claude Code and Codex cache installs by version. Don't add
  versions to those files.
- Don't add a root `plugin.json` to the bundle: it would take precedence over
  `.codex-plugin/` in Codex.

## PyPI releases

The [release workflow](../.github/workflows/release.yml) publishes `lazy-wiki`
to PyPI with trusted publishing when a `v*` tag is pushed. The tag must match
the `pyproject.toml` version, for example `v0.9.0`.

One-time setup: on PyPI, add a trusted publisher for repository
`kjocevicius/lazy-wiki`, workflow `release.yml`, environment `pypi`. In GitHub,
create the `pypi` environment.

Bump the version in `pyproject.toml`, run `uv lock`, then tag and push.
