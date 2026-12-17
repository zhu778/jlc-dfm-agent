"""Snapshot backup and atomic rollback utilities."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def hash_directory(directory: Path) -> dict[str, str]:
    """Compute relative-path -> SHA-256 map for all files in a directory."""
    out: dict[str, str] = {}
    for p in sorted(directory.rglob("*")):
        if p.is_file() and ".jlc_dfm_work" not in p.parts:
            rel = p.relative_to(directory).as_posix()
            out[rel] = _sha256_file(p)
    return out


class SnapshotManager:
    """Manages per-step snapshots inside .jlc_dfm_work/snapshots/<run_id>/."""

    def __init__(self, project_dir: Path, run_id: str) -> None:
        self.project_dir = project_dir.resolve()
        self.run_id = run_id
        self.root = self.project_dir / ".jlc_dfm_work" / "snapshots" / run_id
        self.root.mkdir(parents=True, exist_ok=True)

    def create_snapshot(self, step: int, note: str = "") -> Path:
        snap_dir = self.root / f"step_{step}"
        if snap_dir.exists():
            shutil.rmtree(snap_dir)
        snap_dir.mkdir(parents=True, exist_ok=True)

        hashes: dict[str, str] = {}
        for p in sorted(self.project_dir.rglob("*")):
            if ".jlc_dfm_work" in p.parts:
                continue
            rel = p.relative_to(self.project_dir)
            dest = snap_dir / rel
            if p.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            elif p.is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dest)
                hashes[rel.as_posix()] = _sha256_file(dest)

        manifest = {"step": step, "note": note, "files": hashes}
        (snap_dir / "_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return snap_dir

    def restore_snapshot(self, snap_dir: Path) -> bool:
        manifest_path = snap_dir / "_manifest.json"
        expected: dict[str, str] = {}
        if manifest_path.is_file():
            expected = json.loads(manifest_path.read_text(encoding="utf-8")).get("files", {})

        for rel in expected:
            src = snap_dir / rel
            dst = self.project_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

        actual = hash_directory(self.project_dir)
        return all(actual.get(k) == v for k, v in expected.items())
