"""Environment diagnostics for JLCEDA Pro CLI and supporting toolchains."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel


class ToolCheck(BaseModel):
    """Result of probing a single local tool or runtime."""

    name: str
    required: bool
    ok: bool
    path: str | None = None
    version: str | None = None
    note: str = ""


def _run_version(exe: str, args: list[str] | None = None, timeout: float = 5.0) -> str | None:
    try:
        proc = subprocess.run(
            [exe, *(args or ["--version"])],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        return out.splitlines()[0].strip() if out else None
    except Exception:
        return None


def _find_first(candidates: Iterable[str | Path | None]) -> str | None:
    for item in candidates:
        if not item:
            continue
        s = str(item)
        found = shutil.which(s)
        if found:
            return found
        p = Path(s)
        if p.is_file():
            return str(p)
    return None


def run_doctor() -> list[ToolCheck]:
    """Probe all required and recommended local tools for JLC-DFM-Agent."""
    checks: list[ToolCheck] = []

    # 1. Python
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    checks.append(
        ToolCheck(
            name="Python",
            required=True,
            ok=sys.version_info >= (3, 11),
            path=sys.executable,
            version=py_ver,
            note="" if sys.version_info >= (3, 11) else "Requires Python >= 3.11",
        )
    )

    # 2. JLCEDA Pro CLI
    lceda_exe = _find_first(
        [
            os.environ.get("JLCEDA_PRO_EXE"),
            "lceda-pro",
            r"E:\应用\lceda-pro\lceda-pro.exe",
            r"C:\Program Files\JLCEDA-Pro\lceda-pro.exe",
        ]
    )
    lceda_ver = _run_version(lceda_exe, ["--help"]) if lceda_exe else None
    lceda_doc = _run_version(lceda_exe, ["doctor"]) if lceda_exe else None
    lceda_note = ""
    if not lceda_exe:
        lceda_note = "Set JLCEDA_PRO_EXE or add lceda-pro to PATH"
    elif lceda_doc:
        lceda_note = "lceda-pro doctor: OK"
    checks.append(
        ToolCheck(
            name="JLCEDA Pro CLI",
            required=True,
            ok=lceda_exe is not None,
            path=lceda_exe,
            version=lceda_ver,
            note=lceda_note,
        )
    )

    # 3. PowerShell 7
    pwsh_exe = _find_first(["pwsh", r"C:\Program Files\PowerShell\7\pwsh.exe"])
    checks.append(
        ToolCheck(
            name="PowerShell 7",
            required=False,
            ok=pwsh_exe is not None,
            path=pwsh_exe,
            version=_run_version(pwsh_exe) if pwsh_exe else None,
            note="" if pwsh_exe else "Recommended on Windows to avoid PS 5.1 encoding issues",
        )
    )

    # 4. Git
    git_exe = _find_first(["git"])
    checks.append(
        ToolCheck(
            name="Git",
            required=True,
            ok=git_exe is not None,
            path=git_exe,
            version=_run_version(git_exe) if git_exe else None,
        )
    )

    # 5. Node.js
    node_exe = _find_first(["node"])
    checks.append(
        ToolCheck(
            name="Node.js",
            required=False,
            ok=node_exe is not None,
            path=node_exe,
            version=_run_version(node_exe) if node_exe else None,
            note="" if node_exe else "Needed for easyeda-viewer PNG/SVG export",
        )
    )

    # 6. KiCad CLI
    local_app = os.environ.get("LOCALAPPDATA", "")
    kicad_exe = _find_first(
        [
            "kicad-cli",
            Path(local_app) / "Programs" / "KiCad" / "10.0" / "bin" / "kicad-cli.exe" if local_app else None,
            r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe",
        ]
    )
    checks.append(
        ToolCheck(
            name="KiCad CLI",
            required=False,
            ok=kicad_exe is not None,
            path=kicad_exe,
            version=_run_version(kicad_exe) if kicad_exe else None,
            note="" if kicad_exe else "Optional: used for KiCad 4/6-layer board conversion",
        )
    )

    # 7. Playwright Chromium path (portable discovery)
    pw_candidates = [
        Path(p)
        for p in [
            os.environ.get("PLAYWRIGHT_BROWSERS_PATH"),
            Path(local_app) / "ms-playwright" if local_app else None,
            Path.home() / ".cache" / "ms-playwright",
            r"E:\eda比赛\适配软件\browsers",
        ]
        if p
    ]
    pw_found: Path | None = None
    for cand in pw_candidates:
        if cand.is_dir() and any(p.name.startswith("chromium") for p in cand.iterdir()):
            pw_found = cand
            break
    checks.append(
        ToolCheck(
            name="Playwright Chromium",
            required=False,
            ok=pw_found is not None,
            path=str(pw_found) if pw_found else None,
            version="installed" if pw_found else None,
            note="" if pw_found else "Optional: run `playwright install chromium` or set PLAYWRIGHT_BROWSERS_PATH",
        )
    )

    return checks
