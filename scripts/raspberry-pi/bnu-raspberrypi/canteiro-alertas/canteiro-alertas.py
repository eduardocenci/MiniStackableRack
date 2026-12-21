#!/usr/bin/env python3
"""canteiro-alertas — alertas de caminhão da câmera do canteiro no WhatsApp.

home-ara decisão 0010, fase 2 (decisão Eduardo 09/10/2026: "Implement for 'Casa Céu Azul'";
desde 13/10/2026 os caminhões vão ao grupo da obra "Cenci Céu Azul Casa-Hangar").

Loop a cada POLL_S segundos:
  Frigate (bnu LXC 105) /api/events das lentes FRIGATE_CAMERAS — a PT `canteiro` e, desde
  04/11/2026, a lente FIXA `canteiro_fixa` (adendo 0010 de 04/11: apontada para a passagem
  por onde os veículos chegam e muitas vezes só passam pela PT) —, rótulos de veículo →
  evento com ≥ o gatilho da sua lente (PT 10 s, fixa 1 s) → até 3 QUADROS DA GRAVAÇÃO
  (2304×1296 nas duas lentes; QUADRO_CRITERIO=perto: ponto mais perto da trilha do evento,
  +3 s — +1 s num evento curto —, meio; QUADRO_CRITERIO=enquadramento, adendo 0010 de
  20/11/2026: os pontos da trilha em que o veículo cabe INTEIRO no quadro — canteiro.quadros
  —, e a foto do alerta é o quadro de maior nota de enquadramento, com espera de até
  FOTO_ESPERA_S por um quadro bom; snapshot 640×480 só quando não há gravação) →
  OpenAI Decisions API (perguntas V3 do home-ara — V4 = V3 + `inteiro`, só medido —,
  `detail=auto`; para antes num quadro confiante ou num carro) →
  canteiro.alertas.Motor (episódios — UM por caminhão mesmo visto pelas duas lentes, regra
  2c: IoU só na mesma lente, galeria entre lentes —, horário silencioso, tetos, estado) →
  WAHA sendImage.

Galeria dos caminhões do dia (decisão 0010, adendo 29/10/2026 — o mesmo caminhão de
carroceria foi alertado às 08:43 e às 09:29): o snapshot de cada caminhão que abre
episódio fica em STATE_DIR/caminhoes/<evento>.jpg; antes de alertar um caminhão
novo num dia que já teve alerta, UMA pergunta à Decisions API compara o snapshot
novo com as referências do dia (payload_galeria) — P(id) ≥ P_MESMO_CAMINHAO (0,8)
= o mesmo caminhão, entra no episódio dele sem alerta; qualquer outra resposta,
dúvida ou falha = alerta normal. Fica em `galeria` na linha do alertas.jsonl. Desde
09/11/2026 (adendo 0010) também vale a MASSA: P(nenhum) ≤ 1 − P_MESMO_CAMINHAO = é um dos
caminhões do dia (o mais provável) — às 13:05 de 09/11 a resposta foi 0,37 + 0,37 + 0,22 em
três referências que eram o MESMO caminhão e "nenhum" ≈ 0,04.

Chegada e saída pela lente da ENTRADA (adendo 0010 de 09/11/2026 — a carroceria da Marcondes
saiu como 4 alertas; Eduardo quer "o 1º e o último (saída) no máximo"): para os eventos de
ENTRADA_LENTE o serviço lê a direção na trilha do evento (`data.path_data`,
canteiro.alertas.direcao_trilha — x caindo = chegando, ENTRADA_SENTIDO) e a passa ao motor
(regra 2d: chegada = alerta "· chegando"; saída = 2ª e última mensagem "· saindo (chegou às
HH:MM)"; parado/PT sem chegada nova pela entrada = o mesmo caminhão). Evento ainda aberto sem
direção clara espera até DIRECAO_ESPERA_S (30 s) antes de ser avaliado — a saída só se decide
com o evento encerrado. Tipo com < tipo_min (0,4) da massa de caminhão sai como "Caminhão no
canteiro" + "Tipo incerto: …" (regra 2f); a distribuição inteira de cada quadro fica em
`quadros[].probs` no alertas.jsonl.

Saída OBSERVADA (regra 2g, adendo 0010 de 22/11/2026 — o munck de 20/11 12:56 só manobrou diante
da lente fixa e o grupo recebeu "saindo"; Eduardo: a saída pode ir com atraso, mas só quando a
câmera VIU o caminhão sair): toda trilha "saindo" passa por canteiro.alertas.saida_observada —
≥ SAIDA_MIN_PTS pontos, passos para fora, fim na faixa da rua (y ≤ SAIDA_Y_RUA) e nenhum outro
evento de veículo ABERTO e parado no mesmo lugar (Frigate `in_progress=1` da lente da entrada).
O motivo da recusa vai SEMPRE a `saida_veto` no alertas.jsonl; só com SAIDA_REGRA=v1 a recusa
vale (a direção vira "parado": o caminhão segue no canteiro, sem mensagem). SAIDA_REGRA=atual
(padrão) = como desde 09/11, só registra o que a v1 recusaria.

Saída CONFIRMADA com atraso (regra 2h, fase 2 de 22/11/2026 — SAIDA_ESPERA_S > 0; 0 = a saída vai
na hora): a trilha "saindo" aceita vira uma candidata pendente no motor; qualquer avistamento do
mesmo caminhão na janela a cancela. Vencida a janela, o serviço olha o QUADRO ATUAL das duas lentes
(gravação de 10 s atrás; sem gravação, `latest.jpg`) com as mesmas perguntas: P(caminhão) ≥ soft_p
em qualquer lente = ainda está lá, cancela; nenhuma = a mensagem "· saindo" sai, com a hora
observada da saída e "saída confirmada às HH:MM". Trava de infraestrutura: com candidata pendente,
SAIDA_CEGO_RODADAS rodadas seguidas sem imagem (Frigate fora, lente com camera_fps 0, rodada
falhando) marcam a janela como CEGA — a saída fica "não observada", sem mensagem (precedente: a
câmera caiu às 13:05 de 20/11). Tudo em alertas.jsonl: linhas `saida_pendente` · `saida_confirmada`
· `saida_cancelada` · `saida_nao_observada` (com `motivo` e os `quadros` da conferência).

A lógica é o pacote `canteiro/` do home-ara (submódulo homes/ara), copiado para a
imagem canteiro-jobs — este arquivo só faz a E/S.

MODE (env):
  log     decide e grava em alertas.jsonl, NÃO envia nada (padrão — primeiro deploy)
  shadow  envia ao TEST_JID (Casa SmokeTests) com a marca "SOMBRA"
  live    envia ao GROUP_JID (grupo da obra "Cenci Céu Azul Casa-Hangar", decisão
          Eduardo 13/10/2026) — exceto o aviso de veículo desconhecido, que vai ao
          INTERNO_JID ("Casa Céu Azul"): o cadastro de veículos é interno
O aviso de pausa por teto vai sempre ao TEST_JID. Os destinos vêm só do env —
nunca de conteúdo. Falha da OpenAI = sem alerta (só log), nunca o Frigate cru.

Cadastro de veículos (home-ara decisão 0011, desde 09/10/2026) — SÓ na lente
VEICULOS_LENTE, que é a FIXA da iM9 (`canteiro_fixa`, a da entrada) desde
26/11/2026 (regra Eduardo: "exclusivamente na lente fixa"; até então era a PT,
onde quem estaciona fora do quadro nunca era visto). Nela todo carro/van (não
caminhão) que a trilha mostra CHEGANDO ou SAINDO é uma observação — o carro cruza
o quadro em 5–16 s e pode estacionar fora da imagem, não há "parado ≥ 20 s" a
esperar; sem direção clara (parado, passando) basta o evento durar
VEICULOS_MIN_DUR_S (5 s) — menos que isso é quem passou na rua. Cada observação é descrita (tipo, cor, marca) a partir do recorte em alta
da GRAVAÇÃO (2304×1296) no instante em que o veículo aparece inteiro (trilha do
Frigate) e casada com STATE_DIR/veiculos/veiculos.json pela pergunta "é o mesmo
veículo?" com o recorte de referência (refs/). O cadastro da lente fixa é um
domínio próprio ("fixa"): não se compara com os V-NNN aprendidos na lente PT.
Log em veiculos.jsonl (`lente`, `dom`, `direcao`). Só
descritores e referências — a identidade (de quem é) fica no home-ara
(docs/diario/veiculos.yaml, interno). DESCONHECIDOS=1 (desligado até o OK do
Eduardo, ~23/10/2026) avisa veículo nunca visto.

Caminhões no cadastro (home-ara decisão 0011, adendo 10/12/2026; CAMINHOES_CADASTRO=0 desliga): depois do
alerta, o caminhão da lente da entrada é comparado com TODOS os caminhões já cadastrados (domínio
"caminhao" do veiculos.json, fotos em refs/) numa pergunta só; P ≥ P_CAMINHAO (0,6) = reconhecido.
Uma linha por visita em veiculos.jsonl (`dom: caminhao`, `desfecho: caminhao | indeterminado`); a
saída fecha a visita da chegada (`tipo: fim`). Nunca muda o texto do alerta, nunca cria V-NNN.

Uso:
  canteiro-alertas.py                 loop
  canteiro-alertas.py --once          uma rodada e sai
  canteiro-alertas.py --selftest      1 chamada mínima à Decisions API (chave + IP) e sai
  canteiro-alertas.py --test-alert JID  envia um alerta de exemplo com o snapshot do
                                        último evento de veículo ao JID dado (use o SmokeTests)
"""
import base64
import datetime as dt
import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))   # /app/canteiro (cópia do home-ara)

from canteiro import caminhoes as CAM  # noqa: E402
from canteiro import quadros as Q  # noqa: E402
from canteiro.alertas import (NOMES, Classif, Config, Motor, direcao_trilha, hhmm,  # noqa: E402
                              saida_observada)
from canteiro.decisions import (MAX_SIDE, BudgetExceeded, Client, build_payload,  # noqa: E402
                                data_url, estimate_image_tokens, estimate_text_tokens,
                                prepare_image, usd)
from canteiro.questions import CAMINHOES, contexto, question_set  # noqa: E402
from canteiro.veiculos import (CONTEXTO_GALERIA_CAMINHOES, DOM_CAMINHAO, DOM_CERCA, DOM_FIXA, HR_MIN_DUR, Desc,  # noqa: E402
                               Registro, Visita, VisitasAbertas, apelido_auto, casar_galeria, media_ordens, dominio, na_cerca,
                               promover, confundidos, separar, sem_veiculo, identidade_vaga, refs_ponto_de_vista, registrar_vista,
                               CONTEXTO_RIGOR, INSTRUCAO_RIGOR, P_RIGOR,
                               claramente_outro, fio_do_lugar, VAGA_MAX_S,
                               semear_vistas,
                               payload_descricao, payload_galeria, recorte_alta, recorte_instante,
                               registro_from_json, registro_to_json, atraso_gravacao, recorte_bom)
from canteiro import relogio  # noqa: E402

