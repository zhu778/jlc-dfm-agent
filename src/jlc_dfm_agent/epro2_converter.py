"""Convert EasyEDA Pro .epro2 archive files into .eprj3 folder projects."""

from __future__ import annotations

import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any


def unpack_epro2_to_eprj3(epro2_path: str | Path, out_dir: str | Path, overwrite: bool = True) -> Path:
    """Unpack an EasyEDA Pro `.epro2` zip archive into a valid `.eprj3` folder project.

    Extracts the primary live PCB document alongside its BLOB/SYMBOL/FOOTPRINT/DEVICE
    segments into `<out_dir>/pcb/<title>.epcb2` and generates `<out_dir>/<name>.eprj3`.
    """
    src = Path(epro2_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f".epro2 file not found: {src}")

    dst = Path(out_dir).resolve()
    with zipfile.ZipFile(src) as zf:
        epru_names = [n for n in zf.namelist() if n.lower().endswith(".epru")]
        if not epru_names:
            raise ValueError(f"No .epru stream found inside {src}")
        data = zf.read(epru_names[0]).decode("utf-8", errors="replace")
        pj: dict[str, Any] = {}
        for name in zf.namelist():
            if name.lower().endswith("project2.json"):
                try:
                    pj = json.loads(zf.read(name).decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    pj = {}
                break

    segs: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for raw_line in data.splitlines():
        s = raw_line.strip()
        if not s or "||" not in s:
            continue
        p0, p1 = s.split("||", 1)
        try:
            outer = json.loads(p0)
            inner = json.loads(p1.rstrip("|"))
        except json.JSONDecodeError:
            continue
        rtype = outer.get("type")
        if rtype == "DOCHEAD":
            if cur is not None:
                segs.append(cur)
            cur = {
                "docType": inner.get("docType"),
                "uuid": inner.get("uuid"),
                "head": inner,
                "meta": {},
                "deleted": False,
                "lines": [s],
            }
        elif cur is not None:
            cur["lines"].append(s)
            if rtype == "META":
                cur["meta"] = inner
            elif rtype == "DELETE_DOC":
                cur["deleted"] = True
    if cur is not None:
        segs.append(cur)

    live_pcbs = [s for s in segs if not s["deleted"] and s["docType"] == "PCB"]
    if not live_pcbs:
        raise ValueError(f"No live PCB document found in {src}")
    main_pcb = max(live_pcbs, key=lambda x: len(x["lines"]))
    pcb_title = str(main_pcb["meta"].get("title") or "PCB1").strip()
    safe_title = "".join(c if c not in r'\/:*?"<>|' else "_" for c in pcb_title) or "PCB1"

    if dst.exists():
        if not overwrite:
            raise FileExistsError(f"Output directory already exists: {dst}")
        shutil.rmtree(dst)
    (dst / "pcb").mkdir(parents=True)
    (dst / "panel").mkdir(parents=True)

    pcb_lines: list[str] = []
    for dt in ("BLOB", "SYMBOL", "FOOTPRINT", "DEVICE"):
        for seg in segs:
            if not seg["deleted"] and seg["docType"] == dt:
                for ln in seg["lines"]:
                    pcb_lines.append(ln if ln.endswith("|") else ln + "|")
    for ln in main_pcb["lines"]:
        pcb_lines.append(ln if ln.endswith("|") else ln + "|")
    if pcb_lines:
        pcb_lines[-1] = pcb_lines[-1].rstrip("|")

    epcb_path = dst / "pcb" / f"{safe_title}.epcb2"
    with open(epcb_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(pcb_lines))

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    board_uuid = str(main_pcb["meta"].get("board") or "board_1")
    manifest = {
        "name": dst.name,
        "owner_uuid": "0819f05c4eef4c71ace90d822a990e87",
        "creator_uuid": "0819f05c4eef4c71ace90d822a990e87",
        "created_at": now_str,
        "updated_at": now_str,
        "modifier_uuid": "0819f05c4eef4c71ace90d822a990e87",
        "content": pj.get("introduction", ""),
        "archive": False,
        "cbb_project": 0,
        "thumb": "",
        "ticket": 1,
        "g_ticket": 1,
        "boards": [],
        "block_symbol_attrs_groups": {},
        "default_sheet": "",
        "branch_uuid": "",
        "pcb_count": 1,
        "format": "folder",
        "profile": {
            "boards": {board_uuid: {"uuid": board_uuid, "title": "Board1", "zIndex": 1}},
            "schematics": {},
            "sheets": {},
            "pcbs": {
                main_pcb["uuid"]: {
                    "uuid": main_pcb["uuid"],
                    "title": safe_title,
                    "board": board_uuid,
                    "parent_uuid": "",
                    "source": "",
                    "version": str(main_pcb["head"].get("version", "1")),
                    "updateTime": int(main_pcb["head"].get("updateTime", 1)),
                }
            },
            "panels": {},
            "blockSymbols": {},
            "owner": {"uuid": "0819f05c4eef4c71ace90d822a990e87"},
            "simSchematics": {},
            "simulations": {},
        },
    }
    (dst / f"{dst.name}.eprj3").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return dst
