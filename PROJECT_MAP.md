# PROJECT_MAP

## 1) High-level purpose

This project is a local Windows safety-monitoring app that:

1. Receives object detections (bounding boxes) over CoAP.
2. Displays an RTSP stream with overlays.
3. Applies rule-based safety classification (`ppe`, `scaffold`, `count_workers`) from `safety_rules.py`.
4. Shows safety outcomes (`safe/unsafe` + reasons) in a GUI dashboard with event logs.
5. Optionally POSTs JSON alerts to an external safety gateway when outcomes are **unsafe**, with a configurable minimum interval between successful sends.

The current design separates responsibilities:
- `server_dec_4_rcvd_I_sent.py` = backend runtime (CoAP + RTSP + rules + `[EVENT]` / `[ALERT]` emission + optional HTTP alert POST)
- `safety_mode_launcher_gui.py` = desktop dashboard/launcher (mode selection, start/stop, embedded RTSP, events panel)
- `safety_rules.py` = pure rules engine


## 2) Tech stack and libraries

### Python runtime
- Python 3.x (observed `cpython-313` artifacts in `__pycache__`)

### Core libraries
- `aiocoap` for CoAP server resources/endpoints.
- `opencv-python` (`cv2`) for RTSP capture and drawing overlays.
- `numpy` for binary payload decoding and bbox array handling.
- `tkinter` / `ttk` for desktop dashboard UI.
- Windows APIs via `ctypes` for docking OpenCV window into Tk frame.
- Standard libs: `asyncio`, `threading`, `queue`, `argparse`, `subprocess`, `datetime`, `pathlib`, `os`, `sys`, `time`.

### Runtime assumptions
- Target environment: Windows.
- Conda env used by launcher: `npu_cam`.
- CoAP bind currently hardcoded to `192.168.0.241:5688`.
- RTSP source currently hardcoded to `rtsp://192.168.0.3:554/live1.sdp`.


## 3) Current file structure and what each file does

- `server_dec_4_rcvd_I_sent.py`
  - Main backend server.
  - Receives CoAP detections.
  - Parses bbox payload format.
  - Runs safety rules.
  - Draws overlays on RTSP frames.
  - Emits `[EVENT]` lines to stdout and to `safety_dashboard_events.log`.
  - When configured (`SAFETY_ALERT_URL` + `SAFETY_ALERT_API_KEY` and recipient/manager), POSTs unsafe alerts and logs `[ALERT]` lines (`sent`, `failed`, or `cooldown`).
  - Polls `safety_mode_state.txt` (see `--mode-file`) ~every 0.5s for live mode switches.

- `safety_mode_state.txt`
  - UTF-8 file in the project directory: initial mode is written at server startup; external tools or future UI may update it with `ppe`, `scaffold`, or `count_workers` to switch mode without restarting.

- `safety_mode_launcher_gui.py`
  - Dashboard app.
  - Selects safety mode.
  - Starts/stops backend process in `npu_cam`.
  - Docks RTSP window into GUI panel.
  - Tails `safety_dashboard_events.log` and shows lines containing `[EVENT]` or `[ALERT]` in the Events section.

- `safety_rules.py`
  - Rules engine with three modes:
    - `ppe`
    - `scaffold`
    - `count_workers`
  - Input: `dets`, `classes`, `frame_shape`.
  - Output: `(status, reasons, annotations)`.

- `safety_dashboard_events.log`
  - Event file written by backend and tailed by dashboard.
  - Expected lines include timestamp, mode, outcome, and details.

- `README.md`
  - Run instructions, alert env vars, PowerShell examples, payload shape.

- `server_sep_10.py`
  - Older/alternate script used earlier in project history.

- `dashboard.html`
  - Standalone HTML reference (not wired into the Tk launcher runtime).


## 4) Detection and data contracts

## CoAP payload format (in `server_dec_4_rcvd_I_sent.py`)

Payload is parsed as:
- First 4 bytes: little-endian `uint32` = `n_box`.
- Followed by `n_box * 6` little-endian `float32` values.
- Per box row order:
  - `(obj, cat, x0, y0, x1, y1)`

Helper conversion maps this to rules input format:
- `x1 <- x0`, `y1 <- y0`, `x2 <- x1`, `y2 <- y1`
- `conf <- obj`
- `cls_id <- int(cat)`

## Class mapping
Current class-id map in backend:
- 0 cement_truck
- 1 compactor
- 2 dump_truck
- 3 excavator
- 4 grader
- 5 mobile_crane
- 6 tower_crane
- 7 Crane_Hook
- 8 worker
- 9 Hardhat
- 10 Red_Hardhat
- 11 scaffolds
- 12 Lifted Load
- 13 Hook

