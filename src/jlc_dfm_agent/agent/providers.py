"""Unified multi-vendor LLM client supporting OpenAI-compatible, Anthropic, Gemini, and Mock."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


VENDOR_ALIASES: dict[str, str] = {
    "kimi": "moonshot",
    "glm": "zhipu",
    "gemini": "google",
    "doubao": "volcengine",
    "ernie": "baidu",
    "qianfan": "baidu",
    "claude": "anthropic",
    "grok": "xai",
}


@dataclass
class ProviderSpec:
    vendor: str
    adapter: str  # "openai_compat" | "anthropic" | "gemini" | "mock"
    model: str
    base_url: str | None = None
    api_key_env: str | None = None


def _default_providers_yaml() -> Path | None:
    repo_cfg = Path(__file__).resolve().parents[3] / "config" / "providers.example.yaml"
    if repo_cfg.is_file():
        return repo_cfg
    bundled_cfg = Path(__file__).resolve().parents[1] / "_bundled" / "providers.example.yaml"
    if bundled_cfg.is_file():
        return bundled_cfg
    return None


def resolve_provider_spec(
    vendor: str,
    adapter: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key_env: str | None = None,
) -> ProviderSpec:
    """Resolve a ProviderSpec by vendor name, auto-filling preset defaults from providers.example.yaml."""
    canon = VENDOR_ALIASES.get(vendor.strip().lower(), vendor.strip().lower())
    if canon == "mock" and (adapter is None or adapter == "mock"):
        return ProviderSpec(
            vendor="mock",
            adapter="mock",
            model=model or "mock-react-v1",
            base_url=base_url,
            api_key_env=api_key_env,
        )

    preset: dict[str, Any] = {}
    cfg_path = _default_providers_yaml()
    if cfg_path is not None:
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        for item in raw.get("providers") or []:
            if str(item.get("vendor", "")).lower() == canon:
                preset = item
                break

    eff_adapter = adapter or preset.get("adapter")
    eff_model = model or preset.get("model")
    eff_base_url = base_url if base_url is not None else preset.get("base_url")
    eff_key_env = api_key_env if api_key_env is not None else preset.get("api_key_env")

    if not eff_adapter or not eff_model:
        raise ValueError(
            f"未知模型厂商 '{vendor}'，且未显式指定 --adapter / --model。"
            "内置支持: mock, deepseek, zhipu(glm), moonshot(kimi), qwen, google(gemini), baidu(ernie), openai, anthropic(claude), volcengine(doubao), minimax, xai(grok)"
        )
    return ProviderSpec(
        vendor=canon,
        adapter=str(eff_adapter),
        model=str(eff_model),
        base_url=eff_base_url,
        api_key_env=eff_key_env,
    )


def _get_validated_api_key(env_name: str) -> str:
    api_key = os.environ.get(env_name, "").strip()
    if not api_key:
        raise ValueError(
            f"未检测到环境变量 {env_name}，请先在当前终端设置 API Key（PowerShell 示例: $env:{env_name} = \"你的真实Key\"）"
        )
    if not api_key.isascii():
        raise ValueError(
            f"环境变量 {env_name} 包含非 ASCII 字符，请检查是否误填了中文占位符或多余符号。"
        )
    return api_key


class UnifiedLLMClient:
    """Thin adapter normalizing tool-calling responses across vendors."""

    def __init__(self, spec: ProviderSpec) -> None:
        self.spec = spec
        self.is_mock = spec.adapter == "mock"
        self._mock_step = 0

    def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if self.spec.adapter == "mock":
            return self._mock_chat(messages)

        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                if self.spec.adapter == "openai_compat":
                    return self._openai_chat(messages, tools)
                if self.spec.adapter == "anthropic":
                    return self._anthropic_chat(messages, tools)
                if self.spec.adapter == "gemini":
                    return self._gemini_chat(messages, tools)
                raise ValueError(f"Unsupported adapter: {self.spec.adapter}")
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                transient = any(k in msg for k in ("503", "UNAVAILABLE", "UNEXPECTED_EOF", "timed out", "Timeout", "Connection"))
                if attempt < 2 and transient:
                    time.sleep(3.0 * (attempt + 1))
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def _mock_chat(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        """Deterministic offline ReAct policy for CI & regression testing."""
        self._mock_step += 1
        user_msg = next((m.get("content", "") for m in messages if m.get("role") == "user"), "")
        # Extract project_dir from user prompt if present
        proj_dir = "."
        for tok in str(user_msg).split():
            if "examples" in tok or "case" in tok or ":" in tok or "/" in tok or "\\" in tok:
                cand = tok.strip("`'\",。；")
                if cand:
                    proj_dir = cand
                    break

        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        if not tool_msgs:
            return {
                "content": "我将先读取电路拓扑上下文并扫描工程 DFM 状态。",
                "tool_calls": [
                    {"id": "call_ctx", "name": "inspect_circuit_context", "arguments": json.dumps({"project_dir": proj_dir})},
                    {"id": "call_1", "name": "scan_board", "arguments": json.dumps({"project_dir": proj_dir})},
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165},
            }

        # Infer locked_nets from inspect_circuit_context if USB DP/DN pins (A6/A7/B6/B7) have non-empty nets
        locked_nets: list[str] = []
        for tm in tool_msgs:
            try:
                data = json.loads(tm["content"])
                for comp in data.get("components") or []:
                    if "USB" in comp.get("designator", "").upper():
                        for pin in comp.get("connected_pins") or []:
                            if pin.get("pad") in ("A6", "A7", "B6", "B7") and pin.get("net"):
                                if pin["net"] not in locked_nets:
                                    locked_nets.append(pin["net"])
            except Exception:
                pass

        last_tool = json.loads(tool_msgs[-1]["content"])
        has_fixed = any("actions" in json.loads(tm["content"]) for tm in tool_msgs)
        if not has_fixed:
            scan_data = last_tool if "passed" in last_tool else {}
            if scan_data.get("passed"):
                return {
                    "content": "当前工程已全部通过 DFM 规则检查，无需修改版图。",
                    "tool_calls": [],
                    "usage": {"prompt_tokens": 150, "completion_tokens": 30, "total_tokens": 180},
                }
            fix_args: dict[str, Any] = {"project_dir": proj_dir}
            if locked_nets:
                fix_args["locked_nets"] = locked_nets
            return {
                "content": f"检测到 DFM 违规，已识别关键锁定网络 {locked_nets}，正在执行闭环修复。",
                "tool_calls": [
                    {"id": "call_2", "name": "apply_dfm_fix", "arguments": json.dumps(fix_args)}
                ],
                "usage": {"prompt_tokens": 180, "completion_tokens": 50, "total_tokens": 230},
            }

        has_root_cause = any("nearby_tracks" in json.loads(tm["content"]) for tm in tool_msgs)
        if has_root_cause:
            return {
                "content": "已完成根因定位与安全隔离：独立违规已修复，物理死锁区已保护并输出工艺升档建议。",
                "tool_calls": [],
                "usage": {"prompt_tokens": 160, "completion_tokens": 40, "total_tokens": 200},
            }

        if last_tool.get("upgrade_proposals") or last_tool.get("rolled_back"):
            first_dl = (last_tool.get("upgrade_proposals") or [{}])[0]
            dl_net = ""
            for act in last_tool.get("actions") or []:
                if act.get("status") == "DEADLOCK" and act.get("net"):
                    dl_net = act["net"]
                    break
            return {
                "content": "检测到死锁或回滚冲突，正在调用 inspect_drc_root_cause 定位根因以重规划。",
                "tool_calls": [
                    {
                        "id": "call_rc",
                        "name": "inspect_drc_root_cause",
                        "arguments": json.dumps({"project_dir": proj_dir, "net": dl_net or first_dl.get("rule_id", "")}),
                    }
                ],
                "usage": {"prompt_tokens": 170, "completion_tokens": 45, "total_tokens": 215},
            }

        return {
            "content": f"已完成闭环检查与修复：after_passed={last_tool.get('after_passed')}, rolled_back={last_tool.get('rolled_back')}。",
            "tool_calls": [],
            "usage": {"prompt_tokens": 160, "completion_tokens": 40, "total_tokens": 200},
        }

    def _openai_chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        from openai import OpenAI

        api_key = _get_validated_api_key(self.spec.api_key_env or "OPENAI_API_KEY")
        client = OpenAI(api_key=api_key, base_url=self.spec.base_url, timeout=90.0)
        try:
            resp = client.chat.completions.create(
                model=self.spec.model,
                messages=messages,
                tools=tools,
                temperature=0.0,
            )
        except Exception as exc:
            if "temperature" in str(exc).lower():
                resp = client.chat.completions.create(
                    model=self.spec.model,
                    messages=messages,
                    tools=tools,
                    temperature=1.0,
                )
            else:
                raise
        msg = resp.choices[0].message
        return {
            "content": msg.content or "",
            "tool_calls": [
                {"id": tc.id, "name": tc.function.name, "arguments": tc.function.arguments}
                for tc in (msg.tool_calls or [])
            ],
            "usage": resp.usage.model_dump() if resp.usage else {},
        }

    def _anthropic_chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        import anthropic

        api_key = _get_validated_api_key(self.spec.api_key_env or "ANTHROPIC_API_KEY")
        client = anthropic.Anthropic(api_key=api_key, timeout=90.0)
        sys_prompt = "\n".join(m["content"] for m in messages if m["role"] == "system")
        conv = [m for m in messages if m["role"] != "system"]
        ant_tools = [
            {
                "name": t["function"]["name"],
                "description": t["function"]["description"],
                "input_schema": t["function"]["parameters"],
            }
            for t in tools
        ]
        resp = client.messages.create(
            model=self.spec.model,
            max_tokens=2048,
            system=sys_prompt,
            messages=conv,
            tools=ant_tools,
            temperature=0.0,
        )
        text_parts = []
        tcs = []
        for blk in resp.content:
            if blk.type == "text":
                text_parts.append(blk.text)
            elif blk.type == "tool_use":
                tcs.append({"id": blk.id, "name": blk.name, "arguments": json.dumps(blk.input)})
        return {"content": "\n".join(text_parts), "tool_calls": tcs, "usage": {}}

    def _gemini_chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        from google import genai
        from google.genai import types

        api_key = _get_validated_api_key(self.spec.api_key_env or "GEMINI_API_KEY")
        client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=60000))
        prompt = "\n".join(f"[{m['role']}] {m.get('content', '')}" for m in messages)
        fn_decls = [
            types.FunctionDeclaration(
                name=t["function"]["name"],
                description=t["function"]["description"],
                parameters=t["function"]["parameters"],
            )
            for t in tools
        ]
        resp = client.models.generate_content(
            model=self.spec.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(function_declarations=fn_decls)],
                temperature=0.0,
            ),
        )
        tcs = []
        text = ""
        if resp.candidates and resp.candidates[0].content:
            for idx, part in enumerate(resp.candidates[0].content.parts or []):
                if getattr(part, "text", None):
                    text += part.text
                if getattr(part, "function_call", None):
                    fc = part.function_call
                    tcs.append({"id": f"gem_{idx}", "name": fc.name, "arguments": json.dumps(dict(fc.args or {}))})
        um = getattr(resp, "usage_metadata", None)
        usage = {
            "prompt_tokens": int(getattr(um, "prompt_token_count", 0) or 0),
            "completion_tokens": int(getattr(um, "candidates_token_count", 0) or 0),
            "total_tokens": int(getattr(um, "total_token_count", 0) or 0),
        }
        return {"content": text, "tool_calls": tcs, "usage": usage}
