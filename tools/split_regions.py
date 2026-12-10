#!/usr/bin/env python3
"""Moves PokeMMO's map pictures out of the APK into one downloadable guide per region: python3 tools/split_regions.py

Run it after tools/import_mmoatlas.py (Atlas pictures, assets/atlas/<n>.webp) or tools/import_data.py (Map tab
pictures, assets/maps/<region>/), which write them into assets/. The Atlas data (assets/atlas/atlas.json) and the
Map tab's (dex.db) stay built in, so search, Follow and the item finder work before any region is downloaded.

  regions/<id>/pack.json                {"id", "name", "version", "for": "mmo"}: tools/make_pack.py lists it under
                                        "regions" in packs.json, which app versions before 1.2.3 don't read
  regions/<id>/atlas/<hash>.webp        an Atlas picture, named by its content: atlas.json "pics" names each "im"
                                        that way, so a pack and an app whose numbering differs still find theirs
  regions/<id>/maps/<region>/<f>.webp   the Map tab's pictures, turned from PNG into WebP (lossy, quality 95: a tenth
                                        of the size, and at 3x zoom no different from the PNG; lossless saved a third),
                                        same pixel size; dex.db's paths and dex.version follow
  assets/regions.json                   the region guides the app offers: id, name, the Atlas and Map tab regions
                                        each covers, and its size

A pack's version goes up whenever its pictures change, so installed copies are offered the update.
"""
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from make_pack import write_zip

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS, OUT = os.path.join(ROOT, "assets"), os.path.join(ROOT, "regions")
# each Map tab WebP's source PNG (sha1), so a re-import keeps the WebP when its PNG is unchanged: another cwebp version
# would give other bytes and move every guide's version for no visible change. Outside the packs, so never zipped.
SOURCES = os.path.join(OUT, "sources.json")
# id, name, the regions it covers (the Atlas's names; the Map tab's are among them), in the order the app lists them
REGIONS = [("mmo-kanto", "Kanto & Sevii Islands", ["Kanto", "Sevii Islands"]), ("mmo-johto", "Johto", ["Johto"]),
           ("mmo-hoenn", "Hoenn", ["Hoenn"]), ("mmo-sinnoh", "Sinnoh", ["Sinnoh"]), ("mmo-unova", "Unova", ["Unova"])]


def files_of(d):
    """{path inside d: bytes} for every file but pack.json."""
    out = {}
    for root, _, files in os.walk(d):
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, d)
            if rel != "pack.json" and not f.startswith("."):
                out[rel] = open(full, "rb").read()
    return out


def webp(png):
    """A Map tab picture as WebP: lossy, quality 95, its pixel size kept (the map's shapes are in its coordinates)."""
    with tempfile.TemporaryDirectory() as t:
        src, out = os.path.join(t, "in.png"), os.path.join(t, "out.webp")
        open(src, "wb").write(png)
        subprocess.run(["cwebp", "-quiet", "-q", "95", "-m", "6", "-sharp_yuv", "-metadata", "none", src, "-o", out], check=True)
        return open(out, "rb").read()


