# -*- coding: utf-8 -*-
"""Build script to package addon/ into a standard UTF-8 .nvda-addon archive."""
import os
import zipfile

ADDON_ID = "kTikTok"
VERSION = "3.3.0"


def build() -> str:
    root = os.path.dirname(os.path.abspath(__file__))
    addon_dir = os.path.join(root, "addon")
    dist_dir = os.path.join(root, "dist")
    os.makedirs(dist_dir, exist_ok=True)
    out_path = os.path.join(dist_dir, f"{ADDON_ID}-{VERSION}.nvda-addon")

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(addon_dir):
            dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
            for fn in sorted(filenames):
                if fn.endswith((".pyc", ".pyo")):
                    continue
                full_path = os.path.join(dirpath, fn)
                rel_path = os.path.relpath(full_path, addon_dir).replace("\\", "/")
                zf.write(full_path, rel_path)
    print(f"Built {out_path} ({os.path.getsize(out_path)} bytes)")
    return out_path


if __name__ == "__main__":
    build()
