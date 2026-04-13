# safety_rules.py
# One file / multiple safety classifications
# - Works on NPU: uses dets + classes + frame_shape only
# - Returns annotations + status + reasons

from dataclasses import dataclass
from typing import List, Dict, Tuple, Set, Callable, Optional

# ----------------------------
# Data types
# ----------------------------
Det = Dict[str, object]   # {"x1","y1","x2","y2","conf","cls_id"}
Annotation = Dict[str, object]  # {"x1","y1","x2","y2","text","color","thickness"}

@dataclass
class RuleConfig:
    conf_floor: float = 0.30
    min_dim_frac: float = 0.07
    min_dim_pix_floor: int = 64
    helmet_y_margin: int = 20

    # For PPE head-band IOU approach (optional)
    head_top_ratio: float = 0.35
    head_iou_thr: float = 0.05

    # NEW: optional counting threshold
    max_workers: Optional[int] = None

def adaptive_min_person_dim(h: int, w: int, cfg: RuleConfig) -> int:
    return int(max(cfg.min_dim_frac * min(h, w), cfg.min_dim_pix_floor))


def build_id_sets(classes: List[str], names: Set[str]) -> Set[int]:
    name_to_id = {n: i for i, n in enumerate(classes)}
    return {name_to_id[n] for n in names if n in name_to_id}


def iou_xyxy(a: List[int], b: List[int]) -> float:
    x1 = max(a[0], b[0])
    y1 = max(a[1], b[1])
    x2 = min(a[2], b[2])
    y2 = min(a[3], b[3])
    inter_w = max(0, x2 - x1)
    inter_h = max(0, y2 - y1)
    inter = inter_w * inter_h
    area_a = max(0, a[2] - a[0]) * max(0, a[3] - a[1])
    area_b = max(0, b[2] - b[0]) * max(0, b[3] - b[1])
    union = area_a + area_b - inter + 1e-6
    return inter / union


def head_region(person_box: List[int], head_top_ratio: float) -> List[int]:
    x1, y1, x2, y2 = person_box
    h = y2 - y1
    return [x1, y1, x2, y1 + int(h * head_top_ratio)]


# ============================================================
# RULE 1: PPE (helmet only)  -> similar to your detect_PPE
# ============================================================
def rule_ppe_helmet_only(
    dets: List[Det],
    classes: List[str],
    frame_shape: Tuple[int, int, int],
    cfg: RuleConfig
) -> Tuple[int, List[str], List[Annotation]]:
    h, w = frame_shape[:2]
    min_person_dim = adaptive_min_person_dim(h, w, cfg)

    PERSON_NAMES = {"worker"}
    HELMET_NAMES = {"Hardhat", "Red_Hardhat"}

    person_ids = build_id_sets(classes, PERSON_NAMES)
    helmet_ids = build_id_sets(classes, HELMET_NAMES)

    reasons: Set[str] = set()
    annotations: List[Annotation] = []

    # if mapping missing, mark unsafe (so you notice config mismatch immediately)
    if not person_ids or not helmet_ids:
        missing = []
        if not person_ids: missing.append("worker")
        if not helmet_ids: missing.append("Hardhat/Red_Hardhat")
        reasons.add("class_mapping_missing")
        annotations.append({
            "x1": -1, "y1": -1, "x2": -1, "y2": -1,
            "text": f"unsafe | class_mapping_missing: {', '.join(missing)}",
            "color": (0, 0, 255), "thickness": 2
        })
        return 0, sorted(list(reasons)), annotations

    persons: List[List[int]] = []
    helmets: List[List[int]] = []

    for d in dets:
        if float(d.get("conf", 0.0)) < cfg.conf_floor:
            continue
        cid = int(d["cls_id"])
        box = [int(d["x1"]), int(d["y1"]), int(d["x2"]), int(d["y2"])]

        if cid in person_ids:
            persons.append(box)
        elif cid in helmet_ids:
            helmets.append(box)

    for pbox in persons:
        px1, py1, px2, py2 = pbox
        ph = py2 - py1

        if ph < min_person_dim:
            annotations.append({
                "x1": px1, "y1": py1, "x2": px2, "y2": py2,
                "text": f"Worker (skipped <{min_person_dim}px)",
                "color": (128, 128, 128), "thickness": 2
            })
            continue

        # Your PPE logic: helmet center x in person range + helmet y near top
        hat_detected = any(
            (px1 <= (hb[0] + hb[2]) / 2.0 < px2) and (hb[1] >= py1 - cfg.helmet_y_margin)
            for hb in helmets
        )

        if hat_detected:
            annotations.append({
                "x1": px1, "y1": py1, "x2": px2, "y2": py2,
                "text": "Worker + Helmet",
                "color": (0, 180, 0), "thickness": 2
            })
        else:
            reasons.add("missing_helmet")
            annotations.append({
                "x1": px1, "y1": py1, "x2": px2, "y2": py2,
                "text": "Worker (no helmet)",
                "color": (0, 0, 255), "thickness": 2
            })

    safe = (len(reasons) == 0)
    status = 1 if safe else 0
    status_text = "safe" if safe else "unsafe"
    status_color = (0, 120, 0) if safe else (0, 0, 255)

    annotations.append({
        "x1": -1, "y1": -1, "x2": -1, "y2": -1,
        "text": f"{status_text} | {', '.join(sorted(list(reasons))) if reasons else 'none'}",
        "color": status_color, "thickness": 2
    })

    return status, sorted(list(reasons)), annotations