TZ = ZoneInfo("America/Sao_Paulo")
E = os.environ.get
MODE = E("MODE", "log")
WAHA_URL = E("WAHA_URL", "http://10.1.1.126:3000")
WAHA_KEY = E("WAHA_KEY", "")
WAHA_SESSION = E("WAHA_SESSION", "default")
GROUP_JID = E("GROUP_JID", "")                 # grupo da obra (ARA_FIN_GROUP_JID) — caminhões, concretagem
INTERNO_JID = E("INTERNO_JID", "")             # "Casa Céu Azul" (ARA_ALERTAS_GROUP_JID) — veículo desconhecido
TEST_JID = E("TEST_JID", "")                   # Casa SmokeTests
OPENAI_API_KEY = E("OPENAI_API_KEY", "")       # a mesma chave do bnu HA (allowlist de IP do bnu)
FRIGATE_URL = E("FRIGATE_URL", "http://bnu-frigate:5000")
FRIGATE_CAMERA = E("FRIGATE_CAMERA", "canteiro")   # a lente PRINCIPAL (PT): padrão das chamadas, --test-alert
LABELS = E("LABELS", "car,bus,motorcycle")
STATE_DIR = Path(E("STATE_DIR", "/var/lib/canteiro-alertas"))
POLL_S = int(E("POLL_S", "15"))
STALE_S = int(E("STALE_S", "1800"))            # evento mais velho que isso na 1ª vez = só marca visto
JANELA_S = int(E("JANELA_S", "7200"))          # quanto do passado cada rodada consulta no Frigate
BUDGET_USD_DAY = float(E("BUDGET_USD_DAY", "0.30"))
VERSION = E("QUESTIONS", "v3")                     # v3 = betoneira/bomba/poliguindaste nos quadros da gravação (29/10/2026)
QUADROS = int(E("QUADROS", "3"))                   # quadros da gravação por evento (0 = só o snapshot, como até 29/10)
P_CONFIANTE = float(E("P_CONFIANTE", "0.8"))       # P(classe) a partir da qual não se pede outro quadro
P_CARRO = float(E("P_CARRO", "0.3"))               # P(caminhão) abaixo disso no 1º quadro = não é caminhão, para
ENVIO_MAX_PX = int(E("ENVIO_MAX_PX", "1600"))      # lado maior da imagem do alerta no WhatsApp
APRENDER = E("APRENDER_VEICULOS", "1") == "1"      # cadastro de carros/vans (decisão 0011)
DESCONHECIDOS = E("DESCONHECIDOS", "0") == "1"     # aviso de veículo nunca visto — desligado
P_CONHECIDO = float(E("P_CONHECIDO", "0.7"))       # galeria: P(id) para "conhecido" (0.8 até 03/12/2026 — Eduardo)
P_NOVO = float(E("P_NOVO", "0.8"))                 # galeria: P(nenhum) para "novo"; o resto = indeterminado
CROPS_DIAS = int(E("CROPS_DIAS", "60"))            # recortes de toda visita guardados por N dias
P_MESMO_CAMINHAO = float(E("P_MESMO_CAMINHAO", "0.8"))  # galeria do dia: P(id) para "o mesmo caminhão" (ou P(nenhum) ≤ 1 − isto)
ENTRADA_LENTE = E("ENTRADA_LENTE", "canteiro_fixa")  # lente da passagem: a trilha do evento dá chegada/saída (regra 2d)
# Cadastro de carros/vans: a ÚNICA lente que aprende (regra Eduardo 26/11/2026 — a fixa da iM9).
# Igual à ENTRADA_LENTE ⇒ aprende a cada chegada/saída lida na trilha; outra lente ⇒ só parado ≥ 20 s.
VEICULOS_LENTE = E("VEICULOS_LENTE", ENTRADA_LENTE)
VEIC_DOM = DOM_FIXA if VEICULOS_LENTE == ENTRADA_LENTE else None   # domínio das referências (None = pela data)
VEICULOS_MIN_DUR_S = int(E("VEICULOS_MIN_DUR_S", "5"))   # lente da entrada, sem direção clara: evento mínimo (era 20 s; < isto = passou na rua)
REVER_MAX = int(E("VEICULOS_REVER_MAX", "8"))        # rodadas à espera da gravação antes de desistir da observação
TRAVESSIA_GAP_S = int(E("TRAVESSIA_GAP_S", "30"))    # 2 eventos do Frigate na mesma direção a ≤ isto = a mesma travessia
# Parado na cerca (pedido Eduardo 01/12/2026): carro parado do outro lado da rua, junto à cerca, na
# lente da entrada — decidido pela CAIXA do evento (o quadro inteiro pode estar dominado por um
# caminhão em primeiro plano: o hatch da Naport saiu "betoneira 0,98"). Vira uma visita no domínio
# `cerca` (galeria só entre fotos de longe) e aparece no card VEÍCULOS NA OBRA.
CERCA_ON = E("CERCA", "1") == "1"
CERCA_Y_MAX = float(E("CERCA_Y_MAX", "0.30"))       # base da caixa acima disto (a faixa da cerca)
CERCA_AREA_MAX = float(E("CERCA_AREA_MAX", "0.02"))  # e área pequena (longe)
CERCA_MIN_S = int(E("CERCA_MIN_S", "180"))           # parado ao menos isto (quem só passa na rua não conta)
ENTRADA_SENTIDO = int(E("ENTRADA_SENTIDO", "-1"))    # sinal de dx de quem CHEGA (−1: x caindo = entrando, lente fixa 09/11/2026)
DIRECAO_ESPERA_S = int(E("DIRECAO_ESPERA_S", "30"))  # evento aberto sem direção clara: espera até isto antes de avaliar
# Saída observada (regra 2g, 22/11/2026): atual = só registra `saida_veto`; v1 = a recusa vale ("parado")
SAIDA_REGRA = E("SAIDA_REGRA", "atual")
SAIDA_MIN_PTS = int(E("SAIDA_MIN_PTS", "5"))         # pontos mínimos da trilha de saída (as reais têm 8–12; a falsa, 3)
SAIDA_Y_RUA = float(E("SAIDA_Y_RUA", "0.30")) if E("SAIDA_Y_RUA", "0.30") else None   # faixa da rua na lente fixa ("" = sem veto)
# Saída confirmada com atraso (regra 2h, 22/11/2026): janela em s (0 = desligada, a saída vai na hora)
SAIDA_ESPERA_S = int(E("SAIDA_ESPERA_S", "0"))
SAIDA_CEGO_RODADAS = int(E("SAIDA_CEGO_RODADAS", "4"))   # rodadas seguidas sem imagem que invalidam a janela
CAM_DIAS = int(E("CAM_DIAS", "7"))                 # snapshots dos caminhões alertados guardados por N dias
# Escolha do quadro (adendo 0010, 20/11/2026 — munck das 07:53: a foto era só a traseira na borda):
#   perto         = como até 20/11 — ponto mais baixo da trilha + maior P(classe)
#   enquadramento = canteiro.quadros — pontos da trilha em que a caixa cabe INTEIRA no quadro
#                   (trilha + largura da caixa do Frigate); a foto é o quadro de maior nota
QUADRO_CRITERIO = E("QUADRO_CRITERIO", "perto")
FOTO_ESPERA_S = int(E("FOTO_ESPERA_S", "30"))        # teto, desde o início do evento, da espera por um quadro bom
# lentes cuja trilha serve de referência (a PT se move rastreando quem passa: lá só os instantes fixos)
LENTES_TRILHA = {x.strip() for x in E("LENTES_TRILHA", ENTRADA_LENTE).split(",") if x.strip()}
ENQUADRAR = QUADRO_CRITERIO == "enquadramento"
# Trilha × gravação (adendo 0011, 08/12/2026 — a van das 06:38 e a Saveiro das 07:12 viraram
# "ignorado"): o path_data do Frigate anda 0–2,25 s atrás do quadro gravado, e na lente fixa o
# ponto "mais perto" é o veículo entrando atrás da parede/porta BANHEIRO.
#   QUADRO_ALINHADO=1   fotos/quadros do CAMINHÃO: pontos fora das zonas de oclusão
#                       (canteiro.quadros.ZONAS_OCLUSAO) e o quadro buscado em ts − atraso medido
#   RECORTE_TRAVESSIA=v2 recorte do CARRO/VAN que cruza a lente: o mesmo, e se o recorte não serve
#                       para casar (canteiro.veiculos.recorte_bom) tenta o próximo instante (até 3)
QUADRO_ALINHADO = E("QUADRO_ALINHADO", "0") == "1"
# Relógio da câmera (adendo 0011, 21/12/2026 — o caminhão de carroceria das 08:17 e 08:32 julgado em
# quadros de estrada vazia: a gravação da 1ª câmera estava ~9 s atrasada): cada quadro buscado da
# gravação tem o relógio do canto lido (canteiro.relogio); passando de 4 s, a lente ganha uma correção
# que vale para todo quadro dela (também os de canteiro.veiculos) e o quadro é buscado de novo.
# RELOGIO=0 desliga (rollback).
RELOGIO = E("RELOGIO", "1") == "1"
RECORTE_TRAVESSIA = E("RECORTE_TRAVESSIA", "v1")
# Ponto de vista e vaga (adendo 0011, 08/12/2026 — a Saveiro parada das 07:12, 09:03 e 09:53 virou três
# "sem identificação": de traseira, meio escondida pela porta do banheiro, e as referências dela eram
# todas de passagem):
#   VISTAS=1  a galeria mostra de cada candidato 1 foto do MESMO ponto de vista da foto nova (chegando,
#             saindo, parado — na mesma vaga primeiro) + 1 do oposto; toda foto identificada vira vista
#   VAGA=1    o carro parado num lugar é o mesmo até a câmera ver uma saída que começa ali (ou a chegada
#             de outro terminar ali, ou o dia virar); a identidade vem da chegada, da galeria ou da saída
VISTAS = E("VISTAS", "0") == "1"
VAGA = E("VAGA", "0") == "1"
# A vaga na cerca (adendo 0011, 15/12/2026 — o V-020 manobrou, parou na cerca e 17 min depois virou o
# V-041 "novo"): antes da galeria, o carro parado na cerca procura o nome na TRILHA que terminou ali
# (canteiro.veiculos.fio_do_lugar, sobre os eventos do dia no Frigate — as detecções curtas contam).
# Faz parte da VAGA: ligada com ela; FIO_CERCA=0 desliga só esta parte.
FIO_CERCA = E("FIO_CERCA", "1") == "1" and VAGA
# galeria de carros/vans nas duas ordens (adendo 0011, 08/12/2026 (3)): a pergunta vai de novo com os
# candidatos em ordem inversa e vale a média — a resposta da API muda com a ordem (o hatch prata de
# 03/12 06:35 deu "V-013 0,97" numa ordem e "nenhum 0,68" na outra). Uma pergunta a mais por carro.
GALERIA_DUPLA = E("GALERIA_DUPLA", "0") == "1"
# GALERIA_RIGOR (decisão 0011, adendo 15/12/2026 (8)): antes de dar um nome, a pergunta rigorosa (modelo →
# cor → detalhes); "nenhum" ≥ P_RIGOR deixa a visita sem identificação. A galeria também passa a dizer o
# nome confirmado de cada veículo (painel/cadastro.json) no lugar do palpite da câmera.
GALERIA_RIGOR = E("GALERIA_RIGOR", "1") == "1"
# Caminhões no cadastro (home-ara decisão 0011, adendo 10/12/2026): cada caminhão alertado é comparado com
# os já cadastrados (domínio "caminhao" do veiculos.json) — só registra, nunca muda o alerta nem cria V-NNN.
CAMINHOES_CADASTRO = E("CAMINHOES_CADASTRO", "1") == "1" and APRENDER      # 0 desliga
P_CAMINHAO = float(E("P_CAMINHAO", str(CAM.P_CAMINHAO)))
VAGA_TENTATIVAS = int(E("VAGA_TENTATIVAS", "3"))   # observações paradas da vaga sem id que ainda passam pela galeria

CFG = Config(thr=float(E("THR", "0.85")), min_dur_s=int(E("MIN_DUR_S", "10")),
             cap_day=int(E("CAP_DAY", "25")), saida_espera_s=SAIDA_ESPERA_S)


def _lentes(spec: str, padrao: int) -> dict[str, int]:
    """FRIGATE_CAMERAS="canteiro=10,canteiro_fixa=1" → {lente: gatilho em s}; sem "=N" vale MIN_DUR_S."""
    out: dict[str, int] = {}
    for item in spec.split(","):
        nome, _, dur = item.strip().partition("=")
        if nome:
            out[nome] = int(dur) if dur else padrao
    return out


# Lentes da iM9 no Frigate (adendo 0010, 04/11/2026): a PT com os 10 s do backtest; a lente FIXA,
# apontada para a passagem, com 1 s (3 s até 08/11/2026) — quem só passa. Um caminhão visto pelas duas é UM episódio.
CAMERAS = _lentes(E("FRIGATE_CAMERAS", FRIGATE_CAMERA), CFG.min_dur_s)
if FRIGATE_CAMERA not in CAMERAS:
    CAMERAS = {FRIGATE_CAMERA: CFG.min_dur_s, **CAMERAS}
ROTULO_LENTE = {"canteiro": "lente PT", "canteiro_fixa": "lente fixa",
                "canteiro2_pt": "lente PT 2"}     # 2ª iM9 (28/11/2026): PT no acesso atrás do barracão
# marca das mensagens em MODE=shadow: cada gêmeo de sombra tem a sua (SmokeTests recebe os dois)
SOMBRA_MARCA = E("SOMBRA_MARCA", "SOMBRA")


def lente(camera: str | None) -> str:
    return ROTULO_LENTE.get(camera or FRIGATE_CAMERA, camera or FRIGATE_CAMERA)

STATE = STATE_DIR / "state.json"
JSONL = STATE_DIR / "alertas.jsonl"
HEARTBEAT = STATE_DIR / "heartbeat.json"
VEIC_DIR = STATE_DIR / "veiculos"
VEIC_JSON = VEIC_DIR / "veiculos.json"
VEIC_LOG = VEIC_DIR / "veiculos.jsonl"
VEIC_ABERTAS = VEIC_DIR / "abertas.json"
PROMOVER = VEIC_DIR / "promover.json"                # pedidos da página: visita indeterminada → V-NNN (rodada semanal)
REFS = VEIC_DIR / "refs"
CROPS = VEIC_DIR / "crops"                         # recorte em alta de TODA visita (reinterpretação)
CAM_DIR = STATE_DIR / "caminhoes"                  # snapshot de cada caminhão que abriu episódio (galeria do dia)
QS = question_set("veiculos", VERSION)
CTX = contexto("veiculos", VERSION)


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(TZ):%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def http_json(url: str, timeout: int = 30):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def http_bytes(url: str, timeout: int = 30) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


# ---------------------------------------------------------------- WhatsApp (WAHA)
def waha_post(endpoint: str, payload: dict, timeout: int = 60) -> int:
    req = urllib.request.Request(f"{WAHA_URL}/api/{endpoint}", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", "X-Api-Key": WAHA_KEY})
    last = None
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"WAHA {endpoint}: {last}")


def send(chat: str, text: str, jpg: bytes | None) -> int:
    if jpg:
        return waha_post("sendImage", {"session": WAHA_SESSION, "chatId": chat, "caption": text,
                                       "file": {"mimetype": "image/jpeg", "filename": "canteiro.jpg",
                                                "data": base64.b64encode(jpg).decode()}})
    return waha_post("sendText", {"session": WAHA_SESSION, "chatId": chat, "text": text})


