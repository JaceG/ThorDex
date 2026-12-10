#!/usr/bin/env python3
"""Stops a guide update that would move what people have saved: tools/check_ids.py [packs dir] [guide ...]

Caught ticks are kept by the guide's Pokémon id (progress.db: caught(save, mon)), under the guide's id and, where it
has game versions, the version's folder. So against each guide's live pack (dl.getthordex.com/packs/packs.json; zips
kept in data-src/packs-live), every Pokémon id the live pack has must still be the same Pokémon, in every version,
and every version must still be there. Item ids are checked the same way (nothing is saved by them, but they aren't
meant to move). Exits 1 on any change; new ids and new guides are fine.
"""
import hashlib, io, json, os, sqlite3, sys, tempfile, urllib.request, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE = "https://dl.getthordex.com/packs/"
CACHE = os.path.join(ROOT, "data-src", "packs-live")
TABLES = ("pokemon", "item")


def names(db_bytes_or_path, table):
    """{id: name} of a dex.db's table ({} if it has none)."""
    if isinstance(db_bytes_or_path, bytes):
        with tempfile.NamedTemporaryFile(suffix=".db") as f:
            f.write(db_bytes_or_path)
            f.flush()
            return names(f.name, table)
    db = sqlite3.connect(db_bytes_or_path)
    try:
        return dict(db.execute(f"SELECT id, name FROM {table}"))
    except sqlite3.OperationalError:
        return {}
    finally:
        db.close()


def live_zip(entry):
    path = os.path.join(CACHE, entry["url"])
    if not os.path.isfile(path) or hashlib.sha256(open(path, "rb").read()).hexdigest() != entry["sha256"]:
        os.makedirs(CACHE, exist_ok=True)
        data = urllib.request.urlopen(LIVE + entry["url"], timeout=120).read()
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], f"{entry['url']}: not the file packs.json lists"
        open(path, "wb").write(data)
    return zipfile.ZipFile(path)


def check(pack_dir, entry):
    """The changes that would move saved ticks (or item ids), as lines; and what was compared."""
    bad, seen = [], 0
    z = live_zip(entry)
    meta, old = json.load(open(os.path.join(pack_dir, "pack.json"))), json.load(z.open("pack.json"))
    keyed = lambda m: "mode" not in m.get("versionsTitle", "").lower()  # Base.caughtSave(): modes share one set of ticks
    if keyed(meta) != keyed(old) and (meta.get("versions") or old.get("versions")):
        bad.append(f"ticks were kept {'per version' if keyed(old) else 'once for all modes'}, now the other way")
    for member in z.namelist():
        if os.path.basename(member) != "dex.db":
            continue
        new_db = os.path.join(pack_dir, member)
        if not os.path.isfile(new_db):
            bad.append(f"{member}: gone (a game version's ticks are kept under its folder)")
            continue
        data = z.read(member)
        for table in TABLES:
            was, now = names(data, table), names(new_db, table)
            seen += len(was)
            moved = [(i, n, now.get(i)) for i, n in sorted(was.items()) if now.get(i) != n]
            if moved:
                bad.append(f"{member}: {len(moved)} {table} ids changed: "
                           + ", ".join(f"{i} {n} -> {m or 'gone'}" for i, n, m in moved[:8]) + (" ..." if len(moved) > 8 else ""))
    return bad, seen


def main(args):
    packs = args[0] if args else os.path.join(ROOT, "data-src", "packs")
    live = {p["id"]: p for p in json.load(urllib.request.urlopen(LIVE + "packs.json", timeout=60))["packs"]}
    failed = 0
    for slug in sorted(args[1:] or os.listdir(packs)):
        d = os.path.join(packs, slug)
        if not os.path.isfile(os.path.join(d, "pack.json")):
            continue
        ver = json.load(open(os.path.join(d, "pack.json")))["version"]
        if slug not in live:
            print(f"new   {slug} {ver}: not live yet")
            continue
        bad, seen = check(d, live[slug])
        failed += bool(bad)
        print(f"{'FAIL ' if bad else 'ok   '} {slug} {live[slug]['version']} -> {ver}: {seen} ids" + "".join("\n        " + b for b in bad))
    gone = sorted(set(live) - set(os.listdir(packs))) if not args[1:] else []
    if gone:
        print("live guides with no pack here (their ticks stay, the guide goes):", ", ".join(gone))
    if failed:
        sys.exit(f"{failed} guides would move saved ticks or ids: not published")
    print("no id changed")


if __name__ == "__main__":
    main(sys.argv[1:])
