#!/usr/bin/env python3
"""Draws the Atlas for a ROMDocs guide whose page has none, from the game's own ROM (Game Boy Advance hacks built on
FireRed or Emerald).

  python3 tools/import_romatlas.py brisk-emerald   # data-src/roms/romdocs/brisk.gba -> data-src/romatlas/brisk-emerald.json
  python3 tools/import_romatlas.py --all
  python3 tools/import_romdocs.py brisk-emerald    # then: import_atlas takes the file when the page has no atlas

Everything else in those guides stays as ROMDocs published it; this adds only the maps. The maps, their doors, items,
trainers and gifts are read as tools/import_frrom.py reads them (and drawn by its build_atlas), with the tables found
by their shape instead of by the code that loads them, since most of these hacks are rebuilt from the decompilations
and their tables sit anywhere: the map groups (a list of lists of map headers), Emerald's region map entries (or
FireRed's map names), the wild headers, trainers and their portraits, and the item and species names (two known names
a fixed distance apart). A table it can't find leaves out what needs it (no trainer pins, say), and says so.

Each map takes its map section's name, matched to the guide's own area names, so a map shows that area's wild
Pokémon and items. The maps drawn are those reachable by doors, connections and warp scripts from the maps of the
guide's areas. Room labels come from pret's map names where a hack kept a map as the original has it
(data-src/pokefirered, data-src/pokeemerald: git clone --depth 1 https://github.com/pret/pokeemerald).
"""
import functools, json, os, re, struct, subprocess, sys, tempfile

import import_frrom as F
import import_romdocs as R

ROOT = F.ROOT
ROMS = os.path.join(ROOT, "data-src", "roms", "romdocs")
OUT = os.path.join(ROOT, "data-src", "romatlas")
# guide -> its ROM in ROMS (unzipped from the release the guide was made for); format: tileset_format()'s answer, where
# it can't tell (checked by drawing the maps); where its map sections aren't the
# original game's places, what to call each region: [(first map section of the next region, name)...] or a renaming
# of FR_REGIONS / E_REGIONS (a new region on Hoenn's sections); prefer: which of the guide's areas of one name a map
# is ("Route 1 (Part B)"); parts: games in several ROMs, one Atlas; and where the
# hack has pokeemerald-expansion's struct Trainer (find_trainers() finds Gen 3's), its layout, checked by hand:
# offsets from the trainer's name of its party pointer, party size (or (offset, shift) where it shares a byte, 3 bits),
# class and picture, the record's size, and a party member's size and its species and level offsets. anchor: a
# trainer's name, to find the table (trainer 1 is first). Checked by early trainers' parties (Calvin: Poochyena Lv. 5;
# Roxanne: Geodude, Geodude, Nosepass) and party sizes (Calvin 1, Roxanne 3, Brawly 3, Wattson 4, Tiana 2, Allen 2).
# portraits: where that struct's trainer pictures are (portrait()), found by hand and checked by known trainers' faces
# (Sawyer a Hiker, Calvin a Youngster, Roxanne, Wally, Brendan). Brisk Emerald and Crestfall have none: their trainers
# number pictures as current pokeemerald-expansion does (Hiker 11 or 17, Roxanne 40 after it), but their one table of
# 20-byte picture records (0x8324E4, 0xAFF2B4) is in another order, so they'd show the wrong faces.
# areas: the guide's areas no map is named for, on the maps the hack's wild headers give their tables to
# (R.alias_areas()), each found by the area's species and levels in a header's tables: the header names the map.
# labels: room labels where pret's are wrong for the hack (Phoenix Red's Pokémon Tower: its crypt sits in FireRed's 3F
# map, 1.90, whose header has the crypt's Gastly, Haunter and Gengar; each floor above holds the next floor's table)
# sections: names for map sections the ROM leaves unnamed (Emerald Adventure's Round Island, joined to Hoenn by a
# connection); seeds: maps to draw that only a script leads into (Phoenix Red's Monean Chamber, from the Tanoby Ruins)
GAMES = {
    "bills-secret-garden-dx": {"rom": "bills.gba", "areas": {"Amarillo Grove": ["3.69"], "Five Island Meadow": ["3.56"],
                                                         "Bill's Garden": {"30.2": "Front", "30.3": "Back"}}},
    "brisk-emerald": {"rom": "brisk.gba", "format": (512, 512, 6, 24, 0x3FF), "rename": {"Other": "Orange Islands"},
                      "trainers": {"anchor": "CALVIN", "stride": 52, "party": -25, "size": (-3, 5), "class": -5, "pic": -1,
                                   "mon": (36, 20, 26)}},  # 3-layer metatiles (its attributes come first)
    "ceruleum": {"rom": "ceruleum.gba", "regions": [(0x100, "Ceruleum")],  # one new region, on Hoenn's and Kanto's sections
                 "trainers": {"anchor": "CALVIN", "stride": 48, "party": -15, "size": 13, "class": -3, "pic": -1, "mon": (36, 20, 26)},
                 "portraits": {"pics": 0x6796B4, "pals": 0x6796BC, "stride": 32},
                 # Altering Cave, Battle Pike and Battle Pyramid are Emerald's, with Emerald's own tables (the cave's one
                 # door is on Emerald's Route 103): leftovers, named here so read() lists them as lists to hide
                 "areas": {"Altering Cave": ["24.106"], "Battle Pike": ["26.39"], "Battle Pyramid": ["26.26"],
                           "Blackstone Rd. West": ["0.121"], "Blackstone Rd. East": ["0.123"]}},
    "classic": {"rom": "classic.gba"},
    "crestfall": {"rom": "crestfall.gba", "regions": [(0x100, "Crestfall")],  # one new region, on Hoenn's and Kanto's sections
                  "trainers": {"anchor": "Calvin", "stride": 52, "party": -24, "size": (-2, 3), "class": -4, "pic": -1,
                               "mon": (36, 20, 26)},
                  "areas": {"Delmark City West": ["0.72"], "Delmark City East": ["0.76"], "Delmark City South": ["0.77"],
                            "Wallar Bell Tower": ["24.119", "24.120", "24.121", "24.122"],
                            "Grant Cave": {"24.124": "1F & B1F", "24.126": "1F & B1F", "24.125": "2F"}}},
    "elysium": {"parts": [{"rom": "elysiumA.gba", "regions": [(0x100, "Part A")],  # two ROMs, one guide: one Atlas
                           "areas": {"Amira Seas (near Fytopia Isle)": ["8.10"], "Amira Volcano (part 2)": ["1.72"],
                                     "Amira Volcano (part 3)": ["1.74"]}},
                          {"rom": "elysiumB.gba", "regions": [(0x100, "Part B")], "prefer": "Part B",
                           "areas": {"Mt. Aterra (near Central Elysium)": ["1.44"], "Shady Sea (near Aterra Feet)": ["20.4"],
                                     "Mt. Aterra (near Aterra Caves)": {"3.67": "Mt Aterra", "10.22": "Floor 1"}}}]},
    "emerald-adventure": {"rom": "emadv.gba", "trainers": {"anchor": "CALVIN", "stride": 36, "party": -15, "size": 13, "class": -3,
                                                          "pic": -1, "mon": (32, 20, 26)},
                          "portraits": {"pics": 0x3CFEC8, "pals": 0x3CFED0, "stride": 32},
                          "areas": {"Verdan Tind Passage": ["24.109"], "Frigid Cave": {"24.110": "1F", "24.113": "2F"},
                                    "Overlook Path": ["24.112"], "Secret Shore": ["24.117"]},
                          "sections": {0xDB: "Round Island"}},  # map 24.111, whose wild header has its table
    "phoenix-red": {"rom": "phoenix.gba", "labels": {"1.90": "B1F (Crypt)", "1.91": "3F", "1.92": "4F", "1.93": "5F", "1.94": "6F"},
                    "areas": {"Cerulean City Gym": ["7.5"],  # its pool's fishing table
                              "Seven Island Chambers": ["2.27", "2.28", "2.29", "2.30", "2.31", "2.32", "2.33"]},
                    "seeds": ["2.27"]},
    "riverteal": {"rom": "riverteal.gba", "rename": {"Hoenn": "RiverTeal"}},
    "rowe": {"rom": "rowe.gba", "trainers": {"anchor": "Calvin", "stride": 64, "party": -28, "size": -8, "class": -3, "pic": -1,
                                             "mon": None},  # no teams: R.O.W.E. scales and swaps them (one has six Ditto)
             "portraits": {"pics": 0x3DF584, "pals": 0x3DFA14, "stride": 8},
             "areas": {"Route 101 Hole": ["33.12"], "Fiery Path 2": ["1.17"], "Relic Cave": ["33.1"], "Primeval Forest": ["0.85"],
                       "Dunsparce Tunnel": ["0.80"], "Oldale Town Ruins": {"2.5": "1F", "1.21": "2F"}}},
}
FR_REGIONS = [(0x8F, "Kanto"), (0x100, "Sevii")]  # FireRed's map sections: Kanto's, then the Sevii Islands'
E_REGIONS = [(0x58, "Hoenn"), (0x8F, "Kanto"), (0xC5, "Sevii"), (0xD5, "Hoenn"), (0x100, "Other")]  # FireRed's after Hoenn's, then Emerald's own
ENC = {c: i for i, c in enumerate(F.CHARS) if c != "\0"}
# pokeemerald-expansion's decompressor for its "smol" tiles (Brisk Emerald, Ceruleum, Crestfall). Once:
#   git clone --depth 1 --filter=blob:none --sparse https://github.com/rh-hideout/pokeemerald-expansion data-src/pokeemerald-expansion
#   git -C data-src/pokeemerald-expansion sparse-checkout set --no-cone '/tools/compresSmol/*'
#   make -C data-src/pokeemerald-expansion/tools/compresSmol compresSmol CXX=clang++
SMOL = os.path.join(ROOT, "data-src", "pokeemerald-expansion", "tools", "compresSmol", "compresSmol")


