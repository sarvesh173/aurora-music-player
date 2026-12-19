"""Backward-compatible IPC with the running desktop GUI.

Legacy contract (unchanged): the GUI polls <config>/cmd.txt every 500ms,
reads newline-separated args, unlinks the file, then dispatches on
args[0] (extra trailing lines are ignored); it writes <config>/status.json
on state changes with an "updated" ISO timestamp.

On top of that, without requiring a GUI change:

* Queue, not single-slot: commands are enqueued as JSON files under
  <config>/cmd-queue/ and promoted FIFO into cmd.txt only when the slot
  is free, so a rapid second command no longer overwrites (drops) the
  first. A legacy/external cmd.txt is waited behind, never overwritten.
* Command id: each command carries a trailing ``#aurora-cmd-id:<id>``
  line in cmd.txt (ignored by the current GUI dispatch), correlating
  queue entry, cmd.txt contents and acks. ``parse_command_text`` strips
  it for a future GUI.
* Honest ack levels: "queued" -> "delivered" (in cmd.txt) -> "consumed"
  (GUI unlinked cmd.txt, i.e. read it; dispatch success is *not* claimed)
  -> "acknowledged" (GUI echoed the id in ack.json via ``write_ack`` or
  as status.json ``last_command_id``; future GUI). ``wait_for_ack`` polls
  for these; nothing here fabricates an ack the GUI did not give.
* Stale status: ``read_status`` flags status.json left behind by a dead
  GUI (or a playing track long past its duration) instead of presenting
  it as live now-playing.
"""
from __future__ import annotations
import json, os, sys, threading, time, uuid
from datetime import datetime, timezone
from pathlib import Path
from .paths import app_paths

_MARKER = "#aurora-cmd-id:"
_ACKED = ("consumed", "acknowledged")
# GUI polls cmd.txt every 500ms; if our delivered file is replaced by a
# different command well within a few polls it was overwritten before
# consumption (requeue), after that it was almost surely consumed first.
_OVERWRITE_WINDOW = 2.0

def _queue_dir(paths) -> Path:
    return paths.config_dir / "cmd-queue"

def _ack_file(paths) -> Path:
    return paths.config_dir / "ack.json"

def parse_command_text(text: str) -> tuple[list[str], str | None]:
    """Split cmd.txt contents into (args, command_id|None)."""
    lines = [ln for ln in str(text).strip().split("\n") if ln != ""]
    command_id = None
    if lines and lines[-1].startswith(_MARKER):
        command_id = lines.pop()[len(_MARKER):].strip() or None
    return lines, command_id

def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)

