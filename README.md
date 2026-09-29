# Kalymos Magellan

A **zona pública** do servidor Kalymos: tudo o que é exposto na internet mora aqui, **isolado** do resto do servidor.

O nome vem das **Nuvens de Magalhães**, galáxias-satélite que orbitam a Via Láctea mas são separadas dela, visíveis a olho nu do Hemisfério Sul. É o papel desta zona: acompanha o servidor, fica à vista de todo mundo e não faz parte do núcleo privado.

## Regra de arquitetura

| Zona | O que tem | Como se acessa |
|---|---|---|
| **Privada** | Tudo o que é inerente ao servidor: Grafana, Prometheus, Loki, Alloy, Gitea, Vaultwarden, NPM, Keycloak, Jenkins, WAHA, CrowdSec, e os serviços internos Hoag, Cartwheel e auto-aws | **Só pelo Tailscale.** Nunca entra no túnel público. |
| **Pública** | Projetos de exposição (portfólio e projetos pessoais) | **Só pelo Cloudflare Tunnel**, em `*.gustavovieiradearaujo.dev` |

Nenhum container público é ligado a uma rede privada, e nenhum container privado é ligado à rede `publico`.

## Como o isolamento funciona

- **Faixa própria:** toda a `172.30.0.0/16` é pública e nenhuma rede privada pode usá-la. A rede `publico` (172.30.0.0/24, `cloudflared` + portfólio) é a primeira sub-rede; cada projeto novo ganha a sua `pub-<app>` (172.30.N.0/24). Redes bridge diferentes não se falam, então um projeto comprometido não alcança os outros.
- **Teto de recursos da zona inteira:** todo container público roda dentro do `magellan.slice` (`host/magellan.slice`: 2 CPUs, 5G de memória com aperto e 6G de máximo, 4096 processos). Somados, os projetos públicos nunca tiram CPU nem memória da zona privada, mesmo sob ataque.
- **Etiqueta de zona:** todo container público tem `kalymos.zona=publica`. A âncora `*endurecido` já coloca a etiqueta e o `cgroup_parent`.
- **Firewall do host** (`/usr/local/bin/kalymos-publico-firewall.sh`, reaplicado a cada boot pelo serviço `kalymos-publico-firewall`):
  - a zona pública **não alcança** o host, as redes privadas do Docker (172.16/12), a LAN (192.168/16), o Tailscale (100.64/10), 10/8 nem link-local;
  - **pode** falar entre os próprios containers públicos e sair para a internet (o `cloudflared` precisa conectar na Cloudflare);
  - nada de fora da zona pública abre conexão nova para dentro dela.
- **Entrada:** só pelo `cloudflared`, que abre conexão de **saída** para a Cloudflare. Nenhuma porta do host é publicada e nenhuma porta do roteador é aberta.
- **Containers endurecidos:** `read_only`, `cap_drop: ALL`, `no-new-privileges`, usuário não-root, limites de memória, CPU e processos, sem `docker.sock`.
- **Credenciais:** `cloudflared/` tem só a configuração e a credencial **deste túnel** (montada somente leitura). `cloudflared-conta/` tem o certificado da conta Cloudflare (dá poder sobre o DNS) e **nunca** é montada no container que fica no ar; é usada só para criar túnel e rotas de DNS.

## Fiscal da fronteira

`fiscal/fiscal.py` roda de hora em hora (cron do `admin`, minuto 17) e confere:

- **Container público** (nome `pub-*` ou etiqueta `kalymos.zona=publica`): etiqueta e nome no padrão, só redes públicas, sem porta publicada no host, sem `privileged`, sem capabilities extras, dentro do `magellan.slice`, sem `docker.sock`, e só monta `~/magellan` ou volumes `pub_*`.
- **Container privado:** nunca ligado a uma rede pública.
- **Redes:** `publico` e `pub-*` dentro de 172.30.0.0/16, e nenhuma rede privada nessa faixa.
- **Host:** firewall de isolamento e `magellan.slice` ativos.

