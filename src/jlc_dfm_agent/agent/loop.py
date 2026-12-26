"""ReAct Tool-Calling orchestration loop for JLC-DFM-Agent."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from jlc_dfm_agent.agent.providers import ProviderSpec, UnifiedLLMClient
from jlc_dfm_agent.agent.tools import TOOL_SCHEMAS, execute_tool, parse_tool_arguments

SYSTEM_PROMPT = (
    "你是嘉立创 EDA DFM/DRC 闭环审查与自动修复专家 Agent。"
    "工作流程要求全自动闭环执行，无需向用户二次确认："
    "1) 先调用 inspect_circuit_context 与 scan_board；"
    "2) 仅锁定阻抗受控的高速差分对（如 TYPE-C 引脚 A6/A7/B6/B7 连接的 USB DP/DN，即使网络名为 NET_12 等非典型名）、射频天线或晶振（XTAL）网络；"
    "若板内没有连接到上述高速/射频/晶振引脚的网络，apply_dfm_fix 的 locked_nets 必须为空列表 []，严禁传入全部网络、普通电源/地（VBUS/GND/+5V）或普通信号线；"
    "3) 只要 scan_board 返回 passed 为 false，必须立即调用 apply_dfm_fix 执行安全修复（不要仅停留在扫描）；"
    "若触发回滚则调用 inspect_drc_root_cause 归因并调整策略重规划；"
    "4) 修复后若存在 DEADLOCK 或仍有未消除违规，须调用 propose_craft_upgrade 并基于 upgrade_proposals 输出工艺升档建议；"
    "5) 若任务要求原生复核且修复成功，再调用 verify_native_drc。"
)


class AgentStepTrace(BaseModel):
    step: int
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    duration_ms: int


class AgentSessionResult(BaseModel):
    vendor: str
    model: str
    is_mock: bool
    success: bool
    steps_taken: int
    final_summary: str
    total_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    traces: list[AgentStepTrace] = []


def run_agent_session(
    project_dir: str | Path,
    spec: ProviderSpec,
    profile: str | None = None,
    verify_native: bool = False,
    max_steps: int = 8,
    trace_path: Path | None = None,
    on_event: Callable[[str], None] | None = None,
) -> AgentSessionResult:
    """Run a bounded ReAct tool-calling loop on `project_dir`."""
    proj = str(Path(project_dir).resolve())
    client = UnifiedLLMClient(spec)
    user_task = (
        f"请对工程 `{proj}` 执行 DFM/DRC 闭环审查"
        + (f"（指定工艺档位: {profile}）" if profile else "")
        + ("，并在修复后调用 verify_native_drc 完成原生复核。" if verify_native else "。")
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_task},
    ]

    traces: list[AgentStepTrace] = []
    final_summary = ""
    parse_retries = 0
    total_tok = 0
    prompt_tok = 0
    comp_tok = 0

    for step_idx in range(1, max_steps + 1):
        if on_event:
            on_event(f"正在请求 {spec.vendor}/{spec.model}（第 {step_idx} 轮决策）...")
        reply = client.chat_with_tools(messages, TOOL_SCHEMAS)
        u = reply.get("usage") or {}
        prompt_tok += int(u.get("prompt_tokens", 0) or 0)
        comp_tok += int(u.get("completion_tokens", 0) or 0)
        total_tok += int(u.get("total_tokens", 0) or (int(u.get("prompt_tokens", 0) or 0) + int(u.get("completion_tokens", 0) or 0)))
        tool_calls = reply.get("tool_calls") or []
        content = reply.get("content") or ""

        if not tool_calls:
            final_summary = content
            break

        messages.append(
            {
                "role": "assistant",
                "content": content,
                "tool_calls": [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"]},
                    }
                    for tc in tool_calls
                ],
            }
        )

        for tc in tool_calls:
            if on_event:
                on_event(f"第 {step_idx} 轮：正在执行工具 {tc['name']}...")
            t0 = time.perf_counter()
            try:
                args = parse_tool_arguments(tc["arguments"])
                if "project_dir" not in args:
                    args["project_dir"] = proj
                res = execute_tool(tc["name"], args)
            except Exception as exc:
                parse_retries += 1
                res = {"error": f"工具参数或执行异常: {exc}"}
                args = {"raw": str(tc.get("arguments"))}
                if parse_retries > 2:
                    final_summary = f"工具调用连续异常终止: {exc}"
                    traces.append(
                        AgentStepTrace(
                            step=step_idx,
                            tool_name=tc["name"],
                            arguments=args,
                            result=res,
                            duration_ms=int((time.perf_counter() - t0) * 1000),
                        )
                    )
                    if trace_path:
                        trace_path.parent.mkdir(parents=True, exist_ok=True)
                        trace_path.write_text(
                            json.dumps([t.model_dump() for t in traces], ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                    return AgentSessionResult(
                        vendor=spec.vendor,
                        model=spec.model,
                        is_mock=client.is_mock,
                        success=False,
                        steps_taken=step_idx,
                        final_summary=final_summary,
                        traces=traces,
                    )

            dur_ms = int((time.perf_counter() - t0) * 1000)
            traces.append(
                AgentStepTrace(
                    step=step_idx,
                    tool_name=tc["name"],
                    arguments=args,
                    result=res,
                    duration_ms=dur_ms,
                )
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": json.dumps(res, ensure_ascii=False),
                }
            )
    else:
        final_summary = "达到最大步数限制。"

    if trace_path:
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        trace_path.write_text(
            json.dumps([t.model_dump() for t in traces], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return AgentSessionResult(
        vendor=spec.vendor,
        model=spec.model,
        is_mock=client.is_mock,
        success=bool(final_summary),
        steps_taken=len(traces),
        final_summary=final_summary,
        total_tokens=total_tok,
        prompt_tokens=prompt_tok,
        completion_tokens=comp_tok,
        traces=traces,
    )
