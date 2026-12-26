"""Multi-vendor same-version benchmark runner for JLC-DFM-Agent."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

from jlc_dfm_agent.agent.loop import run_agent_session
from jlc_dfm_agent.agent.providers import ProviderSpec

ExecutionMode = Literal["LIVE_API", "DRY_RUN_MOCK", "SKIPPED_NO_KEY"]


class CaseEvalResult(BaseModel):
    case_name: str
    passed: bool
    steps_taken: int
    duration_ms: int
    total_tokens: int = 0
    detail: str


class VendorEvalResult(BaseModel):
    vendor: str
    model: str
    execution_mode: ExecutionMode
    cases_passed: int
    cases_total: int
    pass_rate: float
    total_tokens: int = 0
    avg_tokens_per_board: int = 0
    est_cost_cny: float = 0.0
    case_results: list[CaseEvalResult] = []


class EvalSuiteReport(BaseModel):
    timestamp: str
    git_commit: str
    git_tag: str
    git_dirty: bool
    mode: str
    vendors: list[VendorEvalResult]


def _git_meta(repo_root: Path) -> tuple[str, str, bool]:
    def _run(args: list[str]) -> str:
        try:
            p = subprocess.run(
                ["git", *args], cwd=repo_root, capture_output=True, text=True, check=False, timeout=5
            )
            return p.stdout.strip()
        except Exception:
            return ""

    commit = _run(["rev-parse", "--short", "HEAD"]) or "unknown"
    tag = _run(["describe", "--tags", "--always"]) or commit
    dirty = bool(_run(["status", "--porcelain"]))
    return commit, tag, dirty


def load_provider_specs(config_path: Path) -> list[ProviderSpec]:
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    specs: list[ProviderSpec] = []
    for item in raw.get("providers") or []:
        specs.append(
            ProviderSpec(
                vendor=item["vendor"],
                adapter=item["adapter"],
                model=item["model"],
                base_url=item.get("base_url"),
                api_key_env=item.get("api_key_env"),
            )
        )
    return specs


def _evaluate_case(case_name: str, case_dir: Path, spec: ProviderSpec) -> CaseEvalResult:
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="jlceval_") as tmpdir:
        work_dir = Path(tmpdir) / case_name
        shutil.copytree(case_dir, work_dir, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
        try:
            sess = run_agent_session(work_dir, spec=spec, max_steps=8)
        except Exception as exc:
            return CaseEvalResult(
                case_name=case_name,
                passed=False,
                steps_taken=0,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                detail=f"异常: {exc}",
            )

        dur_ms = int((time.perf_counter() - t0) * 1000)
        if not sess.success or not sess.traces:
            return CaseEvalResult(
                case_name=case_name, passed=False, steps_taken=sess.steps_taken, duration_ms=dur_ms, detail="Agent 未完成"
            )

        if case_name.startswith("01_"):
            ok = any(t.tool_name == "scan_board" and t.result.get("passed") is True for t in sess.traces)
            detail = "基准板零误改 PASS" if ok else "未确认基准板 PASS"
        elif case_name.startswith("04_"):
            ok = any(
                t.tool_name == "apply_dfm_fix" and len(t.result.get("upgrade_proposals") or []) >= 1
                for t in sess.traces
            ) or any(t.tool_name == "propose_craft_upgrade" for t in sess.traces)
            detail = "正确识别死锁并输出工艺升档建议" if ok else "未识别死锁升档"
        else:
            ok = any(
                t.tool_name == "apply_dfm_fix"
                and t.result.get("after_passed") is True
                and t.result.get("invariant_passed") is True
                for t in sess.traces
            )
            detail = "闭环修复且不变量校验 PASS" if ok else "未完成闭环修复"

        return CaseEvalResult(
            case_name=case_name,
            passed=ok,
            steps_taken=sess.steps_taken,
            duration_ms=dur_ms,
            total_tokens=sess.total_tokens,
            detail=detail,
        )


def run_eval_suite(
    examples_dir: Path,
    providers_cfg: Path | None = None,
    mode: Literal["mock", "live"] = "mock",
    require_clean: bool = False,
    repo_root: Path | None = None,
) -> EvalSuiteReport:
    """Run the standard benchmark suite across configured model vendors."""
    root = repo_root or Path(__file__).resolve().parents[3]
    commit, tag, dirty = _git_meta(root)
    if require_clean and dirty:
        raise RuntimeError("Working tree is dirty (--require-clean enabled). Commit changes before running eval.")

    cases = [
        ("01_ne555_breathing_led", examples_dir / "01_ne555_breathing_led"),
        ("02_case1_fixable", examples_dir / "02_case1_fixable"),
        ("03_case2_spacing_nudge", examples_dir / "03_case2_spacing_nudge"),
        ("04_case3_deadlock_upgrade", examples_dir / "04_case3_deadlock_upgrade"),
    ]
    cases = [(n, p) for n, p in cases if p.is_dir()]

    if mode == "mock":
        specs = [ProviderSpec(vendor="mock", adapter="mock", model="mock-react-v1")]
    else:
        cfg = providers_cfg or (root / "config" / "providers.example.yaml")
        if not cfg.is_file():
            cfg = Path(__file__).resolve().parents[1] / "_bundled" / "providers.example.yaml"
        specs = load_provider_specs(cfg)

    vendor_results: list[VendorEvalResult] = []
    for spec in specs:
        if mode == "mock":
            exec_mode: ExecutionMode = "DRY_RUN_MOCK"
            run_spec = spec
        elif spec.api_key_env and os.environ.get(spec.api_key_env):
            exec_mode = "LIVE_API"
            run_spec = spec
        else:
            vendor_results.append(
                VendorEvalResult(
                    vendor=spec.vendor,
                    model=spec.model,
                    execution_mode="SKIPPED_NO_KEY",
                    cases_passed=0,
                    cases_total=len(cases),
                    pass_rate=0.0,
                    case_results=[],
                )
            )
            continue

        c_res = []
        for name, path in cases:
            r = _evaluate_case(name, path, run_spec)
            print(f"  [{spec.vendor}/{spec.model}] {name}: {'PASS' if r.passed else 'FAIL'} ({r.duration_ms}ms) - {r.detail}", flush=True)
            c_res.append(r)
        passed_cnt = sum(1 for c in c_res if c.passed)
        tot_tok = sum(c.total_tokens for c in c_res)
        avg_tok = int(tot_tok / max(1, len(c_res)))
        # Conservative blended cost estimate (~0.002 CNY per 1k tokens for low-cost / free-tier models)
        est_cost = 0.0 if ("flash" in run_spec.model or exec_mode != "LIVE_API") else round(tot_tok * 0.000002, 4)
        vendor_results.append(
            VendorEvalResult(
                vendor=spec.vendor,
                model=spec.model,
                execution_mode=exec_mode,
                cases_passed=passed_cnt,
                cases_total=len(cases),
                pass_rate=round(passed_cnt / max(1, len(cases)), 4),
                total_tokens=tot_tok,
                avg_tokens_per_board=avg_tok,
                est_cost_cny=est_cost,
                case_results=c_res,
            )
        )

    return EvalSuiteReport(
        timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
        git_commit=commit,
        git_tag=tag,
        git_dirty=dirty,
        mode=mode,
        vendors=vendor_results,
    )


def render_compatibility_md(report: EvalSuiteReport) -> str:
    lines = [
        "# 多模型厂商同版本兼容性实测记录 (COMPATIBILITY)",
        "",
        f"- **评测时间**: `{report.timestamp}`",
        f"- **作品版本**: `{report.git_tag}` (`commit {report.git_commit}`, `dirty={report.git_dirty}`)",
        f"- **复现命令**: `jlc-dfm eval --mode {report.mode}`",
        "",
        "## 一、真实 API 实测记录 (`LIVE_API`)",
        "",
        "| 厂商 | 模型名称与版本 | 状态 | 通过用例 | 通过率 | 单板均值 Token | 估算成本 (元) |",
        "| :--- | :--- | :--- | :--- | :--- | :---: | :---: |",
    ]
    live_rows = [v for v in report.vendors if v.execution_mode == "LIVE_API"]
    if not live_rows:
        lines.append("| (暂未配置真实 API Key) | - | `SKIPPED_NO_KEY` | 0/4 | 0% | - | - |")
    else:
        for v in live_rows:
            lines.append(
                f"| `{v.vendor}` | `{v.model}` | `{v.execution_mode}` | {v.cases_passed}/{v.cases_total} | "
                f"{v.pass_rate*100:.0f}% | {v.avg_tokens_per_board} | ¥{v.est_cost_cny:.4f} |"
            )

    lines.extend([
        "",
        "## 二、离线流程回归记录 (`DRY_RUN_MOCK` / `SKIPPED_NO_KEY`)",
        "",
        "| 厂商 | 模型名称与版本 | 模式 | 通过用例 | 通过率 |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ])
    other_rows = [v for v in report.vendors if v.execution_mode != "LIVE_API"]
    for v in other_rows:
        lines.append(
            f"| `{v.vendor}` | `{v.model}` | `{v.execution_mode}` | {v.cases_passed}/{v.cases_total} | {v.pass_rate*100:.0f}% |"
        )
    return "\n".join(lines) + "\n"


def write_eval_outputs(report: EvalSuiteReport, out_json: Path, out_md: Path) -> None:
    from jlc_dfm_agent.reporter.html_dashboard import write_eval_dashboard_html

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    out_md.write_text(render_compatibility_md(report), encoding="utf-8")
    write_eval_dashboard_html(report, out_json.parent / "eval_dashboard.html")
