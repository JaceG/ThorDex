#!/usr/bin/env python3
"""PokeMMO's Atlas of Sinnoh, from Platinum (USA), the ROM PokeMMO runs on (SHA-1 checked). DS maps are 3D, so each
32x32-tile piece of map is drawn from above: apicula turns the game's models into glTF, Blender draws them. Writes
data-src/ndsatlas/platinum.json (ATLASDATA, ATLASIMGS), which tools/import_mmoatlas.py adds after Kanto and Hoenn.

  python3 tools/import_ndsatlas.py        # data-src/roms/platinum.nds -> data-src/ndsatlas/platinum.json

Needs: apicula (github.com/scurest/apicula, 0BSD; `cargo install --git https://github.com/scurest/apicula`, or
APICULA=path), Blender (BLENDER=path, else /Applications/Blender.app) and ImageMagick + cwebp. The drawings are kept
in data-src/ndsatlas/cache/, so a second run only draws what's missing.

Read from the ROM: the map headers (a table in arm9), the place names (message bank 433), the map codes
(fielddata/maptable/mapname.bin: C01PC0101 is Jubilife City's Pokémon Center, 1F), map matrices, map pieces
(land_data: buildings and model), area data (which texture sets) and events (warps). Items, people and signs are
left out: an item ball's item sits in its script, which isn't read yet.
"""
import base64, collections, hashlib, json, os, re, shutil, struct, subprocess, tempfile

from import_frrom import key_of  # an item's key, as the FireRed and Emerald maps' item pins name theirs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROM = os.path.join(ROOT, "data-src", "roms", "platinum.nds")
SHA1 = "c5072bf51a5ecc51ade99d3506c023f5bac3eeb3"  # PokeMMO's own Pokemon Platinum.nds (2026-12-09)
OUT = os.path.join(ROOT, "data-src", "ndsatlas")
CACHE = os.path.join(OUT, "cache", "platinum")
BLENDER = os.environ.get("BLENDER", "/Applications/Blender.app/Contents/MacOS/Blender")
HEADERS, NHEADERS, NAMES_BANK = 0xE601C, 593, 433  # Platinum USA
TILE, CHUNK = 16, 32  # pixels per tile (as the GBA Atlas), tiles per map piece
TOP = 128  # tools/nds_draw.py's pictures are this much taller than a piece, for what leans north past its edge
REGION = "Sinnoh"


def apicula():
    built = [os.path.join(d, "lab", "ds-maps", "dl", "apicula", "target", "release", "apicula")
             for d in (ROOT, os.path.join(ROOT, "..", "..", ".."))]  # the main checkout, or this worktree's
    return next(p for p in [os.environ.get("APICULA"), shutil.which("apicula"), *built] if p and os.path.exists(p))


# ---------- the ROM's file system ----------
class Rom:
    def __init__(self, path):
        self.f = open(path, "rb")
        h = self.f.read(0x200)
        self.code = h[12:16].decode()
        fnt_off, fnt_len, fat_off, fat_len = struct.unpack("<4I", h[0x40:0x50])
        a9_off, _, _, a9_len = struct.unpack("<4I", h[0x20:0x30])
        self.arm9 = self.read(a9_off, a9_len)
        fat = self.read(fat_off, fat_len)
        self.fat = [struct.unpack_from("<II", fat, i) for i in range(0, len(fat), 8)]
        self.fnt, self.files = self.read(fnt_off, fnt_len), {}
        self._walk(0xF000, "")

    def read(self, off, n):
        self.f.seek(off)
        return self.f.read(n)

    def _walk(self, did, prefix):
        sub, first, _ = struct.unpack_from("<IHH", self.fnt, (did & 0xFFF) * 8)
        p, fid = sub, first
        while self.fnt[p]:
            t = self.fnt[p]
            name = self.fnt[p + 1:p + 1 + (t & 0x7F)].decode("latin-1")
            p += 1 + (t & 0x7F)
            if t & 0x80:
                self._walk(struct.unpack_from("<H", self.fnt, p)[0], prefix + name + "/")
                p += 2
            else:
                self.files[prefix + name] = fid
                fid += 1

    def file(self, name):
        s, e = self.fat[self.files[name]]
        return self.read(s, e - s)

    def narc(self, name):
        d = self.file(name)
        assert d[:4] == b"NARC" and d[16:20] == b"BTAF", name
        size, n = struct.unpack_from("<IH", d, 20)
        fat = [struct.unpack_from("<II", d, 28 + 8 * i) for i in range(n)]
        p = 16 + size
        p += struct.unpack_from("<I", d, p + 4)[0]  # BTNF
        assert d[p:p + 4] == b"GMIF"
        return [d[p + 8 + s:p + 8 + e] for s, e in fat]


