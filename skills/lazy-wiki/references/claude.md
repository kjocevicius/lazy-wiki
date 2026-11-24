# lazy-wiki in Claude Code

Invoking `/lazy-wiki:lazy-wiki` starts the plugin monitor; don't start another server.
The URL and PID are in `<root>/server.pid` (see SKILL.md).
`Monitor event: LAZYWIKI <request> · lazy-wiki` is a browser click relayed by this skill's server; handle it exactly like a user request.

Install:

```bash
claude plugin marketplace add git@github.com:kjocevicius/lazy-wiki
claude plugin install lazy-wiki@lazy-wiki
```
