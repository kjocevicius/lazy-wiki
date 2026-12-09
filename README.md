# lazy-wiki

Turn a question about a repository into a short answer in your browser. Open a
**Dig deeper** link to read a saved page or ask your coding agent to write it on demand.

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
  Claude Code, Codex, Cursor, and OpenCode.
- [Using a wiki](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/usage.md) — reopen a wiki without the original chat, set the
  storage location, and browse worktree wikis.
- [Development](https://github.com/kjocevicius/lazy-wiki/blob/main/docs/development.md) — local installs, tests, and plugin releases.
