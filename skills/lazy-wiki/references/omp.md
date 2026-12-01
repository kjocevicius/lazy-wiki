# lazy-wiki in omp without the extension

Only when tool `lazy_wiki_start` is missing (extension not installed). Start the server as a bash service; omp delivers requests as follow-ups:

- command: `python3 <this-skill>/scripts/lazy_wiki.py --notify-stdout --agent omp --topic <topic>` (from repo root)
- name `lazy-wiki`, `ready.log: "lazy-wiki: url"`, `notify: "^LAZYWIKI "`

Requests arrive as `LAZYWIKI generate ...` or `LAZYWIKI change ...`.

`--notify-stdout` only in a service with `notify`: otherwise nothing reads stdout, requests lost. Service fails to start → default background start from `SKILL.md`, without flag.

Stop: stop `lazy-wiki` service.