# ============================================================
# RULE 2: SCAFFOLD (helmet + hook + vertical overlap)
# -> similar to your detect_Scaffold()
# ============================================================
def rule_scaffold(
    dets: List[Det],
    classes: List[str],
    frame_shape: Tuple[int, int, int],
    cfg: RuleConfig
) -> Tuple[int, List[str], List[Annotation]]:
    h, w = frame_shape[:2]
    min_person_dim = adaptive_min_person_dim(h, w, cfg)

    PERSON_NAMES   = {"worker"}
    HELMET_NAMES   = {"Hardhat", "Red_Hardhat"}
    HOOK_NAMES     = {"Hook"}
    SCAFFOLD_NAMES = {"scaffolds"}

    person_ids = build_id_sets(classes, PERSON_NAMES)
    helmet_ids = build_id_sets(classes, HELMET_NAMES)
    hook_ids   = build_id_sets(classes, HOOK_NAMES)
    scaff_ids  = build_id_sets(classes, SCAFFOLD_NAMES)

    reasons: Set[str] = set()
    annotations: List[Annotation] = []

    # mapping check (critical)
    missing = []
    if not person_ids: missing.append("worker")
    if not helmet_ids: missing.append("Hardhat/Red_Hardhat")
    if missing:
        reasons.add("class_mapping_missing")
        annotations.append({
            "x1": -1, "y1": -1, "x2": -1, "y2": -1,
            "text": f"unsafe | class_mapping_missing: {', '.join(missing)}",
            "color": (0, 0, 255), "thickness": 2
        })
        return 0, sorted(list(reasons)), annotations

    persons_all: List[List[int]] = []
    helmets: List[List[int]] = []
    hooks: List[List[int]] = []
    has_scaffold = False

    for d in dets:
        if float(d.get("conf", 0.0)) < cfg.conf_floor:
            continue
        cid = int(d["cls_id"])
        box = [int(d["x1"]), int(d["y1"]), int(d["x2"]), int(d["y2"])]

        if cid in scaff_ids:
            has_scaffold = True
        elif cid in person_ids:
            persons_all.append(box)
        elif cid in helmet_ids:
            helmets.append(box)
        elif cid in hook_ids:
            hooks.append(box)

    # Helmet rule (skip tiny persons)
    eligible_persons: List[List[int]] = []
    for pbox in persons_all:
        px1, py1, px2, py2 = pbox
        ph = py2 - py1
        if ph < min_person_dim:
            annotations.append({
                "x1": px1, "y1": py1, "x2": px2, "y2": py2,
                "text": "Worker (too small, skipped)",
                "color": (128, 128, 128), "thickness": 2
            })
            continue

        eligible_persons.append(pbox)

        hat_detected = any(
            (px1 <= (hb[0] + hb[2]) / 2.0 < px2) and (hb[1] >= py1 - cfg.helmet_y_margin)
            for hb in helmets
        )

        if hat_detected:
            annotations.append({
                "x1": px1, "y1": py1, "x2": px2, "y2": py2,
                "text": "Worker with helmet",
                "color": (0, 180, 0), "thickness": 2
            })
        else:
            reasons.add("missing_helmet")
            annotations.append({
                "x1": px1, "y1": py1, "x2": px2, "y2": py2,
                "text": "Worker without helmet",
                "color": (0, 0, 255), "thickness": 2
            })

    # Hook + vertical overlap (only if scaffold present)
    if has_scaffold and eligible_persons:
        # Hook rule (count-based, same as PC)
        missing_hooks = max(0, len(eligible_persons) - len(hooks))
        if missing_hooks > 0:
            reasons.add("missing_hook")

        # Vertical overlap rule (same as PC)
        vertical_person = False
        for i, b1 in enumerate(eligible_persons):
            for j, b2 in enumerate(eligible_persons):
                if i == j:
                    continue

                c1y = (b1[1] + b1[3]) / 2.0
                c2y = (b2[1] + b2[3]) / 2.0
                if (c1y > b2[3]) or (c2y > b1[3]):
                    w1 = (b1[2] - b1[0])
                    left1  = b1[0] - w1 / 2.0
                    right1 = b1[2] + w1 / 2.0
                    if (left1 < b2[2]) and (right1 > b2[0]):
                        vertical_person = True
                        break
            if vertical_person:
                break

        if vertical_person:
            reasons.add("same_vertical_area")

    safe = (len(reasons) == 0)
    status = 1 if safe else 0
    status_text = "safe" if safe else "unsafe"
    status_color = (0, 120, 0) if safe else (0, 0, 255)

    annotations.append({
        "x1": -1, "y1": -1, "x2": -1, "y2": -1,
        "text": f"{status_text} | {', '.join(sorted(list(reasons))) if reasons else 'none'}",
        "color": status_color, "thickness": 2
    })

    return status, sorted(list(reasons)), annotations



