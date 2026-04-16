import asyncio
import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib import error as urlerror
from urllib import request as urlrequest
import numpy as np
from aiocoap import resource, Message, Context
from aiocoap.numbers.codes import CHANGED, BAD_REQUEST

import cv2
import queue
import threading

from safety_rules import RuleConfig, classify

PORT = 5688
_FLOATS_PER_BOX = 6
_MAX_BOXES = 10_000

CLASS_ID_TO_NAME = {
    0: "cement_truck",
    1: "compactor",
    2: "dump_truck",
    3: "excavator",
    4: "grader",
    5: "mobile_crane",
    6: "tower_crane",
    7: "Crane_Hook",
    8: "worker",
    9: "Hardhat",
    10: "Red_Hardhat",
    11: "scaffolds",
    12: "Lifted Load",
    13: "Hook",
}


def _class_name(cat) -> str:
    i = int(cat)
    return CLASS_ID_TO_NAME.get(i, str(i))


# Index i = class id i; must match detector / CoAP payload (same names as safety_rules expects).
CLASSES = [CLASS_ID_TO_NAME[i] for i in range(14)]
VALID_MODES = {"ppe", "scaffold", "count_workers"}

SAFETY_MODE = "scaffold"
RULE_CFG = RuleConfig()
ALERT_URL = ""
ALERT_API_KEY = ""
ALERT_RECIPIENT = ""
ALERT_MANAGER_NAME = ""
ALERT_LOCATION = ""
ALERT_CAMERA_STREAM = ""
ALERT_LANGUAGE = "en"
ALERT_INTERVAL_SEC = 180.0

# Written by stream(); dashboard tails this file (stdout piped from GUI is unreliable on Windows).
EVENTS_LOG_PATH = ""
MODE_STATE_PATH = ""

anno_q = queue.Queue(maxsize=5)


def _emit_event_line(line: str) -> None:
    """Print and append to events log file so the Tk dashboard can poll the file."""
    print(line, flush=True)
    if not EVENTS_LOG_PATH:
        return
    try:
        with open(EVENTS_LOG_PATH, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
            f.flush()
    except OSError:
        pass


def _build_alert_payload(violation: str) -> dict:
    return {
        "recipient": ALERT_RECIPIENT,
        "managerName": ALERT_MANAGER_NAME,
        "date": datetime.now().strftime("%d %b %Y %H:%M:%S"),
        "location": ALERT_LOCATION,
        "violation": violation,
        "cameraStream": ALERT_CAMERA_STREAM,
    }


def _send_alert(payload: dict) -> tuple[bool, str]:
    if not ALERT_URL or not ALERT_API_KEY:
        return False, "alert_disabled_missing_url_or_api_key"
    body = json.dumps(payload).encode("utf-8")
    req = urlrequest.Request(
        ALERT_URL,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-api-key": ALERT_API_KEY,
        },
    )
    try:
        with urlrequest.urlopen(req, timeout=10) as resp:
            txt = resp.read(256).decode("utf-8", errors="replace").strip()
            return True, f"http={resp.status} body={txt[:180]}"
    except urlerror.HTTPError as e:
        detail = e.read(256).decode("utf-8", errors="replace").strip()
        return False, f"http_error={e.code} body={detail[:180]}"
    except (urlerror.URLError, TimeoutError, OSError) as e:
        return False, f"request_error={e}"


def _load_runtime_mode_from_file() -> bool:
    """Update SAFETY_MODE from MODE_STATE_PATH if file has a valid mode."""
    global SAFETY_MODE
    if not MODE_STATE_PATH:
        return False
    try:
        txt = Path(MODE_STATE_PATH).read_text(encoding="utf-8").strip().lower()
    except OSError:
        return False
    if txt in VALID_MODES and txt != SAFETY_MODE:
        SAFETY_MODE = txt
        print(f"[SERVER] runtime mode switched to: {SAFETY_MODE}", flush=True)
        return True
    return False


