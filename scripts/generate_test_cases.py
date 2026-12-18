"""Generate deterministic .eprj3 DFM violation test cases from the 555 baseline."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from jlc_dfm_agent.eprj3_parser import MM_PER_MIL, parse_eprj3
from jlc_dfm_agent.fixer.epcb2_writer import Epcb2Editor

ROOT = Path(__file__).resolve().parents[1]
BASE_555 = ROOT / "examples" / "01_ne555_breathing_led"


def _copy_base(dest_name: str) -> Path:
    dest = ROOT / "examples" / dest_name
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(BASE_555, dest, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    return dest


def generate_case1_fixable() -> Path:
    """Case 1: 2 thin 3.5mil traces (plenty of clearance) + 2 small vias (0.20mm/0.35mm)."""
    dest = _copy_base("02_case1_fixable")
    model = parse_eprj3(dest)
    editor = Epcb2Editor(model.pcb_file)

    # Pick 2 longest tracks on unique/isolated spots and shrink width to 3.5 mil (0.0889 mm)
    for t in model.tracks[:2]:
        editor.update_track_width_mm(t.id, 3.5 * MM_PER_MIL)

    # Shrink first 2 vias to drill=0.20mm, od=0.35mm (annular ring = 0.075mm)
    for v in model.vias[:2]:
        editor.update_via_mm(v.id, 0.20, 0.35)

    editor.save()
    return dest


def generate_case2_spacing_nudge() -> Path:
    """Case 2: Inject 2 parallel unlocked tracks in open area with 3.0 mil (0.0762 mm) clearance."""
    dest = _copy_base("03_case2_spacing_nudge")
    model = parse_eprj3(dest)
    editor = Epcb2Editor(model.pcb_file)

    # Place two 10mil (0.254mm) tracks at y=-300 mil and y=-313 mil (center diff=13mil, edge clr=3mil=0.0762mm)
    # Board outline is x=[520..1820], y=[-1720..-240]; y=-300..-313 is open space near top!
    lines = [
        (
            {"type": "LINE", "ticket": 9801, "id": "case2_t1"},
            {
                "partitionId": "", "groupId": 0, "netName": "SIG_DEMO_A", "layerId": 1,
                "startX": 700, "startY": -300, "endX": 1100, "endY": -300,
                "width": 10, "locked": False, "zIndex": -1,
            },
        ),
        (
            {"type": "LINE", "ticket": 9802, "id": "case2_t2"},
            {
                "partitionId": "", "groupId": 0, "netName": "SIG_DEMO_B", "layerId": 1,
                "startX": 700, "startY": -313, "endX": 1100, "endY": -313,
                "width": 10, "locked": False, "zIndex": -1,
            },
        ),
    ]
    for o, i in lines:
        editor._lines.append((o, i, ""))
    editor.save()
    return dest


def generate_case3_deadlock() -> Path:
    """Case 3: Two adjacent different-net vias 0.58mm apart with 0.30mm drill / 0.46mm OD (deadlocked!)."""
    dest = _copy_base("04_case3_deadlock_upgrade")
    model = parse_eprj3(dest)
    editor = Epcb2Editor(model.pcb_file)

    # Center distance = 0.62mm (~24.41 mil).
    # Current OD = 0.46mm (annular ring = 0.08mm < 0.10mm, OD < 0.50mm), edge dist = 0.16mm >= 0.127mm.
    # Widening either via to 0.50mm reduces edge dist to 0.14mm -> widening both to 0.50mm leaves 0.12mm < 0.127mm -> DEADLOCK!
    vias = [
        (
            {"type": "VIA", "ticket": 9811, "id": "case3_v1"},
            {
                "partitionId": "", "groupId": 0, "netName": "SIG_DEAD_A", "ruleName": "",
                "centerX": 900.0, "centerY": -320.0,
                "holeDiameter": round(0.30 / MM_PER_MIL, 4),
                "viaDiameter": round(0.46 / MM_PER_MIL, 4),
                "viaType": "NORMAL", "topSolderExpansion": None, "bottomSolderExpansion": None,
                "locked": False, "unusedInnerLayers": [],
            },
        ),
        (
            {"type": "VIA", "ticket": 9812, "id": "case3_v2"},
            {
                "partitionId": "", "groupId": 0, "netName": "SIG_DEAD_B", "ruleName": "",
                "centerX": round(900.0 + 0.58 / MM_PER_MIL, 4), "centerY": -320.0,
                "holeDiameter": round(0.30 / MM_PER_MIL, 4),
                "viaDiameter": round(0.46 / MM_PER_MIL, 4),
                "viaType": "NORMAL", "topSolderExpansion": None, "bottomSolderExpansion": None,
                "locked": False, "unusedInnerLayers": [],
            },
        ),
    ]
    for o, i in vias:
        editor._lines.append((o, i, ""))
    editor.save()
    return dest


def generate_case4_4layer_board() -> Path:
    """Case 4 (05_4layer_board): 4-layer stackup with inner thin trace (3.0mil) + high-aspect-ratio via (0.15mm)."""
    dest = _copy_base("05_4layer_board")
    model = parse_eprj3(dest)
    editor = Epcb2Editor(model.pcb_file)

    # Enable Inner1 (15) and Inner2 (16) in LAYER records
    for idx in range(max(0, editor._pcb_start_idx), len(editor._lines)):
        outer, inner, _ = editor._lines[idx]
        if outer and outer.get("type") == "LAYER" and inner:
            oid = str(outer.get("id", ""))
            if oid in ("[\"LAYER\",15]", "[\"LAYER\",16]", "LAYER,15", "LAYER,16", "15", "16"):
                inner["use"] = True
                editor._lines[idx] = (outer, inner, "")

    # Inject 1 inner-layer 3.0mil (0.0762mm < 0.090mm) trace on Layer 15 + 1 via with 0.15mm drill (AR=10.67:1)
    editor._lines.append((
        {"type": "LINE", "ticket": 9821, "id": "case4_in1_t1"},
        {
            "partitionId": "", "groupId": 0, "netName": "SIG_IN1", "layerId": 15,
            "startX": 700, "startY": -350, "endX": 1150, "endY": -350,
            "width": 3.0, "locked": False, "zIndex": -1,
        },
        "",
    ))
    editor._lines.append((
        {"type": "VIA", "ticket": 9822, "id": "case4_v_ar"},
        {
            "partitionId": "", "groupId": 0, "netName": "SIG_IN1", "ruleName": "",
            "centerX": 1150.0, "centerY": -350.0,
            "holeDiameter": round(0.15 / MM_PER_MIL, 4),
            "viaDiameter": round(0.35 / MM_PER_MIL, 4),
            "viaType": "NORMAL", "topSolderExpansion": None, "bottomSolderExpansion": None,
            "locked": False, "unusedInnerLayers": [],
        },
        "",
    ))
    editor.save()
    return dest


def generate_case5_agent_semantic_lock() -> Path:
    """Case 5 (06_agent_semantic_lock): Non-obvious USB DP/DN nets (NET_12/NET_13) + ordinary SIG_GPIO thin trace."""
    dest = _copy_base("06_agent_semantic_lock")
    model = parse_eprj3(dest)
    editor = Epcb2Editor(model.pcb_file)

    usb1 = next(c for c in model.components if c.designator == "USB1")
    # Bind USB1 pads A6 and A7 to disguised net names NET_12 and NET_13 in PAD_NET
    editor._lines.append((
        {"type": "PAD_NET", "ticket": 9830, "id": f"PAD_NET,{usb1.id},A6,e30"},
        {"partitionId": "", "padNet": "NET_12", "padLen": None, "propagationDelay": None, "attrsMap": {}},
        "",
    ))
    editor._lines.append((
        {"type": "PAD_NET", "ticket": 9831, "id": f"PAD_NET,{usb1.id},A7,e28"},
        {"partitionId": "", "padNet": "NET_13", "padLen": None, "propagationDelay": None, "attrsMap": {}},
        "",
    ))
    # Inject thin 3.5mil tracks for NET_12, NET_13 (should be locked!) and SIG_GPIO (should be fixed!)
    for tid, net, y_mil in [
        ("case5_usb_dp", "NET_12", -310),
        ("case5_usb_dn", "NET_13", -330),
        ("case5_gpio",   "SIG_GPIO", -360),
    ]:
        editor._lines.append((
            {"type": "LINE", "ticket": 9832, "id": tid},
            {
                "partitionId": "", "groupId": 0, "netName": net, "layerId": 1,
                "startX": 700, "startY": y_mil, "endX": 1000, "endY": y_mil,
                "width": 3.5, "locked": False, "zIndex": -1,
            },
            "",
        ))
    editor.save()
    return dest


def generate_case6_rollback_replan() -> Path:
    """Case 6 (07_agent_rollback_replan): Fixable aux traces + dense conflicting pair requiring root-cause lock & replan."""
    dest = _copy_base("07_agent_rollback_replan")
    model = parse_eprj3(dest)
    editor = Epcb2Editor(model.pcb_file)

    for tid, net, y_mil in [
        ("case6_aux1",    "SIG_AUX1",    -295),
        ("case6_aux2",    "SIG_AUX2",    -315),
        ("case6_dense_a", "SIG_DENSE_A", -340),
        ("case6_dense_b", "SIG_DENSE_B", -346),
    ]:
        editor._lines.append((
            {"type": "LINE", "ticket": 9840, "id": tid},
            {
                "partitionId": "", "groupId": 0, "netName": net, "layerId": 1,
                "startX": 700, "startY": y_mil, "endX": 1000, "endY": y_mil,
                "width": 3.5, "locked": False, "zIndex": -1,
            },
            "",
        ))
    editor.save()
    return dest


if __name__ == "__main__":
    for fn in (
        generate_case1_fixable,
        generate_case2_spacing_nudge,
        generate_case3_deadlock,
        generate_case4_4layer_board,
        generate_case5_agent_semantic_lock,
        generate_case6_rollback_replan,
    ):
        p = fn()
        print("Generated:", p)
