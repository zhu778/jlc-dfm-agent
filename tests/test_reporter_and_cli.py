"""Tests for diff report generation and optional JLCEDA Pro native CLI DRC."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from jlc_dfm_agent.adapters.eda_cli import NativeDrcResult, _find_lceda_exe, run_native_pcb_drc
from jlc_dfm_agent.agent.loop import AgentStepTrace
from jlc_dfm_agent.agent.providers import resolve_provider_spec
from jlc_dfm_agent.agent.tools import execute_tool
from jlc_dfm_agent.cli import _format_trace_result, app
from jlc_dfm_agent.fixer.engine import run_fix
from jlc_dfm_agent.reporter.diff_report import write_diff_reports

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_vendor_preset_resolution_and_friendly_key_error(tmp_path: Path) -> None:
    ds = resolve_provider_spec("deepseek")
    assert ds.adapter == "openai_compat" and ds.model == "deepseek-chat" and ds.api_key_env == "DEEPSEEK_API_KEY"
    kimi = resolve_provider_spec("kimi")
    assert kimi.vendor == "moonshot" and kimi.model == "kimi-k2.6"

    proj = tmp_path / "case6"
    shutil.copytree(EXAMPLES / "06_agent_semantic_lock", proj, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    runner = CliRunner()
    res = runner.invoke(
        app,
        ["agent", str(proj), "--vendor", "zhipu"],
        env={"ZHIPUAI_API_KEY": "填入你的智谱Key", "COLUMNS": "120"},
    )
    assert res.exit_code == 1
    assert "非 ASCII 字符" in res.output


def test_inspect_context_prioritizes_usb_and_upgrade_trace_format() -> None:
    ctx = execute_tool("inspect_circuit_context", {"project_dir": str(EXAMPLES / "06_agent_semantic_lock")})
    assert ctx["high_speed_interface_components"]
    assert ctx["high_speed_interface_components"][0]["designator"] == "USB1"
    assert ctx["components"][0]["designator"] == "USB1"

    tr = AgentStepTrace(
        step=6,
        tool_name="propose_craft_upgrade",
        arguments={},
        result={"proposals": [{"recommended_profile": "jlc_6layer_precision"}]},
        duration_ms=10,
    )
    assert "jlc_6layer_precision" in _format_trace_result(tr)
    assert "?" not in _format_trace_result(tr)


def test_agent_cli_renders_trace_table(tmp_path: Path) -> None:
    proj = tmp_path / "case6"
    shutil.copytree(EXAMPLES / "06_agent_semantic_lock", proj, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    runner = CliRunner()
    res = runner.invoke(app, ["agent", str(proj), "--vendor", "mock"], env={"COLUMNS": "120"})
    assert res.exit_code == 0, res.output
    assert "Agent 推理与工具调用轨迹" in res.output
    assert "inspect_circuit_context" in res.output
    assert "apply_dfm_fix" in res.output
    assert "NET_12" in res.output and "NET_13" in res.output
    assert "SIG_GPIO" in res.output
    assert "锁网保护" in res.output
    assert "语义锁网说明" in res.output


def test_write_diff_reports(tmp_path: Path) -> None:
    proj = tmp_path / "case1"
    shutil.copytree(EXAMPLES / "02_case1_fixable", proj, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    res = run_fix(proj, profile_key="jlc_2layer_standard")
    out_dir = tmp_path / "reports"
    fake_drc = NativeDrcResult(status="PASS", format_valid=True, pcb_name="PCB1", category_count=0)
    json_p, md_p = write_diff_reports(res, out_dir, fake_drc)

    assert json_p.is_file()
    assert md_p.is_file()
    md_text = md_p.read_text(encoding="utf-8")
    assert "JLC-DFM-Agent 闭环审查与修复报告" in md_text
    assert "嘉立创 EDA 原生 DRC" in md_text
    assert "min_trace_width" in md_text


@pytest.mark.native_eda
def test_native_eda_drc_after_fix(tmp_path: Path) -> None:
    if not _find_lceda_exe():
        pytest.skip("lceda-pro.exe not installed")
    proj = tmp_path / "case1_native"
    shutil.copytree(EXAMPLES / "02_case1_fixable", proj, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    res = run_fix(proj, profile_key="jlc_2layer_standard")
    assert res.after_report.passed is True

    native = run_native_pcb_drc(proj)
    assert native.format_valid is True
    assert native.status == "PASS", f"Native DRC failed: {native}"
