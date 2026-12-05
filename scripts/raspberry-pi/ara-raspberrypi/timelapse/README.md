# timelapse — frames diários do canteiro ARA → Google Drive `CeuAzul/Timelapse/`

Fotografa a obra todos os dias a partir do relay mediamtx local (sem
credenciais da câmera) e sobe tudo às 20:00 para o Drive. Duplo propósito,
decidido por Eduardo em 26/08/2026:

1. **Timelapse** — 1 foto/dia por janela solar, das **três lentes juntas**
   (o mosaico `[lentefixa | posicao1 | lentefixa2]`; a `lentefixa2` — lente
   fixa da 2ª câmera, olhando a obra — desde 28/11/2026).
2. **Ground-truth para IA** — progresso da obra ("o que mudou entre X e Y?")
   e registro de presença de trabalhadores. A câmera grava data/hora no
   próprio frame.

## A câmera não é movida (decisão Eduardo 14/11/2026)

Eduardo reposicionou as duas lentes da iM9 para que, lado a lado, cubram
"quase 180°":

| Lente | Relay local | Pasta | Olha para |
|---|---|---|---|
| fixa (canal 2) | `rtsp://127.0.0.1:8554/canteiro-alt` | `lentefixa/` | ESQUERDA — a rua |
| PT (canal 1) | `rtsp://127.0.0.1:8554/canteiro` | `posicao1/` | DIREITA — parada na posição de repouso |
| fixa da **2ª câmera** (canal 2) | `rtsp://127.0.0.1:8554/canteiro2-alt` | `lentefixa2/` | A OBRA — 3º quadro do mosaico, à direita |

