# Using a wiki

## Browse from an agent session

Choose where follow-ups go from the browser toolbar:

- **Original chat** (default): your host receives follow-ups in the chat that
  launched the wiki. If the toolbar says **Manual**, paste the displayed
  `[lazy-wiki] ...` request into that chat.
- **Reuse context**: ACP opens the original conversation and continues from its
  history. The adapter must recognize the session ID and support loading or
  resuming it. If the host did not pass an ID, the browser asks for one. The
  original chat window may not show ACP turns live.
- **New session**: ACP starts a separate conversation on the next request.
  Subsequent requests stay in that conversation while the wiki server runs.

In-progress ACP requests must finish before you switch modes.

ACP options are available for Pi, omp, Claude Code, Codex, Cursor, and OpenCode,
or a custom adapter. The server can load the locked SDK through
[uv](https://docs.astral.sh/uv/getting-started/installation/) when needed.

- `LAZY_WIKI_ACP=off`: hide ACP options and use the original chat.
- `LAZY_WIKI_ACP=codex` (or any preset below): explicitly select an adapter, including from another host.
- `LAZY_WIKI_ACP_COMMAND='my-agent acp'`: use any compatible stdio ACP adapter.
- `LAZY_WIKI_SESSION_ID`: provide the original chat's adapter-recognized session ID.

Set these variables before starting the host or wiki server. An explicitly
selected adapter must be available. A failed ACP turn can be retried in the
browser; it is not also sent to the originating chat.

## Reopen without the original chat

Use a standalone server with an Agent Client Protocol (ACP) adapter to generate
pages without the original chat. Install [uv](https://docs.astral.sh/uv/getting-started/installation/)
and an adapter from the table below. From the repository the wiki documents, run:

```bash
uv run --locked --script \
  /path/to/installed/lazy-wiki/scripts/acp_server.py --acp omp --follow-ups new --topic my-topic
```

In a checkout, the script is under `skills/lazy-wiki/scripts/`. The topic must
already have an `index.md`. uv selects Python and installs the script's locked
dependencies in an isolated environment; the first run may download them.

| `--acp` value | Command on `PATH` |
| --- | --- |
| `pi` | [`pi-acp`](https://zed.dev/acp/agent/pi) |
| `omp` | [`omp acp`](https://upd.dev/can1357/oh-my-pi/src/branch/main/docs/cli-reference.md) |
| `claude` | [`claude-agent-acp`](https://github.com/agentclientprotocol/claude-agent-acp) |
| `codex` | [`codex-acp`](https://github.com/agentclientprotocol/codex-acp) |
| `cursor` | [`agent acp`](https://cursor.com/docs/cli/using) |
| `opencode` | `opencode acp` |

Use `--acp-command 'command args'` to override the adapter command and `--root`
to open a wiki stored at a custom path.

Open an unwritten link to start generation. The viewer streams the draft and
saves the page after the turn succeeds. If the adapter cannot stream Markdown,
use `--acp-completion-only` to show the page once it's saved. If the agent asks
for tool access, you can allow it once or deny it in the viewer.

## Storage and worktrees

Pages live under `~/.lazy-wiki/<workspace-path-with-dashes>` by default, one
directory per checkout or worktree. Set `LAZY_WIKI_ROOT` to change the storage
location. Relative paths resolve from the repository root; a storage directory
inside the repository must be Git-ignored.

From the main checkout, open **Worktree wikis** to browse related wikis in the
default storage directory. `metadata.json` records the context paths in order
under `context-roots`: the original workspace first, then the main checkout for
a linked worktree. The server migrates older metadata at startup. If the original
worktree is gone, the wiki falls back to the first available context and can
generate pages from that checkout. The toolbar shows the active context path.

Set `LAZY_WIKI_NO_OPEN=1` to keep the server from opening a browser on startup.
