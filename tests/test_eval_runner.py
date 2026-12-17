"""Tests for multi-vendor evaluation runner and COMPATIBILITY.md generation."""

from __future__ import annotations

from pathlib import Path

from jlc_dfm_agent.eval.runner import run_eval_suite, write_eval_outputs

ROOT = Path(__file__).resolve().parents[1]


def test_eval_suite_mock_passes_all_4_cases(tmp_path: Path) -> None:
    rep = run_eval_suite(examples_dir=ROOT / "examples", mode="mock", repo_root=ROOT)
    assert len(rep.vendors) == 1
    v = rep.vendors[0]
    assert v.execution_mode == "DRY_RUN_MOCK"
    assert v.cases_total == 4
    assert v.cases_passed == 4
    assert v.pass_rate == 1.0

    out_json = tmp_path / "eval_results.json"
    out_md = tmp_path / "COMPATIBILITY.md"
    write_eval_outputs(rep, out_json, out_md)
    assert out_json.is_file()
    md = out_md.read_text(encoding="utf-8")
    assert "DRY_RUN_MOCK" in md
    assert "LIVE_API" in md