def deliver(m, jpg: bytes | None) -> str:
    """Envia uma Mensagem do motor conforme o MODE; devolve o destino usado (ou 'log')."""
    if MODE == "log":
        return "log"
    interno = m.tipo == "desconhecido"   # cadastro de veículos é interno: nunca ao grupo da obra
    if m.destino == "teste" or MODE == "shadow":
        chat = TEST_JID
        alvo = "Casa Céu Azul" if interno else "grupo da obra"
        text = m.texto if m.destino == "teste" else f"👁️ *{SOMBRA_MARCA}* (iria ao {alvo})\n{m.texto}"
    else:
        chat, text = (INTERNO_JID if interno else GROUP_JID), m.texto
    if not chat:
        raise RuntimeError(f"destino vazio para {m.tipo} (MODE={MODE})")
    send(chat, text, jpg)
    return "teste" if chat == TEST_JID else "grupo"


# ---------------------------------------------------------------- estado
def load_state() -> dict | None:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def save_state(motor: Motor) -> None:
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(motor.estado(), ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE)


def jsonl(rec: dict) -> None:
    with JSONL.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- classificação
class Classifier:
    """Decisions API com teto diário; cache em STATE_DIR/cache (trilha de auditoria)."""

    def __init__(self):
        self.day = None
        self.client = None

    def _client(self) -> Client:
        d = dt.datetime.now(TZ).date()
        if d != self.day:
            self.day, self.client = d, Client(STATE_DIR / "cache", budget_usd=BUDGET_USD_DAY,
                                              api_key=OPENAI_API_KEY)
        return self.client

    def call(self, payload: dict, est_usd: float = 0.0003):
        """Qualquer payload (descrição / mesmo veículo) sob o mesmo teto diário; None = falhou."""
        try:
            return self._client().decide(payload, est_usd).answers
        except Exception as e:  # noqa: BLE001
            log(f"decisions falhou ({type(e).__name__}): {str(e)[:160]}")
            return None

    def __call__(self, raw: bytes) -> tuple[Classif | None, str | None, dict]:
        img, size = prepare_image(raw, MAX_SIDE)
        payload = build_payload(QS, [data_url(img)], CTX, "auto")
        est = usd(estimate_image_tokens(size, "auto") + estimate_text_tokens(QS, CTX))
        try:
            dec = self._client().decide(payload, est)
        except BudgetExceeded as e:
            return None, f"teto diário: {e}", {}
        except Exception as e:  # noqa: BLE001 — HTTPError, rede, retries esgotados
            return None, f"{type(e).__name__}: {str(e)[:200]}", {}
        c = Classif.from_answers(dec.answers)
        meta = {"tokens": dec.input_tokens, "cached": dec.cached, "latency_s": dec.latency_s}
        i = dec.answers.get("inteiro")              # só nas perguntas V4: medido, não decide (20/11/2026)
        if i is not None and not i.refused:
            meta["p_inteiro"] = round(i.probability, 3)
        return c, (None if c else "recusa em 'veiculo'"), meta


# ---------------------------------------------------------------- loop
def frigate_events(after: float) -> list[dict]:
    """Eventos de veículo de TODAS as lentes (CAMERAS), na janela; o filtro local é cinto e suspensório."""
    q = urllib.parse.urlencode({"cameras": ",".join(CAMERAS), "labels": LABELS, "after": int(after),
                                "limit": 200})
    return [e for e in http_json(f"{FRIGATE_URL}/api/events?{q}") if e.get("camera") in CAMERAS]


