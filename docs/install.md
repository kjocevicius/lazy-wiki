# Install lazy-wiki

## Quick install

On macOS or Linux, with [uv](https://docs.astral.sh/uv/getting-started/installation/) installed:

```bash
curl -fsSL https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/install.sh | bash
```

The installer installs the `lwiki` CLI from PyPI with all extras, then asks which detected
agents to set up: press Enter for all of them, type names to choose, or type
`none` for the CLI only. Rerun it to update. To skip the prompt, pass flags
after `bash -s --`:

```bash
curl -fsSL https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/install.sh | bash -s -- --agent codex --agent opencode
curl -fsSL https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/install.sh | bash -s -- --cli-only
```

Extras: the SDK for standalone [ACP generation](usage.md#reopen-without-the-original-chat)
and local semantic search of saved pages (FastEmbed; first use downloads a ~70 MB
model). While the viewer is running, new and edited pages in its wiki are embedded
in the background. Search fills in missing vectors and reuses them across launches
from `$XDG_CACHE_HOME/lazy-wiki/vectors.sqlite3` (`~/.cache` if unset). If the model
cannot load, search matches words only until the next CLI or viewer launch.
`--minimal` skips both extras.
If uv warns that its tool directory is not on
`PATH`, fix that before starting a new agent session.

## CLI only

```bash
uv tool install 'lazy-wiki[acp,search]'   # or: pipx install 'lazy-wiki[acp,search]'
```

Drop the extras for a minimal install without ACP or semantic search. Requires Python 3.12 or later.

## Agent setup

The installer runs `lwiki setup` for the agents you pick. To set up agents
yourself, or to add one later:

```bash
lwiki setup pi omp claude codex opencode   # any subset
```

`lwiki setup` copies the plugin files bundled with the CLI to
`${XDG_DATA_HOME:-~/.local/share}/lazy-wiki/integrations` and points each agent
there with its own plugin command; nothing is cloned from GitHub. Rerun it after
updating the CLI so Claude Code and Codex pick up the new version. pi and omp read
the directory directly.

### Claude Code

Invoke `/lazy-wiki:lazy-wiki`. Only the plugin's skill starts the monitor.

### Codex

Invoke `$lazy-wiki:lazy-wiki`. Browser requests use the inherited
`CODEX_THREAD_ID` and require `codex queue --resume` (verified with CLI 0.172.0).
If delivery fails, copy the request into chat. Run `lwiki skill codex` for the
persistent foreground server and readiness check.

#### Optional CLI status line

1. In `/experimental`, enable **Custom status line**.
2. Restart the CLI and start a new conversation.
3. In `/statusline`, choose **Choose a status line provider** → **lazy-wiki server**.

The replacement footer shows the model, context usage, and a clickable
`wiki ● <URL>` while a server runs in the current workspace. Select the built-in
provider in `/statusline` to restore the standard footer. This setting is CLI-only.

### OpenCode

`lwiki setup opencode` writes the skill stub to
`${XDG_CONFIG_HOME:-$HOME/.config}/opencode/skills/lazy-wiki/SKILL.md`, unless that
path is a symlink owned by a skill manager. This works without the native plugin:
copy browser follow-ups into chat when prompted.

For automatic browser handoff on OpenCode 1.x, also install the native plugin:

1. Keep a checkout of this repository and run `mise run setup` there after
   [installing the pinned tools](development.md#setup-and-tests).
2. Make sure the OpenCode skill is installed and `lwiki` is on `PATH`.
3. Add the plugin to `~/.config/opencode/opencode.json`, merging it into any
   existing `plugin` array:

   ```json
   {
     "$schema": "https://opencode.ai/config.json",
     "plugin": ["file:///absolute/path/to/lazy-wiki/extensions/opencode.mjs"]
   }
   ```

Restart OpenCode and ask it to use lazy-wiki. Keep the checkout and its
`node_modules` in place. The plugin queues browser requests while the originating
session is busy. If a request stalls, the waiting page offers a copyable request;
for edits, see **Recover submitted changes**. Check the original conversation
before resubmitting because the request may still be queued.

### Other agents

Write the skill stub into your agent's skills directory, for example
`mkdir -p <skills-dir>/lazy-wiki && lwiki skill --stub > <skills-dir>/lazy-wiki/SKILL.md`.
Keep the agent chat available for manual browser requests.
