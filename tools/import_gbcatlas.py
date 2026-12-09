#!/usr/bin/env python3
"""Draws the Atlas for a Game Boy Color ROMDocs guide whose page has none, from the game's own ROM.

  python3 tools/import_gbcatlas.py silver-mirror         # data-src/roms/romdocs/silvermirror.gbc -> data-src/romatlas/silver-mirror.json
  python3 tools/import_gbcatlas.py crystal-inheritance   # data-src/roms/romdocs/ci.gbc
  python3 tools/import_gbcatlas.py --all

It writes what tools/import_romatlas.py writes for the Game Boy Advance guides (import_romdocs.import_atlas takes the
file when the page has no atlas): ATLASDATA in import_frrom.build_atlas's shape, and the map pictures. Maps are drawn
at 1x (8-px tiles, 32-px blocks) by day, pins sit on 16-px steps, as tools/pc_atlas.py draws Polished Crystal from its
source. Here everything is read from the ROM, which the hacks rebuilt from the disassemblies, so their tables moved:

- Data tables are found by their shape (the map group table, tilesets, landmarks, wild tables, trainer parties) and by
  names in them (item and Pokémon names); the palette tables by the code that reads them (LoadMapPals,
  LoadSpecialMapPalette, LoadMapGroupRoof), matched with its operands left open.
- Two engines: Crystal's (pret pokecrystal, data-src/pokecrystal: git clone --depth 1 https://github.com/pret/pokecrystal,
  then make there with RGBDS: its build names the rooms a hack kept and checks the LZ reader) and Polished Crystal's
  (data-src/polishedcrystal: its charmap and script commands), whose maps, tilesets, palettes and text differ (ENGINES).
- A map is named by its landmark, matched to the guide's areas. Where several of the guide's areas share a landmark
  ("Seafoam Islands 1F", "Cerulean Cave B1F") or an area splits its tables by floor ("1F", "B1F"), the map's own wild
  Pokémon pick the area and floor that list the same species.
"""
import base64, json, os, re, struct, subprocess, sys, tempfile

import import_frrom as F
import import_romdocs as R

ROOT = F.ROOT
ROMS = os.path.join(ROOT, "data-src", "roms", "romdocs")
OUT = os.path.join(ROOT, "data-src", "romatlas")
BLOCK, STEP = 32, 16
GAMES = {
    # areas: the guide's areas no map is named for, on the maps whose own grass tables are theirs (R.alias_areas()):
    # Dark Cave's Violet entrance (doors to Routes 31 and 46), the Mansion's three floors that share the 1F-3F table
    # (26.103 by Cinnabar's door; 26.106 is B1F, with Ditto and Magmar), Mt. Mortar's 20x18 outside cave (no Slugma)
    # and the contest's copy of the National Park (pokecrystal's NATIONAL_PARK_BUG_CONTEST, no wild table of its own)
    # portraits: its trainer classes' pictures (picture n is class n's: 1 Falkner, 20 the Leader Giovanni, checked by eye)
    "silver-mirror": {"rom": "silvermirror.gbc", "engine": "crystal", "portraits": True,
                      "areas": {"Dark Cave (Route 31+46)": ["26.60"], "Mount Mortar Outside": ["26.46"], "Bug Catching Contest": ["26.8"],
                                "Pokémon Mansion": {"26.103": "", "26.104": "1F, 2F, 3F", "26.105": "1F, 2F, 3F"}}},
    # src: the hack's own source, for its charmap and script commands (git clone --depth 1 --filter=blob:none --sparse
    # https://github.com/dwg-and-dogs/PLC_Polished data-src/crystal-inheritance, then sparse-checkout set --no-cone
    # '/constants/*' '/macros/*' '/charmap.asm'): it's on an older Polished Crystal than data-src/polishedcrystal
    # portraits: TrainerPicPointers (3 bytes a class from 1, LZ pictures in their own banks) and TrainerPalettes (4 bytes
    # a class from 0), found by the hack's source (sparse-checkout add '/data/trainers/*.asm' '/gfx/trainers/*.pal'):
    # all 152 palettes there are the ROM's bytes, and its 151 pictures the table's
    "crystal-inheritance": {"rom": "ci.gbc", "engine": "polished", "src": "crystal-inheritance",
                            "portraits": {"pics": 0xBB2F, "pals": 0xA1FC}},
}
DIRS = [(8, "North"), (4, "South"), (2, "West"), (1, "East")]  # connection flags, in the order the connections follow


def charmap(path):
    """{byte: text} from a disassembly's constants/charmap.asm (its first meaning of each byte)."""
    out = {}
    for m in re.finditer(r'^\s*charmap\s+"([^"]*)",\s*\$([0-9a-fA-F]{2})', open(path, encoding="utf-8").read(), re.M):
        out.setdefault(int(m.group(2), 16), m.group(1))
    return out


