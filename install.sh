#!/usr/bin/env sh
# One-line installer for gbench-tui (`gbt`, `gbtui`, `gbench-tui`)
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
#
# Optional flags (pass via `sh -s -- <flags>`):
#   --ref <branch-or-tag>   Install a specific git ref (default: main)
#   --source <path-or-url>  Install from a local path or custom git URL
#   --with-web              Include official gbench web UI (fastapi + uvicorn)
#   --no-setup              Skip running `gbt setup` after installation
#   --agents <mode>         Pass `--agents auto|all|none` to `gbt setup` (default: auto)
#   --with-mcp              Also register the optional native MCP server (`gbt mcp`) in agent configs
#                           (default: off — agents use CLI `--json` + Agent Skill `SKILL.md`)

set -eu

REPO_URL="${GBT_REPO_URL:-https://github.com/emi-dm/gbench-tui.git}"
REF="${GBT_REF:-main}"
SOURCE="${GBT_SOURCE:-}"
EXTRAS="${GBT_EXTRAS:-}"
NO_SETUP="${GBT_NO_SETUP:-0}"
AGENTS_MODE="${GBT_AGENTS:-auto}"
WITH_MCP="${GBT_WITH_MCP:-0}"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --ref)
      REF="$2"
      shift 2
      ;;
    --source)
      SOURCE="$2"
      shift 2
      ;;
    --with-web)
      EXTRAS="${EXTRAS:+$EXTRAS,}fastapi,uvicorn"
      shift
      ;;
    --no-setup)
      NO_SETUP=1
      shift
      ;;
    --agents)
      AGENTS_MODE="$2"
      shift 2
      ;;
    --with-mcp)
      WITH_MCP=1
      shift
      ;;
    -h|--help)
      sed -n '2,16p' "$0" 2>/dev/null || printf '%s\n' "Usage: curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh"
      exit 0
      ;;
    *)
      printf 'Unknown option: %s\n' "$1" >&2
      exit 2
      ;;
  esac
done

say() {
  printf '==> %s\n' "$*"
}

warn() {
  printf '⚠ %s\n' "$*" >&2
}

# Ensure standard user bin directories are in PATH for this installer session
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"

# 1. Ensure `uv` is installed
if ! command -v uv >/dev/null 2>&1; then
  say "Installing uv (Astral Python package & tool manager)..."
  if command -v curl >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
  elif command -v wget >/dev/null 2>&1; then
    wget -qO- https://astral.sh/uv/install.sh | sh
  else
    printf 'Error: curl or wget is required to install uv.\n' >&2
    exit 1
  fi
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi

if ! command -v uv >/dev/null 2>&1; then
  printf 'Error: uv was installed but is not on PATH. Add "$HOME/.local/bin" to your PATH and re-run.\n' >&2
  exit 1
fi

# 2. Resolve installation target
if [ -n "$SOURCE" ]; then
  TARGET="$SOURCE"
else
  TARGET="git+${REPO_URL}@${REF}"
fi

say "Installing gbench-tui (gbt) via uv tool install from ${TARGET}..."
if [ -n "$EXTRAS" ]; then
  uv tool install --force --python ">=3.11" --with "$EXTRAS" "$TARGET"
else
  uv tool install --force --python ">=3.11" "$TARGET"
fi

# Locate the freshly installed gbt executable
GBT_BIN=""
if [ -n "${UV_TOOL_BIN_DIR:-}" ] && [ -x "${UV_TOOL_BIN_DIR}/gbt" ]; then
  GBT_BIN="${UV_TOOL_BIN_DIR}/gbt"
elif [ -x "$HOME/.local/bin/gbt" ]; then
  GBT_BIN="$HOME/.local/bin/gbt"
elif command -v gbt >/dev/null 2>&1; then
  GBT_BIN="$(command -v gbt)"
fi

if [ -z "$GBT_BIN" ]; then
  printf 'Error: installation finished but `gbt` binary was not found.\n' >&2
  exit 1
fi

say "Installed: $($GBT_BIN --version)"

# 3. Run one-command onboarding (`gbt setup`) unless --no-setup was requested
if [ "$NO_SETUP" != "1" ]; then
  if [ "$WITH_MCP" = "1" ]; then
    say "Running gbt setup (initializing config, installing Agent Skill & registering MCP)..."
    "$GBT_BIN" setup --agents "$AGENTS_MODE" --with-mcp
  else
    say "Running gbt setup (initializing config & installing Agent Skill)..."
    "$GBT_BIN" setup --agents "$AGENTS_MODE"
  fi
fi

printf '\n'
say "Done! Quick commands to get started:"
printf '  gbt                  # Launch interactive TUI (Split-Pane Mission Control)\n'
printf '  gbt context          # View hardware, Docker, sandbox, saved endpoints & presets\n'
printf '  gbt doctor           # Verify PATH, gbench, transformers, Docker, sandbox & Skill health\n'
printf '  gbt docs --open      # Open 10-page offline interactive documentation\n'

case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *)
    warn 'Add `$HOME/.local/bin` to your shell profile (e.g. ~/.zshrc or ~/.bashrc):'
    printf '  export PATH="$HOME/.local/bin:$PATH"\n'
    ;;
esac