Só avisa no grupo de alertas (prefixo `[magellan-fiscal]`) quando o resultado **muda**, seja uma violação nova ou a volta ao normal. O estado fica em `fiscal/estado.json` e o histórico em `fiscal/fiscal.log`, ambos fora do git.

```bash
python3 ~/magellan/fiscal/fiscal.py --sem-avisar   # conferir na mão, sem mandar mensagem
```

## Parte do host (precisa de root)

O firewall e o slice ficam fora do Docker. Depois de mudar `firewall/kalymos-publico-firewall.sh` ou `host/magellan.slice`, rodar o instalador, que pode ser executado de novo sem problema:

```bash
sudo bash ~/magellan/firewall/instalar.sh
```

## Convenção de nomes

- Subdomínio: `<app>-<parte>.gustavovieiradearaujo.dev` (ex: `nyza-frontend`, `nyza-api`).
- Container: `pub-<app>-<parte>` (ex: `pub-nyza-frontend`).
- Rede do projeto: `pub-<app>`, sub-rede `172.30.N.0/24` (a próxima livre).
- O domínio principal (`gustavovieiradearaujo.dev` e `www`) aponta para `pub-portfolio-frontend`.

## Publicar um projeto novo

1. Adicionar o serviço em `docker-compose-publico.yml` usando a âncora `*endurecido`, com `container_name: pub-<app>-<parte>`, limites de recursos e **sem** portas publicadas. Criar a rede `pub-<app>` com a próxima `172.30.N.0/24` e ligar nela o projeto e o `cloudflared`.
2. Adicionar a rota em `cloudflared/config.yml`, **antes** do catch-all:
   ```yaml
   - hostname: <app>-<parte>.gustavovieiradearaujo.dev
     service: http://pub-<app>-<parte>:<porta>
   ```
   (o diretório é do usuário 65532, editar via `docker run --rm -v ~/magellan/cloudflared:/d alpine ...`)
3. Criar o DNS:
   ```bash
   IMG=cloudflare/cloudflared:2026.9.3@sha256:072c067d25ccbe61d46e18f0d0723255f2bb5304f7317caa95b27031520ff92c
   docker run --rm -v ~/magellan/cloudflared-conta:/home/nonroot/.cloudflared $IMG \
     tunnel route dns kalymos-publico <app>-<parte>.gustavovieiradearaujo.dev
   ```
4. `docker compose -f docker-compose-publico.yml up -d` (recria o `cloudflared` com a rota nova).
5. Colocar a URL do projeto em `~/docker/monitoramento/prometheus.yml`, no job `site-publico`, e reiniciar o `docker-prometheus-1`.
6. Refazer o teste de isolamento abaixo e rodar o fiscal com `--sem-avisar` (tem que dar 0 violações).

## Testar o isolamento

De dentro da zona pública, tudo que é privado tem que dar `bloqueado`, e a internet tem que abrir:

```bash
docker run --rm --network publico alpine sh -c '
  for a in 172.17.0.1:9100 192.168.1.1:80 1.1.1.1:443; do
    h=${a%:*}; p=${a#*:}
    timeout 4 nc -w 3 $h $p </dev/null >/dev/null 2>&1 && echo "ABERTO $a" || echo "bloqueado $a"
  done'
```

Resultado esperado: `bloqueado` nos dois primeiros e `ABERTO 1.1.1.1:443`.

## Monitoramento

- **De dentro, pela internet:** o `docker-blackbox-exporter-1` (zona privada, em `docker-compose-monitoramento.yml`) acessa cada URL do job `site-publico` a cada minuto, passando pela Cloudflare como um visitante. Alertas no grupo de alertas do servidor:
  - **Site público fora do ar**: crítico, depois de 3 minutos sem resposta 200 em HTTPS;
  - **Certificado do site público perto de vencer**: atenção, com menos de 14 dias.
- **Container caído:** a regra do Grafana cobre `pub-.+`.
- **De fora (recomendado):** um monitor externo gratuito (UptimeRobot, Better Stack) avisando por e-mail cobre o caso em que o servidor inteiro ou a internet cai, quando o WhatsApp (que também roda no servidor) não consegue avisar.
