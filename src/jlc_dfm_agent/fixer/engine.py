"""Tiered closed-loop DFM auto-fix engine with snapshot rollback."""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from shapely.geometry import LineString, Point, Polygon, box

from jlc_dfm_agent.dfm_engine import DfmReport, pad_to_polygon, pour_to_polygon, run_dfm_scan, select_profile
from jlc_dfm_agent.eprj3_parser import MULTI_LAYER_ID, PcbModel, parse_eprj3
from jlc_dfm_agent.fixer.deadlock import (
    CraftUpgradeProposal,
    check_trace_widen_safe,
    check_via_expand_safe,
    suggest_profile_upgrade,
)
from jlc_dfm_agent.fixer.epcb2_writer import Epcb2Editor
from jlc_dfm_agent.guard.invariants import InvariantResult, verify_invariants
from jlc_dfm_agent.guard.snapshot import SnapshotManager

FixStatus = Literal["FIXED", "DEADLOCK", "SKIPPED_LOCKED", "ROLLED_BACK"]


class FixAction(BaseModel):
    tier: Literal[1, 2, 3]
    rule_id: str
    primitive_id: str
    net: str = ""
    status: FixStatus
    detail: str


class FixResult(BaseModel):
    project_name: str
    profile_key: str
    run_id: str
    dry_run: bool
    rolled_back: bool = False
    rollback_reasons: list[str] = []
    before_report: DfmReport
    after_report: DfmReport
    invariant_result: InvariantResult
    actions: list[FixAction] = []
    upgrade_proposals: list[CraftUpgradeProposal] = []


def _nudge_track_safe(
    t_move,
    t_other,
    all_tracks,
    all_vias,
    delta_mm: float,
    min_clearance_mm: float,
    all_pads=None,
) -> tuple[bool, float, float, float, float, str]:
    """Compute a perpendicular nudge for `t_move` away from `t_other` and verify clearance."""
    dx = t_move.x2_mm - t_move.x1_mm
    dy = t_move.y2_mm - t_move.y1_mm
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return False, t_move.x1_mm, t_move.y1_mm, t_move.x2_mm, t_move.y2_mm, "零长度线段"

    # Unit normal candidates
    nx, ny = -dy / length, dx / length
    mx, my = (t_move.x1_mm + t_move.x2_mm) / 2.0, (t_move.y1_mm + t_move.y2_mm) / 2.0
    ox, oy = (t_other.x1_mm + t_other.x2_mm) / 2.0, (t_other.y1_mm + t_other.y2_mm) / 2.0
    if (mx - ox) * nx + (my - oy) * ny < 0:
        nx, ny = -nx, -ny

    nx1, ny1 = t_move.x1_mm + nx * delta_mm, t_move.y1_mm + ny * delta_mm
    nx2, ny2 = t_move.x2_mm + nx * delta_mm, t_move.y2_mm + ny * delta_mm
    moved_ls = LineString([(nx1, ny1), (nx2, ny2)])

    for other in all_tracks:
        if other.id == t_move.id or other.layer_id != t_move.layer_id:
            continue
        if t_move.net and other.net and t_move.net == other.net:
            continue
        dist = moved_ls.distance(LineString([(other.x1_mm, other.y1_mm), (other.x2_mm, other.y2_mm)])) - (
            t_move.width_mm + other.width_mm
        ) / 2.0
        if dist < min_clearance_mm - 1e-4:
            return False, nx1, ny1, nx2, ny2, f"平移后与 {other.id} ({other.net}) 间距不足 {dist:.3f}mm"

    for v in all_vias:
        if t_move.net and v.net and t_move.net == v.net:
            continue
        dist = moved_ls.distance(Point(v.x_mm, v.y_mm)) - (t_move.width_mm + v.diameter_mm) / 2.0
        if dist < min_clearance_mm - 1e-4:
            return False, nx1, ny1, nx2, ny2, f"平移后与过孔 {v.id} ({v.net}) 间距不足 {dist:.3f}mm"

    for pad in (all_pads or []):
        if pad.layer_id != MULTI_LAYER_ID and pad.layer_id != t_move.layer_id:
            continue
        if not t_move.net or not pad.net or t_move.net == pad.net:
            continue
        dist = moved_ls.distance(pad_to_polygon(pad)) - t_move.width_mm / 2.0
        if dist < min_clearance_mm - 1e-4:
            return False, nx1, ny1, nx2, ny2, f"平移后与焊盘 {pad.designator}.{pad.pad_num} ({pad.net}) 间距不足 {dist:.3f}mm"

    return True, nx1, ny1, nx2, ny2, ""


