# Using a wiki

## Browse from an agent session

Follow-ups go to the chat that launched the wiki. If the toolbar says **Manual**,
paste the displayed `[lazy-wiki] ...` request into that chat.

Codex chat handoff requires `codex queue --resume`. For a persistent foreground
server and readiness check, run `lwiki skill codex`. If an OpenCode request
stalls, check the original chat before resubmitting: the request may still be queued.

### Codex status line

Enable **Custom status line** in `/experimental`, restart Codex, then use
`/statusline` → **Choose a status line provider** → **lazy-wiki server**.
The footer links to a running wiki in the current workspace. Select the built-in
provider in `/statusline` to restore the default.

## Reopen without the original chat

Use a standalone server with an Agent Client Protocol (ACP) adapter to generate
pages without the original chat. Starting a topic from the browser isn’t available
in 0.10.0; use the [agent-chat quickstart](../README.md#quickstart) to start a new
topic on that release.

Follow the [CLI-only installation](install.md#cli-only).

Install an adapter from the table below. For Codex, make sure `codex-acp` is
on your `PATH` and [sign in to Codex](https://developers.openai.com/codex/auth/).
Then run this from the repository you want to explore:

```bash
lwiki serve --acp codex --acp-completion-only
```

In the browser, select a saved topic or enter a question on the home page and
click **Ask** to create a topic. Open an unwritten **Dig deeper** link to generate
the next page.
To reopen a saved topic directly, add `--topic my-topic`. If the server stops
before saving the first page, reopen that topic with ACP to resume the question.
Run `lwiki serve` without an ACP adapter to browse saved topics. The home page and
pages waiting to be written then offer the adapters found on your `PATH`: pick one
and click **Start** to generate pages with it for the rest of the session.
Use `lwiki status` to check a running server.

| `--acp` value | Command on `PATH` |
| --- | --- |
| `pi` | [`pi-acp`](https://zed.dev/acp/agent/pi) |
| `omp` | [`omp acp`](https://upd.dev/can1357/oh-my-pi/src/branch/main/docs/cli-reference.md) |
| `claude` | [`claude-agent-acp`](https://github.com/agentclientprotocol/claude-agent-acp) |
| `codex` | [`codex-acp`](https://github.com/agentclientprotocol/codex-acp#installation) |
| `opencode` | `opencode acp` |

Use `--acp-command 'command args'` to override the adapter command and `--root`
to open a wiki stored at a custom path.

Follow-ups within the same checkout share a standalone ACP conversation while
the server runs. The viewer streams drafts, saves pages after successful turns,
and lets you retry failed turns.
If the adapter cannot stream Markdown,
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

## Search

The semantic search model (~70 MB) downloads on first use. While the viewer is
open, it embeds new and edited pages in its wiki in the background. Search
fills in missing vectors and reuses them from `~/.lazy-wiki/vectors.sqlite3`.
If the model cannot load, search matches words only until the next launch.
