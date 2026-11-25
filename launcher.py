from __future__ import annotations

import sys
import traceback
from pathlib import Path


def _error_log_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().with_name("SmartFileOrganizer-error.log")
    return Path(__file__).resolve().with_name("SmartFileOrganizer-error.log")


def run() -> int:
    from organizer.web import main
    return main()


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except SystemExit:
        raise
    except Exception:
        try:
            _error_log_path().write_text(traceback.format_exc(), encoding="utf-8")
        except Exception:
            pass
        raise
