"""Command-line interface for JLC-DFM-Agent."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from jlc_dfm_agent import __version__
from jlc_dfm_agent.dfm_engine import run_dfm_scan, select_profile
from jlc_dfm_agent.doctor import run_doctor
from jlc_dfm_agent.eprj3_parser import parse_eprj3

app = typer.Typer(
    name="jlc-dfm",
    help="基于嘉立创 EDA CLI 与 .eprj3 工程的 AI 辅助 DFM/DRC 闭环审查与自动修复工具",
    no_args_is_help=True,
)
console = Console()


@app.command()
def version() -> None:
    """Show version information."""
    console.print(f"jlc-dfm-agent {__version__}")


@app.command()
def doctor(
    json_output: bool = typer.Option(False, "--json", help="Output diagnostics as JSON"),
) -> None:
    """Check JLCEDA Pro CLI and supporting toolchains."""
    checks = run_doctor()
    if json_output:
        typer.echo(json.dumps([c.model_dump() for c in checks], ensure_ascii=False, indent=2))
        raise typer.Exit(code=0 if all(c.ok for c in checks if c.required) else 1)

    table = Table(title="JLC-DFM-Agent 环境自检")
    table.add_column("组件", style="bold")
    table.add_column("必需")
    table.add_column("状态")
    table.add_column("版本")
    table.add_column("路径 / 备注")

    for c in checks:
        req = "是" if c.required else "可选"
        status = "[green]OK[/green]" if c.ok else ("[red]MISSING[/red]" if c.required else "[yellow]MISSING[/yellow]")
        detail = c.path or c.note
        if c.path and c.note:
            detail = f"{c.path} ({c.note})"
        table.add_row(c.name, req, status, c.version or "-", detail)

    console.print(table)
    if not all(c.ok for c in checks if c.required):
        raise typer.Exit(code=1)


@app.command()
def scan(
    project_dir: Path = typer.Argument(..., exists=True, file_okay=False, help=".eprj3 工程目录路径"),
    profile: str | None = typer.Option(None, "--profile", "-p", help="工艺档位 (如 jlc_2layer_standard)"),
    json_output: bool = typer.Option(False, "--json", help="Output DFM report as JSON"),
) -> None:
    """Scan an .eprj3 project against JLCPCB DFM process rules."""
    model = parse_eprj3(project_dir)
    prof = select_profile(model, profile_key=profile)
    report = run_dfm_scan(model, prof)

    if json_output:
        typer.echo(report.model_dump_json(indent=2))
        raise typer.Exit(code=0 if report.passed else 1)

    size_str = f"{report.board_size_mm[0]} x {report.board_size_mm[1]} mm" if report.board_size_mm else "未知"
    console.print(
        f"[bold]工程:[/bold] {report.project_name} | [bold]工艺:[/bold] {report.profile_name} "
        f"| [bold]尺寸:[/bold] {size_str} | [bold]器件/走线/过孔:[/bold] "
        f"{report.stats['components']}/{report.stats['tracks']}/{report.stats['vias']}"
    )

    table = Table(title="DFM 几何规则扫描报告")
    table.add_column("规则 ID", style="bold")
    table.add_column("检查项")
    table.add_column("状态")
    table.add_column("实测最小(mm)")
    table.add_column("工艺下限(mm)")
    table.add_column("余量(mm)")
    table.add_column("违规数 / 说明")

    color_map = {"pass": "green", "warn": "yellow", "fail": "red", "not_applicable": "dim"}
    for m in report.metrics:
        c = color_map[m.status]
        meas = f"{m.measured_mm:.4f}" if m.measured_mm is not None else "-"
        lim = f"{m.limit_mm:.4f}" if m.limit_mm is not None else "-"
        marg = f"{m.margin_mm:+.4f}" if m.margin_mm is not None else "-"
        extra = m.note or (f"{m.violation_count} 处违规" if m.violation_count else "全部通过")
        table.add_row(m.rule_id, m.title, f"[{c}]{m.status.upper()}[/{c}]", meas, lim, marg, extra)

    console.print(table)
    if not report.passed:
        raise typer.Exit(code=1)