**2ª câmera (28/11/2026, pedido Eduardo: "vai ser melhor para timelapse do
progresso da obra").** A lente fixa da segunda iM9 entra nas mesmas janelas
solares e nos mesmos instantes de `trabalho`, com o mesmo carimbo no nome do
arquivo. É fotografada **por último e com menos tentativas** (`FIXA2_TRIES`
= 3): uma queda da câmera 2 gera o alerta de sempre, mas não atrasa nem
derruba as fotos da câmera 1. O critério da `Luminancia125` continua sendo a
`posicao1`. A lente PT da 2ª câmera (`canteiro2`, acesso de veículos) não
entra no timelapse. Em produção desde 28/11/2026 ~20:30 BRT (backup:
`~/canteiro-timelapse/timelapse-capture.bak-20261128`); o primeiro quadro em
`lentefixa2/Luminancia125/` (`2026-11-28_1812.jpg`) foi tirado da gravação
do Frigate daquele dia, não deste script.

O script **não envia nenhum comando PTZ**. O auto-tracking continua sendo do
firmware: a lente PT segue uma pessoa/veículo e volta à posição de repouso
~1 min depois de perder o alvo. `canteiro-ptz` segue na imagem do container
só como ferramenta manual ([`../ptz/README.md`](../ptz/README.md)). O mesmo
mosaico é o que todos os consumidores mostram: as grades antes × depois do
bnu (`canteiro-sunset-compare`), a página `/live` e a TV (`canteiro-mosaico`
no LXC do Frigate de bnu).

Em produção no ara-raspberrypi2 desde 14/11/2026 ~09:45 BRT (backup do
script anterior: `~/canteiro-timelapse/timelapse-capture.bak-20261114`).

## Layout no Drive (e no outbox local, 1:1)

Estrutura **posição/janela/data.jpg** (decisão Eduardo 27/08/2026):

```
CeuAzul/Timelapse/
├── lentefixa/<janela>/       YYYY-MM-DD_HHMM.jpg — lente fixa, metade
│                             ESQUERDA do mosaico
├── posicao1/<janela>/        lente PT em repouso, metade DIREITA (a pasta
│                             mantém o nome: até 13/11/2026 guardava a lente
│                             PT no enquadramento antigo da guarda)
├── lentefixa2/<janela>/      lente fixa da 2ª câmera (a obra), mesmas
│                             janelas e mesmo carimbo — desde 28/11/2026
├── <pos>/Luminancia125/      cópia da janela do pôr do sol com a luz certa
│                             (ver abaixo) — lentefixa, posicao1 e lentefixa2
├── trabalho-fixa/YYYY-MM/    lente fixa (rua/entrada), mesmos instantes de trabalho/ — desde 14/11/2026
├── trabalho-fixa2/YYYY-MM/   lente fixa da 2ª câmera (a obra), mesmos instantes — desde 28/11/2026
├── trabalho/YYYY-MM/         lente PT, 07:00–18:00 a cada 15 min —
│                             presença (25 min até 26/08/2026)
└── posicao2/ posicao3/ ref/  SÓ HISTÓRICO (27/08–13/11/2026), ver o fim
                              desta página

<janela> = nascer-do-sol | nascer-do-sol-mais-10min | nascer-do-sol-mais-20min
         | por-do-sol-menos-20min | por-do-sol-menos-10min | por-do-sol
         | por-do-sol-mais-10min | por-do-sol-mais-20min
```

Em cada janela as três lentes são fotografadas em seguida, com o mesmo
carimbo no nome do arquivo; a falha do grab de qualquer uma delas é falha
da execução (alerta). Nascer e pôr do sol são calculados por dia (NOAA,
embutido no script) para as coordenadas do aeródromo Céu Azul — 26°33'41"S
48°41'46"W, UTC−3 fixo. `trabalho/` contém imagens de trabalhadores: manter
a pasta **não compartilhada** no Drive (uso interno de gestão da obra).

Os grabs são só de keyframe (`-skip_frame nokey`): HEVC no meio do GOP sai
cinza.

## Luminancia125 — a janela do pôr do sol com a luz certa (desde 11/09/2026)

A luz em `por-do-sol` (T) depende do clima: 08/09 encoberto deu luminância
média 125, 09/09 céu limpo deu 100 na mesma hora (a lente fixa e as fotos de
trabalho do dia inteiro provaram que era o céu, não a câmera). As grades
Dia/Semana/Mês de Trabalho tremiam de brilho entre dias. Pedido Eduardo
09–11/09/2026: fixar a **luz** em vez da hora.

- No fim de `sunset`, `luminancia` mede a luminância média Rec.601 (quadro
  inteiro menos 100 px de borda) da **posicao1** de cada janela candidata
  do pôr do sol — **T−20, T−10 e T** — e escolhe a de L mais perto de
  **125**; copia a foto dessa janela das
  três lentes (`lentefixa` + `posicao1` + `lentefixa2`) para `<pos>/Luminancia125/`, mesmo
  nome de arquivo, ainda no outbox — o upload que roda logo depois da sequência leva junto. As
  janelas originais ficam intactas. (Até 13/11/2026 copiava também
  posicao2/posicao3.)
- **Só até o pôr do sol** (pedido Eduardo 04/12/2026): T+10 e T+20 saíram
  das candidatas (`LUM_WINDOWS`). Continuam fotografadas e vão ao Drive nas
  pastas próprias; só não entram mais nas grades. Até ali, 27 dos 83 dias da
  `Luminancia125` (26/08–04/12) tinham caído em T+10 (21) ou T+20 (6). Em
  produção desde 04/12/2026 ~21:50 BRT (backup:
  `~/canteiro-timelapse/timelapse-capture.bak-20261204`).
- **Quadro inteiro** (decisão Eduardo 11/09/2026). Consequência conhecida:
  a média depende da própria obra (materiais claros/escuros em cena), então
  a janela escolhida caminha com o canteiro — no fim de agosto, com a cena
  mais clara, a regra escolheu T+10; em setembro T−20/T−10/T.
- Resultado nos 9 dias medidos (01–09/09, enquadramento antigo): L entre 123
  e 126 (em T fixo: 100 a 128). Dia muito fechado não chega a 125 — 11/09
  escolheu T−20 com L=114; não há fallback porque "mais perto" sempre
  escolhe algo. Com o enquadramento novo da posicao1 (14/11/2026) esses
  números ainda não foram remedidos.
- Retroativo: `timelapse-capture luminancia --backfill AAAA-MM-DD AAAA-MM-DD`
  (roda no container; baixa as posicao1 para medir e copia server-side no
  Drive; idempotente — pula dias já presentes em `posicao1/Luminancia125`).
  Com `--refazer` reavalia também esses dias e, quando a escolha muda (dia
  que tinha caído em T+10/T+20), apaga a foto antiga do dia em
  `<pos>/Luminancia125/` e copia a nova; o original segue na pasta da janela.
- Consumidor: `canteiro-sunset-compare` (bnu) lê `<pos>/Luminancia125/` e,
  se um dia não tiver a pasta, cai para T, T−10, T−20 (nunca depois do pôr
  do sol, desde 04/12/2026) avisando no SmokeTests.
- Manual: `docker exec canteiro-timelapse timelapse-capture luminancia
  [--day YYYY-MM-DD] [--root DIR]`.

## Agendas (container `canteiro-timelapse` desde 2026-08-29)

Roda no container `canteiro-timelapse`
([`../docker/canteiro-timelapse/`](../docker/canteiro-timelapse/), supercronic
com `TZ=America/Sao_Paulo`; até 2026-08-29 eram 4 systemd timers):

| Entrada do crontab | Agenda | Faz |
|---|---|---|
| `timelapse-capture sunrise` | 05:00 (cobre o nascer mais cedo do ano, ~05:15 dez) | dorme até cada janela; lentefixa + posicao1 + lentefixa2 ×3 |
| `timelapse-capture trabalho` | 07:00–18:00, a cada 15 min (45×/dia) | 1 frame de cada lente → `outbox/trabalho-fixa/` (fixa), `outbox/trabalho/` (PT) e `outbox/trabalho-fixa2/` (fixa da 2ª câmera) |
| `timelapse-capture sunset; rclone move …` | 16:40 (cobre o T−20 mais cedo do ano, 17:09 jun) | dorme até cada janela; lentefixa + posicao1 + lentefixa2 ×5; termina com `luminancia` e sobe o outbox na hora |
| `rclone move … --include "/trabalho*/**"` | 07:00–18:45, a cada 15 min | sobe só os quadros de trabalho (o pôr do sol fica no outbox até a `luminancia`) |
| `rclone move …` | 20:00 diário **+ na partida do container** | `rclone move outbox → ceuazul:Timelapse` (rede de segurança: nascer do sol, falha de rede) |

Até 03/12/2026 tudo subia num envio só às 20:00. Com a 3ª lente (28/11) ele passou a levar 28–44 min e os quadros chegavam
ao Drive depois da montagem do Dia de Trabalho (20:10, bnu) e do pacote do diário (20:15) — diários de 02 e 03/12 sem
quadros da PT e da fixa e sem montagem. O crontab é montado pelo compose: mudar a agenda não pede build.

O upload na partida do container (entrypoint) substitui o `Persistent=true`
do timer antigo: queda de energia no barracão → o Pi volta → o Docker sobe o
container → o outbox drena na hora, sem esperar as 20:00. `rclone move` é
idempotente, então a repetição é inócua.

Fluxo local: cada frame vai a `/var/lib/timelapse/outbox/` (bind mount) e o
`rclone move` **apaga do Pi assim que a transferência é confirmada** —
nenhuma cópia local é mantida (decisão Eduardo 26/08/2026; o Drive é o único
arquivo). Starlink fora do ar → outbox acumula e o próximo upload drena.

| Arquivo | Cópia viva |
|---|---|
| [`timelapse-capture.py`](timelapse-capture.py) | `~/canteiro-timelapse/timelapse-capture` (COPY no build, vira `/usr/local/bin/timelapse-capture` na imagem). Atualizar = copiar **com LF** (`git cat-file -p HEAD:<path> \| ssh … 'cat > ~/canteiro-timelapse/timelapse-capture'` — a árvore Windows é CRLF e o shebang morre com `env: 'python3\r'`, lição 10/09/2026; na dúvida `sed -i 's/\r$//'` no Pi) → `cd ~/canteiro-timelapse && docker compose build && docker compose up -d`, **fora das 05:00–07:00 e 16:40–18:30** (o `up -d` reinicia o container no meio da sequência solar — o entrypoint retoma, mas é melhor evitar) e longe dos `:00/:15/:30/:45` |
| [`../ptz/canteiro-ptz.py`](../ptz/canteiro-ptz.py) | idem (`/usr/local/bin/canteiro-ptz` na imagem — só uso manual; nada automático o chama); credenciais em `~/canteiro-timelapse/env/canteiro-ptz.env`, montado ro em `/etc/canteiro-ptz.env` |
| remote rclone `ceuazul` | `~eduardocenci/.config/rclone/rclone.conf` (600, montado rw no container — uid 1000 preserva o dono no refresh do token) — OAuth Google de eduardocenci@gmail.com, `root_folder_id` apontando para a pasta **CeuAzul**; backup do conf em `gitignore/ara-rclone.conf` no repo raiz |

numpy + Pillow continuam na imagem: a `luminancia` precisa deles.

Consumidor downstream: o container diário das 20:10 no bnu-raspberrypi
([`../../bnu-raspberrypi/canteiro-sunset-compare/`](../../bnu-raspberrypi/canteiro-sunset-compare/))
monta as grades 2×3 do pôr do sol (linha 1 = baseline, linha 2 = hoje;
colunas `lentefixa | posicao1 | lentefixa2`, a terceira opcional; Dia seg–sex, Semana às sextas, Mês no
dia 25) no WhatsApp e arquiva em `DiaDeTrabalho/`, `SemanaDeTrabalho/` e
`MesDeTrabalho/` no topo do Timelapse — mudanças na estrutura do Drive
precisam acompanhar lá (e no `canteiro-diario`, que usa
`lentefixa/por-do-sol` + `posicao1/por-do-sol` como fallback da montagem).

Relógio de boot sem RTC (lição 03/09/2026, vista primeiro no bnu): o Pi
nasce com o relógio atrasado e o NTP corrige minutos depois; o supercronic
dorme por duração fixa e todos os horários (05:00, 16:40, 20:00, trabalho)
ficam deslocados pelo salto. Proteção no host:
[`../docker/canteiro-timelapse/canteiro-timelapse-clock-resync.service`](../docker/canteiro-timelapse/canteiro-timelapse-clock-resync.service)
espera `time-sync.target` real (`systemd-time-wait-sync` habilitado) e
reinicia o container, que recalcula a agenda.

## Retomada da sequência após reinício do container (desde 29/10/2026)

Lição de 27/10/2026: o barracão ficou sem energia ~18:27 (Pi, antena e
roteador Starlink reiniciaram juntos — `uptimeS` do dish e do roteador
iguais ao do Pi), a sequência do pôr do sol morreu depois da primeira janela
(T−20) e **nada a retomou**: sem as outras janelas não houve `luminancia`
→ sem `Luminancia125` de 27/10 → a grade Dia de Trabalho não saiu em 27/10
(fotos de hoje faltando) **nem em 28/10** (27/10 é a linha de base). Nova
queda em 28/10 ~07:21, mesma assinatura. O journal do ara é volátil (só o
boot atual) — a causa se lê no uptime dos equipamentos do barracão, não no
Pi.

Correção no [`entrypoint.sh`](../docker/canteiro-timelapse/entrypoint.sh):
na partida, `timelapse-capture inprogress` diz se uma sequência estaria
rodando agora (do minuto do cron — 05:00 / 16:40 — até a última janela +
folga). Se sim, o upload-on-start **deixa os quadros solares de hoje no
outbox** (`--exclude /posicao*/*/<hoje>_*.jpg`, idem `lentefixa*`) e relança
`timelapse-capture <seq> --resume` em segundo plano (`( … & )`, duplo fork
para o tini colher o processo). A retomada pula as janelas cuja `posicao1`
de hoje já está no outbox ("já capturada antes do reinício"), registra como
falha (alerta) as que a queda realmente perdeu (>5 min de atraso) e termina
com a `luminancia` vendo o dia inteiro. Um `flock` em
`/var/lib/timelapse/state/<seq>.lock` impede o cron e uma retomada de
rodarem juntos (o lock morre com o processo — nada fica preso após
restart). O reinício do `clock-resync` após o NTP passa pelo mesmo caminho:
a primeira partida (relógio atrasado) é morta pelo restart e a segunda
retoma com o relógio certo. Teste rápido: `docker exec canteiro-timelapse
timelapse-capture inprogress` (vazio fora dos spans).

## Operação

```bash
ssh eduardocenci@ara-raspberrypi2 "docker logs canteiro-timelapse --tail 30"
ssh eduardocenci@ara-raspberrypi2 "docker logs canteiro-relay --tail 200"      # lado da câmera; SÓ --tail pequeno (log corrompido, ver REMOTE_ACCESS.md)
ssh eduardocenci@ara-raspberrypi2 "ls -R /var/lib/timelapse/outbox | head"
ssh eduardocenci@ara-raspberrypi2 "docker restart canteiro-timelapse"   # drenar agora (upload na partida)
```

Subcomandos: `trabalho`, `sunrise [--resume]`, `sunset [--resume]`,
`luminancia [--day|--root|--backfill]`, `inprogress`, `alerttest`.
(`reanchor`, `pos2test` e `pos3test` foram removidos em 14/11/2026.)

O subcomando `trabalho` recusa rodar fora de 07:00–18:00 (guarda no
script); para exercitar a captura fora do expediente use um grab ffmpeg
direto do relay (`docker exec canteiro-timelapse canteiro-ptz snap` faz
isso para a lente PT, sem mover nada).

**Tentativas por foto** (`GRAB_TRIES`/`GRAB_RETRY_S`/`GRAB_BUDGET_S` no
script, desde 10/09/2026): 6 tentativas com 10 s de pausa (≈ 60–90 s de
cobertura), teto de 4 min de parede por foto. Motivo: a câmera some da LAN
por ~40 s várias vezes ao dia — o relay loga `dial tcp 192.168.1.56:554:
connect: no route to host` (3 quedas em 10/09; 5–8 reconexões/dia da lente
principal desde 31/08) — e o `trabalho` das 15:15 de 10/09 morreu com as
antigas 3 × 5 s, a câmera voltando 12 s depois. Assinatura no log de uma
queda dessas: 1ª tentativa termina com `Non full-range YUV is
non-standard` / `Could not open encoder before EOF` (o RTSP abriu mas o
stream acabou antes do keyframe — ffmpeg 7.1 tenta abrir o MJPEG no EOF
sem frame e recusa; não é bug de cor), as seguintes com `DESCRIBE failed:
404` (relay sem fonte). O teto mantém o pior caso (relay travado, ffmpeg
estourando 75 s) limitado, para não empurrar as janelas solares.

## Alertas de falha → WhatsApp Casa SmokeTests (desde 04/09/2026)

Pedido Eduardo 04/09/2026: **qualquer execução do script que termine com
rc ≠ 0 vira uma mensagem no grupo Casa SmokeTests** — nada falha em silêncio.

- `fail(msg)` registra cada razão (stderr + lista `FAILURES`): janela
  perdida (>5 min de atraso), grab falhou (`lentefixa`, `posicao1`, `lentefixa2` ou
  `trabalho*`), cópia da `luminancia` falhou, exceção não tratada.
  `_run_with_alert()` embrulha o `main()`: com rc ≠ 0 manda `⚠️ *timelapse
  ARA* — <cmd> terminou com rc=N` + até 8 razões (best-effort: falha no
  envio só loga, nunca derruba a execução).
- Transporte: o WAHA vive no LXC 101 de bnu (LAN-only); o ara chega nele
  pela tailnet através do relay socat `bnu-proxmox:3001 → 10.1.1.126:3000`
  (registrado no `globalnet/architecture.yaml`, nó `bnu_prx`). Testado do
  próprio ara em 04/09/2026: HTTP 200 em 0,25 s, sessão `WORKING`.
- Config no env do container, **fora do git**:
  `ara-raspberrypi2:~/canteiro-timelapse/env/alerts.env` (chmod 600) —
  `ALERT_WAHA_URL=http://bnu-proxmox:3001`, `ALERT_WAHA_KEY` (cópia viva de
  `BNU_WAHA_API_KEY` do `.env` raiz), `ALERT_WAHA_SESSION=default`,
  `ALERT_CHAT_JID=120363410899542847@g.us` (Casa SmokeTests). Sem as
  variáveis o script só loga "alerta nao configurado".
- Teste do caminho completo: `docker exec canteiro-timelapse
  timelapse-capture alerttest` → posta a mensagem de teste e sai com rc=1
  (validado 04/09/2026, HTTP 201).

## Histórico (27/08–13/11/2026): excursões PTZ, re-âncora e homing

Até 13/11/2026 cada janela solar levava a lente PT da "guarda" (`posicao1/`)
a dois enquadramentos por dead-reckoning — `posicao2/` (direita) e
`posicao3/` (esquerda) — e de volta, com uma **re-âncora visual** da guarda
antes de cada janela e após cada volta: correlação de fase contra uma
biblioteca de referências do pilar do galpão (`/var/lib/timelapse/ref/`,
backup `ceuazul:Timelapse/ref/`), homing por fim de curso fora do expediente
e uma varredura manual de recuperação. Tudo isso saiu do script em
14/11/2026 (907 → 512 linhas); os subcomandos `reanchor`, `pos2test` e
`pos3test` não existem mais, e `posicao2/`, `posicao3/` e `ref/` no Drive
são só histórico. O PR MiniStackableRack#66 (recalibração do homing, em
produção desde 10/11/2026) ficou superado por esta mudança.

O que aquele período ensinou sobre a câmera, caso alguém volte a movê-la
(detalhes no `git log` deste arquivo e do script):

- Sem preset ONVIF nem leitura de posição neste firmware
  ([`../ptz/README.md`](../ptz/README.md)); a "guarda" do firmware é "volte
  para onde estava quando o tracking começou", e essa baseline anda quando
  trackings se encadeiam. O retorno automático não dispara após movimento
  manual.
- O motor tem um quantum mínimo por comando (~280 px de pan, ~180 px de
  tilt, medidos em 01/09/2026) e folga intermitente na inversão de sentido —
  dead-reckoning não se corrige sozinho.
- As referências visuais envelhecem com a obra (renovadas em 29/10/2026) e
  a câmera mudou de lugar no suporte em 10/11/2026.
- A câmera fechava o RTSP a cada excursão PTZ — a origem do
  `alwaysAvailable` no `canteiro-hls` de bnu.
