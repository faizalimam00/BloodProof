#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
if ! command -v blood >/dev/null 2>&1; then
  echo "Blood 0.0.30 is required. See https://blood-lang.org/ and README.md." >&2
  exit 2
fi
if ! command -v clang >/dev/null 2>&1 && [ -z "${BLOOD_CC:-}" ]; then
  echo "Clang 16+ is required (or set BLOOD_CC)." >&2
  exit 2
fi
blood check
blood test --engine vm
mkdir -p "$HOME/.local/bin"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
blood build --release -o "$tmp/bloodproof"
"$tmp/bloodproof" verify examples/valid-charge.json >/dev/null
install -m 755 "$tmp/bloodproof" "$HOME/.local/bin/bloodproof"
echo "Installed $HOME/.local/bin/bloodproof. Add ~/.local/bin to PATH."
if command -v python3 >/dev/null 2>&1; then
  install -m 755 integrations/project.py "$HOME/.local/bin/bloodproof-project"
  echo "Installed bloodproof-project. From your app repository: bloodproof-project init"
fi
echo "Try: bloodproof verify examples/duplicate-charge.json"
echo "For MCP: python3 $(pwd)/integrations/mcp_server.py --binary $HOME/.local/bin/bloodproof"