def enc(s):
    return bytes(ENC[c] for c in s)


class Rom(F.Rom):
    layout = None  # GAMES[...]["trainers"]: a hack's own struct Trainer (expansion_trainers())
    pics = None  # GAMES[...]["portraits"] (portrait())

    @functools.lru_cache(maxsize=None)
    def tile_data(self, ts):
        """pokeemerald-expansion also compresses tiles its own way ("smol": tANS-coded LZ, a header byte of mode 1-6),
        which its tools/compresSmol decodes (-d); built from data-src/pokeemerald-expansion (see SMOL)."""
        tiles = self.ptr(ts + 4)
        if not self.d[ts] or self.d[tiles] == 0x10 or self.game == "fr" or not 1 <= self.d[tiles] & 0xF <= 6:
            return super().tile_data(ts)  # (an FireRed binary hack's mislabelled tileset: drawn as stored)
        return self.unsmol(tiles)

    def unsmol(self, o):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "in"), "wb").write(self.d[o:o + 0x20000])
            subprocess.run([SMOL, "-d", os.path.join(d, "in"), os.path.join(d, "out")], check=True, capture_output=True)
            return open(os.path.join(d, "out"), "rb").read()

    def portrait(self, pic):
        """With GAMES "portraits" (pokeemerald-expansion's tables, which find_portraits() doesn't find): picture pic's
        record is stride bytes from the last, its palette pointer pals - pics bytes from its picture pointer; pictures
        LZ77 or smol, palettes LZ77 or 16 plain colours."""
        t = self.pics
        if t is None:
            return super().portrait(pic)
        p, pal = self.ptr(t["pics"] + t["stride"] * pic), self.ptr(t["pals"] + t["stride"] * pic)
        if p is None or pal is None:
            return None
        art = self.lz77(p) if self.d[p] == 0x10 else self.unsmol(p)
        return art, self.colors(pal, compressed=self.d[pal] == 0x10 and self.u32(pal) >> 8 == 0x20)

    def trainer_info(self, tid):
        t = self.layout
        if t is None:
            return super().trainer_info(tid)
        n = self.at["trainers"] + t["stride"] * tid
        party = self.ptr(n + t["party"])
        size = self.d[n + t["size"][0]] >> t["size"][1] & 7 if isinstance(t["size"], tuple) else self.d[n + t["size"]]
        step, sp, lv = t["mon"] or (0, 0, 0)
        mons = [(self.u16(party + step * j + sp), self.d[party + step * j + lv]) for j in range(min(size, 6))] if party and t["mon"] else []
        return self.d[n + t["class"]], self.d[n + t["pic"]], self.name(n, 12), mons


    """A FireRed or Emerald ROM whose tables are found by their shape (find_tables())."""

    def __init__(self, path):
        self.d = open(path, "rb").read()
        gf = self.d[0x108:0x120]  # Game Freak's header names the game a hack is built on
        self.game = "fr" if gf.startswith(b"pokemon red version\0") else "e" if gf.startswith(b"pokemon emerald version") else None
        assert self.game, f"{path}: not built on FireRed or Emerald"
        self.at = {}

    def ok(self, o, n=4):
        return 0 <= o <= len(self.d) - n


