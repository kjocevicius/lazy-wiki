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

1. Run the interactive installer in a terminal and pick the agent you’ll use:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/install.sh | bash
   ```

   If `lwiki` is already installed, you can add an integration with `lwiki setup <host>` using a host from the table below.
2. Start a new agent chat in the repository you want to explore.
3. Use your agent’s invocation below to ask a question, such as “How does this project load its configuration?”
4. In the wiki viewer, open an unwritten **Dig deeper** link to generate the next page.

| Host | In the agent chat |
| --- | --- |
| `pi` | `/lazy-wiki <question>` |
| `omp` | `/lazy-wiki <question>` |
| `claude` | `/lazy-wiki:lazy-wiki <question>` |
| `codex` | `$lazy-wiki:lazy-wiki <question>` |
| `opencode` | Say “Use the lazy-wiki skill” followed by your question. |

If the viewer asks for a manual handoff, paste the displayed `[lazy-wiki] ...` request into the same chat.

To browse or generate pages without an agent chat, see [standalone browser use](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/usage.md#reopen-without-the-original-chat).

## Docs

- [Installation](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/install.md) — standalone CLI and agent setup for pi, omp,
  Claude Code, Codex, and OpenCode.
- [Using a wiki](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/usage.md) — reopen a wiki without the original chat, set the
  storage location, and browse worktree wikis.
- [Development](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/development.md) — local installs, tests, and plugin releases.
