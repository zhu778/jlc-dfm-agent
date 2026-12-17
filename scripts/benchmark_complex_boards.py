"""Convert and benchmark real multi-layer KiCad boards via kicad-to-easyeda-eprj3 + jlc-dfm."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from jlc_dfm_agent.adapters.eda_cli import validate_epcb2_format
from jlc_dfm_agent.dfm_engine import run_dfm_scan, select_profile
from jlc_dfm_agent.eprj3_parser import parse_eprj3
from jlc_dfm_agent.fixer.engine import run_fix

ROOT = Path(__file__).resolve().parents[1]
CONVERTER = Path(r"E:\eda比赛\GitHub\official\kicad-to-easyeda-eprj3\scripts\convert-kicad.js")
KICAD_DEMOS = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "KiCad" / "10.0" / "share" / "kicad" / "demos"
OUT_BASE = Path(r"E:\eda比赛\GitHub\benchmarks\_eprj3_out")


def convert_kicad(src_dir: Path, dst_dir: Path) -> bool:
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    proc = subprocess.run(
        ["node", str(CONVERTER), "convert", str(src_dir), str(dst_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    return proc.returncode == 0 and dst_dir.is_dir()


def main() -> None:
    targets = [
        ("KiCad10: StickHub", KICAD_DEMOS / "stickhub"),
        ("KiCad10: RoyalBlue54L-Feather", KICAD_DEMOS / "royalblue54L_feather"),
        ("KiCad10: CM5 Minima", KICAD_DEMOS / "cm5_minima"),
        (
            "OpenSource 6L: Protocentral Pulse v4",
            Path(r"E:\eda比赛\GitHub\benchmarks\protocentral_pulse_hardware\hardware"),
        ),
    ]

    rows: list[str] = [
        "# 真实开源多层板 DFM 压测报告 (`REAL_BOARD_BENCHMARK`)",
        "",
        "使用官方 `kicad-to-easyeda-eprj3` 将本地 KiCad 10 Demo 与 GitHub 开源 4/6 层硬件工程转换为 `.eprj3` 后，经 `lceda-pro format validate` 校验并运行 `jlc-dfm scan` 与 `jlc-dfm fix` 的实测结果：",
        "",
        "| 工程来源 | 铜箔层 | 尺寸 (mm) | 器件/走线/过孔 | `format validate` | 修复前 DFM | 修复后 DFM | 修复/死锁动作 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]

    for label, src in targets:
        if not src.is_dir():
            rows.append(f"| {label} | - | - | - | SKIP (路径不存在) | - | - | - |")
            continue
        slug = src.name.replace(" ", "_")
        eprj3_dir = OUT_BASE / slug
        if not convert_kicad(src, eprj3_dir):
            rows.append(f"| {label} | - | - | - | CONV_FAIL | - | - | - |")
            continue

        fmt_ok, _ = validate_epcb2_format(eprj3_dir)
        model = parse_eprj3(eprj3_dir)
        prof = select_profile(model)
        before = run_dfm_scan(model, prof)

        with tempfile.TemporaryDirectory(prefix="jlcbench_") as td:
            work = Path(td) / slug
            shutil.copytree(eprj3_dir, work)
            fix_res = run_fix(work, profile_key=prof.key)

        fixed_n = sum(1 for a in fix_res.actions if a.status == "FIXED")
        dead_n = sum(1 for a in fix_res.actions if a.status == "DEADLOCK")
        size_s = f"{before.board_size_mm[0]}×{before.board_size_mm[1]}" if before.board_size_mm else "-"
        stats_s = f"{before.stats['components']}/{before.stats['tracks']}/{before.stats['vias']}"
        b_st = "PASS" if before.passed else f"FAIL ({sum(m.violation_count for m in before.metrics if m.status=='fail')})"
        a_st = "PASS" if fix_res.after_report.passed else f"FAIL ({sum(m.violation_count for m in fix_res.after_report.metrics if m.status=='fail')})"
        rows.append(
            f"| {label} | {len(model.copper_layers)}L (`{prof.key}`) | {size_s} | {stats_s} | "
            f"{'PASS' if fmt_ok else 'FAIL'} | {b_st} | {a_st} | FIXED={fixed_n}, DEADLOCK={dead_n} |"
        )

    out_md = ROOT / "docs" / "REAL_BOARD_BENCHMARK.md"
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print("Wrote:", out_md)
    print("\n".join(rows))


if __name__ == "__main__":
    main()
