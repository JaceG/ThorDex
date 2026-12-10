#!/usr/bin/env python3
"""Zips one guide pack and lists it in packs.json, ready to upload: tools/make_pack.py <pack-dir> <out-dir>

<pack-dir> holds pack.json ({"id", "name", "platform", "version"}), dex.db and the images (sprites/, maps/). A
PokeMMO region's pictures (regions/<id>, from tools/split_regions.py) have "for": "mmo" and no dex.db; they are
listed under "regions", which app versions before 1.2.3 don't read. A guide in tools/paused_guides.json ({id: why}) is
listed under "paused" with its "why": 1.2.3 and later grey it out but still update installed copies, and older versions
don't offer it at all. Taking its id out of that file (and publishing) lists it under "packs" again.
Writes <out-dir>/<id>-<version>.zip and adds or replaces that pack's entry in <out-dir>/packs.json, with a url
relative to packs.json, so the zips and packs.json are uploaded together. Safe to run again after a data update:
bump "version" in pack.json so installed copies are offered the update.
"""
import hashlib
import json
import os
import re
import sqlite3
import sys
import zipfile

PAUSED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paused_guides.json")


def write_zip(pack_dir, out):
    """The pack's zip, to a path or a file object (tools/split_regions.py sizes a region's this way)."""
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(pack_dir):
            dirs.sort()
            for f in sorted(files):
                if f.startswith("."):
                    continue
                full = os.path.join(root, f)
                z.write(full, os.path.relpath(full, pack_dir))


def main(pack_dir, out_dir):
    meta = json.load(open(os.path.join(pack_dir, "pack.json")))
    pid, version = meta["id"], int(meta["version"])
    assert re.fullmatch(r"[a-z0-9-]+", pid) and pid != "mmo", f"bad pack id {pid!r}"
    paused = json.load(open(PAUSED))
    key = "regions" if meta.get("for") else "paused" if pid in paused else "packs"
    if key != "regions":
        db = os.path.join(pack_dir, "dex.db")
        tables = {r[0] for r in sqlite3.connect(db).execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = {"pokemon", "location", "map", "area", "marker", "switch"} - tables  # what the app reads, even when empty
        assert not missing, f"dex.db lacks tables {sorted(missing)}"

    os.makedirs(out_dir, exist_ok=True)
    name = f"{pid}-{version}.zip"
    zip_path = os.path.join(out_dir, name)
    write_zip(pack_dir, zip_path)
    data = open(zip_path, "rb").read()

    manifest_path = os.path.join(out_dir, "packs.json")
    manifest = json.load(open(manifest_path)) if os.path.exists(manifest_path) else {"packs": []}
    entry = {"id": pid, "name": meta["name"], "platform": meta.get("platform", ""), "version": version,
             "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "url": name}
    if key == "paused":
        entry["why"] = paused[pid]
    for k in ("packs", "paused", "regions"):  # off whichever list it was on before (paused, or back)
        if k in manifest:
            manifest[k] = [p for p in manifest[k] if p["id"] != pid]
    manifest[key] = sorted(manifest.get(key, []) + [entry], key=lambda p: p["name"].lower())
    manifest = {k: v for k, v in manifest.items() if v or k == "packs"}  # no empty "paused" list
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=1)
    print(f"{zip_path}: {len(data) / 1e6:.1f} MB, listed in {manifest_path}" + (" (paused)" if key == "paused" else ""))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
