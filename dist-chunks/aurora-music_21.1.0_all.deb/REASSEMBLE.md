# Reassemble chunked Aurora build
# Chunks uploaded step-by-step via GitHub Contents API (api.github.com),
# so no single large upload / uploads.github.com needed.
# CI artifacts (Windows/macOS/Linux/deb) already live on GitHub Actions
# run 50608421379 - prefer downloading those over re-uploading large files.
cat part-* > aurora-music_21.1.0_all.deb
sha256sum aurora-music_21.1.0_all.deb
# expected: f44ce0792584502c899bb4735f065bdb3c5328ab8a0adde76c2035cee3bbb347
