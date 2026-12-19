#!/usr/bin/env python3
"""Aurora MCP server (stdio, JSON-RPC 2.0, zero extra dependencies).

Implements the MCP initialize / tools/list / tools/call surface so any
MCP client (Claude, Cursor, Codex, Hermes...) can control Aurora.
Playback goes through the existing desktop IPC (cmd.txt/status.json),
so the GUI, CLI and MCP never fight over the player.

Run:  python3 mcp/aurora_mcp.py
"""
from __future__ import annotations
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aurora_core.agent import handle_multimodal
from aurora_core.ipc import read_status, send_command
from aurora_core.library import scan_library, search_tracks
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
     {"query": {"type": "string"}, "music_dir": {"type": "string"}}),
    ("list_library", "List local library tracks",
     {"music_dir": {"type": "string"}, "limit": {"type": "integer"}}),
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

def _tool_defs():
    return [{"name": n, "description": d,
             "inputSchema": {"type": "object", "properties": props,
                             "required": _REQUIRED.get(n, [])}}
            for n, d, props in TOOLS]

def call_tool(name: str, args: dict | None = None) -> dict:
    args = args or {}
    paths = app_paths()
    simple = {"play": "--play", "pause": "--pause", "toggle": "--toggle",
              "next_track": "--next", "previous_track": "--prev",
              "stop": "--stop", "queue_clear": "--queue-clear"}
    if name == "now_playing":
        return read_status(paths)
    if name in simple:
        return send_command([simple[name]], paths)
    if name == "set_volume":
        vol = max(0, min(100, int(args["volume"])))
        # GUI remote_cmd volume expects 0.0-1.0 via cmd.txt --volume path;
        # keep the documented CLI form for compatibility.
        return send_command(["--volume", str(vol)], paths) | {"volume": vol}
    if name == "play_file":
        p = Path(args["path"]).expanduser()
        if not p.exists():
            return {"ok": False, "error": f"file not found: {p}"}
        return send_command(["--play-file", str(p)], paths)
    if name == "queue_add":
        flag = "--queue-next-file" if args.get("next_up") else "--queue-file"
        return send_command([flag, str(Path(args["path"]).expanduser())], paths)
    if name in ("search_library", "list_library"):
        folder = Path(args.get("music_dir") or default_music_dir()).expanduser()
        tracks = scan_library(folder)
        if name == "search_library":
            tracks = search_tracks(tracks, args["query"])
        limit = int(args.get("limit") or 50)
        return {"ok": True, "music_dir": str(folder), "count": len(tracks),
                "tracks": [t.to_dict() for t in tracks[:limit]]}
    if name == "search_online":
        try:
            results = search_itunes(args["query"], args.get("country") or "IN")
            return {"ok": True, "results": list(results)}
        except Exception as e:
            return {"ok": False, "error": f"online search failed: {e}"}
    if name == "download_track":
        tid = str(args.get("track_id", "")).strip()
        if not tid.isdigit():
            return {"ok": False, "error": "track_id must be a numeric iTunes track id"}
        result = send_command(["--browse-download", tid], paths)
        if result.get("ok"):
            result |= {"queued": True, "track_id": tid,
                       "note": "Queued in desktop app; completion is async, check library/status."}
        return result
    if name == "visualizer_state":
        status = read_status(paths)
        return {"ok": True, "visualizer": status.get("visualizer", {}),
                "state": status.get("state", "not-running")}
    if name == "multimodal":
        return handle_multimodal(text=args.get("text", ""),
                                 image_path=args.get("image_path", ""),
                                 audio_path=args.get("audio_path", ""),
                                 paths=paths)
    return {"ok": False, "error": f"unknown tool: {name}"}

def handle_request(req: dict) -> dict | None:
    method, rid = req.get("method", ""), req.get("id")
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        result = {"protocolVersion": req.get("params", {}).get(
                      "protocolVersion", "2024-11-05"),
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "aurora-music", "version": "21.1.0"}}
    elif method == "tools/list":
        result = {"tools": _tool_defs()}
    elif method == "tools/call":
        params = req.get("params", {})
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
