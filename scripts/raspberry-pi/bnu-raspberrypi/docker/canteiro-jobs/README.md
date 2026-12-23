# canteiro-jobs — the canteiro WhatsApp jobs as Docker containers

One shared image (`canteiro-jobs:local`), three containers — migrated from
systemd timers on 2026-08-29 (decisão Eduardo):

| Container | Schedule | What it does |
|---|---|---|
| `canteiro-watchdog` | 60 s loop (shell loop, script stays a oneshot) | WhatsApp alert with the last cached frame (the mosaic `[fixed lens \| PT lens]` since 2026-11-14) when the ARA canteiro relay drops; recovery message when it returns. Also auto-heals the /live HLS wedge: relay up + muxer crash-looping → restarts go2rtc then canteiro-hls via the mounted docker socket (`group_add` 984 = host `docker` group), notes to the SmokeTests group (`HEAL_JID`) |
| `canteiro-presenca` | supercronic, daily 20:00 America/Sao_Paulo | "who was at the obra today" report from ara netoverview `/api/presence` |
| `canteiro-sunset-compare` | supercronic, daily 20:10 America/Sao_Paulo (Dia Mon–Fri, Semana Fridays, Mês day 25) | before/after sunset grid, 2×3 since 2026-11-28 (2×2 from 2026-11-14) — row 1 baseline, row 2 today, columns `lentefixa \| posicao1 \| lentefixa2` (third = fixed lens of camera 2, optional) (rclone ⇄ Drive, PIL), archived to Drive + sent to WhatsApp. **Paused 23/12/2026 → 04/01/2027** (year-end stop; date guard in `crontab-sunset-compare`, mounted from `~/canteiro-jobs/`) |
| `canteiro-alertas` | 15 s polling loop | Truck alerts: Frigate vehicle events ≥ 10 s → OpenAI Decisions API → one alert per truck (snapshot + caption) to the WhatsApp obra group "Cenci Céu Azul Casa-Hangar" (since 2026-10-13; "Casa Céu Azul" before); `MODE` log/shadow/live. Added 2026-10-09 — see [`../../canteiro-alertas/`](../../canteiro-alertas/) (home-ara decision 0010) |
| `canteiro-diario` | supercronic, Mon–Fri 20:15 collect · every 10 min 20:50→23:50 publish · every day 00:40 veiculos | Diário de Obra ARA: evidence pack → Drive (Frigate, timelapse, Wi-Fi, tags, plan, WhatsApp); after the cloud routine writes `diario.json`, renders the one-pager (Chromium), sends the JPG to the group and prints on the BNU HP (host CUPS socket). Since 2026-12-10 also keeps full-resolution photos of every vehicle of the day in the private Drive folder `CeuAzulInterno/Veiculos` (script, crontab and `canteiro/` mounted from `~/canteiro-jobs/`). Added 2026-09-09 — see [`../../canteiro-diario/`](../../canteiro-diario/) |
| `canteiro-painel` | 60 s loop + HTTP `:8557` | Live data band under the canteiro mosaic (Wi-Fi devices · gate tags · titles falling due · deliveries · week plan) → PNG 1920×720 for the TV output and the `/live` page; script mounted from `~/canteiro-jobs/` since 2026-12-21 (deploy = push + recreate, no build). Added 2026-11-15 — see [`../../canteiro-painel/`](../../canteiro-painel/) |

The scripts themselves stay authoritative in their sibling folders
([`../../canteiro-watchdog/`](../../canteiro-watchdog/),
[`../../canteiro-presenca/`](../../canteiro-presenca/),
[`../../canteiro-sunset-compare/`](../../canteiro-sunset-compare/)) — this
folder is only the container packaging.

## Live layout on the Pi (`~/canteiro-jobs/`)

```
~/canteiro-jobs/
├── Dockerfile, compose.yml, crontab-presenca, crontab-sunset-compare  (from here)
├── canteiro-watchdog.py, canteiro-presenca.py, canteiro-sunset-compare.py  (from the script folders)
└── env/canteiro-{watchdog,presenca,sunset-compare}.env   (live env — NOT in git;
    moved from /etc/canteiro-*.env at migration, chmod 600)
```

State: the watchdog bind-mounts the same `/var/lib/canteiro-watchdog` the
systemd unit used (state.json + lastframe.jpg) — no re-seed on migration or
rollback. sunset-compare mounts `~/.config/rclone` rw (token refresh writes
back; container runs as uid 1000 so ownership never flips).

