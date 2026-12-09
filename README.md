# lazy-wiki

Ask a question about a codebase. Get a short answer with source references.
Click **Dig deeper** to generate the next page.

<picture>
  <source srcset="./docs/demo.gif">
  <img src="https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/docs/demo.gif" alt="The lazy-wiki browser asks how hiking trails are sorted, shows an answer with file and line references, then generates and displays the answer to an unwritten Dig deeper question.">
</picture>

Recorded with Codex ACP on a sample repository. Waits are shortened.

## Quickstart

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/getting-started/installation/).
Use your current lazy-wiki checkout and branch if you already have one. Otherwise, clone it:

```bash
git clone https://github.com/kjocevicius/lazy-wiki.git
cd lazy-wiki
```

1. From the lazy-wiki checkout, install the CLI with ACP support:

   ```bash
   uv tool install '.[acp]'
   ```

2. Install the [Codex ACP adapter](https://github.com/agentclientprotocol/codex-acp#installation) so `codex-acp` is on your `PATH`, and [sign in to Codex](https://developers.openai.com/codex/auth/).
3. From the checkout you want to explore, run:

   ```bash
   lwiki serve --acp codex --acp-completion-only
   ```

   Completion-only mode shows each page once the agent has saved it.

4. In the browser, enter a question and click **Ask**. Open an unwritten **Dig deeper** link to generate the next page.

## Use from an agent chat

Run `lwiki setup <host>` with a host from this table, then start a new agent session in the checkout you want to explore:

| Host | In the agent chat |
| --- | --- |
| `pi` | `/lazy-wiki <question>` |
| `omp` | `/lazy-wiki <question>` |
| `claude` | `/lazy-wiki:lazy-wiki <question>` |
| `codex` | `$lazy-wiki:lazy-wiki <question>` |
| `opencode` | Say “Use the lazy-wiki skill” followed by your question. |

If the viewer asks for a manual handoff, paste the displayed `[lazy-wiki] ...` request into the same chat.

## Docs

- [Installation](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/install.md) — standalone CLI and agent setup for pi, omp,
  Claude Code, Codex, and OpenCode.
- [Using a wiki](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/usage.md) — reopen a wiki without the original chat, set the
  storage location, and browse worktree wikis.
- [Development](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/development.md) — local installs, tests, and plugin releases.
