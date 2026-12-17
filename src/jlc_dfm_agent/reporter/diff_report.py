"""Generate before/after JSON and Markdown DFM + Native DRC diff reports."""

from __future__ import annotations

from pathlib import Path

from jlc_dfm_agent.adapters.eda_cli import NativeDrcResult
from jlc_dfm_agent.fixer.engine import FixResult


def render_diff_markdown(
    res: FixResult,
    native_drc: NativeDrcResult | None = None,
    has_visual_diff: bool = False,
) -> str:
    """Render a human-readable Markdown comparison report."""
    lines: list[str] = [
        f"# JLC-DFM-Agent 闭环审查与修复报告",
        "",
        f"- **工程名称**: `{res.project_name}`",
        f"- **工艺档位**: `{res.before_report.profile_name}` (`{res.profile_key}`)",
        f"- **运行批次**: `{res.run_id}` (`dry_run={res.dry_run}`)",
        f"- **原子回滚**: {'是 (' + '; '.join(res.rollback_reasons) + ')' if res.rolled_back else '否'}",
        f"- **Shapely DFM 状态**: `{'PASS' if res.before_report.passed else 'FAIL'}` → `{'PASS' if res.after_report.passed else 'FAIL'}`",
        f"- **四道不变量校验**: `{'PASS' if res.invariant_result.passed else 'FAIL'}`",
    ]
    if native_drc is not None:
        lines.append(
            f"- **嘉立创 EDA 原生 DRC**: `{native_drc.status}`"
            + (f"（格式校验: {'PASS' if native_drc.format_valid else 'FAIL'}，违规类目: {native_drc.category_count}）" if native_drc.format_valid is not None else "")
        )

    lines.extend([
        "",
        "## 一、修复前后 DFM 指标对比",
        "",
        "| 规则 ID | 检查项 | 修复前 | 修复后 | 实测变化 (mm) |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ])
    b_map = {m.rule_id: m for m in res.before_report.metrics}
    for a in res.after_report.metrics:
        b = b_map.get(a.rule_id)
        b_st = f"{b.status.upper()} ({b.violation_count})" if b else "-"
        a_st = f"{a.status.upper()} ({a.violation_count})"
        b_m = f"{b.measured_mm:.4f}" if b and b.measured_mm is not None else "-"
        a_m = f"{a.measured_mm:.4f}" if a.measured_mm is not None else "-"
        lines.append(f"| `{a.rule_id}` | {a.title} | {b_st} | {a_st} | {b_m} → {a_m} |")

    if res.actions:
        lines.extend([
            "",
            "## 二、分层修复动作明细",
            "",
            "| Tier | 规则 | 图元 ID | 网络 | 状态 | 说明 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ])
        for act in res.actions:
            lines.append(f"| T{act.tier} | `{act.rule_id}` | `{act.primitive_id}` | `{act.net or '-'}` | **{act.status}** | {act.detail} |")

    if res.upgrade_proposals:
        lines.extend(["", "## 三、物理死锁与工艺升档建议", ""])
        for p in res.upgrade_proposals:
            lines.append(f"- **`{p.rule_id}` / `{p.primitive_id}`**: {p.reason}")

    if has_visual_diff:
        lines.extend([
            "",
            "## 四、修复前后 PCB 视觉对照",
            "",
            "| 修复前 (`before.png`) | 修复后 (`after.png`) |",
            "| :---: | :---: |",
            "| ![Before](images/before.png) | ![After](images/after.png) |",
        ])

    return "\n".join(lines) + "\n"


def write_diff_reports(
    res: FixResult,
    out_dir: str | Path,
    native_drc: NativeDrcResult | None = None,
) -> tuple[Path, Path]:
    """Write report.json and report.md into `out_dir`."""
    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    json_path = dest / "report.json"
    md_path = dest / "report.md"
    has_visual = (dest / "images" / "before.png").is_file() and (dest / "images" / "after.png").is_file()

    payload = res.model_dump()
    if native_drc is not None:
        payload["native_drc"] = native_drc.model_dump()
    import json
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_diff_markdown(res, native_drc, has_visual_diff=has_visual), encoding="utf-8")
    return json_path, md_path
