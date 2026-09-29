#!/usr/bin/env python3
"""
Fiscal da fronteira entre a zona PRIVADA e a zona PUBLICA (Kalymos Magellan).

Roda de hora em hora (cron do admin) e confere as regras que mantem as duas
zonas separadas. Avisa no WhatsApp SO quando o resultado muda (violacao nova,
ou tudo voltou ao normal), pra nao virar ruido.

Regras:
  - container publico (nome pub-* ou etiqueta kalymos.zona=publica): tem a
    etiqueta e o nome no padrao, so em redes publicas, sem porta publicada no
    host, sem privileged, sem capabilities extras, dentro do teto
    magellan.slice, sem docker.sock, e so monta ~/magellan ou volumes pub_*
  - container privado: nunca ligado a uma rede publica
  - redes: publico e pub-* sempre dentro de 172.30.0.0/16; nenhuma rede
    privada nessa faixa
  - host: firewall de isolamento e teto de recursos ativos

    python3 fiscal.py              # confere e avisa se mudou
    python3 fiscal.py --sem-avisar # so confere e imprime (teste)
"""

import datetime
import ipaddress
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

FAIXA_PUBLICA = ipaddress.ip_network("172.30.0.0/16")
PASTA_PUBLICA = "/home/admin/magellan/"
AQUI = Path(__file__).resolve().parent
ESTADO = AQUI / "estado.json"
ENV_ALERTA = Path("/home/admin/docker/backup/.env")  # mesma chave do WAHA que o backup usa
WAHA_URL = "http://127.0.0.1:3100"
CHAT_ALERTA = "120363428566452639@g.us"  # mesmo grupo dos avisos do backup
IDENTIFICADOR = "[magellan-fiscal]"


def sh(*args: str) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


def nome_publico(nome: str) -> bool:
    return nome == "publico" or nome.startswith("pub-")


def conferir() -> list[str]:
    violacoes: list[str] = []

    ids_redes = sh("docker", "network", "ls", "-q").split()
    redes = json.loads(sh("docker", "network", "inspect", *ids_redes)) if ids_redes else []
    redes_publicas: set[str] = set()
    for rede in redes:
        nome = rede["Name"]
        if nome in ("host", "none"):
            continue
        subredes = [c["Subnet"] for c in (rede.get("IPAM", {}).get("Config") or []) if c.get("Subnet") and ":" not in c["Subnet"]]
        na_faixa = any(ipaddress.ip_network(s).subnet_of(FAIXA_PUBLICA) for s in subredes)
        if na_faixa:
            redes_publicas.add(nome)
        if nome_publico(nome) and not na_faixa:
            violacoes.append(f"rede publica '{nome}' fora da faixa 172.30.0.0/16 ({', '.join(subredes) or 'sem sub-rede'})")
        if na_faixa and not nome_publico(nome):
            violacoes.append(f"rede '{nome}' usa a faixa publica mas nao tem nome publico (publico / pub-*)")

    ids = sh("docker", "ps", "-aq").split()
    containers = json.loads(sh("docker", "inspect", *ids)) if ids else []
    for c in containers:
        nome = c["Name"].lstrip("/")
        etiquetas = c["Config"].get("Labels") or {}
        zona = etiquetas.get("kalymos.zona")
        hc = c["HostConfig"]
        redes_c = set((c["NetworkSettings"].get("Networks") or {}).keys())

        if zona == "publica" or nome.startswith("pub-"):
            if zona != "publica":
                violacoes.append(f"{nome}: container publico sem a etiqueta kalymos.zona=publica")
            if not nome.startswith("pub-"):
                violacoes.append(f"{nome}: container publico fora do padrao de nome pub-*")
            fora = sorted(redes_c - redes_publicas)
            if fora:
                violacoes.append(f"{nome}: container publico ligado a rede privada ({', '.join(fora)})")
            if hc.get("PortBindings"):
                violacoes.append(f"{nome}: container publico com porta publicada no host")
            if hc.get("Privileged"):
                violacoes.append(f"{nome}: container publico em modo privileged")
            if hc.get("CapAdd"):
                violacoes.append(f"{nome}: container publico com capabilities extras ({', '.join(hc['CapAdd'])})")
            if hc.get("CgroupParent") != "magellan.slice":
                violacoes.append(f"{nome}: container publico fora do teto de recursos magellan.slice")
            for m in c.get("Mounts") or []:
                origem = m.get("Source", "")
                if "docker.sock" in origem:
                    violacoes.append(f"{nome}: container publico monta o docker.sock")
                elif m.get("Type") == "bind" and not origem.startswith(PASTA_PUBLICA):
                    violacoes.append(f"{nome}: container publico monta pasta fora de ~/magellan ({origem})")
                elif m.get("Type") == "volume" and not m.get("Name", "").startswith("pub_"):
                    violacoes.append(f"{nome}: container publico usa volume fora do padrao pub_* ({m.get('Name')})")
        else:
            dentro = sorted(redes_c & redes_publicas)
            if dentro:
                violacoes.append(f"{nome}: container privado ligado a rede publica ({', '.join(dentro)})")

    for unidade, o_que in (("kalymos-publico-firewall.service", "firewall de isolamento"), ("magellan.slice", "teto de recursos")):
        estado = subprocess.run(["systemctl", "is-active", unidade], capture_output=True, text=True).stdout.strip()
        if estado != "active":
            violacoes.append(f"host: {o_que} ({unidade}) esta '{estado}'")

    return sorted(set(violacoes))


def avisar(texto: str) -> None:
    chave = ""
    try:
        for linha in ENV_ALERTA.read_text().splitlines():
            if linha.startswith("WAHA_API_KEY="):
                chave = linha.split("=", 1)[1].strip().strip('"')
    except OSError as e:
        print(f"nao consegui ler a chave do WAHA: {e}")
        return
    corpo = json.dumps({"session": "default", "chatId": CHAT_ALERTA, "text": f"{IDENTIFICADOR} {texto}"}).encode()
    req = urllib.request.Request(f"{WAHA_URL}/api/sendText", data=corpo, method="POST",
                                 headers={"Content-Type": "application/json", "X-Api-Key": chave})
    try:
        urllib.request.urlopen(req, timeout=15)
        print("aviso enviado")
    except Exception as e:
        print(f"falha ao avisar no WhatsApp: {e}")


def main() -> int:
    sem_avisar = "--sem-avisar" in sys.argv
    agora = datetime.datetime.now().isoformat(timespec="seconds")
    try:
        violacoes = conferir()
    except Exception as e:
        violacoes = [f"fiscal nao conseguiu conferir a fronteira: {e}"]

    print(f"[{agora}] {len(violacoes)} violacao(oes)" + "".join(f"\n  - {v}" for v in violacoes))
    if sem_avisar:
        return 1 if violacoes else 0

    try:
        anteriores = json.loads(ESTADO.read_text())
    except (OSError, ValueError):
        anteriores = []

    if violacoes != anteriores:
        if violacoes:
            novas = [v for v in violacoes if v not in anteriores]
            avisar("🚨 *Fronteira privado x publico violada*\n" + "\n".join(f"• {v}" for v in violacoes)
                   + (f"\n\n{len(novas)} nova(s) desde a ultima conferencia." if anteriores else ""))
        else:
            avisar("✅ *Fronteira privado x publico ok de novo* — nenhuma violacao.")
        ESTADO.write_text(json.dumps(violacoes, ensure_ascii=False, indent=2))
    return 1 if violacoes else 0


if __name__ == "__main__":
    sys.exit(main())
