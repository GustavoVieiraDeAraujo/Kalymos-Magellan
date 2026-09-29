#!/bin/bash
# Isolamento da ZONA PUBLICA do servidor Kalymos (Kalymos Magellan): toda a
# faixa 172.30.0.0/16 e publica -- a rede "publico" (cloudflared + portfolio)
# e uma sub-rede /24 por projeto. Nenhuma rede privada pode usar essa faixa.
# Entre projetos publicos o proprio Docker ja isola (redes bridge diferentes
# nao se falam); estas regras cuidam da fronteira publico x resto.
# Idempotente: apaga as regras marcadas com o comentario
# "kalymos-publico" e recria todas, entao pode rodar quantas vezes quiser.
#
# O que a zona publica PODE: falar entre os proprios containers publicos e
# sair pra internet (o cloudflared precisa conectar na Cloudflare).
# O que ela NAO pode: alcancar o host, as redes privadas do Docker, a LAN,
# o Tailscale ou qualquer endereco privado. E nada privado inicia conexao
# pra dentro dela.
set -euo pipefail

SUB="172.30.0.0/16"
TAG="kalymos-publico"
PRIVADAS=("10.0.0.0/8" "172.16.0.0/12" "192.168.0.0/16" "100.64.0.0/10" "169.254.0.0/16")

limpar() {
    # "|| true": na primeira execucao nao ha regra marcada, o grep sai com 1 e,
    # com pipefail, isso derrubava o script antes de aplicar qualquer regra
    local cadeia="$1" regras
    regras="$(iptables -S "$cadeia" 2>/dev/null | grep -- "--comment $TAG" | sed "s/^-A /-D /" || true)"
    [ -z "$regras" ] && return 0
    while read -r regra; do
        eval iptables $regra
    done <<< "$regras"
}

iptables -N DOCKER-USER 2>/dev/null || true
limpar DOCKER-USER
limpar INPUT

# DOCKER-USER: inseridas de baixo pra cima (-I 1), entao a ordem final e a inversa desta lista
for rede in "${PRIVADAS[@]}"; do
    iptables -I DOCKER-USER 1 -s "$SUB" -d "$rede" -m comment --comment "$TAG" -j DROP
done
# nada de fora da zona publica abre conexao nova pra dentro dela
iptables -I DOCKER-USER 1 -d "$SUB" ! -s "$SUB" -m conntrack --ctstate NEW -m comment --comment "$TAG" -j DROP
# respostas de conexoes ja estabelecidas (ex: saida pra internet) passam
iptables -I DOCKER-USER 1 -s "$SUB" -m conntrack --ctstate ESTABLISHED,RELATED -m comment --comment "$TAG" -j RETURN
# trafego entre os proprios containers publicos passa
iptables -I DOCKER-USER 1 -s "$SUB" -d "$SUB" -m comment --comment "$TAG" -j RETURN

# INPUT: container publico nao alcanca nenhum servico do proprio host
iptables -I INPUT 1 -s "$SUB" -m comment --comment "$TAG" -j DROP

echo "zona publica isolada: $(iptables -S DOCKER-USER | grep -c "$TAG") regras em DOCKER-USER, $(iptables -S INPUT | grep -c "$TAG") em INPUT"
