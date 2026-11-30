#!/usr/bin/env bash
# Install or update lazy-wiki in every supported agent found on PATH: pi, omp, Claude Code, Codex, Cursor.
# Installs from the remote repo, so push first: local changes aren't picked up.
set -uo pipefail

REPO=git@github.com:kjocevicius/lazy-wiki
failed=()

run() { echo "+ $*"; "$@" || failed+=("$*"); }

if command -v pi >/dev/null; then
  if pi list 2>/dev/null | grep -qF "git:$REPO"; then run pi update "git:$REPO"
  else run pi install "git:$REPO"; fi
fi

if command -v omp >/dev/null; then
  # shortcut: `omp plugin upgrade` covers only marketplace plugins, so reinstall the git one.
  run omp plugin install --force "git:$REPO"
fi

if command -v claude >/dev/null; then
  if claude plugin marketplace list 2>/dev/null | grep -q lazy-wiki; then run claude plugin marketplace update lazy-wiki
  else run claude plugin marketplace add "$REPO"; fi
  # Claude caches installs per version: without a version bump in plugin.json, update is a no-op.
  if claude plugin list 2>/dev/null | grep -q "lazy-wiki@lazy-wiki"; then run claude plugin update lazy-wiki@lazy-wiki
  else run claude plugin install lazy-wiki@lazy-wiki; fi
fi

if command -v codex >/dev/null; then
  market=$(codex plugin marketplace list 2>/dev/null | awk '$1 == "lazy-wiki" {print $2}')
  # Git marketplaces live under ~/.codex; any other root is a local dev checkout, which can't upgrade.
  if [[ $market == "$HOME/.codex/"* ]]; then run codex plugin marketplace upgrade lazy-wiki
  else
    [[ -n $market ]] && run codex plugin marketplace remove lazy-wiki
    run codex plugin marketplace add "$REPO"
  fi
  run codex plugin add lazy-wiki@lazy-wiki
fi

if command -v agent >/dev/null; then
  if agent plugin marketplace list 2>/dev/null | grep -q lazy-wiki; then run agent plugin marketplace update lazy-wiki
  else run agent plugin marketplace add "$REPO"; fi
  echo "Cursor: in an agent session, /plugin and install lazy-wiki"
fi

if ((${#failed[@]})); then
  printf 'failed: %s\n' "${failed[@]}" >&2
  exit 1
fi
echo "done; restart running agents to load the new version"
