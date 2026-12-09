# Install lazy-wiki

## Quick install

On macOS or Linux, with [uv](https://docs.astral.sh/uv/getting-started/installation/) installed:

```bash
curl -fsSL https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/install.sh | bash
```

The installer installs the `lwiki` CLI from PyPI, then asks which detected
agents to set up: press Enter for all of them, type names to choose, or type
`none` for the CLI only. Rerun it to update. To skip the prompt, pass flags
after `bash -s --`:

```bash
curl -fsSL https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/install.sh | bash -s -- --agent codex --agent opencode
curl -fsSL https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/install.sh | bash -s -- --cli-only --acp
```

`--acp` adds the optional SDK for standalone [ACP generation](usage.md#reopen-without-the-original-chat);
pass it again when updating. If uv warns that its tool directory is not on
`PATH`, fix that before starting a new agent session.

## CLI only

```bash
uv tool install lazy-wiki   # or: pipx install lazy-wiki
```

Use `lazy-wiki[acp]` to include ACP. Requires Python 3.12 or later.

## Agent setup

These are the installer's agent steps, for manual setup. The pi, omp, Claude
Code, Codex, and Cursor plugins ship a skill stub that loads its instructions
from `lwiki` (install it first), so updating the CLI updates the instructions.

### pi

```bash
pi install git:github.com/kjocevicius/lazy-wiki
```

### omp

```bash
omp plugin install git:github.com/kjocevicius/lazy-wiki
```

### Claude Code

```bash
claude plugin marketplace add https://github.com/kjocevicius/lazy-wiki
claude plugin install lazy-wiki@lazy-wiki
```

Invoke `/lazy-wiki:lazy-wiki`. Only the plugin's skill starts the monitor.

### Codex

```bash
codex plugin marketplace add https://github.com/kjocevicius/lazy-wiki
codex plugin add lazy-wiki@lazy-wiki
```

Invoke `$lazy-wiki:lazy-wiki`. Browser requests use the inherited
`CODEX_THREAD_ID` and require `codex queue --resume` (verified with CLI 0.172.0).
If delivery fails, copy the request into chat. Run `lwiki skill codex` for the
persistent foreground server and readiness check.

To update, run `codex plugin marketplace upgrade lazy-wiki`, then
`codex plugin add lazy-wiki@lazy-wiki`.

#### Optional CLI status line

1. In `/experimental`, enable **Custom status line**.
2. Restart the CLI and start a new conversation.
3. In `/statusline`, choose **Choose a status line provider** → **lazy-wiki server**.

The replacement footer shows the model, context usage, and a clickable
`wiki ● <URL>` while a server runs in the current workspace. Select the built-in
provider in `/statusline` to restore the standard footer. This setting is CLI-only.

### Cursor

```bash
agent plugin marketplace add https://github.com/kjocevicius/lazy-wiki
```

In an `agent` session, use `/plugin` to install `lazy-wiki`. Then invoke
`/lazy-wiki`. There is no monitor; copy browser requests into the same chat.

### OpenCode

Selecting `opencode` in the installer writes the skill stub to
`${XDG_CONFIG_HOME:-$HOME/.config}/opencode/skills/lazy-wiki/SKILL.md`. This works
without the native plugin: copy browser follow-ups into chat when prompted.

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
`mkdir -p <skills-dir>/lazy-wiki && lwiki skill --stub > <skills-dir>/lazy-wiki/SKILL.md`, or install the
[`lazy-wiki` skill](../skills/lazy-wiki/) with a skill manager such as
Skillshare. Keep the agent chat available for manual browser requests.
