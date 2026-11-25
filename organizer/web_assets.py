from __future__ import annotations

import mimetypes
import sys
from pathlib import Path


def assets_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "frontend_dist"
    return Path(__file__).resolve().parent.parent / "frontend" / "dist"


def get_asset(url_path: str) -> tuple[bytes | None, str]:
    root = assets_root().resolve()
    relative = "index.html" if url_path in {"/", "/index.html"} else url_path.lstrip("/")
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None, "text/plain"
    return path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream"
