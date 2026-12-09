"""Local, on-demand repository wikis.

Entry point: `lwiki` (and `python -m lazy_wiki`) runs `cli.main`, which declares
every subcommand and dispatches to its handler:

- page_commands: list, prepare, resolve, publish, status, resume (JSON output)
- server: serve, the local HTTP wiki server
- codex_status: codex-status, the Codex status-line MCP provider
- agent_setup: setup, installs the agent plugin bundled in `integrations/`

Supporting modules: pages (page format and publishing), wiki_request (request
messages), wiki_roots (storage roots), wiki_status (server discovery), agent
(host notification), acp_writer (ACP page generation).
"""
