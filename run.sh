#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
if [ "$1" = "--selftest" ]; then exec uv run python -m aside.selftest; fi
BIN=helper/.build/release/aside-helper
need=0
if [ ! -x "$BIN" ]; then need=1
elif [ -n "$(find helper -path helper/.build -prune -o -type f \( -name '*.swift' -o -name Package.swift \) -newer "$BIN" -print 2>/dev/null | head -1)" ]; then need=1; fi
if [ "$need" = 1 ]; then
  echo "Building helper..."
  swift build -c release --package-path helper
fi
exec uv run python -m aside "$@"