def eventos_do_dia(cam: str, t: float) -> list[dict]:
    """Eventos de veículo da lente até ``t``, desde a meia-noite (no máximo VAGA_MAX_S + 1 h atrás), com
    a trilha inteira — o fio do lugar (FIO_CERCA). Falha do Frigate = lista vazia: segue a galeria."""
    meia_noite = dt.datetime.fromtimestamp(t, TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    q = urllib.parse.urlencode({"cameras": cam, "labels": LABELS, "after": int(max(meia_noite, t - VAGA_MAX_S - 3600)),
                                "before": int(t) + 1, "limit": 500, "include_thumbnails": 0})
    try:
        return [e for e in http_json(f"{FRIGATE_URL}/api/events?{q}") if e.get("camera") == cam]
    except Exception as ex:  # noqa: BLE001
        log(f"eventos do dia de {cam}: {ex}")
        return []


def eventos_abertos(cam: str, exceto: str) -> list[dict]:
    """Eventos de veículo AINDA ABERTOS na lente (qualquer idade — o munck de 20/11 ficou aberto
    25 h, fora da JANELA_S), no formato de canteiro.alertas.saida_observada. Falha do Frigate =
    lista vazia: os vetos da própria trilha continuam valendo."""
    q = urllib.parse.urlencode({"cameras": cam, "labels": LABELS, "in_progress": 1, "limit": 50})
    try:
        evs = http_json(f"{FRIGATE_URL}/api/events?{q}")
    except Exception as ex:  # noqa: BLE001
        log(f"eventos abertos de {cam}: {ex}")
        return []
    return [{"id": o["id"], "box": (o.get("data") or {}).get("box"),
             "path": (o.get("data") or {}).get("path_data") or [], "end": o.get("end_time")}
            for o in evs if o.get("id") != exceto and o.get("camera") == cam and not o.get("end_time")]


# ---------------------------------------------------------------- saída confirmada (regra 2h)
CEGO_N = 0                                         # rodadas seguidas sem imagem com candidata pendente


def lentes_vivas() -> str | None:
    """None = o Frigate responde e todas as lentes entregam quadros; senão o motivo."""
    try:
        cams = (http_json(f"{FRIGATE_URL}/api/stats", timeout=10).get("cameras") or {})
    except Exception as ex:  # noqa: BLE001
        return f"Frigate fora ({type(ex).__name__})"
    for cam in CAMERAS:
        if not (cams.get(cam) or {}).get("camera_fps"):
            return f"{lente(cam)} sem imagem"
    return None


def quadro_atual(cam: str, now: float) -> tuple[bytes | None, str]:
    """O quadro mais recente da lente: a gravação de 10 s atrás (2304×1296, só existe com
    movimento/evento) ou, sem ela, o `latest.jpg` do stream de detecção."""
    q = quadro_gravacao(now - 10, cam)
    if q is not None:
        return q, "gravacao"
    try:
        return http_bytes(f"{FRIGATE_URL}/api/{cam}/latest.jpg", timeout=20), "latest"
    except Exception as ex:  # noqa: BLE001
        log(f"latest.jpg de {cam}: {ex}")
        return None, "sem"


def confirmar_saida(p: dict, classify, now: float, quadros: list) -> tuple[bool | None, str | None]:
    """``confirmar`` do Motor.tick: a câmera ainda vê um caminhão? (False, motivo) = sim, a saída
    não vale; (None, motivo) = não deu para olhar; (True, None) = nenhuma lente o vê."""
    motivo = lentes_vivas()
    if motivo:
        return None, motivo
    for cam in sorted(CAMERAS, key=lambda c: c != ENTRADA_LENTE):   # a lente da entrada primeiro
        raw, fonte = quadro_atual(cam, now)
        if raw is None:
            return None, f"{lente(cam)} sem quadro"
        c, err, _ = classify(raw)
        quadros.append({"camera": cam, "fonte": fonte, "p": round(c.p_truck, 3) if c else None,
                        "classe": c.truck_class if c else None, "erro": err})
        if c is None:
            return None, f"sem classificação do quadro da {lente(cam)} ({err})"
        if c.p_truck >= CFG.soft_p:
            return False, f"caminhão ainda no quadro da {lente(cam)} (P {c.p_truck:.2f})"
    return True, None


def saidas_da_rodada(motor: Motor, classify: Classifier, now: float) -> bool:
    """Fim da rodada (depois dos eventos dela): trava de infraestrutura, decisão da candidata
    vencida, envio da mensagem e os desfechos no alertas.jsonl."""
    global CEGO_N
    if motor.s.get("saida_pend"):
        cego = lentes_vivas()
        CEGO_N = CEGO_N + 1 if cego else 0
        if cego and CEGO_N >= SAIDA_CEGO_RODADAS:
            motor.saida_cega(now, cego)
    else:
        CEGO_N = 0
    quadros: list = []
    enviadas = []
    for m in motor.tick(now, lambda p: confirmar_saida(p, classify, now, quadros)):
        ref = CAM_DIR / f"saida-{m.evento}.jpg" if m.evento else None
        img = jpeg_envio(ref.read_bytes()) if ref is not None and ref.exists() else None
        try:
            dest = deliver(m, img)
        except Exception as ex:  # noqa: BLE001
            dest = f"FALHOU: {ex}"
            log(f"envio falhou ({m.tipo}): {ex}")
        enviadas.append({"tipo": m.tipo, "destino": dest, "texto": m.texto})
        log(f"{m.tipo} → {dest}: {m.texto.splitlines()[0]}")
    desfechos = motor.drenar_saidas()
    for d in desfechos:
        if d["tipo"] != "saida_pendente":
            d = {**d, **({"quadros": quadros} if quadros else {}),
                 **({"mensagens": enviadas} if d["tipo"] == "saida_confirmada" else {})}
            log(f"{d['tipo']} ({d['id'][-6:]})" + (f": {d['motivo']}" if d.get("motivo") else ""))
        jsonl(d)
    return bool(desfechos or enviadas)


def snapshot(eid: str) -> bytes | None:
    try:
        return http_bytes(f"{FRIGATE_URL}/api/events/{eid}/snapshot.jpg?quality=80")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None          # ainda sem snapshot — tenta na próxima rodada
        raise


def one_round(motor: Motor, classify: Classifier, first: bool) -> bool:
    now = time.time()
    changed = False
    if CADASTRO is not None:                     # saída das visitas de carro/van (sync do cadastro)
        fechadas = CADASTRO.abertas.fechar(now)
        if fechadas:
            _log_fim(fechadas)
            CADASTRO.salvar()
    if PROMOVER.exists():
        changed = promover_pedidos(now) or changed
    for eid in list(REVER):                      # observação à espera da gravação (lente da entrada)
        r = REVER.pop(eid)
        aprender(eid, r["start"], r["last"], r["box"], classify, now, direcao=r["direcao"],
                 trilha=r["trilha"], tentativa=r["n"] + 1)
        changed = True
    for m in motor.tick(now, saidas=False):      # a candidata de saída decide-se no FIM da rodada (2h)
        dest = deliver(m, None)
        jsonl({"ts": now, "tipo": m.tipo, "destino": dest, "texto": m.texto})
        changed = True
    for e in sorted(frigate_events(now - JANELA_S), key=lambda e: e["start_time"]):
        eid, start = e["id"], float(e["start_time"])
        last = float(e.get("end_time") or now)
        if CERCA_ON and APRENDER and (e.get("camera") or FRIGATE_CAMERA) == VEICULOS_LENTE:
            changed = cerca(e, eid, start, last, classify, now) or changed
        if motor.visto(eid):
            motor.atualizar(eid, last)
            if VAGA and CADASTRO is not None:    # o carro parado segue visível: a vaga não vence
                CADASTRO.abertas.avistar(eid, last)
            if e.get("end_time") and motor.a_rever(eid):     # regra 2i: julgado aberto, relido no fim
                changed = rejulgar_evento(motor, e, eid, start, last, now, classify) or changed
            if APRENDER and eid in PENDENTES:
                if last - start >= HR_MIN_DUR:
                    PENDENTES.pop(eid)
                    aprender(eid, start, last, (e.get("data") or {}).get("box"), classify, now)
                    changed = True
                elif e.get("end_time"):
                    PENDENTES.pop(eid)          # passou rápido: não é visita
            continue
        cam = e.get("camera") or FRIGATE_CAMERA
        if last - start < CAMERAS.get(cam, CFG.min_dur_s):   # gatilho da lente (PT 10 s, fixa 1 s)
            continue
        if first and now - start > STALE_S:      # backlog da partida: não alerta o passado
            motor.ignorar(eid, now, "backlog da partida (> STALE_S)")
            changed = True
            continue
        direcao = saida_veto = None
        box = (e.get("data") or {}).get("box")
        if cam == ENTRADA_LENTE:                 # regra 2d: o que a trilha diz na lente da entrada
            trilha = (e.get("data") or {}).get("path_data") or []
            direcao = direcao_trilha(trilha, not e.get("end_time"), last - start, ENTRADA_SENTIDO)
            if direcao is None and not e.get("end_time") and now - start < DIRECAO_ESPERA_S:
                continue                         # cedo demais (saída só com o evento encerrado): próxima rodada
            if direcao == "saindo":              # regra 2g: a câmera VIU o veículo ir embora?
                ok, saida_veto = saida_observada(trilha, box, last, eventos_abertos(cam, eid), ENTRADA_SENTIDO,
                                                 min_pts=SAIDA_MIN_PTS, y_rua=SAIDA_Y_RUA)
                if not ok and SAIDA_REGRA == "v1":
                    direcao = "parado"           # segue no canteiro: sem mensagem de saída
        cedo = not first and now + POLL_S - start <= FOTO_ESPERA_S   # a próxima rodada ainda cai dentro do teto
        if (ENQUADRAR and cedo and cam in LENTES_TRILHA and not e.get("end_time")
                and not Q.tem_inteiro((e.get("data") or {}).get("path_data") or [], box)):
            continue                             # aberto e ainda cortado pela borda: próxima rodada (até o teto)
        raw_snap = snapshot(eid)
        if raw_snap is None:
            continue
        c, err, meta, raw, fonte = classificar(e, raw_snap, classify, start, last, cam,
                                               adiar=ENQUADRAR and cedo)
        if fonte == "adiar":
            continue                             # a gravação ainda não tem os quadros: próxima rodada
        galeria_log: dict = {}
        msgs = motor.processar(eid, start, last, box, c, now, camera=cam, direcao=direcao,
                               mesmo_caminhao=lambda novo, cands: mesmo_caminhao(raw, cands, classify, galeria_log))
        if any(t["evento"] == eid for t in motor.s.get("caminhoes") or []):   # abriu episódio: vira referência
            guardar_caminhao(eid, raw)
        pend = motor.s.get("saida_pend")
        if pend and pend["evento"] == eid and raw:                           # 2h: a foto da saída espera a confirmação
            CAM_DIR.mkdir(parents=True, exist_ok=True)
            (CAM_DIR / f"saida-{eid}.jpg").write_bytes(raw)
        rec = {"ts": now, "id": eid, "camera": cam, "inicio": start, "dur_s": round(last - start),
               "label": e.get("label"), "direcao": direcao, **({"saida_veto": saida_veto} if saida_veto else {}),
               "p_caminhao": round(c.p_truck, 3) if c else None, "classe": c.truck_class if c else None,
               "p_entrega": c.p_entrega if c else None, "p_concretagem": c.p_concretagem if c else None,
               "erro": err, "fonte": fonte, **meta, "galeria": galeria_log or None, "mensagens": []}
        img = jpeg_envio(raw) if msgs else None
        for m in msgs:
            try:
                dest = deliver(m, img if m.evento == eid else None)
            except Exception as ex:  # noqa: BLE001
                dest = f"FALHOU: {ex}"
                log(f"envio falhou ({m.tipo}): {ex}")
            rec["mensagens"].append({"tipo": m.tipo, "destino": dest, "texto": m.texto})
            log(f"{m.tipo} → {dest}: {m.texto.splitlines()[0]}")
        # cadastro de veículos (0011) só na VEICULOS_LENTE — a fixa (entrada) desde 26/11/2026, regra
        # Eduardo. Na lente da entrada a trilha diz chegando/saindo: cada travessia é uma observação
        # (o carro cruza o quadro em 5–16 s); sem direção = passou na rua, não entra.
        if APRENDER and cam == VEICULOS_LENTE and c is not None and c.p_truck < CFG.thr and not msgs:
            p_carro = (c.probs.get("van_equipe") or 0.0) + (c.probs.get("carro_picape") or 0.0)
            if p_carro >= 0.5:
                if cam == ENTRADA_LENTE:
                    # sem esperar 20 s (Eduardo 26/11/2026: "o carro pode estacionar numa parte não
                    # visível da imagem e apenas passar na frente da lente"): chegando/saindo sempre;
                    # parado/sem direção a partir de VEICULOS_MIN_DUR_S (menos que isso = rua)
                    if CERCA_ON and direcao not in ("chegando", "saindo") and na_cerca(box, CERCA_Y_MAX,
                                                                                       CERCA_AREA_MAX):
                        pass                     # parado na cerca: a regra da cerca cuida (≥ CERCA_MIN_S)
                    elif direcao in ("chegando", "saindo") or last - start >= VEICULOS_MIN_DUR_S:
                        rec["veiculo"] = aprender(eid, start, last, box, classify, now, direcao=direcao or "passando",
                                                  trilha=(e.get("data") or {}).get("path_data") or [])
                elif last - start >= HR_MIN_DUR:
                    rec["veiculo"] = aprender(eid, start, last, box, classify, now, direcao=direcao)
                elif not e.get("end_time"):
                    PENDENTES[eid] = start      # aprende quando completar 20 s parado
        jsonl(rec)
        changed = True
        if c is not None:
            caminhao_do_evento(motor, eid, start, last, box, (e.get("data") or {}).get("path_data") or [], direcao,
                               cam, raw, classify, now)
    return saidas_da_rodada(motor, classify, now) or changed


def rejulgar_evento(motor: Motor, e: dict, eid: str, start: float, last: float, now: float, classify=None) -> bool:
    """Regra 2i (home-ara, 26/11/2026): um evento de caminhão julgado ainda ABERTO como parado
    ENCERROU — a trilha inteira diz saindo e passa pelos vetos da 2g? Então é a saída (candidata
    da 2h, com a foto do trecho final). Antes a direção era lida uma vez só: a carroceria de
    26/11/2026 saiu às 15:44 dentro de um evento lido "parado" às 15:41 e o grupo não soube.
    Adendo 01/12/2026: a trilha inteira diz CHEGANDO e o evento tinha entrado sem alerta num
    caminhão do dia já fechado → o motor manda a chegada (a 10ª betoneira das 17:20, juntada pela
    galeria à das 14:51); a foto é o quadro da trilha com o caminhão mais inteiro, e ele vira
    referência da galeria."""
    cam = e.get("camera") or FRIGATE_CAMERA
    data = e.get("data") or {}
    trilha, box = data.get("path_data") or [], data.get("box")
    d = veto = None
    if cam == ENTRADA_LENTE:
        d = direcao_trilha(trilha, False, last - start, ENTRADA_SENTIDO)
        if d == "saindo":
            _ok, veto = saida_observada(trilha, box, last, eventos_abertos(cam, eid), ENTRADA_SENTIDO,
                                        min_pts=SAIDA_MIN_PTS, y_rua=SAIDA_Y_RUA)
    saindo = d == "saindo" and (veto is None or SAIDA_REGRA != "v1")
    chegando = d == "chegando"
    msgs = motor.rejulgar(eid, last, now, saindo, chegando=chegando, inicio=start)
    if cam != ENTRADA_LENTE:
        return False
    raw = None
    pend = motor.s.get("saida_pend")
    if saindo and (msgs or (pend and pend["evento"] == eid)):
        fim = [float(p[1]) for p in trilha if float(p[1]) >= last - 12] or [last - 3]
        ts = max(fim, key=lambda t: (Q.nota_trilha(trilha, box, t, zonas_lente(cam)) or 0.0, -t))   # o caminhão ainda inteiro no quadro
        dl = atraso_evento(trilha, box, ts, start, last, True, cam) if zonas_lente(cam) is not None and trilha else 0.0
        raw = quadro_gravacao(ts - dl, cam)
        if raw and pend and pend["evento"] == eid:
            CAM_DIR.mkdir(parents=True, exist_ok=True)
            (CAM_DIR / f"saida-{eid}.jpg").write_bytes(raw)
    elif chegando and msgs:                       # adendo 01/12/2026: chegada relida = caminhão novo
        pts = [float(p[1]) for p in trilha] or [start + 3]
        ts = max(pts, key=lambda t: (Q.nota_trilha(trilha, box, t, zonas_lente(cam)) or 0.0, -t))
        dl = atraso_evento(trilha, box, ts, start, last, True, cam) if zonas_lente(cam) is not None and trilha else 0.0
        raw = quadro_gravacao(ts - dl, cam)
        if raw is None:
            try:
                raw = snapshot(eid)
            except Exception as ex:  # noqa: BLE001
                log(f"{eid}: sem foto da chegada relida ({ex})")
        if raw and any(t["evento"] == eid for t in motor.s.get("caminhoes") or []):
            guardar_caminhao(eid, raw)
    rec = {"ts": now, "tipo": "rejulgado", "id": eid, "camera": cam, "inicio": start, "fim": last,
           "dur_s": round(last - start), "direcao": d, **({"saida_veto": veto} if veto else {}),
           "saindo": saindo, "mensagens": []}
    img = jpeg_envio(raw) if raw and msgs else None
    for m in msgs:
        try:
            dest = deliver(m, img)
        except Exception as ex:  # noqa: BLE001
            dest = f"FALHOU: {ex}"
            log(f"envio falhou ({m.tipo}): {ex}")
        rec["mensagens"].append({"tipo": m.tipo, "destino": dest, "texto": m.texto})
    log(f"{eid}: rejulgado no fim — {d}" + (f" (veto: {veto})" if veto else "") + (" → saída candidata" if saindo else "")
        + (" → chegada de outro caminhão" if chegando and msgs else ""))
    jsonl(rec)
    if classify is not None:
        CAM_LIDOS.discard(eid)                   # a trilha inteira vale mais que a leitura do evento aberto
        caminhao_do_evento(motor, eid, start, last, box, trilha, d, cam, raw, classify, now)
    return True


# ---------------------------------------------------------------- quadros da gravação (adendo 0010, 29/10/2026)
def _gravado(ts: float, camera: str) -> bytes | None:
    try:
        return http_bytes(f"{FRIGATE_URL}/api/{camera}/recordings/{ts:.3f}/snapshot.jpg", timeout=60)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    except (urllib.error.URLError, TimeoutError):
        return None


def quadro_gravacao(ts: float, camera: str = FRIGATE_CAMERA) -> bytes | None:
    """Quadro do stream gravado que MOSTRA o instante ``ts`` (principal 2304×1296 nas duas lentes
    — a fixa desde 05/11/2026); None sem gravação (404). Com RELOGIO, pede ``ts`` + a correção
    da lente, lê o relógio escrito no quadro e, se a gravação está deslocada ≥ 4 s do que foi
    pedido, corrige a lente e busca de novo; se o instante corrigido ainda não foi gravado (404),
    tenta o instante sem correção — é assim que a correção volta a 0 quando a gravação se acerta
    (adendo 0011, 21/12/2026)."""
    if not RELOGIO:
        return _gravado(ts, camera)
    pedido = relogio.CORRECAO.ts(camera, ts)
    raw = _gravado(pedido, camera)
    if raw is None and pedido != ts:
        pedido = ts
        raw = _gravado(ts, camera)
    if raw is None:
        return None
    try:
        d = relogio.desvio(raw, pedido)
    except Exception as ex:  # noqa: BLE001 — relógio ilegível não impede o quadro
        log(f"relógio de {camera} não lido ({type(ex).__name__}: {ex})")
        return raw
    antes = relogio.CORRECAO.get(camera)
    novo = relogio.CORRECAO.observar(camera, d)
    if novo is None:
        return raw
    log(f"relógio de {camera}: a gravação mostra {d:+.1f} s do pedido → correção da lente {antes:+.1f} → {novo:+.1f} s")
    alvo = relogio.CORRECAO.ts(camera, ts)
    if abs(alvo - pedido) < 0.05:
        return raw
    return _gravado(alvo, camera) or raw


def atraso_evento(trilha, box, ts: float, start: float, last: float, encerrado: bool, cam: str) -> float:
    """Atraso (s) da gravação em relação à trilha neste evento (adendo 0011, 08/12/2026):
    fundo = a lente 2,5 s antes do início e, com o evento encerrado, 3 s depois do fim."""
    fundos = [start - 2.5] + ([last + 3.0] if encerrado else [])
    try:
        return atraso_gravacao(FRIGATE_URL, cam, trilha, box, ts, fundos)
    except Exception as ex:  # noqa: BLE001 — sem medida, sem correção
        log(f"atraso da gravação não medido ({type(ex).__name__}: {ex})")
        return 0.0


def zonas_lente(cam: str):
    """Zonas de oclusão da lente quando QUADRO_ALINHADO (só as LENTES_TRILHA têm trilha)."""
    return Q.ZONAS_OCLUSAO.get(cam) if QUADRO_ALINHADO and cam in LENTES_TRILHA else None


def instantes(e: dict, start: float, last: float, camera: str = FRIGATE_CAMERA) -> list[tuple[str, float]]:
    """Instantes a classificar. QUADRO_CRITERIO=enquadramento: canteiro.quadros.candidatos —
    os pontos da trilha com o veículo INTEIRO no quadro (só nas LENTES_TRILHA), depois +3 s e
    meio | agora. QUADRO_CRITERIO=perto (até 20/11/2026): o ponto da trilha mais perto da
    câmera (maior y do ``data.path_data``), +3 s (+1 s num evento curto já encerrado — numa
    passagem de 3 s pela lente fixa, +3 s cairia depois de o veículo sair) e o meio do evento
    — sem repetições a menos de 2 s."""
    pd = (e.get("data") or {}).get("path_data") or []
    if ENQUADRAR:
        return Q.candidatos(pd, (e.get("data") or {}).get("box"), start, last, bool(e.get("end_time")),
                            QUADROS, usar_trilha=camera in LENTES_TRILHA, zonas=zonas_lente(camera))
    cands = []
    if pd:
        try:
            cands.append(("perto", float(max(pd, key=lambda p: p[0][1])[1])))
        except (TypeError, IndexError, ValueError):
            pass
    curto = bool(e.get("end_time")) and last - start < 6
    cands.append(("+1s", start + 1) if curto else ("+3s", start + 3))
    if e.get("end_time"):
        cands.append(("meio", start + (last - start) / 2))
    elif last - start >= 20:
        cands.append(("agora", last - 10))        # evento em curso: o quadro mais recente que a gravação já tem
                                                  # (Poter 14:30 de 09/11: 54 s de evento julgados só no +3 s)
    out: list[tuple[str, float]] = []
    for nome, ts in cands:
        if all(abs(ts - t) >= 2 for _, t in out):
            out.append((nome, ts))
    return out[:QUADROS]


def agregar(frames: list) -> tuple:
    """Vários quadros do mesmo evento → um Classif: é caminhão se ALGUM quadro viu um
    caminhão com confiança (max de P(caminhão)); o TIPO é o voto dos quadros que viram
    caminhão (média das probabilidades por classe). Devolve (Classif, quadro de referência)."""
    vistos = [f for f in frames if f[0].p_truck >= 0.5] or frames
    keys = set().union(*(f[0].probs.keys() for f in vistos))
    probs = {k: sum((f[0].probs.get(k) or 0.0) for f in vistos) / len(vistos) for k in keys}
    pmax = max(f[0].p_truck for f in frames)
    soma = sum(probs.get(k, 0.0) for k in CAMINHOES)
    if soma and pmax > soma:                      # um quadro confiante vale: escala as classes de caminhão
        for k in CAMINHOES:
            if k in probs:
                probs[k] *= pmax / soma
    ent = [f[0].p_entrega for f in vistos if f[0].p_entrega is not None]
    con = [f[0].p_concretagem for f in vistos if f[0].p_concretagem is not None]
    agg = Classif(probs, max(ent) if ent else None, max(con) if con else None)
    cls = agg.truck_class
    ref = max(vistos, key=lambda f: f[0].probs.get(cls) or 0.0)
    return agg, tuple(ref) + (None,) * (4 - len(ref))


def classificar(e: dict, raw_snap: bytes, classify, start: float, last: float,
                camera: str = FRIGATE_CAMERA, adiar: bool = False):
    """Até QUADROS quadros da gravação, agregados por `agregar`; o snapshot só quando não há
    gravação. Devolve (Classif|None, erro, meta, imagem de referência, fonte). Para cedo num
    quadro confiante (P(classe) ≥ P_CONFIANTE) ou quando o 1º quadro diz que não é caminhão
    (P < P_CARRO). Com ``adiar`` (critério enquadramento, evento ainda dentro de
    FOTO_ESPERA_S): se a gravação não tem NENHUM dos quadros, devolve fonte "adiar" sem gastar
    chamada — em vez de cair no snapshot 640×480 — e o evento volta na próxima rodada."""
    tent = []
    frames = []
    err = None
    meta: dict = {}
    data = e.get("data") or {}
    usa_nota = ENQUADRAR and camera in LENTES_TRILHA
    plano = instantes(e, start, last, camera) if QUADROS > 0 else []
    alinha = QUADRO_ALINHADO and camera in LENTES_TRILHA and bool(data.get("path_data"))
    dl = None                                    # atraso da gravação, medido uma vez por evento
    for i, (nome, ts) in enumerate(plano):
        if tent and nome != "agora" and frames and len(frames) == 1 and frames[0][0].p_truck < P_CARRO:
            continue                             # 1º quadro diz carro: só o "agora" ainda merece olhar
        if alinha and dl is None:
            dl = atraso_evento(data.get("path_data"), data.get("box"), ts, start, last,
                               bool(e.get("end_time")), camera)
        q = quadro_gravacao(ts - (dl or 0.0), camera)
        if q is None:
            tent.append({"q": nome, "t": round(ts - start, 1), "sem": True})
            continue
        c, err, m = classify(q)
        nota = Q.nota_trilha(data.get("path_data") or [], data.get("box"), ts, zonas_lente(camera)) if usa_nota else None
        tent.append({"q": nome, "t": round(ts - start, 1), **({"atraso": dl} if alinha else {}),
                     "nota": nota, "p_inteiro": m.get("p_inteiro"),
                     "p": round(c.p_truck, 3) if c else None,
                     "classe": c.truck_class if c else None,
                     "p_classe": round(c.probs.get(c.truck_class) or 0.0, 3) if c else None, "erro": err,
                     "probs": {k: round(v, 3) for k, v in c.probs.items() if v and v >= 0.005} if c else None})
        if c is None:
            continue
        frames.append((c, q, nome, nota))
        meta = {k: meta.get(k, 0) + v if isinstance(v, (int, float)) and not isinstance(v, bool) else v
                for k, v in m.items() if k != "p_inteiro"}
        if (c.probs.get(c.truck_class) or 0.0) >= P_CONFIANTE and c.p_truck >= CFG.thr:
            break
        if len(frames) == 1 and c.p_truck < P_CARRO and not any(n == "agora" for n, _ in plano[i + 1:]):
            break                                # carro no 1º quadro: para — salvo se ainda há o "agora"
    if not frames:
        if adiar and plano and all(t.get("sem") for t in tent):
            return None, None, {}, None, "adiar"
        c, err, m = classify(raw_snap)
        m.pop("p_inteiro", None)
        return c, err, {**m, "quadros": tent or None}, raw_snap, "snapshot"
    agg, (cref, q, nome, _nota) = (Q.agregar if ENQUADRAR else agregar)(frames)
    meta["quadros"] = tent
    meta["criterio"] = QUADRO_CRITERIO
    meta["agregado"] = {"classe": agg.truck_class, "p": round(agg.p_truck, 3),
                        "p_classe": round(agg.probs.get(agg.truck_class) or 0.0, 3), "n": len(frames),
                        "tipo": round(agg.share(), 3),
                        "probs": {k: round(v, 3) for k, v in agg.probs.items() if v and v >= 0.005}}
    return agg, None, meta, q, f"gravacao:{nome}"


def jpeg_envio(raw: bytes) -> bytes:
    """Imagem do alerta: o quadro classificado, reduzido a ENVIO_MAX_PX no lado maior."""
    try:
        import io

        from PIL import Image
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        if max(im.size) <= ENVIO_MAX_PX:
            return raw
        im.thumbnail((ENVIO_MAX_PX, ENVIO_MAX_PX))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=85)
        return out.getvalue()
    except Exception:  # noqa: BLE001 — sem Pillow ou imagem estranha: manda como está
        return raw


