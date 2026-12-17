"""Command-line interface for JLC-DFM-Agent."""

from __future__ import annotations

import json
import typer
from rich.console import Console
from rich.table import Table

from jlc_dfm_agent import __version__
from jlc_dfm_agent.doctor import run_doctor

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