class Gbc:
    def __init__(self, path, chars):
        self.d = open(path, "rb").read()
        self.chars = chars
        self.enc = {}
        for b, t in chars.items():
            self.enc.setdefault(t, b)
        self.end = self.enc["@"]
        self.end_b = bytes([self.end])
        self.ngrams = {}  # Polished Crystal's: bytes that stand for common letter groups (find_ngrams())

    def at(self, bank, addr):
        return addr if addr < 0x4000 else bank * 0x4000 + addr - 0x4000

    def u16(self, o):
        return struct.unpack_from("<H", self.d, o)[0]

    def text(self, o, limit=40):
        """Game text up to its "@" (Crystal's $50, Polished Crystal's $53), with control codes read as spaces."""
        out = []
        for b in self.d[o:o + limit]:
            if b == self.end:
                break
            if b in self.ngrams:
                out.append(self.ngrams[b])
                continue
            t = {"#": "POKé", "#mon": "POKéMON"}.get(self.chars.get(b, ""), self.chars.get(b, ""))
            out.append(" " if t.startswith("<") and t not in ("<PK>", "<MN>", "<PKMN>") or b < 0x60 and not t else
                       {"<PK>": "PK", "<MN>": "MN", "<PKMN>": "PKMN"}.get(t, t))
        return re.sub(r"\s+", " ", "".join(out)).strip()

    def encode(self, s):
        return bytes(self.enc[c] for c in s)

    def lz(self, o):
        """pret's LZ (home/decompress.asm): literal, repeated byte, alternating bytes, zeros, and copies of earlier
        output forwards, bit-reversed or backwards, from an offset back (bit 7 set) or from the start."""
        out, i = bytearray(), o
        while self.d[i] != 0xFF:
            b = self.d[i]
            i += 1
            cmd, n = b >> 5, (b & 0x1F) + 1
            if cmd == 7:
                cmd, n = (b >> 2) & 7, ((b & 3) << 8 | self.d[i]) + 1
                i += 1
            if cmd == 0:
                out += self.d[i:i + n]
                i += n
            elif cmd == 1:
                out += bytes([self.d[i]]) * n
                i += 1
            elif cmd == 2:
                out += bytes(self.d[i + k % 2] for k in range(n))
                i += 2
            elif cmd == 3:
                out += bytes(n)
            else:
                if self.d[i] & 0x80:
                    src = len(out) - (self.d[i] & 0x7F) - 1
                    i += 1
                else:
                    src = self.d[i] << 8 | self.d[i + 1]
                    i += 2
                for k in range(n):
                    if cmd == 4:
                        out.append(out[src + k])
                    elif cmd == 5:
                        out.append(int(f"{out[src + k]:08b}"[::-1], 2))
                    else:
                        out.append(out[src - k])
        return bytes(out)

    def colours(self, o, n=4):
        """n RGB555 colours at o as (r, g, b) bytes."""
        return [bytes(((v >> s) & 31) * 255 // 31 for s in (0, 5, 10)) for v in struct.unpack_from(f"<{n}H", self.d, o)]


def find_ngrams(r):
    """Polished Crystal's text n-grams: a list of short strings ("e ", " t", "ou"...), each ended by "@", standing for
    the bytes from some code on. The code is where "Falkner" ("Falk" + "ne" + "r") puts "ne"."""
    m = re.search(rb"(?:[\x7f-\xb9\xe0-\xff]{1,7}" + re.escape(r.end_b) + rb"){30,}", r.d)
    if not m:
        return {}
    grams, o = [], m.start()
    one = re.compile(rb"[\x7f-\xff]{1,7}" + re.escape(r.end_b))  # on past the start: later ones hold "'s" ("t's")
    while one.match(r.d, o):
        e = r.d.find(r.end_b, o)
        grams.append("".join(r.chars.get(b, "") for b in r.d[o:e]))
        o = e + 1
    f = re.search(re.escape(r.encode("Falk")) + rb"(.)" + re.escape(r.encode("r@")), r.d, re.S)
    if not f or "ne" not in grams:
        return {}
    start = f.group(1)[0] - grams.index("ne")
    return {start + i: g for i, g in enumerate(grams)}


def find_tilesets(r):
    """(Tilesets, its entry size, its bank) through LoadMapTileset (ld hl, Tilesets / ld bc, TILESET_LENGTH / ld a,
    [wMapTileset] / call AddNTimes / ld de, wTilesetBank / ld bc, TILESET_LENGTH / ld a, BANK(Tilesets) / call
    FarCopyBytes), or (None, 15, None) if the home bank has no such code."""
    m = re.search(rb"\xe5\xc5\x21(..)\x01([\x0e\x0f])\x00\xfa..\xcd..\x11..\x01\2\x00\x3e(.)\xcd", r.d[:0x4000], re.S)
    return (r.at(m.group(3)[0], r.u16(m.start(1))), m.group(2)[0], m.group(3)[0]) if m else (None, 15, None)


def code_site(r, pattern):
    """Where a function's code is (its operands left open in the pattern): (bank, match)."""
    m = re.search(pattern, r.d, re.S)
    assert m, f"no code like {pattern[:40]!r}"
    return m.start() // 0x4000, m


# ---------- the tables, found by their shape ----------

def find_map_groups(r, entry_ok):
    """MapGroupPointers: the longest list of in-bank pointers to lists of map entries."""
    best = (0, None)
    for bank in range(1, len(r.d) // 0x4000):
        for o in range(bank * 0x4000, bank * 0x4000 + 0x3F00, 2):
            k = 0
            while 0x4000 <= r.u16(o + 2 * k) < 0x8000 and entry_ok(r.at(bank, r.u16(o + 2 * k))):
                k += 1
            if k >= 20:
                best = max(best, (k, o))
                break
    assert best[1], "no map groups"
    return best[1] // 0x4000, best[1], best[0]


def find_names(r, first, second, fixed=None, index=1):
    """A names table from two names in a row: (start of the second name's entry... ) as an offset list, index 1 = first.
    fixed: names padded to that size (PokemonNames); else one after another, each ended by "@"."""
    for first, second in ((first, second), (first.title(), second.title())):  # Polished Crystal: "Master Ball"
        f = names_from(r, first, second, fixed, index)
        if f:
            return f
    if r.ngrams and not fixed:  # its letter groups as single bytes (Crystal Inheritance's "Leader": L, ea, d, er, @)
        first, second = first.title(), second.title()
        for m in re.finditer(re.escape(r.encode(first[0])), r.d):
            o = m.start()
            if r.d[o - 1] == r.end and r.text(o, 24) == first and r.text(r.d.find(r.end_b, o) + 1, 24) == second:
                return names_from(r, first, second, fixed, index, o)
    return None


def names_from(r, first, second, fixed, index, at=None):
    a, b = r.encode(first + "@"), r.encode(second + "@")
    for o in [at] if at is not None else (m.start() for m in re.finditer(re.escape(a), r.d)):
        if at is not None or fixed and r.d[o + fixed:o + fixed + len(b)] == b or not fixed and r.d[o + len(a):o + len(a) + len(b)] == b:
            if fixed:
                if index is None:  # back to the table's start, entry 0 ("?????"), where ids aren't known names
                    index, q = 0, r.enc.get("?")
                    while 0x80 <= r.d[o - fixed * (index + 1)] <= 0xB9 or r.d[o - fixed * (index + 1)] == q:
                        index += 1
                return lambda i, o=o, index=index: r.text(o + fixed * (i - index), fixed) if i >= 1 else ""
            starts = [o]
            while len(starts) < 600:
                e = r.d.find(r.end_b, starts[-1], starts[-1] + 40)
                if e < 0:
                    break
                starts.append(e + 1)
            return lambda i: r.text(starts[i - index]) if 0 <= i - index < len(starts) else ""
    return None


def find_wild(r, maps):
    """{map: species ids} from the grass and water tables: records of a map's group and number, encounter rates and
    slots (a level and a species, and in Polished Crystal a form byte), each table ended by 0xFF. Crystal's grass
    records are 47 bytes (3 rates, 3 times x 7 slots), its water ones 9 (a rate, 3 slots); hacks change them (Silver
    Mirror: 45, 2 x 10 slots; Crystal Inheritance: 68 and 12, 3-byte slots), so each shape is tried and the one
    naming most maps is taken, for grass and for water."""
    def run(o, size, rates, step):
        k = 0
        while o + size * (k + 1) < len(r.d):
            e = o + size * k
            body = r.d[e + 2 + rates:e + size]
            if (r.d[e], r.d[e + 1]) not in maps or not all(1 <= body[j] <= 100 and body[j + 1] for j in range(0, len(body), step)):
                break
            k += 1
        return k

    def scan(size, rates, step):
        found, o = {}, 0
        while o < len(r.d) - size:
            k = run(o, size, rates, step) if 0 < r.d[o] < 0x40 else 0
            if k >= 8 and r.d[o + size * k] == 0xFF:
                for j in range(k):
                    e = o + size * j
                    found.setdefault((r.d[e], r.d[e + 1]), set()).update(r.d[e + 2 + rates + 1:e + size:step])
                o += size * k
            else:
                o += 1
        return found
    out = {}
    for shapes in ([(47, 3, 2), (45, 3, 2), (62, 4, 2), (68, 3, 3)], [(9, 1, 2), (11, 1, 2), (12, 1, 3)]):
        best = max((scan(*sh) for sh in shapes), key=len)
        for c, sp in best.items():
            out.setdefault(c, set()).update(sp)
    return out


# ---------- the engines ----------

def crystal(r, ctx):
    """Crystal's maps: map entries of 9 bytes, attributes, events, Tilesets (15 bytes: GFX, Meta, Coll, Anim, -,
    PalMap) and LoadMapPals' environment colours, special tileset palettes and per-group roof tiles and colours."""
    entry_ok = lambda e: 1 <= r.d[e] < 0x80 and 0 < r.d[e + 1] < 0x40 and 1 <= r.d[e + 2] <= 7 and 0x4000 <= r.u16(e + 3) < 0x8000
    bank, base, ngroups = find_map_groups(r, entry_ok)
    maps = {}
    for g in range(ngroups):
        lst = r.at(bank, r.u16(base + 2 * g))
        nxt = sorted(r.at(bank, r.u16(base + 2 * j)) for j in range(ngroups))
        end = next((x for x in nxt if x > lst), lst + 9 * 128)
        for n in range((end - lst) // 9):
            e = lst + 9 * n
            if not entry_ok(e):
                break
            a = r.at(r.d[e], r.u16(e + 3))
            h, w = r.d[a + 1], r.d[a + 2]
            sb = r.d[a + 6]
            m = {"tileset": r.d[e + 1], "env": r.d[e + 2], "lm": r.d[e + 5], "tod": {2: 2, 3: 0, 4: 3}.get(r.d[e + 7] & 15, 1),
                 "w": w, "h": h, "blocks": r.at(r.d[a + 3], r.u16(a + 4)), "conns": []}
            flags, c = r.d[a + 11], a + 12
            for bit, d in DIRS:
                if flags & bit:
                    y, x = struct.unpack_from("<bb", r.d, c + 8)  # the window's start: -2 x the offset in blocks
                    m["conns"].append((d, (r.d[c], r.d[c + 1]), -(x // 2) if d in ("North", "South") else -(y // 2)))
                    c += 12
            ev = r.at(sb, r.u16(a + 9)) + 2
            m["warps"] = [(r.d[ev + 1 + 5 * i + 1], r.d[ev + 1 + 5 * i], r.d[ev + 1 + 5 * i + 2], (r.d[ev + 1 + 5 * i + 3], r.d[ev + 1 + 5 * i + 4]))
                          for i in range(r.d[ev])]
            ev += 1 + 5 * r.d[ev]
            m["coords"] = [(r.d[ev + 1 + 8 * i + 2], r.d[ev + 1 + 8 * i + 1], r.at(sb, r.u16(ev + 1 + 8 * i + 4)))
                           for i in range(r.d[ev])]  # coord_event: scene, y, x, 0, dw script, 0, 0
            ev += 1 + 8 * r.d[ev]
            m["bgs"] = [(r.d[ev + 1 + 5 * i + 1], r.d[ev + 1 + 5 * i], r.d[ev + 1 + 5 * i + 2], r.at(sb, r.u16(ev + 1 + 5 * i + 3)))
                        for i in range(r.d[ev])]
            ev += 1 + 5 * r.d[ev]
            m["objects"] = [(r.d[o + 2] - 4, r.d[o + 1] - 4, r.d[o + 7] & 15, r.at(sb, r.u16(o + 9)))
                            for o in (ev + 1 + 13 * i for i in range(r.d[ev]))]
            m["script_bank"], m["fish"], m["scripts"] = sb, r.d[e + 8], r.at(sb, r.u16(a + 7))
            maps[(g + 1, n + 1)] = m
    # block data: Crystal Clear's is LZ (each map's unpacks to exactly its size), Crystal's raw
    def unpacks(m):
        try:
            return len(r.lz(m["blocks"])) == m["w"] * m["h"]
        except IndexError:
            return False
    packed = all(unpacks(m) for m in list(maps.values())[:40])
    for m in maps.values():
        m["blockdata"] = r.lz(m["blocks"]) if packed else r.d[m["blocks"]:m["blocks"] + m["w"] * m["h"]]
    # Tilesets: GFX, Meta and Coll as bank + pointer, Anim, a NULL word, PalMap (in the table's bank); found through
    # LoadMapTileset, else by that shape. Crystal Clear's are 14 bytes: Anim, then PalMap as bank + pointer (a byte a tile)
    tsbase, ts_size, ts_bank = find_tilesets(r)
    ts_ok = lambda o: all(0 < r.d[o + k] < 0x80 and 0x4000 <= r.u16(o + k + 1) < 0x8000 for k in (0, 3, 6)) and r.u16(o + 11) == 0 \
        and 0x4000 <= r.u16(o + 13) < 0x8000
    for o in range(0x4000, len(r.d) - 15 * 30) if tsbase is None else ():
        if all(ts_ok(o + 15 * k) for k in range(20)):
            tsbase, ts_bank = o, o // 0x4000
            break
    assert tsbase, "no tilesets"

    def tileset(t):
        o = tsbase + ts_size * t
        gfx = r.lz(r.at(r.d[o], r.u16(o + 1)))
        tiles = [gfx[16 * i:16 * i + 16] for i in range(len(gfx) // 16)]
        palmap = r.at(ts_bank, r.u16(o + 13)) if ts_size == 15 else r.at(r.d[o + 11], r.u16(o + 12))
        return {"tiles": tiles, "meta": r.at(r.d[o + 3], r.u16(o + 4)), "palmap": palmap, "bytewise": ts_size == 14}
    # palettes: LoadMapPals (environment colours, TilesetBGPalette, RoofPals) and LoadSpecialMapPalette's tilesets
    pb, m1 = code_site(r, rb"\xfa..\xe6\x07\x5f\x16\x00\x21(..)\x19\x19\x2a\x66\x6f\xfa..\xe6\x03\x87\x87\x87\x5f\x16\x00\x19\x5d\x54")
    env_ptrs = r.at(pb, r.u16(m1.start(1)))
    m2 = re.compile(rb"\x6f\x26\x00\x29\x29\x29\x11(..)\x19\x5d\x54\xe1\x0e\x08", re.S).search(r.d, m1.end())
    bg_pal = r.at(pb, r.u16(m2.start(1)))
    m3 = re.compile(rb"\x87\x87\x5f\x16\x00\x21(..)\x19\x19\x19\xfa..\xe6\x03\xfe\x02", re.S).search(r.d, m2.end(), m2.end() + 0x80)
    m3v = re.compile(rb"\x29\x29\x29\x11(..)\x19\xfa..\xe6\x03\xfe\x02\x38\x04", re.S).search(r.d, m2.end(), m2.end() + 0x80)
    roof_pals = (r.at(pb, r.u16(m3.start(1))), 12) if m3 else (r.at(pb, r.u16(m3v.start(1))), 8)  # a hack's 3 times of day, or 2
    sb_, m4 = code_site(r, rb"\xfa..((?:\xfe.\x28.){5,12})\x18.")
    special = {}
    for k in range(0, len(m4.group(1)), 4):
        t, j = m4.group(1)[k + 1], m4.start(1) + k + 4 + struct.unpack("<b", m4.group(1)[k + 3:k + 4])[0]
        call = r.d.find(b"\xcd", j, j + 16)
        fn = r.at(sb_, r.u16(call + 1))
        mm = re.compile(rb"\x21(..)\x01\x40\x00", re.S).search(r.d, fn, fn + 12)  # ld hl, palettes; ld bc, 8 palettes
        if mm:
            special.setdefault(t, r.at(sb_, r.u16(mm.start(1))))
    m5 = re.search(rb"\xfa..\x5f\x16\x00\x21(..)\x19\x7e\xfe\xff\xc8\x21(..)\x01\x90\x00\xcd..\x11\xa0\x90", r.d, re.S)
    roof_ptrs = None  # Crystal Clear's: a pointer to each roof's 9 tiles, in the roofs' bank
    if not m5:
        m5 = re.search(rb"\xfa..\x5f\x16\x00\x21(..)\x19\x7e\xfe\xff\xc8\x21(..)\x4f\x06\x00\x09\x09\x2a\x66\x6f\x11\xa0\x90\x01\x09(.)", r.d, re.S)
        assert m5, "no LoadMapGroupRoof"
        roof_ptrs = m5.group(3)[0]
        # the tilesets that load it: the `cp TILESET / jr z` just before LoadTilesetGFX's farcall of it
        fc = re.search(rb"\x3e" + bytes([m5.start() // 0x4000]) + rb"\x21" + struct.pack("<H", m5.start() % 0x4000 + 0x4000) + rb"\xcf", r.d[:0x4000])
        cps = re.search(rb"((?:\xfe.\x28.)+)\x18.$", r.d[fc.start() - 40:fc.start()], re.S)
        ctx = {**ctx, "roof_tilesets": tuple(cps.group(1)[k + 1] for k in range(0, len(cps.group(1)), 4)
                                             if fc.start() - 40 + cps.start(1) + k + 4 + struct.unpack("<b", cps.group(1)[k + 3:k + 4])[0] == fc.start())}
    rb_ = m5.start() // 0x4000
    group_roof, roofs = r.at(rb_, r.u16(m5.start(1))), r.at(rb_, r.u16(m5.start(2)))

    def palettes(m, group):
        if m["tileset"] in special:
            pals = [r.colours(special[m["tileset"]] + 8 * i) for i in range(8)]
        else:
            row = r.at(pb, r.u16(env_ptrs + 2 * (m["env"] & 7))) + 8 * m["tod"]
            pals = [r.colours(bg_pal + 8 * r.d[row + i]) for i in range(8)]
        if m["env"] in (1, 2):  # TOWN, ROUTE: the map group's roof colours (by day)
            o = roof_pals[0] + roof_pals[1] * group
            pals[6] = [pals[6][0]] + r.colours(o, 2) + [pals[6][3]]
        return pals

    def roof(group, t):
        """The 9 roof tiles a map group puts at $0a in the Johto tilesets (LoadMapGroupRoof), or None."""
        g = r.d[group_roof + group] if t in ctx.get("roof_tilesets", (1, 2, 4)) else 0xFF
        o = roofs + 0x90 * g if roof_ptrs is None else r.at(roof_ptrs, r.u16(roofs + 2 * g))
        return None if g == 0xFF else [r.d[o + 16 * i:o + 16 * i + 16] for i in range(9)]

    def draw(c):
        """RGB bytes of a map: a block is 4x4 tiles; a tile's palette (and VRAM bank: tiles $60+ of the tileset)
        comes from the tileset's PalMap nibble for its id (_LoadOverworldAttrmapPals)."""
        m = maps[c]
        ts = tileset(m["tileset"])
        pals, rf = palettes(m, c[0] - 1), roof(c[0] - 1, m["tileset"])
        cache = {}

        def tile(t):
            if t not in cache:
                a = r.d[ts["palmap"] + t] & 15 if ts["bytewise"] else r.d[ts["palmap"] + t // 2] >> (4 * (t & 1)) & 15  # Crystal Clear: a byte a tile
                i = (t & 0x7F) + (0x60 if a & 8 else 0)
                src = rf[t - 0x0A] if rf and not a & 8 and 0x0A <= t < 0x13 else ts["tiles"][i] if i < len(ts["tiles"]) and (a & 8 or t & 0x7F < 0x60) else bytes(16)
                p = pals[a & 7]
                cache[t] = [b"".join(p[(src[2 * y] >> (7 - x) & 1) | (src[2 * y + 1] >> (7 - x) & 1) << 1] for x in range(8)) for y in range(8)]
            return cache[t]
        out = []
        for by in range(m["h"]):
            rows = [b""] * BLOCK
            for bx in range(m["w"]):
                blk = m["blockdata"][by * m["w"] + bx]
                for ty in range(4):
                    for y in range(8):
                        rows[ty * 8 + y] += b"".join(tile(r.d[ts["meta"] + 16 * blk + 4 * ty + tx])[y] for tx in range(4))
            out += rows
        return b"".join(out)
    def level(x):
        """Silver Mirror's levels over 100, as its party reader ($0E:5BCF) works them out: 101-229 are rematch teams,
        the highest level in your party plus (x - 220), kept within 50-100; 230 and up, 10 + 5 a Johto badge + (x - 250)."""
        if x <= 100:
            return x
        if x < 230:
            return "your highest" + (f" {x - 220:+d}".replace("-", "−") if x != 220 else "") + ", min. 50"
        return f"{10 + x - 250} + 5 a badge"

    def party(p):
        """([(level, species)] or [(team, [(level, species)])], the next party) from a party's type byte at p: Crystal's
        types 0-3 (bit 0 moves, bit 1 an item), and Silver Mirror's bit 3 (DVs, 2 bytes after the species) and bit 2
        (a team for each game mode, Classic then Gen 2, each its own type byte and Pokémon, split by $FE)."""
        d = r.d

        def mons(p, kind):
            out = []
            while p < len(d) - 8 and d[p] not in (0xFE, 0xFF) and len(out) < 40:
                out.append((level(d[p]), d[p + 1]))
                p += 2 + 2 * (kind >> 3 & 1) + (kind >> 1 & 1) + 4 * (kind & 1)
            return (out if kind < 16 and not kind & 4 and len(out) <= 6 else []), p
        if not 0 < p < len(d) - 8:  # (a walk past the ROM: not a trainer)
            return [], len(d)
        kind = d[p]
        if not kind & 4:
            out, p = mons(p + 1, kind)
            return out, p + 1
        teams, p = [], p + 1
        while True:
            out, p = mons(p + 1, d[p])
            teams.append((("Classic mode", "Gen 2 mode")[len(teams)] if len(teams) < 2 else f"Team {len(teams) + 1}", out))
            if p >= len(d) - 8 or d[p] == 0xFF or len(teams) > 4:
                return teams, p + 1
            p += 1
    info = {"outdoor": (1, 2), "trainer_types": (2,), "gifts": True, "party": party,
            "hidden": lambda kind, s: r.d[s + 2] if kind == 7 else None,  # BGEVENT_ITEM: hiddenitem's flag, then the item
            "flag": lambda kind, s: r.u16(s) if kind == 7 else None}
    return maps, draw, info


def polished(r, ctx):
    """Polished Crystal's maps, as the version Crystal Inheritance is built on has them: Crystal's 9-byte map entries;
    attributes of border, height, width, the blocks and the script header as bank + pointer, connections; the events
    after the scene scripts (2 bytes) and callbacks (3); objects of 13 bytes, an item ball holding its item and
    quantity itself; hidden items as bg events of type 9 + the item. Tilesets of 20 bytes: GFX0, GFX1, GFX2, Meta,
    Coll and Attr as bank + pointer (all LZ, as the block data is), then Anim; a block's 16 tiles each have their own attribute byte
    (palette, VRAM bank, flips). Roofs: compressed per map group (LoadMapGroupRoof), on tilesets 1, 2 and 4.
    shortcut: no special map palettes (LoadSpecialMapPalette's table), so a few rooms take their environment's colours;
    read that table if they look wrong."""
    d = r.d
    r.ngrams = find_ngrams(r)
    entry_ok = lambda e: 1 <= d[e] < 0x80 and 0 < d[e + 1] < 0x80 and 1 <= d[e + 2] <= 7 and 0x4000 <= r.u16(e + 3) < 0x8000
    bank, base, ngroups = find_map_groups(r, entry_ok)
    starts = sorted(r.at(bank, r.u16(base + 2 * j)) for j in range(ngroups))
    maps = {}
    for g in range(ngroups):
        lst = r.at(bank, r.u16(base + 2 * g))
        end = next((x for x in starts if x > lst), lst + 9 * 128)
        for n in range((end - lst) // 9):
            e = lst + 9 * n
            if not entry_ok(e):
                break
            a = r.at(d[e], r.u16(e + 3))
            sb = d[a + 6]
            m = {"tileset": d[e + 1], "env": d[e + 2], "lm": d[e + 5], "tod": {2: 2, 3: 0, 4: 3}.get(d[e + 7] & 15, 1),
                 "w": d[a + 2], "h": d[a + 1], "blocks": r.at(d[a + 3], r.u16(a + 4)), "conns": [], "script_bank": sb}
            flags, c = d[a + 9], a + 10
            for bit, dn in DIRS:
                if flags & bit:
                    y, x = struct.unpack_from("<bb", d, c + 8)
                    m["conns"].append((dn, (d[c], d[c + 1]), -(x // 2) if dn in ("North", "South") else -(y // 2)))
                    c += 12
            ev = r.at(sb, r.u16(a + 7))
            ev += 1 + 2 * d[ev]
            ev += 1 + 3 * d[ev]
            m["warps"] = [(d[ev + 2 + 5 * i], d[ev + 1 + 5 * i], d[ev + 3 + 5 * i], (d[ev + 4 + 5 * i], d[ev + 5 + 5 * i])) for i in range(d[ev])]
            ev += 1 + 5 * d[ev]
            ev += 1 + 5 * d[ev]
            m["bgs"] = [(d[ev + 2 + 5 * i], d[ev + 1 + 5 * i], d[ev + 3 + 5 * i], ev + 4 + 5 * i) for i in range(d[ev])]
            ev += 1 + 5 * d[ev]
            m["objects"] = [(d[o + 2] - 4, d[o + 1] - 4, d[o + 7] & 15, o + 9 if d[o + 7] & 15 == 1 else r.at(sb, r.u16(o + 9)))
                            for o in (ev + 1 + 13 * i for i in range(d[ev]))]
            maps[(g + 1, n + 1)] = m
    # Tilesets: six bank + pointer fields and Anim
    dba = lambda o: 0 < d[o] < 0x80 and 0x4000 <= r.u16(o + 1) < 0x8000
    # the run starts at tileset 1: tileset 0 (TILESET_NONE) holds no pointers
    tsbase = next(o for o in range(0x4000, len(d) - 20 * 30) if all(dba(o + 20 * k + 3 * j) for k in range(30) for j in (0, 1, 3, 4, 5))) - 20
    cache = {}

    def tileset(t):
        if t not in cache:
            o = tsbase + 20 * t
            f = [r.lz(r.at(d[o + 3 * j], r.u16(o + 3 * j + 1))) for j in range(6)]
            cache[t] = {"gfx": [[g[16 * i:16 * i + 16] for i in range(len(g) // 16)] for g in f[:3]], "meta": f[3], "attr": f[5]}
        return cache[t]
    pb, m1 = code_site(r, rb"\xfa..\xe6\x07\x5f\x16\x00\x21(..)\x19\x19\x2a\x66\x6f\xfa..\xe6\x03\x87\x87\x87\x5f\x16\x00\x19\x5d\x54")
    env_ptrs = r.at(pb, r.u16(m1.start(1)))
    m2 = re.compile(rb"\x6f\x26\x00\x29\x29\x29\x11(..)\x19\x5d\x54", re.S).search(d, m1.end())
    bg_pal = r.at(pb, r.u16(m2.start(1)))
    m3 = re.compile(rb"\x21(..)\x87\x87\x5f\x16\x00\x19\x19\x19", re.S).search(d, m2.end(), m2.end() + 0xC0)
    roof_pals = r.at(pb, r.u16(m3.start(1)))
    rb_, m4 = code_site(r, rb"\xfa..\x5f\x16\x00\x21(..)\x19\x7e\xfe\xff\xc8\x6f\x26\x00\x29\x01(..)\x09\x2a\x66\x6f\x11\xa0\x90\x01\x09(.)")
    group_roof, roof_gfx, roof_bank = r.at(rb_, r.u16(m4.start(1))), r.at(rb_, r.u16(m4.start(2))), d[m4.start(3)]

    def draw(c):
        m = maps[c]
        ts = tileset(m["tileset"])
        row = r.at(pb, r.u16(env_ptrs + 2 * (m["env"] & 7))) + 8 * m["tod"]
        pals = [r.colours(bg_pal + 8 * d[row + i]) for i in range(8)]
        if m["env"] in (1, 2, 5):  # TOWN, ROUTE, ISOLATED: the group's roof colours by day (12 bytes a group)
            pals[6] = [pals[6][0]] + r.colours(roof_pals + 12 * (c[0] - 1), 2) + [pals[6][3]]
        g = d[group_roof + c[0] - 1] if m["tileset"] in (1, 2, 4) else 0xFF
        rf = None
        if g != 0xFF:
            t = r.lz(r.at(roof_bank, r.u16(roof_gfx + 2 * g)))
            rf = [t[16 * i:16 * i + 16] for i in range(9)]
        tc = {}

        def tile(t, a):
            if (t, a) not in tc:
                bank_ = a >> 3 & 1
                if not bank_ and rf and 0x0A <= t < 0x13:
                    src = rf[t - 0x0A]
                else:
                    gl = ts["gfx"][0] if not bank_ and t < 0x80 else ts["gfx"][1] if t < 0x80 else ts["gfx"][2] if bank_ else []
                    src = gl[t & 0x7F] if (t & 0x7F) < len(gl) else bytes(16)
                p = pals[a & 7]
                rows = [[p[(src[2 * y] >> (7 - x) & 1) | (src[2 * y + 1] >> (7 - x) & 1) << 1] for x in range(8)] for y in range(8)]
                rows = [row_[::-1] if a & 0x20 else row_ for row_ in rows]
                tc[(t, a)] = [b"".join(x) for x in (rows[::-1] if a & 0x40 else rows)]
            return tc[(t, a)]
        out, blocks = [], r.lz(m["blocks"])  # block data is LZ here too
        for by in range(m["h"]):
            rows = [b""] * BLOCK
            for bx in range(m["w"]):
                blk = blocks[by * m["w"] + bx]
                for ty in range(4):
                    for y in range(8):
                        rows[ty * 8 + y] += b"".join(tile(ts["meta"][16 * blk + 4 * ty + tx], ts["attr"][16 * blk + 4 * ty + tx])[y]
                                                     if 16 * blk + 15 < len(ts["meta"]) else b"\0" * 24 for tx in range(4))
            out += rows
        return b"".join(out)
    def party(p):
        """([(level, species)], the next party) from a party's type byte at p, in the older format: each Pokémon's
        level and species, then by the type's bits 1-6 (Polished Crystal 3's TRNTYPE_*) its item (1 byte), EVs (1),
        DVs (3), personality (2), a nickname to "@" and moves (4). Checked: all 589 of Crystal Inheritance's parties
        end where the next one starts."""
        kind, mons, p = d[p], [], p + 1
        while d[p] != 0xFF and len(mons) < 7:
            mons.append((d[p], d[p + 1]))
            p += 2 + (kind >> 1 & 1) + (kind >> 2 & 1) + 3 * (kind >> 3 & 1) + 2 * (kind >> 4 & 1)
            if kind & 0x20:
                p = d.find(r.end_b, p) + 1
            p += 4 * (kind >> 6 & 1)
        return (mons if not kind & 0x81 and len(mons) <= 6 else []), p + 1
    # TOWN, ROUTE, ISOLATED outside; TRAINER and GENERICTRAINER; hidden items as type 9 + the item
    info = {"outdoor": (1, 2, 5), "trainer_types": (2, 3), "gifts": True, "party": party,
            "hidden": lambda kind, s: kind - 9 if kind >= 9 else None}
    return maps, draw, info


ENGINES = {"crystal": crystal, "polished": polished}


# ---------- scripts: what a person gives ----------

def script_commands(path, branches=False):
    """{opcode: (name, length)} from a disassembly's macros/scripts/events.asm: each command's bytes after its
    `db name_command` (db, dw, dba, dt, dn, dp lines), leaving out what an `if` inside it adds (givepoke's nickname).
    branches: an `if` with an `else` adds its first branch (Polished Crystal's `if _NARG >= 3 / dp \1, \2 / else`)."""
    out, name, n, depth, on = {}, None, 0, 0, False
    sizes = {"db": 1, "dw": 2, "dba": 3, "dt": 3, "dn": 0.5, "dp": 2}
    frames = []  # branches: per open `if`, [its first branch's bytes, in its else]
    for l in open(path, encoding="utf-8"):
        l = l.split(";")[0].strip()
        m = re.match(r"const (\w+)_command", l)
        if m:
            name, op = m.group(1), len(out)
            continue
        if name and re.match(rf"db {name}_command\b", l):
            on, n, depth = True, 1, 0
            continue
        if not on:
            continue
        if re.match(r"if\b", l):
            depth += 1
            frames.append([0, False])
        elif l in ("endc", "else") or l.startswith("elif"):
            if depth == 0:
                out[op], on = (name, int(n)), False
            elif l == "endc":
                depth -= 1
                first, had_else = frames.pop()
                if branches and had_else and depth == 0:
                    n += first
            else:
                frames[-1][1] = True
        elif l == "ENDM":
            out[op], on = (name, int(n)), False
        else:
            m = re.match(r"(db|dw|dba|dt|dn|dp)\s+(.*)", l)
            size = sizes[m.group(1)] * (1 if m.group(1) == "dp" else m.group(2).count(",") + 1) if m else 0
            if depth == 0:
                n += size
            elif depth == 1 and not frames[-1][1]:
                frames[-1][0] += size
    return out


def script_gifts(r, cmds, bank, start, extra=None):
    """Items ((item, qty)) and Pokémon ((species, level, note)) a script hands over, following its jumps and calls
    within its bank; it stops at a command it doesn't know (a hack's own). extra: {command name: []} to collect where
    other commands are (loadtrainer, pokemart...)."""
    by = {v[0]: k for k, v in cmds.items()}
    branch = {by[x]: off for x, off in (("scall", 1), ("sjump", 1), ("ifequal", 2), ("ifnotequal", 2), ("iffalse", 1), ("iftrue", 1),
                                        ("ifgreater", 2), ("ifless", 2)) if x in by}
    stop = {by[x] for x in ("end", "sjump", "jumptext", "jumptextfaceplayer", "jumpstd", "endcallback", "return", "farsjump",
                            "farjumptext", "reloadend", "endall", "endtext", "waitendtext", "jumpstashedtext", "jumpopenedtext",
                            # Polished Crystal's: text right after the command ends the script, or (writethistext) is
                            # skipped by stopping there
                            "jumpthistext", "jumpthistextfaceplayer", "jumpthisopenedtext", "writethistext") if x in by}
    items, mons, seen, todo = [], [], set(), [start]
    while todo and len(seen) < 400:
        o = todo.pop()
        while o not in seen and 0 <= o < len(r.d) and r.d[o] in cmds and len(seen) < 400:
            seen.add(o)
            op = r.d[o]
            name, n = cmds[op]
            if op in branch:
                todo.append(r.at(bank, r.u16(o + branch[op])))
            wide = name in ("givepoke", "loadwildmon") and n >= {"givepoke": 8, "loadwildmon": 4}[name]  # species + form
            lv = r.d[o + 3 if wide else o + 2] if name in ("givepoke", "loadwildmon") else 0
            if extra is not None and name in extra:
                extra[name].append(o)
            if name in ("giveitem", "verbosegiveitem"):
                items.append((r.d[o + 1], r.d[o + 2]))
            elif name == "givepoke":
                mons.append((r.d[o + 1], lv, "Gift"))
                n += (6 if r.d[o + 7] else 0) if wide else 4 if r.d[o + 4] else 0  # a trainer's names (and OT)
            elif name == "loadwildmon" and cmds.get(r.d[o + n], ("",))[0] == "startbattle":  # (else bytes misread as one)
                mons.append((r.d[o + 1], lv, "One-time battle"))
            if op in stop:
                break
            o += n
    return items, mons


# ---------- the guide ----------

def find_landmarks(r):
    """Landmarks: the longest run of 4-byte entries (x + 8, y + 16, a name pointer in the bank): {index: name}."""
    best = (0, None)
    for bank in range(1, len(r.d) // 0x4000):
        for o in range(bank * 0x4000, bank * 0x4000 + 0x3F00):
            k = 0
            while True:
                e = o + 4 * k
                p = r.u16(e + 2)
                if not (r.d[e] < 0xB0 and r.d[e + 1] < 0xB0 and 0x4000 <= p < 0x8000):
                    break
                t = r.at(bank, p)
                if not (r.end in r.d[t:t + 20] and 0x80 <= r.d[t] <= 0x99):
                    break
                k += 1
            if k > best[0]:
                best = (k, o)
            if k >= 40:
                break
    k, o = best
    assert k >= 40, "no landmarks"
    bank = o // 0x4000
    while 0x4000 <= r.u16(o - 2) < 0x8000 and r.end in r.d[r.at(bank, r.u16(o - 2)):r.at(bank, r.u16(o - 2)) + 20]:
        o, k = o - 4, k + 1  # landmark 0 (Polished Crystal's "Special" map name) needn't start with a capital
    return {i: F.tidy(r.text(r.at(bank, r.u16(o + 4 * i + 2)))) for i in range(k)}


def find_parties(r):
    """TrainerGroups: the longest run of pointers to parties (a name, "@", a type, then Pokémon): (offset of entry
    0, its size, its bank or None, the number of entries). Crystal's are in-bank words; a hack's may be bank + word
    (Silver Mirror)."""
    def party(bank, p):
        if not 0x4000 <= p < 0x8000 or not 0 < bank < len(r.d) // 0x4000:
            return False
        t = r.at(bank, p)
        e = r.d.find(r.end_b, t, t + 12)
        return e > t and r.d[e + 1] < 0x80 and 0 < r.d[e + 3]  # a hack adds flags to the type (Silver Mirror: $08)
    best = (0, None)
    for size in (2, 3):
        for bank in range(1, len(r.d) // 0x4000):
            for o in range(bank * 0x4000, bank * 0x4000 + 0x3F00):
                k = 0
                while party(bank, r.u16(o + 2 * k)) if size == 2 else party(r.d[o + 3 * k], r.u16(o + 3 * k + 1)):
                    k += 1
                if k >= 40:
                    ptrs = [(bank, r.u16(o + 2 * j)) if size == 2 else (r.d[o + 3 * j], r.u16(o + 3 * j + 1)) for j in range(k)]
                    named = sum(0x80 <= r.d[r.at(b_, p_)] <= 0x99 for b_, p_ in ptrs)  # names in capitals, as trainers have
                    if named > k * 0.6:
                        best = max(best, (k, (o, size, bank if size == 2 else None, k)))
                    break
    return best[1]


def group(r, groups, cls):
    """The first party of trainer class cls (find_parties()'s table)."""
    o, size, bank, _ = groups
    return r.at(bank, r.u16(o + 2 * (cls - 1))) if size == 2 else r.at(r.d[o + 3 * (cls - 1)], r.u16(o + 3 * (cls - 1) + 1))


def vanilla_labels(r, engine, maps, landmark):
    """{map: room label} from the original game's map names, for a map the hack kept as the original has it (the same
    blocks): "VIOLET_POKECENTER_1F" in Violet City is "Pokémon Center 1F". Crystal's maps are read
    from pret's build of it (data-src/pokecrystal: make), named by constants/map_constants.asm."""
    src = os.path.join(ROOT, "data-src", "pokecrystal")
    rom = os.path.join(src, "pokecrystal.gbc")
    if engine != "crystal" or not os.path.isfile(rom):
        return {}
    v = Gbc(rom, charmap(os.path.join(src, "constants", "charmap.asm")))
    vmaps = crystal(v, {})[0]
    vland = find_landmarks(v)
    consts, g, n = {}, 0, 0
    for l in open(os.path.join(src, "constants", "map_constants.asm")):
        if re.match(r"\s*newgroup\b", l):
            g, n = g + 1, 0
        m = re.match(r"\s*map_const\s+(\w+)", l)
        if m:
            n += 1
            consts[(g, n)] = m.group(1)
    nice = {"POKECENTER": "Pokémon Center", "MART": "Mart", "GYM": "Gym", "HOUSE": "House", "GATE": "Gate", "LAB": "Lab"}
    by = {}
    for c, m in vmaps.items():
        if c in consts:
            by.setdefault((key(vland.get(m["lm"], "")), m["blockdata"]), set()).add(consts[c])
    out = {}
    for c, m in maps.items():
        cs = by.get((key(landmark.get(m["lm"], "")), m.get("blockdata", r.d[m["blocks"]:m["blocks"] + m["w"] * m["h"]])), set())
        words = [w.split("_") for w in cs]
        place = key(landmark.get(m["lm"], "")).split("-")
        labels = set()
        for ws in words:
            k = 0
            while k < len(ws) and k < len(place) and ws[k].lower() == place[k]:
                k += 1
            labels.add(" ".join(nice.get(w, w.capitalize() if not re.fullmatch(r"B?\d+F", w) else w) for w in ws[k:]))
        if len(labels) == 1 and "" not in labels:
            out[c] = labels.pop()
    return out


def key(name):
    """A place's key for matching landmarks to the guide's areas: "MT.MOON" is "Mount Moon"."""
    return re.sub(r"^mt-", "mount-", F.key_of(re.sub(r"\s*\(.*\)$", "", name).replace(".", ". ")))


def read(slug, game):
    html = open(os.path.join(R.SRC, slug, "index.html"), encoding="utf-8").read()
    const = R.consts(html)
    DATA, ITEMS = const("DATA"), const("ITEMS") or []
    src = os.path.join(ROOT, "data-src", game.get("src") or ("pokecrystal" if game["engine"] == "crystal" else "polishedcrystal"))
    cm = os.path.join(src, "constants", "charmap.asm")
    r = Gbc(os.path.join(ROMS, game["rom"]), charmap(cm if os.path.isfile(cm) else os.path.join(src, "charmap.asm")))
    cmds = script_commands(os.path.join(src, "macros", "scripts", "events.asm"), branches=game["engine"] == "polished")
    maps, draw, info = ENGINES[game["engine"]](r, {})
    landmark = find_landmarks(r)
    wild = find_wild(r, maps)
    species = find_names(r, "BULBASAUR", "IVYSAUR", 10) or find_names(r, "PIKACHU", "RAICHU", 10, None)  # Crystal Inheritance: its own order
    item_name = find_names(r, "MASTER BALL", "ULTRA BALL") or find_names(r, "PARK BALL", "POKé BALL", index=0)  # Polished: item 0 is Park Ball
    groups = find_parties(r)
    # trainer class names, from the first Leader's: Falkner's class, the group whose first party is his
    falkner = next((k + 1 for k in range(groups[3] if groups else 0) if key(r.text(group(r, groups, k + 1))) == "falkner"), 1)
    starts = sorted({group(r, groups, k + 1) for k in range(groups[3])}) + [len(r.d)] if groups else []
    class_name = find_names(r, "LEADER", "LEADER", index=falkner)
    print(f"{slug}: {len(maps)} maps, {len(landmark)} landmarks, wild tables for {len(wild)} maps, "
          f"trainer parties {'found' if groups else 'not found'}")

    # names: the map's landmark as the guide's area, the area by its wild Pokémon where several share a landmark
    name_of = {i: F.tidy(species(i)) for i in range(1, 256) if species(i)}
    def area_species(rows):
        out = set()
        def walk(x):
            if isinstance(x, list):
                if x and isinstance(x[0], str):
                    out.add(x[0])
                for y in x:
                    walk(y)
            elif isinstance(x, dict):
                for y in x.values():
                    walk(y)
        for row in rows:
            walk(row.get("d"))
            walk(row.get("g"))
        return out
    areas = {a["name"]: a for a in DATA}
    kanto_from = next((i for i, n in landmark.items() if key(n) == "pallet-town"), 1 << 8)

    def overlap(c, rows):
        return len({name_of.get(s) for s in wild.get(c, ())} & area_species(rows))

    names, subs = {}, {}
    for c, m in maps.items():
        lm = key(landmark.get(m["lm"], ""))
        rg = "kanto" if m["lm"] >= kanto_from else "johto"
        cands = [a for a in areas if key(a) == lm or key(a).startswith(lm + "-")] if lm else []
        # by its wild Pokémon, then the area named for its region ("Route 27 (Kanto)"), then the plainest name
        rank = lambda a: (-overlap(c, areas[a]["rows"]), rg not in F.key_of(a), len(a))
        cands.sort(key=rank)
        if c in wild and (not cands or not overlap(c, areas[cands[0]]["rows"])):
            best = min(areas, key=rank)  # a map under another place's landmark (Lavender Town's Pokémon Tower)
            cands = [best] if overlap(c, areas[best]["rows"]) >= 3 else cands
        names[c] = cands[0] if cands else landmark.get(m["lm"], "?")
        floor = [x for x in dict.fromkeys(row.get("sub", "") for row in areas[names[c]]["rows"] if row["m"] in ("Walk", "Surf")) if x] \
            if names[c] in areas and c in wild else []
        score = {x: overlap(c, [row for row in areas[names[c]]["rows"] if row.get("sub") == x]) for x in floor}
        top = [x for x in score if score[x] == max(score.values(), default=0) and score[x]]
        if len(top) == 1 and not names[c].endswith(top[0]):  # the one floor listing most of the map's species (a tie names none)
            subs[c] = top[0]

    # which maps: those of the guide's areas, and what doors and connections reach from them (a place outside the
    # guide's areas only by a door or connection, an outdoor one only from a map of the guide's)
    outdoor = lambda c: maps[c]["env"] in info["outdoor"]
    seeds = [c for c in maps if names[c] in areas]
    reach, todo = set(seeds), list(seeds)
    while todo:
        c = todo.pop()
        for t in [w[3] for w in maps[c]["warps"]] + [x[1] for x in maps[c]["conns"]]:
            if t in maps and t not in reach and (names[t] in areas or not outdoor(t) or names[c] in areas):
                reach.add(t)
                todo.append(t)
    keep = sorted(reach)
    ids = {c: i for i, c in enumerate(keep)}
    # room labels as import_romatlas gives them (F.room_labels): the floor its wild Pokémon name, else numbered rooms
    compat = {c: {"type": 3 if outdoor(c) else 8, "mapsec": names[c], "conns": [(0, 0, x[1]) for x in maps[c]["conns"]], "floor": 0}
              for c in keep}
    labels = {**vanilla_labels(r, game["engine"], {c: maps[c] for c in keep}, landmark), **subs}
    room = F.room_labels(compat, set(keep), {names[c]: names[c] for c in keep}, {c: labels[c] for c in keep if c in labels}, True, floors=False)

    def title(c):
        return names[c] + (" · " + room[c] if room.get(c) else "")

    # items, trainers, gifts
    by = {}
    for x in ITEMS:
        by.setdefault(x["k"], x)
        by.setdefault(F.key_of(x["n"]), x)
        mt = re.match(r"^((?:TM|HM)\d+)\b", x["n"])
        if mt:
            by.setdefault(F.key_of(mt.group(1)), x)
    ikey = lambda i: by.get(F.key_of(F.tidy(item_name(i)))) if item_name(i) else None
    trainers, trainer_of, portraits, portrait_of = [], {}, [], {}
    pics = None
    if game.get("portraits"):  # each class's picture and colours: Crystal's tables as import_gb2rom finds them, or given
        import import_gb2rom as B
        if game["portraits"] is True:
            br = B.Rom(os.path.join(ROMS, game["rom"]))
            br.locate(show=False)
            pics = (br, br.where["TrainerPicPointers"], br.where["TrainerPalettes"])
        else:
            pics = (r, game["portraits"]["pics"], game["portraits"]["pals"])

    def portrait(cls):
        if pics is None:
            return None
        if cls not in portrait_of:
            br, tp, tpal = pics
            o = tp + 3 * (cls - 1)
            # a hack that dropped FixPicBank (Silver Mirror) holds the picture's own bank
            bank = br.pic_bank(br.d[o]) if getattr(br, "pic_fix", None) else br.d[o]
            light, dark = B.colours(br, tpal + 4 * cls, 2)
            portraits.append(B.png64(B.pic(br, B.off(bank, br.u16(o + 1)), 7), light, dark))
            portrait_of[cls] = len(portraits) - 1
        return portrait_of[cls]

    def trainer(cls, tid):
        if not groups or cls < 1 or (cls, tid) in trainer_of:
            return trainer_of.get((cls, tid))
        if cls > groups[3]:
            return None
        p = group(r, groups, cls)
        end = next(x for x in starts if x > p)  # a party past its class's group: not a trainer header (Crystal Inheritance's text)
        party = info["party"]
        for _ in range(tid - 1):  # the trainer's party is the tid-th in its class's group
            p = party(r.d.find(r.end_b, p) + 1)[1]
            if p >= end:
                return None
        e = r.d.find(r.end_b, p)
        own = F.tidy(r.text(p))
        team = lambda ms: [[name_of.get(sp, "?"), lv] for lv, sp in ms] if all(lv != 0 for lv, _ in ms) else []
        got = party(e + 1)[0]
        if got and isinstance(got[0][1], list):  # a team for each mode
            trainers.append({"mons": [], "teams": [[label, team(ms)] for label, ms in got], "pic": portrait(cls)})
        else:
            trainers.append({"mons": team(got), "pic": portrait(cls)})
        trainer_of[(cls, tid)] = ((F.tidy(class_name(cls)) if class_name else "") + " " + own).strip(), len(trainers) - 1  # class names not found: the name
        return trainer_of[(cls, tid)]

    at = lambda x, y: [x * STEP + STEP // 2, y * STEP + STEP // 2]
    out_maps, pin_count = [], {}
    for c in keep:
        m, pins = maps[c], []
        for x, y, n, dest in m["warps"]:
            if dest not in ids:
                continue
            px, py = at(x, y)
            if any(p[0] == "warp" and p[4][0] == ids[dest] and abs(p[1] - px) + abs(p[2] - py) <= 2 * STEP for p in pins):
                continue  # a two-tile doorway is one entrance
            tw = maps[dest]["warps"]
            pins.append(["warp", px, py, title(dest), [ids[dest]] + (at(*tw[n - 1][:2]) if 0 < n <= len(tw) else []), "Entrance"])

        def item(x, y, i, how, qty=1, flag=None):
            it = ikey(i)
            if it:  # a hidden item's event flag, set once it's picked up (the app's item finder)
                pins.append(["item", *at(x, y), it["k"], [], how, f"×{qty}" if qty > 1 else ""] + ([flag] if flag is not None else []))
        for x, y, kind, s in m["bgs"]:
            if info["hidden"](kind, s) is not None:
                item(x, y, info["hidden"](kind, s), "h", flag=info.get("flag", lambda k, s: None)(kind, s))
        for x, y, kind, s in m["objects"]:
            if kind == 1:  # OBJECTTYPE_ITEMBALL: itemball's item and quantity
                item(x, y, r.d[s], "g", r.d[s + 1])
            elif kind in info["trainer_types"]:  # OBJECTTYPE_TRAINER: the trainer header's flag, class, id
                t = trainer(r.d[s + 2], r.d[s + 3])
                if t:
                    pins.append(["trainer", *at(x, y), t[0], [], "Trainer battle", t[1]])
            elif kind == 0 and info["gifts"]:
                its, mons = script_gifts(r, cmds, m["script_bank"], s)
                if any(not 1 <= q <= 99 for _, q in its):  # a walk gone astray into data (a command read at the wrong length)
                    its, mons = [], []
                if len({i for i, _ in its}) <= 8:  # more: a random draw, not a place
                    for i, q in its:
                        item(x, y, i, "n", q)
                mons = list(dict.fromkeys(x for x in mons if 1 <= x[1] <= 100))  # (a level over 100: one held in a variable)
                # more than 8: a draw, not a place; 3 or more at Lv. 100: a debug team (Crystal Inheritance's, in Kurt's house)
                for sp, lv, note in mons if len({x[0] for x in mons}) <= 8 and sum(x[1] == 100 for x in mons) < 3 else []:
                    if sp in name_of:
                        pins.append(["pokemon", *at(x, y), name_of[sp], [], f"{note} · Lv. {lv}"])
        for p in pins:
            pin_count[p[0]] = pin_count.get(p[0], 0) + 1
        e = {"id": ids[c], "key": f"{c[0]}.{c[1]}", "name": names[c], "w": m["w"] * BLOCK, "h": m["h"] * BLOCK, "crop": [0, 0],
             "part": 0, "links": [[d, title(t), [ids[t]]] for d, t, _ in m["conns"] if t in ids], "wl": 1 if names[c] in areas and (c in wild or outdoor(c) or game["engine"] != "crystal" and m["env"] not in (3, 6)) else 0,
             "pins": pins, "im": ids[c]}
        # wl: indoors only with grass or water tables of its own in Crystal's engine (Olivine's lighthouse, Ruins of Alph's
        # puzzle rooms: none; Silver Mirror's rooms checked one by one). Not its houses and gates (INDOOR, GATE) in Polished
        # Crystal's, whose rooms can hold tables kept outside those records (Crystal Inheritance's Ancestral Glacier B2F Rock Smash)
        if room.get(c):
            e["roomLabel"] = room[c]
        if c in subs and e["wl"]:
            e["ws"] = [subs[c]]
        out_maps.append(e)

    # the overviews: towns and routes placed by the connections both maps make
    region = lambda c: "Kanto" if maps[c]["lm"] >= kanto_from else "Johto"
    back = {"North": "South", "South": "North", "West": "East", "East": "West"}
    edges = {}
    for c in keep:
        if not outdoor(c):
            continue
        for d, t, off in maps[c]["conns"]:
            if t in ids and outdoor(t) and any(d2 == back[d] and t2 == c for d2, t2, _ in maps[t]["conns"]):
                dx, dy = {"North": (off, -maps[t]["h"]), "South": (off, maps[c]["h"]), "West": (-maps[t]["w"], off), "East": (maps[c]["w"], off)}[d]
                edges.setdefault(c, []).append((t, dx, dy))
    pos, comps = {}, []
    for c in sorted(edges):
        if c in pos:
            continue
        pos[c], comp, todo = (0, 0), [c], [c]
        while todo:
            a = todo.pop()
            for t, dx, dy in edges.get(a, []):
                if t not in pos:
                    pos[t] = (pos[a][0] + dx, pos[a][1] + dy)
                    comp.append(t)
                    todo.append(t)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    box = {}
    for comp in comps:
        # a tie (Route 28 + Silver Cave: one Kanto landmark, one Johto) goes to Johto, the same on every run
        rg = max(("Johto", "Kanto"), key=lambda x: sum(region(c) == x for c in comp))
        x0, y0 = min(pos[c][0] for c in comp), min(pos[c][1] for c in comp)
        shift = (box[rg][0] - x0, box[rg][3] + 8 - y0) if rg in box else (-x0, -y0)
        for c in comp:
            pos[c] = (pos[c][0] + shift[0], pos[c][1] + shift[1])
        xs = [pos[c][0] for c in comp] + [pos[c][0] + maps[c]["w"] for c in comp]
        ys = [pos[c][1] for c in comp] + [pos[c][1] + maps[c]["h"] for c in comp]
        old = box.get(rg, [min(xs), min(ys), max(xs), max(ys)])
        box[rg] = [min(old[0], min(xs)), min(old[1], min(ys)), max(old[2], max(xs)), max(old[3], max(ys))]
        for c in comp:
            out_maps[ids[c]]["world"] = [pos[c][0] * BLOCK, pos[c][1] * BLOCK]
            out_maps[ids[c]]["region"] = rg
    reached = {p[4][0] for e in out_maps for p in e["pins"] if p[0] == "warp"} | {e["id"] for e in out_maps if "world" in e}
    reached |= {l[2][0] for e in out_maps for l in e["links"]}

    imgs = []
    with tempfile.TemporaryDirectory() as tmp:
        for c in keep:
            open(os.path.join(tmp, f"{ids[c]:04d}.ppm"), "wb").write(b"P6 %d %d 255\n" % (maps[c]["w"] * BLOCK, maps[c]["h"] * BLOCK) + draw(c))
        subprocess.run(["magick", "mogrify", "-format", "webp", "-define", "webp:lossless=true", "-define", "webp:method=6",
                        os.path.join(tmp, "*.ppm")], check=True)
        imgs = [base64.b64encode(open(os.path.join(tmp, f"{ids[c]:04d}.webp"), "rb").read()).decode() for c in keep]
    have = {e["name"] for e in out_maps}
    print(f"  atlas: {len(out_maps)} maps ({sum(1 for e in out_maps if 'world' in e)} on overviews: "
          f"{', '.join(sorted({e['region'] for e in out_maps if 'region' in e}))}), pins {pin_count}, {len(trainers)} trainers, "
          f"{sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures; areas with maps: {len(have & set(areas))} of {len(areas)}, "
          f"missing {sorted(set(areas) - have)}")
    R.alias_areas(out_maps, game.get("areas"))
    return {"maps": out_maps, "trainers": trainers, "portraits": portraits, "other": [e["id"] for e in out_maps if e["id"] not in reached]}, imgs


def self_check():
    """The LZ reader against pret's build of Crystal (data-src/pokecrystal: make): its Johto tiles, decompressed,
    are the .2bpp the build compressed."""
    src = os.path.join(ROOT, "data-src", "pokecrystal")
    if os.path.isfile(os.path.join(src, "pokecrystal.gbc")):
        v = Gbc(os.path.join(src, "pokecrystal.gbc"), charmap(os.path.join(src, "constants", "charmap.asm")))
        assert v.lz(v.at(0x06, 0x5006)) == open(os.path.join(src, "gfx", "tilesets", "johto.2bpp"), "rb").read(), "LZ reader"


def main(args):
    self_check()
    slugs = sorted(GAMES) if args == ["--all"] else args
    if not slugs or any(s not in GAMES for s in slugs):
        sys.exit(__doc__)
    os.makedirs(OUT, exist_ok=True)
    for slug in slugs:
        ad, imgs = read(slug, GAMES[slug])
        json.dump({"ATLASDATA": ad, "ATLASIMGS": imgs}, open(os.path.join(OUT, slug + ".json"), "w"))


if __name__ == "__main__":
    main(sys.argv[1:])