# ---------------------------------------------------------------- galeria dos caminhões do dia
def _img_url(raw: bytes) -> str:
    img, _ = prepare_image(raw, MAX_SIDE)
    return data_url(img)


_CAM_PODADO = None


def guardar_caminhao(eid: str, raw: bytes) -> None:
    """Snapshot do caminhão que abriu episódio = referência da galeria do dia (CAM_DIAS dias)."""
    global _CAM_PODADO
    CAM_DIR.mkdir(parents=True, exist_ok=True)
    (CAM_DIR / f"{eid}.jpg").write_bytes(raw)
    hoje = dt.date.today()
    if _CAM_PODADO != hoje:
        _CAM_PODADO = hoje
        limite = time.time() - CAM_DIAS * 86400
        for f in CAM_DIR.glob("*.jpg"):
            if f.stat().st_mtime < limite:
                f.unlink(missing_ok=True)


def mesmo_caminhao(raw: bytes, cands: list[dict], classify, galeria_log: dict) -> str | None:
    """Regra 2b do Motor: a imagem nova é a mesma unidade de qual caminhão já alertado hoje?
    Uma chamada com a galeria das referências; id só com P ≥ P_MESMO_CAMINHAO, senão None
    (= alerta normal). ``galeria_log`` recebe as 3 maiores probabilidades (alertas.jsonl)."""
    itens = []
    for t in cands:
        ref = CAM_DIR / f"{t['evento']}.jpg"
        if ref.exists():
            nome = NOMES.get(t["cls"], ("", t["cls"]))[1].lower()
            itens.append((t["evento"], f"{nome} visto às {hhmm(t['inicio'])} pela {lente(t.get('camera'))}",
                          [_img_url(ref.read_bytes())]))
    if not itens:
        return None
    a = classify.call(payload_galeria(_img_url(raw), itens, CONTEXTO_GALERIA_CAMINHOES), 0.004)
    q = a.get("qual") if a else None
    if q is None or q.refused:
        galeria_log["erro"] = "sem resposta" if q is None else "recusa"
        return None
    probs = {k: (v or 0.0) for k, v in q.probabilities.items()}
    galeria_log.update(sorted(probs.items(), key=lambda kv: -kv[1])[:3])
    nenhum = probs.get("nenhum") or 0.0
    top, p = max(((k, v) for k, v in probs.items() if k != "nenhum"), key=lambda kv: kv[1], default=("nenhum", 0.0))
    if top != "nenhum" and (p >= P_MESMO_CAMINHAO or nenhum <= 1 - P_MESMO_CAMINHAO):
        log(f"galeria: mesmo caminhão de {top} (P {p:.2f}, nenhum {nenhum:.2f}) — sem alerta")
        return top                                # a massa pode estar repartida entre referências do MESMO caminhão
    return None


# ---------------------------------------------------------------- cadastro de veículos


class Cadastro:
    def __init__(self):
        VEIC_DIR.mkdir(parents=True, exist_ok=True)
        REFS.mkdir(exist_ok=True)
        CROPS.mkdir(exist_ok=True)
        self.podado = None
        try:
            self.reg = registro_from_json(json.loads(VEIC_JSON.read_text(encoding="utf-8")))
        except (FileNotFoundError, ValueError):
            self.reg = Registro()
        try:
            self.abertas = VisitasAbertas(json.loads(VEIC_ABERTAS.read_text(encoding="utf-8")), vaga=VAGA)
        except (FileNotFoundError, ValueError):
            self.abertas = VisitasAbertas(vaga=VAGA)
        if VISTAS and not any(v.vistas for v in self.reg.veiculos) and VEIC_LOG.exists():
            linhas = [json.loads(x) for x in VEIC_LOG.read_text(encoding="utf-8").splitlines() if x.strip()]
            ids = semear_vistas(self.reg, linhas, lambda k: _foto(k) is not None)
            for k in ids:                        # a vista fica em refs/ (crops/ é podado com 60 dias)
                if not (REFS / f"{k}.jpg").exists() and (CROPS / f"{k}.jpg").exists():
                    (REFS / f"{k}.jpg").write_bytes((CROPS / f"{k}.jpg").read_bytes())
            log(f"vistas semeadas do veiculos.jsonl: {len(ids)} fotos de "
                f"{sum(1 for v in self.reg.veiculos if v.vistas)} veículos")
            self.salvar()

    def salvar(self) -> None:
        for path, obj in ((VEIC_JSON, registro_to_json(self.reg)), (VEIC_ABERTAS, self.abertas.estado())):
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)


def _foto(k: str) -> Path | None:
    """A foto de uma observação: a referência guardada, senão o recorte da visita."""
    for f in (REFS / f"{k}.jpg", CROPS / f"{k}.jpg"):
        if f.exists():
            return f
    return None


def _log_fim(vs: list[dict]) -> None:
    """Linha ``tipo: fim`` das visitas que fecharam (o card mostra a saída e a faixa de horário)."""
    if not vs:
        return
    with VEIC_LOG.open("a", encoding="utf-8") as fh:
        for v in vs:                             # com ou sem id (o card mostra a saída dos não identificados)
            fh.write(json.dumps({"tipo": "fim", "visita": v["key"], "veiculo": v.get("veiculo"),
                                 "inicio": v["inicio"], "fim": v["fim"],
                                 **({"zona": v["zona"]} if v.get("zona") else {}),
                                 **({"vaga": v["fechada_por"]} if v.get("fechada_por") else {})}) + "\n")


def _nomes() -> dict[str, str]:
    """V-NNN → "Volkswagen Saveiro, clara": o nome do cadastro (``painel/cadastro.json``, escrito pela rodada)."""
    try:
        d = json.loads((VEIC_DIR / "painel" / "cadastro.json").read_text(encoding="utf-8"))
        return {k: v["nome"] for k, v in (d.get("veiculos") or {}).items() if v.get("nome")}
    except (OSError, ValueError, AttributeError):
        return {}


def _vista(vid: str | None, key: str, direcao: str | None, box, t: float, raw: bytes | None = None,
           zona: str | None = None) -> None:
    """VISTAS: a foto ``key`` (raw, ou o recorte da visita) vira vista do veículo ``vid``."""
    if not (VISTAS and vid):
        return
    v = next((x for x in CADASTRO.reg.veiculos if x.id == vid), None)
    if v is None:
        return
    if raw is None:
        f = CROPS / f"{key}.jpg"
        if not f.exists():
            return
        raw = f.read_bytes()
    if registrar_vista(v, key, direcao, box, t, zona):
        (REFS / f"{key}.jpg").write_bytes(raw)