def rule_count_workers(
    dets,
    classes,
    frame_shape,
    cfg: RuleConfig
):
    """
    Worker counting rule:
    - Counts 'worker' detections after adaptive size filtering.
    - Optionally sets unsafe if cfg.max_workers is set and count > max_workers.

    Returns: (status, reasons, annotations)
    """
    h, w = frame_shape[:2]
    min_person_dim = adaptive_min_person_dim(h, w, cfg)

    PERSON_NAMES = {"worker"}
    person_ids = build_id_sets(classes, PERSON_NAMES)

    reasons = set()
    annotations = []

    # Mapping safety check
    if not person_ids:
        reasons.add("class_mapping_missing")
        annotations.append({
            "x1": -1, "y1": -1, "x2": -1, "y2": -1,
            "text": "unsafe | class_mapping_missing: worker",
            "color": (0, 0, 255), "thickness": 2
        })
        return 0, sorted(list(reasons)), annotations

    worker_count = 0
    skipped_workers = 0

    for d in dets:
        if float(d.get("conf", 0.0)) < cfg.conf_floor:
            continue

        cid = int(d["cls_id"])
        if cid not in person_ids:
            continue

        x1, y1, x2, y2 = int(d["x1"]), int(d["y1"]), int(d["x2"]), int(d["y2"])
        ph = y2 - y1

        if ph < min_person_dim:
            skipped_workers += 1
            annotations.append({
                "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                "text": f"Worker (skipped <{min_person_dim}px)",
                "color": (0, 215, 255), "thickness": 2
            })
            continue

        worker_count += 1
        annotations.append({
            "x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "text": "Worker",
            "color": (0, 180, 0), "thickness": 2
        })

    # Decide safe/unsafe
    unsafe = False
    if cfg.max_workers is not None and worker_count > int(cfg.max_workers):
        unsafe = True
        reasons.add("too_many_workers")

    status = 0 if unsafe else 1
    status_text = "unsafe" if unsafe else "safe"
    status_color = (0, 0, 255) if unsafe else (0, 120, 0)

    # Global line with counts
    extra = f"count={worker_count}, skipped={skipped_workers}"
    if cfg.max_workers is not None:
        extra += f", max={cfg.max_workers}"

    reason_text = ", ".join(sorted(list(reasons))) if reasons else "none"

    annotations.append({
        "x1": -1, "y1": -1, "x2": -1, "y2": -1,
        "text": f"{status_text} | {extra} | {reason_text}",
        "color": status_color, "thickness": 2
    })

    return status, sorted(list(reasons)), annotations


# ============================================================
# Dispatcher
# ============================================================
_RULES: Dict[str, Callable[[List[Det], List[str], Tuple[int,int,int], RuleConfig],
                           Tuple[int, List[str], List[Annotation]]]] = {
    "ppe": rule_ppe_helmet_only,
    "scaffold": rule_scaffold,
    "count_workers": rule_count_workers,   # NEW
}

def classify(dets: List[Det], classes: List[str], frame_shape, mode: str = "ppe", cfg: RuleConfig = None):
    """
    Single entry point.

    mode:
      - "ppe"
      - "scaffold"
    """
    if cfg is None:
        cfg = RuleConfig()
    mode = (mode or "ppe").lower().strip()
    if mode not in _RULES:
        # fail-safe: mark unsafe so you notice wrong parameter
        ann = [{
            "x1": -1, "y1": -1, "x2": -1, "y2": -1,
            "text": f"unsafe | unknown_rule_mode: {mode}",
            "color": (0, 0, 255), "thickness": 2
        }]
        return 0, ["unknown_rule_mode"], ann

    return _RULES[mode](dets, classes, frame_shape, cfg)
