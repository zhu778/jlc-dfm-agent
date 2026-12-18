"""Headless PCB PNG export via official easyeda-viewer and Playwright Chromium."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


def find_playwright_chromium(browsers_root: str | Path | None = None) -> Path:
    root = Path(browsers_root or os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or r"E:\eda比赛\适配软件\browsers")
    for pattern in ("chromium-*/chrome-win64/chrome.exe", "chromium-*/chrome-win/chrome.exe"):
        matches = sorted(root.glob(pattern))
        if matches:
            return matches[-1]
    raise FileNotFoundError(f"Playwright Chromium not found under {root}")


def find_easyeda_viewer(viewer_repo: str | Path | None = None) -> Path:
    cand = Path(viewer_repo or os.environ.get("EASYEDA_VIEWER_DIR") or r"E:\eda比赛\GitHub\official\easyeda-viewer")
    if not (cand / "scripts" / "export.mjs").is_file():
        raise FileNotFoundError(f"easyeda-viewer export.mjs not found in {cand}")
    return cand


def _resolve_doc_name(eprj3_dir: str | Path, doc_name: str | None) -> str:
    if doc_name:
        return doc_name
    pcb_dir = Path(eprj3_dir).resolve() / "pcb"
    if pcb_dir.is_dir():
        epcbs = sorted(pcb_dir.glob("*.epcb2"))
        for p in epcbs:
            if p.stem == "PCB1":
                return "PCB1"
        if epcbs:
            return epcbs[0].stem
    return "PCB1"


def export_pcb_png(
    eprj3_dir: str | Path,
    out_png: str | Path,
    doc_name: str | None = None,
    viewer_repo: str | Path | None = None,
    browsers_root: str | Path | None = None,
    width: int = 1200,
    timeout: float = 90.0,
) -> Path:
    """Render an .eprj3 PCB document to PNG using easyeda-viewer headless export."""
    viewer = find_easyeda_viewer(viewer_repo)
    chrome = find_playwright_chromium(browsers_root)
    resolved_doc = _resolve_doc_name(eprj3_dir, doc_name)
    out_path = Path(out_png).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    env = {
        **os.environ,
        "CHROME_PATH": str(chrome),
        "PUPPETEER_EXECUTABLE_PATH": str(chrome),
    }
    cmd = [
        "node",
        str(viewer / "scripts" / "export.mjs"),
        str(Path(eprj3_dir).resolve()),
        "--doc",
        resolved_doc,
        "--out",
        str(out_path),
        "--width",
        str(width),
        "--chrome",
        str(chrome),
    ]
    proc = subprocess.run(
        cmd,
        cwd=viewer,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f"easyeda-viewer export failed (rc={proc.returncode}): {proc.stderr or proc.stdout}")
    return out_path
