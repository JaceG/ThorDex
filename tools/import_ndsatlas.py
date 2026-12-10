#!/usr/bin/env python3
"""PokeMMO's Atlas of Sinnoh from Platinum (USA), of Johto from HeartGold (USA) and of Unova from Black (USA), the
ROMs PokeMMO runs on (SHA-1 checked). DS maps are 3D, so each 32x32-tile piece of map is drawn from above: apicula turns the game's models into
glTF, Blender draws them. Writes data-src/ndsatlas/<game>.json (ATLASDATA, ATLASIMGS, ITEMS), which
tools/import_mmoatlas.py adds after Kanto and Hoenn.

  python3 tools/import_ndsatlas.py                # all three
  python3 tools/import_ndsatlas.py heartgold      # data-src/roms/heartgold.nds -> data-src/ndsatlas/heartgold.json

Needs: apicula (github.com/scurest/apicula, 0BSD; `cargo install --git https://github.com/scurest/apicula`, or
APICULA=path), Blender (BLENDER=path, else /Applications/Blender.app) and ImageMagick + cwebp. The drawings are kept
in data-src/ndsatlas/cache/, so a second run only draws what's missing.

Read from the ROM: the map headers (a table in arm9, which HeartGold compresses), the place names, the map codes
(fielddata/maptable/mapname.bin: C01PC0101 is Jubilife City's Pokémon Center, 1F), map matrices, map pieces
(land_data: buildings and model), area data (which texture sets), events (warps, item balls, hidden items), the
item balls' scripts and the hidden items' table. People and signs are left out. HeartGold's overworld holds Kanto
too: only Johto's part is kept, as PokeMMO's Kanto comes from FireRed. Black (Gen 5) keeps the same things in other
shapes: zone headers in a/0/1/2, map containers holding model and buildings, building packs, Gen 5 text, and a
script per hidden item as per item ball. Black names no rooms; the tune a room plays tells its Pokémon Centers,
Gyms and lab apart, a town's or route's other rooms are "Room (n)", and caves and streets are numbered parts.
The pictures lean (what stands above a map piece's ground is drawn north of its tile), so an item is pinned where its
ground is drawn: by the land's height under it in Platinum and HeartGold (each piece's BDHC block), by its own stored
height for Black's hidden items and doors. A door in Platinum and HeartGold goes by the land's height too. Black's item balls keep
their tiles: no height is read for them.
Some of Black's maps are walked along rails, not over a grid of tiles (Castelia's piers, Skyarrow Bridge, Victory
Road's cliff, the towers): their doors and item balls are placed by rail, and those whose models spill past their
map pieces are drawn whole, cut to their rails. In all three games a room of several map pieces is drawn whole too,
against one ground: each piece against its own leaves them out of step.
"""
import base64, collections, hashlib, json, math, os, re, shutil, struct, subprocess, tempfile

from import_frrom import key_of  # an item's key, as the FireRed and Emerald maps' item pins name theirs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data-src", "ndsatlas")
BLENDER = os.environ.get("BLENDER", "/Applications/Blender.app/Contents/MacOS/Blender")
TILE, CHUNK = 16, 32  # pixels per tile (as the GBA Atlas), tiles per map piece
TOP = 128  # tools/nds_draw.py's pictures are this much taller than a piece, for what leans north past its edge
LEAN = 0.75  # and what stands above the ground is drawn this much of its height further north there

# Where each game keeps what (USA versions; PokeMMO's own ROMs, 2026-12-09). header: the offsets of a map header's
# area (byte), matrix, events (u16) and place name (byte); msg: (bank of place names, items, moves); tms: the TM/HM
# move table and the first TM's item; balls: the item balls' script file and its SetVar command; keep: which of the
# overworld's maps belong to the region (HeartGold's columns 29 on are Kanto, and Indigo Plateau is Kanto's)
GAMES = {
    "platinum": dict(sha1="c5072bf51a5ecc51ade99d3506c023f5bac3eeb3", code="CPUE", region="Sinnoh", headers=(0xE601C, 593),
                     header=(0, 2, 16, 18), msg=("msgdata/pl_msg.narc", 433, 392, 647), tms=(0xF0BFC, [(328, 100)]), hidden=0xEA378,
                     land="fielddata/land_data/land_data.narc", matrix="fielddata/mapmatrix/map_matrix.narc",
                     events="fielddata/eventdata/zone_event.narc", area="fielddata/areadata/area_data.narc",
                     maptex="fielddata/areadata/area_map_tex/map_tex_set.narc", bld="fielddata/build_model/build_model.narc",
                     bldtex="fielddata/areadata/area_build_model/areabm_texset.narc",
                     scripts="fielddata/script/scr_seq.narc", balls=(404, 0, 0x28, 0x8008), keep=lambda code, cells: True,
                     # skip: C04GYM0102 is Diamond and Pearl's Eterna Gym, left in Platinum. Nobody can reach it: its only
                     # door is on a blocked tile in the new gym's back wall, behind three blocked rows. And it is broken:
                     # its floor grid and door lie 4 tiles east and south of its model. Not a rule: other doors with no
                     # walkable tile beside them are real (stairs in houses, the lakes' exits)
                     skip=("C04GYM0102",), anchors={1: "Twinleaf Town", 16: "Route 201"}),
    "heartgold": dict(sha1="4fcded0e2713dc03929845de631d0932ea2b5a37", code="IPKE", region="Johto", headers=(0xF6BE0, 540),
                      header=(1, 4, 16, 18), msg=("a/0/2/7", 279, 222, 750), tms=(0x1000CC, [(328, 100)]), hidden=0xFA558,
                      land="a/0/6/5", matrix="a/0/4/1", events="a/0/3/2", area="a/0/4/2", maptex="a/0/4/4",
                      bld="fielddata/build_model/bm_field.narc", rooms="fielddata/build_model/bm_room.narc",
                      bldtex="a/0/7/0", scripts="a/0/1/2", balls=(141, 0, 0x29, 0x8008),
                      keep=lambda code, cells: code != "T10" and max(c[0] for c in cells) < 29,
                      anchors={126: "New Bark Town"}),
    # Gen 5: zone headers (48 bytes: area at 2, matrix at 4, spring's tune at 12, events at 22, name at 26), item balls
    # are people whose script 7000+n (file 864) sets 0x800C to the item, hidden items are things to press A
    # at whose script 8000+n (file 865) sets 0x8000; outdoor and room buildings and their textures apart. tunes: what a
    # room playing that tune is (the sound archive names its tunes). rails: the rail files (a/0/7/9: n files of lines,
    # then n of their widths) and which map walks which. No table in the ROM was found to link them (2026-12-09): each
    # is the one file all of the map's rail doors and people fit, checked by drawing its lines over the map's picture.
    # (the League's plaza, 137, by its four doors on its four stairways).
    # Skyarrow Bridge (249) fits file 11, but its rails run far outside its map pieces, where no model of theirs lies:
    # it is left out, so its two doors get no pin
    "black": dict(gen=5, sha1="a2ade0c5398e65ae856e55d184991bf551c7c3f8", code="IRBO", region="Unova", zones="a/0/1/2",
                  msg=("a/0/0/2", 89, 54, 203), tms=(0x9AAA0, [(328, 92), (420, 6), (618, 3)]), hidden=(865, 2, 0x2A, 0x8000),
                  land="a/0/0/8", matrix="a/0/0/9", events="a/1/2/5", area="a/0/1/3", maptex="a/0/1/4", bld="a/2/2/9",
                  rooms="a/2/3/0", bldtex="a/1/7/6", roomtex="a/1/7/7", scripts="a/0/5/7", balls=(864, 2, 0x28, 0x800C),
                  keep=lambda code, cells: True, anchors={4: "Nuvema Town", 6: "Striaton City"},
                  tunes={"SEQ_BGM_POKECEN": "Pokémon Center", "SEQ_BGM_GYM": "Gym", "SEQ_BGM_GYM_C05": "Gym", "SEQ_BGM_LABO": "Pokémon Lab"},
                  # also: the League (the badge gates' path ends at its plaza) with N's Castle around it, the floors
                  # Castelia's lifts go to, Nimbasa's stadium and court on their days, the Musical Theater's hall, a room
                  # in Driftveil and one up Unity Tower
                  also=(136, 138, 145, 45, 46, 48, 50, 55, 57, 59, 61, 81, 82, 83, 86, 87, 78, 97, 149),
                  rails=("a/0/7/9", {28: 5, 30: 6, 36: 0, 66: 1, 137: 4, 209: 7, 211: 8, 214: 9, 255: 12, 338: 13, 339: 14,
                                     340: 15, 341: 16})),
}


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
        params = self.arm9.find(struct.pack("<I", 0xDEC00621))  # nitro module params; HeartGold compresses arm9
        end = struct.unpack_from("<I", self.arm9, params - 8)[0] if params > 0 else 0
        if end:
            end -= struct.unpack_from("<I", h, 0x28)[0]  # its load address
            self.arm9 = blz(self.arm9[:end]) + self.arm9[end:]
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


