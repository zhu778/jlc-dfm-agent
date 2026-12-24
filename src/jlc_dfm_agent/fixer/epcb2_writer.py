"""Deterministic in-place editor for .epcb2 line-record files."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from jlc_dfm_agent.eprj3_parser import MM_PER_MIL


class Epcb2Editor:
    """Reads and updates records in the main PCB segment of an .epcb2 file."""

    def __init__(self, pcb_file: str | Path) -> None:
        self.pcb_file = Path(pcb_file)
        self._lines: list[tuple[dict[str, Any] | None, dict[str, Any] | None, str]] = []
        self._pcb_start_idx: int = -1
        self._load()

    def _load(self) -> None:
        raw_lines = self.pcb_file.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        for idx, raw in enumerate(raw_lines):
            s = raw.strip()
            if not s or "||" not in s:
                self._lines.append((None, None, raw))
                continue
            outer_s, inner_s = s.split("||", 1)
            if inner_s.endswith("|"):
                inner_s = inner_s[:-1]
            try:
                outer = json.loads(outer_s)
                inner = json.loads(inner_s)
            except json.JSONDecodeError:
                self._lines.append((None, None, raw))
                continue
            if outer.get("type") == "DOCHEAD" and inner.get("docType") == "PCB":
                self._pcb_start_idx = idx
            self._lines.append((outer, inner, raw))

    def _find_pcb_record(self, rtype: str, rid: str) -> int | None:
        for idx in range(max(0, self._pcb_start_idx), len(self._lines)):
            outer, _, _ = self._lines[idx]
            if outer and outer.get("type") == rtype and str(outer.get("id", "")) == rid:
                return idx
        return None

    def update_track_width_mm(self, track_id: str, new_width_mm: float) -> bool:
        idx = self._find_pcb_record("LINE", track_id)
        if idx is None:
            return False
        outer, inner, _ = self._lines[idx]
        assert outer is not None and inner is not None
        inner["width"] = round(new_width_mm / MM_PER_MIL, 4)
        self._lines[idx] = (outer, inner, "")
        return True

    def update_track_coords_mm(
        self, track_id: str, x1_mm: float, y1_mm: float, x2_mm: float, y2_mm: float
    ) -> bool:
        idx = self._find_pcb_record("LINE", track_id)
        if idx is None:
            return False
        outer, inner, _ = self._lines[idx]
        assert outer is not None and inner is not None
        inner["startX"] = round(x1_mm / MM_PER_MIL, 4)
        inner["startY"] = round(y1_mm / MM_PER_MIL, 4)
        inner["endX"] = round(x2_mm / MM_PER_MIL, 4)
        inner["endY"] = round(y2_mm / MM_PER_MIL, 4)
        self._lines[idx] = (outer, inner, "")
        return True

    def update_via_mm(self, via_id: str, hole_mm: float, diameter_mm: float) -> bool:
        idx = self._find_pcb_record("VIA", via_id)
        if idx is None:
            return False
        outer, inner, _ = self._lines[idx]
        assert outer is not None and inner is not None
        inner["holeDiameter"] = round(hole_mm / MM_PER_MIL, 4)
        inner["viaDiameter"] = round(diameter_mm / MM_PER_MIL, 4)
        self._lines[idx] = (outer, inner, "")
        return True

    def update_silkscreen_pos_mm(self, prim_id: str, x_mm: float, y_mm: float) -> bool:
        for rtype in ("ATTR", "STRING"):
            idx = self._find_pcb_record(rtype, prim_id)
            if idx is not None:
                outer, inner, _ = self._lines[idx]
                assert outer is not None and inner is not None
                inner["x"] = round(x_mm / MM_PER_MIL, 4)
                inner["y"] = round(y_mm / MM_PER_MIL, 4)
                self._lines[idx] = (outer, inner, "")
                return True
        return False

    def update_pour_poly_mm(self, pour_id: str, pts_mm: list[tuple[float, float]]) -> bool:
        for rtype in ("POUR", "POURED", "FILL", "REGION"):
            idx = self._find_pcb_record(rtype, pour_id)
            if idx is not None:
                outer, inner, _ = self._lines[idx]
                assert outer is not None and inner is not None
                path_arr: list[Any] = []
                for k, (px, py) in enumerate(pts_mm):
                    if k == 1:
                        path_arr.append("L")
                    path_arr.append(round(px / MM_PER_MIL, 4))
                    path_arr.append(round(py / MM_PER_MIL, 4))
                old_path = inner.get("path")
                if isinstance(old_path, list) and old_path and isinstance(old_path[0], list):
                    inner["path"] = [path_arr]
                else:
                    inner["path"] = path_arr
                self._lines[idx] = (outer, inner, "")
                return True
        return False

    def add_board_outline_mm(self, min_x: float, min_y: float, max_x: float, max_y: float) -> str:
        x1 = round(min_x / MM_PER_MIL, 4)
        y1 = round(min_y / MM_PER_MIL, 4)
        x2 = round(max_x / MM_PER_MIL, 4)
        y2 = round(max_y / MM_PER_MIL, 4)
        oid = uuid.uuid4().hex[:16]
        outer = {"type": "POLY", "ticket": 9999, "id": oid}
        inner = {
            "partitionId": "",
            "groupId": 0,
            "netName": "",
            "layerId": 11,
            "width": 10,
            "path": [x1, y1, "L", x1, y2, x2, y2, x2, y1, x1, y1],
            "locked": False,
            "zIndex": -1,
            "specialColor": None,
            "polyType": "NORMAL",
        }
        self._lines.append((outer, inner, ""))
        return oid

    def save(self) -> None:
        out_lines: list[str] = []
        total = len(self._lines)
        for idx, (outer, inner, raw) in enumerate(self._lines):
            if outer is None or inner is None:
                out_lines.append(raw)
            else:
                suffix = "|" if idx < total - 1 else ""
                out_lines.append(
                    f"{json.dumps(outer, separators=(',', ':'), ensure_ascii=False)}||"
                    f"{json.dumps(inner, separators=(',', ':'), ensure_ascii=False)}{suffix}"
                )
        self.pcb_file.write_text("\n".join(out_lines), encoding="utf-8")
