# im9-encode — read / set the encoder of the canteiro iM9 cameras (Dahua RPC2)

The iM9 (Mibo app: "iM9 M Full Color", firmware 2.800.00IB00N.0.R of 2026-03-18) is a
Dahua/Imou design. Besides RTSP and ONVIF it answers the Dahua web API on `:80`:
`POST /RPC2_Login` (`global.login`, challenge → `MD5(user:random:MD5(user:realm:pass))`),
then `configManager.getConfig` / `setConfig` on `/RPC2` with the session. `Encode` holds,
per channel (0 = PT lens, 1 = fixed lens), `MainFormat` and `ExtraFormat` (codec, size,
fps, GOP, VBR/CBR, bitrate, profile). It shows the real codec of the mains — ONVIF Media1
calls the HEVC mains H264.

Runs ON `ara-raspberrypi2` (the cameras are LAN-only, `192.168.1.x`):

```bash
python3 ~/im9-encode/im9-encode.py get 192.168.1.56 192.168.1.106     # read both
python3 ~/im9-encode/im9-encode.py set 192.168.1.56 1 '{"Compression":"H.264","Profile":"Main"}'
```

- Credentials are read from the relay's live `~/canteiro-relay/mediamtx.yml` (the RTSP URLs
  that already work) — never typed, never guessed. **One login per camera per run**; a
  failed login exits with "stop - do not retry" (about ten refused logins lock the camera).
- `get` also prints SmartEncode, VideoEncodeROI, VideoInMode, VideoInOptions and saves
  `/tmp/encode-<ip>.json`; `set` saves the table before the change as
  `/tmp/encode-<ip>-antes.json` and patches only `MainFormat[0].Video` of that channel.
  Copies of the 2026-12-03 reads are in `~/im9-encode/` on the Pi.
- A codec change is not seen by a relay session already open — reopen the relay path
  (see `../canteiro-quadros/README.md`, experiment of 2026-12-03), and keep the offline
  card of bnu `canteiro-hls` on the same codec.

State on 2026-12-03 (both cameras identical before the experiment): mains H.265 2304×1296
15 fps GOP 60 VBR 1280 kbps, subs H.264 640×480 15 fps GOP 60 VBR 512 kbps, AAC audio,
SmartEncode off, ROI off. Camera 1's fixed main ran H.264 Main 2026-12-03 18:24 → 2026-12-04
12:22 BRT (experiment 1 in `../canteiro-quadros/README.md`, no effect); H.265 again since.