def _read_json(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None

# --- status ---------------------------------------------------------------

def _status_age(paths, data) -> float | None:
    updated = data.get("updated")
    if isinstance(updated, str) and updated:
        try:
            ts = datetime.fromisoformat(updated.replace("Z", "+00:00"))
            now = datetime.now(timezone.utc) if ts.tzinfo else datetime.now()
            return max(0.0, (now - ts).total_seconds())
        except ValueError:
            pass
    try:
        return max(0.0, time.time() - paths.status.stat().st_mtime)
    except OSError:
        return None

def read_status(paths=None, *, stale_after: float = 10.0) -> dict:
    paths = paths or app_paths()
    data = _read_json(paths.status)
    if data is None:
        return {"state": "not-running", "running": False,
                "stale": False, "age_sec": None, "stale_reason": None}
    data.setdefault("state", "running")
    running = is_running(paths)
    age = _status_age(paths, data)
    stale, reason = False, None
    if not running and (age is None or age > stale_after):
        # Leftover status.json from an exited/crashed GUI: do not present
        # its last track as currently playing.
        stale, reason = True, "gui-not-running"
        data["reported_state"] = data["state"]
        data["state"] = "not-running"
    elif running and data.get("state") == "playing" and age is not None:
        duration = data.get("duration_sec") or 0
        position = data.get("position_sec") or 0
        if duration > 0 and age > max(0, duration - position) + 30:
            stale, reason = True, "playback-overdue"
    elif age is None:
        stale, reason = True, "missing-updated"
    data.update(running=running, stale=stale, stale_reason=reason,
                age_sec=round(age, 1) if age is not None else None)
    ack = _read_json(_ack_file(paths))
    if ack is not None:
        data.setdefault("last_ack", ack)
    return data

def is_running(paths=None) -> bool:
    paths = paths or app_paths()
    try:
        pid = int(paths.pid.read_text().strip())
        if pid <= 0:
            return False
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
        try:
            return "aurora" in proc.read_text(errors="replace").lower()
        except OSError:
            return False
    return True

# --- command queue / ack ----------------------------------------------------

def _entries(paths) -> list[tuple[Path, dict]]:
    qdir = _queue_dir(paths)
    out = []
    try:
        files = sorted(qdir.glob("*.json"))
    except OSError:
        return out
    for f in files:
        data = _read_json(f)
        if data and data.get("id") and isinstance(data.get("args"), list):
            out.append((f, data))
    return out

def queue_depth(paths=None) -> int:
    paths = paths or app_paths()
    try:
        return len(list(_queue_dir(paths).glob("*.json")))
    except OSError:
        return 0

def _record_ack(paths, command_id: str, ack: str) -> None:
    adir = _queue_dir(paths) / "acks"
    try:
        adir.mkdir(parents=True, exist_ok=True)
        _write_atomic(adir / f"{command_id}.json", json.dumps(
            {"command_id": command_id, "ack": ack,
             "at": datetime.now().isoformat()}))
        records = sorted(adir.glob("*.json"),
                         key=lambda p: p.stat().st_mtime)
        for old in records[:-100]:
            old.unlink(missing_ok=True)
    except OSError:
        pass

def _gui_acknowledged(paths, command_id: str) -> bool:
    ack = _read_json(_ack_file(paths))
    if ack and ack.get("command_id") == command_id:
        return True
    status = _read_json(paths.status) or {}
    if status.get("last_command_id") == command_id:
        return True
    last = status.get("ack")
    return isinstance(last, dict) and last.get("command_id") == command_id

def write_ack(paths, command_id: str, ok: bool = True, detail: str = "") -> dict:
    """GUI-side helper: acknowledge a command id in ack.json.

    The current GUI does not call this yet (it is not required to); until
    it does, senders only ever see ack="consumed", never "acknowledged".
    """
    paths = (paths or app_paths()).ensure()
    payload = {"command_id": command_id, "ack": "acknowledged", "ok": bool(ok),
               "detail": detail, "at": datetime.now().isoformat()}
    _write_atomic(_ack_file(paths), json.dumps(payload))
    return payload

def command_state(command_id: str, paths=None) -> str:
    """queued | delivered | consumed | acknowledged | unknown"""
    paths = paths or app_paths()
    record = _read_json(_queue_dir(paths) / "acks" / f"{command_id}.json")
    if record and record.get("ack") in _ACKED:
        return record["ack"]
    if _gui_acknowledged(paths, command_id):
        return "acknowledged"
    for _, entry in _entries(paths):
        if entry["id"] == command_id:
            return entry.get("state", "queued")
    return "unknown"

class _PromoteLock:
    """Cross-process lock via atomic mkdir, with stale-lock recovery."""
    def __init__(self, paths):
        self.dir = _queue_dir(paths) / ".promote.lock"
        self.held = False
    def __enter__(self):
        deadline = time.monotonic() + 1.0
        while True:
            try:
                self.dir.parent.mkdir(parents=True, exist_ok=True)
                self.dir.mkdir()
                self.held = True
                return self
            except FileExistsError:
                try:
                    if time.time() - self.dir.stat().st_mtime > 10:
                        self.dir.rmdir()
                        continue
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    return self
                time.sleep(0.01)
            except OSError:
                return self
    def __exit__(self, *exc):
        if self.held:
            try:
                self.dir.rmdir()
            except OSError:
                pass

def drain_queue(paths=None) -> int:
    """Promote/ack queued commands as far as the cmd.txt slot allows.

    Returns the number of commands still queued or awaiting consumption.
    """
    paths = (paths or app_paths()).ensure()
    with _PromoteLock(paths) as lock:
        if not lock.held:
            return queue_depth(paths)
        while True:
            entries = _entries(paths)
            if not entries:
                return 0
            entry_file, entry = entries[0]
            command_id = entry["id"]
            if _gui_acknowledged(paths, command_id):
                _record_ack(paths, command_id, "acknowledged")
                entry_file.unlink(missing_ok=True)
                continue
            try:
                current = paths.command.read_text(encoding="utf-8")
            except OSError:
                current = None
            if current is None:
                if entry.get("state") == "delivered":
                    _record_ack(paths, command_id, "consumed")
                    entry_file.unlink(missing_ok=True)
                    continue
                _write_atomic(paths.command, "\n".join(
                    [*entry["args"], f"{_MARKER}{command_id}"]))
                entry.update(state="delivered", delivered_at=time.time())
                _write_atomic(entry_file, json.dumps(entry))
                continue
            _, slot_id = parse_command_text(current)
            if slot_id == command_id:
                if entry.get("state") != "delivered":
                    entry.update(state="delivered", delivered_at=time.time())
                    _write_atomic(entry_file, json.dumps(entry))
                return len(entries)          # awaiting GUI consumption
            # Slot held by a legacy/external command: wait behind it.
            if entry.get("state") == "delivered":
                age = time.time() - float(entry.get("delivered_at") or 0)
                if age > _OVERWRITE_WINDOW:
                    # GUI had many polls to consume ours before this
                    # command appeared; ours was consumed, not dropped.
                    _record_ack(paths, command_id, "consumed")
                    entry_file.unlink(missing_ok=True)
                    continue
                # Overwritten before the GUI could read it: requeue
                # rather than silently losing the command.
                entry.update(state="queued", delivered_at=None)
                _write_atomic(entry_file, json.dumps(entry))
            return len(entries)

_promoters: set[str] = set()
_promoters_lock = threading.Lock()

def _ensure_promoter(paths) -> None:
    """Background thread draining the queue as the GUI frees cmd.txt.

    Needed because send_command is non-blocking by default: without it,
    queued commands would wait for the next send. Entries persist on
    disk, so a short-lived process exiting loses nothing; the next
    send_command/drain_queue resumes promotion.
    """
    key = str(paths.config_dir)
    with _promoters_lock:
        if key in _promoters:
            return
        _promoters.add(key)
    def run():
        idle_since, signature = time.monotonic(), None
        try:
            while queue_depth(paths) > 0:
                drain_queue(paths)
                entries = _entries(paths)
                sig = [(e["id"], e.get("state")) for _, e in entries]
                if sig != signature:
                    signature, idle_since = sig, time.monotonic()
                elif time.monotonic() - idle_since > 60:
                    break            # GUI hung/gone; entries stay on disk
                time.sleep(0.05)
        finally:
            with _promoters_lock:
                _promoters.discard(key)
    threading.Thread(target=run, daemon=True,
                     name="aurora-ipc-promoter").start()

def wait_for_ack(command_id: str, paths=None, timeout: float = 2.0,
                 poll_interval: float = 0.05) -> dict:
    paths = paths or app_paths()
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        drain_queue(paths)
        state = command_state(command_id, paths)
        if state in _ACKED or time.monotonic() >= deadline:
            return {"command_id": command_id, "ack": state,
                    "consumed": state in _ACKED,
                    "acknowledged": state == "acknowledged",
                    "timed_out": state not in _ACKED}
        time.sleep(min(poll_interval, max(0.0, deadline - time.monotonic())))

def send_command(args: list[str], paths=None, *, wait_ack: bool = False,
                 ack_timeout: float = 2.0) -> dict:
    """Enqueue a command for the GUI; never overwrites a pending one.

    Returns ok=True once accepted into the queue, with ``command_id``
    and the current ``ack`` level (queued/delivered/consumed/
    acknowledged). ok does not claim the GUI applied the command;
    pass wait_ack=True to wait up to ack_timeout for consumption.
    """
    if not isinstance(args, (list, tuple)) or not args:
        return {"ok": False, "ack": "not-sent",
                "error": "command args must be a non-empty list"}
    clean = []
    for a in args:
        if isinstance(a, bool) or not isinstance(a, (str, int, float)):
            return {"ok": False, "ack": "not-sent",
                    "error": f"invalid command arg type: {type(a).__name__}"}
        text = str(a)
        if any(c in text for c in "\n\r\0"):
            return {"ok": False, "ack": "not-sent",
                    "error": "command args must not contain newlines"}
        clean.append(text)
    if not clean[0].strip():
        return {"ok": False, "ack": "not-sent", "error": "empty command"}
    paths = (paths or app_paths()).ensure()
    if not is_running(paths):
        return {"ok": False, "ack": "not-sent",
                "error": "Aurora desktop app is not running",
                "hint": "Launch the desktop app, or use library/search tools offline."}
    command_id = uuid.uuid4().hex
    qdir = _queue_dir(paths)
    qdir.mkdir(parents=True, exist_ok=True)
    entry = {"id": command_id, "args": clean, "state": "queued",
             "created_at": datetime.now().isoformat()}
    _write_atomic(qdir / f"{time.time_ns():020d}-{command_id}.json",
                  json.dumps(entry))
    drain_queue(paths)
    _ensure_promoter(paths)
    result = {"ok": True, "sent": clean, "command_id": command_id,
              "ack": command_state(command_id, paths),
              "queue_depth": queue_depth(paths)}
    result["queued"] = result["ack"] == "queued"
    if wait_ack:
        ack = wait_for_ack(command_id, paths, timeout=ack_timeout)
        result.update(ack=ack["ack"], consumed=ack["consumed"],
                      acknowledged=ack["acknowledged"],
                      timed_out=ack["timed_out"],
                      queued=ack["ack"] == "queued",
                      queue_depth=queue_depth(paths))
    return result
