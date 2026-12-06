# canteiro-olho — o que as câmeras do canteiro viram, em texto (Mirage, sombra)

Container `canteiro-olho` no **Docker LXC 101 do bnu** (`bnu-proxmox-docker`,
`/opt/canteiro-olho/`, porta **8797**). Roda o modelo de visão **Mirage** da
Cactus (51 M de parâmetros, 22 MB, só CPU, Apache 2.0) sobre os quadros das
quatro lentes do canteiro ARA e guarda cada leitura — objetos com caixa,
texto lido na imagem, cena — num SQLite com busca por texto.

> **DESATIVADO em 06/12/2026 (decisão Eduardo: desempenho baixo — ~4,5 s por leitura, tipo de caminhão 2 de 44).** O container foi parado e removido (`docker compose down`) no mesmo dia em que subiu; nada roda. O código fica aqui como registro do teste; os dados do teste, os scripts da fase 0 (`/opt/canteiro-olho/`, `/opt/mirage-fase0/`) e a imagem Docker foram apagados do LXC em 06/12/2026 (OK Eduardo) — as tabelas abaixo são o que restou dos resultados. O texto abaixo descreve o serviço como rodou.

**Painel: <http://bnu-proxmox-docker:8797/>** (só tailnet/LAN) — as quatro
lentes ao vivo com o que o modelo leu, e a busca em tudo o que foi guardado
("caminhão", "pessoa", "carrinho", o texto de uma placa…).

**Sombra desde 06/12/2026 (pedido Eduardo).** Só lê o Frigate e só escreve no
próprio volume. Nada daqui vai ao grupo da obra, ao WhatsApp, aos registros,
ao cockpit ou a outro serviço, e nenhum serviço lê daqui. **Evidência, nunca
estado.** Mostra imagens de pessoas — não expor fora da tailnet.

## O que faz

| | |
|---|---|
| Ronda | a cada `RONDA_S` (60 s) por lente, `GET /api/<lente>/latest.jpg?h=480` do Frigate — o **substream 640×480** que o Frigate já decodifica; nenhum stream novo sai da câmera. Imagem igual à última lida (diferença média < `DIFF_MIN`) não é relida, só conferida; parada há mais de `PARADO_MAX_S` (10 min) é relida mesmo assim |
| Veículo | para cada evento `car` do Frigate nas quatro lentes: `snapshot-clean.webp` do evento + o **recorte** da caixa do Frigate ampliado para 512 px, lido de novo (objetos + texto = tentativa de letreiro) |
| Retomada | ao iniciar, relê os eventos `car` das últimas `EVENTOS_ATRAS_H` (96 h) que ainda não estão no registro, atrás das rondas |
| Lentes | `canteiro_fixa` (1 · rua), `canteiro` (2 · PT), `canteiro2_fixa` (3 · obra), `canteiro2_pt` (4 · acesso) |
| Guarda | `/opt/canteiro-olho/data/olho.db` (tabela `obs` + índice `busca` FTS5) e `data/img/<dia>/<id>.jpg` (`<id>r.jpg` = recorte); apaga com `RETENCAO_DIAS` (7) |
| Limpeza | o logotipo e o relógio que a câmera queima no quadro saem dos objetos e do texto lido |
| Carga | uma leitura ocupa um núcleo por ~4,5 s; o container está limitado a 1 núcleo e 1 GB (o WAHA mora no mesmo LXC de 2 núcleos) |

## Rotas

- `/` painel · `/health` (`ok`, lentes sem leitura, fila)
- `/api/agora` — por lente: a última leitura, há quanto tempo, erro do Frigate
- `/api/busca?q=&camera=&tipo=ronda|evento&de=<epoch>&ate=<epoch>&texto=1&limit=&offset=`
  — o modelo nomeia em inglês; as palavras comuns em português são traduzidas
  na consulta (`PT_EN` em `olho.py`: caminhão → truck, pessoa → person/man/woman…)
- `/api/resumo?horas=24` — nomes mais vistos · `/img/<id>.jpg` · `/vivo/<lente>.jpg`

Conferir: `python scripts/devtool.py run bnu-proxmox-docker "curl -s 127.0.0.1:8797/health"`.

## Fase 0 — o que o Mirage acerta e o que não (06/12/2026)

Medido neste LXC sobre 259 eventos do Frigate de 27/11 a 06/12/2026 (179
`car`, 80 `person`, snapshots do substream), com os veredictos do
`canteiro-alertas` (Decisions API) como referência em 120 deles.

