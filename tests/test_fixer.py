"""Tests for tiered DFM auto-fixer, deadlock detection, and atomic snapshot rollback."""

from __future__ import annotations

import shutil
from pathlib import Path

from jlc_dfm_agent.dfm_engine import run_dfm_scan, select_profile
from jlc_dfm_agent.eprj3_parser import parse_eprj3
from jlc_dfm_agent.fixer.engine import run_fix
from jlc_dfm_agent.guard.snapshot import hash_directory

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _copy_to_tmp(src_name: str, tmp_path: Path) -> Path:
    dst = tmp_path / src_name
    shutil.copytree(EXAMPLES / src_name, dst, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    return dst


def test_case1_fixable_resolves_all_violations(tmp_path: Path) -> None:
    proj = _copy_to_tmp("02_case1_fixable", tmp_path)
    res = run_fix(proj, profile_key="jlc_2layer_standard")
    assert res.before_report.passed is False
    assert res.rolled_back is False
    assert res.invariant_result.passed is True
    assert res.after_report.passed is True
    assert any(a.status == "FIXED" and a.rule_id == "min_trace_width" for a in res.actions)
    assert any(a.status == "FIXED" and a.rule_id in ("min_via_hole", "min_via_diameter", "min_via_annular_ring") for a in res.actions)


def test_case2_spacing_nudge_resolves_clearance(tmp_path: Path) -> None:
    proj = _copy_to_tmp("03_case2_spacing_nudge", tmp_path)
    res = run_fix(proj, profile_key="jlc_2layer_standard")
    assert res.before_report.passed is False
    assert res.rolled_back is False
    assert res.after_report.passed is True
    assert any(a.tier == 2 and a.rule_id == "min_trace_clearance" and a.status == "FIXED" for a in res.actions)


def test_case3_deadlock_proposes_upgrade_and_does_not_corrupt(tmp_path: Path) -> None:
    proj = _copy_to_tmp("04_case3_deadlock_upgrade", tmp_path)
    res = run_fix(proj, profile_key="jlc_2layer_standard")
    assert res.before_report.passed is False
    assert any(a.status == "DEADLOCK" for a in res.actions)
    assert len(res.upgrade_proposals) >= 1
    assert res.upgrade_proposals[0].recommended_profile == "jlc_4layer_standard"


def test_snapshot_atomic_rollback_on_invariant_failure(tmp_path: Path) -> None:
    proj = _copy_to_tmp("02_case1_fixable", tmp_path)
    hashes_before = hash_directory(proj)
    res = run_fix(proj, profile_key="jlc_2layer_standard", simulate_invariant_failure=True)
    hashes_after = hash_directory(proj)
    assert res.rolled_back is True
    assert hashes_before == hashes_after
    assert res.after_report.passed is False
    assert any(a.status == "ROLLED_BACK" for a in res.actions)


def test_net_uniform_trace_width_alignment(tmp_path: Path) -> None:
    """Community feedback: widening a thin segment aligns to its net's compliant width when safe."""
    proj = _copy_to_tmp("02_case1_fixable", tmp_path)
    before = parse_eprj3(proj)
    # In 02_case1_fixable, LED2_A has both compliant sibling segments (~0.254mm) and thin segments (0.089mm)
    led2_before = [t for t in before.tracks if t.net == "LED2_A"]
    assert any(t.width_mm < 0.127 for t in led2_before)

    res = run_fix(proj, profile_key="jlc_2layer_standard")
    assert res.after_report.passed is True
    after = parse_eprj3(proj)
    led2_after = [round(t.width_mm, 3) for t in after.tracks if t.net == "LED2_A"]
    # All LED2_A segments are now >= limit and aligned uniformly when collision-safe
    assert all(w >= 0.127 for w in led2_after)
    if any(t.width_mm >= 0.127 for t in led2_before):
        assert len(set(led2_after)) == 1
        assert any("一致性对齐" in a.detail for a in res.actions if a.rule_id == "min_trace_width")
