#!/usr/bin/env bash
# Install or update lwiki and selected agent integrations from GitHub.
set -eo pipefail

repo=git@github.com:kjocevicius/lazy-wiki
source_url=git+ssh://git@github.com/kjocevicius/lazy-wiki.git@main
package=lazy-wiki
agents=(pi omp claude codex cursor opencode)
selected=()
cli_only=false
original_path=$PATH

die() { printf 'lazy-wiki: %s\n' "$*" >&2; exit 1; }
usage() {
  printf '%s\n' 'Usage: install.sh [--acp] [--cli-only | --agent NAME ...]' \
    'Agents: pi, omp, claude, codex, cursor, opencode. Repeat --agent to select multiple.' \
    'Without a selection flag, prompt on a terminal; otherwise install the CLI only.'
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
    printf 'Available agent integrations: %s\n' "${available[*]}" >/dev/tty
    printf 'Enter names separated by spaces, or press Enter for CLI only: ' >/dev/tty
    read -r -a selected </dev/tty || die 'Installation cancelled'
  fi
fi
for name in "${selected[@]}"; do
  executable=$(agent_command "$name") || die "Unknown agent: $name"
  command -v "$executable" >/dev/null || die "Install $executable before selecting $name"
done
command -v git >/dev/null || die 'Install Git first'

scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
if ! command -v uv >/dev/null; then
  uv_bin="$HOME/.local/bin"
  export PATH="$uv_bin:$PATH"
  if ! command -v uv >/dev/null; then
    printf '%s\n' 'Installing uv to manage the lwiki environment...'
    curl -fsSL https://astral.sh/uv/install.sh -o "$scratch/uv-install.sh"
    UV_NO_MODIFY_PATH=1 UV_INSTALL_DIR="$uv_bin" sh "$scratch/uv-install.sh"
  fi
fi

uv tool install --upgrade "$package @ $source_url"
tool_bin=$(uv tool dir --bin)
if [[ $(PATH="$original_path" command -v lwiki || :) != "$tool_bin/lwiki" ]]; then
  printf 'Add %s to PATH before starting your agent. To update your shell profile, run:\n  %q tool update-shell\n' \
    "$tool_bin" "$(command -v uv)"
fi

install_opencode() (
  local dest="${XDG_CONFIG_HOME:-$HOME/.config}/opencode/skills/lazy-wiki"
  local staging="${dest%/*}/.lazy-wiki-install"
  mkdir -p "${dest%/*}" || return
  # Reserve a staging directory on the same filesystem for this update.
  mkdir "$staging" || return
  trap '
    if [[ -d $staging/previous && ! -e $dest && ! -L $dest ]]; then
      if ! mv "$staging/previous" "$dest"; then
        printf "Could not restore the OpenCode skill. The previous copy is at %s.\n" "$staging/previous" >&2
        exit 1
      fi
    fi
    rm -rf -- "$staging"
  ' EXIT
  trap 'exit 1' HUP INT TERM

  if [[ -L $dest || ( -e $dest && ! -f $dest/.lwiki-installer ) ]]; then
    printf 'A skill already exists at %s. Update it with its original installer or move it aside.\n' "$dest" >&2
    return 1
  fi
  # Stage the whole skill before moving the installed copy out of the way.
  git clone --quiet --depth 1 --branch main "$repo" "$scratch/checkout" &&
    mkdir "$staging/new" &&
    cp -R "$scratch/checkout/skills/lazy-wiki/." "$staging/new/" &&
    touch "$staging/new/.lwiki-installer" || return
  if [[ -d $dest ]]; then
    mv "$dest" "$staging/previous" || return
  fi
  mv "$staging/new" "$dest" || return
  printf 'OpenCode skill installed at %s (manual browser handoff).\n' "$dest"
)

install_agent() {
  local listing market
  case "$1" in
    pi)
      listing=$(pi list) || return
      if [[ $listing == *"git:$repo"* ]]; then pi update "git:$repo"
      else pi install "git:$repo"; fi ;;
    omp) omp plugin install --force "git:$repo" ;;
    claude)
      listing=$(claude plugin marketplace list) || return
      if [[ $listing == *lazy-wiki* ]]; then claude plugin marketplace update lazy-wiki || return
      else claude plugin marketplace add "$repo" || return; fi
      listing=$(claude plugin list) || return
      if [[ $listing == *lazy-wiki@lazy-wiki* ]]; then claude plugin update lazy-wiki@lazy-wiki
      else claude plugin install lazy-wiki@lazy-wiki; fi ;;
    codex)
      listing=$(codex plugin marketplace list) || return
      market=$(awk '$1 == "lazy-wiki" {sub(/^[^[:space:]]+[[:space:]]+/, ""); print; exit}' <<< "$listing")
      if [[ -z $market ]]; then codex plugin marketplace add "$repo" || return
      elif [[ $market == "${CODEX_HOME:-$HOME/.codex}/.tmp/marketplaces/"* ]]; then
        codex plugin marketplace upgrade lazy-wiki || return
      else
        printf 'Codex: using the existing marketplace at %s. Update that checkout separately.\n' "$market"
      fi
      codex plugin add lazy-wiki@lazy-wiki ;;
    cursor)
      listing=$(agent plugin marketplace list) || return
      if [[ $listing == *lazy-wiki* ]]; then agent plugin marketplace update lazy-wiki || return
      else agent plugin marketplace add "$repo" || return; fi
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
