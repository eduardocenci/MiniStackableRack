# canteiro-forwarder — one address for the canteiro Pi, main or standby

haproxy container on `bnu-raspberrypi` (since 2026-12-20). The bnu consumers of the obra
(câmera ao vivo, alertas de caminhão, presença no Wi-Fi, painel, diário, vigia da obra vazia)
connect here; it sends them to `ara-raspberrypi2` (principal) or, when that one does not answer,
to the standby `ara-raspberrypi` (Pi reserva / backup do canteiro).

| Port on bnu-raspberrypi | Canteiro service | Consumers |
|---|---|---|
| `127.0.0.1:18554` | canteiro-relay `:8554` (RTSP) | canteiro-hls, go2rtc (→ Frigate, canteiro-alertas, `/live`, TV) |
| `:15000` | netoverview `:5000` | canteiro-vigia, -painel, -diario, -presenca |
| `:18795` | ups-monitor `:8795` (nobreak) | canteiro-painel |
| `:18796` | canteiro-relay-vigia `:8796` (antena) | canteiro-painel |
| `127.0.0.1:19000` | router-proxy `:9000` | canteiro-vigia |
| `:19200` | starlink-proxy `:9200` | none yet |
| `:18404` | `/health` (the forwarder), `/stats;csv` (which Pi answers) | — |

- Main lost: 3 failed checks, 20 s apart. Main back: connections return to it at once.
- **Never point an "is the canteiro up?" TCP test here**: a forwarder accepts the connection
  even with both Pis down. `canteiro-watchdog` (`ARA_HOST`) and the panel's outage record
  (`LINK_HOSTS`) test the two Pis directly.
- Not covered: `canteiro-enquadra` (camera moves over SSH) still goes to `ara-raspberrypi2`.

```bash
curl -s 'http://bnu-raspberrypi:18404/stats;csv' | cut -d, -f1,2,18     # who is UP
docker logs canteiro-forwarder --tail 30                                 # every switch
```

## Rehearse

`rehearse_failover.py` runs the real config against two fake Pis in an isolated container: replace
the two tailnet IPs by `127.0.0.2` / `127.0.0.3` and the check interval by `1s`, start haproxy
with `--network none`, then run the script in `--network container:<it>`.