| Pergunta | Resultado | Serve? |
|---|---|---|
| Tempo por leitura | **~4,5 s** num núcleo do Ryzen 7 6800H (os 107 ms publicados são de CPU de celular; mais threads não mudam nada) | 1 quadro por minuto por lente, sim; laço de 2 s, não |
| Há veículo no quadro? (objeto com nome de veículo) | achou em **177 de 179** eventos `car` (lente 1: 90/90, lente 2: 30/30, lente 4: 57/59); nas lentes 3 e 4 sem veículo, 1 falso em 50 | sim |
| Caixa do veículo × caixa do Frigate | IoU mediana 0,75; ≥ 0,5 em 131 de 171 | sim |
| Pessoa no quadro | achou em 63 de 80 eventos `person` | razoável |
| Caminhão × carro (pelo nome, no recorte) | 35 de 49 caminhões; 6 de 71 carros chamados de caminhão | fraco |
| Tipo do caminhão (formulário com os 7 tipos) | **2 de 44** | não |
| Formulário "há veículo?" | nunca respondeu "nenhum" | não |
| Veículo cortado pela borda | concordou com o Frigate em 131 de 149; pegou 13 dos 24 cortados | não acrescenta à caixa do Frigate |
| Letreiro no recorte do substream | quase só ruído; fragmentos reais raros ("RBETON", "(47)3333…") | não em 640×480 |

Conclusão: o Mirage serve como **registro barato e pesquisável** do que está
na imagem (há veículo, há gente, onde, que objetos). **Não** substitui a
Decisions API no tipo do caminhão nem lê letreiro no substream — para
letreiro, o próximo teste é o recorte tirado da gravação 2304×1296
(`/api/<lente>/recordings/<t>/snapshot.jpg`). Scripts e resultados da fase 0:
`/opt/mirage-fase0/` no LXC (`fase0.py`, `analisa.py`, `fase0-*.jsonl`).

### Letreiro no recorte da gravação 2304×1296 (06/12/2026)

Teste em 30 eventos `car` dos últimos 5 dias (`/opt/mirage-fase0/letreiro.py`):
quadro da gravação (`/api/<lente>/recordings/<t>/snapshot.jpg`) → o Mirage acha
o veículo no quadro reduzido → recorte na resolução cheia → leitura de texto.
Os recortes foram conferidos a olho, um a um.

| | |
|---|---|
| Recortes com nome de empresa legível a olho | 5 (Poter Caçambas ×3, Superbeton ×2) |
| Nome lido certo | 3 ("POTER" + "CACAMBAS", "SUPERBETON" ×2 — numa também "VAS2" da frota VA-52) |
| Nome lido quase certo | 2 ("OTER" / "HOTER" + "CACAMBAS"; "PDTER") — uma comparação aproximada com a lista de fornecedores resolve |
| Telefone do letreiro | sempre com dígitos errados — não usar |
| Placa | nenhuma (ilegível também a olho nessa distância) |
| Texto inventado em recorte sem letreiro | 3 fragmentos curtos em ~22 recortes ("she", "AIE", "OrsS"); nenhum nome de empresa falso |
| Eventos sem gravação em resolução cheia | 13 de 43 tentados |
| Tempo | ~10 s por veículo com uma leitura do recorte; cortar o recorte em pedaços de 512 px triplica o tempo e não leu mais |

Conclusão: na resolução cheia o nome da empresa no letreiro **sai** (o
substream não dava nada). Para usar: trocar o recorte do evento para o quadro
da gravação quando ele existir e comparar o texto lido, de forma aproximada,
com os nomes dos fornecedores. Ainda não está no serviço — o `canteiro-olho`
segue lendo o recorte do substream.

## Deploy

```bash
# do clone do repo, pasta deste README
tar czf /tmp/olho.tgz Dockerfile docker-compose.yml olho.py painel.html
python scripts/devtool.py push bnu-proxmox-docker /tmp/olho.tgz /tmp/olho.tgz
python scripts/devtool.py run bnu-proxmox-docker \
  "cd /opt/canteiro-olho && tar xzf /tmp/olho.tgz && docker compose up -d --build"
```

A imagem baixa o motor e os pesos do Mirage na construção (`pip install
cactus-compute==4.3.1` + Hugging Face); em uso roda com `HF_HUB_OFFLINE=1` e
`CACTUS_TELEMETRY=0` — não fala com a internet. Parar: `docker compose down`
(os dados ficam em `data/`).

## Produtor

Frigate do bnu (LXC 105, `http://10.1.1.160:5000/api`, sem autenticação na
LAN) — `../../../frigate/bnu-frigate/README.md` nomeia este serviço como
consumidor. Runbook: globalnet `docs/runbooks/canteiro-olho.md`.
