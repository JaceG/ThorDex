#!/usr/bin/env python3
"""Compares rebuilt guide packs with the live ones and with other copies, so every difference can be explained.

  python3 -I tools/compare_packs.py NEW [--against DIR ...] [--cache DIR] [slug ...]

NEW and each DIR hold unpacked packs (<slug>/pack.json, dex.db, atlas/...), as data-src/packs does. For each slug in
NEW (or those named):
- live (https://dl.getthordex.com/packs/packs.json, zips cached in --cache): no Pokémon or item id may name another
  Pokémon or item (ticks and the like are kept by id), and the version moves exactly when the content does;
- each DIR: what differs, part by part: pack.json fields, dex.db tables (rows added, removed, changed), the Atlas (maps,
  pins by kind, wild tables, overview placement and regions), pictures and sprites.
Exits 1 if any id changed or a version doesn't match its content; differences from the DIRs are for reading.

--set-versions first writes each NEW pack's version by one rule: the live version if its content is the same as
live, else one above the highest of live and every DIR's version for it (builds made elsewhere for testing).
"""
import argparse, hashlib, io, json, os, re, sqlite3, sys, tempfile, urllib.request, zipfile

FEED = "https://dl.getthordex.com/packs/"


def files(root):
    """{relative path: bytes} of a pack folder or zip."""
    if root.endswith(".zip"):
        z = zipfile.ZipFile(root)
        return {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    out = {}
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root)] = open(p, "rb").read()
    return out


def tables(blob):
    """{table: {row as text}} of a dex.db's bytes (sqlite files differ byte-wise when their rows don't)."""
    with tempfile.NamedTemporaryFile(suffix=".db") as t:
        t.write(blob)
        t.flush()
        db = sqlite3.connect(t.name)
        names = [n for (n,) in db.execute("select name from sqlite_master where type='table'")]
        return {n: {json.dumps(r, ensure_ascii=False) for r in db.execute(f'select * from "{n}"')} for n in names}


def ids(tbl, name):
    return {json.loads(r)[0]: json.loads(r)[1] for r in tbl.get(name, ())}


def content(fs):
    """The pack as compared: pack.json without its version, dex.db's rows, every other file's hash."""
    meta = json.loads(fs["pack.json"])
    meta.pop("version", None)
    out = {"pack.json": json.dumps(meta, sort_keys=True)}
    for n, b in fs.items():
        if n.endswith("dex.db"):
            out[n] = {t: hashlib.sha1("\n".join(sorted(rs)).encode()).hexdigest() for t, rs in tables(b).items()}
        elif n != "pack.json":
            out[n] = hashlib.sha1(b).hexdigest()
    return out


def atlas_summary(fs):
    a = json.loads(fs["atlas/atlas.json"]) if "atlas/atlas.json" in fs else None
    if not a:
        return None
    pins = {}
    for m in a["maps"]:
        for p in m["pins"]:
            pins[p["k"]] = pins.get(p["k"], 0) + 1
    return {"maps": len(a["maps"]), "pins": pins, "wild rows": sum(len(t[1]) for m in a["maps"] for t in m.get("wild") or []),
            "on overviews": {(m["name"], m.get("roomLabel"), m.get("region")) for m in a["maps"] if m.get("world")},
            "regions": a.get("regions")}


def explain(slug, new, old, label):
    """Lines saying how old differs from new."""
    out = []
    mn, mo = json.loads(new["pack.json"]), json.loads(old["pack.json"])
    for k in sorted((set(mn) | set(mo)) - {"version"}):
        if mn.get(k) != mo.get(k):
            show = lambda v: (json.dumps(v, ensure_ascii=False)[:60] + "…") if len(json.dumps(v, ensure_ascii=False)) > 60 else json.dumps(v, ensure_ascii=False)
            out.append(f"pack.json {k}: {show(mo.get(k))} -> {show(mn.get(k))}")
    for n in sorted(set(new) | set(old)):
        if not n.endswith("dex.db") or new.get(n) == old.get(n):
            continue
        if n not in new or n not in old:
            out.append(f"{n}: only in {'new' if n in new else label}")
            continue
        tn, to = tables(new[n]), tables(old[n])
        for t in sorted(set(tn) | set(to)):
            a, b = tn.get(t, set()), to.get(t, set())
            if a != b:
                ka = {json.loads(r)[0] for r in a}
                kb = {json.loads(r)[0] for r in b}
                out.append(f"{n} {t}: {len(ka - kb)} rows added, {len(kb - ka)} removed, {len(a - b) - len(ka - kb)} changed")
    an, ao = atlas_summary(new), atlas_summary(old)
    if an != ao and an and ao:
        for k in ("maps", "pins", "wild rows", "regions"):
            if an[k] != ao[k]:
                out.append(f"atlas {k}: {ao[k]} -> {an[k]}")
        moved = an["on overviews"] ^ ao["on overviews"]
        if moved:  # a map that left or joined an overview, or changed region (Silver Mirror's Route 28, 2026-12-09)
            out.append(f"atlas overview: {len(moved)} changes, e.g. {sorted(moved, key=str)[:4]}")
    if "atlas/atlas.json" in new and "atlas/atlas.json" in old and new["atlas/atlas.json"] != old["atlas/atlas.json"]:
        mn_, mo_ = json.loads(new["atlas/atlas.json"])["maps"], json.loads(old["atlas/atlas.json"])["maps"]
        wild = sum(1 for x, y in zip(mn_, mo_) if x.get("wild") != y.get("wild"))
        if wild:
            out.append(f"atlas: {wild} maps' wild tables differ")
        if an == ao and not wild:  # the same totals, other changes (pins moved, names)
            out.append(f"atlas.json: {sum(1 for x, y in zip(mn_, mo_) if x != y)} maps differ")
    for kind, pre in (("pictures", "atlas/"), ("sprites", "sprites/"), ("item icons", "items/")):
        diff = [n for n in set(new) | set(old) if n.startswith(pre) and n != "atlas/atlas.json" and new.get(n) != old.get(n)]
        if diff:
            out.append(f"{kind}: {len(diff)} differ")
    rest = [n for n in set(new) | set(old) if not n.startswith(("atlas/", "sprites/", "items/")) and not n.endswith("dex.db")
            and n != "pack.json" and new.get(n) != old.get(n)]
    if rest:
        out.append(f"other files differ: {sorted(rest)[:5]}")
    return out


