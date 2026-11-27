# lazy-wiki in Codex

Invoke the plugin's `$lazy-wiki:lazy-wiki` skill.
The plugin bundles the skill. It does not start a monitor.

## Start and check the server

Run the server as a foreground command through Codex's execution tool:

```bash
python3 <this-skill>/scripts/lazy_wiki.py --topic <topic>
```

Use `exec_command` with a short `yield_time_ms` (for example, `1000`) to obtain a persistent `session_id`.
Keep that execution session running after the initial reply. Retain its ID for diagnostics.
Do not use `nohup`, `&`, or a detached shell: the execution environment can clean up those child processes.
If the command exits instead of returning a session ID, inspect its output before sharing a URL.

Read the URL from the startup output or `<root>/server.pid`.
In a separate execution call, request `<URL><topic>/` and check for HTTP 200 and the expected topic title.
Share the URL only after that check succeeds. A startup log or pidfile alone does not prove availability.
If localhost access is blocked, request the required execution permission and retry the check.
If the server stops, restart it in a persistent session and check the URL again.

## Browser requests

The server inherits `CODEX_THREAD_ID` and sends browser requests to that session:

```bash
codex queue --thread "$CODEX_THREAD_ID" --message "[lazy-wiki] <request>" --resume
```

Treat these follow-ups as browser requests under SKILL.md §4.
Keep the inherited thread ID when starting the server.
Do not use `--notify-stdout`: Codex does not read that stream as follow-ups.

If the CLI is missing or queueing fails, copy the browser request into chat.
If resume fails, the message can remain queued. Use the manual fallback if the page does not update.

Use a Codex CLI with `codex queue --resume` support (checked with 0.172.0).

## Server status

The plugin bundles an optional Codex CLI status-line provider.
In `/experimental`, enable **Custom status line**, then restart the CLI.
Start a new conversation to connect the provider.
In `/statusline`, select **Choose a status line provider**, then **lazy-wiki server**.
The footer shows the model, context usage, and a clickable server URL while the server runs.
The provider uses the displayed thread's workspace and the same `LAZY_WIKI_ROOT` as the server.
It replaces the standard footer. The desktop app does not use this CLI feature.
