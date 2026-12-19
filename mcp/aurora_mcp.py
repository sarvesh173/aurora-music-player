#!/usr/bin/env python3
"""Aurora MCP server (stdio, JSON-RPC 2.0, zero extra dependencies).

Implements the MCP initialize / tools/list / tools/call surface so any
MCP client (Claude, Cursor, Codex, Hermes...) can control Aurora.
Playback goes through the existing desktop IPC (cmd.txt/status.json),
so the GUI, CLI and MCP never fight over the player.

Arguments are validated strictly (types, ranges, unknown keys, file
existence) and errors are returned as ``{"ok": false, "error": ...,
"field": ...}`` instead of being clamped/coerced into a different
action. Playback commands wait briefly for the IPC ack and report its
real level (queued/delivered/consumed/acknowledged); now_playing
reports ``stale``/``age_sec`` when status.json is not live.

Run:  python3 mcp/aurora_mcp.py
"""
from __future__ import annotations
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aurora_core.agent import handle_multimodal
from aurora_core.ipc import read_status, send_command
from aurora_core.library import SUPPORTED, scan_library, search_tracks
from aurora_core.paths import app_paths, default_music_dir
from aurora_core.search import search_itunes

TOOLS = [
    ("now_playing", "Current playback state, track, queue, volume", {}),
    ("play", "Resume playback", {}), ("pause", "Pause playback", {}),
    ("toggle", "Toggle play/pause", {}), ("next_track", "Next track", {}),
    ("previous_track", "Previous track", {}), ("stop", "Stop playback", {}),
    ("set_volume", "Set volume 0-100", {"volume": {"type": "integer", "minimum": 0, "maximum": 100}}),
    ("play_file", "Play a local audio file", {"path": {"type": "string"}}),
    ("queue_add", "Add file to queue (next_up=true plays it next)",
     {"path": {"type": "string"}, "next_up": {"type": "boolean"}}),
    ("queue_clear", "Clear the queue", {}),
    ("search_library", "Search the local music library",
     {"query": {"type": "string"}, "music_dir": {"type": "string"},
      "limit": {"type": "integer", "minimum": 1, "maximum": 500}}),
    ("list_library", "List local library tracks",
     {"music_dir": {"type": "string"},
      "limit": {"type": "integer", "minimum": 1, "maximum": 500}}),
    ("search_online", "Search online catalogue (iTunes, no API key)",
     {"query": {"type": "string"}, "country": {"type": "string"}}),
    ("download_track", "Download an online track by track_id via the desktop app",
     {"track_id": {"type": "string"}}),
    ("visualizer_state", "Visualizer mode/config from status", {}),
    ("multimodal", "Text + image (album art) + audio file agent input",
     {"text": {"type": "string"}, "image_path": {"type": "string"},
      "audio_path": {"type": "string"}}),
]
_REQUIRED = {"set_volume": ["volume"], "play_file": ["path"],
             "queue_add": ["path"], "search_library": ["query"],
             "search_online": ["query"], "download_track": ["track_id"]}
_PROPS = {name: props for name, _, props in TOOLS}
_SIMPLE = {"play": "--play", "pause": "--pause", "toggle": "--toggle",
           "next_track": "--next", "previous_track": "--prev",
           "stop": "--stop", "queue_clear": "--queue-clear"}
_ACK_TIMEOUT = 2.0

def _tool_defs():
    return [{"name": n, "description": d,
             "inputSchema": {"type": "object", "properties": props,
                             "required": _REQUIRED.get(n, []),
                             "additionalProperties": False}}
            for n, d, props in TOOLS]

class _Invalid(ValueError):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field

def _validate(name: str, args) -> dict:
    """Return cleaned args or raise _Invalid(field, message)."""
    if name not in _PROPS:
        raise _Invalid("name", f"unknown tool: {name}")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise _Invalid("arguments", "arguments must be an object")
    unknown = set(args) - set(_PROPS[name])
    if unknown:
        raise _Invalid(sorted(unknown)[0],
                       f"unknown argument for {name}: {sorted(unknown)[0]}")
    for field in _REQUIRED.get(name, []):
        if field not in args or args[field] is None:
            raise _Invalid(field, f"missing required argument: {field}")
    out = dict(args)

    def need_str(field, *, required=False, max_len=4096):
        if field not in out:
            return
        value = out[field]
        if not isinstance(value, str) or (required and not value.strip()):
            raise _Invalid(field, f"{field} must be a "
                           f"{'non-empty ' if required else ''}string")
        if len(value) > max_len:
            raise _Invalid(field, f"{field} too long (max {max_len} characters)")
        out[field] = value.strip() if required else value

    def need_int(field, lo, hi):
        if field not in out:
            return
        value = out[field]
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Invalid(field, f"{field} must be an integer")
        if not lo <= value <= hi:
            raise _Invalid(field, f"{field} must be between {lo} and {hi}")

    if name == "set_volume":
        need_int("volume", 0, 100)
    if name in ("play_file", "queue_add"):
        need_str("path", required=True)
        p = Path(out["path"]).expanduser()
        if not p.is_file():
            raise _Invalid("path", f"file not found: {p}")
        if p.suffix.lower() not in SUPPORTED:
            raise _Invalid("path", f"unsupported audio file: {p.name} "
                           f"(supported: {', '.join(sorted(SUPPORTED))})")
        out["path"] = str(p)
    if name == "queue_add" and "next_up" in out \
            and not isinstance(out["next_up"], bool):
        raise _Invalid("next_up", "next_up must be a boolean")
    if name in ("search_library", "search_online"):
        need_str("query", required=True, max_len=200)
    if name in ("search_library", "list_library"):
        need_str("music_dir")
        need_int("limit", 1, 500)
        if out.get("music_dir"):
            folder = Path(out["music_dir"]).expanduser()
            if not folder.is_dir():
                raise _Invalid("music_dir", f"music_dir is not a directory: {folder}")
            out["music_dir"] = str(folder)
    if name == "search_online" and out.get("country") is not None:
        need_str("country", required=True, max_len=2)
        country = out["country"].upper()
        if len(country) != 2 or not country.isalpha():
            raise _Invalid("country", "country must be a 2-letter code, e.g. 'IN'")
        out["country"] = country
    if name == "download_track":
        value = out["track_id"]
        if isinstance(value, int) and not isinstance(value, bool):
            value = str(value)
        if not isinstance(value, str) or not value.strip().isdigit():
            raise _Invalid("track_id",
                           "track_id must be a numeric iTunes track id")
        out["track_id"] = value.strip()
    if name == "multimodal":
        for field in ("text", "image_path", "audio_path"):
            need_str(field)
        if not any(str(out.get(f, "")).strip()
                   for f in ("text", "image_path", "audio_path")):
            raise _Invalid("text", "multimodal needs at least one of "
                           "text, image_path, audio_path")
    return out

