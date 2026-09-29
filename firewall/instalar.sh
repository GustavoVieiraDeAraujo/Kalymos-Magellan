#!/bin/bash
# Instala (ou atualiza) a parte do HOST da zona publica. Rodar como root:
#   sudo bash ~/magellan/firewall/instalar.sh
# - firewall de isolamento (servico kalymos-publico-firewall)
# - teto de recursos da zona publica inteira (magellan.slice)
# Idempotente: pode rodar de novo sempre que um desses arquivos mudar.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
DIR="$(cd "$(dirname "$0")/.." && pwd)"

install -o root -g root -m 0755 "$DIR/firewall/kalymos-publico-firewall.sh" /usr/local/bin/kalymos-publico-firewall.sh
install -o root -g root -m 0644 "$DIR/host/magellan.slice" /etc/systemd/system/magellan.slice

cat > /etc/systemd/system/kalymos-publico-firewall.service <<'UNIT'
[Unit]
Description=Kalymos - isolamento da zona publica (Kalymos Magellan, 172.30.0.0/16) no iptables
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
systemctl enable kalymos-publico-firewall.service >/dev/null
systemctl restart kalymos-publico-firewall.service
systemctl start magellan.slice
echo "--- firewall:"; systemctl --no-pager --lines=0 status kalymos-publico-firewall.service | sed -n 3p
echo "--- teto da zona publica:"; systemctl show magellan.slice -p CPUQuotaPerSecUSec -p MemoryMax -p MemoryHigh -p TasksMax
