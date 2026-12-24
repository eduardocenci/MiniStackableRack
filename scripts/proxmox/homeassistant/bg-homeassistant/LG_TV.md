# TV LG (webOS) da casa bg — só internet, sem antena nem HDMI

TV LG smart (webOS) na casa de bg, ligada **só por Wi-Fi**: não tem antena, cabo
nem aparelho no HDMI. Ao ligar, ela abria em "Sem sinal" ou numa entrada HDMI vazia.
Este guia faz a TV **abrir na tela inicial (apps) ou direto num app** (YouTube,
Netflix, Globoplay…), esconde as entradas inúteis e desliga anúncios.

| | |
|---|---|
| MAC (Wi-Fi) | `60:ab:14:16:ec:a8` (LG Innotek) |
| IP | `10.1.3.145` pelo DHCP do UDR; reserva para `10.1.3.81` a caminho (`scripts/unifi/bg-udr/`) |
| Modelo / webOS | software **05.40.97**, nome na rede `TV_JJC`; menu com barra lateral *Imagem · Som · Canais · Conexão · Geral · Segurança · Acessibilidade* = **webOS 4.x (2018–2019)**, a linha "4.x / 5.0" da tabela abaixo. Número do modelo: *Geral → Sobre esta TV → Informações da TV* (preencher) |
| Home Assistant | **não integrada** (nenhum `media_player` LG/webOS no HA bg em 22/12/2026) |

## Achado de 22/12/2026: a TV estava sem IPv4

Visto do bg-proxmox (`devtool.py lan bg …`), a TV respondia por IPv6 link-local
(`fe80::62ab:14ff:fe16:eca8`), mas o último endereço IPv4 dela era
**`169.254.179.212`**, um endereço que o aparelho dá a si mesmo quando o DHCP falha.
`10.1.3.145` e `10.1.3.81` não respondiam. Sem IPv4, nenhum app funciona.
Correção, na própria TV:
*Configurações → Todas as configurações → Geral → Rede* (nos modelos mais novos,
*Conexão*) *→ Conexão da rede Wi-Fi* → escolha a rede → **Esquecer** (ou
Desconectar) → conecte de novo com a senha. Ou desligue a TV da tomada por 30 s.
Depois, em *Configurações avançadas de Wi-Fi*, o IP deve ser `10.1.3.x`.

## Nesta TV (webOS 4.x), na prática

Foto de 22/12/2026: *Geral → Sobre esta TV*, versão 05.40.97, *Permitir Atualizações
Automáticas* desligado, e a caixa **"Sem Sinal"** por cima de tudo.

- Esta geração **não tem "Tela ao ligar"**: ao ligar a frio ela volta para a
  última entrada, e *Início automático da tela inicial* só põe a barra de apps por
  cima do "Sem Sinal".
- A caixa "Sem Sinal" some com o **botão vermelho/rosa** do controle (*Mostrar/ocultar*).
- O jeito mais fácil de não cair no HDMI: **desligar a TV com um app aberto**
  (YouTube). Com *Quick Start+* ligado, ela volta nesse app. Se ela ficar muitas
  horas desligada ou faltar energia, ela reinicia a frio e volta ao HDMI.
- Para abrir **sempre** num app, só a automação do Home Assistant (seção 5).

## 1. Abrir sempre na tela inicial (ou no último app), nunca no HDMI

O nome do menu mudou ao longo das versões. Procure nesta ordem:

| webOS (ano) | Caminho | O que fazer |
|---|---|---|
| 23, 24, 25 (2023–2025) | *Todas as configurações → Geral → Sistema → Configurações adicionais → Configurações da tela inicial → **Tela ao ligar*** (em inglês: *Power On Screen*) | escolha **Tela inicial**, não "Entrada externa recente" |
| 26 (2026) | *Todas as configurações → Sistema → Configurações adicionais → Configurações da tela inicial* | igual |
| 6.0 / 22 (2021–2022) | *Geral → Sistema → Configurações adicionais → Configurações da tela inicial → **Início automático da tela inicial*** (*Home Auto Launch*) | **ligado** |
| 4.x / 5.0 (2018–2020) | *Geral → Configurações da tela inicial → Início automático da tela inicial* | **ligado** |

- **Quick Start+** (*Geral → Sistema → Configurações adicionais → Quick Start+*;
  nos modelos antigos, *Geral → Quick Start+*): **deixe LIGADO**. No webOS 23–25 a
  LG avisa que "Tela ao ligar" só vale com Quick Start+ ligado. Com ele ligado, a
  TV também volta ao **app que estava aberto** quando foi desligada: se você
  desligar no YouTube, ela liga no YouTube.
- "Tela ao ligar" só vale quando a TV é ligada **pelo controle remoto**; o botão
  físico da TV pode abrir outra tela.
- Se houver *Iniciar com a última entrada* (ou *Ligar na entrada*, *Entrada
  inicial*, em *Geral → Dispositivos* ou *Configurações adicionais*), **desligue**
  ou escolha um app em vez de "Última entrada".

## 2. Esconder TV ao vivo, HDMI e AV e acabar com o "Sem sinal"

- **Renomear e esconder entradas**: botão *Entradas* (ou o ícone de entradas na
  tela inicial) → *Painel inicial* / *Dashboard* → em cada HDMI e AV vazio, segure
  OK (ou ✎ *Editar*) → **Ocultar** (onde não houver essa opção, mova para o fim da
  lista).