def blz(data):
    """Nintendo's backward LZ, as arm9 and overlays are compressed: read from the end, written from the end."""
    hdr, grow = struct.unpack_from("<II", data, len(data) - 8)
    out = bytearray(data) + bytearray(grow)
    pak, pak_end, raw = len(data) - (hdr >> 24), len(data) - (hdr & 0xFFFFFF), len(data) + grow
    while pak > pak_end:
        pak -= 1
        flags = data[pak]
        for _ in range(8):
            if pak <= pak_end:
                break
            if flags & 0x80:
                pak -= 2
                v = data[pak] | data[pak + 1] << 8
                for _ in range((v >> 12) + 3):
                    raw -= 1
                    out[raw] = out[raw + (v & 0xFFF) + 3]
            else:
                pak -= 1
                raw -= 1
                out[raw] = data[pak]
            flags = flags << 1 & 0xFF
    return bytes(out)


# ---------- Gen 4 text ----------
CHARS = {0x1DE: " ", 0x188: "é", 0x1AC: "?", 0x1AE: ".", 0x1B3: "'", 0x1BE: "-"}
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


def text_bank5(b):
    """Gen 5 messages: UTF-16, each string xored with a key that turns 3 bits per character, from its last one."""
    _, n, _, _, sec = struct.unpack_from("<HHIII", b)
    out = []
    for i in range(n):
        off, ln, _ = struct.unpack_from("<IHH", b, sec + 4 + 8 * i)
        enc = struct.unpack_from(f"<{ln}H", b, sec + off)
        key, dec = enc[-1] ^ 0xFFFF, [0] * ln
        for j in range(ln - 1, -1, -1):
            dec[j] = enc[j] ^ key
            key = (key >> 3 | key << 13) & 0xFFFF
        dec = dec[:dec.index(0xFFFF)] if 0xFFFF in dec else dec
        out.append("".join(chr(c) if c < 0xF000 else "?" for c in dec))
    return out


# ---------- the maps ----------
def matrix(b, gen=4):
    """(width, height, header per cell or None, map piece per cell); 0xFFFF is an empty cell."""
    if gen == 5:  # u32 has-headers, u16 width, height, u32 pieces, then u32 headers
        has_hdr, w, h = struct.unpack_from("<IHH", b)
        land = [0xFFFF if v == 0xFFFFFFFF else v for v in struct.unpack_from(f"<{w * h}I", b, 8)]
        return w, h, list(struct.unpack_from(f"<{w * h}I", b, 8 + 4 * w * h)) if has_hdr else None, land
    w, h, has_hdr, has_alt, nl = b[:5]
    p = 5 + nl
    hdr = None
    if has_hdr:
        hdr = list(struct.unpack_from(f"<{w * h}H", b, p))
        p += 2 * w * h
    if has_alt:
        p += w * h
    return w, h, hdr, list(struct.unpack_from(f"<{w * h}H", b, p))


