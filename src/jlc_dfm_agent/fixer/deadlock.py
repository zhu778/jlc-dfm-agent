"""Physical deadlock detection and JLCPCB process-upgrade advisor."""

from __future__ import annotations

import math
from pydantic import BaseModel
from shapely.geometry import LineString, Point

from jlc_dfm_agent.dfm_engine import ProcessProfile, load_profiles, pad_to_polygon
from jlc_dfm_agent.eprj3_parser import MULTI_LAYER_ID, PadItem, TrackSeg, ViaItem


class CraftUpgradeProposal(BaseModel):
    rule_id: str
    primitive_id: str
    current_profile: str
    recommended_profile: str
    recommended_profile_name: str
    reason: str


def check_trace_widen_safe(
    track: TrackSeg,
    new_width_mm: float,
    all_tracks: list[TrackSeg],
    all_vias: list[ViaItem],
    min_clearance_mm: float,
    all_pads: list[PadItem] | None = None,
) -> tuple[bool, str]:
    """Check if widening `track` to `new_width_mm` violates clearance to other-net copper (tracks/vias/pads)."""
    ls1 = LineString([(track.x1_mm, track.y1_mm), (track.x2_mm, track.y2_mm)])
    for other in all_tracks:
        if other.id == track.id or other.layer_id != track.layer_id:
            continue
        if track.net and other.net and track.net == other.net:
            continue
        ls2 = LineString([(other.x1_mm, other.y1_mm), (other.x2_mm, other.y2_mm)])
        dist = ls1.distance(ls2) - (new_width_mm + other.width_mm) / 2.0
        if dist < min_clearance_mm - 1e-4:
            return False, f"加宽至 {new_width_mm:.3f}mm 后与走线 {other.id} ({other.net}) 间距仅 {dist:.3f}mm < {min_clearance_mm:.3f}mm"

    for v in all_vias:
        if track.net and v.net and track.net == v.net:
            continue
        dist = ls1.distance(Point(v.x_mm, v.y_mm)) - (new_width_mm + v.diameter_mm) / 2.0
        if dist < min_clearance_mm - 1e-4:
            return False, f"加宽至 {new_width_mm:.3f}mm 后与过孔 {v.id} ({v.net}) 间距仅 {dist:.3f}mm < {min_clearance_mm:.3f}mm"

    for pad in (all_pads or []):
        if pad.layer_id != MULTI_LAYER_ID and pad.layer_id != track.layer_id:
            continue
        if not track.net or not pad.net or track.net == pad.net:
            continue
        dist = ls1.distance(pad_to_polygon(pad)) - new_width_mm / 2.0
        if dist < min_clearance_mm - 1e-4:
            return False, f"加宽至 {new_width_mm:.3f}mm 后与焊盘 {pad.designator}.{pad.pad_num} ({pad.net}) 间距仅 {dist:.3f}mm < {min_clearance_mm:.3f}mm"

    return True, ""


def check_via_expand_safe(
    via: ViaItem,
    new_diam_mm: float,
    all_vias: list[ViaItem],
    all_tracks: list[TrackSeg],
    min_clearance_mm: float,
    all_pads: list[PadItem] | None = None,
) -> tuple[bool, str]:
    """Check if expanding `via` OD to `new_diam_mm` violates clearance to adjacent different-net copper."""
    p1 = Point(via.x_mm, via.y_mm)
    for other in all_vias:
        if other.id == via.id:
            continue
        if via.net and other.net and via.net == other.net:
            continue
        center_dist = math.hypot(via.x_mm - other.x_mm, via.y_mm - other.y_mm)
        edge_dist = center_dist - (new_diam_mm + other.diameter_mm) / 2.0
        if edge_dist < min_clearance_mm - 1e-4:
            return (
                False,
                f"焊环/外径扩至 {new_diam_mm:.3f}mm 后与过孔 {other.id} ({other.net}) 间距仅 {edge_dist:.3f}mm < {min_clearance_mm:.3f}mm",
            )

    for t in all_tracks:
        if via.net and t.net and via.net == t.net:
            continue
        dist = p1.distance(LineString([(t.x1_mm, t.y1_mm), (t.x2_mm, t.y2_mm)])) - (new_diam_mm + t.width_mm) / 2.0
        if dist < min_clearance_mm - 1e-4:
            return False, f"过孔扩至 {new_diam_mm:.3f}mm 后与走线 {t.id} ({t.net}) 间距仅 {dist:.3f}mm < {min_clearance_mm:.3f}mm"

    for pad in (all_pads or []):
        if not via.net or not pad.net or via.net == pad.net:
            continue
        dist = p1.distance(pad_to_polygon(pad)) - new_diam_mm / 2.0
        if dist < min_clearance_mm - 1e-4:
            return False, f"过孔扩至 {new_diam_mm:.3f}mm 后与焊盘 {pad.designator}.{pad.pad_num} ({pad.net}) 间距仅 {dist:.3f}mm < {min_clearance_mm:.3f}mm"

    return True, ""


def suggest_profile_upgrade(
    rule_id: str,
    primitive_id: str,
    measured_mm: float,
    current_profile_key: str,
    reason: str,
) -> CraftUpgradeProposal | None:
    """Recommend the lowest-cost JLCPCB profile that satisfies `measured_mm`."""
    profiles = load_profiles()
    order = ["jlc_2layer_standard", "jlc_4layer_standard", "jlc_6layer_precision"]
    start_idx = order.index(current_profile_key) + 1 if current_profile_key in order else 0

    field_map = {
        "min_trace_width": "min_trace_width_mm",
        "min_trace_clearance": "min_trace_clearance_mm",
        "min_via_hole": "min_via_hole_mm",
        "min_via_diameter": "min_via_diameter_mm",
        "min_via_annular_ring": "min_annular_ring_mm",
        "board_edge_clearance": "min_board_edge_clearance_mm",
    }
    attr = field_map.get(rule_id)
    if not attr:
        return None

    for key in order[start_idx:]:
        prof: ProcessProfile | None = profiles.get(key)
        if prof and measured_mm >= getattr(prof, attr) - 1e-6:
            return CraftUpgradeProposal(
                rule_id=rule_id,
                primitive_id=primitive_id,
                current_profile=current_profile_key,
                recommended_profile=key,
                recommended_profile_name=prof.name,
                reason=f"{reason}；推荐升级至「{prof.name}」（要求 {getattr(prof, attr):.3f}mm <= 当前 {measured_mm:.3f}mm）",
            )
    return None
