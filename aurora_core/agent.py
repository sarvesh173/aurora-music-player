"""Multi-modality agent interface.

Accepts any combination of:
  text        - command / query / voice transcript (already transcribed)
  image_path  - album art / screenshot; filename + embedded metadata are
                used as a search hint (no cloud vision call, works offline)
  audio_path  - a local audio file to identify by tags / filename / queue

Returns structured JSON-able dicts. Playback commands are forwarded to
the desktop GUI over the existing IPC when it is running.
"""
from __future__ import annotations
import re
from pathlib import Path
from .ipc import read_status, send_command
from .library import SUPPORTED, enrich_metadata, scan_library, search_tracks, Track
from .paths import app_paths, default_music_dir

_INTENTS = [
    (r"\b(pause|rok|band karo)\b", "pause"),
    (r"\b(next|agla|skip)\b", "next"),
    (r"\b(prev|previous|pichla)\b", "prev"),
    (r"\b(stop)\b", "stop"),
    (r"\b(play|chalao|bajao|resume)\b", "play"),
    (r"\b(status|kya baj|now playing)\b", "status"),
]

def _hint_from_image(image_path: str) -> str:
    p = Path(image_path)
    return re.sub(r"[_-]+", " ", p.stem).strip()

def handle_multimodal(*, text: str = "", image_path: str = "",
                      audio_path: str = "", music_dir=None, paths=None) -> dict:
    paths = paths or app_paths()
    modalities = [m for m, v in (("text", text), ("image", image_path),
                                 ("audio", audio_path)) if v]
    if audio_path:
        p = Path(audio_path).expanduser()
        if p.suffix.lower() not in SUPPORTED or not p.exists():
            return {"ok": False, "modalities": modalities,
                    "error": f"audio file not found or unsupported: {audio_path}"}
        track = enrich_metadata(Track(str(p), p.stem))
        result = send_command(["--play-file", str(p)], paths)
        return {"ok": result["ok"], "modalities": modalities,
                "intent": "play_file", "track": track.to_dict(), "ipc": result}
    query = text.strip()
    if image_path:
        hint = _hint_from_image(image_path)
        query = f"{query} {hint}".strip()
    lowered = query.lower()
    for pattern, intent in _INTENTS:
        if re.search(pattern, lowered) and len(lowered.split()) <= 6:
            if intent == "status":
                return {"ok": True, "modalities": modalities, "intent": intent,
                        "status": read_status(paths)}
            cmd = {"play": "--play", "pause": "--pause", "next": "--next",
                   "prev": "--prev", "stop": "--stop"}[intent]
            result = send_command([cmd], paths)
            return {"ok": result["ok"], "modalities": modalities,
                    "intent": intent, "ipc": result}
    # Otherwise treat it as a library search (text and/or image hint).
    folder = Path(music_dir).expanduser() if music_dir else default_music_dir()
    matches = search_tracks(scan_library(folder), query)
    return {"ok": True, "modalities": modalities, "intent": "search",
            "query": query, "music_dir": str(folder),
            "results": [t.to_dict() for t in matches],
            "next_step": "Call play_file with a result path to play it."}
