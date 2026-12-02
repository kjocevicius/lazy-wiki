# Install lazy-wiki

The page server needs Python 3.12 or later on the agent's `PATH`. Remote installs
require SSH access to the private GitHub repository. Start a new agent session
after installing or updating.

The pi, omp, Claude Code, Codex, and Cursor plugins include the skill. If you
install one of those plugins, skip the Skillshare install for that agent.
OpenCode uses both the skill and the plugin.

## Skillshare

If you're new to Skillshare, run `skillshare init` and configure your agent as a
target. Then install and sync:

```bash
skillshare install kjocevicius/lazy-wiki/skills/lazy-wiki -g
skillshare sync
```

For other hosts, install the [`lazy-wiki` skill](../skills/lazy-wiki/) where your
agent loads skills. Keep the agent chat available for manual browser requests.

To inspect Skillshare findings, run `skillshare audit lazy-wiki`. Skillshare
0.18.3 flagged “Dig deeper” as potential DNS exfiltration, `.exec()` regex calls
in the bundled Markdown renderer as dynamic execution, and Python subprocess
calls used for agent integration, Git, and tests. The install gate uses a severity
threshold, which can vary by configuration or command. The aggregate score is
reported separately.

## Plugin installs

From a checkout, [`./install.sh`](../install.sh) installs or updates pi, omp,
Claude Code, and Codex plugins for agents on `PATH`. It also sets up the Cursor
marketplace; finish the install in a Cursor session. The script pulls from the
remote repository, so push local changes first if you want it to pick them up.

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
If delivery fails, copy the request into chat. See the [Codex skill reference](../skills/lazy-wiki/references/codex.md)
for the persistent foreground server and readiness check.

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

The native plugin supports OpenCode 1.x. OpenCode 2.x uses a different plugin API.

1. Keep a checkout of this repository and run `mise run setup` there after
   [installing the pinned tools](development.md#setup-and-tests).
2. [Install and sync the skill](#skillshare) to OpenCode.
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