def tileset_format(r, maps):
    """(NMETA, NTILE, NPAL, MTSIZE, IDMASK) for import_frrom.build_atlas. Emerald has 512 metatiles, 512 tiles and 6
    palettes in a primary tileset, 2 layers to a metatile and 10 bits of metatile in a map grid cell; a hack may keep
    FireRed's 640 / 640 / 7 (Classic, a Kanto hack, also with 3 layers) or grow them (R.O.W.E.: 2048 metatiles, 12 bits).
    A primary tileset's metatiles are followed by their attributes, so the largest gap gives metatiles x layers; the
    tile split is the one that keeps the metatiles' tiles inside their tilesets."""
    prims = {m["ts"][0] for m in maps.values() if m["ts"][0] is not None}
    gap = max((r.ptr(t + 16) - r.ptr(t + 12) for t in prims if r.ptr(t + 12) is not None and r.ptr(t + 16) is not None
               and r.ptr(t + 16) > r.ptr(t + 12)), default=0)
    nmeta, size = next(((n, z) for n in (512, 640, 1024, 2048) for z in (16, 24) if n * z == gap), (None, 16))
    if nmeta is None:
        # a primary of a length of its own (Elite Redux's 600 metatiles): the map cells say how wide the metatile is.
        # Bit 11 is the top of Emerald's collision and never set there; where many cells set it, it is the secondary's
        # bit of a 12-bit metatile. Read as 10 bits, each secondary metatile drew as the primary's of the same
        # number: Elite Redux's towns in stripes, its rooms with black holes.
        cells = [r.u16(m["grid"] + 2 * j) for m in list(maps.values())[::5] for j in range(0, m["w"] * m["h"], 3)]
        nmeta = 2048 if 5 * sum(c >> 11 & 1 for c in cells) > len(cells) else 512
        if nmeta == 2048:
            print("  map cells hold 12 bits of metatile: 2048 to a primary tileset")
    mask = {512: 0x3FF, 640: 0x3FF, 1024: 0x7FF, 2048: 0xFFF}[nmeta]  # the metatiles, primary and secondary

    def tiles(ts):
        return len(r.tile_data(ts)) // 32 if r.ptr(ts + 4) is not None and r.d[ts] else None
    bad = {512: 0, 640: 0}
    for m in list(maps.values())[::5]:
        prim, sec = m["ts"]
        if None in (prim, sec) or not tiles(prim) or not tiles(sec):
            continue
        for i in {r.u16(m["grid"] + 2 * j) & mask for j in range(0, m["w"] * m["h"], 3)}:
            base = r.ptr(prim + 12) + size * i if i < nmeta else r.ptr(sec + 12) + size * (i - nmeta)
            for q in range(size // 2):
                t = r.u16(base + 2 * q) & 0x3FF
                for n in bad:
                    bad[n] += t >= tiles(prim) if t < n else t - n >= tiles(sec)
    ntile = 640 if bad[640] < bad[512] else 512
    return nmeta, ntile, 7 if ntile == 640 else 6, size, mask


def name_list(r, a, b, ia=None):
    """{index: name} of a table of names in fixed-size entries, held there or pointed to from the same spot in each
    (pokeemerald-expansion's items), found by two names in it, in capitals or as a hack writes them ("Master Ball").
    The table runs from the first entry holding a name to the last; ia: a's index, where it is the same in every hack."""
    def hits(name):
        out = []
        for v in (name, name.title()):
            for m in re.finditer(re.escape(enc(v) + b"\xff"), r.d):
                out.append((m.start(), False))
                p = (m.start() + 0x08000000).to_bytes(4, "little")
                out += [(x.start(), True) for x in re.finditer(re.escape(p), r.d) if x.start() % 4 == 0]
        return out

    def at(o, ref):
        return r.ptr(o) if ref else o
    best = (0, None)
    for pa, ref in hits(a):
        for pb, ref_b in hits(b):
            d = abs(pb - pa)
            if ref != ref_b or not 8 <= d <= 4096:
                continue
            for k in range(1, 9):  # a and b k entries apart
                if d % k or d // k < 8:
                    continue
                st = d // k
                lo = pa
                while is_name(r, at(lo - st, ref)) if r.ok(lo - st) else False:
                    lo -= st
                n = 0
                while r.ok(lo + st * n) and is_name(r, at(lo + st * n, ref)):
                    n += 1
                if ia is not None:  # the index is known: the table starts ia entries before a
                    lo, n = pa - st * ia, n - (pa - lo) // st + ia
                best = max(best, (n, (lo, st, ref)))
    if best[1] is None:
        return {}
    lo, st, ref = best[1]
    return {i: F.tidy(r.text(at(lo + st * i, ref), 40)) for i in range(best[0]) if is_name(r, at(lo + st * i, ref))}


def is_text(r, o, longest=24):
    """A short name in the game's characters (and its control codes: "{TEAM} Hideout"), ended by 0xFF."""
    if o is None or not r.ok(o, longest):
        return False
    f = r.d[o:o + longest]
    return 0xFF in f and 0 < f.index(0xFF) and all(c in (0, 0x53, 0x54) or c >= 0xFA or c < len(F.CHARS) and F.CHARS[c] != "\0"
                                                   for c in f[:f.index(0xFF)])


def is_name(r, o):
    """A name in a names table: text (is_text()) starting with a letter, a digit, "?" (item 0's "????????") or PK."""
    return is_text(r, o) and (0xA1 <= r.d[o] <= 0xAC or 0xBB <= r.d[o] <= 0xEE or r.d[o] == 0x53) and max(r.d[o:o + 24].split(b"\xff")[0] or b"\0") < 0xFA


def find_map_groups(r, least=15):
    """gMapGroups: the longest list of pointers to lists whose first entry is a map header (layout, events, ...), of at
    least `least` groups (Emerald Rogue has 9)."""
    def layout_ok(lay):
        if lay is None or lay % 4 or not r.ok(lay, 24):
            return False
        return 0 < r.s32(lay) <= 0x200 and 0 < r.s32(lay + 4) <= 0x200 and all(r.ptr(lay + k) is not None for k in (12, 16, 20))

    def group_ok(o):
        g = r.ptr(o) if r.ok(o) else None
        h = r.ptr(g) if g is not None and r.ok(g) else None
        return h is not None and h % 4 == 0 and r.ok(h) and layout_ok(r.ptr(h))
    best = (0, None)
    for m in re.finditer(rb"(?:...[\x08\x09]){%d,}" % least, r.d, re.S):
        for o in range(m.start() + (-m.start()) % 4, m.end() - 60 if least >= 15 else m.end() - 4 * least + 1, 4):
            k = 0
            while group_ok(o + 4 * k):
                k += 1
            if k >= least:
                best = max(best, (k, o))
                break
    assert best[1] is not None, "no map groups"
    return best[1]


def find_place_names(r, areas, maps, facts, ikey):
    """{map section: name}: the table of map section names (Emerald's gRegionMapEntries, 8-byte entries of x, y, width,
    height and a name pointer; FireRed's sMapNames, a list of pointers from Kanto's sections on; a hack's own), found
    through the guide's area names: runs of name pointers, at any stride, and shifts (the section a run's first entry
    is) that name most of the sections the maps use after the guide's areas; of those, the one under which most items
    the maps hold are where the guide says they are (a run of routes names routes at any shift: Emerald Adventure's
    starts at Petalburg, section 7)."""
    mapsecs = {m["mapsec"] for m in maps.values()}
    found = {}  # mapsec -> {area keys its maps' items are found in, by the guide}, per item
    for c, f in facts.items():
        for kind, x, y, data in f:
            if kind == "item" and data[0] in ikey:
                found.setdefault(maps[c]["mapsec"], []).append({F.key_of(re.sub(r"\s*\(.*\)$", "", l[0])) for l in ikey[data[0]].get("loc", [])})
    want = {F.key_of(re.sub(r"\s*\(.*\)$", "", a)) for a in areas}
    slots = set()
    for a in dict.fromkeys(re.sub(r"\s*\(.*\)$", "", a) for a in areas if not a.isupper()):
        for v in dict.fromkeys((a.upper(), a)):
            try:
                e = enc(v.replace("'", "’")) + b"\xff"
            except KeyError:
                continue
            for m in re.finditer(re.escape(e), r.d):
                p = (m.start() + 0x08000000).to_bytes(4, "little")
                slots |= {x.start() for x in re.finditer(re.escape(p), r.d) if x.start() % 4 == 0}
    cands, tried = [], set()
    for stride in range(4, 52, 4):
        for sl in sorted(slots):
            def named(o):
                return r.ok(o) and is_text(r, r.ptr(o))
            lo = sl  # the run, across a section or two with no name (Brisk Emerald's 0x57)
            while named(lo - stride) or named(lo - 2 * stride) or named(lo - 3 * stride):
                lo -= stride
            if (lo, stride) in tried:
                continue
            tried.add((lo, stride))
            names, o = [], lo
            while named(o) or named(o + stride) or named(o + 2 * stride):
                names.append(F.tidy(r.text(r.ptr(o), 40)) if named(o) else "")
                o += stride
            if len(names) < 20:
                continue
            for first in range(-len(names), 0x100):  # names[i] is section first + i
                score = sum(0 <= s - first < len(names) and F.key_of(names[s - first]) in want for s in mapsecs)
                cands.append((score, {s: names[s - first] for s in range(max(first, 0), first + len(names))}))
    assert cands, "no map section names"
    top = max(c[0] for c in cands)

    def agree(names):
        return sum(F.key_of(names.get(s, "")) in where for s, ws in found.items() for where in ws)
    return max((c for c in cands if c[0] >= top * 0.6), key=lambda c: (agree(c[1]), c[0]))[1]


def find_wild(r):
    """{map: methods} from gWildMonHeaders: 20-byte entries of group, number and four table pointers (land, water,
    Rock Smash, fishing; null for none), ended by group 0xFF. None if the hack changed it (time-of-day tables)."""
    best = (0, None)
    for m in re.finditer(rb"(?:[\x00-\x3f][\x00-\xff]\x00\x00(?:...[\x08\x09]|\x00{4}){4}){20,}", r.d, re.S):
        if m.start() % 4 == 0:
            best = max(best, ((m.end() - m.start()) // 20, m.start()))
    if best[1] is None:
        return None
    out, o = {}, best[1]
    while r.d[o] != 0xFF and o < best[1] + 20 * best[0]:
        names = ["Walk", "Surf", "Rock Smash", "Fish"]
        out[(r.d[o], r.d[o + 1])] = [names[j] for j in range(4) if r.ptr(o + 4 + 4 * j) is not None]
        o += 20
    return out if len(out) >= 20 else None  # a short run is something else (R.O.W.E., Classic: 1-2 "headers")


def find_trainers(r):
    """(gTrainers, count): the longest run of 40-byte trainers (Gen 3's struct Trainer: name at 4, party size at 0x20,
    party pointer at 0x24). None if the hack changed the struct."""
    def ok(o):
        return r.ok(o, 40) and r.d[o + 0x20] <= 6 and r.ptr(o + 0x24) is not None and (is_text(r, o + 4, 12) or r.d[o + 4] == 0xFF)
    best, seen = (0, None), set()
    for m in re.finditer(rb"[\x01-\x06]\x00\x00\x00...[\x08\x09]", r.d, re.S):
        o = m.start() - 0x20
        if o % 4 or o in seen or not ok(o):
            continue
        while ok(o - 40):
            o -= 40
        k = 0
        while ok(o + 40 * k):
            seen.add(o + 40 * k)
            k += 1
        best = max(best, (k, o))
    if best[0] < 100:
        return None
    k, o = best
    if r.d[o + 0x20] or r.d[o + 4] != 0xFF:  # trainer 0 (TRAINER_NONE) has no party pointer, so the run starts at 1
        o, k = o - 40, k + 1
    return o, k


def expansion_trainers(r, t):
    """(address of trainer 0's name, count) for a GAMES trainers layout: the anchor's record, then back to the first
    record holding a name (trainer 1), and on while records hold names."""
    for m in re.finditer(re.escape(enc(t["anchor"]) + b"\xff"), r.d):
        n = m.start()
        if r.ptr(n + t["party"]) is None:
            continue
        while is_text(r, n - t["stride"], 12):
            n -= t["stride"]
        k = 0
        while is_text(r, n + t["stride"] * k, 12) or r.d[n + t["stride"] * k] == 0xFF:
            k += 1
        return n - t["stride"], k + 1
    return None


def find_portraits(r, count):
    """(gTrainerFrontPicTable, gTrainerFrontPicPaletteTable): pictures {LZ77 data, size 0x800, tag n} for n = 0, 1, 2...,
    with the palettes {LZ77 data, tag n} right after them."""
    for m in re.finditer(rb"...[\x08\x09]\x00\x08\x00\x00...[\x08\x09]\x00\x08\x01\x00...[\x08\x09]\x00\x08\x02\x00", r.d, re.S):
        o = m.start()
        if o % 4:
            continue
        n = 0
        while r.ok(o + 8 * n + 8) and r.u16(o + 8 * n + 4) == 0x800 and r.u16(o + 8 * n + 6) == n:
            n += 1
        pal = o + 8 * n
        if all(r.ptr(pal + 8 * j) is not None and r.u16(pal + 8 * j + 4) == j and r.d[r.ptr(pal + 8 * j)] == 0x10 for j in range(min(n, 8))):
            return o, pal
    return None


def area_name(n, areas, prefer="", region=""):
    """A map section's name as the guide writes its area ("Route 1 (Part B)", "Safari Zone (Hoenn)"), or its own."""
    hits = [a for a in areas if F.key_of(re.sub(r"\s*\(.*\)$", "", a)) == F.key_of(n)]
    hits.sort(key=lambda a: (a.isupper(), F.key_of(prefer) not in F.key_of(a),  # "SHOAL CAVE": a second table
                             F.key_of(region) not in F.key_of(a)))
    return hits[0] if hits else n


def trips(r, start):
    """The maps a script sends the player to other than by a warp command of its own (those are script_facts()'s):
    where it points the next door (setwarp, setdynamicwarp), a dive or a fall (setdivewarp, setholewarp), Emerald's two
    later warps (warpmossdeepgym, warpwhitefade), and FireRed's Seagallop ferry's docks."""
    if start is None:
        return []
    lens = F.SCRIPT_LEN
    if r.game == "e":  # Emerald's commands after FireRed's 0xD2 and expansion's two longer ones, as tools/import_exrom.py has them
        lens = bytearray(F.SCRIPT_LEN[:0xD3]) + bytes([3, 1, 3, 1, 8, 1, 1, 1, 5, 2, 4, 4, 5, 8, 4, 6])
        if r.new_battle:
            lens[0xAA], lens[0xB6] = 10, 11
    out = []
    for op, a in F.walk(r, start, lens=lens):
        if op in (0x3E, 0x3F, 0x40, 0x41) or r.game == "e" and op in (0xD7, 0xE0):
            out.append((r.d[a], r.d[a + 1]))
        elif op == 0x25 and r.u16(a) == 0x17B and r.game == "fr" and r.ptr(F.SITES["ferry"][r.d[0xBC] & 1]) is not None:
            docks = r.ptr(F.SITES["ferry"][r.d[0xBC] & 1])  # sWarpDestinations, where FireRed's code holds it
            out += [tuple(r.d[docks + 4 * i:docks + 4 * i + 2]) for i in range(9)]
    return out


def read(slug, game):
    html = open(os.path.join(R.SRC, slug, "index.html"), encoding="utf-8").read()
    const = R.with_gaps(R.consts(html), slug)  # a guide's items read from its ROM (tools/import_romgaps.py) get pins too
    DATA, ITEMS = const("DATA"), const("ITEMS") or []
    r = Rom(os.path.join(ROMS, game["rom"]))
    print(f"{slug}: {game['rom']} ({'FireRed' if r.game == 'fr' else 'Emerald'})")
    r.at["map_groups"] = find_map_groups(r)
    maps = F.read_maps(r)
    if r.game == "e":
        r.NMETA, r.NTILE, r.NPAL, r.MTSIZE, r.IDMASK = game.get("format") or tileset_format(r, maps)
    ikey, by = {}, {}
    for x in ITEMS:
        by.setdefault(x["k"], x)
        by.setdefault(F.key_of(x["n"]), x)
        mt = re.match(r"^((?:TM|HM)\d+)\b", x["n"])
        if mt:
            by.setdefault(F.key_of(mt.group(1)), x)
    items = max((name_list(r, x, y) for x, y in (("MASTER BALL", "ULTRA BALL"), ("ULTRA BALL", "GREAT BALL"), ("POTION", "ANTIDOTE"))), key=len)
    blank = next((i for i in range(4) if items.get(i) == "????????"), 0)  # item 0, ITEM_NONE (a run can start early)
    items = {i - blank: nm for i, nm in items.items() if i >= blank}
    for n, nm in items.items():
        if F.key_of(nm) in by:
            ikey[n] = by[F.key_of(nm)]
    # pokeemerald-expansion's later trainerbattle has its intro text pointer 5 bytes in, where Gen 3's has it 6 bytes in
    # (after a type, trainer and local id): what most trainers' scripts hold there tells them apart
    starts = [o["script"] for m in maps.values() for o in m["objects"] if o["trainer"] and o["script"] is not None
              and r.d[o["script"]] == 0x5C]
    r.new_battle = sum(r.ptr(x + 5) is not None for x in starts) > len(starts) / 2
    live = {c: m for c, m in maps.items() if m["warps"] or m["conns"]}  # a hack's emptied maps have neither
    place_raw = find_place_names(r, [a["name"] for a in DATA], live, F.map_facts(r, live, set(live)), ikey)
    print(f"  map groups at {r.at['map_groups']:#x}, {len(place_raw)} map sections, {'new' if r.new_battle else 'Gen 3'} trainer battles, primary tilesets of {r.NMETA} metatiles ({r.MTSIZE // 8} layers) and {r.NTILE} tiles")

    # names: each map section's name as the guide writes its area ("Safari Zone (Hoenn)", "Mt. Moon")
    areas = [a["name"] for a in DATA]
    regions = game.get("regions") or (FR_REGIONS if r.game == "fr" else E_REGIONS)
    region_of = lambda s: game.get("rename", {}).get(*[next((n for top, n in regions if s < top), regions[-1][1])] * 2)

    def guide_name(s):
        return area_name(place_raw.get(s, ""), areas, game.get("prefer", ""), region_of(s))
    place_raw.update(game.get("sections", {}))
    place = {s: guide_name(s) for s in place_raw}

    # reachable(), from every map of the guide's areas; a hack on a new region keeps the original's maps, reached by
    # stray doors and scripts (Crestfall: all of Hoenn), so a place outside the guide's areas is reached only through
    # doors and connections, and an outdoor one only from a map of the guide's (a town with no wild Pokémon)
    seeds = [c for c, m in maps.items() if place.get(m["mapsec"]) in areas] \
        + [tuple(int(x) for x in k.split(".")) for k in game.get("seeds", [])]
    # a room: map type 8 (Brisk and Crestfall don't keep map types, every map reads 0: there a primary tileset no outdoor
    # map uses)
    outdoor = {m["ts"][0] for m in maps.values() if m["conns"]}
    typed = sum(m["type"] == 8 for m in maps.values()) >= 10
    inside = (lambda m: m["type"] == 8) if typed else (lambda m: m["ts"][0] not in outdoor)
    # (a hack with no map types has its rooms told by tileset, or a town outside the guide's areas gets no houses:
    # Brisk Emerald's Littleroot, Crestfall's Delmark City)
    room = (lambda m: m["type"] in (4, 5, 8)) if typed else inside

    scripts = lambda m: [o["script"] for o in m["objects"]] + [x["script"] for x in m["coords"]] \
        + [b["script"] for b in m["bgs"] if b["kind"] < 5] + F.map_scripts(r, m)

    F.PRET = os.path.join(ROOT, "data-src", "pokefirered" if r.game == "fr" else "pokeemerald")  # (for pret_labels())
    via = {}  # map -> the map whose door, connection or script first led to it

    def flood(seeds, block=()):
        reach, todo = set(seeds), list(seeds)
        while todo:
            c = todo.pop()
            m = maps[c]
            to = [(w["to"], False) for w in m["warps"]] + [(x[2], False) for x in m["conns"]]
            for s in scripts(m):
                to += [(t, True) for t in F.script_facts(r, s)[4] if t != "ferry"]
            for t, scripted in to:
                if t not in maps or t in reach or t in block:
                    continue
                if place.get(maps[t]["mapsec"]) not in areas and (scripted or not room(maps[t])
                                                                   and place.get(m["mapsec"]) not in areas):
                    continue
                reach.add(t)
                todo.append(t)
                via.setdefault(t, c)
        return {c for c in reach if c[0] < 0xFF and maps[c]["mapsec"] in place}
    reach = flood(seeds)
    # the base game's towns and routes left in the ROM under the hack's names for their sections (F.leftovers()) aren't
    # drawn. Nor is a map of the base game's the guide's area by its name alone, new or old (ROMDocs lists every table
    # the ROM holds: RiverTeal's two "Victory Road" maps are Emerald's, with Emerald's trainers), unless under its own
    # old name the guide lists Pokémon there the base game doesn't have: then the hack gave it encounters of its own
    # and uses it, by a way not seen here (Crestfall's Safari Zone: Emerald's maps, Pikipek and Glimmet). It is drawn where
    # the hack's own maps lead to it, by a door (a Pokémon Center it reuses) or a script's warp; with a door on an old
    # town or route it is that one's house or cave (Ceruleum's "Bammobo" rooms off Petalburg City; Crestfall's
    # "Whitecaps", the Cave of Origin, off Sootopolis). One that stands apart is drawn if a kept map's script sends the
    # player there some other way (trips(): RiverTeal's dive under the Abandoned Ship), or if the hack changed what is
    # in it (people, doors, signs: it uses the room, by a way not seen here), or if it is all the guide's area has
    # (Elysium's Jade Cave, Navel Rock's rooms with the hack's own encounters); one just as the base game has it, that
    # nothing reaches, is left out (Emerald's moving truck as Ceruleum's "Xatu's Nest", the S.S. Anne's cabins in Elysium).
    left, inherited, old, base_maps = F.leftovers(r, maps, reach, place_raw)
    if left:
        known = {F.key_of(n) for n in name_list(F.base_game(r.game)[0], "BULBASAUR", "IVYSAUR", 1).values()}
        new_mons = {a["name"] for a in DATA for row in a["rows"] for t in R.by_part(row).values() for _, e in R.flat(t)
                    if F.key_of(e[0]) not in known}  # areas whose lists hold a Pokémon the base game lacks
        own = flood([c for c in seeds if c not in base_maps or f"{c[0]}.{c[1]}" in game.get("seeds", [])
                     or c not in inherited and place[maps[c]["mapsec"]] in new_mons], left)
        gone = lambda c: c in left or c in old and c not in own
        was, reach, seen, apart = reach, set(own), set(), []
        for c in seeds:
            if c not in own and c not in seen and c not in left:
                part = flood([c], left | own)
                seen |= part
                if not any(gone(t) for k in part for t in [k] + [w["to"] for w in maps[k]["warps"]] + [x[2] for x in maps[k]["conns"]]):
                    apart.append(part)
        base = F.base_game(r.game)[1]
        events = lambda m: (sorted((o["x"], o["y"]) for o in m["objects"]), sorted((w["x"], w["y"], w["to"]) for w in m["warps"]),
                            sorted((b["x"], b["y"], b["kind"]) for b in m["bgs"]), sorted((e["x"], e["y"]) for e in m["coords"]))
        sent, tripped = {}, [1]
        while tripped:  # (a part a trip lands in sends the player on by its own scripts)
            sent.update({k: {t for s in scripts(maps[k]) for t in trips(r, s)} for k in reach if k not in sent})
            tripped = [p for p in apart if p & set().union(*sent.values())]
            apart = [p for p in apart if p not in tripped]
            reach |= set().union(*tripped)
        n = len(reach & inherited) - len(own & inherited)
        changed = [p for p in apart if any(k not in base or events(maps[k]) != events(base[k]) for k in p)]
        reach |= set().union(*changed)
        named = lambda cs: {place[maps[k]["mapsec"]] for k in cs if maps[k]["mapsec"] in place} & set(areas)
        only = [p for p in apart if p not in changed and named(p & inherited) - named(reach)]  # (a place of the hack's own naming)
        reach |= set().union(*only)
        print(f"  left out: {len(left)} of them and {len(was - reach - left)} maps off them or that nothing reaches; of the base game's "
              f"rooms under new names, {len(own & inherited)} are reached by a door or a warp, {n} by a scripted trip, "
              f"{len(set().union(*changed) & inherited)} are kept because the hack changed them, "
              f"{len(set().union(*only) & inherited)} because they are all an area of the guide's has: {sorted(set().union(*map(named, only)))}")
        # a room of the base game's still under the base game's place name, which isn't a place of the guide's (the
        # Pokémon Center 2F Crestfall's Veldtmoor City reuses, in a section it left as "Sootopolis City"): it is part
        # of the place whose door leads to it, so the base game's name doesn't show. Its label is pret's all the same.
        # Not a cave: the game itself shows that name on entering one (Ceruleum's Terra Cave).
        bplace, labels = F.base_game(r.game)[2], F.pret_labels(maps, place)
        stray = lambda c: c in base and place.get(maps[c]["mapsec"]) and place[maps[c]["mapsec"]] not in areas and inside(maps[c]) \
            and F.key_of(place_raw[maps[c]["mapsec"]]) == F.key_of(bplace.get(base[c]["mapsec"]) or "")
        moved = {}
        for c in sorted(reach):
            k = c
            while stray(k) and k in via:
                k = via[k]
            if stray(c) and not stray(k):
                moved[c] = maps[k]["mapsec"]
        if moved:
            print(f"  {len(moved)} rooms under the base game's place names, named for the place that leads to them: "
                  + ", ".join(sorted({f"{place[maps[c]['mapsec']]} -> {place[sec]}" for c, sec in moved.items()})))
        lost = named(was) - named(reach)  # the guide's areas that were on a map and are on none now
        for c, sec in moved.items():
            maps[c]["mapsec"] = sec
    else:
        labels, lost = F.pret_labels(maps, place), None
    print(f"  {len(maps)} maps, {len(reach)} reachable from {len(seeds)} in the guide's areas")

    room = F.room_labels(maps, reach, place, labels, True, floors=r.game == "fr")
    room.update({tuple(map(int, k.split("."))): v for k, v in game.get("labels", {}).items()})

    # tables: what it finds, it uses
    wild = find_wild(r)
    rows = {}
    # a room (inside()), in an area that has an outdoor map. A town's houses are rooms; Pokémon Tower, Power Plant and
    # the Tanoby chambers are all indoor and keep their tables
    out_areas = {place[maps[c]["mapsec"]] for c in reach if not inside(maps[c])}
    indoor = lambda nm, m: inside(m) and nm in out_areas
    for c in reach:
        nm, m = place[maps[c]["mapsec"]], maps[c]
        if wild is not None and c in wild or wild is None and nm in areas and not indoor(nm, m):
            rows[c] = [{"m": "Walk", "sub": ""}]
    # an all-indoor area with only water tables (S.S. Anne): the water is by its biggest map (the deck), not in the cabins
    water = {a["name"] for a in DATA if a["rows"] and all(x["m"] in ("Surf", "Fish", "Static") for x in a["rows"])}
    for nm in water - out_areas:
        mine = [c for c in rows if place[maps[c]["mapsec"]] == nm]
        for c in mine:
            if c != max(mine, key=lambda c: maps[c]["w"] * maps[c]["h"]):
                del rows[c]
    if game.get("trainers"):
        r.layout = game["trainers"]
        t = expansion_trainers(r, r.layout)
    else:
        t = find_trainers(r)
    if t:
        r.at["trainers"], r.at["trainer_count"] = t
        cls = name_list(r, "HIKER", "TEAM AQUA") if r.game == "e" else name_list(r, "HIKER", "BUG CATCHER")
        if cls:
            r.at["trainer_class_names"] = cls
        r.pics = game.get("portraits")
        pics = find_portraits(r, t[1]) if r.pics is None else (r.pics["pics"], r.pics["pals"])
        if pics:
            r.at["trainer_pics"], r.at["trainer_pals"] = pics
            assert r.portrait(0) and len(r.portrait(0)[0]) >= 0x800, f"no trainer picture 0 at {pics[0]:#x}"
    name_of = name_list(r, "BULBASAUR", "IVYSAUR", 1) or name_list(r, "POOCHYENA", "MIGHTYENA", 261)  # Ceruleum: no Bulbasaur
    name_of.pop(0, None)
    print(f"  wild headers {'found' if wild is not None else 'not found (areas show their tables on every map but rooms)'}, "
          f"trainers {t[1] if t else 'not found'}{', portraits' if 'trainer_pics' in r.at else ''}, "
          f"{len(name_of)} species, {len(ikey)} of the guide's items")

    facts = F.map_facts(r, maps, reach)
    ad, imgs = F.build_atlas(r, maps, reach, rows, facts, lambda c: (place[maps[c]["mapsec"]], room.get(c, "")),
                             lambda m: region_of(m["mapsec"]), name_of, ikey, place)
    # each map's own rows of its area: the guide's floors and parts ("1F", "B1F") matched to the room label
    subs = {a["name"]: [x.get("sub", "") for x in a["rows"] if x.get("sub")] for a in DATA}
    for e in ad["maps"]:
        e.pop("ws", None)
        # (a guide may write "Stevens Room" for the room labelled "Steven's Room": the apostrophe isn't compared)
        bare = lambda s: F.key_of(s.replace("'", "").replace("’", ""))
        mine = [s for s in dict.fromkeys(subs.get(e["name"], [])) if e.get("roomLabel") and bare(s) == bare(e["roomLabel"])]
        if e["wl"] and mine:
            e["ws"] = mine
    # an area whose maps the leftover rule left out whole (by its name, or the maps GAMES "areas" gives it) was the
    # base game's: its list is the base game's too, and import_romdocs leaves it out ("hide")
    table, drawn = game.get("areas") or {}, {e["key"] for e in ad["maps"]}
    if lost is not None:
        lost |= {a for a, w in table.items() if not drawn & set(w)}
        table = {a: {k: v for k, v in w.items() if k in drawn} if isinstance(w, dict) else [k for k in w if k in drawn]
                 for a, w in table.items() if a not in lost}
        ad["hide"] = sorted(lost - {e["name"] for e in ad["maps"]} - set(table))
        if ad["hide"]:
            print(f"  lists to hide, their places left out as the base game's: {', '.join(ad['hide'])}")
    R.alias_areas(ad["maps"], table)
    unnamed = sorted({e["name"] for e in ad["maps"]} - set(areas))
    print(f"  areas with maps: {len({e['name'] for e in ad['maps']} & set(areas))} of {len(areas)}; "
          f"places not among the guide's areas: {len(unnamed)}")
    return ad, imgs


def merge(parts):
    """One Atlas from several (a game in several ROMs): each one's maps, pictures, trainers and portraits after the
    ones before, and every index into them moved along."""
    out, imgs = {"maps": [], "trainers": [], "portraits": [], "other": []}, []
    out["flagsAt"] = parts[0][0].get("flagsAt")
    for part, (ad, im) in enumerate(parts):
        mo, to, po, io = len(out["maps"]), len(out["trainers"]), len(out["portraits"]), len(imgs)
        for e in ad["maps"]:
            if part:
                e["romPart"] = part  # its map numbers repeat the first ROM's: Follow tells them apart by where you were
            e["id"] += mo
            e["im"] += io
            e["links"] = [[d, t, [i + mo for i in ids]] for d, t, ids in e["links"]]
            for p in e["pins"]:
                if p[0] == "warp":
                    p[4][0] += mo
                elif p[0] == "trainer":
                    p[6] += to
            out["maps"].append(e)
        for t in ad["trainers"]:
            if t["pic"] is not None:
                t["pic"] += po
            out["trainers"].append(t)
        out["portraits"] += ad["portraits"]
        out["other"] += [i + mo for i in ad["other"]]
        imgs += im
    # (a list is hidden only if no part of the game has a map for it)
    out["hide"] = sorted(set().union(*(ad.get("hide", []) for ad, _ in parts))
                         - {n for e in out["maps"] for n in [e["name"]] + [a[0] for a in e.get("areas", [])]})
    return out, imgs


def main(args):
    slugs = sorted(GAMES) if args == ["--all"] else args
    if not slugs or any(s not in GAMES for s in slugs):
        sys.exit(__doc__)
    os.makedirs(OUT, exist_ok=True)
    for slug in slugs:
        game = GAMES[slug]
        ad, imgs = merge([read(slug, {**game, **part}) for part in game.get("parts", [{}])])
        json.dump({"ATLASDATA": ad, "ATLASIMGS": imgs}, open(os.path.join(OUT, slug + ".json"), "w"))


if __name__ == "__main__":
    main(sys.argv[1:])
