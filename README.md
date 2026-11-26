# lazy-wiki

Answer a question about an existing system as a short BLUF page with “dig deeper” links; linked pages are written on demand when the user opens them in a browser. Use when the user says “lazy-wiki”, “/lazy-wiki”, “wiki this”, or asks for an explanation they can drill into. Also handles “[lazy-wiki] ...” and “LAZYWIKI ...” generate/change requests.

## Layout

- `skills/lazy-wiki/` — skill instructions, references, and scripts
- `extensions/lazy-wiki.ts` + `package.json` — pi/omp extension (tool `lazy_wiki_start`, `/lazy-wiki`)
- `.claude-plugin/`, `monitors/` — Claude Code plugin

## Install

`skillshare install kjocevicius/lazy-wiki/skills/lazy-wiki -g` (SSH access is needed because this repo is private).

`./install.sh` installs or updates the plugin in every agent below that is on PATH. It installs from the remote repo, so push first.

The pi, omp and Claude Code installs below bring the skill along with the extension or plugin. Don't also sync lazy-wiki to the same agent via skillshare: the skill would be duplicated (in Claude the plugin's is `/lazy-wiki:lazy-wiki`, and only that one starts the monitor).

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

## Test

`python3 skills/lazy-wiki/scripts/test_lazy_wiki.py`

`LAZY_WIKI_NO_OPEN=1` keeps the server from opening a browser.

## Config

`LAZY_WIKI_ROOT` sets where pages live (default `~/.lazy-wiki/<cwd-with-dashes>`, one per repo or worktree; a relative path is relative to the repo root). The server writes `metadata.json` there with `context-root`: the dir the agent was started in, so a later session or app knows where to resume. Set it where the agent and its plugin monitor both see it, e.g. your shell profile.