def set_version(pack_dir, version):
    """Writes pack.json's version, leaving every other byte as it was."""
    p = os.path.join(pack_dir, "pack.json")
    text = open(p, encoding="utf-8").read()
    new, n = re.subn(r'("version":\s*)\d+', lambda m: m[1] + str(version), text, count=1)
    assert n == 1 and json.loads(new)["version"] == version, p
    open(p, "w", encoding="utf-8").write(new)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("new")
    ap.add_argument("slugs", nargs="*")
    ap.add_argument("--against", action="append", default=[])
    ap.add_argument("--cache", default=os.path.join(tempfile.gettempdir(), "thordex-live-packs"))
    ap.add_argument("--set-versions", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.cache, exist_ok=True)
    live = {p["id"]: p for p in json.load(urllib.request.urlopen(FEED + "packs.json"))["packs"]}
    slugs = a.slugs or sorted(d for d in os.listdir(a.new) if os.path.isfile(os.path.join(a.new, d, "pack.json")))
    bad = 0
    for slug in slugs:
        new = files(os.path.join(a.new, slug))
        version = json.loads(new["pack.json"])["version"]
        lines = []
        old = None
        if slug in live:
            z = os.path.join(a.cache, live[slug]["url"])
            if not os.path.isfile(z):
                urllib.request.urlretrieve(FEED + live[slug]["url"], z)
            old = files(z)
        if a.set_versions:
            others = [json.load(open(os.path.join(d, slug, "pack.json")))["version"] for d in a.against
                      if os.path.isfile(os.path.join(d, slug, "pack.json"))]
            if old and content(new) == content(old):
                want = live[slug]["version"]
            else:
                want = max(others + ([live[slug]["version"]] if old else []), default=version - 1) + 1
            if want != version:
                set_version(os.path.join(a.new, slug), want)
                lines.append(f"version set: {version} -> {want}")
                new = files(os.path.join(a.new, slug))
                version = want
        if old:
            tn, to = tables(new["dex.db"]), tables(old["dex.db"])
            for t in ("pokemon", "item"):
                moved = [(k, v, ids(tn, t).get(k)) for k, v in ids(to, t).items() if ids(tn, t).get(k) != v]
                if moved:
                    bad += 1
                    lines.append(f"ID CHANGED: {len(moved)} {t} ids, e.g. {moved[:3]}")
            same = content(new) == content(old)
            lv = live[slug]["version"]
            if same and version != lv:
                bad += 1
                lines.append(f"VERSION: {lv} -> {version} with no content change (publish the live version)")
            elif not same and version <= lv:
                bad += 1
                lines.append(f"VERSION: content changed but {version} isn't past live {lv}")
            lines.append(f"live {lv}: " + ("same content" if same else "; ".join(explain(slug, new, old, "live")) or "differs"))
        else:
            lines.append("not live yet")
        for d in a.against:
            p = os.path.join(d, slug)
            if os.path.isfile(os.path.join(p, "pack.json")):
                old = files(p)
                diff = [] if content(new) == content(old) else explain(slug, new, old, d)
                v = json.loads(old["pack.json"])["version"]
                lines.append(f"{d} {v}: " + ("same content" if not diff else "; ".join(diff) or "differs"))
        print(f"{slug} {version}\n  " + "\n  ".join(lines))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
