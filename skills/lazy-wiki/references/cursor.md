# lazy-wiki in Cursor

The plugin bundles this skill. It does not start a monitor or inject follow-ups.
Invoke `/lazy-wiki`. Start the server with the Other hosts command in SKILL.md and add `--agent cursor`.
The original-chat mode is manual: copy `[lazy-wiki] <request>` from the browser into chat. Choose an ACP mode in the browser to use `agent acp` when available.

Install:

```bash
agent plugin marketplace add git@github.com:kjocevicius/lazy-wiki
```

Then `/plugin` and install `lazy-wiki`.

Dev: `agent --plugin-dir ~/code/lazy-wiki`
