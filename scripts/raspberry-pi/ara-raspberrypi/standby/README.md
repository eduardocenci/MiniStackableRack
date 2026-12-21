# standby — the spare canteiro Pi (Pi reserva / backup)

`ara-raspberrypi` (first unit, Pi 4 8 GB, 64 GB SD) powered and on the obra LAN **together with**
`ara-raspberrypi2`, running nothing until the main one stops working (pedido Eduardo 2026-12-20).

| Situation | What `ara-standby` does |
|---|---|
| Main Pi answers on `:8554` **and** `:5000`, over the obra LAN or the tailnet | dormant |
| No path answers for 5 min (`DOWN_S`) and this Pi is on the obra LAN | starts the stacks, one line to Casa SmokeTests |
| Main Pi healthy for 10 min (`UP_S`), or this Pi leaves the obra LAN | stops them, one line |

- Tailnet presence is not enough: a Starlink outage takes both Pis off the tailnet, and a Pi can be
  on the tailnet with dead containers.
- After a boot it is always dormant, so a power cut gives the main Pi 5 min to return. For that the
  containers run with `restart=no`; the service raises a crashed one within 5 min.
- It takes over only once the clock is synchronized (a Pi has no RTC; the timelapse would keep a
  shifted schedule). While active it also runs `fleet-image-update` for netoverview every 5 min.
- `ups-monitor` starts only when the EcoFlow USB cable is in this Pi.
- bnu follows the switch through [`canteiro-forwarder`](../../bnu-raspberrypi/docker/canteiro-forwarder/).
- Not covered: power or Starlink failures (shared), `canteiro-enquadra`, and the Wi-Fi presence
  history, which each Pi keeps for itself.

Why this unit was replaced and is healthy: [`../wifi-guard/`](../wifi-guard/).

```bash
ssh eduardocenci@ara-raspberrypi "sudo ara-standby --check"          # what it sees, changes nothing
ssh eduardocenci@ara-raspberrypi "journalctl -u ara-standby -n 30"
```
