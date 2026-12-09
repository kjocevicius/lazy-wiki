#!/usr/bin/env bash
# Install or update lwiki from PyPI and selected agent integrations from GitHub.
set -eo pipefail

repo=github.com/kjocevicius/lazy-wiki
package=lazy-wiki
agents=(pi omp claude codex cursor opencode)
selected=()
cli_only=false

die() { printf 'lazy-wiki: %s\n' "$*" >&2; exit 1; }
usage() {
  printf '%s\n' 'Usage: install.sh [--acp] [--cli-only | --agent NAME ...]' \
    'Agents: pi, omp, claude, codex, cursor, opencode. Repeat --agent to select multiple.' \
    'Without a selection flag, a terminal prompts for agents (default: all detected);' \
    'otherwise only the CLI is installed.'
}
agent_command() {
  case "$1" in
    cursor) printf '%s\n' agent ;;
    pi|omp|claude|codex|opencode) printf '%s\n' "$1" ;;
    *) return 1 ;;
  esac
}
while (( $# )); do
  case "$1" in
    --agent) [[ $# -ge 2 ]] || die 'Missing name after --agent'; selected+=("$2"); shift ;;
    --cli-only) cli_only=true ;;
    --acp) package='lazy-wiki[acp]' ;;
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
    if command -v "$(agent_command "$name")" >/dev/null; then available+=("$name"); fi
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
  executable=$(agent_command "$name") || die "Unknown agent: $name"
  command -v "$executable" >/dev/null || die "Install $executable before selecting $name"
done
command -v uv >/dev/null || die 'Install uv first: https://docs.astral.sh/uv/getting-started/installation/'

uv tool install --upgrade "$package"

install_opencode() {
  local dest="${XDG_CONFIG_HOME:-$HOME/.config}/opencode/skills/lazy-wiki"
  # A symlinked skill belongs to a skill manager; writing through it would change that manager's copy.
  [[ ! -L $dest ]] || { printf 'Skill at %s is a symlink; update it with its skill manager.\n' "$dest" >&2; return 1; }
  mkdir -p "$dest" && "$(uv tool dir --bin)/lwiki" skill --stub > "$dest/SKILL.md" || return
  printf 'OpenCode skill installed at %s (manual browser handoff).\n' "$dest"
}

install_agent() {
  local listing market source
  case "$1" in
    pi)
      listing=$(pi list) || return
      # Update an existing install under its recorded source (older installs used SSH).
      source=$(grep -o "git:[^[:space:]]*kjocevicius/lazy-wiki" <<< "$listing" | head -n 1) || :
      if [[ -n $source ]]; then pi update "$source"
      else pi install "git:$repo"; fi ;;
    omp) omp plugin install --force "git:$repo" ;;
    claude)
      listing=$(claude plugin marketplace list) || return
      if [[ $listing == *lazy-wiki* ]]; then claude plugin marketplace update lazy-wiki || return
      else claude plugin marketplace add "https://$repo" || return; fi
      listing=$(claude plugin list) || return
      if [[ $listing == *lazy-wiki@lazy-wiki* ]]; then claude plugin update lazy-wiki@lazy-wiki
      else claude plugin install lazy-wiki@lazy-wiki; fi ;;
    codex)
      listing=$(codex plugin marketplace list) || return
      market=$(awk '$1 == "lazy-wiki" {sub(/^[^[:space:]]+[[:space:]]+/, ""); print; exit}' <<< "$listing")
      if [[ -z $market ]]; then codex plugin marketplace add "https://$repo" || return
      elif [[ $market == "${CODEX_HOME:-$HOME/.codex}/.tmp/marketplaces/"* ]]; then
        codex plugin marketplace upgrade lazy-wiki || return
      else
        printf 'Codex: using the existing marketplace at %s. Update that checkout separately.\n' "$market"
      fi
      codex plugin add lazy-wiki@lazy-wiki ;;
    cursor)
      listing=$(agent plugin marketplace list) || return
      if [[ $listing == *lazy-wiki* ]]; then agent plugin marketplace update lazy-wiki || return
      else agent plugin marketplace add "https://$repo" || return; fi
      printf '%s\n' 'Cursor: open /plugin in an agent session and install lazy-wiki.' ;;
    opencode) install_opencode ;;
  esac
}

failed=()
for name in "${agents[@]}"; do
  for choice in "${selected[@]}"; do
    [[ $name == "$choice" ]] || continue
    install_agent "$name" || failed+=("$name")
    break
  done
done
[[ ${#failed[@]} -eq 0 ]] || die "CLI installed; agent setup failed for: ${failed[*]}"
printf '%s\n' 'lwiki installed. Run lwiki --help, or start a new agent session to use the skill.'