def _anno_to_dets(anno: np.ndarray):
    """Map wire rows (obj, cat, x0, y0, x1, y1) to safety_rules Det dicts."""
    out = []
    for row in anno:
        obj, cat, x0, y0, x1, y1 = row
        out.append({
            "x1": float(x0),
            "y1": float(y0),
            "x2": float(x1),
            "y2": float(y1),
            "conf": float(obj),
            "cls_id": int(cat),
        })
    return out


def _draw_safety_annotations(frame, annotations):
    """Draw classify() annotations (boxes + text; x1<0 => banner lines)."""
    h, w = frame.shape[:2]
    banner_y = 22
    line_step = 22
    for ann in annotations:
        x1 = int(ann["x1"])
        y1 = int(ann["y1"])
        x2 = int(ann["x2"])
        y2 = int(ann["y2"])
        text = str(ann["text"])
        color = tuple(int(c) for c in ann["color"])
        thickness = int(ann.get("thickness", 2))
        if x1 < 0:
            cv2.putText(
                frame, text, (8, min(h - 4, banner_y)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, thickness,
            )
            banner_y += line_step
            continue
        x1c = max(0, min(w - 1, x1))
        y1c = max(0, min(h - 1, y1))
        x2c = max(0, min(w - 1, x2))
        y2c = max(0, min(h - 1, y2))
        pt1 = (min(x1c, x2c), min(y1c, y2c))
        pt2 = (max(x1c, x2c), max(y1c, y2c))
        cv2.rectangle(frame, pt1, pt2, color, thickness)
        ty = max(0, pt1[1] - 6)
        cv2.putText(
            frame, text, (pt1[0], ty),
            cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, max(1, thickness),
        )


def _draw_raw_detections(frame, anno: np.ndarray):
    """Always draw incoming CoAP boxes so payload visibility is never lost."""
    h, w = frame.shape[:2]
    for obj, cat, x0, y0, x1, y1 in anno:
        px0 = max(0, min(w - 1, int(x0)))
        py0 = max(0, min(h - 1, int(y0)))
        px1 = max(0, min(w - 1, int(x1)))
        py1 = max(0, min(h - 1, int(y1)))
        pt1 = (min(px0, px1), min(py0, py1))
        pt2 = (max(px0, px1), max(py0, py1))
        cv2.rectangle(frame, pt1, pt2, (255, 0, 0), 2)
        label = f"{_class_name(cat)} {int(float(obj) * 100)}%"
        text_pos = (pt1[0], min(h - 1, pt2[1] + 20))
        cv2.putText(
            frame, label, text_pos,
            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2,
        )


def _parse_runtime_config():
    global SAFETY_MODE, EVENTS_LOG_PATH, MODE_STATE_PATH
    global ALERT_URL, ALERT_API_KEY, ALERT_RECIPIENT, ALERT_MANAGER_NAME
    global ALERT_LOCATION, ALERT_CAMERA_STREAM, ALERT_LANGUAGE, ALERT_INTERVAL_SEC
    _default_events = Path(__file__).resolve().parent / "safety_dashboard_events.log"
    _default_mode_state = Path(__file__).resolve().parent / "safety_mode_state.txt"
    parser = argparse.ArgumentParser(description="CoAP + RTSP safety-rule server")
    parser.add_argument(
        "--mode",
        choices=sorted(VALID_MODES),
        default=None,
        help="Safety mode: ppe, scaffold, or count_workers",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=None,
        help="Optional max worker count for count_workers mode",
    )
    parser.add_argument(
        "--events-log",
        default=str(_default_events),
        help="Append each [EVENT] line to this UTF-8 file (dashboard reads it).",
    )
    parser.add_argument(
        "--mode-file",
        default=str(_default_mode_state),
        help="UTF-8 file polled at runtime for mode value (ppe/scaffold/count_workers).",
    )
    parser.add_argument(
        "--alert-url",
        default=os.environ.get("SAFETY_ALERT_URL", "").strip(),
        help="Alert gateway URL (example: .../api/v1/safety-alerts/en).",
    )
    parser.add_argument(
        "--alert-api-key",
        default=os.environ.get("SAFETY_ALERT_API_KEY", "").strip(),
        help="API key for alert gateway x-api-key header.",
    )
    parser.add_argument(
        "--alert-recipient",
        default=os.environ.get("SAFETY_ALERT_RECIPIENT", "").strip(),
        help="Alert recipient phone number.",
    )
    parser.add_argument(
        "--alert-manager-name",
        default=os.environ.get("SAFETY_ALERT_MANAGER_NAME", "").strip(),
        help="Manager name field in payload.",
    )
    parser.add_argument(
        "--alert-location",
        default=os.environ.get("SAFETY_ALERT_LOCATION", ALERT_LOCATION).strip(),
        help="Location field in payload.",
    )
    parser.add_argument(
        "--alert-camera-stream",
        default=os.environ.get("SAFETY_ALERT_CAMERA_STREAM", ALERT_CAMERA_STREAM).strip(),
        help="Camera stream label field in payload.",
    )
    parser.add_argument(
        "--alert-language",
        default=os.environ.get("SAFETY_ALERT_LANGUAGE", "en").strip().lower(),
        help="Language segment used for endpoint convention tracking (e.g., en).",
    )
    parser.add_argument(
        "--alert-interval-sec",
        type=float,
        default=float(os.environ.get("SAFETY_ALERT_INTERVAL_SEC", "180")),
        help="Minimum seconds between unsafe alerts while unsafe persists.",
    )
    args = parser.parse_args()

    env_mode = os.environ.get("SAFETY_MODE", "").strip().lower()
    cli_mode = (args.mode or "").strip().lower()
    selected = cli_mode or env_mode or SAFETY_MODE
    if selected not in VALID_MODES:
        raise ValueError(
            f"Unsupported safety mode '{selected}'. Use one of: {', '.join(sorted(VALID_MODES))}"
        )
    SAFETY_MODE = selected
    if args.max_workers is not None:
        RULE_CFG.max_workers = args.max_workers
    EVENTS_LOG_PATH = os.path.abspath(args.events_log) if args.events_log else ""
    MODE_STATE_PATH = os.path.abspath(args.mode_file) if args.mode_file else ""
    ALERT_URL = args.alert_url
    ALERT_API_KEY = args.alert_api_key
    ALERT_RECIPIENT = args.alert_recipient
    ALERT_MANAGER_NAME = args.alert_manager_name
    ALERT_LOCATION = args.alert_location or ALERT_LOCATION
    ALERT_CAMERA_STREAM = args.alert_camera_stream or ALERT_CAMERA_STREAM
    ALERT_LANGUAGE = args.alert_language or "en"
    ALERT_INTERVAL_SEC = max(1.0, float(args.alert_interval_sec))
    if MODE_STATE_PATH:
        try:
            Path(MODE_STATE_PATH).write_text(SAFETY_MODE + "\n", encoding="utf-8")
        except OSError:
            pass


def _bbox_need_bytes(n_box: int) -> int:
    return 4 + n_box * _FLOATS_PER_BOX * 4


def _try_parse_bbox(data: bytes):
    """Returns (parsed_ok, note). If parsed_ok, boxes were queued when n_box > 0."""
    if len(data) < 4:
        return False, "too_short"
    n_box = int(np.frombuffer(data[:4], dtype="<u4", count=1)[0])
    need = _bbox_need_bytes(n_box)
    if n_box > _MAX_BOXES:
        return False, f"n_box>{_MAX_BOXES}"
    if len(data) < need:
        return False, f"len_mismatch need={need}"
    if n_box > 0:
        anno = np.frombuffer(data[4:need], dtype="<f4").reshape(n_box, _FLOATS_PER_BOX)
        if not anno_q.full():
            anno_q.put(anno)
        for i, (obj, cat, x0, y0, x1, y1) in enumerate(anno):
            print(
                f"[SERVER] [{i}] Class:{_class_name(cat)} | Obj:{int(obj * 100)}% "
                f"| Box: ({int(x0)}, {int(y0)}) -> ({int(x1)}, {int(y1)})"
            )
    return True, f"n_box={n_box}"

class PingResource(resource.Resource):
    async def render_get(self, request: Message) -> Message:
        print("[SERVER] GET /ping received")
        return Message(payload=b"pong!")

    async def render_post(self, request: Message) -> Message:
        print(
            f"[SERVER] POST /ping received: len={len(request.payload)} bytes, "
            f"head={request.payload[: min(24, len(request.payload))].hex()}"
        )
        return Message(code=CHANGED, payload=b"POST received")

class RootResource(resource.Resource):
    """POST / — probe/test payloads return CHANGED; valid bbox layout is parsed."""

    async def render_get(self, request: Message) -> Message:
        print("[SERVER] GET / received")
        return Message(payload=b"ok")

    async def render_post(self, request: Message) -> Message:
        data = request.payload
        cf = request.opt.content_format
        print(
            f"[SERVER] POST / received: len={len(data)} bytes, content-format={cf}, "
            f"head={data[: min(24, len(data))].hex()}"
        )
        ok, note = _try_parse_bbox(data)
        if ok:
            print(f"[SERVER] bbox on /: {note}")
        else:
            print(f"[SERVER] / not bbox ({note}), ack probe as CHANGED")
        return Message(code=CHANGED, payload=b"OK")


class DataResource(resource.Resource):
    """POST /anno, /data — bbox octet-stream; invalid layout -> BAD_REQUEST."""

    async def render_post(self, request: Message) -> Message:
        data = request.payload
        cf = request.opt.content_format
        path = "/" + "/".join(request.opt.uri_path or ())
        print(
            f"[SERVER] POST {path} received: len={len(data)} bytes, content-format={cf}, "
            f"head={data[: min(24, len(data))].hex()}"
        )
        ok, note = _try_parse_bbox(data)
        if ok:
            print(f"[SERVER] parsed {note}")
            return Message(code=CHANGED, payload=b"OK")
        print(f"[SERVER] bbox parse failed: {note}")
        return Message(code=BAD_REQUEST, payload=note.encode("ascii", errors="replace")[:64])

async def main():
    site = resource.Site()
    site.add_resource((), RootResource())
    site.add_resource(('ping',), PingResource())
    site.add_resource(('anno',), DataResource())
    site.add_resource(('data',), DataResource())

    #ctx = await Context.create_server_context(site, bind=('::', PORT))
    ctx = await Context.create_server_context(site, bind=('192.168.0.241', PORT))
    print(f"[SERVER] CoAP server listening on udp/{PORT}, resources: /, /ping, /anno, /data")

    # 영구 실행
    await asyncio.get_running_loop().create_future()

def stream():
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    url = "rtsp://192.168.0.3:554/live1.sdp"
    cap = cv2.VideoCapture(url)
    ret, frm = cap.read()
    window_name = 'RTSP Stream'
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    # Set a default window size (e.g., 800x600)
    cv2.resizeWindow(window_name, 800, 600)
    last_anno = None
    # Monotonic time of last anno_q.get(); None means no CoAP payload received yet this session.
    last_coap_rx_ts = None
    # Drop stale boxes if no new CoAP within this window (stops ghost logs/overlays).
    COAP_SILENCE_CLEAR_SEC = float(os.environ.get("COAP_SILENCE_CLEAR_SEC", "15"))
    # Only log [EVENT] if a CoAP frame arrived within this window (avoids "safe" on stale last_anno).
    COAP_RECENT_FOR_LOG_SEC = float(os.environ.get("COAP_RECENT_FOR_LOG_SEC", "15"))
    EVENT_LOG_INTERVAL_SEC = 7.0
    MODE_POLL_INTERVAL_SEC = 0.5
    last_event_log_ts = -EVENT_LOG_INTERVAL_SEC
    last_mode_poll_ts = -MODE_POLL_INTERVAL_SEC
    last_alert_sent_ts = -ALERT_INTERVAL_SEC
    while ret:
        display_frame = frm.copy()
        now = time.monotonic()
        if now - last_mode_poll_ts >= MODE_POLL_INTERVAL_SEC:
            _load_runtime_mode_from_file()
            last_mode_poll_ts = now
        if not anno_q.empty():
            last_anno = anno_q.get()
            last_coap_rx_ts = now
        if last_coap_rx_ts is not None and (now - last_coap_rx_ts) > COAP_SILENCE_CLEAR_SEC:
            last_anno = None
            last_coap_rx_ts = None
        dets = _anno_to_dets(last_anno) if (last_anno is not None and len(last_anno)) else []
        status, reasons, annotations = classify(
            dets, CLASSES, display_frame.shape, mode=SAFETY_MODE, cfg=RULE_CFG,
        )
        if last_anno is not None:
            _draw_raw_detections(display_frame, last_anno)
            _draw_safety_annotations(display_frame, annotations)
        if now - last_event_log_ts >= EVENT_LOG_INTERVAL_SEC:
            coap_recent = (
                last_coap_rx_ts is not None
                and (now - last_coap_rx_ts) <= COAP_RECENT_FOR_LOG_SEC
            )
            if len(dets) > 0 and coap_recent:
                summary_lines = [
                    str(a.get("text", ""))
                    for a in annotations
                    if int(a.get("x1", 0)) < 0 and str(a.get("text", "")).strip()
                ]
                status_text = "safe" if status == 1 else "unsafe"
                reasons_text = ", ".join(reasons) if reasons else "none"
                details = " || ".join(summary_lines) if summary_lines else f"{status_text} | {reasons_text}"
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                _emit_event_line(
                    f"[EVENT] {ts} | mode={SAFETY_MODE} | outcome={status_text} | {details}"
                )
                if status_text == "unsafe":
                    if now - last_alert_sent_ts >= ALERT_INTERVAL_SEC:
                        payload = _build_alert_payload(details)
                        ok, note = _send_alert(payload)
                        if ok:
                            _emit_event_line(
                                f"[ALERT] {ts} | mode={SAFETY_MODE} | sent | {note}"
                            )
                            last_alert_sent_ts = now
                        else:
                            _emit_event_line(
                                f"[ALERT] {ts} | mode={SAFETY_MODE} | failed | {note}"
                            )
                    else:
                        remaining = int(ALERT_INTERVAL_SEC - (now - last_alert_sent_ts))
                        _emit_event_line(
                            f"[ALERT] {ts} | mode={SAFETY_MODE} | cooldown | remaining={max(0, remaining)}s"
                        )
            last_event_log_ts = now
        # Resize frame to fit window
        h, w = display_frame.shape[:2]
        try:
            _, _, win_w, win_h = cv2.getWindowImageRect(window_name)
            if win_w <= 0 or win_h <= 0:
                win_w, win_h = w, h
        except cv2.error:
            win_w, win_h = w, h
        scale = min(win_w / w, win_h / h)
        resized_frame = cv2.resize(display_frame, (int(w*scale), int(h*scale)))
        cv2.imshow(window_name, resized_frame)
        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            break
        ret, frm = cap.read()

if __name__ == '__main__':
    _parse_runtime_config()
    print(f"[SERVER] safety mode: {SAFETY_MODE}")
    if RULE_CFG.max_workers is not None:
        print(f"[SERVER] max_workers: {RULE_CFG.max_workers}")
    th1 = threading.Thread(target=stream)
    print("start rtsp streaming...")
    th1.start()
    print("start coap server")
    asyncio.run(main())

    th1.join()