def _vaga_id(vid: str, key: str, inicio: float, box, desc_json, direcao: str, por: str, evento: str,
             now: float, fim: float | None = None) -> None:
    """VAGA: a observação ``key`` (sem id quando foi lida) ganha o V-NNN pela vaga — uma linha nova
    no veiculos.jsonl com a mesma visita (o card, a página e o sync tomam a última), a visita no
    cadastro e a foto como vista."""
    v = next((x for x in CADASTRO.reg.veiculos if x.id == vid), None)
    if v is None:
        return
    if key not in v.visitas:
        v.visitas.append(key)
    with VEIC_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": now, "visita": key, "inicio": inicio, "box": box, "veiculo": vid, "novo": False,
                             "desfecho": "vaga", "galeria": {}, "desc": desc_json, "lente": VEICULOS_LENTE,
                             **({"dom": VEIC_DOM} if VEIC_DOM else {}), "direcao": direcao,
                             "vaga": {"por": por, "evento": evento}, **({"fim": fim} if fim else {})},
                            ensure_ascii=False) + "\n")
    log(f"{key}: {vid} pela vaga ({por}, {evento[-6:]})")
    if not (desc_json and sem_veiculo(desc_json)):
        _vista(vid, key, direcao, box, inicio)


CADASTRO: Cadastro | None = None
PENDENTES: dict[str, float] = {}       # carro/van visto com < 20 s, ainda em curso
CERCA_FEITAS: dict[str, str | None] = {}   # evento parado na cerca já aprendido → V-NNN (ou None)
REVER: dict[str, dict] = {}            # travessia cuja gravação ainda não existe: tenta nas próximas rodadas
CROP_RUIM: dict[str, bool] = {}        # recorte gravado em crops/ veio de uma observação ignorada/sem veículo
RUINS = ("ignorado", "sem_veiculo")


def recorte_snapshot(eid: str, box, pad: float = 0.5, min_side: int = 120) -> bytes | None:
    """Último recurso quando a GRAVAÇÃO tem buraco no trecho (a iM9 corta o vídeo do principal da
    fixa e mantém o sub-stream — 03/12/2026 07:09 e 16:33): o snapshot LIMPO do próprio evento
    (stream de detecção 640×480, o "stream reserva"), recortado aqui em volta da caixa do evento.
    O ``crop=1`` do Frigate não recorta evento encerrado (devolve o quadro inteiro com a caixa
    desenhada — o homem de bicicleta em primeiro plano às 16:33 viraria "o veículo")."""
    import io
    from PIL import Image
    if not box:
        return None
    im = None
    for ext in ("webp", "png"):                  # 0.16 guarda .webp; versões antigas, .png
        try:
            im = Image.open(io.BytesIO(http_bytes(f"{FRIGATE_URL}/api/events/{eid}/snapshot-clean.{ext}",
                                                  timeout=30))).convert("RGB")
            break
        except Exception:  # noqa: BLE001
            continue
    if im is None:                               # sem snapshot limpo: não arrisca o quadro com a caixa desenhada
        return None
    W, H = im.size
    x, y, w, h = box
    cx, cy = (x + w / 2) * W, (y + h / 2) * H
    hw, hh = max(w * W * (1 + 2 * pad), min_side) / 2, max(h * H * (1 + 2 * pad), min_side) / 2
    c = im.crop((int(max(0, cx - hw)), int(max(0, cy - hh)), int(min(W, cx + hw)), int(min(H, cy + hh))))
    buf = io.BytesIO()
    c.save(buf, "JPEG", quality=92)
    return buf.getvalue()
ULTIMA_TRAVESSIA: dict = {}            # {"fim", "direcao", "veiculo"} da última travessia aprendida


def recortes_travessia(start: float, last: float, box, trilha, pad: float = 0.5):
    """Recortes em alta de um veículo que CRUZA o quadro, em ordem de preferência: os instantes
    em que ele aparece inteiro (canteiro.quadros, o mais perto da câmera primeiro), centrados na
    posição da trilha. Gera (nome, segundos desde o início, atraso, jpeg). v1 = como até
    08/12/2026; v2 (adendo 0011) = só pontos fora das zonas de oclusão e cada quadro buscado em
    ts − atraso medido (o path_data anda atrás da gravação). Gerador: o próximo recorte só é
    buscado se o anterior não serviu."""
    v2 = RECORTE_TRAVESSIA == "v2"
    if v2:
        cands = Q.candidatos_livres(trilha, box, start, last, Q.ZONAS_OCLUSAO.get(VEICULOS_LENTE), n=3)
    else:
        cands = Q.candidatos(trilha, box, start, last, True, n=3)
    for nome, ts in cands:
        pos = Q.posicao(trilha, ts)
        if not pos:
            continue
        dl = atraso_evento(trilha, box, ts, start, last, True, VEICULOS_LENTE) if v2 else 0.0
        raw = recorte_instante(FRIGATE_URL, VEICULOS_LENTE, ts - dl, pos, box, pad=pad)
        if raw is not None:
            yield nome, round(ts - start, 1), dl, raw


def _nota_desc(d) -> dict:
    """Resumo de um recorte descrito: nítido, reconhecível e a nota = o maior dos dois."""
    if d is None:
        return {"nota": -1.0}
    rec = float((d.tracos or {}).get("reconhecivel") or 0.0)
    return {"nitido": round(d.nitido, 2), "reconhecivel": round(rec, 2), "nota": round(max(d.nitido, rec), 2)}


def _vaga_aprender(eid, vis, start, last, box, trilha, direcao, vid, desfecho, desc_json, now):
    """VAGA: a identidade anda entre a vaga e as travessias. Chegada que termina numa vaga ocupada
    a fecha (o carro de antes saiu sem ser visto); chegada lida DEPOIS do carro parado é a dele.
    Saída que começa numa vaga a fecha e troca a identidade com ela — a não ser que os dois já
    tenham ids diferentes. Parada nova: sem id na galeria, herda o da chegada. Devolve (id, desfecho)
    desta observação."""
    ab = CADASTRO.abertas
    if direcao == "chegando":
        ponto = tuple(trilha[-1][0]) if trilha else None
        fechadas, ocupou = ab.chegada(eid, ponto, start, last, vid, desc_json)
        _log_fim(fechadas)
        if ocupou:
            pid = ocupou.get("veiculo")
            if vid is None and pid:
                ocupou["chegada"]["veiculo"] = vid = pid
                desfecho = "vaga"
                _vaga_registrar(vid, eid)
            elif vid and not pid:
                ocupou["veiculo"] = vid
                _vaga_id(vid, ocupou["key"], ocupou["inicio"], ocupou["box"], ocupou.get("desc"), "parado",
                         "chegada", eid, now)
    elif direcao == "saindo":
        ponto = tuple(trilha[0][0]) if trilha else None
        vg, herda = ab.saida(eid, ponto, vid)
        if vg is not None:
            vg["fim"] = max(vg["fim"], start)
            ids = identidade_vaga(vg)
            if herda and vid is None and len(ids) == 1:
                vid, desfecho = next(iter(ids)), "vaga"
                _vaga_registrar(vid, eid)
            elif herda and vid:
                if not vg.get("veiculo"):
                    _vaga_id(vid, vg["key"], vg["inicio"], vg["box"], vg.get("desc"), "parado", "saida", eid, now)
                ch = vg.get("chegada") or {}
                if ch.get("key") and not ch.get("veiculo"):
                    ch["veiculo"] = vid
                    _vaga_id(vid, ch["key"], ch.get("inicio") or ch["fim"], None, ch.get("desc"), "chegando",
                             "saida", eid, now, fim=ch["fim"])
            vg["veiculo"] = vg.get("veiculo") or (vid if herda else None)
            _log_fim([vg])
    elif vis.get("vaga"):
        vis["desc"] = vis.get("desc") or desc_json
        ch = vis.get("chegada") or {}
        if vid is None and ch.get("veiculo"):
            vid, desfecho = ch["veiculo"], "vaga"
            _vaga_registrar(vid, eid)
        elif vid and ch.get("key") and not ch.get("veiculo"):
            ch["veiculo"] = vid
            _vaga_id(vid, ch["key"], ch.get("inicio") or ch["fim"], None, ch.get("desc"), "chegando", "parado",
                     eid, now, fim=ch["fim"])
        vis["veiculo"] = vis.get("veiculo") or vid
    return vid, desfecho


def _vaga_registrar(vid: str, key: str) -> None:
    v = next((x for x in CADASTRO.reg.veiculos if x.id == vid), None)
    if v is not None and key not in v.visitas:
        v.visitas.append(key)


def _fio_da_cerca(eid: str, start: float, now: float, desc) -> tuple[str, str] | str | None:
    """FIO_CERCA: (V-NNN, evento que deu o nome) do carro parado na cerca, pela trilha que terminou
    ali; o motivo (texto) quando a trilha aponta um carro que a foto desmente; None = sem fio."""
    ids = {k: v.id for v in CADASTRO.reg.veiculos if v.camera != DOM_CAMINHAO for k in v.visitas}
    try:
        fio = fio_do_lugar(eventos_do_dia(VEICULOS_LENTE, start), eid, ids, now)
    except Exception as ex:  # noqa: BLE001 — nunca derruba a rodada: sem fio, decide a galeria
        log(f"{eid}: fio do lugar falhou — {ex.__class__.__name__}: {ex}")
        return None
    if fio is None:
        return None
    v = next(x for x in CADASTRO.reg.veiculos if x.id == fio[0])
    motivo = claramente_outro(desc, v.desc)
    if motivo:
        log(f"{eid}: a trilha que terminou aqui era do {v.id} ({fio[1][-6:]}), mas a foto é outra ({motivo})")
        return motivo
    return fio


