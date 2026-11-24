"""Standalone packaged entrypoint for PyInstaller (`meeting-copilot-backend.exe`).

Responsibilities:
- Calls `multiprocessing.freeze_support()` before starting Uvicorn on Windows.
- Forces UTF-8 on stdout/stderr so headless pipe launches under Electron never hit CP936/GBK errors.
- Delegates directly to `app.main.main()` without altering development startup behavior.
"""

from __future__ import annotations

import multiprocessing
import sys


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def main() -> None:
    multiprocessing.freeze_support()
    _configure_stdio_utf8()
    from app.main import main as app_main

    app_main()


if __name__ == "__main__":
    main()