# ---------- Gen 4 text ----------
CHARS = {0x1DE: " ", 0x188: "é", 0x1AE: ".", 0x1B3: "'"}
CHARS.update({0x121 + i: str(i) for i in range(10)})
CHARS.update({0x12B + i: chr(65 + i) for i in range(26)})
CHARS.update({0x145 + i: chr(97 + i) for i in range(26)})


def text_bank(b):
    n, seed = struct.unpack_from("<HH", b)
    out = []
    for i in range(n):
        key = (seed * 0x2FD * (i + 1)) & 0xFFFF
        off, ln = (v ^ (key | key << 16) for v in struct.unpack_from("<II", b, 4 + 8 * i))
        k, s = (0x91BD3 * (i + 1)) & 0xFFFF, []
        for j in range(ln):
            c = struct.unpack_from("<H", b, off + 2 * j)[0] ^ k
            k = (k + 0x493D) & 0xFFFF
            if c == 0xFFFF:
                break
            s.append(CHARS.get(c, "?"))
        out.append("".join(s))
    return out


# ---------- the maps ----------
def matrix(b):
    """(width, height, header per cell or None, map piece per cell); 0xFFFF is an empty cell."""
    w, h, has_hdr, has_alt, nl = b[:5]
    p = 5 + nl
    hdr = None
    if has_hdr:
        hdr = list(struct.unpack_from(f"<{w * h}H", b, p))
        p += 2 * w * h
    if has_alt:
        p += w * h
    return w, h, hdr, list(struct.unpack_from(f"<{w * h}H", b, p))


def events(b):
    """(warps [(x, y, header, warp index there)], scripts [(x, y, script, sprite or None)]); x and y in tiles of the
    map's matrix. Scripts: signs and hidden things (sprite None), then people and item balls."""
    n = struct.unpack_from("<I", b, 0)[0]
    scripts = [(x, y, s, None) for s, _, x, y, _, _ in (struct.unpack_from("<HHiiHH", b, 4 + 20 * i) for i in range(n))]
    p = 4 + 20 * n
    n = struct.unpack_from("<I", b, p)[0]
    scripts += [(o[12], o[13], o[5], o[1]) for o in (struct.unpack_from("<16H", b, p + 4 + 32 * i) for i in range(n))]
    p += 4 + 32 * n
    return [struct.unpack_from("<HHHH", b, p + 4 + 12 * i) for i in range(struct.unpack_from("<I", b, p)[0])], scripts


ITEM_BALL, ITEM_SCRIPTS, HIDDEN_AT = 87, 404, 0xEA378  # item balls' sprite and script file; the hidden items' table


def item_table(r):
    """Item names (TMs with their moves, "TM01 Focus Punch"), what each item ball (script 7000+n) and hidden item
    (8000+n) gives: ({script: (item, count)}, names)."""
    msg = r.narc("msgdata/pl_msg.narc")
    names, moves = text_bank(msg[392]), text_bank(msg[647])
    tms = struct.unpack_from("<100H", r.arm9, 0xF0BFC)  # TM01-TM92, HM01-HM08: items 328-427
    assert names[328] == "TM01" and moves[tms[0]] == "Focus Punch" and moves[tms[99]] == "Rock Climb"
    for i, m in enumerate(tms):
        names[328 + i] += " " + moves[m]
    give = {}
    s = r.narc("fielddata/script/scr_seq.narc")[ITEM_SCRIPTS]
    p, n = 0, 0
    while struct.unpack_from("<H", s, p)[0] != 0xFD13:
        o = p + 4 + struct.unpack_from("<i", s, p)[0]
        if s[o:o + 4] == b"\x28\x00\x08\x80" and s[o + 6:o + 10] == b"\x28\x00\x09\x80":  # SetVar 0x8008, 0x8009
            give[7000 + n] = struct.unpack_from("<H", s, o + 4)[0], struct.unpack_from("<H", s, o + 10)[0]
        p, n = p + 4, n + 1
    last = -1
    for i in range(400):  # records of item, count, range, ?, number, the numbers rising (a few are skipped)
        item, count, _, _, idx = struct.unpack_from("<HBBHH", r.arm9, HIDDEN_AT + 8 * i)
        if not (0 < item < len(names) and count and idx > last):
            break
        give[8000 + idx], last = (item, count), idx
    assert give[7000] == (17, 1) and names[17] == "Potion" and len(give) > 500, len(give)
    return give, names


