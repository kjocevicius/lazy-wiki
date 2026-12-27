# Working on lazy-wiki

`lwiki` is a Python 3.12+ CLI and local browser viewer. Opening an unwritten **Dig deeper** link asks the launching chat or a standalone Agent Client Protocol (ACP) adapter to generate a Markdown page.

## Where to start

- CLI flags and dispatch: [`cli.py`](src/lazy_wiki/cli.py). HTTP routes and generation state: [`server.py`](src/lazy_wiki/server.py). Browser assets: [`web/`](src/lazy_wiki/web/).
- Chat handoff: [`agent.py`](src/lazy_wiki/agent.py). Standalone generation: [`acp_writer.py`](src/lazy_wiki/acp_writer.py). Installed host bundles live in [`integrations/`](src/lazy_wiki/integrations/); OpenCode's native plugin is in [`extensions/`](extensions/).
- Page and storage changes: [`page_commands.py`](src/lazy_wiki/page_commands.py) handles CLI drafts; [`pages.py`](src/lazy_wiki/pages.py) handles links, validation, and publishing. [`wiki_roots.py`](src/lazy_wiki/wiki_roots.py) owns workspace and worktree storage.

## Python conventions

- Keep `argparse` dispatch and HTTP handling at the edges. Page commands use `@json_command` to resolve context and print JSON; handlers return data. Share page and storage rules rather than reimplementing them per entry point.
- Use `pathlib.Path` for filesystem work. Reuse the frozen [`PageRequest`](src/lazy_wiki/wiki_request.py) when passing requests between the browser, ACP writer, and pasted-request CLI.
- When changing page format, keep [`page-format.md`](src/lazy_wiki/page-format.md) (`lwiki page-format`) and the shared publisher in sync. Drafts use `(stub)` links; publishing assigns filenames and adds the commit footer.

## Setup and checks

- First checkout: `mise trust`, `mise install`, then `mise run setup`. Tool versions and check commands are in [`mise.toml`](mise.toml).
- Run the relevant tests in [`tests/`](tests/). For example: `mise exec -- uv run --locked python -m unittest discover -s tests -p test_cli.py`. For server tests, reuse `offline_cli()` in [`test_lazy_wiki.py`](tests/test_lazy_wiki.py) to avoid downloading the embedding model.
- `mise run lint` checks Python, JS/TS, and shell; `mise run test` runs both test suites. See [development.md](docs/development.md) for installing host integrations from the checkout and releasing.
