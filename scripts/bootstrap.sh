#!/bin/sh
# Install the pinned upstream toolchain and build locally; no root or API keys.
set -eu
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
if ! command -v clang >/dev/null 2>&1 && [ -z "${BLOOD_CC:-}" ]; then
  echo "Install Clang 16+ (18+ for Linux arm64) first, or set BLOOD_CC." >&2
  exit 2
fi
if ! command -v blood >/dev/null 2>&1 || ! blood --version | grep -q '^blood 0\.0\.30 '; then
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT HUP INT TERM
  curl -fsSL https://blood-lang.org/install.sh -o "$tmp/install.sh"
  sh "$tmp/install.sh" --version 0.0.30
fi
sh scripts/install.sh
if command -v python3 >/dev/null 2>&1; then
  echo "MCP configuration (copy into your MCP host):"
  python3 scripts/agent_config.py --binary "$HOME/.local/bin/bloodproof"
fi