def room(code):
    """A room's label and floor from its map code: C01PC0102 -> ('Pokémon Center', 2), T01R0201 -> ('House 2', 1).
    Only towns, cities and routes number their houses so; a cave's or a building's rooms are (None, 0)."""
    m = re.match(r"^([CTR])\d+(PC|FS|GYM|R)(\d\d)(\d\d)$", code)
    if not m:
        return None, 0
    label = {"PC": "Pokémon Center", "FS": "Poké Mart", "GYM": "Gym", "R": f"House {int(m.group(3))}"}[m.group(2)]
    return label, int(m.group(4))


def read(path):
    assert hashlib.sha1(open(path, "rb").read()).hexdigest() == SHA1, f"{path} is not the Platinum PokeMMO runs on"
    r = Rom(path)
    assert r.code == "CPUE"
    H = [dict(area=h[0], matrix=h[2], events=h[9], name=h[10])
         for h in (struct.unpack_from("<BBHHHHHHHHBBBBH", r.arm9, HEADERS + 24 * i) for i in range(NHEADERS))]
    mn = r.file("fielddata/maptable/mapname.bin")
    codes = [mn[i:i + 16].rstrip(b"\0").decode() for i in range(0, len(mn), 16)]
    names = text_bank(r.narc("msgdata/pl_msg.narc")[NAMES_BANK])
    assert names[1] == "Twinleaf Town" and names[16] == "Route 201" and len(codes) == NHEADERS
    assert room("C01PC0102") == ("Pokémon Center", 2) and room("D05R0101") == (None, 0)
    return r, H, codes, names


