#!/bin/bash
# Instala o firewall da ZONA PUBLICA. Rodar UMA vez, como root:
#   sudo bash ~/docker/publico/firewall/instalar.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
DIR="$(cd "$(dirname "$0")" && pwd)"

install -o root -g root -m 0755 "$DIR/kalymos-publico-firewall.sh" /usr/local/bin/kalymos-publico-firewall.sh

cat > /etc/systemd/system/kalymos-publico-firewall.service <<'UNIT'
[Unit]
Description=Kalymos - isolamento da zona publica (rede docker publico) no iptables
After=docker.service kalymos-docker-firewall.service
Requires=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/bin/kalymos-publico-firewall.sh

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now kalymos-publico-firewall.service
systemctl --no-pager --lines=3 status kalymos-publico-firewall.service | head -5
