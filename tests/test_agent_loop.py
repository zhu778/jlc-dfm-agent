"""Tests for ReAct Tool-Calling agent loop and malformed-arg self-correction."""

from __future__ import annotations

import shutil
from pathlib import Path

from jlc_dfm_agent.agent.loop import run_agent_session
from jlc_dfm_agent.agent.providers import ProviderSpec, UnifiedLLMClient

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_agent_loop_fixes_case1_with_mock_provider(tmp_path: Path) -> None:
    proj = tmp_path / "case1"
    shutil.copytree(EXAMPLES / "02_case1_fixable", proj, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    trace_file = tmp_path / "trace.json"

    spec = ProviderSpec(vendor="mock", adapter="mock", model="mock-react-v1")
    res = run_agent_session(proj, spec=spec, trace_path=trace_file)

    assert res.success is True
    assert res.is_mock is True
    assert [t.tool_name for t in res.traces] == ["inspect_circuit_context", "scan_board", "apply_dfm_fix"]
    assert res.traces[2].result["after_passed"] is True
    assert res.total_tokens > 0
    assert trace_file.is_file()


def test_agent_loop_handles_deadlock_case3(tmp_path: Path) -> None:
    proj = tmp_path / "case3"
    shutil.copytree(EXAMPLES / "04_case3_deadlock_upgrade", proj, ignore=shutil.ignore_patterns(".jlc_dfm_work"))

    spec = ProviderSpec(vendor="mock", adapter="mock", model="mock-react-v1")
    res = run_agent_session(proj, spec=spec)

    assert res.success is True
    assert "死锁" in res.final_summary or "升档" in res.final_summary
    fix_trace = next(t for t in res.traces if t.tool_name == "apply_dfm_fix")
    assert len(fix_trace.result["upgrade_proposals"]) >= 1


def test_agent_loop_self_corrects_bad_tool_json(monkeypatch, tmp_path: Path) -> None:
    proj = tmp_path / "case1_retry"
    shutil.copytree(EXAMPLES / "02_case1_fixable", proj, ignore=shutil.ignore_patterns(".jlc_dfm_work"))

    calls = {"n": 0}

    def fake_chat(self, messages, tools):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "content": "",
                "tool_calls": [{"id": "bad1", "name": "scan_board", "arguments": "{bad_json"}],
                "usage": {},
            }
        if calls["n"] == 2:
            return {
                "content": "",
                "tool_calls": [{"id": "ok1", "name": "scan_board", "arguments": f'{{"project_dir": "{proj.as_posix()}"}}'}],
                "usage": {},
            }
        return {"content": "已完成扫描并自纠错。", "tool_calls": [], "usage": {}}

    monkeypatch.setattr(UnifiedLLMClient, "chat_with_tools", fake_chat)
    res = run_agent_session(proj, spec=ProviderSpec(vendor="mock", adapter="mock", model="retry-test"))
    assert res.success is True
    assert len(res.traces) == 2
    assert "error" in res.traces[0].result
    assert res.traces[1].result["passed"] is False
