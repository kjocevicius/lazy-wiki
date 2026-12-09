# lazy-wiki in Cursor

The plugin bundles this skill. It does not start a monitor or inject follow-ups.
Invoke `/lazy-wiki`. Start the server with the Other hosts command in `lwiki skill` and add `--host cursor` to `lwiki serve`.
Copy `[lazy-wiki] <request>` from the browser into chat. To use `agent acp`, launch a standalone server with `--acp cursor` (see `lwiki skill` §3).

Install:

```bash
agent plugin marketplace add https://github.com/kjocevicius/lazy-wiki
```

Then `/plugin` and install `lazy-wiki`.

Dev: `agent --plugin-dir ~/code/lazy-wiki`
