#!/usr/bin/env bash
# Install or update lwiki from PyPI, then set up selected agents with `lwiki setup`.
set -eo pipefail

package='lazy-wiki[acp,search]'
agents=(pi omp claude codex opencode)
selected=()
cli_only=false

die() { printf 'lazy-wiki: %s\n' "$*" >&2; exit 1; }
usage() {
  printf '%s\n' 'Usage: install.sh [--minimal] [--cli-only | --agent NAME ...]' \
    'Agents: pi, omp, claude, codex, opencode. Repeat --agent to select multiple.' \
    'Without a selection flag, a terminal prompts for agents (default: all detected);' \
    'otherwise only the CLI is installed.'
}
while (( $# )); do
  case "$1" in
    --agent) [[ $# -ge 2 ]] || die 'Missing name after --agent'; selected+=("$2"); shift ;;
    --cli-only) cli_only=true ;;
    --minimal) package=lazy-wiki ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown option: $1" ;;
  esac
  shift
done

if $cli_only; then
  [[ ${#selected[@]} -eq 0 ]] || die 'Use either --cli-only or --agent'
elif [[ ${#selected[@]} -eq 0 ]] && ( : </dev/tty ) 2>/dev/null; then
  available=()
  for name in "${agents[@]}"; do
    if command -v "$name" >/dev/null; then available+=("$name"); fi
  done
  if [[ ${#available[@]} -gt 0 ]]; then
    printf 'Agent integrations to set up [%s]\n' "${available[*]}" >/dev/tty
    printf 'Press Enter for all, type names to choose, or "none" for the CLI only: ' >/dev/tty
    read -r -a selected </dev/tty || die 'Installation cancelled'
    if [[ ${#selected[@]} -eq 0 ]]; then selected=("${available[@]}")
    elif [[ ${selected[*]} == none ]]; then selected=(); fi
  fi
fi
for name in "${selected[@]}"; do
  [[ " ${agents[*]} " == *" $name "* ]] || die "Unknown agent: $name"
  command -v "$name" >/dev/null || die "Install $name before selecting it"
done
command -v uv >/dev/null || die 'Install uv first: https://docs.astral.sh/uv/getting-started/installation/'

uv tool install --upgrade "$package"
if [[ ${#selected[@]} -gt 0 ]]; then
  "$(uv tool dir --bin)/lwiki" setup "${selected[@]}" || die 'CLI installed; agent setup failed (see above)'
fi
printf '%s\n' 'lwiki installed. Run lwiki --help, or start a new agent session to use the skill.'
