"""Command-line interface for JLC-DFM-Agent."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from jlc_dfm_agent import __version__
from jlc_dfm_agent.adapters.eda_cli import NativeDrcResult, run_native_pcb_drc
from jlc_dfm_agent.agent.loop import AgentSessionResult, AgentStepTrace, run_agent_session
from jlc_dfm_agent.agent.providers import resolve_provider_spec
from jlc_dfm_agent.dfm_engine import run_dfm_scan, select_profile
from jlc_dfm_agent.doctor import run_doctor
from jlc_dfm_agent.eprj3_parser import parse_eprj3
from jlc_dfm_agent.eval.runner import run_eval_suite, write_eval_outputs
from jlc_dfm_agent.fixer.engine import run_fix
from jlc_dfm_agent.reporter.diff_report import write_diff_reports
from jlc_dfm_agent.reporter.html_dashboard import write_fix_dashboard_html
from jlc_dfm_agent.reporter.visual_diff import export_pcb_png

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
def unpack(
    epro2_file: Path = typer.Argument(..., exists=True, dir_okay=False, help="嘉立创 EDA 专业版 .epro2 工程文件"),
    out_dir: Path = typer.Option(..., "--out", "-o", help="输出的 .eprj3 工程目录路径"),
) -> None:
    """Unpack an EasyEDA Pro .epro2 archive into an editable .eprj3 folder project."""
    from jlc_dfm_agent.epro2_converter import unpack_epro2_to_eprj3

    dst = unpack_epro2_to_eprj3(epro2_file, out_dir)
    console.print(f"[green]解包完成:[/green] {epro2_file.name} -> {dst}")


@app.command()
def scan(
    project_dir: Path = typer.Argument(..., exists=True, help=".eprj3 工程目录路径或 .epro2 单文件"),
    profile: str | None = typer.Option(None, "--profile", "-p", help="工艺档位 (如 jlc_2layer_standard)"),
    json_output: bool = typer.Option(False, "--json", help="Output DFM report as JSON"),
) -> None:
    """Scan an .eprj3 project or .epro2 archive against JLCPCB DFM process rules."""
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


@app.command()
def fix(
    project_dir: Path = typer.Argument(..., exists=True, file_okay=False, help=".eprj3 工程目录路径"),
    profile: str | None = typer.Option(None, "--profile", "-p", help="工艺档位"),
    locked_net: list[str] = typer.Option([], "--locked-net", help="锁定不可修改的网络名（可多次指定）"),
    dry_run: bool = typer.Option(False, "--dry-run", help="仅模拟分析，不落盘修改"),
    verify_native: bool = typer.Option(False, "--verify-native", help="调用 JLCEDA Pro 无头 CLI 执行原生 format validate 与 PCB_Drc.check"),
    visual_diff: bool = typer.Option(False, "--visual-diff", help="调用 easyeda-viewer 导出修复前后 PCB PNG 对照图"),
    report_dir: Path | None = typer.Option(None, "--report-dir", "-o", help="导出 report.json 与 report.md 的目录"),
    json_output: bool = typer.Option(False, "--json", help="Output FixResult as JSON"),
) -> None:
    """Run tiered DFM auto-fix with snapshot backup and invariant rollback."""
    before_model = parse_eprj3(project_dir) if (report_dir is not None and not dry_run) else None
    res = run_fix(
        project_dir=project_dir,
        profile_key=profile,
        locked_nets=set(locked_net),
        dry_run=dry_run,
    )
    native_drc: NativeDrcResult | None = None
    if verify_native and not dry_run:
        native_drc = run_native_pcb_drc(project_dir)

    if visual_diff and report_dir is not None and not dry_run:
        snap0 = project_dir.resolve() / ".jlc_dfm_work" / "snapshots" / res.run_id / "step_0"
        img_dir = report_dir / "images"
        if snap0.is_dir():
            export_pcb_png(snap0, img_dir / "before.png")
        export_pcb_png(project_dir, img_dir / "after.png")

    if report_dir is not None:
        write_diff_reports(res, report_dir, native_drc)
        if before_model is not None:
            after_model = parse_eprj3(project_dir)
            write_fix_dashboard_html(res, before_model, after_model, report_dir / "report.html", native_drc)

    if json_output:
        payload = res.model_dump()
        if native_drc is not None:
            payload["native_drc"] = native_drc.model_dump()
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        raise typer.Exit(code=0 if res.after_report.passed and not res.rolled_back else 1)

    console.print(
        f"[bold]工程:[/bold] {res.project_name} | [bold]run_id:[/bold] {res.run_id} | "
        f"[bold]回滚:[/bold] {'是' if res.rolled_back else '否'} | "
        f"[bold]修复前:[/bold] {'PASS' if res.before_report.passed else 'FAIL'} -> "
        f"[bold]修复后:[/bold] {'PASS' if res.after_report.passed else 'FAIL'}"
    )
    if native_drc is not None:
        console.print(
            f"[bold]嘉立创原生 DRC:[/bold] {native_drc.status} "
            f"(format_valid={native_drc.format_valid}, categories={native_drc.category_count})"
            + (f" - {native_drc.error_message}" if native_drc.error_message else "")
        )
    if res.actions:
        t = Table(title="分层修复动作明细")
        t.add_column("Tier")
        t.add_column("规则")
        t.add_column("图元 ID")
        t.add_column("状态")
        t.add_column("说明")
        for a in res.actions:
            t.add_row(f"T{a.tier}", a.rule_id, a.primitive_id, a.status, a.detail)
        console.print(t)

    if res.upgrade_proposals:
        console.print("[yellow]工艺升档建议（物理死锁无法原地修改）：[/yellow]")
        for p in res.upgrade_proposals:
            console.print(f"  - [{p.rule_id}] {p.primitive_id}: {p.reason}")

    if not res.after_report.passed or res.rolled_back:
        raise typer.Exit(code=1)


def _format_trace_args(trace: AgentStepTrace) -> str:
    """Render concise key tool arguments while omitting verbose project_dir."""
    parts: list[str] = []
    for k, v in trace.arguments.items():
        if k == "project_dir":
            continue
        if isinstance(v, list):
            parts.append(f"{k}={v}")
        else:
            parts.append(f"{k}={v}")
    return ", ".join(parts) if parts else "-"


def _format_trace_result(trace: AgentStepTrace) -> str:
    """Render a human-readable Rich summary for a single AgentStepTrace."""
    res = trace.result or {}
    if "error" in res:
        return f"[red]ERROR:[/red] {res['error']}"

    name = trace.tool_name
    if name == "inspect_circuit_context":
        comps = res.get("components") or []
        names = [c.get("designator", "?") for c in comps[:6]]
        suffix = "..." if len(comps) > 6 else ""
        comp_str = f" ({', '.join(names)}{suffix})" if names else ""
        return f"识别器件 {len(comps)} 个{comp_str}，网络 {res.get('net_count', 0)} 条"

    if name == "scan_board":
        passed = bool(res.get("passed"))
        prof = res.get("profile_key") or "-"
        if passed:
            return f"[green]PASS[/green] ({prof})"
        fails = res.get("failing_metrics") or []
        fail_str = "，".join(f"{m.get('rule_id')}:{m.get('violation_count')}处" for m in fails[:4])
        return f"[red]FAIL[/red] ({prof}) | {fail_str}"

    if name == "apply_dfm_fix":
        actions = res.get("actions") or []
        by_status: dict[str, list[dict[str, Any]]] = {}
        for a in actions:
            st = str(a.get("status", "UNKNOWN"))
            by_status.setdefault(st, []).append(a)

        def _fmt_group(items: list[dict[str, Any]]) -> str:
            named = []
            unnamed_cnt = 0
            for it in items:
                net = str(it.get("net") or "").strip()
                if net:
                    if net not in named:
                        named.append(net)
                else:
                    unnamed_cnt += 1
            parts: list[str] = []
            if named:
                shown = ", ".join(named[:4]) + ("..." if len(named) > 4 else "")
                parts.append(shown)
            if unnamed_cnt:
                parts.append(f"丝印/无网络图元×{unnamed_cnt}")
            return "；".join(parts)

        lines: list[str] = []
        status_tag = "[green]PASS[/green]" if res.get("after_passed") else "[yellow]保留锁定/待决项[/yellow]"
        lines.append(status_tag)
        if "FIXED" in by_status:
            items = by_status["FIXED"]
            lines.append(f"[green]已修复×{len(items)}[/green]: {_fmt_group(items)}")
        if "SKIPPED_LOCKED" in by_status:
            items = by_status["SKIPPED_LOCKED"]
            lines.append(f"[yellow]锁网保护×{len(items)}[/yellow]: {_fmt_group(items)}")
        if "DEADLOCK" in by_status:
            items = by_status["DEADLOCK"]
            lines.append(f"[red]物理死锁×{len(items)}[/red]: {_fmt_group(items)}")
        if res.get("rolled_back"):
            lines.append("[red]已触发原子回滚[/red]")
        proposals = res.get("upgrade_proposals") or []
        if proposals:
            lines.append(f"[cyan]工艺升档建议×{len(proposals)}[/cyan]")
        return "\n".join(lines)

    if name == "inspect_drc_root_cause":
        pads = res.get("nearby_pads") or []
        tracks = res.get("nearby_tracks") or []
        return f"反查根因：附近焊盘 {len(pads)} 个，走线 {len(tracks)} 条"

    if name == "propose_craft_upgrade":
        props = res.get("proposals") or []
        if not props:
            return "当前档位无需升档"
        targets = sorted(
            {
                str(p.get("recommended_profile") or p.get("suggested_profile") or "?")
                for p in props
            }
        )
        return f"给出 {len(props)} 条工艺升档建议 -> {', '.join(targets)}"

    if name == "verify_native_drc":
        st = res.get("status", "UNKNOWN")
        color = "green" if st == "PASS" else "red"
        return f"原生 DRC: [{color}]{st}[/{color}] (categories={res.get('category_count', '-')})"

    if name == "rollback_snapshot":
        ok = bool(res.get("ok"))
        return f"原子回滚: {'[green]成功[/green]' if ok else '[red]失败[/red]'} ({res.get('run_id', '-')})"

    return json.dumps(res, ensure_ascii=False)[:120]


def _render_agent_session(res: AgentSessionResult) -> None:
    """Print Rich summary and step-by-step tool trace table for an AgentSessionResult."""
    mode_tag = "[dim]mock[/dim]" if res.is_mock else "[green]LIVE_API[/green]"
    tok_str = f" | [bold]Tokens:[/bold] {res.total_tokens}" if res.total_tokens > 0 else ""
    console.print(
        f"[bold]Agent:[/bold] {res.vendor}/{res.model} ({mode_tag}) | "
        f"[bold]工具调用:[/bold] {res.steps_taken} 步{tok_str}"
    )

    if res.traces:
        t = Table(title="Agent 推理与工具调用轨迹", show_lines=True)
        t.add_column("步", style="bold cyan", justify="right", no_wrap=True)
        t.add_column("工具", style="bold", no_wrap=True)
        t.add_column("关键参数", overflow="fold")
        t.add_column("执行结果与决策摘要", overflow="fold")
        t.add_column("耗时", justify="right", no_wrap=True)
        for idx, tr in enumerate(res.traces, start=1):
            t.add_row(
                f"#{idx}",
                tr.tool_name,
                _format_trace_args(tr),
                _format_trace_result(tr),
                f"{tr.duration_ms} ms",
            )
        console.print(t)

    summary = (res.final_summary or "").strip()
    if any(tok in summary for tok in ("\n", "##", "|", "**", "- ")):
        console.print(Panel(Markdown(summary), title="Agent 审查结论", border_style="cyan"))
    else:
        console.print(f"[bold]结论:[/bold] {summary}")

    locked_skipped: list[str] = []
    for tr in res.traces:
        if tr.tool_name == "apply_dfm_fix":
            for a in (tr.result or {}).get("actions") or []:
                if a.get("status") == "SKIPPED_LOCKED":
                    net = str(a.get("net") or "")
                    if net and net not in locked_skipped:
                        locked_skipped.append(net)
    if locked_skipped:
        console.print(
            f"[yellow]语义锁网说明:[/yellow] Agent 已主动保护高敏感网络 ({', '.join(locked_skipped)}) "
            "以防破坏阻抗匹配，保留其原始线宽不改动（其余普通信号/丝印已自动修复）。"
        )


@app.command()
def agent(
    project_dir: Path = typer.Argument(..., exists=True, file_okay=False, help=".eprj3 工程目录路径"),
    vendor: str = typer.Option("mock", "--vendor", help="模型厂商 (mock/deepseek/zhipu/kimi/qwen/google/baidu/openai/anthropic/volcengine/minimax/xai)"),
    adapter: str | None = typer.Option(None, "--adapter", help="适配器类型（省略则按 --vendor 自动匹配）"),
    model: str | None = typer.Option(None, "--model", help="模型名称与版本（省略则按 --vendor 自动匹配）"),
    base_url: str | None = typer.Option(None, "--base-url", help="OpenAI 兼容接口 Base URL（省略则自动匹配）"),
    api_key_env: str | None = typer.Option(None, "--api-key-env", help="API Key 环境变量名（省略则自动匹配）"),
    profile: str | None = typer.Option(None, "--profile", "-p", help="工艺档位"),
    verify_native: bool = typer.Option(False, "--verify-native", help="修复后触发原生 DRC 复核"),
    trace_out: Path | None = typer.Option(None, "--trace-out", help="保存 agent_trace.json 路径"),
    json_output: bool = typer.Option(False, "--json", help="Output AgentSessionResult as JSON"),
) -> None:
    """Run LLM ReAct Tool-Calling agent session on an .eprj3 project."""
    try:
        spec = resolve_provider_spec(
            vendor=vendor,
            adapter=adapter,
            model=model,
            base_url=base_url,
            api_key_env=api_key_env,
        )
        if json_output or spec.adapter == "mock":
            res = run_agent_session(
                project_dir=project_dir,
                spec=spec,
                profile=profile,
                verify_native=verify_native,
                trace_path=trace_out,
            )
        else:
            with console.status(f"[cyan]正在启动 {spec.vendor}/{spec.model} 闭环审查...[/cyan]") as status:
                res = run_agent_session(
                    project_dir=project_dir,
                    spec=spec,
                    profile=profile,
                    verify_native=verify_native,
                    trace_path=trace_out,
                    on_event=lambda msg: status.update(f"[cyan]{msg}[/cyan]"),
                )
    except (ValueError, RuntimeError) as exc:
        if json_output:
            typer.echo(json.dumps({"error": str(exc)}, ensure_ascii=False))
        else:
            console.print(f"[bold red]执行失败:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if json_output:
        typer.echo(res.model_dump_json(indent=2))
        raise typer.Exit(code=0 if res.success else 1)

    _render_agent_session(res)
    if not res.success:
        raise typer.Exit(code=1)


@app.command(name="eval")
def eval_cmd(
    mode: str = typer.Option("mock", "--mode", help="评测模式: mock | live"),
    examples_dir: Path = typer.Option(Path("examples"), "--examples", help="测试工程目录"),
    providers_cfg: Path | None = typer.Option(None, "--providers", help="厂商配置文件路径"),
    out_json: Path = typer.Option(Path("outputs/eval_results.json"), "--out-json", help="输出 JSON 路径"),
    out_md: Path = typer.Option(Path("COMPATIBILITY.md"), "--out-md", help="输出 COMPATIBILITY.md 路径"),
    require_clean: bool = typer.Option(False, "--require-clean", help="要求 Git 工作区干净"),
) -> None:
    """Run multi-vendor same-version compatibility benchmark."""
    if mode not in ("mock", "live"):
        raise typer.BadParameter("mode must be 'mock' or 'live'")
    report = run_eval_suite(
        examples_dir=examples_dir,
        providers_cfg=providers_cfg,
        mode=mode,  # type: ignore[arg-type]
        require_clean=require_clean,
    )
    write_eval_outputs(report, out_json, out_md)
    for v in report.vendors:
        console.print(
            f"[bold]{v.vendor}[/bold] ({v.model}) [{v.execution_mode}]: "
            f"{v.cases_passed}/{v.cases_total} ({v.pass_rate*100:.0f}%)"
        )


@app.command()
def mcp() -> None:
    """Start Model Context Protocol (MCP) stdio server exposing all 7 DFM tools."""
    from jlc_dfm_agent.mcp_server import serve_stdio

    serve_stdio()


@app.command()
def demo(
    case: str = typer.Option("02_case1_fixable", "--case", help="内置示例工程名 (如 02_case1_fixable / 03_case2_spacing_nudge / 04_case3_deadlock_upgrade)"),
    out_dir: Path = typer.Option(Path("outputs/demo"), "--out", "-o", help="演示报告输出目录"),
    open_browser: bool = typer.Option(False, "--open", help="完成后在默认浏览器中打开交互式 report.html"),
) -> None:
    """One-command interactive demo: copy sample board, run closed-loop fix, and export report.html."""
    import shutil
    import tempfile
    import webbrowser

    repo_root = Path(__file__).resolve().parents[2]
    bundled_dir = Path(__file__).resolve().parent / "_bundled"
    src = repo_root / "examples" / case
    if not src.is_dir():
        src = Path("examples") / case
    if not src.is_dir():
        src = bundled_dir / case
    if not src.is_dir():
        raise typer.BadParameter(f"Built-in example '{case}' not found under examples/ or package bundle")

    with tempfile.TemporaryDirectory(prefix="jlc_dfm_demo_") as tmpdir:
        work = Path(tmpdir) / case
        shutil.copytree(src, work, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
        before_model = parse_eprj3(work)
        res = run_fix(project_dir=work)
        after_model = parse_eprj3(work)
        write_diff_reports(res, out_dir)
        html_path = write_fix_dashboard_html(res, before_model, after_model, out_dir / "report.html")

    fixed_cnt = sum(1 for a in res.actions if a.status == "FIXED")
    console.print(
        f"[bold green]Demo 完成![/bold green] 工程: {res.project_name} | "
        f"修复前: {'PASS' if res.before_report.passed else 'FAIL'} -> "
        f"修复后: {'PASS' if res.after_report.passed else 'FAIL'} | "
        f"自动修复: {fixed_cnt} 项"
    )
    console.print(f"[bold]交互式深色对比看板:[/bold] {html_path.resolve()}")
    if open_browser:
        webbrowser.open(html_path.resolve().as_uri())


if __name__ == "__main__":
    app()
