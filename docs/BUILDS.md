# Aurora Music 21.1.0 builds

Verified locally 2026-12-20. Tests: 84/84 pass.

| Platform | Artifact | Size |
|---|---|---:|
| Android | aurora-music-21.1.0-debug.apk (valid APK, AndroidManifest + classes.dex) | 42 MB |
| Linux Debian/Ubuntu | aurora-music_21.1.0_all.deb | 172 KB |
| Linux Fedora/RHEL | aurora-music-21.1.0-1.noarch.rpm | 186 KB |
| Linux Arch | aurora-music-21.1.0-1-any.pkg.tar.zst | 181 KB |
| Linux any distro | com.aurora.Music-21.1.0.flatpak | 208 MB |
| Linux x86_64 | aurora-music-21.1.0-linux-x86_64.tar.gz | 191 MB |
| Linux AppDir | aurora-music-21.1.0-x86_64.AppDir.tar.zst | 174 MB |
| Windows | aurora-mcp.exe (MCP only, not full app) | 418 KB |
| Apple | aurora-music-21.1.0-apple-source.tar.gz (source only) | 580 KB |

SHA-256:
- APK `482c3279cd2cca855a10f6dd1d2c1b1debe6ed8257288fe1c8fd6b925ead0034`
- deb `f44ce0792584502c899bb4735f065bdb3c5328ab8a0adde76c2035cee3bbb347`
- rpm `b011c4ba5f98355183e0cc00031a314e99b1d252b89562de0fdd80a0cbb5b382`
- Arch `0e90646b33f23d0decda1249fdd543e0f34d8740d18408a5b5680fad7c522abb`
- Flatpak `c6a45a0a3a6dda270eb10599899a5f0cdd8c4a6daa0c18ca65c46f1f73e54501`
- Linux tar.gz `942a894b27c2d18d1b6c982cf58c39bf4e96df1e535878c3f04ec9dc1e0b6552`
- Windows MCP exe `1e0dabfef2061e89e270980867765ef481f5ac1dc6d4e3fd4603d585836df2e9`
- Apple source `897442d414fed79a26520b3fc97d0c67b9938ba8aaca64570c320a802aad5448`

Blockers: full Windows app exe, macOS/iOS binary and code-signing need Windows/macOS builders and developer accounts. GitHub workflow files need workflow permission to push.

## Architectures

| Platform | Builds |
|---|---|
| Android | arm64-v8a, x86_64, universal APK (Python 3.12); armeabi-v7a APK (Python 3.11, Chaquopy limit) |
| Windows | x64, ARM64. 32-bit x86 is not supported by Qt 6 / PySide6. |
| macOS | Apple Silicon arm64, Intel x86_64 (macOS 13 or newer) |
| Linux | x86_64, arm64 (glibc 2.39 or newer for arm64), plus deb, RPM, Arch, Flatpak and AppImage packages |
