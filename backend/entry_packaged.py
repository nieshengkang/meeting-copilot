"""Standalone packaged entrypoint for PyInstaller (`meeting-copilot-backend.exe`).

Responsibilities:
- Calls `multiprocessing.freeze_support()` before starting Uvicorn on Windows.
- Forces UTF-8 on stdout/stderr so headless pipe launches under Electron never hit CP936/GBK errors.
- Delegates directly to `app.main.main()` without altering development startup behavior.
- With `--mcp` (CCR-013): starts the **read-only local MCP server** on stdio instead of the
  HTTP backend.  This is how the packaged `meeting-copilot-mcp.cmd` launcher runs the MCP
  process from the installed sidecar without a Python install on the machine.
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
    args = sys.argv[1:]
    if args == ["--mcp", "--enable-review"]:
        from app.review_mcp import main as review_main

        raise SystemExit(review_main(["--enable-review"]))
    # The isolated candidate retains its existing, separately protected path.
    # Never interpret a mixed command line as an ordinary desktop launch.
    if args != ["--j4-candidate"] and any(arg.startswith("--j4-") for arg in args):
        from app.release_desktop import dispatch

        raise SystemExit(dispatch(args, sys.stdin.buffer))
    if "--mcp" in sys.argv[1:]:
        from app.mcp.server import main as mcp_main

        # `app.mcp.server.main` reads `--db` from argv (the launcher passes it) or MC_DATA_DIR.
        argv = [arg for arg in sys.argv[1:] if arg != "--mcp"]
        raise SystemExit(mcp_main(argv))
    from app.main import main as app_main

    app_main()


if __name__ == "__main__":
    main()
