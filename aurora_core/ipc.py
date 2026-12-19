"""Backward-compatible IPC with the running desktop GUI.

The GUI watches <config>/cmd.txt and writes <config>/status.json.
That contract is kept exactly; MCP/mobile/agent layers sit on top.
"""
from __future__ import annotations
import json, os, sys
from pathlib import Path
from .paths import app_paths

def read_status(paths=None) -> dict:
    paths = paths or app_paths()
    try:
        data = json.loads(paths.status.read_text(encoding="utf-8"))
        data.setdefault("state", "running")
        return data
    except Exception:
        return {"state": "not-running"}

def is_running(paths=None) -> bool:
    paths = paths or app_paths()
    try:
        pid = int(paths.pid.read_text().strip())
    except Exception:
        return False
    if sys.platform == "win32":
        # os.kill(pid, 0) is NOT a safe probe on Windows.
        try:
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return paths.status.exists()
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    proc = Path(f"/proc/{pid}/cmdline")
    if proc.exists():
        return "aurora" in proc.read_text(errors="replace").lower()
    return True

def send_command(args: list[str], paths=None) -> dict:
    paths = (paths or app_paths()).ensure()
    if not is_running(paths):
        return {"ok": False, "error": "Aurora desktop app is not running",
                "hint": "Launch the desktop app, or use library/search tools offline."}
    # Atomic-ish replace so the GUI never reads a half-written command.
    tmp = paths.command.with_suffix(".tmp")
    tmp.write_text("\n".join(str(a) for a in args), encoding="utf-8")
    os.replace(tmp, paths.command)
    return {"ok": True, "sent": args}
