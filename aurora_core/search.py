"""Online catalogue search (iTunes Search API, no key) via stdlib only.

Queries are normalized (whitespace collapsed, case-folded for the cache
key) before hitting the LRU cache, so " Tum  Hi " and "tum hi" share one
entry instead of two network calls. Invalid input raises ValueError
instead of being silently truncated into a different search.
"""
from __future__ import annotations
import json, urllib.parse, urllib.request
from functools import lru_cache

# Re-exported so callers have one search entry point for local + online.
from .library import SearchIndex, search_tracks  # noqa: F401

def _normalize(query, country, limit):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    query = " ".join(query.split())
    if len(query) > 200:
        raise ValueError("query too long (max 200 characters)")
    country = str(country or "IN").strip().upper()
    if len(country) != 2 or not country.isalpha():
        raise ValueError("country must be a 2-letter code, e.g. 'IN'")
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("limit must be an integer")
    return query, country, max(1, min(limit, 50))

@lru_cache(maxsize=128)
def _search_itunes_cached(query: str, country: str, limit: int,
                          timeout: float) -> tuple:
    params = urllib.parse.urlencode({
        "term": query, "media": "music", "entity": "song",
        "limit": limit, "country": country})
    req = urllib.request.Request(
        f"https://itunes.apple.com/search?{params}",
        headers={"User-Agent": "AuroraMusic/21.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    out, seen = [], set()
    for r in data.get("results", []):
        if not r.get("trackName"):
            continue
        track_id = str(r.get("trackId", ""))
        if track_id and track_id in seen:
            continue
        seen.add(track_id)
        out.append({
            "track_id": track_id,
            "title": r["trackName"], "artist": r.get("artistName", ""),
            "album": r.get("collectionName", ""),
            "duration_ms": int(r.get("trackTimeMillis") or 0),
            "artwork_url": (r.get("artworkUrl100") or "").replace("100x100bb", "600x600bb"),
            "preview_url": r.get("previewUrl", "")})
    return tuple(out)

def search_itunes(query: str, country: str = "IN", limit: int = 20,
                  *, timeout: float = 15) -> tuple:
    query, country, limit = _normalize(query, country, limit)
    # Case-fold only the cache key; iTunes matching is case-insensitive.
    return _search_itunes_cached(query.casefold(), country, limit,
                                 float(timeout))

# Preserve the old lru_cache surface for any caller using it.
search_itunes.cache_clear = _search_itunes_cached.cache_clear
search_itunes.cache_info = _search_itunes_cached.cache_info
