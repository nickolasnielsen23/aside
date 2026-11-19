#!/usr/bin/env bash
# Double-click to launch Aside. The Terminal window stays open when it exits.
cd "$(dirname "$0")" || exit 1
./run.sh "$@"
status=$?
echo
echo "Aside exited (status $status). Press Return to close this window."
read -r _
