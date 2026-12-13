# Install lazy-wiki

## Quick install

On macOS or Linux, install Python 3.12+ and [uv](https://docs.astral.sh/uv/getting-started/installation/), then run:

```bash
curl -fsSL https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/install.sh | bash
```

Pick the agents you use, press Enter for all detected agents, or type `none`
for the CLI alone. Rerun the same command to update. For scripts, replace `bash`
with `bash -s -- --cli-only` or `bash -s -- --agent codex` (repeat `--agent` as needed).

Make sure `lwiki` is on your `PATH` before starting a new agent session.

## CLI only

```bash
uv tool install lazy-wiki
```

## Agent setup

If you already installed `lwiki`, run setup for whichever agents you use:

```bash
lwiki setup pi omp claude codex opencode
```

Start a new agent session and follow the [quickstart](../README.md#quickstart).
After updating `lwiki`, rerun setup for Claude Code and Codex to refresh their plugins.

### OpenCode

`lwiki setup opencode` installs the skill for manual browser handoff.
For automatic handoff, keep a checkout of this repo, follow the
[development setup](development.md#setup-linting-and-tests) through `mise run setup`,
and add this entry to the `plugin` array in `~/.config/opencode/opencode.json`:

```json
{
  "plugin": ["file:///absolute/path/to/lazy-wiki/extensions/opencode.mjs"]
}
```

Restart OpenCode. Keep the checkout and its `node_modules` in place.

### Other agents

Save `lwiki skill --stub` as `lazy-wiki/SKILL.md` in your agent’s skills directory.
Keep that chat open for manual browser handoff.