def run_fix(
    project_dir: str | Path,
    profile_key: str | None = None,
    locked_nets: set[str] | None = None,
    dry_run: bool = False,
    simulate_invariant_failure: bool = False,
) -> FixResult:
    """Run tiered DFM auto-fix with snapshot backup and invariant rollback."""
    proj_path = Path(project_dir).resolve()
    locked = locked_nets or set()
    run_id = time.strftime("%Y%m%d_%H%M%S")

    before_model: PcbModel = parse_eprj3(proj_path)
    profile = select_profile(before_model, profile_key=profile_key)
    before_report = run_dfm_scan(before_model, profile)

    snap_mgr: SnapshotManager | None = None
    snap0 = None
    if not dry_run:
        snap_mgr = SnapshotManager(proj_path, run_id)
        snap0 = snap_mgr.create_snapshot(step=0, note="pre-fix baseline")

    editor = Epcb2Editor(before_model.pcb_file)
    actions: list[FixAction] = []
    proposals: list[CraftUpgradeProposal] = []
    modified = False

    track_by_id = {t.id: t for t in before_model.tracks}
    via_by_id = {v.id: v for v in before_model.vias}

    # --- Tier 1: Missing Board Outline ---
    outline_metric = next((m for m in before_report.metrics if m.rule_id == "board_outline"), None)
    if outline_metric and outline_metric.status == "fail" and before_model.components:
        xs = [c.x_mm for c in before_model.components] + [t.x1_mm for t in before_model.tracks]
        ys = [c.y_mm for c in before_model.components] + [t.y1_mm for t in before_model.tracks]
        if not dry_run:
            oid = editor.add_board_outline_mm(min(xs) - 2.0, min(ys) - 2.0, max(xs) + 2.0, max(ys) + 2.0)
            modified = True
        else:
            oid = "dry_run_outline"
        actions.append(
            FixAction(tier=1, rule_id="board_outline", primitive_id=oid, status="FIXED", detail="外扩 2.0mm 生成闭合板框")
        )

    # --- Tier 1: Trace Width (with Net-Uniform Width Alignment) ---
    tw_metric = next((m for m in before_report.metrics if m.rule_id == "min_trace_width"), None)
    if tw_metric and tw_metric.violations:
        from collections import Counter

        for v in tw_metric.violations:
            t = track_by_id.get(v.primitive_id)
            if not t:
                continue
            if t.net and t.net in locked:
                actions.append(
                    FixAction(
                        tier=1, rule_id="min_trace_width", primitive_id=t.id, net=t.net,
                        status="SKIPPED_LOCKED", detail=f"网络 {t.net} 已锁定，跳过改宽",
                    )
                )
                continue
            min_w = profile.min_trace_width_mm
            target_w = min_w
            aligned_note = ""
            # Avoid mixed widths on the same net/layer ("同一条回路有宽有细"):
            # align to the dominant compliant sibling width on the same (net, layer) when collision-safe.
            if t.net:
                sib_widths = [
                    round(s.width_mm, 3)
                    for s in before_model.tracks
                    if s.id != t.id and s.net == t.net and s.layer_id == t.layer_id and min_w - 1e-4 <= s.width_mm <= 2.0
                ]
                if sib_widths:
                    dom_w = Counter(sib_widths).most_common(1)[0][0]
                    if dom_w > min_w + 1e-4:
                        dom_safe, _ = check_trace_widen_safe(
                            t, dom_w, before_model.tracks, before_model.vias, profile.min_trace_clearance_mm, before_model.pads
                        )
                        if dom_safe:
                            target_w = dom_w
                            aligned_note = f" (同网络 {t.net} 一致性对齐)"
            safe, reason = check_trace_widen_safe(
                t, target_w, before_model.tracks, before_model.vias, profile.min_trace_clearance_mm, before_model.pads
            )
            if safe:
                if not dry_run:
                    editor.update_track_width_mm(t.id, target_w)
                    modified = True
                actions.append(
                    FixAction(
                        tier=1, rule_id="min_trace_width", primitive_id=t.id, net=t.net,
                        status="FIXED", detail=f"线宽 {t.width_mm:.3f}mm -> {target_w:.3f}mm{aligned_note}",
                    )
                )
            else:
                actions.append(
                    FixAction(
                        tier=3, rule_id="min_trace_width", primitive_id=t.id, net=t.net,
                        status="DEADLOCK", detail=reason,
                    )
                )
                prop = suggest_profile_upgrade("min_trace_width", t.id, t.width_mm, profile.key, reason)
                if prop:
                    proposals.append(prop)

    # --- Tier 1: Via Drill / OD / Annular Ring / Aspect Ratio ---
    handled_vias: set[str] = set()
    for rid in ("min_via_hole", "min_via_diameter", "min_via_annular_ring", "via_aspect_ratio"):
        vm = next((m for m in before_report.metrics if m.rule_id == rid), None)
        if not vm or not vm.violations:
            continue
        for viol in vm.violations:
            via = via_by_id.get(viol.primitive_id)
            if not via or via.id in handled_vias:
                continue
            handled_vias.add(via.id)
            if via.net and via.net in locked:
                actions.append(
                    FixAction(
                        tier=1, rule_id=rid, primitive_id=via.id, net=via.net,
                        status="SKIPPED_LOCKED", detail=f"网络 {via.net} 已锁定，跳过过孔扩径",
                    )
                )
                continue
            min_ar_hole = profile.board_thickness_mm / profile.max_via_aspect_ratio
            new_hole = max(via.hole_mm, profile.min_via_hole_mm, min_ar_hole)
            new_diam = max(via.diameter_mm, profile.min_via_diameter_mm, new_hole + 2.0 * profile.min_annular_ring_mm)
            safe, reason = check_via_expand_safe(
                via, new_diam, before_model.vias, before_model.tracks, profile.min_trace_clearance_mm, before_model.pads
            )
            if safe:
                if not dry_run:
                    editor.update_via_mm(via.id, new_hole, new_diam)
                    modified = True
                actions.append(
                    FixAction(
                        tier=1, rule_id=rid, primitive_id=via.id, net=via.net, status="FIXED",
                        detail=f"过孔 ({via.hole_mm:.3f}/{via.diameter_mm:.3f}mm) -> ({new_hole:.3f}/{new_diam:.3f}mm)",
                    )
                )
            else:
                actions.append(
                    FixAction(tier=3, rule_id=rid, primitive_id=via.id, net=via.net, status="DEADLOCK", detail=reason)
                )
                prop = suggest_profile_upgrade(rid, via.id, viol.measured_mm, profile.key, reason)
                if prop:
                    proposals.append(prop)

    # --- Tier 2: Trace-to-Trace Spacing Nudge ---
    sp_metric = next((m for m in before_report.metrics if m.rule_id == "min_trace_clearance"), None)
    if sp_metric and sp_metric.violations:
        for viol in sp_metric.violations:
            if "<->" not in viol.primitive_id:
                continue
            id1, id2 = viol.primitive_id.split("<->", 1)
            t1, t2 = track_by_id.get(id1), track_by_id.get(id2)
            if not t1 or not t2:
                continue
            target_t, fixed_t = (t2, t1) if (t1.net in locked or not t2.net) else (t1, t2)
            if target_t.net and target_t.net in locked:
                actions.append(
                    FixAction(
                        tier=2, rule_id="min_trace_clearance", primitive_id=viol.primitive_id, net=viol.net,
                        status="SKIPPED_LOCKED", detail="相关网络已锁定，跳过间距微调",
                    )
                )
                continue
            delta = (profile.min_trace_clearance_mm - viol.measured_mm) + 0.02
            ok_nudge, nx1, ny1, nx2, ny2, reason = _nudge_track_safe(
                target_t, fixed_t, before_model.tracks, before_model.vias, delta, profile.min_trace_clearance_mm, before_model.pads
            )
            if ok_nudge:
                if not dry_run:
                    editor.update_track_coords_mm(target_t.id, nx1, ny1, nx2, ny2)
                    modified = True
                actions.append(
                    FixAction(
                        tier=2, rule_id="min_trace_clearance", primitive_id=target_t.id, net=target_t.net,
                        status="FIXED", detail=f"走线 {target_t.id} 沿法向安全平移 {delta:.3f}mm",
                    )
                )
            else:
                actions.append(
                    FixAction(
                        tier=3, rule_id="min_trace_clearance", primitive_id=viol.primitive_id, net=viol.net,
                        status="DEADLOCK", detail=reason,
                    )
                )
                prop = suggest_profile_upgrade("min_trace_clearance", viol.primitive_id, viol.measured_mm, profile.key, reason)
                if prop:
                    proposals.append(prop)

    # --- Tier 1: Copper Pour Setback from Board Edge ---
    edge_metric = next((m for m in before_report.metrics if m.rule_id == "board_edge_clearance"), None)
    board_poly: Polygon | None = None
    closed_polys = [o for o in before_model.outlines if o.closed and len(o.points_mm) >= 4]
    if closed_polys:
        valid = [Polygon(o.points_mm) for o in closed_polys]
        valid = [p for p in valid if not p.is_empty and p.area > 0]
        if valid:
            board_poly = max(valid, key=lambda p: p.area)
    if board_poly is None and before_model.outlines:
        from shapely.ops import polygonize

        segs = []
        for o in before_model.outlines:
            pts_r = [(round(x, 2), round(y, 2)) for x, y in o.points_mm]
            for idx in range(len(pts_r) - 1):
                if pts_r[idx] != pts_r[idx + 1]:
                    segs.append(LineString([pts_r[idx], pts_r[idx + 1]]))
        if segs:
            polys = [p for p in polygonize(segs) if not p.is_empty and p.area > 0]
            if polys:
                board_poly = max(polys, key=lambda p: p.area)

    if edge_metric and edge_metric.violations and board_poly is not None:
        safe_zone = board_poly.buffer(-profile.min_board_edge_clearance_mm)
        pour_by_id = {p.id: p for p in before_model.pours}
        for viol in edge_metric.violations:
            p = pour_by_id.get(viol.primitive_id)
            if not p:
                continue
            shrunk = pour_to_polygon(p).intersection(safe_zone)
            if shrunk.geom_type == "MultiPolygon":
                shrunk = max(shrunk.geoms, key=lambda g: g.area)
            if shrunk.geom_type == "Polygon" and not shrunk.is_empty:
                pts = list(shrunk.exterior.coords)
                if not dry_run:
                    if editor.update_pour_poly_mm(p.id, [(float(x), float(y)) for x, y in pts]):
                        modified = True
                actions.append(
                    FixAction(
                        tier=1, rule_id="board_edge_clearance", primitive_id=p.id, net=p.net,
                        status="FIXED", detail=f"铺铜边界内缩至距板边 >= {profile.min_board_edge_clearance_mm:.2f}mm",
                    )
                )

    # --- Tier 1: Silkscreen over Pad 8-direction Nudge (ATTR Designators + STRING labels) ---
    silk_metric = next((m for m in before_report.metrics if m.rule_id == "silkscreen_over_pad"), None)
    if silk_metric and silk_metric.violations:
        silk_by_id = {s.id: s for s in before_model.silkscreens}
        pad_polys = [(pad.layer_id, pad_to_polygon(pad).buffer(0.06)) for pad in before_model.pads]
        dirs = [(1, 0), (-1, 0), (0, 1), (0, -1), (0.707, 0.707), (-0.707, 0.707), (0.707, -0.707), (-0.707, -0.707)]
        for viol in silk_metric.violations:
            s = silk_by_id.get(viol.primitive_id)
            if not s:
                continue
            target_pad_layer = 1 if s.layer_id == 3 else 2
            moved = False
            for step in range(1, 13):
                dist = step * 0.25
                for dx, dy in dirs:
                    nx, ny = s.x_mm + dx * dist, s.y_mm + dy * dist
                    cand = box(nx - s.width_mm / 2, ny - s.height_mm / 2, nx + s.width_mm / 2, ny + s.height_mm / 2)
                    if board_poly and not board_poly.contains(cand):
                        continue
                    if any(
                        (pl == MULTI_LAYER_ID or pl == target_pad_layer) and cand.intersects(pg)
                        for pl, pg in pad_polys
                    ):
                        continue
                    if not dry_run:
                        editor.update_silkscreen_pos_mm(s.id, nx, ny)
                        modified = True
                    actions.append(
                        FixAction(
                            tier=1, rule_id="silkscreen_over_pad", primitive_id=s.id,
                            status="FIXED", detail=f"丝印 '{s.text}' 平移 {dist:.2f}mm 避让焊盘",
                        )
                    )
                    moved = True
                    break
                if moved:
                    break

    if modified and not dry_run:
        editor.save()

    after_model = parse_eprj3(proj_path)
    after_report = run_dfm_scan(after_model, profile)
    inv = verify_invariants(before_model, after_model, before_report, after_report)
    if simulate_invariant_failure:
        inv = InvariantResult(passed=False, reasons=["模拟不变量门禁失败（触发原子快照回滚）"])

    rolled_back = False
    if not inv.passed and not dry_run and snap_mgr is not None and snap0 is not None:
        snap_mgr.restore_snapshot(snap0)
        rolled_back = True
        after_model = parse_eprj3(proj_path)
        after_report = run_dfm_scan(after_model, profile)
        for act in actions:
            if act.status == "FIXED":
                act.status = "ROLLED_BACK"

    return FixResult(
        project_name=before_model.project_name,
        profile_key=profile.key,
        run_id=run_id,
        dry_run=dry_run,
        rolled_back=rolled_back,
        rollback_reasons=inv.reasons if rolled_back else [],
        before_report=before_report,
        after_report=after_report,
        invariant_result=inv,
        actions=actions,
        upgrade_proposals=proposals,
    )