## Deploy (from this repo)

```bash
# copy packaging + scripts into the build context on the Pi
for f in docker/canteiro-jobs/{Dockerfile,compose.yml,crontab-presenca,crontab-sunset-compare} \
         canteiro-watchdog/canteiro-watchdog.py canteiro-presenca/canteiro-presenca.py \
         canteiro-sunset-compare/canteiro-sunset-compare.py; do
  MSYS_NO_PATHCONV=1 python scripts/devtool.py push bnu-raspberrypi \
    "scripts/raspberry-pi/bnu-raspberrypi/$f" "canteiro-jobs/$(basename $f)"
done
python scripts/devtool.py run bnu-raspberrypi \
  "cd ~/canteiro-jobs && docker compose build && docker compose up -d"
```

`canteiro-alertas` also needs its script and the home-ara `canteiro/` package
(authoritative in `homes/ara/canteiro/`, copied — never edited — here), and its
state dir once (`sudo install -d -o 1000 -g 1000 /var/lib/canteiro-alertas`):

```bash
MSYS_NO_PATHCONV=1 python scripts/devtool.py push bnu-raspberrypi \
  scripts/raspberry-pi/bnu-raspberrypi/canteiro-alertas/canteiro-alertas.py canteiro-jobs/canteiro-alertas.py
for f in __init__ alertas decisions questions metrics datasets config veiculos; do
  MSYS_NO_PATHCONV=1 python scripts/devtool.py push bnu-raspberrypi \
    "homes/ara/canteiro/$f.py" "canteiro-jobs/canteiro/$f.py"
done
```

Last rebuild: 2026-11-14 ~09:49 BRT (mosaic change — `pilar_align.py` left
the image; all containers of this compose recreated; backups of the
previous files in `~/canteiro-jobs/bak-20261114/`).

Not yet on the 5-min DockerHub pull cron — the image is built locally on the
Pi. TODO: GitHub Actions in this repo → `cenci/canteiro-jobs:latest` →
switch `image:` and add the cron line (then deploy = git push, like
netoverview/globalnet).

## Test (SmokeTests group ONLY — never the family/timelapse groups)

```bash
python scripts/devtool.py run bnu-raspberrypi "docker exec canteiro-watchdog python3 /app/canteiro-watchdog.py --test-alert 120363410899542847@g.us"
python scripts/devtool.py run bnu-raspberrypi "docker exec canteiro-presenca python3 /app/canteiro-presenca.py --test"
python scripts/devtool.py run bnu-raspberrypi "docker exec canteiro-sunset-compare python3 /app/canteiro-sunset-compare.py --test"
```

`--heal-now` (watchdog) restarts go2rtc + canteiro-hls for real and notes to
`HEAL_JID` (SmokeTests) — it is the /live wedge remedy as a command, safe to
run any time at the cost of ~5 s of Frigate reconnect.

(`--test`/`--test-alert` default to the SmokeTests `TEST_JID` for presenca and
sunset-compare, but the watchdog's flag defaults to the REAL group — always
pass the SmokeTests JID explicitly there.)

## Rollback

The old unit files stay on the Pi, disabled, for one wave:
`docker compose stop <name>` + `sudo systemctl enable --now <name>.timer`
(watchdog/presenca/sunset-compare). The watchdog state dir is shared, so no
state surgery is needed in either direction.

## Relógio de boot sem RTC × supercronic (lição 03/09/2026)

O Pi não tem RTC: no boot o relógio nasce atrasado e o NTP corrige minutos
depois. O supercronic dorme por **duração fixa** calculada na partida, então
o salto do relógio desloca todos os agendamentos — em 03/09 o bnu rebootou,
o relógio saltou +59 min, o `presenca` das 20:00 disparou às 20:59 (e falhou
por DNS transitório) e a grade das 20:10 iria sair duplicada às 21:09.
Proteção: [`canteiro-jobs-clock-resync.service`](canteiro-jobs-clock-resync.service)
(host, `/etc/systemd/system/`) espera `time-sync.target` real
(`systemd-time-wait-sync` habilitado) e faz `docker compose restart` dos
três containers, que recalculam a agenda com o relógio certo. Sintoma para
reconhecer: linhas `msg=starting … job.schedule="0 20 * * *"` com timestamp
longe do horário do crontab. `PYTHONUNBUFFERED=1` no compose faz os prints
dos jobs aparecerem em tempo real no `docker logs`.
