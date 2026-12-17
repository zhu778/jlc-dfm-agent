"""Tests for 4-layer DFM checks and easyeda-viewer headless PNG export."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from jlc_dfm_agent.eprj3_parser import parse_eprj3
from jlc_dfm_agent.fixer.engine import run_fix
from jlc_dfm_agent.reporter.visual_diff import export_pcb_png, find_easyeda_viewer, find_playwright_chromium

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_4layer_board_auto_selects_profile_and_fixes(tmp_path: Path) -> None:
    proj = tmp_path / "case4_4layer"
    shutil.copytree(EXAMPLES / "05_4layer_board", proj, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    model = parse_eprj3(proj)
    assert len(model.copper_layers) == 4

    res = run_fix(proj)
    assert res.profile_key == "jlc_4layer_standard"
    assert res.before_report.passed is False
    b_map = {m.rule_id: m for m in res.before_report.metrics}
    assert b_map["inner_layer_min_trace_width"].status == "fail"
    assert b_map["via_aspect_ratio"].status == "fail"
    assert res.after_report.passed is True


def test_easyeda_viewer_export_pcb_png(tmp_path: Path) -> None:
    try:
        find_easyeda_viewer()
        find_playwright_chromium()
    except FileNotFoundError as exc:
        pytest.skip(str(exc))

    out_png = tmp_path / "pcb_preview.png"
    res = export_pcb_png(EXAMPLES / "01_ne555_breathing_led", out_png)
    assert res.is_file()
    assert res.stat().st_size > 1000
