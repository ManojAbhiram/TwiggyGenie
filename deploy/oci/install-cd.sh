#!/bin/bash
# Run on the dedicated Micro after domain.sh. The service never updates itself.
set -euo pipefail
root=/opt/twiggygenie
script=$(realpath "$(dirname "$0")/release.py")
cd "$root"
exec 9>"$root/domain.lock"
flock -n 9
test -f "$script"
test -s src/compose.override.yaml
grep -Fxq 'PUBLIC_URL=https://twiggygenie-abhiram.run.place' .env
grep -Fq '127.0.0.1:8077' /etc/nginx/sites-enabled/twiggy-tls
test "$(stat -c %a .env)" = 600
umask 077
if [[ ! -s active-sha ]]; then
    initial=$(basename "$(readlink -f src)")
    initial=${initial#src-}
    [[ "$initial" =~ ^[a-f0-9]{40}$ ]]
    docker image inspect twiggygenie-app:latest >/dev/null
    cp -p src/compose.override.yaml original.override.yaml
    python3 - <<'PY'
from pathlib import Path

text = Path("original.override.yaml").read_text()
marker = "  app:\n    restart: unless-stopped\n    environment:\n"
if text.count(marker) != 1 or "image:" in text:
    raise SystemExit("Unexpected app override. Check the installed Compose configuration.")
template = text.replace(marker, """  app:
    image: twiggygenie-app:__SHA__
    restart: unless-stopped
    environment:
      TWIGGY_RELEASE_SHA: "__SHA__"
""")
Path("release.template").write_text(template)
PY
    git init --bare --quiet releases.git
    echo "$initial" > active-sha
fi
test -d releases.git
test -s release.template
install -m 0700 "$script" "$root/release.py"
cat >/etc/systemd/system/twiggy-release.service <<'UNIT'
[Unit]
Description=Install a verified Twiggy Genie production commit
After=network-online.target docker.service nginx.service
Wants=network-online.target
Requires=docker.service nginx.service

[Service]
Type=oneshot
WorkingDirectory=/opt/twiggygenie
Environment=GIT_TERMINAL_PROMPT=0
UMask=0077
ExecStart=/usr/bin/flock -n /opt/twiggygenie/domain.lock /usr/bin/python3 -u /opt/twiggygenie/release.py
TimeoutStartSec=22min
UNIT
cat >/etc/systemd/system/twiggy-release.timer <<'UNIT'
[Unit]
Description=Check main for an active, CI-approved production deployment

[Timer]
OnBootSec=90s
OnUnitInactiveSec=90s
AccuracySec=5s

[Install]
WantedBy=timers.target
UNIT
chmod 0644 /etc/systemd/system/twiggy-release.{service,timer}
systemctl daemon-reload
flock -u 9
systemctl enable --now twiggy-release.timer
systemctl start twiggy-release.service
systemctl list-timers twiggy-release.timer --no-pager
