from __future__ import annotations

import os
from pathlib import Path

from .core import CATEGORIES, DEFAULT_OUTPUT_DIRNAME, FileRecord

DEFAULT_SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env",
    ".next", ".nuxt", "dist", "build", "target", ".cache", ".turbo", ".idea",
    ".vscode", "coverage", ".pytest_cache", DEFAULT_OUTPUT_DIRNAME, "organized", "_organized", "_organizer_logs",
    "00_تکراری‌ها", *CATEGORIES,
}


def _record(path: Path, root: Path, kind: str) -> FileRecord | None:
    try:
        st = path.stat()
        rel = str(path.relative_to(root))
        return FileRecord(
            path=str(path),
            rel=rel,
            parent="" if path.parent == root else str(path.parent.relative_to(root)),
            name=path.name,
            ext=path.suffix.lower(),
            size=0 if kind == "dir" else st.st_size,
            mtime=st.st_mtime,
            kind=kind,
            depth=len(Path(rel).parts) - 1,
        )
    except (OSError, ValueError):
        return None


def scan_folder(root: str | Path, recursive: bool = False, include_hidden: bool = False) -> list[FileRecord]:
    """Scan files safely.

    Default mode is shallow: loose files in the root plus top-level folders as reviewable
    containers. Deep mode is available but dependency/build folders are always skipped.
    """
    root_path = Path(root).expanduser().resolve()
    if not root_path.is_dir():
        raise FileNotFoundError(f"Folder not found: {root_path}")

    records: list[FileRecord] = []
    if not recursive:
        for item in root_path.iterdir():
            if not include_hidden and item.name.startswith("."):
                continue
            if item.is_file():
                rec = _record(item, root_path, "file")
                if rec:
                    records.append(rec)
            elif item.is_dir() and item.name not in DEFAULT_SKIP_DIRS:
                rec = _record(item, root_path, "dir")
                if rec:
                    records.append(rec)
        return sorted(records, key=lambda r: (r.kind != "dir", r.rel.lower()))

    for current, dirs, files in os.walk(root_path, topdown=True, followlinks=False):
        dirs[:] = [
            d for d in dirs
            if d not in DEFAULT_SKIP_DIRS and (include_hidden or not d.startswith("."))
        ]
        current_path = Path(current)
        for filename in files:
            if not include_hidden and filename.startswith("."):
                continue
            rec = _record(current_path / filename, root_path, "file")
            if rec:
                records.append(rec)
    return sorted(records, key=lambda r: r.rel.lower())
