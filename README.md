# Safety CoAP + RTSP monitor

Local Windows stack: CoAP detections from a camera edge device, RTSP video with overlays, rule-based `safe` / `unsafe` classification, optional POST alerts to a safety gateway, and a Tk launcher that embeds the OpenCV window and tails a shared events log.

---

## Environment

- **Python**: use the `npu_cam` conda env (see `safety_mode_launcher_gui.py`); the server needs `aiocoap`, OpenCV, NumPy, and project modules.
- **Repo secrets**: do **not** commit API keys or real phone numbers. `.env` is listed in `.gitignore`; prefer shell env vars or CI secrets. If a key was ever committed, rotate it and scrub history before publishing.

---

## Run order (typical)

1. Start the dashboard (recommended):

   ```text
   python safety_mode_launcher_gui.py
   ```

2. Choose a mode (`ppe`, `scaffold`, `count_workers`), click **Start** (starts `server_dec_4_rcvd_I_sent.py` in `npu_cam`).

3. When the RTSP panel appears, start the CoAP sender from the camera CLI (example host from project notes):

   ```text
   ./coap_client_260107 192.168.0.241
   ```

4. Direct server (no GUI), after activating `npu_cam`:

   ```text
   python server_dec_4_rcvd_I_sent.py --mode ppe
   ```

---

## Legacy / lab notes (unchanged behavior)

- Older flow referenced `server_sep_10.py` and `coap_client_sep_10.out` on another machine.
- Binding and RTSP URLs are still fixed in `server_dec_4_rcvd_I_sent.py` (CoAP bind, RTSP source); adjust there if your network differs.

---

## Kakao / safety gateway alerts (optional POST)

When classification is **unsafe** and an `[EVENT]` line is emitted (same gating as events: recent CoAP, `len(dets) > 0`, ~7s tick), the server may POST JSON to your gateway. **At most one successful alert every `SAFETY_ALERT_INTERVAL_SEC` seconds** (default **180**) while unsafe persists; failed sends do not advance the cooldown. Logs: **`[ALERT] ... | sent | ...`**, **`failed | ...`**, or **`cooldown | remaining=...s`** (also written to `safety_dashboard_events.log`).

### Required to enable alerts

Set **all** of:

| Variable | Role |
|----------|------|
| `SAFETY_ALERT_URL` | Full POST URL (include language path segment if your API uses it, e.g. `.../api/v1/safety-alerts/en`). |
| `SAFETY_ALERT_API_KEY` | Sent as header `x-api-key`. |
| `SAFETY_ALERT_RECIPIENT` | Payload `recipient` (e.g. phone). |
| `SAFETY_ALERT_MANAGER_NAME` | Payload `managerName`. |

### Optional

| Variable | Default / notes |
|----------|-----------------|
| `SAFETY_ALERT_LOCATION` | Location string; empty if unset. |
| `SAFETY_ALERT_CAMERA_STREAM` | Camera label; empty if unset. |
| `SAFETY_ALERT_INTERVAL_SEC` | `180` (minimum seconds between **successful** alert sends while unsafe). |
| `SAFETY_ALERT_LANGUAGE` | `en`; parsed for CLI/env consistency (put the real locale in `SAFETY_ALERT_URL` if required). |

Equivalent CLI flags: `--alert-url`, `--alert-api-key`, `--alert-recipient`, `--alert-manager-name`, `--alert-location`, `--alert-camera-stream`, `--alert-interval-sec`, `--alert-language`.

### PowerShell example

Use real values; **do not wrap secrets in `<` `>`** (those characters must not appear inside the assigned string).

```powershell
$env:SAFETY_ALERT_URL = "https://api.example.com/api/v1/safety-alerts/en"
$env:SAFETY_ALERT_API_KEY = "paste-key-here"
$env:SAFETY_ALERT_RECIPIENT = "+821012345678"
$env:SAFETY_ALERT_MANAGER_NAME = "Site Manager"
$env:SAFETY_ALERT_LOCATION = "contilab office"
$env:SAFETY_ALERT_CAMERA_STREAM = "contilab umraiz desk"
python server_dec_4_rcvd_I_sent.py --mode ppe
```

If you start the dashboard from the **same** PowerShell session after setting `$env:...`, the child server inherits those variables.

### Payload shape

```json
{
  "recipient": "...",
  "managerName": "...",
  "date": "dd Mon YYYY HH:MM:SS",
  "location": "...",
  "violation": "...",
  "cameraStream": "..."
}
```

Headers: `Content-Type: application/json`, `x-api-key: <same as SAFETY_ALERT_API_KEY>`.

---

## Related files

- `safety_dashboard_events.log` — `[EVENT]` and `[ALERT]` lines for the dashboard.
- `safety_mode_state.txt` — written at startup with the active mode; server polls periodically for runtime mode changes (`ppe` / `scaffold` / `count_workers`).

See **PROJECT_MAP.md** for architecture and function-level detail.