Rules use the ordered `CLASSES` list derived from this mapping.


## 5) Detailed logic of main functions built in this chat

## A) Backend: `server_dec_4_rcvd_I_sent.py`

### `_parse_runtime_config()`
- CLI args:
  - `--mode` in `{ppe, scaffold, count_workers}`
  - `--max-workers` (optional; used by count mode)
  - `--events-log` path (default: project-local `safety_dashboard_events.log`)
  - `--mode-file` path (default: project-local `safety_mode_state.txt`); startup writes current mode; stream loop polls for changes.
  - Alert-related: `--alert-url`, `--alert-api-key`, `--alert-recipient`, `--alert-manager-name`, `--alert-location`, `--alert-camera-stream`, `--alert-language`, `--alert-interval-sec` (see `SAFETY_ALERT_*` env vars in `README.md`).
- Supports env override with `SAFETY_MODE`.
- Writes resolved events log path to global `EVENTS_LOG_PATH` and mode-state path to `MODE_STATE_PATH`.

### Alert pipeline (`_build_alert_payload`, `_send_alert`)
- If `ALERT_URL` or `ALERT_API_KEY` is missing, `_send_alert` is a no-op (`alert_disabled_missing_url_or_api_key`).
- Payload: `recipient`, `managerName`, `date`, `location`, `violation` (event details string), `cameraStream`; POST with JSON + `x-api-key`.
- On each `[EVENT]` emission path when `outcome=unsafe`, the stream loop checks `ALERT_INTERVAL_SEC` against `last_alert_sent_ts`: sends if cooldown elapsed; on success logs `[ALERT] ... sent` and updates timestamp; on failure logs `failed` without advancing cooldown; if still in cooldown logs `cooldown | remaining=...s`.

### `_load_runtime_mode_from_file()`
- Reads `--mode-file` / `MODE_STATE_PATH`; if content is a valid mode and differs from `SAFETY_MODE`, updates mode and prints `[SERVER] runtime mode switched to: ...`.

### `_try_parse_bbox(data)`
- Validates payload minimum length and expected byte count.
- Rejects huge `n_box` (`_MAX_BOXES`).
- On valid `n_box > 0`, decodes array and pushes to `anno_q` (if queue not full).
- Logs per-box debug lines with class names.

### `stream()`
- Runs in a thread; opens RTSP stream and OpenCV window (`RTSP Stream`).
- Pulls latest decoded bbox array from queue.
- Tracks timing:
  - `last_coap_rx_ts`: last time a new bbox payload was received from queue.
  - `EVENT_LOG_INTERVAL_SEC = 7.0`.
  - `COAP_SILENCE_CLEAR_SEC` (default 15s): clears stale `last_anno`.
  - `COAP_RECENT_FOR_LOG_SEC` (default 15s): event emission allowed only when CoAP recent.
- Each frame:
  - Converts detections to rules format.
  - Calls `classify(...)`.
  - If `last_anno` exists:
    - draws raw CoAP boxes (blue) with class/conf labels.
    - draws safety annotations from rules.
  - Every 7 seconds, emits an event if:
    - `len(dets) > 0`, and
    - last CoAP timestamp is recent (`<= COAP_RECENT_FOR_LOG_SEC`).
  - When that event is emitted and outcome is **unsafe**, may append `[ALERT]` lines and POST to the gateway per cooldown rules above.
- Event format:
  - `[EVENT] YYYY-MM-DD HH:MM:SS | mode=<mode> | outcome=<safe|unsafe> | <details>`
- `_emit_event_line(...)` writes to both stdout and events log file.

### CoAP resources
- `GET /` -> `ok`.
- `POST /` -> probe/accept behavior (`CHANGED`) while attempting bbox parse.
- `GET /ping`, `POST /ping`.
- `POST /anno` and `POST /data`:
  - valid bbox -> `CHANGED`
  - parse failure -> `BAD_REQUEST`


## B) Dashboard: `safety_mode_launcher_gui.py`

### Launch and process model
- `launch_server()`:
  - Clears `safety_dashboard_events.log`.
  - Clears events text widget and prints session header.
  - Resolves conda env python path via `conda info --base` -> `<base>/envs/npu_cam/python.exe`.
  - Starts backend with absolute script path + `--mode` + `--events-log`.
  - Fallback: `conda run -n npu_cam python -u ...` if direct env python path not found.
- `stop_server()`/`on_close()`:
  - Uses `taskkill /T /F` to terminate process tree (prevents orphan RTSP process).

### RTSP docking
- Finds OpenCV window by title `"RTSP Stream"`.
- Re-parents it into `video_host` using Win32 calls:
  - `FindWindowW`, `SetParent`, `SetWindowLongW`.
