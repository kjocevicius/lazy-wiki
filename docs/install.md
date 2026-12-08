# Install lazy-wiki

## Quick install

On macOS or Linux, install [uv](https://docs.astral.sh/uv/getting-started/installation/),
sign in with `gh auth login`, and make sure Git can access
`git@github.com:kjocevicius/lazy-wiki` over SSH. The script download needs
authentication because the repository is private.

```bash
script=$(gh api -H 'Accept: application/vnd.github.raw' repos/kjocevicius/lazy-wiki/contents/install.sh) &&
  bash -c "$script" install.sh
```

The installer installs `lwiki` using uv and lets you choose which detected
agents to set up. Press Enter to install only the CLI. In a checkout, run
`bash install.sh` to install from GitHub. For automation, add flags after
`install.sh` in the command above or pass them to a checkout's `install.sh`.

```bash
bash install.sh --agent codex --agent opencode
bash install.sh --cli-only --acp
```

`--acp` includes the optional SDK for standalone [ACP generation](usage.md#reopen-without-the-original-chat).
If uv warns that its tool directory is not on `PATH`, fix that before starting a
new agent session. Verify the CLI with `lwiki --version`. Rerun the installer to
update the CLI and selected integrations; pass `--acp` again if you use it.

## Install the CLI manually

```bash
uv tool install 'lazy-wiki @ git+ssh://git@github.com/kjocevicius/lazy-wiki.git@main'
```

Use `lazy-wiki[acp]` in the requirement to include ACP. The package requires
Python 3.12 or later. You can also install it with `pipx install` using the same
quoted requirement and a compatible Python interpreter.

## Agent setup

The pi, omp, Claude Code, Codex, and Cursor plugins include a small skill stub
that loads its instructions from `lwiki skill`, so updating the CLI updates the
instructions. These are the manual setup steps if you didn't select an agent in
the installer.

### pi

```bash
pi install git:git@github.com:kjocevicius/lazy-wiki
```

### omp

```bash
omp plugin install git:git@github.com:kjocevicius/lazy-wiki
```

### Claude Code

```bash
claude plugin marketplace add git@github.com:kjocevicius/lazy-wiki
claude plugin install lazy-wiki@lazy-wiki
```

Invoke `/lazy-wiki:lazy-wiki`. Only the plugin's skill starts the monitor.

### Codex

```bash
codex plugin marketplace add git@github.com:kjocevicius/lazy-wiki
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
agent plugin marketplace add git@github.com:kjocevicius/lazy-wiki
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
