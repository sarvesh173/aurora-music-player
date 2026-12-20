# Rust migration decision (local, 2026-12-20)
Keep Python/PySide6 shipping. No big-bang rewrite.
Rust surgically: (1) audio sidecar daemon (cpal+symphonia) for audible EQ/crossfade/gapless,
(2) library index (walkdir+rusqlite FTS5 trigram), (3) MCP server (rmcp 3.x, stdio, 17 tools parity).
yt-dlp stays a sidecar subprocess in every option (latest 2026.12.12, needs Deno>=2.3 for full YouTube).
Mobile: native Kotlin/Compose/Media3 Android, Swift/AVFoundation iOS; background audio is platform work.
Prototype: rust/ workspace. Not compile-verified on this VM (no cargo); CI must add cargo test matrix.