- Removes caption/frame styles and forces `800x600` embedded size.

### Events display path
- Dashboard does **not trust subprocess stdout** for events (Windows reliability issue).
- `_poll_events_file()` tails `safety_dashboard_events.log` every 300ms.
- Appends lines containing `[EVENT]` **or** `[ALERT]` to events text widget.
- `_pump_logs()` still drains stdout queue to avoid pipe pressure but no longer used for event source.

### Current dashboard layout
- Top: title, mode combobox, Start/Stop buttons, status, PID.
- Middle: fixed-size embedded RTSP viewport (`800x600`).
- Bottom: `Events log` labeled section with large dark text area and scrollbar.
- Window defaults:
  - Geometry `900x980`
  - Minimum `860x860`


## 6) Safety rules summary (`safety_rules.py`)

### `ppe`
- Worker + helmet logic.
- Main reasons:
  - `class_mapping_missing`
  - `missing_helmet`
- Global annotation line contains `safe|unsafe` summary.

### `scaffold`
- Worker helmet check + scaffold context + hook count + vertical overlap checks.
- Reasons can include:
  - `class_mapping_missing`
  - `missing_helmet`
  - `missing_hook`
  - `same_vertical_area`

### `count_workers`
- Counts valid worker boxes (size/conf filtered).
- Optional unsafe threshold with `max_workers`.
- Reason:
  - `too_many_workers`


## 7) Known issues / pending work at handoff

These are the active concerns from the latest chat state and should be validated first in a new session:

1. **User still reports safe events every 7s despite no visible bbox overlays.**
   - Mitigations were added (`last_coap_rx_ts`, stale clear, recent-coap gating).
   - Needs runtime validation in user environment (may still be edge-case with stale queue behavior or timing assumptions).

2. **Overlay/event consistency still needs explicit verification.**
   - Desired behavior: no bbox overlay and no event logs when no CoAP detections are truly arriving.
   - Current code intends this but must be tested with real traffic stop/start.

3. **Potential stale-event confusion from old log file lines.**
   - GUI truncates log at session start, but user should confirm no external process is writing to same file.

4. **`getWindowImageRect` + embedding behavior may vary by OpenCV build / Windows setup.**
   - Current embed is fixed `800x600`; acceptable for now, but dynamic resizing may need another iteration if desired.


## 8) Validation checklist for next chat

Use this as immediate smoke-test sequence:

1. Start `safety_mode_launcher_gui.py`.
2. Select `ppe`, click Start.
3. Confirm RTSP panel appears embedded.
4. With **no CoAP sender running**, verify:
   - no bbox overlays,
   - no new `[EVENT]` lines after initial session text.
5. Start CoAP sender, send valid bbox payloads.
6. Verify:
   - bbox overlays appear,
   - `[EVENT] ... outcome=...` appears every ~7s,
   - details match on-stream banner.
7. Stop CoAP sender and wait >15s.
8. Verify overlays clear and event emission stops.


## 9) Useful runtime knobs

Environment variables supported by backend stream loop:
- `COAP_SILENCE_CLEAR_SEC` (default `15`)
- `COAP_RECENT_FOR_LOG_SEC` (default `15`)

Alert gateway (optional; see `README.md` for full list):
- `SAFETY_ALERT_URL`, `SAFETY_ALERT_API_KEY`, `SAFETY_ALERT_RECIPIENT`, `SAFETY_ALERT_MANAGER_NAME`
- `SAFETY_ALERT_LOCATION`, `SAFETY_ALERT_CAMERA_STREAM`, `SAFETY_ALERT_INTERVAL_SEC`, `SAFETY_ALERT_LANGUAGE`

Example (PowerShell before launch):
- `$env:COAP_SILENCE_CLEAR_SEC = "20"`
- `$env:COAP_RECENT_FOR_LOG_SEC = "20"`


## 10) Current run entrypoints

- Dashboard:
  - `python safety_mode_launcher_gui.py`

- Direct backend (without dashboard):
  - `python server_dec_4_rcvd_I_sent.py --mode ppe`
  - Optional:
    - `--max-workers <n>`
    - `--events-log <path>`
    - `--mode-file <path>`
    - `--alert-url`, `--alert-api-key`, `--alert-recipient`, `--alert-manager-name`, and other `--alert-*` flags (or equivalent `SAFETY_ALERT_*` env vars)


## 11) Notes for future refactor

- Consider moving event-gating state machine into dedicated helper for testability.
- Consider structured event JSON logs instead of free-text `[EVENT]`.
- Consider replacing OpenCV-window docking with in-process frame rendering in Tk canvas (less Win32 fragility).
- If multi-operator or remote usage is needed, migrate to web dashboard (HTML frontend + Python websocket backend).

