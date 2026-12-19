"""Online catalogue search (iTunes Search API, no key) via stdlib only."""
from __future__ import annotations
import json, urllib.parse, urllib.request
from functools import lru_cache

@lru_cache(maxsize=128)
def search_itunes(query: str, country: str = "IN", limit: int = 20) -> tuple:
    params = urllib.parse.urlencode({
        "term": query, "media": "music", "entity": "song",
        "limit": max(1, min(limit, 50)), "country": country.upper()[:2]})
    req = urllib.request.Request(
        f"https://itunes.apple.com/search?{params}",
        headers={"User-Agent": "AuroraMusic/21.1"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    out = []
    for r in data.get("results", []):
        if r.get("trackName"):
            out.append({
                "track_id": str(r.get("trackId", "")),
                "title": r["trackName"], "artist": r.get("artistName", ""),
                "album": r.get("collectionName", ""),
                "duration_ms": int(r.get("trackTimeMillis") or 0),
                "artwork_url": (r.get("artworkUrl100") or "").replace("100x100bb", "600x600bb"),
                "preview_url": r.get("previewUrl", "")})
    return tuple(out)
