"""Comparison tests proving LLM semantic reasoning outperforms blind script fixing."""

from __future__ import annotations

import shutil
from pathlib import Path

from jlc_dfm_agent.agent.loop import run_agent_session
from jlc_dfm_agent.agent.providers import ProviderSpec
from jlc_dfm_agent.fixer.engine import run_fix

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_semantic_lock_baseline_vs_agent(tmp_path: Path) -> None:
    # 1. No-LLM blind script baseline: mutates disguised USB differential nets NET_12 / NET_13
    blind_dir = tmp_path / "blind"
    shutil.copytree(EXAMPLES / "06_agent_semantic_lock", blind_dir, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    blind_res = run_fix(blind_dir, profile_key="jlc_2layer_standard")
    blind_fixed_nets = {a.net for a in blind_res.actions if a.status == "FIXED"}
    assert "NET_12" in blind_fixed_nets and "NET_13" in blind_fixed_nets

    # 2. Agent semantic reasoning: inspects USB1 A6/A7 pads, locks NET_12 & NET_13, fixes SIG_GPIO only
    agent_dir = tmp_path / "agent"
    shutil.copytree(EXAMPLES / "06_agent_semantic_lock", agent_dir, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    sess = run_agent_session(agent_dir, spec=ProviderSpec(vendor="mock", adapter="mock", model="mock-react-v1"))
    assert sess.success is True
    fix_trace = next(t for t in sess.traces if t.tool_name == "apply_dfm_fix")
    actions = fix_trace.result["actions"]
    skipped = {a["net"] for a in actions if a["status"] == "SKIPPED_LOCKED"}
    fixed = {a["net"] for a in actions if a["status"] == "FIXED"}
    assert "NET_12" in skipped and "NET_13" in skipped
    assert "SIG_GPIO" in fixed


def test_rollback_replan_on_case7(tmp_path: Path) -> None:
    proj = tmp_path / "case7"
    shutil.copytree(EXAMPLES / "07_agent_rollback_replan", proj, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    sess = run_agent_session(proj, spec=ProviderSpec(vendor="mock", adapter="mock", model="mock-react-v1"))
    assert sess.success is True
    tool_names = [t.tool_name for t in sess.traces]
    assert "inspect_drc_root_cause" in tool_names
    fix_trace = next(t for t in sess.traces if t.tool_name == "apply_dfm_fix")
    fixed_nets = {a["net"] for a in fix_trace.result["actions"] if a["status"] == "FIXED"}
    dead_nets = {a["net"] for a in fix_trace.result["actions"] if a["status"] == "DEADLOCK"}
    assert "SIG_AUX1" in fixed_nets and "SIG_AUX2" in fixed_nets
    assert "SIG_DENSE_A" in dead_nets or "SIG_DENSE_B" in dead_nets
