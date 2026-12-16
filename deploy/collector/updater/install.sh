#!/usr/bin/env bash
# Richtet den Update-Dienst des PaperHawk-Sammlers ein (einmalig, als root).
# Aufruf: sudo /opt/paperhawk-sammler/app/deploy/collector/updater/install.sh
set -euo pipefail
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
base="$(cd "$here/../../../.." && pwd)"
[ -d "$base/app/.git" ] && [ -d "$base/data" ] || { echo "Nicht gefunden: $base/app bzw. $base/data"; exit 1; }
[ "$(id -u)" -eq 0 ] || { echo "Bitte als root bzw. mit sudo ausführen."; exit 1; }
chmod 755 "$here/update.sh"

cat > /etc/systemd/system/paperhawk-sammler-update.service <<UNIT
[Unit]
Description=PaperHawk-Sammler: angeforderte Aktualisierung ausführen

[Service]
Type=oneshot
ExecStart=$here/update.sh
TimeoutStartSec=1800
UNIT

cat > /etc/systemd/system/paperhawk-sammler-update.path <<UNIT
[Unit]
Description=PaperHawk-Sammler: auf Aktualisierungsanforderung warten

[Path]
PathExists=$base/data/update-request
Unit=paperhawk-sammler-update.service

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now paperhawk-sammler-update.path
"$here/update.sh" --status
echo "Update-Dienst eingerichtet. PaperHawk zeigt den Sammler gleich mit Update-Dienst an."
