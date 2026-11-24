# lazy-wiki

Answer a question about an existing system as a short BLUF page with “dig deeper” links; linked pages are written on demand when the user opens them in a browser. Use when the user says “lazy-wiki”, “/lazy-wiki”, “wiki this”, or asks for an explanation they can drill into. Also handles “[lazy-wiki] ...” and “LAZYWIKI ...” generate/change requests.

## Layout

- `skills/lazy-wiki/` — skill instructions, references, and scripts

## Install

`skillshare install OWNER/lazy-wiki/skills/lazy-wiki -g` (replace `OWNER` with the GitHub owner; SSH access is needed because this repo is private).

## Test

`python3 skills/lazy-wiki/scripts/test_lazy_wiki.py`

Plugins for pi/omp/Claude are planned.