def zones(r, H, codes, names):
    """Every map a player can reach from Sinnoh's overworld: its matrix cells, warps, area and name."""
    M = [matrix(b) for b in r.narc("fielddata/mapmatrix/map_matrix.narc")]
    E = r.narc("fielddata/eventdata/zone_event.narc")
    Z = {}
    for i, h in enumerate(H):
        w, hh, hdr, land = M[h["matrix"]]
        cells = [(c % w, c // w, land[c]) for c in range(w * hh) if land[c] != 0xFFFF and (hdr is None or hdr[c] == i)]
        if cells and codes[i] not in ("EVERYWHERE", "NOTHING", "UNION"):  # the overworld's filler, and the link room
            wp, scripts = events(E[h["events"]])
            Z[i] = {"cells": cells, "outdoor": h["matrix"] == 0, "warps": wp, "scripts": scripts,
                    "name": names[h["name"]], "code": codes[i], "area": h["area"]}
    reach, todo = set(), [i for i, z in Z.items() if z["outdoor"]]
    while todo:
        i = todo.pop()
        if i not in reach:
            reach.add(i)
            todo += [w[2] for w in Z[i]["warps"] if w[2] in Z]
    Z = {i: Z[i] for i in sorted(reach)}
    # what lies south of each outdoor map's cells, whoever owns it (the filler too, drawn with the map's own area):
    # its high ground leans north over the map's south edge (tools/nds_draw.py), which would otherwise show the void
    w, hh, hdr, land = M[0]
    for z in Z.values():
        if z["outdoor"]:
            mine = {(c[0], c[1]) for c in z["cells"]}
            z["below"] = sorted({(x, y + 1, land[(y + 1) * w + x], z["area"] if codes[hdr[(y + 1) * w + x]] in ("EVERYWHERE", "NOTHING")
                                  else H[hdr[(y + 1) * w + x]]["area"])
                                 for x, y in mine if y + 1 < hh and (x, y + 1) not in mine and land[(y + 1) * w + x] != 0xFFFF})
    return Z


# ---------- drawing ----------
def draw_pieces(r, Z):
    """Draws every (map piece, area) the maps use from above, 512x512 PNG, into CACHE. Returns {(land, area): path}."""
    want = sorted({(c[2], z["area"]) for z in Z.values() for c in z["cells"]} | {(b[2], b[3]) for z in Z.values() for b in z.get("below", [])})
    path = lambda land, area: os.path.join(CACHE, f"{land}_{area}.png")
    todo = [(l, a) for l, a in want if not os.path.exists(path(l, a))]
    if not todo:
        return {k: path(*k) for k in want}
    os.makedirs(CACHE, exist_ok=True)
    L = r.narc("fielddata/land_data/land_data.narc")
    A = [struct.unpack_from("<4H", a) for a in r.narc("fielddata/areadata/area_data.narc")]  # building set, texture set, …
    B = r.narc("fielddata/build_model/build_model.narc")
    MT = r.narc("fielddata/areadata/area_map_tex/map_tex_set.narc")
    BT = r.narc("fielddata/areadata/area_build_model/areabm_texset.narc")
    exe = apicula()
    with tempfile.TemporaryDirectory() as tmp:
        glb = {}

        def convert(key, model, texset):  # one model -> one .glb (apicula names its files by the model's own name)
            if key not in glb:
                d = os.path.join(tmp, "-".join(map(str, key)))
                os.makedirs(d)
                open(os.path.join(d, "m.nsbmd"), "wb").write(model)
                open(os.path.join(d, "t.nsbtx"), "wb").write(texset)
                subprocess.run([exe, "convert", "m.nsbmd", "t.nsbtx", "-f", "glb", "-o", "out"], cwd=d, check=True, capture_output=True)
                out = [f for f in os.listdir(os.path.join(d, "out")) if f.endswith(".glb")]
                assert len(out) == 1, (key, out)
                glb[key] = os.path.join(d, "out", out[0])
            return glb[key]

        jobs = []
        for land, area in todo:
            bld_set, tex_set = A[area][0], A[area][1]
            d = L[land]
            ps, bs, ms, _ = struct.unpack_from("<4I", d)
            job = {"out": path(land, area), "chunk": convert(("land", land, tex_set), d[16 + ps + bs:16 + ps + bs + ms], MT[tex_set]),
                   "buildings": []}
            for k in range(bs // 48):  # every building in Platinum is unrotated and unscaled (checked 2026-12-09)
                mid, x, y, z = struct.unpack_from("<I3i", d, 16 + ps + 48 * k)
                if mid < len(B) and B[mid][:4] == b"BMD0":
                    job["buildings"].append([convert(("bld", mid, bld_set), B[mid], BT[bld_set]), x / 4096, y / 4096, z / 4096])
            jobs.append(job)
        jf = os.path.join(tmp, "jobs.json")
        json.dump(jobs, open(jf, "w"))
        print(f"  drawing {len(jobs)} map pieces in Blender…", flush=True)
        subprocess.run([BLENDER, "-b", "--factory-startup", "-P", os.path.join(ROOT, "tools", "nds_draw.py"), "--", jf],
                       check=True, capture_output=True)
    missing = [k for k in want if not os.path.exists(path(*k))]
    assert not missing, missing
    return {k: path(*k) for k in want}


def magick(*args):
    return subprocess.run(["magick", *args], check=True, capture_output=True, text=True).stdout


def rects(cells):
    """An outdoor map's cells as rectangles, greedily from its north-west corner: the Atlas draws rectangles only."""
    left, out = {(c[0], c[1]): c for c in cells}, []
    while left:
        x0, y0 = min(left, key=lambda c: (c[1], c[0]))
        w = next(k for k in range(1, 99) if (x0 + k, y0) not in left)
        h = next(k for k in range(1, 99) if any((x0 + dx, y0 + k) not in left for dx in range(w)))
        out.append([left.pop((x0 + dx, y0 + dy)) for dy in range(h) for dx in range(w)])
    return out


def build(Z, pieces, give, names):
    # units: one Atlas map each, a room or a rectangle of an outdoor map
    units = []
    for i, z in Z.items():
        parts = rects(z["cells"]) if z["outdoor"] else [z["cells"]]
        for k, cells in enumerate(parts):
            units.append({"zone": i, "cells": cells, "part": k + 1 if len(parts) > 1 else 0, "label": None})
        if len(parts) == 2:  # two parts: named by where they lie, as the GBA Atlas names Route 21's
            (ax, ay), (bx, by) = [(sum(c[0] for c in u["cells"]) / len(u["cells"]), sum(c[1] for c in u["cells"]) / len(u["cells"]))
                                  for u in units[-2:]]
            sides = ("North", "South") if abs(by - ay) >= abs(bx - ax) else ("West", "East")
            swap = ay > by if sides[0] == "North" else ax > bx
            for u, label in zip(units[-2:], sides[::-1] if swap else sides):
                u["label"], u["part"] = label, 0
    # labels: a room is titled "<place> · <label>", with floors shown only where a building has more than one
    towns = {z["name"] for z in Z.values() if z["outdoor"]}
    raw = {i: room(z["code"]) for i, z in Z.items() if not z["outdoor"]}
    for i, (l, f) in raw.items():  # a building with its own name (Pokétch Co.) isn't "House 1": only its floors
        if l and l.startswith("House") and Z[i]["name"] not in towns:
            raw[i] = ("", f)
    floors = collections.Counter((Z[i]["name"], l) for i, (l, f) in raw.items() if l is not None)
    labels = {i: ((l + (f" {f}F" if floors[(Z[i]["name"], l)] > 1 else "")).strip() or None) if l is not None else None
              for i, (l, f) in raw.items()}
    same = collections.Counter((Z[i]["name"], l) for i, l in labels.items())
    n = collections.Counter()
    for i, l in labels.items():  # a cave's floors, a building's rooms, a story copy: numbered
        if same[(Z[i]["name"], l)] > 1 or (not l and any(z["outdoor"] and z["name"] == Z[i]["name"] for z in Z.values())):
            n[(Z[i]["name"], l)] += 1
            labels[i] = f"{l} ({n[(Z[i]['name'], l)]})" if l else f"Part {n[(Z[i]['name'], l)]}"
    for u in units:
        if not Z[u["zone"]]["outdoor"]:
            u["label"] = labels[u["zone"]]

    def title(n):
        u = units[n]
        return Z[u["zone"]]["name"] + (" · " + u["label"] if u["label"] else f" · part {u['part']}" if u["part"] else "")

    where = {(u["zone"], c[0], c[1]): n for n, u in enumerate(units) for c in u["cells"]}
    unit = lambda zone, x, y: where.get((zone, x // CHUNK, y // CHUNK), next(n for n, u in enumerate(units) if u["zone"] == zone))

    maps, imgs, crops, seen = [], [], [], {}
    with tempfile.TemporaryDirectory() as tmp:
        for n, u in enumerate(units):
            z = Z[u["zone"]]
            x0, y0 = min(c[0] for c in u["cells"]), min(c[1] for c in u["cells"])
            w = (max(c[0] for c in u["cells"]) - x0 + 1) * CHUNK * TILE
            h = (max(c[1] for c in u["cells"]) - y0 + 1) * CHUNK * TILE
            # each piece's picture is TOP px taller than the piece (what leans north past it): laid north to south, so a
            # piece's leaning trees cover the one behind it, on a canvas TOP px taller than the map
            args = ["-size", f"{w}x{h + TOP}", "xc:none"]
            mine = {(c[0], c[1]) for c in u["cells"]}
            south = {(c[0], c[1]): (c[2], z["area"]) for c in z["cells"]} | {(b[0], b[1]): (b[2], b[3]) for b in z.get("below", [])}
            lay = [(cx, cy, land, z["area"]) for cx, cy, land in u["cells"]]
            lay += [(x, y + 1, *south[(x, y + 1)]) for x, y in mine if z["outdoor"] and (x, y + 1) not in mine and (x, y + 1) in south]
            for cx, cy, land, area in sorted(lay, key=lambda c: (c[1], c[0])):  # the pieces south of it: only their lean shows
                args += [pieces[(land, area)], "-geometry", f"+{(cx - x0) * CHUNK * TILE}+{(cy - y0) * CHUNK * TILE}", "-composite"]
            png = os.path.join(tmp, f"{n}.png")
            magick(*args, png)
            cx, cy = 0, TOP
            if not z["outdoor"]:  # a room fills a corner of its piece: keep just the room, cut on whole tiles
                bw, bh, bx, by = map(int, re.match(r"(\d+)x(\d+)\+(\d+)\+(\d+)", magick(png, "-format", "%@", "info:")).groups())
                cx, cy = bx // TILE * TILE, TOP + (by - TOP) // TILE * TILE  # the tile grid starts at TOP
                w, h = -(-(bx + bw - cx) // TILE) * TILE, -(-(by + bh - cy) // TILE) * TILE
            # opaque, on black like the games' void: the app decodes Atlas pictures without transparency
            magick(png, "-crop", f"{w}x{h}+{cx}+{cy}", "+repage", "-background", "black", "-flatten", png)
            crops.append((x0 * CHUNK * TILE + cx, y0 * CHUNK * TILE + cy - TOP))  # the picture's corner, in matrix pixels
            webp = os.path.join(tmp, f"{n}.webp")
            # q75: no difference to see at 2x from q85, a quarter smaller (2026-12-09)
            subprocess.run(["cwebp", "-quiet", "-q", "75", "-sharp_yuv", "-m", "6", png, "-o", webp], check=True)
            b64 = base64.b64encode(open(webp, "rb").read()).decode()
            if b64 not in seen:  # a story copy of a map (Lake Verity before and after) shares its picture
                seen[b64] = len(imgs)
                imgs.append(b64)
            e = {"id": n, "key": z["code"], "name": z["name"], "w": w, "h": h, "crop": [0, 0], "part": u["part"], "links": [],
                 "wl": 0, "pins": [], "im": seen[b64]}
            if u["label"]:
                e["roomLabel"] = u["label"]
            if z["outdoor"]:
                e["world"], e["region"] = [x0 * CHUNK * TILE, y0 * CHUNK * TILE], REGION
            maps.append(e)
    at = lambda n, x, y: [x * TILE + TILE // 2 - crops[n][0], y * TILE + TILE // 2 - crops[n][1]]
    for i, z in Z.items():
        for x, y, dest, anchor in z["warps"]:
            if dest not in Z:
                continue
            n = unit(i, x, y)
            pins, (px, py) = maps[n]["pins"], at(n, x, y)
            dw = Z[dest]["warps"]
            to = [unit(dest, *dw[anchor][:2])] if anchor < len(dw) else [unit(dest, 0, 0)]
            if any(p[4][0] == to[0] and abs(p[1] - px) + abs(p[2] - py) <= 2 * TILE for p in pins):
                continue  # a two-tile doorway is one entrance
            if anchor < len(dw):
                to += at(to[0], *dw[anchor][:2])
            pins.append(["warp", px, py, title(to[0]), to, "Entrance"])
    used = {}  # the items the pins name: key -> name
    for i, z in Z.items():
        for x, y, script, sprite in z["scripts"]:
            ball, hidden = 7000 <= script < 8000 and sprite == ITEM_BALL, 8000 <= script < 9000 and sprite is None
            if (ball or hidden) and script in give:
                item, count = give[script]
                key = key_of(names[item].split()[0] if names[item].startswith(("TM", "HM")) else names[item])
                used[key] = names[item]
                n = unit(i, x, y)
                maps[n]["pins"].append(["item", *at(n, x, y), key, [], "g" if ball else "h", f"×{count}" if count > 1 else ""])
    # links: outdoor maps (and parts of one) whose cells touch
    cell = {(c[0], c[1]): n for n, u in enumerate(units) if Z[u["zone"]]["outdoor"] for c in u["cells"]}
    for (x, y), a in cell.items():
        for d, (dx, dy) in (("North", (0, -1)), ("South", (0, 1)), ("West", (-1, 0)), ("East", (1, 0))):
            b = cell.get((x + dx, y + dy))
            if b is not None and b != a and not any(l[2] == [b] for l in maps[a]["links"]):
                maps[a]["links"].append([d, title(b), [b]])
    reached = {p[4][0] for e in maps for p in e["pins"] if p[0] == "warp"} | {e["id"] for e in maps if "world" in e}
    return {"maps": maps, "trainers": [], "portraits": [], "other": [e["id"] for e in maps if e["id"] not in reached]}, imgs, used


def main():
    r, H, codes, names = read(ROM)
    Z = zones(r, H, codes, names)
    print(f"Platinum: {len(Z)} maps reachable, {sum(z['outdoor'] for z in Z.values())} outdoors", flush=True)
    ad, imgs, used = build(Z, draw_pieces(r, Z), *item_table(r))
    os.makedirs(OUT, exist_ok=True)
    json.dump({"ATLASDATA": ad, "ATLASIMGS": imgs, "ITEMS": [{"k": k, "n": n} for k, n in sorted(used.items())]}, open(os.path.join(OUT, "platinum.json"), "w"))
    tw = next(m for m in ad["maps"] if m["key"] == "T01")
    assert tw["name"] == "Twinleaf Town" and tw["w"] == tw["h"] == 512 and sum(p[0] == "warp" for p in tw["pins"]) == 4, tw
    # Bulbapedia: Twinleaf's Odd Keystone is hidden in a tree on the pond's left side (tile 11, 29)
    assert ["item", 11 * TILE + 8, 29 * TILE + 8, "odd-keystone", [], "h", ""] in tw["pins"], tw["pins"]
    assert any(l[1] == "Route 201" and l[0] == "North" for l in tw["links"]), tw["links"]
    print(f"{len(ad['maps'])} maps, {sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures -> {OUT}/platinum.json")


if __name__ == "__main__":
    main()
