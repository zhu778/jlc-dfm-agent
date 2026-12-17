"""Parser for EasyEDA Pro .eprj3 folder projects and .epcb2 line-record files."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel

MM_PER_MIL = 0.0254
COPPER_LAYER_IDS = {1, 2, 15, 16, 17, 18}
OUTLINE_LAYER_ID = 11


class TrackSeg(BaseModel):
    id: str
    net: str
    layer_id: int
    x1_mm: float
    y1_mm: float
    x2_mm: float
    y2_mm: float
    width_mm: float


class ViaItem(BaseModel):
    id: str
    net: str
    x_mm: float
    y_mm: float
    hole_mm: float
    diameter_mm: float
    annular_ring_mm: float


class PadItem(BaseModel):
    id: str
    component_id: str
    designator: str
    pad_num: str
    net: str
    layer_id: int
    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float
    hole_mm: float


class ComponentItem(BaseModel):
    id: str
    designator: str
    layer_id: int
    x_mm: float
    y_mm: float
    angle_deg: float


class OutlinePoly(BaseModel):
    id: str
    points_mm: list[tuple[float, float]]
    closed: bool


class PcbModel(BaseModel):
    project_name: str
    project_dir: str
    pcb_file: str
    copper_layers: list[int]
    components: list[ComponentItem]
    pads: list[PadItem]
    tracks: list[TrackSeg]
    vias: list[ViaItem]
    outlines: list[OutlinePoly]
    nets: list[str]
    board_bbox_mm: tuple[float, float, float, float] | None = None


@dataclass
class _DocSegment:
    doc_type: str
    uuid: str
    records: list[tuple[dict[str, Any], dict[str, Any]]] = field(default_factory=list)


def _layer_id(val: Any) -> int:
    if isinstance(val, int):
        return val
    if isinstance(val, list) and len(val) >= 2:
        try:
            return int(val[1])
        except (TypeError, ValueError):
            return -1
    s = str(val or "").strip()
    if s.startswith("[") and s.endswith("]"):
        try:
            arr = json.loads(s)
            if isinstance(arr, list) and len(arr) >= 2:
                return int(arr[1])
        except (ValueError, TypeError, json.JSONDecodeError):
            pass
    if "," in s:
        try:
            return int(s.split(",")[1].strip("] "))
        except (TypeError, ValueError):
            return -1
    try:
        return int(s)
    except ValueError:
        return -1


def _parse_epcb2_segments(path: Path) -> list[_DocSegment]:
    segments: list[_DocSegment] = []
    cur: _DocSegment | None = None
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or "||" not in line:
            continue
        outer_s, inner_s = line.split("||", 1)
        if inner_s.endswith("|"):
            inner_s = inner_s[:-1]
        try:
            outer = json.loads(outer_s)
            inner = json.loads(inner_s)
        except json.JSONDecodeError:
            continue
        rtype = outer.get("type", "")
        if rtype == "DOCHEAD":
            cur = _DocSegment(
                doc_type=str(inner.get("docType", "")),
                uuid=str(inner.get("uuid", "")),
            )
            segments.append(cur)
        else:
            if cur is None:
                cur = _DocSegment(doc_type="", uuid="")
                segments.append(cur)
            cur.records.append((outer, inner))
    return segments


def _extract_poly_points(path_arr: list[Any]) -> tuple[list[tuple[float, float]], bool]:
    pts: list[tuple[float, float]] = []
    i = 0
    while i < len(path_arr):
        tok = path_arr[i]
        if isinstance(tok, str):
            i += 1
            continue
        if i + 1 < len(path_arr) and isinstance(tok, (int, float)) and isinstance(path_arr[i + 1], (int, float)):
            pts.append((float(tok) * MM_PER_MIL, float(path_arr[i + 1]) * MM_PER_MIL))
            i += 2
        else:
            i += 1
    closed = len(pts) >= 3 and math.isclose(pts[0][0], pts[-1][0], abs_tol=1e-4) and math.isclose(
        pts[0][1], pts[-1][1], abs_tol=1e-4
    )
    return pts, closed


def parse_eprj3(project_dir: str | Path) -> PcbModel:
    """Parse an .eprj3 folder project and extract the primary PCB geometry."""
    root = Path(project_dir).resolve()
    eprj3_files = list(root.glob("*.eprj3"))
    if not eprj3_files:
        raise FileNotFoundError(f"No .eprj3 index file found in {root}")

    idx = json.loads(eprj3_files[0].read_text(encoding="utf-8-sig", errors="replace"))
    project_name = str(idx.get("name") or root.name)

    epcb2_files = sorted(root.glob("pcb/*.epcb2"))
    if not epcb2_files:
        raise FileNotFoundError(f"No pcb/*.epcb2 file found in {root}")
    pcb_file = epcb2_files[0]

    segments = _parse_epcb2_segments(pcb_file)
    pcb_seg = next((s for s in reversed(segments) if s.doc_type == "PCB"), None)
    if pcb_seg is None:
        raise ValueError(f"No DOCHEAD docType=='PCB' segment found in {pcb_file}")

    # Collect footprint local pads indexed by parentId / component prefix if available,
    # and collect PAD_NET mappings from the PCB segment.
    copper_layers: list[int] = []
    components: list[ComponentItem] = []
    comp_by_id: dict[str, ComponentItem] = {}
    pad_nets: dict[tuple[str, str], str] = {}
    tracks: list[TrackSeg] = []
    vias: list[ViaItem] = []
    outlines: list[OutlinePoly] = []
    nets_set: set[str] = set()

    for outer, inner in pcb_seg.records:
        rtype = outer.get("type", "")
        rid = str(outer.get("id", ""))

        if rtype == "LAYER":
            lid = _layer_id(rid)
            if lid in COPPER_LAYER_IDS and inner.get("use", False):
                copper_layers.append(lid)

        elif rtype == "NET":
            if rid:
                nets_set.add(rid)

        elif rtype == "PAD_NET":
            # id format: "PAD_NET,<compId>,<padNum>,<elemId>"
            parts = rid.split(",")
            if len(parts) >= 3:
                net_name = str(inner.get("padNet") or "")
                pad_nets[(parts[1], parts[2])] = net_name
                if net_name:
                    nets_set.add(net_name)

        elif rtype == "COMPONENT":
            attrs = inner.get("attrs") or {}
            des = str(attrs.get("Designator") or rid)
            comp = ComponentItem(
                id=rid,
                designator=des,
                layer_id=_layer_id(inner.get("layerId", 1)),
                x_mm=float(inner.get("x", 0.0)) * MM_PER_MIL,
                y_mm=float(inner.get("y", 0.0)) * MM_PER_MIL,
                angle_deg=float(inner.get("angle", 0.0)),
            )
            components.append(comp)
            comp_by_id[rid] = comp

        elif rtype == "LINE":
            lid = _layer_id(inner.get("layerId", 0))
            net = str(inner.get("netName") or "")
            if net:
                nets_set.add(net)
            if lid in COPPER_LAYER_IDS:
                tracks.append(
                    TrackSeg(
                        id=rid,
                        net=net,
                        layer_id=lid,
                        x1_mm=float(inner.get("startX", 0.0)) * MM_PER_MIL,
                        y1_mm=float(inner.get("startY", 0.0)) * MM_PER_MIL,
                        x2_mm=float(inner.get("endX", 0.0)) * MM_PER_MIL,
                        y2_mm=float(inner.get("endY", 0.0)) * MM_PER_MIL,
                        width_mm=float(inner.get("width", 0.0)) * MM_PER_MIL,
                    )
                )
            elif lid == OUTLINE_LAYER_ID:
                outlines.append(
                    OutlinePoly(
                        id=rid,
                        points_mm=[
                            (float(inner.get("startX", 0.0)) * MM_PER_MIL, float(inner.get("startY", 0.0)) * MM_PER_MIL),
                            (float(inner.get("endX", 0.0)) * MM_PER_MIL, float(inner.get("endY", 0.0)) * MM_PER_MIL),
                        ],
                        closed=False,
                    )
                )

        elif rtype == "VIA":
            net = str(inner.get("netName") or "")
            if net:
                nets_set.add(net)
            hole_mm = float(inner.get("holeDiameter", 0.0)) * MM_PER_MIL
            diam_mm = float(inner.get("viaDiameter", 0.0)) * MM_PER_MIL
            vias.append(
                ViaItem(
                    id=rid,
                    net=net,
                    x_mm=float(inner.get("centerX", 0.0)) * MM_PER_MIL,
                    y_mm=float(inner.get("centerY", 0.0)) * MM_PER_MIL,
                    hole_mm=hole_mm,
                    diameter_mm=diam_mm,
                    annular_ring_mm=max(0.0, (diam_mm - hole_mm) / 2.0),
                )
            )

        elif rtype == "POLY":
            lid = _layer_id(inner.get("layerId", 0))
            if lid == OUTLINE_LAYER_ID:
                pts_mm, closed = _extract_poly_points(inner.get("path") or [])
                if pts_mm:
                    outlines.append(OutlinePoly(id=rid, points_mm=pts_mm, closed=closed))

    # Extract pads directly present in PCB segment (if any) or from component-scoped PAD records
    pads: list[PadItem] = []
    for outer, inner in pcb_seg.records:
        if outer.get("type") != "PAD":
            continue
        rid = str(outer.get("id", ""))
        comp_id = str(inner.get("parentId") or "")
        comp = comp_by_id.get(comp_id)
        pad_num = str(inner.get("num") or "")
        net = str(inner.get("netName") or pad_nets.get((comp_id, pad_num), ""))
        hole = inner.get("hole") or {}
        hole_mm = float(hole.get("width", 0.0)) * MM_PER_MIL
        pads.append(
            PadItem(
                id=rid,
                component_id=comp_id,
                designator=comp.designator if comp else "",
                pad_num=pad_num,
                net=net,
                layer_id=_layer_id(inner.get("layerId", 1)),
                x_mm=float(inner.get("centerX", 0.0)) * MM_PER_MIL,
                y_mm=float(inner.get("centerY", 0.0)) * MM_PER_MIL,
                width_mm=float(inner.get("width", 0.0)) * MM_PER_MIL,
                height_mm=float(inner.get("height", 0.0)) * MM_PER_MIL,
                hole_mm=hole_mm,
            )
        )

    all_outline_pts = [p for o in outlines for p in o.points_mm]
    bbox: tuple[float, float, float, float] | None = None
    if all_outline_pts:
        xs = [p[0] for p in all_outline_pts]
        ys = [p[1] for p in all_outline_pts]
        bbox = (min(xs), min(ys), max(xs), max(ys))

    return PcbModel(
        project_name=project_name,
        project_dir=str(root),
        pcb_file=str(pcb_file),
        copper_layers=sorted(set(copper_layers)) or [1, 2],
        components=components,
        pads=pads,
        tracks=tracks,
        vias=vias,
        outlines=outlines,
        nets=sorted(nets_set),
        board_bbox_mm=bbox,
    )
