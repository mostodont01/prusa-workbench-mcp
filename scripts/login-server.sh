#!/usr/bin/env bash
# Log the server's Workbench viewer in to Prusa Connect (so the phone app can send to the printer):
#   scripts/login-server.sh server            sign in in Firefox (already logged in to Google / Prusa there)
#   scripts/login-server.sh server --window   sign in in the small login window instead
# Firefox asks whether to open the final link with "Prusa Workbench login": allow it. The tokens go straight to the
# server (~/.config/prusa-workbench there, mode 600). It is a separate login: the laptop's own stays as it is
# (Prusa refresh tokens rotate, so two machines must not share one).
set -euo pipefail
HOST=${1:?usage: login-server.sh <ssh-host> [--window]}
MODE=--browser
[ "${2:-}" = --window ] && MODE=
REPO=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
chmod 700 "$tmp"
(cd "$REPO" && PRUSA_WORKBENCH_STATE="$tmp" /usr/bin/python3 -m prusa_workbench.connect_login $MODE)
[ -s "$tmp/connect-tokens.json" ] || { echo "not logged in (see the error above)" >&2; exit 1; }
ssh "$HOST" 'mkdir -p ~/.config/prusa-workbench && chmod 700 ~/.config/prusa-workbench'
scp -q -p "$tmp/connect-tokens.json" "$HOST:.config/prusa-workbench/connect-tokens.json"
ssh "$HOST" 'chmod 600 ~/.config/prusa-workbench/connect-tokens.json'
echo "$HOST is logged in to Prusa Connect"
