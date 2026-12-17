"""Schema-driven PCB DFM rule engine using exact Shapely geometry."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel
from shapely.geometry import LineString, Point, Polygon

from jlc_dfm_agent.eprj3_parser import PcbModel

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


def default_profiles_path() -> Path:
    return Path(__file__).resolve().parents[2] / "rules" / "jlc_profiles.yaml"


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

    # 1. Board outline check
    closed_polys = [o for o in model.outlines if o.closed and len(o.points_mm) >= 4]
    board_poly: Polygon | None = Polygon(closed_polys[0].points_mm) if closed_polys else None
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

    # 4. Trace-to-trace clearance (different nets on same layer)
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
            n = len(items)
            for i in range(n):
                ls1, w1, net1, id1 = items[i]
                b1 = ls1.bounds
                for j in range(i + 1, n):
                    ls2, w2, net2, id2 = items[j]
                    if net1 and net2 and net1 == net2:
                        continue
                    b2 = ls2.bounds
                    pad = (w1 + w2) / 2.0 + limit_clr + 0.05
                    if b1[2] + pad < b2[0] or b2[2] + pad < b1[0] or b1[3] + pad < b2[1] or b2[3] + pad < b1[1]:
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

    # 5. Board edge clearance
    if board_poly is None or (not model.tracks and not model.vias):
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

    # 6. Inner-layer trace width (4+ layer boards: layers 15..18)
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

    # 7. Via aspect ratio (board_thickness / hole_mm <= max_via_aspect_ratio)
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

    passed = all(m.status != "fail" for m in metrics)
    return DfmReport(
        project_name=model.project_name,
        profile_key=profile.key,
        profile_name=profile.name,
        copper_layer_count=len(model.copper_layers),
        board_size_mm=board_size,
        stats={
            "components": len(model.components),
            "tracks": len(model.tracks),
            "vias": len(model.vias),
            "nets": len(model.nets),
        },
        passed=passed,
        metrics=metrics,
    )