- **Tirar os blocos da lista de apps**: na tela inicial, segure OK em *TV ao vivo*,
  *Guia*, *HDMI* → **Mover** para o fim, ou **Excluir**/**Ocultar** quando a
  opção aparecer. Os apps de sistema (TV ao vivo) muitas vezes não podem ser
  excluídos; vão para o fim da fila.
- **Detecção automática de entradas**: *Geral → Dispositivos → Configurações de
  HDMI* (ou *Conexão → Configurações de dispositivo HDMI*) → desligue
  *Detecção automática de entrada* / *SIMPLINK (HDMI-CEC)*; com nada ligado nos
  HDMIs, não há para onde ela trocar sozinha.
- **Sintonia**: não rode *Sintonia automática* (*Canais*); sem canais
  memorizados, *TV ao vivo* fica sem uso. Se a TV insistir em abrir em "TV ao
  vivo", a causa é a seção 1.

## 3. Ordem dos apps

Tela inicial → segure **OK** num app (ou ✎ *Editar lista de apps*, no fim da
fila) → **Mover** para frente. Ordem sugerida: YouTube, Netflix, Globoplay, Prime
Video, Spotify, Disney+, Max. Apps que faltam: **LG Content Store** /
*Apps*. Apague os que não usa (segure OK → *Excluir*).

## 4. Desligar anúncios e recomendações

| Onde | Desligar |
|---|---|
| *Geral → Sistema → Configurações adicionais → Configurações da tela inicial* | **Promoção da tela inicial** (*Home Promotion*: o banner do topo), **Recomendação de conteúdo** |
| *Geral → Sistema → Configurações adicionais* | **Promoção do protetor de tela** (*Screen Saver Promotion*) |
| *Geral → Sistema → Contratos do usuário* (ou *Suporte → Contratos do usuário*) | desmarque *Publicidade baseada em interesses*, *Informações de visualização* (Live Plus / ACR), *Reconhecimento de voz*: só o *Termos de uso* é obrigatório para usar apps |
| *Geral → Sistema → Configurações adicionais → Live Plus* (quando existe) | desligado |

Os anúncios na hora de ligar (vídeo/banner) somem com *Promoção da tela inicial*
desligada; os dos contratos, com os contratos desmarcados.

## 5. Fora dos menus da TV

### Home Assistant (`webostv`): abrir um app ao ligar (**proposta, não instalada**)

O HA bg pode controlar a TV pela integração **LG webOS TV** (`webostv`, porta 3000/3001):

1. A TV com IPv4 fixo (a reserva `10.1.3.81`) e **Ligar via Wi-Fi** ligado
   (*Geral → Dispositivos → Gerenciamento de TV* ou *Conexão → Configurações de
   conexão de dispositivos móveis → Ligar via Wi-Fi*), para o HA conseguir acordá-la.
2. HA → *Configurações → Dispositivos e serviços → Adicionar integração → LG webOS
   TV* → host `10.1.3.81` → **aceitar o pedido na tela da TV** (Eduardo, com o
   controle remoto).
3. Automação de exemplo, para `packages/` (arquivo próprio, ex. `lg_tv.yaml`):

```yaml
automation:
  - id: lg_tv_abre_app_ao_ligar
    alias: TV LG — abre o YouTube ao ligar
    mode: single
    triggers:
      - trigger: state
        entity_id: media_player.lg_webos_tv   # confira o nome depois do pareamento
        from: "off"
        to: "on"
    conditions:
      # só se ela ligou numa entrada (TV ao vivo / HDMI), não se já abriu num app
      - condition: template
        value_template: >
          {{ state_attr('media_player.lg_webos_tv', 'source') in
             ['Live TV', 'TV ao vivo', 'HDMI 1', 'HDMI 2', 'HDMI 3', 'AV'] }}
    actions:
      - delay: "00:00:04"
      - action: media_player.select_source
        target: { entity_id: media_player.lg_webos_tv }
        data: { source: YouTube }
```

Vale a pena só se os menus da seção 1 não resolverem (TV antiga sem "Tela ao
ligar"); com eles, a automação fica redundante.

### LG ThinQ

O app **LG ThinQ** (celular) registra a TV, liga/desliga, abre apps e serve de
controle remoto. Não define o que abrir ao ligar, então não substitui a seção 1.
A integração `lg_thinq` do HA cobre bem os eletrodomésticos; para TV use `webostv`
(local).

## Fontes

- LG Help Library: *How to set the startup screen on your LG TV* (Tela ao ligar, webOS 23–26, condição de Quick Start+):
  <https://www.lg.com/us/support/help-library/how-to-set-the-startup-screen-on-your-lg-tv-CT10000018-20155412183664>
- LG (webOS 5.0, *Home Auto Launch*): <https://www.lg.com/za/support/product-help/CT20230005-20153711389072>
- LG Coreia, *Recomendação de conteúdo* em *Configurações da tela inicial*: <https://www.lge.co.kr/support/solutions-20153339149008>
- Home Assistant, integração LG webOS TV: <https://www.home-assistant.io/integrations/webostv/>

Os rótulos em português variam por modelo e firmware: quando o menu da TV usar
outra palavra, corrija esta página.