def aprender(eid, start, last, box, classify, now, direcao=None, trilha=None, tentativa=0,
             zona=None) -> str | None:
    """Uma observação nova de carro/van → recorte em alta + descrição + casamento. Parado: uma
    VISITA (mesmo lugar, ≤ 20 min). Travessia da lente da entrada (``direcao`` chegando |
    saindo): cada uma é uma observação; duas na mesma direção a ≤ TRAVESSIA_GAP_S são o mesmo
    carro (o Frigate às vezes parte uma passagem em dois eventos)."""
    global CADASTRO
    CADASTRO = CADASTRO or Cadastro()
    travessia = trilha is not None           # lente da entrada: recorte pela trilha, sem os 20 s
    fonte_recorte = None
    retentar = None                          # VAGA: observação de uma vaga aberta sem id (não abre visita)
    mais = None                              # v2: os próximos recortes da travessia (se o 1º não serve)
    tentativas: list[dict] = []
    if travessia:
        u = ULTIMA_TRAVESSIA
        if u and u.get("direcao") == direcao and 0 <= start - u["fim"] <= TRAVESSIA_GAP_S and tentativa == 0:
            u["fim"] = max(u["fim"], last)
            return u.get("veiculo")
        if direcao in ("chegando", "saindo"):
            vis, nova = {"key": eid, "veiculo": None}, True
        elif tentativa:                          # já contado como visita na 1ª tentativa
            vis, nova = next((x for x in CADASTRO.abertas.abertas if eid in x["eventos"]),
                             {"key": eid, "veiculo": None}), True
            if vis.get("vaga") and vis["key"] != eid:
                retentar = vis
        else:                                    # parado/passando: o mesmo lugar em ≤ 20 min é a mesma visita
            vis, nova = CADASTRO.abertas.observar(eid, start, last, box, parado=direcao == "parado")
            if not nova and VAGA and vis.get("vaga") and not identidade_vaga(vis) \
                    and vis.get("tentativas", 1) < VAGA_TENTATIVAS:
                vis["tentativas"] = vis.get("tentativas", 1) + 1   # vaga sem id: esta observação tenta de novo
                retentar = vis
            elif not nova:
                CADASTRO.salvar()
                return vis.get("veiculo")
        mais = recortes_travessia(start, last, box, trilha)
        prim = next(mais, None)
        raw = prim[3] if prim else None
        if prim:
            tentativas.append({"q": prim[0], "t": prim[1], "atraso": prim[2]})
        if RECORTE_TRAVESSIA != "v2":
            mais = None
        if raw is None and last - start >= HR_MIN_DUR:
            raw = recorte_alta(FRIGATE_URL, VEICULOS_LENTE, start, last - start, box)
        if raw is None and tentativa < REVER_MAX:   # a gravação do trecho ainda não chegou: próxima rodada
            REVER[eid] = {"start": start, "last": last, "box": box, "direcao": direcao,
                          "trilha": trilha, "n": tentativa}
            return None
        if raw is None:                          # a gravação nunca veio (buraco no vídeo): o snapshot
            raw, fonte_recorte = recorte_snapshot(eid, box), "snapshot"
    else:
        vis, nova = CADASTRO.abertas.observar(eid, start, last, box)
        if not nova:
            CADASTRO.salvar()
            return vis.get("veiculo")
        if zona:
            vis["zona"] = zona
        raw = recorte_alta(FRIGATE_URL, VEICULOS_LENTE, start, last - start, box)
        if raw is None:
            raw, fonte_recorte = recorte_snapshot(eid, box), "snapshot"
    if raw is None:                          # nem gravação nem snapshot: não aprende (só log)
        log(f"{eid}: sem quadro da gravação nem snapshot — visita não aprendida")
        CADASTRO.salvar()
        return None
    podar_crops()
    url_novo = _img_url(raw)
    ans = classify.call(payload_descricao(url_novo, crop=True))      # descrição V2
    desc = Desc.from_answers(ans) if ans else None
    nmin = CADASTRO.reg.nitido_min
    if tentativas:
        tentativas[-1].update(_nota_desc(desc))
    while mais is not None and not recorte_bom(desc, nmin):          # v2: o próximo instante
        prox = next(mais, None)
        if prox is None:
            break
        nome, t_rel, dl, raw2 = prox
        url2 = _img_url(raw2)
        ans2 = classify.call(payload_descricao(url2, crop=True))
        desc2 = Desc.from_answers(ans2) if ans2 else None
        tentativas.append({"q": nome, "t": t_rel, "atraso": dl, **_nota_desc(desc2)})
        if desc2 is not None and (desc is None or recorte_bom(desc2, nmin)
                                  or _nota_desc(desc2)["nota"] > _nota_desc(desc)["nota"]):
            raw, url_novo, desc = raw2, url2, desc2      # fica o melhor recorte visto
    if len(tentativas) > 1:
        log(f"{eid}: recorte da travessia — " + ", ".join(
            f"{x['q']}@{x['t']}s−{x['atraso']}s {x.get('nota')}" for x in tentativas))
    v = Visita(dt.datetime.fromtimestamp(start, TZ).strftime("%Y-%m-%d"), start, last, box, [eid], eid,
               (box[2] * box[3]) if box else 0.0, desc)
    v.dom, v.direcao = zona or VEIC_DOM, direcao
    probs_log: dict = {}
    rigor: dict = {}

    def montar(cands):
        """(id, nome, fotos) de cada candidato com recorte."""
        itens, nomes = [], _nomes() if GALERIA_RIGOR else {}
        for c in cands:
            if VISTAS:                           # 1 do mesmo ponto de vista + 1 do oposto
                rs = refs_ponto_de_vista(c, direcao, box, 1, 1, existe=lambda k: _foto(k) is not None, zona=zona)
                urls = [_img_url(_foto(r).read_bytes()) for r in rs]
            else:
                urls = [_img_url((REFS / f"{r}.jpg").read_bytes()) for r in c.referencias[-2:]
                        if (REFS / f"{r}.jpg").exists()]
            if urls:
                itens.append((c.id, nomes.get(c.id) or apelido_auto(c.desc), urls))
        return itens

    def confirmar(cands):
        """A pergunta rigorosa, nas duas ordens, só quando a galeria já deu um nome."""
        itens = montar(cands)
        ps = []
        for x in (itens, itens[::-1])[:2 if len(itens) > 1 else 1]:
            a = classify.call(payload_galeria(url_novo, x, CONTEXTO_RIGOR, INSTRUCAO_RIGOR), 0.004)
            q = a.get("qual") if a else None
            if q is None or q.refused:
                return False                     # sem resposta, não confirma: fica sem id
            ps.append(dict(q.probabilities))
        rigor["nenhum"] = round(sum(p.get("nenhum") or 0.0 for p in ps) / len(ps), 3)
        log(f"{eid}: pergunta rigorosa — nenhum {rigor['nenhum']:.2f}")
        return rigor["nenhum"] < P_RIGOR

    def galeria(cands):
        """Uma pergunta: a imagem nova é qual dos candidatos (ou nenhum)? Só candidatos com recorte."""
        itens = montar(cands)
        if not itens:
            return {"nenhum": 1.0}           # nenhum candidato comparável no domínio
        a = classify.call(payload_galeria(url_novo, itens), 0.004)
        q = a.get("qual") if a else None
        if q is None or q.refused:
            return None
        probs = dict(q.probabilities)
        if GALERIA_DUPLA and len(itens) > 1:
            b = classify.call(payload_galeria(url_novo, itens[::-1]), 0.004)
            qb = b.get("qual") if b else None
            if qb is None or qb.refused:
                return None                      # sem a 2ª ordem, não decide (fica sem id)
            top = lambda p: ", ".join(f"{k} {v:.2f}" for k, v in sorted(p.items(), key=lambda kv: -(kv[1] or 0))[:2])  # noqa: E731
            log(f"{eid}: galeria nas duas ordens — {top(probs)} | inversa {top(qb.probabilities)}")
            probs = media_ordens(probs, dict(qb.probabilities))
        probs_log.update(sorted(probs.items(), key=lambda kv: -(kv[1] or 0))[:3])
        return probs

    fio = _fio_da_cerca(eid, start, now, desc) if FIO_CERCA and zona == DOM_CERCA and desc \
        and not sem_veiculo(desc) and desc.top("tipo") != "outro" else None
    if isinstance(fio, tuple):                   # FIO_CERCA: o nome vem da trilha — nem pergunta à galeria
        vid, desfecho = fio[0], "vaga"
        _vaga_registrar(vid, eid)
        log(f"{eid}: {vid} pela trilha que terminou neste lugar ({fio[1][-6:]})")
    elif fonte_recorte == "snapshot":
        # 640×480 diz QUE veio um carro, não QUAL: em 03/12/2026 o SUV cinza das 16:33 (208×120 px)
        # casou "V-016 79 %" — a Saveiro. Recorte do snapshot nunca casa nem cria: fica sem
        # identificação (o card mostra; a página semanal decide).
        vid, desfecho = None, ("sem_veiculo" if sem_veiculo(desc) else
                               "ignorado" if desc is None or desc.top("tipo") == "outro" else "indeterminado")
    else:
        # a observação a mais de uma vaga nunca cria veículo: só identifica o que já existe
        # nem o carro da cerca cuja trilha aponta um nome que a foto desmente: fica para o Eduardo
        vid, desfecho = casar_galeria(CADASTRO.reg, v, galeria, P_CONHECIDO, 1.01 if retentar or fio else P_NOVO,
                                      confirmar=confirmar if GALERIA_RIGOR else None) \
            if desc else (None, "indeterminado")
    desc_json = desc.to_json() if desc else None
    if retentar is not None:                 # VAGA: a vaga já tem a sua linha — esta só pode lhe dar o id
        CROPS.joinpath(f"{eid}.jpg").write_bytes(raw)
        if vid:
            retentar["veiculo"] = vid
            _vaga_id(vid, retentar["key"], retentar["inicio"], retentar["box"], retentar.get("desc"), "parado",
                     "galeria", eid, now)
            _vista(vid, eid, "parado", box, start, raw)
            ch = retentar.get("chegada") or {}
            if ch.get("key") and not ch.get("veiculo"):
                ch["veiculo"] = vid
                _vaga_id(vid, ch["key"], ch.get("inicio") or ch["fim"], None, ch.get("desc"), "chegando",
                         "vaga", eid, now, fim=ch["fim"])
        else:
            log(f"{eid}: vaga {retentar['key'][-6:]} segue sem id ({desfecho}, tentativa {retentar['tentativas']})")
        CADASTRO.salvar()
        return vid
    if VAGA and direcao in ("chegando", "saindo", "parado") and fonte_recorte != "snapshot":
        vid, desfecho = _vaga_aprender(eid, vis, start, last, box, trilha, direcao, vid, desfecho, desc_json, now)
    # item 1 (decisão 0011): guarda o recorte de TODA visita — mas uma 2ª observação do MESMO evento
    # (a regra da cerca relê o evento 3 min depois) não grava por cima de um recorte bom: em 03/12/2026
    # 06:38 o pedestre da cerca apagou o carro das 06:35 (visita 819sq4) — o card passou a mostrar o
    # pedestre. Só um recorte bom substitui um ruim; depois de um restart, o que já existe fica.
    crop = CROPS / f"{eid}.jpg"
    if not crop.exists() or (CROP_RUIM.get(eid) and desfecho not in RUINS):
        crop.write_bytes(raw)
        CROP_RUIM[eid] = desfecho in RUINS
        while len(CROP_RUIM) > 500:
            CROP_RUIM.pop(next(iter(CROP_RUIM)))
    else:
        log(f"{eid}: recorte da 1ª observação mantido ({desfecho} agora)")
    if vid and any(eid in x.referencias for x in CADASTRO.reg.veiculos):
        (REFS / f"{eid}.jpg").write_bytes(raw)
    if vid and fonte_recorte != "snapshot" and desfecho not in RUINS and not (desc and sem_veiculo(desc)):
        _vista(vid, eid, direcao, box, start, raw, zona)
    vis["veiculo"] = vid
    if travessia:
        ULTIMA_TRAVESSIA.clear()
        ULTIMA_TRAVESSIA.update({"fim": last, "direcao": direcao, "veiculo": vid})
    novo_veiculo = desfecho == "novo"
    with VEIC_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": now, "visita": eid, "inicio": start, "box": box, "veiculo": vid,
                             "novo": novo_veiculo, "desfecho": desfecho, "galeria": probs_log,
                             **({"rigor": rigor["nenhum"]} if rigor else {}),
                             "desc": desc_json,
                             "lente": VEICULOS_LENTE, **({"dom": v.dom} if v.dom else {}),
                             **({"tentativas": tentativas} if tentativas and RECORTE_TRAVESSIA == "v2" else {}),
                             **({"recorte": fonte_recorte} if fonte_recorte else {}),
                             **({"zona": zona} if zona else {}),
                             **({"vaga": {"por": "trilha", "evento": fio[1]}} if isinstance(fio, tuple) else {}),
                             **({"direcao": direcao} if direcao else {}),
                             **({"fim": last} if travessia else {})}, ensure_ascii=False) + "\n")
    CADASTRO.salvar()
    if novo_veiculo:
        log(f"veículo novo {vid}: {apelido_auto(desc)}")
        if DESCONHECIDOS and not motor_quieto(start):
            t = dt.datetime.fromtimestamp(start, TZ)
            from canteiro.alertas import Mensagem
            m = Mensagem("desconhecido", "grupo",
                         f"🚗 *Veículo não visto antes no canteiro* — {t:%H:%M}\n{apelido_auto(desc)}\n"
                         "_Alerta automático da câmera_", eid)
            try:
                deliver(m, raw)
            except Exception as ex:  # noqa: BLE001
                log(f"aviso de desconhecido falhou: {ex}")
    return vid


# ---------------------------------------------------------------- caminhões no cadastro (adendo 10/12/2026)
CAM_LIDOS: set[str] = set()            # eventos já comparados com o cadastro neste processo


def caminhao_do_evento(motor: Motor, eid, start, last, box, trilha, direcao, cam, raw, classify, now) -> None:
    """O evento abriu um caminhão do dia, ou é a saída de um? Então quem é ele, no cadastro? Só na lente
    da entrada, depois de o alerta ter saído. Um erro aqui nunca derruba a rodada nem um alerta."""
    if not CAMINHOES_CADASTRO or cam != VEICULOS_LENTE or eid in CAM_LIDOS:
        return
    dia = next((t for t in motor.s.get("caminhoes") or [] if t["evento"] == eid), None)
    pend = next((p for p in motor.s.get("saidas_pend") or [] if p["evento"] == eid), None)
    if dia is None and pend is None:
        return
    chegada = pend["caminhao"] if pend and pend["caminhao"] != eid else None
    reg = dia or next((t for t in motor.s.get("caminhoes") or [] if t["evento"] == chegada), {})
    CAM_LIDOS.add(eid)
    try:
        reconhecer_caminhao(eid, start, last, box, trilha, direcao, reg.get("cls"), raw, classify, now, chegada)
    except Exception as ex:  # noqa: BLE001
        log(f"{eid}: cadastro de caminhões falhou — {ex.__class__.__name__}: {ex}")


def _linha_caminhao(k: str) -> dict | None:
    """A linha mais recente da visita ``k`` de um caminhão no veiculos.jsonl."""
    achada = None
    if VEIC_LOG.exists():
        with VEIC_LOG.open(encoding="utf-8") as fh:
            for ln in fh:
                if k in ln and '"caminhao"' in ln:
                    r = json.loads(ln)
                    if r.get("visita") == k and r.get("dom") == DOM_CAMINHAO and not r.get("tipo"):
                        achada = r
    return achada


