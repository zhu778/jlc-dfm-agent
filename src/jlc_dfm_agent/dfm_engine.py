"""Schema-driven PCB DFM rule engine using exact Shapely geometry & STRtree."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel
from shapely import affinity, make_valid
from shapely.geometry import LineString, Point, Polygon, box
from shapely.strtree import STRtree

from jlc_dfm_agent.eprj3_parser import MULTI_LAYER_ID, PadItem, PcbModel, PourItem, SilkscreenItem

Severity = Literal["pass", "warn", "fail", "not_applicable"]


class ProcessProfile(BaseModel):
    key: str
    name: str
    layers: int
    min_trace_width_mm: float
    rec_trace_width_mm: float
    min_trace_clearance_mm: float
    min_via_hole_mm: float
    min_via_diameter_mm: float
    rec_via_diameter_mm: float
    min_annular_ring_mm: float
    rec_annular_ring_mm: float
    min_pth_hole_mm: float
    min_board_edge_clearance_mm: float
    board_thickness_mm: float = 1.6
    max_via_aspect_ratio: float = 8.0


class Violation(BaseModel):
    rule_id: str
    severity: Literal["warn", "fail"]
    primitive_id: str
    net: str = ""
    layer_id: int | None = None
    x_mm: float | None = None
    y_mm: float | None = None
    measured_mm: float
    limit_mm: float
    message: str


class MetricResult(BaseModel):
    rule_id: str
    title: str
    status: Severity
    measured_mm: float | None = None
    limit_mm: float | None = None
    margin_mm: float | None = None
    violation_count: int = 0
    violations: list[Violation] = []
    note: str = ""


class DfmReport(BaseModel):
    project_name: str
    profile_key: str
    profile_name: str
    copper_layer_count: int
    board_size_mm: tuple[float, float] | None
    stats: dict[str, int]
    passed: bool
    metrics: list[MetricResult]


def pad_to_polygon(pad: PadItem) -> Polygon:
    """Convert an expanded PadItem into an exact Shapely Polygon in mm."""
    w = max(pad.width_mm, 0.05)
    h = max(pad.height_mm, 0.05)
    pt = pad.pad_type.upper()
    if pt == "OVAL":
        # Capsule / stadium: line segment along major axis buffered by minor_axis / 2
        if abs(w - h) < 1e-3:
            geom = Point(0.0, 0.0).buffer(w / 2.0, quad_segs=16)
        elif w > h:
            r = h / 2.0
            half_span = (w - h) / 2.0
            geom = LineString([(-half_span, 0.0), (half_span, 0.0)]).buffer(r, quad_segs=16)
        else:
            r = w / 2.0
            half_span = (h - w) / 2.0
            geom = LineString([(0.0, -half_span), (0.0, half_span)]).buffer(r, quad_segs=16)
    elif pt == "ELLIPSE":
        geom = affinity.scale(Point(0.0, 0.0).buffer(1.0, quad_segs=16), xfact=w / 2.0, yfact=h / 2.0)
    else:
        geom = box(-w / 2.0, -h / 2.0, w / 2.0, h / 2.0)

    if abs(pad.angle_deg) > 1e-3:
        geom = affinity.rotate(geom, pad.angle_deg, origin=(0.0, 0.0), use_radians=False)
    return affinity.translate(geom, xoff=pad.x_mm, yoff=pad.y_mm)


def silk_to_polygon(s: SilkscreenItem) -> Polygon:
    w = max(s.width_mm, 0.2)
    h = max(s.height_mm, 0.2)
    return box(s.x_mm - w / 2.0, s.y_mm - h / 2.0, s.x_mm + w / 2.0, s.y_mm + h / 2.0)


def pour_to_polygon(p: PourItem) -> Polygon:
    poly = Polygon(p.points_mm, p.holes_mm or None)
    if not poly.is_valid:
        poly = make_valid(poly)
        if poly.geom_type == "MultiPolygon":
            poly = max(poly.geoms, key=lambda g: g.area)
    return poly


def default_profiles_path() -> Path:
    repo_cand = Path(__file__).resolve().parents[2] / "rules" / "jlc_profiles.yaml"
    if repo_cand.is_file():
        return repo_cand
    return Path(__file__).resolve().parent / "_bundled" / "jlc_profiles.yaml"


def load_profiles(path: Path | None = None) -> dict[str, ProcessProfile]:
    cfg_path = path or default_profiles_path()
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    out: dict[str, ProcessProfile] = {}
    for key, data in (raw.get("profiles") or {}).items():
        out[key] = ProcessProfile(key=key, **data)
    return out


def select_profile(model: PcbModel, profile_key: str | None = None, profiles_path: Path | None = None) -> ProcessProfile:
    profiles = load_profiles(profiles_path)
    if profile_key:
        if profile_key not in profiles:
            raise ValueError(f"Unknown profile '{profile_key}'. Available: {', '.join(profiles)}")
        return profiles[profile_key]
    layers = len(model.copper_layers)
    if layers >= 6 and "jlc_6layer_precision" in profiles:
        return profiles["jlc_6layer_precision"]
    if layers >= 4 and "jlc_4layer_standard" in profiles:
        return profiles["jlc_4layer_standard"]
    return profiles["jlc_2layer_standard"]


def run_dfm_scan(model: PcbModel, profile: ProcessProfile) -> DfmReport:
    """Run all DFM checks on a parsed PcbModel against a JLCPCB ProcessProfile."""
    metrics: list[MetricResult] = []

    # 1. Board outline check (supports closed POLY and chained multi-segment LINE/ARC outlines)
    board_poly: Polygon | None = None
    closed_polys = [o for o in model.outlines if o.closed and len(o.points_mm) >= 4]
    if closed_polys:
        cands = [Polygon(o.points_mm) for o in closed_polys]
        valid = [p for p in cands if not p.is_empty and p.area > 0]
        if valid:
            board_poly = max(valid, key=lambda p: p.area)
    if board_poly is None and model.outlines:
        from shapely.ops import polygonize

        segs = []
        for o in model.outlines:
            pts = [(round(x, 2), round(y, 2)) for x, y in o.points_mm]
            for idx in range(len(pts) - 1):
                if pts[idx] != pts[idx + 1]:
                    segs.append(LineString([pts[idx], pts[idx + 1]]))
        if segs:
            polys = [p for p in polygonize(segs) if not p.is_empty and p.area > 0]
            if polys:
                board_poly = max(polys, key=lambda p: p.area)
    board_size: tuple[float, float] | None = None
    if model.board_bbox_mm:
        x0, y0, x1, y1 = model.board_bbox_mm
        board_size = (round(x1 - x0, 3), round(y1 - y0, 3))

    metrics.append(
        MetricResult(
            rule_id="board_outline",
            title="板框完整性检查",
            status="pass" if board_poly is not None else "fail",
            violation_count=0 if board_poly is not None else 1,
            note=f"{board_size[0]} x {board_size[1]} mm" if board_size else "未检测到闭合板框 (Layer 11)",
        )
    )

    # 2. Minimum trace width
    if not model.tracks:
        metrics.append(
            MetricResult(rule_id="min_trace_width", title="最小线宽检查", status="not_applicable", note="无铜箔走线")
        )
    else:
        min_w = min(t.width_mm for t in model.tracks)
        viols: list[Violation] = []
        for t in model.tracks:
            if t.width_mm < profile.min_trace_width_mm - 1e-4:
                viols.append(
                    Violation(
                        rule_id="min_trace_width",
                        severity="fail",
                        primitive_id=t.id,
                        net=t.net,
                        layer_id=t.layer_id,
                        x_mm=round((t.x1_mm + t.x2_mm) / 2, 3),
                        y_mm=round((t.y1_mm + t.y2_mm) / 2, 3),
                        measured_mm=round(t.width_mm, 4),
                        limit_mm=profile.min_trace_width_mm,
                        message=f"线宽 {t.width_mm:.3f}mm 小于工艺极限 {profile.min_trace_width_mm:.3f}mm",
                    )
                )
        status: Severity = "fail" if viols else ("warn" if min_w < profile.rec_trace_width_mm else "pass")
        metrics.append(
            MetricResult(
                rule_id="min_trace_width",
                title="最小线宽检查",
                status=status,
                measured_mm=round(min_w, 4),
                limit_mm=profile.min_trace_width_mm,
                margin_mm=round(min_w - profile.min_trace_width_mm, 4),
                violation_count=len(viols),
                violations=viols,
            )
        )

    # 3. Via hole, diameter, annular ring
    if not model.vias:
        for rid, title in [
            ("min_via_hole", "最小过孔孔径"),
            ("min_via_diameter", "最小过孔外径"),
            ("min_via_annular_ring", "过孔最小焊环"),
        ]:
            metrics.append(MetricResult(rule_id=rid, title=title, status="not_applicable", note="无过孔"))
    else:
        via_checks = [
            ("min_via_hole", "最小过孔孔径", lambda v: v.hole_mm, profile.min_via_hole_mm),
            ("min_via_diameter", "最小过孔外径", lambda v: v.diameter_mm, profile.min_via_diameter_mm),
            ("min_via_annular_ring", "过孔最小焊环", lambda v: v.annular_ring_mm, profile.min_annular_ring_mm),
        ]
        for rid, title, getter, limit in via_checks:
            min_val = min(getter(v) for v in model.vias)
            viols = []
            for v in model.vias:
                val = getter(v)
                if val < limit - 1e-4:
                    viols.append(
                        Violation(
                            rule_id=rid,
                            severity="fail",
                            primitive_id=v.id,
                            net=v.net,
                            x_mm=round(v.x_mm, 3),
                            y_mm=round(v.y_mm, 3),
                            measured_mm=round(val, 4),
                            limit_mm=limit,
                            message=f"{title} {val:.3f}mm 小于工艺极限 {limit:.3f}mm",
                        )
                    )
            metrics.append(
                MetricResult(
                    rule_id=rid,
                    title=title,
                    status="fail" if viols else "pass",
                    measured_mm=round(min_val, 4),
                    limit_mm=limit,
                    margin_mm=round(min_val - limit, 4),
                    violation_count=len(viols),
                    violations=viols,
                )
            )

    # 4. Trace-to-trace clearance via STRtree
    if len(model.tracks) < 2:
        metrics.append(
            MetricResult(
                rule_id="min_trace_clearance", title="线间最小安全间距", status="not_applicable", note="走线不足2条"
            )
        )
    else:
        by_layer: dict[int, list[tuple[LineString, float, str, str]]] = {}
        for t in model.tracks:
            ls = LineString([(t.x1_mm, t.y1_mm), (t.x2_mm, t.y2_mm)])
            by_layer.setdefault(t.layer_id, []).append((ls, t.width_mm, t.net, t.id))

        min_clr: float | None = None
        clr_viols: list[Violation] = []
        limit_clr = profile.min_trace_clearance_mm
        for lid, items in by_layer.items():
            if len(items) < 2:
                continue
            geoms = [it[0] for it in items]
            tree = STRtree(geoms)
            max_pad = max(it[1] for it in items) + limit_clr + 0.05
            seen_pairs: set[tuple[int, int]] = set()
            for i, (ls1, w1, net1, id1) in enumerate(items):
                for j in tree.query(ls1.buffer(max_pad)):
                    if j <= i:
                        continue
                    pair = (i, int(j))
                    if pair in seen_pairs:
                        continue
                    seen_pairs.add(pair)
                    ls2, w2, net2, id2 = items[j]
                    if net1 and net2 and net1 == net2:
                        continue
                    edge_dist = ls1.distance(ls2) - (w1 + w2) / 2.0
                    if min_clr is None or edge_dist < min_clr:
                        min_clr = edge_dist
                    if edge_dist < limit_clr - 1e-4:
                        c = ls1.centroid
                        clr_viols.append(
                            Violation(
                                rule_id="min_trace_clearance",
                                severity="fail",
                                primitive_id=f"{id1}<->{id2}",
                                net=f"{net1}/{net2}",
                                layer_id=lid,
                                x_mm=round(c.x, 3),
                                y_mm=round(c.y, 3),
                                measured_mm=round(edge_dist, 4),
                                limit_mm=limit_clr,
                                message=f"层{lid} 走线间距 {edge_dist:.3f}mm 小于 {limit_clr:.3f}mm",
                            )
                        )
        metrics.append(
            MetricResult(
                rule_id="min_trace_clearance",
                title="线间最小安全间距",
                status="fail" if clr_viols else "pass",
                measured_mm=round(min_clr, 4) if min_clr is not None else None,
                limit_mm=limit_clr,
                margin_mm=round(min_clr - limit_clr, 4) if min_clr is not None else None,
                violation_count=len(clr_viols),
                violations=clr_viols,
                note="" if min_clr is not None else "所有不同网络走线均远离安全阈",
            )
        )

    # 5. Track/Via-to-Pad clearance using expanded FOOTPRINT pads + STRtree
    if not model.pads or (not model.tracks and not model.vias):
        metrics.append(
            MetricResult(
                rule_id="pad_clearance",
                title="走线/过孔与焊盘安全间距",
                status="not_applicable",
                note="缺少展开焊盘或走线/过孔",
            )
        )
    else:
        pad_geoms = [pad_to_polygon(p) for p in model.pads]
        pad_tree = STRtree(pad_geoms)
        pad_limit = profile.min_trace_clearance_mm
        min_pad_clr: float | None = None
        pad_viols: list[Violation] = []

        for t in model.tracks:
            ls = LineString([(t.x1_mm, t.y1_mm), (t.x2_mm, t.y2_mm)])
            for pi in pad_tree.query(ls.buffer(t.width_mm / 2.0 + pad_limit + 0.05)):
                pad = model.pads[int(pi)]
                if pad.layer_id != MULTI_LAYER_ID and pad.layer_id != t.layer_id:
                    continue
                if t.net and pad.net and t.net == pad.net:
                    continue
                if not t.net or not pad.net:
                    continue
                dist = ls.distance(pad_geoms[int(pi)]) - t.width_mm / 2.0
                if min_pad_clr is None or dist < min_pad_clr:
                    min_pad_clr = dist
                if dist < pad_limit - 1e-4:
                    pad_viols.append(
                        Violation(
                            rule_id="pad_clearance",
                            severity="fail",
                            primitive_id=f"{t.id}->{pad.designator}.{pad.pad_num}",
                            net=f"{t.net}/{pad.net}",
                            layer_id=t.layer_id,
                            x_mm=round(pad.x_mm, 3),
                            y_mm=round(pad.y_mm, 3),
                            measured_mm=round(dist, 4),
                            limit_mm=pad_limit,
                            message=f"走线 {t.id}({t.net}) 距焊盘 {pad.designator}.{pad.pad_num}({pad.net}) 仅 {dist:.3f}mm",
                        )
                    )

        for v in model.vias:
            pt = Point(v.x_mm, v.y_mm)
            for pi in pad_tree.query(pt.buffer(v.diameter_mm / 2.0 + pad_limit + 0.05)):
                pad = model.pads[int(pi)]
                if v.net and pad.net and v.net == pad.net:
                    continue
                if not v.net or not pad.net:
                    continue
                dist = pt.distance(pad_geoms[int(pi)]) - v.diameter_mm / 2.0
                if min_pad_clr is None or dist < min_pad_clr:
                    min_pad_clr = dist
                if dist < pad_limit - 1e-4:
                    pad_viols.append(
                        Violation(
                            rule_id="pad_clearance",
                            severity="fail",
                            primitive_id=f"{v.id}->{pad.designator}.{pad.pad_num}",
                            net=f"{v.net}/{pad.net}",
                            x_mm=round(v.x_mm, 3),
                            y_mm=round(v.y_mm, 3),
                            measured_mm=round(dist, 4),
                            limit_mm=pad_limit,
                            message=f"过孔 {v.id}({v.net}) 距焊盘 {pad.designator}.{pad.pad_num}({pad.net}) 仅 {dist:.3f}mm",
                        )
                    )

        metrics.append(
            MetricResult(
                rule_id="pad_clearance",
                title="走线/过孔与焊盘安全间距",
                status="fail" if pad_viols else "pass",
                measured_mm=round(min_pad_clr, 4) if min_pad_clr is not None else None,
                limit_mm=pad_limit,
                margin_mm=round(min_pad_clr - pad_limit, 4) if min_pad_clr is not None else None,
                violation_count=len(pad_viols),
                violations=pad_viols,
            )
        )

    # 6. Board edge clearance (tracks, vias, and copper pours)
    if board_poly is None or (not model.tracks and not model.vias and not model.pours):
        metrics.append(
            MetricResult(
                rule_id="board_edge_clearance",
                title="铜箔距板边安全距离",
                status="not_applicable",
                note="缺少闭合板框或铜箔图元",
            )
        )
    else:
        boundary = board_poly.boundary
        edge_limit = profile.min_board_edge_clearance_mm
        min_edge: float | None = None
        edge_viols: list[Violation] = []
        for t in model.tracks:
            ls = LineString([(t.x1_mm, t.y1_mm), (t.x2_mm, t.y2_mm)])
            dist = ls.distance(boundary) - t.width_mm / 2.0
            if min_edge is None or dist < min_edge:
                min_edge = dist
            if dist < edge_limit - 1e-4:
                c = ls.centroid
                edge_viols.append(
                    Violation(
                        rule_id="board_edge_clearance",
                        severity="fail",
                        primitive_id=t.id,
                        net=t.net,
                        layer_id=t.layer_id,
                        x_mm=round(c.x, 3),
                        y_mm=round(c.y, 3),
                        measured_mm=round(dist, 4),
                        limit_mm=edge_limit,
                        message=f"走线距板边 {dist:.3f}mm 小于 {edge_limit:.3f}mm",
                    )
                )
        for v in model.vias:
            dist = Point(v.x_mm, v.y_mm).distance(boundary) - v.diameter_mm / 2.0
            if min_edge is None or dist < min_edge:
                min_edge = dist
            if dist < edge_limit - 1e-4:
                edge_viols.append(
                    Violation(
                        rule_id="board_edge_clearance",
                        severity="fail",
                        primitive_id=v.id,
                        net=v.net,
                        x_mm=round(v.x_mm, 3),
                        y_mm=round(v.y_mm, 3),
                        measured_mm=round(dist, 4),
                        limit_mm=edge_limit,
                        message=f"过孔距板边 {dist:.3f}mm 小于 {edge_limit:.3f}mm",
                    )
                )
        safe_zone = board_poly.buffer(-edge_limit)
        for p in model.pours:
            pp = pour_to_polygon(p)
            overflow = pp.difference(safe_zone)
            if not overflow.is_empty and overflow.area > 1e-4:
                c = overflow.centroid
                dist = max(0.0, pp.exterior.distance(boundary)) if pp.geom_type == "Polygon" else 0.0
                if min_edge is None or dist < min_edge:
                    min_edge = dist
                edge_viols.append(
                    Violation(
                        rule_id="board_edge_clearance",
                        severity="fail",
                        primitive_id=p.id,
                        net=p.net,
                        layer_id=p.layer_id,
                        x_mm=round(c.x, 3),
                        y_mm=round(c.y, 3),
                        measured_mm=round(dist, 4),
                        limit_mm=edge_limit,
                        message=f"铺铜 {p.id}(层{p.layer_id}) 越界板边安全内缩区 {edge_limit:.3f}mm",
                    )
                )

        metrics.append(
            MetricResult(
                rule_id="board_edge_clearance",
                title="铜箔距板边安全距离",
                status="fail" if edge_viols else "pass",
                measured_mm=round(min_edge, 4) if min_edge is not None else None,
                limit_mm=edge_limit,
                margin_mm=round(min_edge - edge_limit, 4) if min_edge is not None else None,
                violation_count=len(edge_viols),
                violations=edge_viols,
            )
        )

    # 7. Silkscreen over exposed pad (warning/fail with 0.10mm mask expansion)
    if not model.silkscreens or not model.pads:
        metrics.append(
            MetricResult(
                rule_id="silkscreen_over_pad",
                title="丝印压焊盘检查",
                status="not_applicable",
                note="缺少丝印或焊盘数据",
            )
        )
    else:
        pad_geoms_silk = [pad_to_polygon(p).buffer(0.05) for p in model.pads]
        pad_tree_silk = STRtree(pad_geoms_silk)
        silk_viols: list[Violation] = []
        for s in model.silkscreens:
            sp = silk_to_polygon(s)
            target_pad_layer = 1 if s.layer_id == 3 else 2
            for pi in pad_tree_silk.query(sp):
                pad = model.pads[int(pi)]
                if pad.layer_id != MULTI_LAYER_ID and pad.layer_id != target_pad_layer:
                    continue
                if sp.intersects(pad_geoms_silk[int(pi)]):
                    silk_viols.append(
                        Violation(
                            rule_id="silkscreen_over_pad",
                            severity="warn",
                            primitive_id=s.id,
                            net=pad.net,
                            layer_id=s.layer_id,
                            x_mm=round(s.x_mm, 3),
                            y_mm=round(s.y_mm, 3),
                            measured_mm=0.0,
                            limit_mm=0.05,
                            message=f"丝印 '{s.text}' 压盖焊盘 {pad.designator}.{pad.pad_num}",
                        )
                    )
                    break
        metrics.append(
            MetricResult(
                rule_id="silkscreen_over_pad",
                title="丝印压焊盘检查",
                status="warn" if silk_viols else "pass",
                violation_count=len(silk_viols),
                violations=silk_viols,
                note="丝印压焊盘将由制板厂削切" if silk_viols else "全部避开焊盘",
            )
        )

    # 8. Inner-layer trace width (4+ layer boards: layers 15..18)
    inner_tracks = [t for t in model.tracks if t.layer_id in {15, 16, 17, 18}]
    if not inner_tracks:
        metrics.append(
            MetricResult(
                rule_id="inner_layer_min_trace_width",
                title="内层最小线宽检查",
                status="not_applicable",
                note="无内电层信号走线",
            )
        )
    else:
        min_iw = min(t.width_mm for t in inner_tracks)
        iw_viols = [
            Violation(
                rule_id="inner_layer_min_trace_width",
                severity="fail",
                primitive_id=t.id,
                net=t.net,
                layer_id=t.layer_id,
                x_mm=round((t.x1_mm + t.x2_mm) / 2, 3),
                y_mm=round((t.y1_mm + t.y2_mm) / 2, 3),
                measured_mm=round(t.width_mm, 4),
                limit_mm=profile.min_trace_width_mm,
                message=f"内层({t.layer_id}) 线宽 {t.width_mm:.3f}mm 小于 {profile.min_trace_width_mm:.3f}mm",
            )
            for t in inner_tracks
            if t.width_mm < profile.min_trace_width_mm - 1e-4
        ]
        metrics.append(
            MetricResult(
                rule_id="inner_layer_min_trace_width",
                title="内层最小线宽检查",
                status="fail" if iw_viols else "pass",
                measured_mm=round(min_iw, 4),
                limit_mm=profile.min_trace_width_mm,
                margin_mm=round(min_iw - profile.min_trace_width_mm, 4),
                violation_count=len(iw_viols),
                violations=iw_viols,
            )
        )

    # 9. Via aspect ratio (board_thickness / hole_mm <= max_via_aspect_ratio)
    if not model.vias:
        metrics.append(
            MetricResult(rule_id="via_aspect_ratio", title="过孔厚径比检查", status="not_applicable", note="无过孔")
        )
    else:
        ar_viols: list[Violation] = []
        max_ar = 0.0
        for v in model.vias:
            ar = profile.board_thickness_mm / max(v.hole_mm, 1e-4)
            if ar > max_ar:
                max_ar = ar
            if ar > profile.max_via_aspect_ratio + 1e-3:
                ar_viols.append(
                    Violation(
                        rule_id="via_aspect_ratio",
                        severity="fail",
                        primitive_id=v.id,
                        net=v.net,
                        x_mm=round(v.x_mm, 3),
                        y_mm=round(v.y_mm, 3),
                        measured_mm=round(v.hole_mm, 4),
                        limit_mm=round(profile.board_thickness_mm / profile.max_via_aspect_ratio, 4),
                        message=f"过孔厚径比 {ar:.2f}:1 超过工艺上限 {profile.max_via_aspect_ratio:.1f}:1",
                    )
                )
        metrics.append(
            MetricResult(
                rule_id="via_aspect_ratio",
                title="过孔厚径比检查",
                status="fail" if ar_viols else "pass",
                measured_mm=round(min(v.hole_mm for v in model.vias), 4),
                limit_mm=round(profile.board_thickness_mm / profile.max_via_aspect_ratio, 4),
                violation_count=len(ar_viols),
                violations=ar_viols,
                note=f"最大厚径比 {max_ar:.2f}:1 (上限 {profile.max_via_aspect_ratio:.1f}:1)",
            )
        )

    # 10. DFA: Via-in-Pad (SMD solder wicking risk without resin-plug + copper-cap)
    smd_pads = [p for p in model.pads if p.hole_mm <= 0.0 and p.layer_id in (1, 2)]
    if not smd_pads or not model.vias:
        metrics.append(
            MetricResult(rule_id="via_in_pad", title="SMT 盘中孔吸锡风险 (DFA)", status="not_applicable", note="无 SMD 焊盘或过孔")
        )
    else:
        smd_geoms = [pad_to_polygon(p) for p in smd_pads]
        smd_tree = STRtree(smd_geoms)
        vip_viols: list[Violation] = []
        for v in model.vias:
            vp = Point(v.x_mm, v.y_mm).buffer(max(v.hole_mm / 2.0, 0.05))
            for idx in smd_tree.query(vp):
                if smd_geoms[idx].intersects(vp):
                    p = smd_pads[idx]
                    vip_viols.append(
                        Violation(
                            rule_id="via_in_pad",
                            severity="warn",
                            primitive_id=f"{v.id}->{p.designator}.{p.pad_num}",
                            net=v.net or p.net,
                            layer_id=p.layer_id,
                            x_mm=round(v.x_mm, 3),
                            y_mm=round(v.y_mm, 3),
                            measured_mm=round(v.hole_mm, 4),
                            limit_mm=0.0,
                            message=f"过孔 {v.id} 落入 SMD 焊盘 {p.designator}.{p.pad_num}（未选树脂塞孔电镀盖帽易吸锡虚焊）",
                        )
                    )
                    break
        metrics.append(
            MetricResult(
                rule_id="via_in_pad",
                title="SMT 盘中孔吸锡风险 (DFA)",
                status="warn" if vip_viols else "pass",
                violation_count=len(vip_viols),
                violations=vip_viols[:80],
                note=f"{len(vip_viols)} 处盘中孔需确认盘中孔塞孔盖帽工艺" if vip_viols else "无盘中孔吸锡风险",
            )
        )

    # 11. DFA: Component-to-Component Rework & Pick-and-Place Spacing (< 0.35mm advisory)
    comp_boxes_by_layer: dict[int, list[tuple[str, Polygon]]] = {1: [], 2: []}
    pads_by_comp: dict[tuple[int, str], list[PadItem]] = {}
    for p in smd_pads:
        if p.designator:
            pads_by_comp.setdefault((p.layer_id, p.designator), []).append(p)
    for (lid, des), cpads in pads_by_comp.items():
        if not cpads:
            continue
        xs = [p.x_mm - p.width_mm / 2.0 for p in cpads] + [p.x_mm + p.width_mm / 2.0 for p in cpads]
        ys = [p.y_mm - p.height_mm / 2.0 for p in cpads] + [p.y_mm + p.height_mm / 2.0 for p in cpads]
        comp_boxes_by_layer[lid].append((des, box(min(xs), min(ys), max(xs), max(ys))))

    rework_limit = 0.35
    cs_viols: list[Violation] = []
    min_cs = float("inf")
    for lid, items in comp_boxes_by_layer.items():
        if len(items) < 2:
            continue
        geoms = [g for _, g in items]
        ctree = STRtree(geoms)
        seen_pairs: set[tuple[int, int]] = set()
        for i, (des1, g1) in enumerate(items):
            for j in ctree.query(g1.buffer(rework_limit)):
                if j <= i or (i, j) in seen_pairs:
                    continue
                seen_pairs.add((i, j))
                d = g1.distance(geoms[j])
                if d < min_cs:
                    min_cs = d
                if 0.0 < d < rework_limit - 1e-4:
                    des2 = items[j][0]
                    c1 = g1.centroid
                    cs_viols.append(
                        Violation(
                            rule_id="component_spacing",
                            severity="warn",
                            primitive_id=f"{des1}<->{des2}",
                            layer_id=lid,
                            x_mm=round(c1.x, 3),
                            y_mm=round(c1.y, 3),
                            measured_mm=round(d, 4),
                            limit_mm=rework_limit,
                            message=f"器件 {des1} 与 {des2} 焊盘外包络间距 {d:.3f}mm 小于 0.350mm 返修建议值",
                        )
                    )
    if min_cs == float("inf"):
        metrics.append(
            MetricResult(rule_id="component_spacing", title="SMT 器件组装/返修间距 (DFA)", status="not_applicable", note="同面器件不足 2 颗")
        )
    else:
        metrics.append(
            MetricResult(
                rule_id="component_spacing",
                title="SMT 器件组装/返修间距 (DFA)",
                status="warn" if cs_viols else "pass",
                measured_mm=round(min_cs, 4),
                limit_mm=rework_limit,
                margin_mm=round(min_cs - rework_limit, 4),
                violation_count=len(cs_viols),
                violations=cs_viols[:80],
                note=f"{len(cs_viols)} 对器件低于 0.35mm 返修建议间距" if cs_viols else "全部满足 0.35mm 组装返修间距",
            )
        )

    # 12. Electrical Safety: IPC-2221 Power Rail Ampacity & Temp-Rise Estimate (1oz copper, ΔT=10°C)
    def _is_power_net(net_name: str) -> bool:
        u = net_name.upper().strip()
        if not u or "GND" in u:
            return False
        return any(k in u for k in ("VBUS", "5V", "3V3", "3.3V", "VCC", "VBAT", "VDD", "VIN", "PWR"))

    def _ipc2221_ampacity_1oz_10c(width_mm: float, is_outer: bool) -> float:
        w_mil = max(width_mm / 0.0254, 0.1)
        area_mil2 = w_mil * 1.378  # 1 oz = 35 um = 1.378 mil
        k_coeff = 0.048 if is_outer else 0.024
        return k_coeff * (10.0 ** 0.44) * (area_mil2 ** 0.725)

    pwr_tracks = [t for t in model.tracks if _is_power_net(t.net)]
    if not pwr_tracks:
        metrics.append(
            MetricResult(rule_id="power_trace_ampacity", title="电源走线载流估算 (IPC-2221)", status="not_applicable", note="未识别到电源轨走线")
        )
    else:
        min_amp = float("inf")
        min_pwr_w = float("inf")
        amp_viols: list[Violation] = []
        min_amp_limit = 0.50  # 0.5A advisory floor for main power rails at ΔT=10°C
        for t in pwr_tracks:
            amp = _ipc2221_ampacity_1oz_10c(t.width_mm, is_outer=(t.layer_id in (1, 2)))
            if amp < min_amp:
                min_amp = amp
                min_pwr_w = t.width_mm
            if amp < min_amp_limit:
                amp_viols.append(
                    Violation(
                        rule_id="power_trace_ampacity",
                        severity="warn",
                        primitive_id=t.id,
                        net=t.net,
                        layer_id=t.layer_id,
                        x_mm=round((t.x1_mm + t.x2_mm) / 2.0, 3),
                        y_mm=round((t.y1_mm + t.y2_mm) / 2.0, 3),
                        measured_mm=round(t.width_mm, 4),
                        limit_mm=0.254,
                        message=f"电源线 {t.id}({t.net}) 宽 {t.width_mm:.3f}mm，IPC-2221 1oz ΔT=10°C 载流仅 {amp:.2f}A (<0.50A)",
                    )
                )
        metrics.append(
            MetricResult(
                rule_id="power_trace_ampacity",
                title="电源走线载流估算 (IPC-2221)",
                status="warn" if amp_viols else "pass",
                measured_mm=round(min_pwr_w, 4),
                limit_mm=0.254,
                violation_count=len(amp_viols),
                violations=amp_viols[:80],
                note=f"最细电源轨 {min_pwr_w:.3f}mm ≈ {min_amp:.2f}A (@1oz, ΔT=10°C)",
            )
        )

    passed = all(m.status != "fail" for m in metrics)
    return DfmReport(
        project_name=model.project_name,
        profile_key=profile.key,
        profile_name=profile.name,
        copper_layer_count=len(model.copper_layers),
        board_size_mm=board_size,
        stats={
            "components": len(model.components),
            "pads": len(model.pads),
            "tracks": len(model.tracks),
            "vias": len(model.vias),
            "pours": len(model.pours),
            "nets": len(model.nets),
        },
        passed=passed,
        metrics=metrics,
    )
