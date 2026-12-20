#!/usr/bin/env python3
"""Inject per-ABI APK splits into Briefcase-generated Gradle project.
ABIs from AURORA_ANDROID_ABIS. Python 3.12+: arm64-v8a, x86_64 only.
armeabi-v7a needs Python 3.11 (Chaquopy)."""
import os, pathlib, sys
ABIS=os.environ.get("AURORA_ANDROID_ABIS","arm64-v8a,x86_64").split(",")
target=None
for c in pathlib.Path("build").rglob("build.gradle"):
    txt=c.read_text(errors="ignore")
    if "com.android.application" in txt or "android {" in txt:
        target=c; break
if target is None:
    print("ERROR: no Android build.gradle under build/"); sys.exit(1)
txt=target.read_text()
if "splits" in txt and "abi" in txt:
    print(f"ABI splits already present in {target}"); sys.exit(0)
include=", ".join(f"'{a}'" for a in ABIS)
block=f"\n    splits {{\n        abi {{\n            enable true\n            reset()\n            include {include}\n            universalApk true\n        }}\n    }}\n"
idx=txt.find("android {")
if idx==-1:
    print(f"ERROR: no android block in {target}"); sys.exit(1)
at=idx+len("android {")
target.write_text(txt[:at]+block+txt[at:])
print(f"Injected ABI splits {ABIS} into {target}")