def main():
    atlas_path = os.path.join(ASSETS, "atlas", "atlas.json")
    atlas = json.load(open(atlas_path))
    webps = [f for f in os.listdir(os.path.join(ASSETS, "atlas")) if f.endswith(".webp")]
    maps_dir = os.path.join(ASSETS, "maps")
    pngs = [k for i in [r[0] for r in REGIONS] for k in files_of(os.path.join(OUT, i)) if k.endswith(".png")]
    if not webps and not os.path.isdir(maps_dir) and not pngs and "--sizes" not in sys.argv:
        print("nothing to move: the pictures are already in regions/ (--sizes rewrites assets/regions.json anyway)")
        return
    ids = [r[0] for r in REGIONS]
    new = {i: {} for i in ids}

    if webps:
        starts = atlas["packs"]  # [first map id, guide id], from tools/import_mmoatlas.py
        assert [p[1] for p in starts] and all(p[1] in ids for p in starts), starts
        owner = {}
        for m in atlas["maps"]:
            pid = max(p for p in starts if p[0] <= m["id"])[1]
            assert owner.setdefault(m["im"], pid) == pid, f"picture {m['im']} is in {owner[m['im']]} and {pid}"
        pics = []
        for im in range(len(webps)):
            data = open(os.path.join(ASSETS, "atlas", f"{im}.webp"), "rb").read()
            pics.append(hashlib.sha1(data).hexdigest()[:12])
            new[owner[im]][f"atlas/{pics[im]}.webp"] = data
        atlas["pics"] = pics
    else:  # only the Map tab's were re-imported: the Atlas's stay as they are
        for i in ids:
            new[i].update({k: v for k, v in files_of(os.path.join(OUT, i)).items() if k.startswith("atlas/")})

    if os.path.isdir(maps_dir):
        for region in sorted(os.listdir(maps_dir)):
            if region.startswith("."):
                continue
            pid = "mmo-" + region
            assert pid in ids, f"assets/maps/{region} has no region guide"
            for f in sorted(os.listdir(os.path.join(maps_dir, region))):
                new[pid][f"maps/{region}/{f}"] = open(os.path.join(maps_dir, region, f), "rb").read()
    else:
        for i in ids:
            new[i].update({k: v for k, v in files_of(os.path.join(OUT, i)).items() if k.startswith("maps/")})
    sources = json.load(open(SOURCES)) if os.path.exists(SOURCES) else {}
    for i in ids:  # the Map tab's PNGs become WebP
        for k in [k for k in new[i] if k.startswith("maps/") and k.endswith(".png")]:
            png, w = new[i].pop(k), k[:-4] + ".webp"
            h, kept = hashlib.sha1(png).hexdigest(), os.path.join(OUT, i, w)
            same = sources.get(f"{i}/{w}") == h and os.path.isfile(kept)
            new[i][w] = open(kept, "rb").read() if same else webp(png)
            sources[f"{i}/{w}"] = h
    json.dump(sources, open(SOURCES, "w"), indent=1, sort_keys=True)
    db_path = os.path.join(ASSETS, "dex.db")
    db = sqlite3.connect(db_path)
    if db.execute("UPDATE map SET image = substr(image, 1, length(image) - 4) || '.webp' WHERE image LIKE 'maps/%.png'").rowcount:
        db.commit()
        db.close()  # as tools/import_data.py versions it, so installed copies take the new paths
        open(os.path.join(ASSETS, "dex.version"), "w").write(hashlib.sha1(open(db_path, "rb").read()).hexdigest()[:12])
    else:
        db.close()
    shipped = {k for i in ids for k in new[i]}
    for (image,) in sqlite3.connect(db_path).execute("SELECT image FROM map"):
        assert image in shipped, f"dex.db names {image}, which no region guide has"

    listed = []
    for pid, name, regions in REGIONS:
        d = os.path.join(OUT, pid)
        meta_path = os.path.join(d, "pack.json")
        version = json.load(open(meta_path))["version"] if os.path.exists(meta_path) else 0
        if files_of(d) != new[pid] or not version:
            version += 1
            shutil.rmtree(d, ignore_errors=True)
            for rel, data in new[pid].items():
                os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
                open(os.path.join(d, rel), "wb").write(data)
            json.dump({"id": pid, "name": "PokeMMO maps: " + name, "platform": "", "version": version, "for": "mmo"},
                      open(meta_path, "w"), indent=1)
        zipped = io.BytesIO()
        write_zip(d, zipped)
        size = len(zipped.getvalue())  # the download's size, as packs.json lists it, so the button and the list agree
        listed.append({"id": pid, "name": name, "regions": regions, "size": size})
        print(f"{pid} {version}: {len(new[pid])} pictures, {size / 1e6:.1f} MB")

    json.dump({"regions": listed}, open(os.path.join(ASSETS, "regions.json"), "w"), indent=1)
    if webps:
        json.dump(atlas, open(atlas_path, "w"), ensure_ascii=False)
        for f in webps:
            os.remove(os.path.join(ASSETS, "atlas", f))
    shutil.rmtree(maps_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
