#!/bin/sh
# Prompts for your Anthropic API key without showing it, and saves it to .env
cd "$(dirname "$0")/.." || exit 1
trap 'stty echo 2>/dev/null' EXIT INT TERM
printf "Paste your Anthropic API key, then press Enter (input is hidden): "
stty -echo
IFS= read -r KEY
stty echo
printf "\n"
KEY=$(printf "%s" "$KEY" | tr -d '[:space:]')
case "$KEY" in
  sk-ant-*) ;;
  "") echo "Nothing entered; .env unchanged."; exit 1 ;;
  *) echo "Note: that doesn't start with sk-ant-, double-check it. Saving anyway." ;;
esac
umask 077
printf "ANTHROPIC_API_KEY=%s\n" "$KEY" > .env
echo "Saved to .env (readable only by you). You can close this tab."
