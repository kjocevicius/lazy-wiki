# lazy-wiki

Ask a question about a codebase. Get a short answer with source references.
Click **Dig deeper** to generate the next page.

<picture>
  <source srcset="./docs/demo.gif">
  <img src="https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/docs/demo.gif" alt="The lazy-wiki browser asks how hiking trails are sorted, shows an answer with file and line references, then generates and displays the answer to an unwritten Dig deeper question.">
</picture>

Recorded with Codex ACP on a sample repository. Waits are shortened.

## First wiki

1. Install `lwiki` and pick your agent integration ([details](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/install.md)):

   ```bash
   curl -fsSL https://raw.githubusercontent.com/kjocevicius/lazy-wiki/main/install.sh | bash
   ```

2. Start a new agent session in the repository you want to explore and ask:

   > Use lazy-wiki to explain how this repository is organized.

3. Follow the **Dig deeper** links in the page the agent opens. If the toolbar
   says **Manual**, copy the displayed `[lazy-wiki] ...` request into the same
   chat. The waiting page reloads when the agent saves the answer.

## Docs

- [Installation](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/install.md) — standalone CLI and agent setup for pi, omp,
  Claude Code, Codex, and OpenCode.
- [Using a wiki](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/usage.md) — reopen a wiki without the original chat, set the
  storage location, and browse worktree wikis.
- [Development](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/development.md) — local installs, tests, and plugin releases.