def events(b, gen=4, spot=None):
    """(warps [(x, y, header, warp index there, height or None)], scripts [(x, y, script, sprite or None, height or
    None)]); x and y in tiles of the map's matrix. Scripts: signs and hidden things (sprite None), then people and
    item balls. Height: in the game's units, where the game keeps one (Black's doors by tile and hidden things;
    Platinum's and HeartGold's keep none, and no game keeps its people's). spot: for Black's maps with rails, where (rail, tiles along it, tiles to its side) is;
    without it such a thing's x and y are None."""
    if gen == 5:  # counts of interactables (20 bytes), people (36), warps (20); warps in 16ths of a tile
        if len(b) < 8:
            return [], []
        ni, nn, nw, _ = b[4:8]
        spot = spot or (lambda rail, front, side: (None, None))
        scripts = []  # the fourth u16, and the people's u32: 1 for a place on a rail (rail, tiles along; tiles aside)
        for s, _, _, rail, x, y, high in (struct.unpack_from("<4HIIi", b, 8 + 20 * i) for i in range(ni)):
            scripts.append((*spot(x & 0xFFFF, x >> 16, (y & 0xFFFF ^ 0x8000) - 0x8000), s, None, None) if rail else (x, y, s, None, high))
        p = 8 + 20 * ni
        for o in (struct.unpack_from("<12HI2Hh", b, p + 36 * i) for i in range(nn)):
            scripts.append((*(spot(*o[13:16]) if o[12] else o[13:15]), o[5], o[1], None))
        p += 36 * nn
        warps = []  # a door's place by tile is x, height, z; by rail it is rail, tiles along, aside, then how long and wide
        for t, tw, _, _, rail, a, c, d, ln, wd in (struct.unpack_from("<HHBBHHhhHH", b, p + 20 * i) for i in range(nw)):
            warps.append((*spot(a, c + (ln - 1) / 2, d + (wd - 1) / 2), t, tw, None) if rail else (a // 16, (d & 0xFFFF) // 16, t, tw, c))
        return warps, scripts
    n = struct.unpack_from("<I", b, 0)[0]
    scripts = [(x, y, s, None, None) for s, _, x, y, _, _ in (struct.unpack_from("<HHiiHH", b, 4 + 20 * i) for i in range(n))]
    p = 4 + 20 * n
    n = struct.unpack_from("<I", b, p)[0]
    scripts += [(o[12], o[13], o[5], o[1], None) for o in (struct.unpack_from("<16H", b, p + 4 + 32 * i) for i in range(n))]
    p += 4 + 32 * n
    return [(*struct.unpack_from("<HHHH", b, p + 4 + 12 * i), None) for i in range(struct.unpack_from("<I", b, p)[0])], scripts


def rails(d, widths):
    """A Black rail file's lines: [(start, end, tiles long, kind, centre, tiles to either side)], places as (x, height,
    z) in the game's units (16 a tile) from the map's north-west corner. Kind 0 runs straight; 1 and 2 turn about the
    centre (2 is drawn as 1: 9 of 374 lines, none with a door or item ball on it)."""
    o = struct.unpack_from("<6I", d, 4)  # after "RL": ?, points (112 bytes each), lines (72), cameras, shapes (36), ?
    fx = lambda p: tuple(v / 4096 for v in struct.unpack_from("<3i", d, p))
    half, p = [], 4
    for _ in range(struct.unpack_from("<I", widths)[0]):  # per line: tiles across, tiles long, then a u32 per tile
        w, n = struct.unpack_from("<HH", widths, p)
        half.append(w // 2)
        p += 4 + 4 * w * n
    lines = []
    for k, p in enumerate(range(o[2], o[3], 72)):
        s, e, _, shape, _, n = struct.unpack_from("<6I", d, p)
        lines.append((fx(o[1] + 112 * s + 48), fx(o[1] + 112 * e + 48), n, struct.unpack_from("<I", d, o[4] + 36 * shape)[0],
                      fx(o[4] + 36 * shape + 4), half[k]))
    return lines


def rail_spot(line, front, side):
    """(x, height, z) of the spot front tiles along a rail line and side tiles to its right."""
    s, e, n, kind, c, _ = line
    t = front / n if n else 0
    y = s[1] + (e[1] - s[1]) * t
    if kind == 0:
        dx, dz = e[0] - s[0], e[2] - s[2]
        ln = math.hypot(dx, dz) or 1
        return s[0] + dx * t - dz / ln * TILE * side, y, s[2] + dz * t + dx / ln * TILE * side
    a0, a1 = (math.atan2(q[2] - c[2], q[0] - c[0]) for q in (s, e))
    turn = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi  # the short way round; clockwise if positive
    r0, r1 = (math.hypot(q[0] - c[0], q[2] - c[2]) for q in (s, e))
    a, rad = a0 + turn * t, r0 + (r1 - r0) * t - TILE * side * (1 if turn > 0 else -1)
    return c[0] + rad * math.cos(a), y, c[2] + rad * math.sin(a)


def rail_spots(z):
    """For a map with rails, where (rail, tiles along, tiles aside) is in its picture, in tiles: the picture leans, so a
    spot above the ground shows north of its tile. z["ground"]: the ground's height, by map piece (None: any piece)."""
    def spot(rail, front, side):
        line = z["rails"][rail]
        assert front <= line[2] and abs(side) <= line[5] + 1, (z["name"], rail, front, side, line)
        x, y, zz = rail_spot(line, front, side)
        ground = z["ground"].get((int(x // (CHUNK * TILE)), int(zz // (CHUNK * TILE))), z["ground"].get(None, 0))
        return x / TILE - 0.5, (zz - LEAN * (y - ground)) / TILE - 0.5
    return spot


def terrain(d, x, z):
    """Platinum, HeartGold: the ground's height under (x, z) of a map piece, in the game's units from the piece's middle.
    The piece's BDHC block lists plates: rectangles between two of its points, each lying on a plane (a normal and a
    constant). None where there is no plate, or plates at different heights (a bridge over a path)."""
    ps, bs, ms, base = land_sizes(d)
    p = base + ps + bs + ms
    assert d[p:p + 4] == b"BDHC"
    points, normals, constants, plates = struct.unpack_from("<4H", d, p + 4)
    p += 16
    normal, constant, plate = p + 8 * points, p + 8 * points + 12 * normals, p + 8 * points + 12 * normals + 4 * constants
    high = set()
    for k in range(plates):
        a, c, n, k = struct.unpack_from("<4H", d, plate + 8 * k)
        (x0, z0), (x1, z1) = sorted(struct.unpack_from("<ii", d, p + 8 * q) for q in (a, c))
        nx, ny, nz = struct.unpack_from("<3i", d, normal + 12 * n)
        if x0 <= x * 4096 <= x1 and min(z0, z1) <= z * 4096 <= max(z0, z1) and ny:
            high.add(round(-(nx * x + nz * z + struct.unpack_from("<i", d, constant + 4 * k)[0]) / ny))
    return high.pop() if len(high) == 1 else None


def piece_under(Z, i, x, y):
    """The (land, area) of the map piece a zone's tile (x, y) lies on: its own, or a neighbour's in its matrix. Or None."""
    cell = (int(x // CHUNK), int(y // CHUNK))
    beside = [z for z in Z.values() if z["matrix"] == Z[i]["matrix"]] if Z[i]["matrix"] is not None else []
    return next(((c[2], z["area"]) for z in [Z[i]] + beside for c in z["cells"] if c[:2] == cell), None)


def gives(s, skip, op, var):
    """What each script of a file of item scripts gives, {n: (item, count)}; script n: [skip bytes] SetVar var, item;
    SetVar var+1, count."""
    first, second = struct.pack("<HH", op, var), struct.pack("<HH", op, var + 1)
    give, p = {}, 0
    end = 4 + struct.unpack_from("<i", s)[0]  # the first script: Black's hidden items' file has no 0xFD13 after its list
    while p < end and struct.unpack_from("<H", s, p)[0] != 0xFD13:
        o = p + 4 + struct.unpack_from("<i", s, p)[0] + skip
        if s[o:o + 4] == first and s[o + 6:o + 10] == second:
            give[p // 4] = struct.unpack_from("<H", s, o + 4)[0], struct.unpack_from("<H", s, o + 10)[0]
        p += 4
    return give


def item_table(r, G):
    """Item names (TMs with their moves, "TM01 Focus Punch"), what each item ball (script 7000+n) and hidden item
    (8000+n) gives: ({script: (item, count)}, names)."""
    msg = r.narc(G["msg"][0])
    text = text_bank5 if G.get("gen") == 5 else text_bank
    names, moves = text(msg[G["msg"][2]]), text(msg[G["msg"][3]])
    at, runs = G["tms"]  # the TM/HM moves in item order, which may come in several runs of items
    firsts = [f + i for f, n in runs for i in range(n)]
    tms = struct.unpack_from(f"<{len(firsts)}H", r.arm9, at)
    assert names[firsts[0]] == "TM01" and moves[tms[1]] == "Dragon Claw", (names[firsts[0]], moves[tms[1]])
    for item, m in zip(firsts, tms):
        names[item] += " " + moves[m]
    S = r.narc(G["scripts"])
    give = {7000 + n: g for n, g in gives(S[G["balls"][0]], *G["balls"][1:]).items()}
    if isinstance(G["hidden"], tuple):  # Black: a script each, like the item balls
        give.update({8000 + n: g for n, g in gives(S[G["hidden"][0]], *G["hidden"][1:]).items()})
    for i in range(400 if isinstance(G["hidden"], int) else 0):  # records of item, count, range, ?, number (HeartGold's aren't in order)
        item, count, _, _, idx = struct.unpack_from("<HBBHH", r.arm9, G["hidden"] + 8 * i)
        if not (0 < item < len(names) and 0 < count < 100 and idx < 2000):
            break
        give[8000 + idx] = item, count
    assert names[17] == "Potion" and len(give) > 250, len(give)
    return give, names


def room(code):
    """A room's label and floor from its map code: C01PC0102 -> ('Pokémon Center', 2), T01R0201 -> ('House 2', 1).
    Only towns, cities and routes number their houses so; a cave's or a building's rooms are (None, 0)."""
    m = re.match(r"^([CTR])\d+(PC|FS|GYM|R)(\d\d)(\d\d)$", code)
    if not m:
        return None, 0
    label = {"PC": "Pokémon Center", "FS": "Poké Mart", "GYM": "Gym", "R": f"House {int(m.group(3))}"}[m.group(2)]
    return label, int(m.group(4))


def read(game, G):
    path = os.path.join(ROOT, "data-src", "roms", game + ".nds")
    assert hashlib.sha1(open(path, "rb").read()).hexdigest() == G["sha1"], f"{path} is not the {game} PokeMMO runs on"
    r = Rom(path)
    assert r.code == G["code"]
    if G.get("gen") == 5:  # zone headers in their own file; no map codes
        z = r.narc(G["zones"])[0]
        sd = r.file("wb_sound_data.sdat")  # its symbols: a list of the tunes' names, by tune number
        symb = struct.unpack_from("<I", sd, 0x10)[0]
        seqs = symb + struct.unpack_from("<I", sd, symb + 8)[0]

        def tune(k):
            o = struct.unpack_from("<I", sd, seqs + 4 + 4 * k)[0] if k < struct.unpack_from("<I", sd, seqs)[0] else 0
            return sd[symb + o:sd.index(b"\0", symb + o)].decode() if o else ""

        H = [dict(area=struct.unpack_from("<H", z, o + 2)[0], matrix=struct.unpack_from("<H", z, o + 4)[0],
                  events=struct.unpack_from("<H", z, o + 22)[0], name=z[o + 26],
                  label=G["tunes"].get(tune(struct.unpack_from("<H", z, o + 12)[0]))) for o in range(0, len(z), 48)]
        codes, names = [""] * len(H), text_bank5(r.narc(G["msg"][0])[G["msg"][1]])
    else:
        at, count = G["headers"]
        a, m, e, n = G["header"]
        H = [dict(area=r.arm9[o + a], matrix=struct.unpack_from("<H", r.arm9, o + m)[0], events=struct.unpack_from("<H", r.arm9, o + e)[0],
                  name=r.arm9[o + n]) for o in range(at, at + 24 * count, 24)]
        mn = r.file("fielddata/maptable/mapname.bin")
        codes = [mn[i:i + 16].rstrip(b"\0").decode() for i in range(0, len(mn), 16)]
        # the games write a Pokémon's name in capitals: SLOWPOKE Well, ROTOM's Room
        names = [re.sub(r"[A-Z]{5,}", lambda m: m.group().capitalize(), n) for n in text_bank(r.narc(G["msg"][0])[G["msg"][1]])]
        assert len(codes) == count
    assert all(names[k] == v for k, v in G["anchors"].items())
    assert room("C01PC0102") == ("Pokémon Center", 2) and room("D05R0101") == (None, 0)
    return r, H, codes, names


def zones(r, G, H, codes, names):
    """Every map a player can reach from the region's overworld: its matrix cells, warps, scripts, area and name."""
    gen = G.get("gen", 4)
    M = [matrix(b, gen) for b in r.narc(G["matrix"])]
    E = r.narc(G["events"])
    filler = lambda hid: hid >= len(H) or codes[hid] in ("EVERYWHERE", "NOTHING")  # Gen 5's is 0xFFFFFFFF
    L = r.narc(G["land"])
    rail_file, rail_of = G.get("rails", ("", {}))
    RL = r.narc(rail_file) if rail_of else []
    Z = {}
    for i, h in enumerate(H):
        w, hh, hdr, land = M[h["matrix"]] if h["matrix"] < len(M) else (0, 0, None, [])
        cells = [(c % w, c // w, land[c]) for c in range(w * hh) if land[c] != 0xFFFF and (hdr is None or hdr[c] == i)]
        if cells and codes[i] not in ("EVERYWHERE", "NOTHING", "UNION", *G.get("skip", ())):  # the overworld's filler, the link room
            # matrix: the one it lies in if that names each cell's map, so several maps lie side by side in it
            z = Z[i] = {"cells": cells, "outdoor": h["matrix"] == 0, "name": names[h["name"]], "code": codes[i],
                        "area": h["area"], "label": h.get("label"), "raw": E[h["events"]],
                        "matrix": h["matrix"] if hdr is not None else None}
            if i in rail_of:
                z["rails"], z["ground"] = rails(RL[rail_of[i]], RL[len(RL) // 2 + rail_of[i]]), {}
                # pieces without a grid ("NG") hold models that spill past them, and some rails leave their pieces east,
                # west or south: such a map is drawn whole, its ground the lowest rail. Others keep their pieces'
                # pictures, whose grounds the drawing tells
                ends = [rail_spot(line, f, side) for line in z["rails"] for f in (0, line[2]) for side in (-line[5], line[5])]
                wide, deep = ((max(c[k] for c in cells) + 1) * CHUNK * TILE for k in (0, 1))
                if any(L[c[2]][:2] == b"NG" for c in cells) or any(not (0 <= x <= wide and q <= deep) for x, _, q in ends):
                    z["ground"][None] = min(q[1] for line in z["rails"] for q in line[:2])
            z["warps"], z["scripts"] = events(z["raw"], gen, rail_spots(z) if "rails" in z else None)
            if gen == 4:  # an item's height, and a door's, is the ground's under it
                under = lambda x, y: land[y // CHUNK * w + x // CHUNK] if 0 <= x < w * CHUNK and 0 <= y < hh * CHUNK else 0xFFFF
                mid = lambda v: v % CHUNK * TILE + TILE // 2 - CHUNK * TILE // 2
                high = lambda x, y: terrain(L[under(x, y)], mid(x), mid(y)) if under(x, y) != 0xFFFF else None
                z["scripts"] = [(x, y, s, sp, high(x, y) if 7000 <= s < 9000 else None) for x, y, s, sp, _ in z["scripts"]]
                z["warps"] = [(x, y, dest, anchor, high(x, y)) for x, y, dest, anchor, _ in z["warps"]]
    if gen == 5:  # Black's area data: byte 6 is 0 for a room
        A = r.file(G["area"])
        for z in Z.values():
            z["indoor"] = A[10 * z["area"] + 6] == 0
    # another region's maps (HeartGold's Kanto) are left out, with the rooms named for its places (Saffron's station)
    away = {z["name"] for i, z in Z.items() if z["outdoor"] and not G["keep"](z["code"], z["cells"])}
    Z = {i: z for i, z in Z.items() if z["name"] not in away}
    beside = collections.defaultdict(list)  # rooms side by side in one matrix are walked between: the Great Marsh's areas
    for i, z in Z.items():
        if z["matrix"]:
            beside[z["matrix"]].append(i)
    # also: places no door leads to, which a script takes the player to
    reach, todo = set(), [i for i, z in Z.items() if z["outdoor"] or i in G.get("also", ())]
    while todo:
        i = todo.pop()
        if i not in reach:
            reach.add(i)
            todo += [w[2] for w in Z[i]["warps"] if w[2] in Z] + beside.get(Z[i]["matrix"], [])
    Z = {i: Z[i] for i in sorted(reach)}
    # a room's walkable tiles, in its matrix's tiles: its picture is cut to them (and its walls), as some rooms' models
    # carry big backdrops beyond them (an orange sky behind a HeartGold Pokémon Center)
    for z in Z.values():
        if not z["outdoor"]:
            walk = []
            for cx, cy, piece in z["cells"]:
                d = L[piece]
                side = CHUNK
                if gen == 5:  # Black: a container's first collision section, 8 bytes a tile, behaviour 1 is a wall
                    if d[:2] not in (b"WB", b"GC"):
                        continue
                    sec = struct.unpack_from("<I", d, 8)[0]
                    side = struct.unpack_from("<H", d, sec)[0]
                    blocked = [struct.unpack_from("<H", d, sec + 4 + 8 * t + 4)[0] == 1 for t in range(side * side)]
                    if side != CHUNK:  # one piece is 64 tiles a side, a map by itself (the way up to the League): drawn whole
                        assert len(z["cells"]) == 1 and struct.unpack_from("<HH", d, sec) == (side, side)
                        z["side"], z["view"] = side, (0, 0, side * TILE, side * TILE)
                else:  # Gen 4: a u16 a tile, bit 15 blocks
                    blocked = [v & 0x8000 for v in struct.unpack_from("<1024H", d, land_sizes(d)[3])]
                walk += [(cx * CHUNK + t % side, cy * CHUNK + t // side) for t in range(side * side) if not blocked[t]]
            if "rails" in z:  # and its rails, as wide as they are
                spot = rail_spots(z)
                walk += [spot(k, f, side) for k, line in enumerate(z["rails"]) for f in range(line[2] + 1) for side in (-line[5], line[5])]
            if walk:
                z["walk"] = (math.floor(min(x for x, y in walk)), math.floor(min(y for x, y in walk)),
                             math.ceil(max(x for x, y in walk)), math.ceil(max(y for x, y in walk)))
            if None in z.get("ground", ()):  # drawn whole: a tile around its rails, and the picture's TOP above them
                wx0, wy0, wx1, wy1 = z["walk"]
                z["view"] = ((wx0 - 1) * TILE, (wy0 - 1) * TILE, (wx1 - wx0 + 3) * TILE, (wy1 - wy0 + 3) * TILE)
            elif len(z["cells"]) > 1 and "view" not in z:
                # a room of several pieces is drawn whole too, against one ground: piece by piece, each against its
                # own, the pieces come out of step and a pit's floor is cut off at their seam (Twist Mountain). deep:
                # tiles drawn beyond its pieces, north and south, for ground that leans that far
                xs, ys, side = [c[0] for c in z["cells"]], [c[1] for c in z["cells"]], CHUNK * TILE
                z["deep"] = 8
                z["view"] = (min(xs) * side, min(ys) * side - z["deep"] * TILE, (max(xs) - min(xs) + 1) * side,
                             (max(ys) - min(ys) + 1) * side + 2 * z["deep"] * TILE)
    # what lies south of each outdoor map's cells, whoever owns it (the filler too, drawn with the map's own area):
    # its high ground leans north over the map's south edge (tools/nds_draw.py), which would otherwise show the void
    w, hh, hdr, land = M[0]
    for z in Z.values():
        if z["outdoor"]:
            mine = {(c[0], c[1]) for c in z["cells"]}
            z["below"] = sorted({(x, y + 1, land[(y + 1) * w + x], z["area"] if filler(hdr[(y + 1) * w + x]) else H[hdr[(y + 1) * w + x]]["area"])
                                 for x, y in mine if y + 1 < hh and (x, y + 1) not in mine and land[(y + 1) * w + x] != 0xFFFF})
    return Z


# ---------- drawing ----------
def land_sizes(d):
    """A map piece's (collision, buildings, model) sizes and where they start: HeartGold puts a block before them."""
    ps, bs, ms, _ = struct.unpack_from("<4I", d)
    base = 0x14 + struct.unpack_from("<H", d, 0x12)[0] if d[0x10:0x12] == b"\x34\x12" else 0x10
    return ps, bs, ms, base


def draw_pieces(r, G, Z, cache):
    """Draws every (map piece, area) the maps use from above, 512x640 PNG, into cache, and the maps drawn whole (those
    with a "view"). Returns {(land, area): path, ("map", zone): path}. A map drawn whole against the ground Blender
    picks, and a map with rails that keeps its pieces' pictures, get their grounds from the drawing, and their rails'
    doors and people placed by them."""
    path = lambda land, area: os.path.join(cache, f"{land}_{area}.png")
    mpath = lambda i: os.path.join(cache, "map{}_{}_{}_{}_{}.png".format(i, *Z[i]["view"]))
    for again in (False, True):
        whole = [i for i, z in Z.items() if "view" in z]
        want = sorted({(c[2], z["area"]) for i, z in Z.items() if i not in whole for c in z["cells"]} | {(b[2], b[3]) for z in Z.values() for b in z.get("below", [])})
        railed = [z for i, z in Z.items() if "rails" in z and i not in whole]
        # the ground of a piece with rails, or with an item or door whose height is known, is asked for where its drawing hasn't told
        grounds = {(c[2], z["area"]) for z in railed for c in z["cells"]}
        grounds |= {piece_under(Z, i, q[0], q[1]) for i, z in Z.items() if "ground" not in z and i not in whole
                    for q in z["scripts"] + z["warps"] if q[4] is not None} & set(want)
        todo = [k for k in want if not os.path.exists(path(*k))]
        ask = [k for k in sorted(grounds) if k not in todo and not os.path.exists(path(*k) + ".ground")]
        maps = [i for i in whole if not os.path.exists(mpath(i))]
        if not (todo or ask or maps):
            break
        assert not again, (todo, ask, maps)
        draw(r, G, Z, todo, maps, path, mpath, ask)
        for i in [i for i in maps if not os.path.exists(mpath(i)) and "deep" in Z[i]]:
            print(f"  not drawn whole, kept piece by piece: {i} {Z[i]['name']}", flush=True)
            del Z[i]["view"]
    for i in whole:
        if None not in Z[i].get("ground", ()):  # drawn against the ground Blender picked
            Z[i]["ground"] = {None: float(open(mpath(i) + ".ground").read())}
            if "rails" in Z[i]:
                Z[i]["warps"], Z[i]["scripts"] = events(Z[i]["raw"], 5, rail_spots(Z[i]))
    for z in railed:
        z["ground"] = {(c[0], c[1]): float(open(path(c[2], z["area"]) + ".ground").read()) for c in z["cells"]}
        z["warps"], z["scripts"] = events(z["raw"], 5, rail_spots(z))
    return {**{k: path(*k) for k in want}, **{("map", i): mpath(i) for i in whole}}


def draw(r, G, Z, todo, maps, path, mpath, ask=()):
    """Draws the map pieces todo [(land, area)] to path(land, area) and the whole maps [zone] to mpath(zone); of the
    pieces ask it only asks their ground (path(land, area) + ".ground"), leaving their pictures be."""
    os.makedirs(os.path.dirname(path(0, 0)), exist_ok=True)
    L = r.narc(G["land"])
    gen = G.get("gen", 4)
    # building texture set, map texture set (u16s), byte 6: 1 outdoors, 0 in a room (HeartGold, Black). Black's is a
    # file of 10-byte records
    A = [a[i:i + 10] for a in [r.file(G["area"])] for i in range(0, len(a), 10)] if gen == 5 else r.narc(G["area"])
    B, MT, BT = r.narc(G["bld"]), r.narc(G["maptex"]), r.narc(G["bldtex"])
    R = r.narc(G["rooms"]) if "rooms" in G else B  # HeartGold and Black keep rooms' furniture apart from towns' buildings
    RT = r.narc(G["roomtex"]) if "roomtex" in G else BT

    def pack(b):  # Black's building pack: n entries, the first half each starting with a building's id, then its models
        n = struct.unpack_from("<H", b, 2)[0]
        o = struct.unpack_from(f"<{n + 1}I", b, 4)
        return {struct.unpack_from("<H", b, o[k])[0]: b[o[n // 2 + k]:o[n // 2 + k + 1]] for k in range(n // 2)}

    packs = {}
    exe = apicula()
    with tempfile.TemporaryDirectory() as tmp:
        glb = {}

        def convert(key, model, texset, spare=None):  # one model -> one .glb (apicula names its files by the model's own name)
            if key not in glb:
                d = os.path.join(tmp, "-".join(map(str, key)))
                os.makedirs(d)
                open(os.path.join(d, "m.nsbmd"), "wb").write(model)
                open(os.path.join(d, "t.nsbtx"), "wb").write(texset)
                run = [exe, "convert", "m.nsbmd", "t.nsbtx", "-f", "glb", "-o", "out"]
                told = subprocess.run(run, cwd=d, check=True, capture_output=True)
                if spare and b"couldn't be found" in told.stdout + told.stderr:  # textures its own set lacks: the spare set's
                    open(os.path.join(d, "s.nsbtx"), "wb").write(spare)
                    shutil.rmtree(os.path.join(d, "out"))
                    subprocess.run(run[:3] + ["s.nsbtx"] + run[3:], cwd=d, check=True, capture_output=True)
                out = [f for f in os.listdir(os.path.join(d, "out")) if f.endswith(".glb")]
                assert len(out) == 1, (key, out)
                glb[key] = os.path.join(d, "out", out[0])
            return glb[key]

        # a room may be built of its town's outdoor textures (the shore beside P2 Laboratory, a hall in Eterna City):
        # what its own set lacks is looked for in the set of the outdoor map of its name
        outside = {z["name"]: struct.unpack_from("<2H", A[z["area"]])[1] for z in Z.values() if z["outdoor"]}
        town = {(c[2], z["area"]): outside[z["name"]] for z in Z.values() if not z["outdoor"] and z["name"] in outside for c in z["cells"]}

        def piece(land, area):  # a piece's model, and its buildings [model, x, y, z, yaw] from the piece's middle
            bld_set, tex_set = struct.unpack_from("<2H", A[area])
            room = "rooms" in G and A[area][6] == 0
            models, kind, btex = (R, "room", RT) if room else (B, "bld", BT)
            d = L[land]
            if gen == 5:  # a container: model (no textures), collision, then the building table (16 bytes each)
                n = struct.unpack_from("<H", d, 2)[0]
                o = struct.unpack_from(f"<{n + 1}I", d, 4)
                model, table = d[o[0]:o[1]], d[o[n - 1]:o[n]]
                ms = packs.setdefault((kind, bld_set), pack(models[bld_set]))
                blds = [(ms.get(struct.unpack_from(">H", table, 4 + 16 * k + 14)[0]), *struct.unpack_from("<3iH", table, 4 + 16 * k))
                        for k in range(struct.unpack_from("<I", table)[0])]
                blds = [(f"{kind}-{bld_set}-{hash(m)}", m, x, y, z, yaw) for m, x, y, z, yaw in blds if m and m[:4] == b"BMD0"]
            else:
                ps, bs, ms, base = land_sizes(d)
                model = d[base + ps + bs:base + ps + bs + ms]
                blds = [(mid, models[mid], x, y, z, 0) for mid, x, y, z in (struct.unpack_from("<I3i", d, base + ps + 48 * k) for k in range(bs // 48))
                        if mid < len(models) and models[mid][:4] == b"BMD0"]  # Gen 4's are all unrotated (checked 2026-12-09)
            return convert(("land", land, tex_set), model, MT[tex_set], MT[town[land, area]] if (land, area) in town else None), [
                [convert((kind, mid, bld_set), m, btex[bld_set]), x / 4096, y / 4096, z / 4096, yaw * 360 / 65536] for mid, m, x, y, z, yaw in blds]

        jobs = []
        for land, area in todo:
            chunk, blds = piece(land, area)
            jobs.append({"out": path(land, area), "chunk": chunk, "buildings": blds})
        for land, area in ask:
            jobs.append({"out": path(land, area), "chunk": piece(land, area)[0], "buildings": [], "ground only": True})
        side = CHUNK * TILE
        for i in maps:  # a whole map: its first piece with the others set around it, seen through its view
            (cx0, cy0, land), rest = Z[i]["cells"][0], Z[i]["cells"][1:]
            chunk, blds = piece(land, Z[i]["area"])
            others = []
            for cx, cy, land in rest:
                c, more = piece(land, Z[i]["area"])
                dx, dz = (cx - cx0) * side, (cy - cy0) * side
                others.append([c, dx, dz])
                blds += [[m, x + dx, y, z + dz, yaw] for m, x, y, z, yaw in more]
            x0, z0, w, h = Z[i]["view"]
            half = Z[i].get("side", CHUNK) * TILE // 2  # a model is centred on its piece
            jobs.append({"out": mpath(i), "chunk": chunk, "pieces": others, "buildings": blds, "ground": Z[i].get("ground", {}).get(None),
                         "view": [x0 - cx0 * side - half, z0 - cy0 * side - half, w, h]})
        jf = os.path.join(tmp, "jobs.json")
        json.dump(jobs, open(jf, "w"))
        print(f"  drawing {len(jobs) - len(ask)} map pieces in Blender, asking the ground of {len(ask)}…", flush=True)
        subprocess.run([BLENDER, "-b", "--factory-startup", "-P", os.path.join(ROOT, "tools", "nds_draw.py"), "--", jf],
                       check=True, capture_output=True)  # one Blender, one job at a time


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


def build(G, Z, pieces, give, names):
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
    if G.get("gen") == 5:  # Black: a room is told by its tune, else a town's or route's is a "Room"; caves and streets
        # (Castelia City is off the overworld: its streets are outdoors, its rooms a town's) keep their numbered parts
        town = lambda z: z["name"] in towns or z["name"].endswith((" City", " Town"))
        labels = {i: Z[i]["label"] or ("Room" if town(Z[i]) and Z[i]["indoor"] else None) for i in labels}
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
    ground = {(Z[u["zone"]]["matrix"], c[0], c[1]): n for n, u in enumerate(units) if Z[u["zone"]]["matrix"] is not None for c in u["cells"]}

    def unit(zone, x, y):  # the map a zone's tile is on: it may be a neighbour's in its matrix (a hidden item two routes list)
        c = (x // CHUNK, y // CHUNK)
        n = where.get((zone, *c), ground.get((Z[zone]["matrix"], *c)))
        return next(n for n, u in enumerate(units) if u["zone"] == zone) if n is None else n

    def lift(i, x, y, high):
        """How many pixels north of its tile a thing that high is drawn: the pictures lean (tools/nds_draw.py). None where
        the height, or the ground of the piece's picture, isn't known."""
        ground = Z[i]["ground"].get((x // CHUNK, y // CHUNK), Z[i]["ground"].get(None)) if "ground" in Z[i] else None
        told = pieces.get(piece_under(Z, i, x, y), "") + ".ground"
        if ground is None and os.path.exists(told):
            ground = float(open(told).read())
        return None if high is None or ground is None else round(LEAN * (high - ground))

    maps, imgs, crops, seen = [], [], [], {}
    with tempfile.TemporaryDirectory() as tmp:
        for n, u in enumerate(units):
            z = Z[u["zone"]]
            x0, y0 = min(c[0] for c in u["cells"]), min(c[1] for c in u["cells"])
            w = (max(c[0] for c in u["cells"]) - x0 + 1) * CHUNK * TILE
            h = (max(c[1] for c in u["cells"]) - y0 + 1) * CHUNK * TILE
            # each piece's picture is TOP px taller than the piece (what leans north past it): laid north to south, so a
            # piece's leaning trees cover the one behind it, on a canvas TOP px taller than the map
            ox, oy = x0 * CHUNK * TILE, y0 * CHUNK * TILE  # the picture's north-west corner, in matrix pixels
            args = ["-size", f"{w}x{h + TOP}", "xc:none"]
            mine = {(c[0], c[1]) for c in u["cells"]}
            south = {(c[0], c[1]): (c[2], z["area"]) for c in z["cells"]} | {(b[0], b[1]): (b[2], b[3]) for b in z.get("below", [])}
            lay = [(cx, cy, land, z["area"]) for cx, cy, land in u["cells"]]
            lay += [(x, y + 1, *south[(x, y + 1)]) for x, y in mine if z["outdoor"] and (x, y + 1) not in mine and (x, y + 1) in south]
            png = os.path.join(tmp, f"{n}.png")
            if "view" in z:  # drawn whole
                ox, oy, w, h = z["view"]
                shutil.copy(pieces[("map", u["zone"])], png)
            else:
                for cx, cy, land, area in sorted(lay, key=lambda c: (c[1], c[0])):  # the pieces south of it: only their lean shows
                    args += [pieces[(land, area)], "-geometry", f"+{(cx - x0) * CHUNK * TILE}+{(cy - y0) * CHUNK * TILE}", "-composite"]
                magick(*args, png)
            cx, cy = 0, TOP
            if not z["outdoor"]:  # a room fills a corner of its piece: keep just the room, cut on whole tiles
                bw, bh, bx, by = map(int, re.match(r"(\d+)x(\d+)\+(\d+)\+(\d+)", magick(png, "-format", "%@", "info:")).groups())
                if "walk" in z:  # no further than a tile around the walkable tiles, and 4 above them for the walls
                    wx0, wy0, wx1, wy1 = z["walk"]
                    # a room drawn whole also keeps what its doors' and items' ground leans north or south of them
                    lean = [lift(u["zone"], q[0], q[1], q[4]) or 0 for q in z["warps"] + z["scripts"] if q[0] is not None] if "deep" in z else [0]
                    north, south = (-(-max([0] + [k * v for v in lean]) // TILE) * TILE for k in (1, -1))
                    lo_x, lo_y = (wx0 - 1) * TILE - ox, TOP + (wy0 - 4) * TILE - north - oy
                    hi_x, hi_y = (wx1 + 2) * TILE - ox, TOP + (wy1 + 2) * TILE + south - oy
                    nx, ny = max(bx, lo_x), max(by, lo_y)
                    bw, bh, bx, by = min(bx + bw, hi_x) - nx, min(by + bh, hi_y) - ny, nx, ny
                # but never without its doors and items, where they are drawn: some stand on wall tiles, or where
                # Black's first grid layer has no floor
                keep = [q[:2] for q in z["warps"] if q[0] is not None]  # a door's tile; its pin is held inside the picture
                keep += [(q[0], q[1] - (lift(u["zone"], *q[:2], q[4]) or 0) / TILE) for q in z["scripts"] if 7000 <= q[2] < 9000 and q[0] is not None]
                if keep:
                    kx0, ky0 = (math.floor(min(q[k] for q in keep)) for k in (0, 1))
                    kx1, ky1 = (math.ceil(max(q[k] for q in keep)) for k in (0, 1))
                    x1, y1 = max(bx + bw, min(w, (kx1 + 1) * TILE - ox)), max(by + bh, min(h + TOP, TOP + (ky1 + 1) * TILE - oy))
                    bx, by = max(0, min(bx, kx0 * TILE - ox)), max(0, min(by, TOP + ky0 * TILE - oy))
                    bw, bh = x1 - bx, y1 - by
                cx, cy = bx // TILE * TILE, TOP + (by - TOP) // TILE * TILE  # the tile grid starts at TOP
                w, h = -(-(bx + bw - cx) // TILE) * TILE, -(-(by + bh - cy) // TILE) * TILE
            # opaque, on black like the games' void: the app decodes Atlas pictures without transparency
            magick(png, "-crop", f"{w}x{h}+{cx}+{cy}", "+repage", "-background", "black", "-flatten", png)
            crops.append((ox + cx, oy + cy - TOP))  # the picture's corner, in matrix pixels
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
                e["world"], e["region"] = [x0 * CHUNK * TILE, y0 * CHUNK * TILE], G["region"]
            maps.append(e)
    at = lambda n, x, y: [round(x * TILE) + TILE // 2 - crops[n][0], round(y * TILE) + TILE // 2 - crops[n][1]]
    def door(i, x, y, high):
        """(map, x, y, pixels moved) of a door's pin: on its tile's map, where its ground is drawn (see lift), and no
        further than the picture's edge (a door 750 units up the League's stair would be drawn far above it)."""
        n = unit(i, x, y)
        px, py = at(n, x, y)
        v = lift(i, x, y, high) or 0
        if abs(v) < TILE // 2:  # a doormat a step off the ground the picture was drawn against: not a move worth making
            v = 0
        edge = min(max(py - v, TILE // 2), maps[n]["h"] - TILE // 2) if v else py
        return n, px, edge, v, edge != py - v

    doors = []  # how far each door's pin moved for its height
    for i, z in Z.items():
        for x, y, dest, anchor, high in z["warps"]:
            if dest not in Z or x is None:  # on a rail no file was found for: no pin, and its room is listed apart
                continue
            n, px, py, v, held = door(i, x, y, high)
            pins = maps[n]["pins"]
            dw = Z[dest]["warps"]
            lands = anchor < len(dw) and dw[anchor][0] is not None
            to = list(door(dest, dw[anchor][0], dw[anchor][1], dw[anchor][4])[:3]) if lands else [unit(dest, 0, 0)]
            if any(p[4][0] == to[0] and abs(p[1] - px) + abs(p[2] - py) <= 2 * TILE for p in pins):
                continue  # a two-tile doorway is one entrance
            doors.append((abs(v), held))
            pins.append(["warp", px, py, title(to[0]), to, "Entrance"])
    used, lifts, once, cut = {}, [], set(), 0  # the items the pins name: key -> name
    for i, z in Z.items():
        for x, y, script, sprite, high in z["scripts"]:
            # an item ball is a person, whatever it looks like (Black's in tall grass are no ball), a hidden item is none
            ball, hidden = 7000 <= script < 8000 and sprite is not None, 8000 <= script < 9000 and sprite is None
            if (ball or hidden) and script in give and x is not None:
                item, count = give[script]
                key = key_of(names[item].split()[0] if names[item].startswith(("TM", "HM")) else names[item])
                used[key] = names[item]
                if (i, x, y, script) in once:  # Black lists some hidden items twice on one tile, at two heights
                    continue
                once.add((i, x, y, script))
                lifts.append(lift(i, x, y, high))
                # raised ground at a map's north edge is drawn on the map north of it: the pin goes where it is drawn
                n = unit(i, x, y - (lifts[-1] or 0) / TILE)
                px, py = at(n, x, y)
                if lifts[-1]:  # ground that leans past a picture's edge with no map there is drawn nowhere: the pin stays at the edge
                    edge = min(max(py - lifts[-1], TILE // 2), maps[n]["h"] - TILE // 2)
                    cut += edge != py - lifts[-1]
                    py = edge
                pin = ["item", px, py, key, [], "g" if ball else "h", f"×{count}" if count > 1 else ""]
                if pin not in maps[n]["pins"]:  # two routes may list one hidden item
                    maps[n]["pins"].append(pin)
    # links: maps (and parts of one) whose cells touch in a matrix: outdoors, and the Great Marsh's areas
    for (mtx, x, y), a in ground.items():
        for d, (dx, dy) in (("North", (0, -1)), ("South", (0, 1)), ("West", (-1, 0)), ("East", (1, 0))):
            b = ground.get((mtx, x + dx, y + dy))
            if b is not None and b != a and not any(l[2] == [b] for l in maps[a]["links"]):
                maps[a]["links"].append([d, title(b), [b]])
    moved = [abs(v) for v in lifts if v]
    print(f"  items: {len(lifts)}; set by their height {len(lifts) - lifts.count(None)}, of them moved {len(moved)} "
          f"({sum(v > TILE for v in moved)} by more than a tile, {sum(v > 2 * TILE for v in moved)} by more than two, "
          f"{sum(v > 4 * TILE for v in moved)} by more than four, at most {max(moved, default=0)} px; {cut} held at their picture's edge); "
          f"height or ground not known {lifts.count(None)}")
    print(f"  doors: {len(doors)}; moved for their height {sum(v > 0 for v, _ in doors)} ({sum(v > TILE for v, _ in doors)} by more than a tile, "
          f"{sum(v > 2 * TILE for v, _ in doors)} by more than two, {sum(v > 4 * TILE for v, _ in doors)} by more than four; "
          f"{sum(held for _, held in doors)} held at their picture's edge)")
    reached = {p[4][0] for e in maps for p in e["pins"] if p[0] == "warp"} | {e["id"] for e in maps if "world" in e or e["links"]}
    return {"maps": maps, "trainers": [], "portraits": [], "other": [e["id"] for e in maps if e["id"] not in reached]}, imgs, used


def check(game, ad):
    """Spot checks against the games (Bulbapedia for the items)."""
    pin = lambda key: next(m for m in ad["maps"] if m["key"] == key)
    inside = lambda m, x, y: 0 <= x < m["w"] and 0 <= y < m["h"]
    out = [(m["name"], m.get("roomLabel"), p) for m in ad["maps"] for p in m["pins"] if not inside(m, p[1], p[2])
           or p[0] == "warp" and len(p[4]) == 3 and not inside(ad["maps"][p[4][0]], *p[4][1:])]
    assert not out, out  # nothing pinned outside its picture, no door landing outside the map it leads to
    if game == "platinum":
        tw = pin("T01")
        assert tw["name"] == "Twinleaf Town" and tw["w"] == tw["h"] == 512 and sum(p[0] == "warp" for p in tw["pins"]) == 4, tw
        # Twinleaf's Odd Keystone is hidden in a tree on the pond's left side (tile 11, 29)
        assert ["item", 11 * TILE + 8, 29 * TILE + 8, "odd-keystone", [], "h", ""] in tw["pins"], tw["pins"]
        assert any(l[1] == "Route 201" and l[0] == "North" for l in tw["links"]), tw["links"]
        # the Great Marsh's six areas lie side by side, joined by no door: each links to its neighbours
        # Eterna Gym is its one flower-clock room, with its way out to the city (see skip)
        gym = [m for m in ad["maps"] if m["key"].startswith("C04GYM")]
        assert [m["key"] for m in gym] == ["C04GYM0101"] and [p[3] for p in gym[0]["pins"] if p[0] == "warp"] == ["Eterna City · South"], gym
        gm = [m for m in ad["maps"] if m["name"] == "Great Marsh"]
        assert len(gm) == 6 and all(m["links"] for m in gm), [m["links"] for m in gm]
    elif game == "black":
        nu = next(m for m in ad["maps"] if m["name"] == "Nuvema Town" and "world" in m)
        assert nu["region"] == "Unova" and sum(p[0] == "warp" for p in nu["pins"]) >= 3, nu
        st = next(m for m in ad["maps"] if m["name"] == "Striaton City" and "world" in m)
        # Bulbapedia: Striaton's item balls are an X Speed (by the south fence) and a Great Ball (in the garden)
        assert {p[3] for p in st["pins"] if p[0] == "item"} >= {"x-speed", "great-ball"}, st["pins"]
        # its hidden items: a BalmMushroom in a tree left of the way to Route 3, a Zinc right of it, past the pond
        hid = lambda e: sorted(p[3:0:-1] for p in e["pins"] if p[0] == "item" and p[5] == "h")
        assert [h[0] for h in hid(st)] == ["balmmushroom", "zinc"] and hid(st)[0][2] < hid(st)[1][2], hid(st)
        # Route 3's hidden Rare Candy lies in one of two spots, and its Ultra Ball is the Dreamyard's too (one script)
        r3 = [h[0] for m in ad["maps"] if m["name"] == "Route 3" for h in hid(m)]
        assert sorted(r3) == ["rare-candy", "rare-candy", "ultra-ball"], r3
        assert sum(p[0] == "item" and p[5] == "h" for m in ad["maps"] for p in m["pins"]) == 147
        # an item ball in tall grass looks like grass, not a ball: Bulbapedia's Dawn Stone "in the dark grass" of Route 10
        assert any(p[3] == "dawn-stone" and p[5] == "g" for m in ad["maps"] if m["name"] == "Route 10" for p in m["pins"])
        rooms = collections.Counter(m.get("roomLabel") for m in ad["maps"] if m["name"] == "Striaton City")
        assert rooms["Pokémon Center"] == rooms["Gym"] == 1 and rooms["Room (7)"] == 1 and len(rooms) == 10, rooms
        ca = collections.Counter((m.get("roomLabel") or "").split()[0] for m in ad["maps"] if m["name"] == "Castelia City")
        assert ca == {"Part": 12, "Room": 18, "Gym": 1, "Pokémon": 1}, ca  # 12 streets and piers; 8 rooms up lifts
        # places no door leads to: the League's 11 maps and N's Castle's 15
        names = collections.Counter(m["name"] for m in ad["maps"])
        assert names["Pokémon League"] == 11 and names["N's Castle"] == 15, names
    else:
        nb = pin("T20")
        assert nb["name"] == "New Bark Town" and nb["region"] == "Johto", nb
        # HeartGold's hidden Potion where Silver stood, by Elm's Lab (tile 10, 7)
        assert ["item", 10 * TILE + 8, 7 * TILE + 8, "potion", [], "h", ""] in nb["pins"], nb["pins"]
        assert not any(m["name"] in ("Pallet Town", "Saffron City", "Indigo Plateau") for m in ad["maps"])


def main(args):
    for game in args or GAMES:
        G = GAMES[game]
        r, H, codes, names = read(game, G)
        Z = zones(r, G, H, codes, names)
        print(f"{game}: {len(Z)} maps reachable, {sum(z['outdoor'] for z in Z.values())} outdoors", flush=True)
        ad, imgs, used = build(G, Z, draw_pieces(r, G, Z, os.path.join(OUT, "cache", game)), *item_table(r, G))
        check(game, ad)
        os.makedirs(OUT, exist_ok=True)
        json.dump({"ATLASDATA": ad, "ATLASIMGS": imgs, "ITEMS": [{"k": k, "n": n} for k, n in sorted(used.items())]},
                  open(os.path.join(OUT, game + ".json"), "w"))
        print(f"{len(ad['maps'])} maps, {sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures -> {OUT}/{game}.json")


if __name__ == "__main__":
    import sys
    main(sys.argv[1:])
