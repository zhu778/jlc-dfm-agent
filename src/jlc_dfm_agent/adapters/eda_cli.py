"""Adapter for JLCEDA Pro headless CLI (format validate, open, invoke PCB_Drc.check)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from jlc_dfm_agent.doctor import _find_first

NativeDrcStatus = Literal["PASS", "FAIL", "SKIPPED", "ERROR"]

_CHECK_DRC_JS = """
let pcbs = [];
for (let i = 0; i < 20; i++) {
  await eda.dmt_Project.waitForReady().catch(() => false);
  pcbs = await eda.dmt_Pcb.getAllPcbsInfo().catch(() => []);
  if (pcbs && pcbs.length) break;
  await new Promise(r => setTimeout(r, 500));
}
if (!pcbs || !pcbs.length) throw new Error('No PCB found in project');
const tabId = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
if (!tabId || !(await eda.dmt_EditorControl.waitForDocumentReady(tabId))) {
  throw new Error('PCB document not ready');
}
await eda.dmt_EditorControl.activateDocument(tabId);
const passed = await eda.pcb_Drc.check(true, false, false);
const details = await eda.pcb_Drc.check(true, false, true);
await eda.pcb_Document.save();
return {
  pcbName: pcbs[0].name,
  passed: Boolean(passed),
  categoryCount: Array.isArray(details) ? details.length : 0,
  details: Array.isArray(details) ? details : []
};
""".strip()


class NativeDrcResult(BaseModel):
    status: NativeDrcStatus
    format_valid: bool | None = None
    pcb_name: str | None = None
    category_count: int = 0
    error_message: str = ""
    details: list[Any] = []


def _find_lceda_exe() -> str | None:
    return _find_first(
        [
            os.environ.get("JLCEDA_PRO_EXE"),
            "lceda-pro",
            r"E:\应用\lceda-pro\lceda-pro.exe",
            r"C:\Program Files\JLCEDA-Pro\lceda-pro.exe",
        ]
    )


def _find_pwsh_exe() -> str:
    return _find_first(["pwsh", r"C:\Program Files\PowerShell\7\pwsh.exe"]) or "powershell"


def _run_lceda(lceda_exe: str, args: list[str], timeout: float = 60.0) -> tuple[int, str]:
    pwsh = _find_pwsh_exe()
    quoted_args = " ".join(f"'{a}'" for a in args)
    ps_cmd = f"& '{lceda_exe}' {quoted_args} | Out-String -Width 4096"
    proc = subprocess.run(
        [pwsh, "-NoProfile", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    return proc.returncode, (proc.stdout or proc.stderr or "").strip()


def _parse_json_output(text: str) -> dict[str, Any] | None:
    for line in reversed(text.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                return json.loads(s)
            except json.JSONDecodeError:
                continue
    idx = text.find("{")
    if idx >= 0:
        try:
            return json.loads(text[idx:])
        except json.JSONDecodeError:
            return None
    return None


def validate_epcb2_format(project_dir: Path, lceda_exe: str | None = None) -> tuple[bool, str]:
    exe = lceda_exe or _find_lceda_exe()
    if not exe:
        return False, "lceda-pro.exe not found"
    epcb2 = sorted(project_dir.glob("pcb/*.epcb2"))
    if not epcb2:
        return False, "No pcb/*.epcb2 file found"
    rc, out = _run_lceda(exe, ["format", "validate", str(epcb2[0])], timeout=30.0)
    parsed = _parse_json_output(out)
    if parsed and parsed.get("ok"):
        return True, ""
    return rc == 0, out[:300]


def run_native_pcb_drc(project_dir: str | Path, timeout: float = 90.0) -> NativeDrcResult:
    """Run format validate + headless JLCEDA Pro PCB_Drc.check on an .eprj3 project."""
    proj = Path(project_dir).resolve()
    exe = _find_lceda_exe()
    if not exe:
        return NativeDrcResult(status="SKIPPED", error_message="未找到 lceda-pro.exe，跳过原生 DRC")

    eprj3_files = list(proj.glob("*.eprj3"))
    if not eprj3_files:
        return NativeDrcResult(status="ERROR", error_message=f"未找到 .eprj3 文件: {proj}")

    fmt_ok, fmt_msg = validate_epcb2_format(proj, exe)

    session_id: str | None = None
    with tempfile.TemporaryDirectory(prefix="jlcdfm_") as tmpdir:
        js_file = Path(tmpdir) / "check_drc.js"
        js_file.write_text(_CHECK_DRC_JS, encoding="utf-8")

        try:
            _, open_out = _run_lceda(exe, ["open", "--path", str(eprj3_files[0]), "--headless"], timeout=timeout)
            open_json = _parse_json_output(open_out)
            if not open_json or not open_json.get("ok"):
                return NativeDrcResult(
                    status="ERROR",
                    format_valid=fmt_ok,
                    error_message=f"open --headless 失败: {open_out[:300]}",
                )
            session_id = str(open_json.get("value", {}).get("sessionId") or open_json.get("value") or "")
            if not session_id:
                return NativeDrcResult(
                    status="ERROR",
                    format_valid=fmt_ok,
                    error_message=f"未获取到 sessionId: {open_out[:200]}",
                )

            _, inv_out = _run_lceda(
                exe, ["invoke", "--session", session_id, "--code-file", str(js_file)], timeout=timeout
            )
            inv_json = _parse_json_output(inv_out)
            if not inv_json or not inv_json.get("ok"):
                return NativeDrcResult(
                    status="ERROR",
                    format_valid=fmt_ok,
                    error_message=f"invoke check_drc.js 失败: {inv_out[:300]}",
                )
            val = inv_json.get("value") or {}
            passed = bool(val.get("passed"))
            return NativeDrcResult(
                status="PASS" if passed else "FAIL",
                format_valid=fmt_ok,
                pcb_name=val.get("pcbName"),
                category_count=int(val.get("categoryCount", 0)),
                details=val.get("details") or [],
                error_message="" if fmt_ok else f"format validate: {fmt_msg}",
            )
        except Exception as exc:
            return NativeDrcResult(status="ERROR", format_valid=fmt_ok, error_message=str(exc))
        finally:
            if session_id:
                try:
                    _run_lceda(exe, ["session", "close", "--session", session_id, "--destroy"], timeout=15.0)
                except Exception:
                    pass