def _send(args, paths) -> dict:
    return send_command(args, paths, wait_ack=True, ack_timeout=_ACK_TIMEOUT)

def call_tool(name: str, args: dict | None = None) -> dict:
    try:
        args = _validate(name, args)
    except _Invalid as e:
        return {"ok": False, "error": str(e), "field": e.field}
    paths = app_paths()
    if name == "now_playing":
        status = read_status(paths)
        status.setdefault("stale", False)
        status.setdefault("age_sec", None)
        return status
    if name in _SIMPLE:
        return _send([_SIMPLE[name]], paths)
    if name == "set_volume":
        vol = args["volume"]
        # GUI remote_cmd volume expects 0.0-1.0 via cmd.txt --volume path;
        # keep the documented CLI form (0-100) for compatibility.
        result = _send(["--volume", str(vol)], paths)
        result["requested_volume"] = vol
        if result.get("ok"):
            result["volume"] = vol
        return result
    if name == "play_file":
        return _send(["--play-file", args["path"]], paths)
    if name == "queue_add":
        flag = "--queue-next-file" if args.get("next_up") else "--queue-file"
        return _send([flag, args["path"]], paths)
    if name in ("search_library", "list_library"):
        folder = Path(args.get("music_dir") or default_music_dir()).expanduser()
        tracks = scan_library(folder)
        if name == "search_library":
            # Full match set first so count/truncated are honest.
            tracks = search_tracks(tracks, args["query"], limit=10 ** 9)
        total = len(tracks)
        limit = args.get("limit") or 50
        page = tracks[:limit]
        return {"ok": True, "music_dir": str(folder), "count": total,
                "returned": len(page), "truncated": total > len(page),
                "tracks": [t.to_dict() for t in page]}
    if name == "search_online":
        try:
            results = search_itunes(args["query"], args.get("country") or "IN")
            return {"ok": True, "results": list(results),
                    "count": len(results)}
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": f"online search failed: {e}"}
    if name == "download_track":
        tid = args["track_id"]
        result = _send(["--browse-download", tid], paths)
        if result.get("ok"):
            result |= {"track_id": tid,
                       "note": "Accepted by desktop app IPC "
                               f"(ack={result.get('ack')}); download "
                               "completion is async, check library/status."}
        return result
    if name == "visualizer_state":
        status = read_status(paths)
        return {"ok": True, "visualizer": status.get("visualizer", {}),
                "state": status.get("state", "not-running"),
                "stale": status.get("stale", False),
                "age_sec": status.get("age_sec")}
    if name == "multimodal":
        return handle_multimodal(text=args.get("text", ""),
                                 image_path=args.get("image_path", ""),
                                 audio_path=args.get("audio_path", ""),
                                 paths=paths)
    return {"ok": False, "error": f"unknown tool: {name}"}  # unreachable

def handle_request(req: dict) -> dict | None:
    if not isinstance(req, dict):
        return {"jsonrpc": "2.0", "id": None,
                "error": {"code": -32600, "message": "request must be an object"}}
    method, rid = req.get("method", ""), req.get("id")
    params = req.get("params") or {}
    if not isinstance(params, dict):
        return {"jsonrpc": "2.0", "id": rid,
                "error": {"code": -32602, "message": "params must be an object"}}
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2024-11-05"),
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "aurora-music", "version": "21.1.0"}}
    elif method == "tools/list":
        result = {"tools": _tool_defs()}
    elif method == "tools/call":
        try:
            payload = call_tool(params.get("name", ""), params.get("arguments"))
            is_error = payload.get("ok") is False
        except Exception as e:
            payload, is_error = {"ok": False, "error": str(e)}, True
        result = {"content": [{"type": "text",
                               "text": json.dumps(payload, ensure_ascii=False)}],
                  "isError": is_error}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": rid,
                "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}

def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            response = handle_request(json.loads(line))
        except Exception as e:
            response = {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": str(e)}}
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()

if __name__ == "__main__":
    main()
