"""Parser for EasyEDA Pro .eprj3 folder projects and .epcb2 line-record files."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel

MM_PER_MIL = 0.0254
COPPER_LAYER_IDS = {1, 2} | set(range(15, 47))
OUTLINE_LAYER_ID = 11
MULTI_LAYER_ID = 12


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
    angle_deg: float = 0.0
    pad_type: str = "RECT"
    hole_mm: float = 0.0


class ComponentItem(BaseModel):
    id: str
    designator: str
    layer_id: int
    x_mm: float
    y_mm: float
    angle_deg: float
    footprint_uuid: str = ""
    device_uuid: str = ""
    value: str = ""
    supplier_part: str = ""
    description: str = ""


class SilkscreenItem(BaseModel):
    id: str
    component_id: str = ""
    designator: str = ""
    layer_id: int
    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float
    text: str = ""
    is_designator: bool = False


class PourItem(BaseModel):
    id: str
    net: str
    layer_id: int
    points_mm: list[tuple[float, float]]
    holes_mm: list[list[tuple[float, float]]] = []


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
    silkscreens: list[SilkscreenItem] = []
    pours: list[PourItem] = []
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
    if path_arr and isinstance(path_arr[0], list):
        path_arr = path_arr[0]
    if path_arr and path_arr[0] == "R" and len(path_arr) >= 5:
        x = float(path_arr[1]) * MM_PER_MIL
        y = float(path_arr[2]) * MM_PER_MIL
        w = float(path_arr[3]) * MM_PER_MIL
        h = float(path_arr[4]) * MM_PER_MIL
        # R's y is top edge (y-up doc space): rect spans y in [y-h, y]
        return [(x, y), (x + w, y), (x + w, y - h), (x, y - h), (x, y)], True
    pts: list[tuple[float, float]] = []
    i = 0
    while i < len(path_arr):
        tok = path_arr[i]
        if isinstance(tok, str):
            i += 1
            if tok in ("ARC", "CARC") and i < len(path_arr) and isinstance(path_arr[i], (int, float)):
                i += 1  # skip leading sweep angle in EasyEDA Pro ARC/CARC path
            continue
        if i + 1 < len(path_arr) and isinstance(tok, (int, float)) and isinstance(path_arr[i + 1], (int, float)):
            pts.append((float(tok) * MM_PER_MIL, float(path_arr[i + 1]) * MM_PER_MIL))
            i += 2
        else:
            i += 1
    closed = len(pts) >= 3 and math.isclose(pts[0][0], pts[-1][0], abs_tol=1e-3) and math.isclose(
        pts[0][1], pts[-1][1], abs_tol=1e-3
    )
    return pts, closed


def _transform_point(lx: float, ly: float, cx: float, cy: float, angle_deg: float, mirrored: bool) -> tuple[float, float]:
    if mirrored:
        ly = -ly
    rad = math.radians(angle_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    gx = cx + lx * ca - ly * sa
    gy = cy + lx * sa + ly * ca
    return gx, gy


def _flip_layer(lid: int, mirrored: bool) -> int:
    if not mirrored:
        return lid
    return {1: 2, 2: 1, 3: 4, 4: 3, 5: 6, 6: 5}.get(lid, lid)


def parse_eprj3(project_dir: str | Path) -> PcbModel:
    """Parse an .eprj3 folder project (or .epro2 archive) and extract primary PCB geometry."""
    root = Path(project_dir).resolve()
    if root.is_file() and root.suffix.lower() == ".epro2":
        import tempfile

        from jlc_dfm_agent.epro2_converter import unpack_epro2_to_eprj3

        with tempfile.TemporaryDirectory(prefix="jlc_epro2_") as tmpdir:
            unpacked = unpack_epro2_to_eprj3(root, Path(tmpdir) / root.stem)
            model = parse_eprj3(unpacked)
            model.project_name = root.stem
            model.project_dir = str(root)
            return model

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

    # Index FOOTPRINT and DEVICE sub-segments for affine pad/silkscreen expansion & context
    footprints: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    devices: dict[str, dict[str, Any]] = {}
    for seg in segments:
        if seg.doc_type == "FOOTPRINT" and seg.uuid:
            footprints[seg.uuid] = seg.records
        elif seg.doc_type == "DEVICE" and seg.uuid:
            for outer, inner in seg.records:
                if outer.get("type") == "META":
                    devices[seg.uuid] = inner
                    break

    copper_layers: list[int] = []
    comp_attrs: dict[str, dict[str, str]] = {}
    attr_records: list[tuple[str, dict[str, Any]]] = []
    raw_components: list[tuple[str, dict[str, Any]]] = []
    pad_nets: dict[tuple[str, str], str] = {}
    tracks: list[TrackSeg] = []
    vias: list[ViaItem] = []
    outlines: list[OutlinePoly] = []
    silkscreens: list[SilkscreenItem] = []
    pours: list[PourItem] = []
    nets_set: set[str] = set()

    for outer, inner in pcb_seg.records:
        rtype = outer.get("type", "")
        rid = str(outer.get("id", ""))

        if rtype == "LAYER":
            lid = _layer_id(rid)
            if lid in COPPER_LAYER_IDS and inner.get("use", False):
                copper_layers.append(lid)

        elif rtype == "NET":
            # id can be "[\"NET\",\"VBUS\"]" or "VBUS"
            if rid.startswith("["):
                try:
                    arr = json.loads(rid)
                    if isinstance(arr, list) and len(arr) >= 2 and arr[1]:
                        nets_set.add(str(arr[1]))
                except json.JSONDecodeError:
                    pass
            elif rid:
                nets_set.add(rid)

        elif rtype == "ATTR":
            pid = str(inner.get("parentId") or "")
            key = str(inner.get("key") or "")
            val = str(inner.get("value") or "")
            if pid and key:
                comp_attrs.setdefault(pid, {})[key] = val
            attr_records.append((rid, inner))

        elif rtype == "PAD_NET":
            # id format: "PAD_NET,<compId>,<padNum>,<elemId>" or JSON array
            if rid.startswith("["):
                try:
                    parts = json.loads(rid)
                except json.JSONDecodeError:
                    parts = []
            else:
                parts = rid.split(",")
            if len(parts) >= 3:
                net_name = str(inner.get("padNet") or "")
                pad_nets[(str(parts[1]), str(parts[2]))] = net_name
                if net_name:
                    nets_set.add(net_name)

        elif rtype == "COMPONENT":
            raw_components.append((rid, inner))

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

        elif rtype in ("POUR", "POURED", "FILL", "REGION"):
            if rtype == "REGION" and str(inner.get("regionType") or "").upper() == "PROHIBIT":
                continue
            lid = _layer_id(inner.get("layerId", 0))
            if lid in COPPER_LAYER_IDS:
                net = str(inner.get("netName") or "")
                pts_mm, _ = _extract_poly_points(inner.get("path") or [])
                if len(pts_mm) >= 3:
                    pours.append(PourItem(id=rid, net=net, layer_id=lid, points_mm=pts_mm))

        elif rtype == "STRING":
            lid = _layer_id(inner.get("layerId", 0))
            if lid in (3, 4):
                txt = str(inner.get("text") or "")
                fh = float(inner.get("fontSize", 40.0)) * MM_PER_MIL
                fw = max(fh * max(1, len(txt)) * 0.65, fh)
                silkscreens.append(
                    SilkscreenItem(
                        id=rid,
                        layer_id=lid,
                        x_mm=float(inner.get("x", 0.0)) * MM_PER_MIL,
                        y_mm=float(inner.get("y", 0.0)) * MM_PER_MIL,
                        width_mm=fw,
                        height_mm=fh,
                        text=txt,
                        is_designator=False,
                    )
                )

    components: list[ComponentItem] = []
    comp_by_id: dict[str, ComponentItem] = {}
    pads: list[PadItem] = []

    for rid, inner in raw_components:
        attrs_inline = inner.get("attrs") or {}
        attrs_map = comp_attrs.get(rid, {})
        des = str(attrs_map.get("Designator") or attrs_inline.get("Designator") or rid)
        fp_uuid = str(attrs_map.get("Footprint") or "")
        dev_uuid = str(attrs_map.get("Device") or "")
        dev_meta = devices.get(dev_uuid, {})
        dev_attrs = dev_meta.get("attributes") or {}

        comp = ComponentItem(
            id=rid,
            designator=des,
            layer_id=_layer_id(inner.get("layerId", 1)),
            x_mm=float(inner.get("x", 0.0)) * MM_PER_MIL,
            y_mm=float(inner.get("y", 0.0)) * MM_PER_MIL,
            angle_deg=float(inner.get("angle", 0.0)),
            footprint_uuid=fp_uuid,
            device_uuid=dev_uuid,
            value=str(dev_attrs.get("Value") or dev_meta.get("title") or ""),
            supplier_part=str(dev_attrs.get("Supplier Part") or ""),
            description=str(dev_attrs.get("Description") or ""),
        )
        components.append(comp)
        comp_by_id[rid] = comp

        # Affine-expand FOOTPRINT PADs into global PCB coordinates
        if fp_uuid and fp_uuid in footprints:
            mirrored = comp.layer_id == 2
            fp_origin_x = 0.0
            fp_origin_y = 0.0
            for fp_outer, fp_inner in footprints[fp_uuid]:
                if fp_outer.get("type") == "CANVAS":
                    fp_origin_x = float(fp_inner.get("originX", 0.0))
                    fp_origin_y = float(fp_inner.get("originY", 0.0))
                    break
            for fp_outer, fp_inner in footprints[fp_uuid]:
                if fp_outer.get("type") != "PAD":
                    continue
                pad_id = f"{rid}.{fp_outer.get('id', '')}"
                pad_num = str(fp_inner.get("num") or "")
                net = pad_nets.get((rid, pad_num), str(fp_inner.get("netName") or ""))
                lx = (float(fp_inner.get("centerX", 0.0)) - fp_origin_x) * MM_PER_MIL
                ly = (float(fp_inner.get("centerY", 0.0)) - fp_origin_y) * MM_PER_MIL
                gx, gy = _transform_point(lx, ly, comp.x_mm, comp.y_mm, comp.angle_deg, mirrored)

                dpad = fp_inner.get("defaultPad") or {}
                w_mm = float(dpad.get("width", 0.0)) * MM_PER_MIL
                h_mm = float(dpad.get("height", 0.0)) * MM_PER_MIL
                pad_type = str(dpad.get("padType") or "RECT")
                raw_pad_ang = float(fp_inner.get("padAngle", 0.0))
                pad_ang = (-raw_pad_ang if mirrored else raw_pad_ang) + comp.angle_deg
                hole = fp_inner.get("hole") or {}
                hole_mm = float(hole.get("width", 0.0)) * MM_PER_MIL
                pad_layer = _flip_layer(_layer_id(fp_inner.get("layerId", 1)), mirrored)

                pads.append(
                    PadItem(
                        id=pad_id,
                        component_id=rid,
                        designator=des,
                        pad_num=pad_num,
                        net=net,
                        layer_id=pad_layer,
                        x_mm=gx,
                        y_mm=gy,
                        width_mm=w_mm,
                        height_mm=h_mm,
                        angle_deg=pad_ang,
                        pad_type=pad_type,
                        hole_mm=hole_mm,
                    )
                )

    # Also capture visible Designator ATTR silkscreens
    for attr_id, inner in attr_records:
        if inner.get("key") == "Designator" and inner.get("valueVisible", True):
            lid = _layer_id(inner.get("layerId", 3))
            if lid in (3, 4) and "x" in inner and "y" in inner:
                val = str(inner.get("value") or "")
                fh = float(inner.get("fontSize", 45.0)) * MM_PER_MIL
                fw = max(fh * max(1, len(val)) * 0.65, fh)
                pid = str(inner.get("parentId") or "")
                silkscreens.append(
                    SilkscreenItem(
                        id=attr_id,
                        component_id=pid,
                        designator=val,
                        layer_id=lid,
                        x_mm=float(inner.get("x", 0.0)) * MM_PER_MIL,
                        y_mm=float(inner.get("y", 0.0)) * MM_PER_MIL,
                        width_mm=fw,
                        height_mm=fh,
                        text=val,
                        is_designator=True,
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
        silkscreens=silkscreens,
        pours=pours,
        nets=sorted(nets_set),
        board_bbox_mm=bbox,
    )
