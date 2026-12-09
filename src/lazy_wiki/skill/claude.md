# lazy-wiki in Claude Code

Invoking `/lazy-wiki:lazy-wiki` starts the plugin monitor; don't start another server.
Get the URL and PID with `lwiki status [topic]` (see `lwiki skill`).
`Monitor event: LAZYWIKI <request> · lazy-wiki` is a browser click relayed by this skill's server; handle it exactly like a user request.

Install:

```bash
claude plugin marketplace add https://github.com/kjocevicius/lazy-wiki
claude plugin install lazy-wiki@lazy-wiki
```
