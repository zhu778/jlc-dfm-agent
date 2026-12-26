"""Deterministic tool registry exposed to LLM tool-calling."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from jlc_dfm_agent.adapters.eda_cli import run_native_pcb_drc
from jlc_dfm_agent.dfm_engine import run_dfm_scan, select_profile
from jlc_dfm_agent.eprj3_parser import parse_eprj3
from jlc_dfm_agent.fixer.deadlock import suggest_profile_upgrade
from jlc_dfm_agent.fixer.engine import run_fix
from jlc_dfm_agent.guard.snapshot import SnapshotManager

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "inspect_circuit_context",
            "description": "读取器件清单、引脚与网络拓扑连接，用于语义识别阻抗受控的 USB 差分对（如 TYPE-C A6/A7/B6/B7）、晶振或射频网络（即使网络名为 NET_12 等非典型名）。注意：普通电源/地（VBUS/GND/+5V）无需锁定。",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "description": ".eprj3 工程目录路径"},
                },
                "required": ["project_dir"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_drc_root_cause",
            "description": "根据坐标或网络名反查附近的器件、焊盘与走线，用于定位回滚或原生 DRC 报错的物理根因。",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "description": ".eprj3 工程目录路径"},
                    "x_mm": {"type": "number", "description": "报错点 X 坐标 (mm)"},
                    "y_mm": {"type": "number", "description": "报错点 Y 坐标 (mm)"},
                    "net": {"type": "string", "description": "关联网络名称"},
                },
                "required": ["project_dir"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scan_board",
            "description": "解析 .eprj3 工程并按指定嘉立创工艺档位运行精确几何 DFM 扫描，返回违规统计与坐标明细。",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "description": ".eprj3 工程目录路径"},
                    "profile": {
                        "type": "string",
                        "description": "工艺档位: jlc_2layer_standard | jlc_4layer_standard | jlc_6layer_precision（可省略自动匹配）",
                    },
                },
                "required": ["project_dir"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_dfm_fix",
            "description": "执行分层闭环 DFM 自动修复（先备份原子快照，执行 Tier 1/2 修复并校验四道不变量，死锁或失败则回滚）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "description": ".eprj3 工程目录路径"},
                    "profile": {"type": "string", "description": "工艺档位"},
                    "locked_nets": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "仅锁定阻抗受控的高速差分对（如 USB DP/DN）、晶振或射频网络名列表；切勿传入 VBUS/GND/+5V 等普通电源地网络",
                    },
                },
                "required": ["project_dir"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_craft_upgrade",
            "description": "当存在物理死锁（DEADLOCK）时，求解可消除冲突的最低成本嘉立创工艺升级档位。",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "description": ".eprj3 工程目录路径"},
                    "current_profile": {"type": "string", "description": "当前工艺档位"},
                },
                "required": ["project_dir"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "verify_native_drc",
            "description": "调用本地嘉立创 EDA Pro 无头 CLI 执行 format validate 与原生 PCB_Drc.check 验证。",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "description": ".eprj3 工程目录路径"},
                },
                "required": ["project_dir"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rollback_snapshot",
            "description": "从指定 run_id 的 step_0 快照原子恢复工程目录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_dir": {"type": "string", "description": ".eprj3 工程目录路径"},
                    "run_id": {"type": "string", "description": "快照批次 run_id"},
                },
                "required": ["project_dir", "run_id"],
            },
        },
    },
]


def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute a registered tool deterministically and return a compact JSON-serializable dict."""
    if name == "inspect_circuit_context":
        proj = Path(arguments["project_dir"])
        model = parse_eprj3(proj)
        comp_pins: dict[str, list[dict[str, str]]] = {}
        for pad in model.pads:
            if pad.net:
                comp_pins.setdefault(pad.designator, []).append({"pad": pad.pad_num, "net": pad.net})

        _HS_RE = re.compile(
            r"(USB|TYPE-?C|HDMI|MIPI|ETH|XTAL|CRYSTAL|\bOSC\b|\bANT\b|\bRF\b|WIFI|BLE|\bBT\b|晶振|天线|射频)",
            re.IGNORECASE,
        )

        def _comp_priority(designator: str, value: str, desc: str) -> int:
            blob = f"{designator} {value} {desc}"
            if _HS_RE.search(blob):
                return 0
            des = designator.upper()
            if des.startswith(("Y", "X")):
                return 0
            if des.startswith("U"):
                return 1
            if des.startswith(("J", "CN", "P")):
                return 2
            return 3

        ctx = []
        high_speed_candidates = []
        for c in model.components:
            entry = {
                "designator": c.designator,
                "value": c.value,
                "description": c.description[:80],
                "connected_pins": comp_pins.get(c.designator, [])[:16],
            }
            prio = _comp_priority(c.designator, c.value, c.description)
            ctx.append((prio, c.designator, entry))
            if prio == 0 and entry["connected_pins"]:
                high_speed_candidates.append(entry)
        ctx.sort(key=lambda item: (item[0], item[1]))
        return {
            "project_name": model.project_name,
            "net_count": len(model.nets),
            "high_speed_interface_components": high_speed_candidates,
            "components": [item[2] for item in ctx],
            "lock_policy": "请重点核查 high_speed_interface_components 中的引脚连接：仅锁定实际连接到 USB DP/DN(A6/A7/B6/B7)、晶振或射频天线的网络；若无此类连接，apply_dfm_fix 的 locked_nets 必须传空列表 []，切勿锁定 VBUS/GND/+5V 等普通电源地网络。",
        }

    if name == "inspect_drc_root_cause":
        proj = Path(arguments["project_dir"])
        model = parse_eprj3(proj)
        qx = arguments.get("x_mm")
        qy = arguments.get("y_mm")
        qnet = arguments.get("net")
        nearby_pads = []
        for p in model.pads:
            if qnet and p.net == qnet:
                nearby_pads.append(f"{p.designator}.{p.pad_num}({p.net})@({p.x_mm:.2f},{p.y_mm:.2f})")
            elif qx is not None and qy is not None and ((p.x_mm - qx) ** 2 + (p.y_mm - qy) ** 2) <= 4.0:
                nearby_pads.append(f"{p.designator}.{p.pad_num}({p.net})@({p.x_mm:.2f},{p.y_mm:.2f})")
        nearby_tracks = [
            f"{t.id}({t.net},w={t.width_mm:.3f}mm)"
            for t in model.tracks
            if (qnet and t.net == qnet)
            or (qx is not None and qy is not None and ((t.x1_mm - qx) ** 2 + (t.y1_mm - qy) ** 2) <= 4.0)
        ]
        return {"nearby_pads": nearby_pads[:12], "nearby_tracks": nearby_tracks[:12]}

    if name == "scan_board":
        proj = Path(arguments["project_dir"])
        model = parse_eprj3(proj)
        prof = select_profile(model, profile_key=arguments.get("profile"))
        rep = run_dfm_scan(model, prof)
        return {
            "project_name": rep.project_name,
            "profile_key": rep.profile_key,
            "passed": rep.passed,
            "board_size_mm": rep.board_size_mm,
            "stats": rep.stats,
            "failing_metrics": [
                {
                    "rule_id": m.rule_id,
                    "violation_count": m.violation_count,
                    "measured_mm": m.measured_mm,
                    "limit_mm": m.limit_mm,
                    "sample_violations": [v.model_dump() for v in m.violations[:5]],
                }
                for m in rep.metrics
                if m.status == "fail"
            ],
        }

    if name == "apply_dfm_fix":
        res = run_fix(
            project_dir=arguments["project_dir"],
            profile_key=arguments.get("profile"),
            locked_nets=set(arguments.get("locked_nets") or []),
            dry_run=False,
        )
        return {
            "run_id": res.run_id,
            "before_passed": res.before_report.passed,
            "after_passed": res.after_report.passed,
            "rolled_back": res.rolled_back,
            "invariant_passed": res.invariant_result.passed,
            "actions": [a.model_dump() for a in res.actions],
            "upgrade_proposals": [p.model_dump() for p in res.upgrade_proposals],
        }

    if name == "propose_craft_upgrade":
        proj = Path(arguments["project_dir"])
        model = parse_eprj3(proj)
        prof = select_profile(model, profile_key=arguments.get("current_profile"))
        rep = run_dfm_scan(model, prof)
        proposals = []
        for m in rep.metrics:
            if m.status == "fail" and m.measured_mm is not None:
                prop = suggest_profile_upgrade(
                    m.rule_id, m.violations[0].primitive_id if m.violations else "-", m.measured_mm, prof.key, m.title
                )
                if prop:
                    proposals.append(prop.model_dump())
        return {"current_profile": prof.key, "proposals": proposals}

    if name == "verify_native_drc":
        drc = run_native_pcb_drc(arguments["project_dir"])
        return {
            "status": drc.status,
            "format_valid": drc.format_valid,
            "category_count": drc.category_count,
            "error_message": drc.error_message,
        }

    if name == "rollback_snapshot":
        proj = Path(arguments["project_dir"]).resolve()
        run_id = str(arguments["run_id"])
        snap_mgr = SnapshotManager(proj, run_id)
        snap0 = snap_mgr.root / "step_0"
        if not snap0.is_dir():
            return {"ok": False, "error": f"Snapshot not found: {snap0}"}
        ok = snap_mgr.restore_snapshot(snap0)
        return {"ok": ok, "run_id": run_id}

    raise ValueError(f"Unknown tool: {name}")


def parse_tool_arguments(raw_args: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if not raw_args or not raw_args.strip():
        return {}
    return json.loads(raw_args)
