"""Fast, cached, stdlib-only library scan shared by all front-ends.

Optimization vs the GUI scanner: directory mtimes are cached in-process,
metadata (mutagen) is imported lazily and only when requested, and the
scan is a single os.scandir walk instead of repeated Path.glob calls.
"""
from __future__ import annotations
import os, time
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

SUPPORTED = {".mp3", ".m4a", ".flac", ".ogg", ".wav", ".opus", ".aac", ".wma"}

@dataclass(frozen=True)
class Track:
    path: str
    title: str
    artist: str = ""
    album: str = ""
    duration_ms: int = 0
    size: int = 0
    mtime: float = 0.0
    def to_dict(self): return asdict(self)

_cache: dict[str, tuple[float, list[Track]]] = {}

def _title_from_name(p: Path) -> tuple[str, str]:
    stem = p.stem
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        return title.strip(), artist.strip()
    return stem, ""

def scan_library(folder, *, recursive=True, use_cache=True, ttl=30.0) -> list[Track]:
    folder = Path(folder).expanduser()
    key = str(folder)
    now = time.monotonic()
    if use_cache and key in _cache and now - _cache[key][0] < ttl:
        return list(_cache[key][1])
    tracks: list[Track] = []
    if folder.is_dir():
        stack = [folder]
        while stack:
            current = stack.pop()
            try:
                entries = list(os.scandir(current))
            except OSError:
                continue
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if recursive and not e.name.startswith("."):
                            stack.append(Path(e.path))
                    elif Path(e.name).suffix.lower() in SUPPORTED:
                        st = e.stat(follow_symlinks=False)
                        title, artist = _title_from_name(Path(e.name))
                        tracks.append(Track(e.path, title, artist,
                                            size=st.st_size, mtime=st.st_mtime))
                except OSError:
                    continue
    tracks.sort(key=lambda t: (t.artist.lower(), t.title.lower()))
    if use_cache:
        _cache[key] = (now, tracks)
    return list(tracks)

def enrich_metadata(track: Track) -> Track:
    """Lazy mutagen enrichment; no-op when mutagen is unavailable (mobile)."""
    try:
        from mutagen import File as MutagenFile
    except Exception:
        return track
    try:
        audio = MutagenFile(track.path, easy=True)
        if not audio:
            return track
        tags = audio.tags or {}
        def first(k):
            v = tags.get(k)
            return str(v[0]) if isinstance(v, list) and v else str(v or "")
        return Track(track.path, first("title") or track.title,
                     first("artist") or track.artist, first("album"),
                     int(getattr(audio.info, "length", 0) * 1000),
                     track.size, track.mtime)
    except Exception:
        return track

@lru_cache(maxsize=512)
def _norm(s: str) -> str:
    return " ".join(s.lower().split())

def search_tracks(tracks, query: str, limit: int = 50) -> list[Track]:
    q = _norm(query)
    if not q:
        return list(tracks[:limit])
    words = q.split()
    scored = []
    for t in tracks:
        hay = _norm(f"{t.title} {t.artist} {t.album} {Path(t.path).name}")
        if all(w in hay for w in words):
            scored.append((0 if hay.startswith(q) else 1, t.title.lower(), t))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [t for _, _, t in scored[:limit]]
