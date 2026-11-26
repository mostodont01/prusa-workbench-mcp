#!/usr/bin/env bash
# Put the Workbench viewer (and its phone app) on an always-on Linux box, e.g. the home tablet:
#   scripts/install-server.sh server            (ssh host alias; the user there needs sudo without a password)
#
# On the server: rsync, the viewer from GitHub (stdlib only: runs on the system python3, no PrusaSlicer needed) as the
# systemd service prusa-workbench-viewer on 127.0.0.1:8765, and `tailscale serve` HTTPS on port 8443
#   -> https://<server>.<tailnet>.ts.net:8443  (open it on the phone, Install app).
# On this laptop: a systemd user timer that mirrors ~/print-jobs there every 2 minutes (prusa_workbench.mirror).
# Sending to the printer from the server needs its own Prusa Connect login: scripts/login-server.sh <host>.
set -euo pipefail
HOST=${1:?usage: install-server.sh <ssh-host>}
REPO=$(cd "$(dirname "$0")/.." && pwd)

echo "== server: viewer"
ssh "$HOST" bash -s <<'REMOTE'
set -euo pipefail
command -v rsync >/dev/null || sudo -n apt-get install -y -qq rsync
tmp=$(mktemp -d)
curl -fsSL https://github.com/mostodont01/prusa-workbench-mcp/archive/refs/heads/main.zip -o "$tmp/wb.zip"
python3 -m zipfile -e "$tmp/wb.zip" "$tmp"
rm -rf ~/prusa-workbench && mv "$tmp"/prusa-workbench-mcp-main ~/prusa-workbench && rm -rf "$tmp"
mkdir -p ~/print-jobs
sudo -n tee /etc/systemd/system/prusa-workbench-viewer.service >/dev/null <<UNIT
[Unit]
Description=Prusa Workbench viewer (print jobs mirrored from the laptop)
Wants=network-online.target
After=network-online.target

[Service]
User=$USER
WorkingDirectory=$HOME/prusa-workbench
ExecStart=/usr/bin/python3 -m prusa_workbench.viewer --jobs $HOME/print-jobs
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
sudo -n systemctl daemon-reload
sudo -n systemctl enable prusa-workbench-viewer.service
sudo -n systemctl restart prusa-workbench-viewer.service
if command -v tailscale >/dev/null; then sudo -n tailscale serve --bg --https=8443 8765 >/dev/null; fi
for _ in $(seq 20); do curl -fsS http://127.0.0.1:8765/ >/dev/null 2>&1 && break; sleep 1; done
curl -fsS http://127.0.0.1:8765/ >/dev/null && echo "viewer running on $(hostname)"
tailscale serve status 2>/dev/null | grep -A1 8443 || true
REMOTE

echo "== laptop: mirror timer"
UNITS=~/.config/systemd/user
mkdir -p "$UNITS"
cat > "$UNITS/prusa-workbench-mirror.service" <<UNIT
[Unit]
Description=Mirror print jobs to $HOST (Prusa Workbench)

[Service]
Type=oneshot
WorkingDirectory=$REPO
ExecStart=$REPO/.venv/bin/python -m prusa_workbench.mirror $HOST
UNIT
cat > "$UNITS/prusa-workbench-mirror.timer" <<UNIT
[Unit]
Description=Mirror print jobs to $HOST every 2 minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec=2min

[Install]
WantedBy=timers.target
UNIT
systemctl --user daemon-reload
systemctl --user enable --now prusa-workbench-mirror.timer
systemctl --user start prusa-workbench-mirror.service
journalctl --user -u prusa-workbench-mirror.service -n 3 --no-pager -o cat