def reconhecer_caminhao(eid, start, last, box, trilha, direcao, classe, raw, classify, now, chegada=None) -> str | None:
    """O caminhão deste evento é qual dos cadastrados? Recorte da gravação + uma pergunta com as fotos de
    todos (``canteiro.caminhoes``). P ≥ P_CAMINHAO = reconhecido; senão fica sem identificação — o Pi nunca
    cria um caminhão. A saída não é outra visita: fecha a da chegada (linha ``fim``) e, se só ela foi
    reconhecida, dá o id à chegada."""
    global CADASTRO
    CADASTRO = CADASTRO or Cadastro()
    img, fonte = None, "recorte"
    if trilha:
        img = next((r for *_x, r in recortes_travessia(start, last, box, trilha, pad=0.2)), None)
    base = None
    if img is not None:
        ans = classify.call(payload_descricao(_img_url(img), crop=True))
        base = Desc.from_answers(ans) if ans else None
        if base is not None and (base.tracos.get("ha_veiculo") or 0.0) < 0.5:
            img = base = None                    # o recorte errou o caminhão: vale o quadro inteiro do alerta
    if img is None:
        img, fonte = raw, "quadro"
    if img is None:
        log(f"{eid}: caminhão sem quadro — não comparado com o cadastro")
        return None
    url, probs = _img_url(img), {}

    def galeria(cands):
        itens = []
        for v in cands:
            ks = refs_ponto_de_vista(v, direcao, box, 1, CAM.FOTOS_REF - 1, existe=lambda k: _foto(k) is not None)
            if ks:
                itens.append((v.id, [_img_url(_foto(k).read_bytes()) for k in ks]))
        if not itens:
            return None
        a = classify.call(CAM.payload(url, itens), 0.004)
        q = a.get("qual") if a else None
        if q is None or q.refused:
            return None
        probs.update(q.probabilities)
        return probs

    desc = CAM.desc_caminhao(classe, base)
    vis = Visita(dt.datetime.fromtimestamp(start, TZ).strftime("%Y-%m-%d"), start, last, box, [eid], eid, 0.0, desc)
    vid, desfecho = CAM.casar(CADASTRO.reg, vis, galeria, P_CAMINHAO)
    top = dict(sorted(probs.items(), key=lambda kv: -(kv[1] or 0))[:3])
    (CROPS / f"{eid}.jpg").write_bytes(img)
    if vid and fonte == "recorte" and (probs.get(vid) or 0.0) >= CAM.VISTA_P:
        _vista(vid, eid, direcao, box, start, img)
    antes = _linha_caminhao(chegada) if chegada else None
    linhas = []
    if antes is not None:
        dono = antes.get("veiculo") or vid
        if vid and not antes.get("veiculo"):     # só a saída foi reconhecida: a chegada ganha o id
            linhas.append({**antes, "ts": now, "veiculo": vid, "desfecho": desfecho, "por": "saida"})
        elif vid and vid != antes["veiculo"]:
            log(f"{eid}: a saída parece {vid}, a chegada {antes['veiculo']} — vale a chegada")
        linhas.append({"tipo": "fim", "visita": chegada, "veiculo": dono, "inicio": antes["inicio"], "fim": last,
                       "dom": DOM_CAMINHAO, "saida": eid, "galeria": top})
        chave = chegada
    else:
        dono, chave = vid, eid
        linhas.append({"ts": now, "visita": eid, "inicio": start, "fim": last, "box": box, "veiculo": vid, "novo": False,
                       "desfecho": desfecho, "galeria": top, "desc": desc.to_json(), "lente": VEICULOS_LENTE,
                       "dom": DOM_CAMINHAO, "classe": classe, "recorte": fonte,
                       **({"direcao": direcao} if direcao else {})})
    with VEIC_LOG.open("a", encoding="utf-8") as fh:
        for r in linhas:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    v = next((x for x in CADASTRO.reg.veiculos if x.id == dono), None)
    if v is not None and chave not in v.visitas:
        v.visitas.append(chave)
    CADASTRO.salvar()
    log(f"{eid}: caminhão {'reconhecido ' + vid if vid else 'sem identificação'} no cadastro ("
        + ", ".join(f"{k} {(p or 0):.2f}" for k, p in top.items()) + f"; {fonte})")
    return vid


def cerca(e: dict, eid: str, start: float, last: float, classify, now: float) -> bool:
    """Regra "parado na cerca" (pedido Eduardo 01/12/2026): evento da lente da entrada com a caixa
    na faixa da cerca (``na_cerca``) e parado ≥ CERCA_MIN_S → uma visita no domínio ``cerca``
    (recorte em alta da caixa + descrição + galeria só entre carros da cerca). Uma vez por evento;
    o mesmo carro em vários eventos seguidos vira UMA visita (VisitasAbertas, mesmo lugar ≤ 20 min)."""
    if eid in CERCA_FEITAS:                      # segue parado: a visita vai até o fim do evento
        for v in CADASTRO.abertas.abertas if CADASTRO is not None else []:
            if eid in v["eventos"] and last > v["fim"]:
                v["fim"] = last
        return False
    box = (e.get("data") or {}).get("box")
    if not na_cerca(box, CERCA_Y_MAX, CERCA_AREA_MAX) or last - start < CERCA_MIN_S:
        return False
    if e.get("label") not in ("car", "truck", "bus"):
        return False
    CERCA_FEITAS[eid] = aprender(eid, start, last, box, classify, now, zona=DOM_CERCA)
    while len(CERCA_FEITAS) > 200:
        CERCA_FEITAS.pop(next(iter(CERCA_FEITAS)))
    log(f"{eid}: parado na cerca desde {hhmm(start)} → {CERCA_FEITAS[eid] or 'não identificado'}")
    return True


def promover_pedidos(now: float) -> bool:
    """Pedidos da rodada semanal (``promover.json``: ``[{"visita", "destino"?}]``) — visita
    indeterminada que o Eduardo identificou na página vira V-NNN (ou entra no ``destino``). Cada
    promoção grava uma linha da visita COM o id (``desfecho: promovido``): o card e a sincronização
    passam a vê-la como do veículo. ``separar`` = o V-NNN em que a câmera a pôs e que NÃO é ela
    ("Não é este" do cockpit, decisão 0011 adendo (8)): a visita e as fotos dela saem daquele
    veículo, e os dois ficam marcados como já confundidos (``nao_e``). O arquivo some depois de lido."""
    global CADASTRO
    CADASTRO = CADASTRO or Cadastro()
    try:
        pedidos = json.loads(PROMOVER.read_text(encoding="utf-8"))
    except ValueError as ex:
        log(f"promover.json ilegível: {ex}")
        PROMOVER.unlink(missing_ok=True)
        return False
    linhas = {}
    with VEIC_LOG.open(encoding="utf-8") as fh:
        for ln in fh:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if r.get("visita") and r.get("desc") and not r.get("tipo") and (
                    r["visita"] not in linhas or linhas[r["visita"]].get("desfecho") in RUINS):
                linhas[r["visita"]] = r          # a 1ª observação boa da visita (não a da cerca por cima)
    feitos, grupos = [], {}
    with VEIC_LOG.open("a", encoding="utf-8") as fh:
        for p in pedidos:
            k, destino = p.get("visita"), p.get("destino") or grupos.get(p.get("grupo"))
            r, crop = linhas.get(k), CROPS / f"{k}.jpg"
            if p.get("so_foto"):                 # cadastro inicial dos caminhões: a foto da saída da mesma visita
                if destino and crop.exists():
                    _vista(destino, k, p.get("direcao"), None, p["inicio"], crop.read_bytes())
                continue
            if r is None and p.get("desc") and "inicio" in p:      # visita de antes do cadastro: vem no pedido
                r = {x: p[x] for x in ("visita", "inicio", "fim", "desc", "dom", "direcao") if p.get(x) is not None}
            if r is None or not crop.exists():
                log(f"promover {k}: visita sem descrição ou sem recorte — ignorado")
                continue
            if destino and not any(x.id == destino for x in CADASTRO.reg.veiculos):
                log(f"promover {k}: destino {destino} não existe — ignorado")
                continue
            era = p.get("separar")
            if era and era != destino:
                separar(CADASTRO.reg, [k], era)
            v = promover(CADASTRO.reg, k, r["desc"], r.get("dom") or dominio(r["inicio"]), destino)
            if era and era != v.id:
                confundidos(CADASTRO.reg, era, v.id)
                for a in CADASTRO.abertas.abertas:      # ainda no lugar: a visita aberta troca de nome junto
                    if a.get("key") == k and a.get("veiculo"):
                        a["veiculo"] = v.id
            (REFS / f"{k}.jpg").write_bytes(crop.read_bytes())
            if p.get("grupo"):
                grupos[p["grupo"]] = v.id
            if r.get("dom") == DOM_CAMINHAO or era:
                _vista(v.id, k, r.get("direcao"), r.get("box"), r["inicio"], crop.read_bytes(), r.get("zona"))
            fh.write(json.dumps({**r, "ts": now, "veiculo": v.id, "novo": False, "desfecho": "promovido",
                                 **({"destino": destino} if destino else {}),
                                 **({"corrige": era} if era and era != v.id else {})}, ensure_ascii=False) + "\n")
            feitos.append(f"{k[-6:]}→{v.id}")
    CADASTRO.salvar()
    PROMOVER.unlink(missing_ok=True)
    log("promovidos: " + (", ".join(feitos) or "nenhum"))
    return bool(feitos)


def podar_crops() -> None:
    """Uma vez por dia: apaga recortes de visita com mais de CROPS_DIAS (as referências ficam)."""
    hoje = dt.date.today()
    if CADASTRO.podado == hoje:
        return
    CADASTRO.podado = hoje
    limite = time.time() - CROPS_DIAS * 86400
    for f in CROPS.glob("*.jpg"):
        if f.stat().st_mtime < limite:
            f.unlink(missing_ok=True)


def motor_quieto(ts: float) -> bool:
    h = dt.datetime.fromtimestamp(ts, TZ).hour
    return h >= CFG.quiet_from or h < CFG.quiet_to


def heartbeat(ok: bool, err: str | None = None) -> None:
    HEARTBEAT.write_text(json.dumps({"ts": time.time(), "ok": ok, "mode": MODE, "erro": err}),
                         encoding="utf-8")


def selftest() -> int:
    payload = {"model": "gpt-6-luna", "input": "O céu é azul?",
               "questions": [{"type": "predicate", "name": "ok", "instructions": "A frase é uma pergunta?"}]}
    req = urllib.request.Request("https://api.openai.com/v1/decisions", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {OPENAI_API_KEY}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            print("selftest ok:", r.status, json.load(r).get("answers"))
            return 0
    except urllib.error.HTTPError as e:
        print("selftest FALHOU:", e.code, e.read()[:300].decode(errors="replace"))
        return 1


def test_alert(chat: str) -> int:
    evs = frigate_events(time.time() - 7 * 86400)
    evs = [e for e in evs if e.get("has_snapshot", True)]
    if not evs:
        print("nenhum evento de veículo nos últimos 7 dias")
        return 1
    e = max(evs, key=lambda e: e["start_time"])
    raw = snapshot(e["id"])
    t = dt.datetime.fromtimestamp(e["start_time"], TZ)
    send(chat, f"🧪 *Teste do canteiro-alertas* — snapshot do evento {t:%d/%m %H:%M}\n"
               "_Alerta automático da câmera · mensagem de teste_", raw)
    print("enviado a", chat)
    return 0


ARGS = ("--selftest", "--test-alert", "--once")
USO = ("uso: canteiro-alertas.py [--selftest | --test-alert <JID> | --once]\n"
       "sem argumento = o laço de alertas (o serviço); um argumento desconhecido NÃO o inicia.")


def args_invalidos(argv: list[str]) -> list[str]:
    """Argumentos que este script não conhece. Até 18/12/2026 eram ignorados e o script caía
    no laço: um `docker exec … canteiro-alertas.py --help` (16/12) virou um SEGUNDO laço live
    no mesmo container e dobrou os alertas do caminhão de 18/12 no grupo da obra."""
    ruins, pula = [], False
    for a in argv:
        if pula:
            pula = False
        elif a == "--test-alert":
            pula = True
        elif a not in ARGS:
            ruins.append(a)
    return ruins


def trava_instancia():
    """Um laço por STATE_DIR: flock exclusivo em STATE_DIR/lock, solto pelo kernel quando o
    processo morre. Devolve o arquivo aberto (guardar a referência) ou None se já há dono."""
    import fcntl
    f = open(STATE_DIR / "lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    f.write(str(os.getpid()))
    f.flush()
    return f


def main() -> int:
    if "-h" in sys.argv[1:] or "--help" in sys.argv[1:]:
        print(USO)
        return 0
    ruins = args_invalidos(sys.argv[1:])
    if ruins:
        sys.exit(f"argumento desconhecido: {' '.join(ruins)}\n{USO}")
    if "--selftest" in sys.argv:
        return selftest()
    if "--test-alert" in sys.argv:
        i = sys.argv.index("--test-alert")
        if len(sys.argv) <= i + 1:
            sys.exit("--test-alert exige o JID explícito (use o SmokeTests)")
        return test_alert(sys.argv[i + 1])
    if MODE not in ("log", "shadow", "live"):
        sys.exit(f"MODE inválido: {MODE}")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    trava = trava_instancia()   # noqa: F841 — a referência segura o flock enquanto o laço vive
    if trava is None:
        sys.exit(f"já há um canteiro-alertas rodando com STATE_DIR={STATE_DIR} — não inicio um segundo laço")
    motor = Motor(CFG, load_state())
    classify = Classifier()
    log(f"canteiro-alertas MODE={MODE} limiar={CFG.thr} lentes={CAMERAS} perguntas={VERSION} "
        f"quadros={QUADROS} teto_dia={CFG.cap_day} cadastro={('on@' + VEICULOS_LENTE) if APRENDER else 'off'} "
        f"desconhecidos={'on' if DESCONHECIDOS else 'off'} saida={SAIDA_REGRA}/espera {SAIDA_ESPERA_S}s")
    falhas = 0
    first = True
    while True:
        try:
            if one_round(motor, classify, first):
                save_state(motor)
            heartbeat(True)
            first = False
            falhas = 0
        except Exception as ex:  # noqa: BLE001 — Frigate fora, rede: tenta de novo na próxima
            log(f"rodada falhou: {ex}")
            traceback.print_exc()
            heartbeat(False, str(ex)[:300])
            falhas += 1
            if falhas >= SAIDA_CEGO_RODADAS and motor.s.get("saida_pend"):   # 2h: sem ver, a janela não prova nada
                motor.saida_cega(time.time(), "rodadas falhando")
                save_state(motor)
        if "--once" in sys.argv:
            return 0
        time.sleep(POLL_S)


if __name__ == "__main__":
    raise SystemExit(main())
