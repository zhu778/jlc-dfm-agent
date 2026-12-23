"""Tests for offline dark-mode interactive SVG & eval HTML dashboards."""

from __future__ import annotations

import shutil
from pathlib import Path

from jlc_dfm_agent.eprj3_parser import parse_eprj3
from jlc_dfm_agent.eval.runner import run_eval_suite, write_eval_outputs
from jlc_dfm_agent.fixer.engine import run_fix
from jlc_dfm_agent.reporter.html_dashboard import write_fix_dashboard_html

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_write_fix_dashboard_html(tmp_path: Path) -> None:
    work = tmp_path / "case1"
    shutil.copytree(EXAMPLES / "02_case1_fixable", work, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    before_model = parse_eprj3(work)
    res = run_fix(work)
    after_model = parse_eprj3(work)

    out_html = write_fix_dashboard_html(res, before_model, after_model, tmp_path / "report.html")
    assert out_html.is_file()
    content = out_html.read_text(encoding="utf-8")
    assert 'id="svg-before"' in content
    assert 'id="svg-after"' in content
    assert "data-filter=\"__VIOL__\"" in content
    assert "JLC-DFM-Agent" in content
    assert "bar-teal" in content


def test_write_eval_dashboard_html(tmp_path: Path) -> None:
    rep = run_eval_suite(examples_dir=EXAMPLES, mode="mock")
    out_json = tmp_path / "eval_results.json"
    out_md = tmp_path / "COMPATIBILITY.md"
    write_eval_outputs(rep, out_json, out_md)

    dash = tmp_path / "eval_dashboard.html"
    assert dash.is_file()
    content = dash.read_text(encoding="utf-8")
    assert "多模型厂商同版本兼容性实测看板" in content
    assert "mock-react-v1" in content
