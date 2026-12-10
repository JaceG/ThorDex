#!/usr/bin/env python3
"""Zips one guide pack and lists it in packs.json, ready to upload: tools/make_pack.py <pack-dir> <out-dir>

<pack-dir> holds pack.json ({"id", "name", "platform", "version"}), dex.db and the images (sprites/, maps/). A
PokeMMO region's pictures (regions/<id>, from tools/split_regions.py) have "for": "mmo" and no dex.db; they are
listed under "regions", which app versions before 1.2.3 don't read. A guide in tools/paused_guides.json ({id: why}) gets
"paused": why on its entry: 1.2.3 and later grey it out unless installed (installed copies still update); older
versions don't read the key, so for them it's an ordinary guide. Taking its id out of that file and publishing unpauses it.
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
    """The pack's zip, to a path or a file object (tools/split_regions.py sizes a region's this way). It depends only on
    the files' names and contents: names in order, one fixed date and mode, so rebuilding unchanged files (a merge or a
    checkout rewrites them) gives the same bytes and the same sha256."""
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(pack_dir):
            dirs.sort()
            for f in sorted(files):
                if f.startswith("."):
                    continue
                full = os.path.join(root, f)
                info = zipfile.ZipInfo(os.path.relpath(full, pack_dir).replace(os.sep, "/"), date_time=(1980, 1, 1, 0, 0, 0))
                info.external_attr = 0o644 << 16  # rw-r--r--, whatever the file's own mode
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(full, "rb") as fh:
                    z.writestr(info, fh.read())


def main(pack_dir, out_dir):
    meta = json.load(open(os.path.join(pack_dir, "pack.json")))
    pid, version = meta["id"], int(meta["version"])
    assert re.fullmatch(r"[a-z0-9-]+", pid) and pid != "mmo", f"bad pack id {pid!r}"
    key = "regions" if meta.get("for") else "packs"
    if key == "packs":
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
    paused = json.load(open(PAUSED))
    if key == "packs" and pid in paused:
        entry["paused"] = paused[pid]
    manifest[key] = sorted([p for p in manifest.get(key, []) if p["id"] != pid] + [entry], key=lambda p: p["name"].lower())
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=1)
    print(f"{zip_path}: {len(data) / 1e6:.1f} MB, listed in {manifest_path}" + (" (paused)" if "paused" in entry else ""))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
