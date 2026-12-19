"""Fast, cached, stdlib-only library scan shared by all front-ends.

Incremental scan cache: within ``ttl`` the cached list is returned as-is.
After the TTL the folder is re-walked, but a file whose (mtime_ns, size)
still matches the cache reuses its existing :class:`Track` object instead
of re-deriving title/artist; only added/changed files are rebuilt and
deleted files drop out. ``last_scan_stats()`` reports the reuse counts so
callers/tests can verify the incremental path actually engaged.

Search uses a precomputed inverted index (:class:`SearchIndex`): normalized
haystacks and token postings are built once per track set, so repeated
queries never re-normalize every track.
"""
from __future__ import annotations
import os, threading, time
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

# key -> {"at": monotonic, "tracks": [Track],
#         "files": {path: (mtime_ns, size, Track)}}
_cache: dict[tuple[str, bool], dict] = {}
_cache_lock = threading.Lock()
_last_stats: dict = {"reused": 0, "added": 0, "changed": 0, "removed": 0,
                     "total": 0, "folder": "", "from_cache": False}

def _title_from_name(p: Path) -> tuple[str, str]:
    stem = p.stem
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        return title.strip(), artist.strip()
    return stem, ""

def scan_library(folder, *, recursive=True, use_cache=True, ttl=30.0) -> list[Track]:
    folder = Path(folder).expanduser()
    key = (str(folder), bool(recursive))
    now = time.monotonic()
    with _cache_lock:
        entry = _cache.get(key) if use_cache else None
        if entry is not None and now - entry["at"] < ttl:
            _last_stats.update(reused=len(entry["tracks"]), added=0, changed=0,
                               removed=0, total=len(entry["tracks"]),
                               folder=str(folder), from_cache=True)
            return list(entry["tracks"])
        old_files = entry["files"] if entry is not None else {}
    tracks: list[Track] = []
    files: dict[str, tuple[int, int, Track]] = {}
    reused = added = changed = 0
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
                        prev = old_files.get(e.path)
                        if prev is not None and prev[0] == st.st_mtime_ns \
                                and prev[1] == st.st_size:
                            track = prev[2]          # unchanged: reuse as-is
                            reused += 1
                        else:
                            title, artist = _title_from_name(Path(e.name))
                            track = Track(e.path, title, artist,
                                          size=st.st_size, mtime=st.st_mtime)
                            if prev is None:
                                added += 1
                            else:
                                changed += 1
                        files[e.path] = (st.st_mtime_ns, st.st_size, track)
                        tracks.append(track)
                except OSError:
                    continue
    removed = len(set(old_files) - set(files)) if old_files else 0
    if reused and not (added or changed or removed) and entry is not None:
        tracks = list(entry["tracks"])   # unchanged: keep sorted order
    else:
        tracks.sort(key=lambda t: (t.artist.lower(), t.title.lower()))
    with _cache_lock:
        _last_stats.update(reused=reused, added=added, changed=changed,
                           removed=removed, total=len(tracks),
                           folder=str(folder), from_cache=False)
        if use_cache:
            _cache[key] = {"at": now, "tracks": tracks, "files": files}
    return list(tracks)

def last_scan_stats() -> dict:
    """Reuse/add/change/remove counts from the most recent scan."""
    with _cache_lock:
        return dict(_last_stats)

def invalidate_library_cache(folder=None) -> None:
    """Drop cached scan(s); the next scan re-walks from scratch."""
    with _cache_lock:
        if folder is None:
            _cache.clear()
        else:
            prefix = str(Path(folder).expanduser())
            for key in [k for k in _cache if k[0] == prefix]:
                del _cache[key]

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

class SearchIndex:
    """Precomputed search index over a fixed track list.

    Builds each track's normalized haystack once and an inverted
    token -> track-positions map. A query word matches a track iff it is a
    substring of the haystack; since query words contain no whitespace,
    that is exactly "some haystack token contains the word", so candidate
    generation via token postings is exact, not approximate. Ranking is
    unchanged from the original linear scan: haystack-prefix matches first,
    then title, then original order.
    """
    __slots__ = ("tracks", "_hay", "_title", "_postings")

    def __init__(self, tracks):
        self.tracks = list(tracks)
        self._hay: list[str] = []
        self._title: list[str] = []
        postings: dict[str, list[int]] = {}
        for i, t in enumerate(self.tracks):
            hay = _norm(f"{t.title} {t.artist} {t.album} {Path(t.path).name}")
            self._hay.append(hay)
            self._title.append(t.title.lower())
            for token in set(hay.split()):
                postings.setdefault(token, []).append(i)
        self._postings = postings

    def __len__(self):
        return len(self.tracks)

    def search(self, query: str, limit: int = 50) -> list[Track]:
        limit = max(0, int(limit))
        q = _norm(str(query or ""))
        if not q or limit == 0:
            return list(self.tracks[:limit])
        candidates: set[int] | None = None
        for word in q.split():
            hits: set[int] = set()
            for token, positions in self._postings.items():
                if word in token:
                    hits.update(positions)
            candidates = hits if candidates is None else candidates & hits
            if not candidates:
                return []
        ranked = sorted(
            candidates,
            key=lambda i: (0 if self._hay[i].startswith(q) else 1,
                           self._title[i], i))
        return [self.tracks[i] for i in ranked[:limit]]

# Small cache of indexes keyed by track-object identity. Tracks are frozen
# and the incremental scan reuses unchanged Track objects, so identity is a
# sound fingerprint: any added/changed track is a new object and misses.
_index_cache: dict[tuple, SearchIndex] = {}
_INDEX_CACHE_MAX = 4

def _index_for(tracks) -> SearchIndex:
    key = tuple(id(t) for t in tracks)
    with _cache_lock:
        index = _index_cache.get(key)
        if index is None:
            index = SearchIndex(tracks)
            if len(_index_cache) >= _INDEX_CACHE_MAX:
                _index_cache.clear()
            _index_cache[key] = index
        return index

def search_tracks(tracks, query: str, limit: int = 50) -> list[Track]:
    tracks = list(tracks)
    if not tracks:
        return []
    return _index_for(tracks).search(query, limit)
