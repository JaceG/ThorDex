#!/usr/bin/env python3
"""Builds the guide pack for Pokémon Monomyth (Team Monomyth, v1.2) from its ROM.

  python3 tools/import_monomyth.py               # data-src/roms/monomyth.gba -> data-src/packs/monomyth/
  python3 -I tools/make_pack.py data-src/packs/monomyth data-src/packs-out

Monomyth is rebuilt from source with its own engine: no RHHEXP header (so not tools/import_exrom.py), Game Freak's
header pointers overwritten (so not import_frrom's code sites), no public source. Every table is found by what it
holds (as tools/import_frdecomp.py does), and the ones whose records differ from Emerald's are copied, translated, to
the end of the ROM image in Emerald's layout, so import_frrom.build() reads them as it reads any Emerald hack:

- species info: 24 bytes (stats; Game Freak types; catch rate, gender, egg cycles, friendship, growth; both egg groups
  in one byte; exp yield in 9 bits; the held item in 10 bits and the HP EV above it; the other EVs and body colour in
  bytes 18-19; three abilities, the third hidden), to Emerald's 28.
- moves: 16 bytes (power, type, accuracy, PP, effect chance, target, priority, category...), to Emerald's 12 with the
  category where a physical/special split patch keeps it.
- learnsets: {move, level} u16 pairs ended by 0xFFFF (moves past 511), to CFRU's 3-byte entries.
- Pokédex entries: 40 bytes (a 14-byte category), to Emerald's 32; pictures: expansion's "smol" compression, to LZ77.
- species names: copied with blank slots after the 404th, where the move names follow.
- region map: 206 sections, some unnamed (pointer 0), to entries that all point to a name.
- items: the pocket in byte 3's top bits, written back as the pocket number.
- evolutions: 8 eight-byte entries a species with Monomyth's own method numbers; build() gets an empty table and the
  edges are made here (EVOS). Trainers: Gen 3's record, party members of 12 (20 with moves) bytes, a word first;
  levels stored as 75-85 (trainer_info()).
Each address is printed, and find_tables() asserts what it checks; check_monomyth() holds facts read by hand.
"""
import hashlib, os, re, struct, sys

import import_exrom as X
import import_frdecomp as D
import import_frrom as F
import import_romatlas as A
import import_romdocs

HACK = {"slug": "monomyth", "name": "Monomyth", "sha1": "742e62ffa5a8d607171fdb8477eb1f417dc36086",
        "credit": "Pokédex, encounters, items, maps and sprites read from the Pokémon Monomyth ROM (by Team Monomyth).",
        "date": "2026-10-30", "rev": 1}  # v1.2's release (christian-hacks-triage); rev 1: item balls
NSPECIES, NTM = 405, 51  # species slots 0-404 (the move names follow); TM01-TM50 and TM00, then 8 HMs
ITCATS = ["Items", "Medicine", "Poké Balls", "Battle Items", "TMs & HMs", "Berries", "Key Items"]  # pockets 1-7 (sPocketNames)
# Monomyth's evolution methods, read from its table: EVO_* to 30 as pokeemerald-expansion numbers them (Tangrowth by
# AncientPower, Magnezone in four places, Froslass by Dawn Stone); 32 levels up holding an item (Politoed by King's
# Rock, Gliscor by Razor Fang, Exegglint by Electric Seed); 31, 33 and 34 are shown as a special condition
EVOS = {1: "Level up with high friendship", 2: "Level up with high friendship (day)", 3: "Level up with high friendship (night)",
        4: "Lv. {p}", 5: "Trade", 6: "Trade holding {item}", 7: "Use {item}", 8: "Lv. {p} with Attack higher than Defense",
        9: "Lv. {p} with Attack equal to Defense", 10: "Lv. {p} with Attack lower than Defense", 16: "Lv. {p} (female)",
        17: "Lv. {p} (male)", 18: "Lv. {p} at night", 19: "Lv. {p} during the day", 21: "Level up holding {item} during the day",
        22: "Level up holding {item} at night", 23: "Level up knowing {move}", 25: "Level up in {sec}", 26: "Use {item} (male)",
        27: "Use {item} (female)", 28: "Lv. {p} in the rain", 29: "Level up with {species} in the party",
        30: "Lv. {p} with a Dark-type Pokémon in the party", 32: "Level up holding {item}"}


class Rom(A.Rom):
    game = "e"

    def __init__(self, path):
        self.d = bytearray(open(path, "rb").read())
        self.at, self.rev, self.start_site = {}, 0, None

    def put(self, blob):
        """Appends blob (word-aligned) past the ROM's end; its offset."""
        self.d += bytes(-len(self.d) % 4)
        o = len(self.d)
        self.d += blob
        return o

    def trainer_info(self, tid):
        """Gen 3's struct Trainer; a party member is a word (0 in most), IVs, level, species, held item, then 4 moves
        where partyFlags bit 0 says so. Levels are stored as 75-85 for every trainer, so they're relative: shown as
        the level cap (80) plus or minus (a guess, as Emerald Imperium's 200-204)."""
        o = self.at["trainers"] + 40 * tid
        size, party, step = self.d[o + 0x20], self.ptr(o + 0x24), 20 if self.d[o] & 1 else 12
        mons = []
        for j in range(min(size, 6) if party is not None else 0):
            sp, lv = self.u16(party + step * j + 8), self.u16(party + step * j + 6)
            if 0 < sp < NSPECIES and 70 <= lv <= 90:
                mons.append((sp, "cap" if lv == 80 else f"cap{lv - 80:+d}".replace("-", "−")))
        return self.d[o + 1], self.d[o + 3], self.name(o + 4, 12), mons


def one(name, xs):
    assert len(set(xs)) == 1, f"{name}: {[hex(x) for x in xs]}"
    return xs[0]


def find_tables(r):
    """r.at: every table, found by its content (the ROM's own records, before any translation)."""
    at, al = r.at, D.aligned
    at["species_names"] = one("species_names", D.name_table(r, "Kotora", "Raitora", 11))
    at["move_names"] = one("move_names", D.name_table(r, "Pound", "Karate Chop", 13))
    at["ability_names"] = one("ability_names", D.name_table(r, "Harvest", "Rain Dish", 13))  # its own order
    r.nmoves = F.count_names(r, at["move_names"], 13)
    assert r.nmoves == 680, r.nmoves
    # moves (16 bytes): move 0 empty, Pound 40 Normal 100% 35 PP, Karate Chop 50 Fighting 100% 25 PP
    at["moves"] = one("moves", [m.start() for m in re.finditer(re.escape(bytes(16) + bytes.fromhex("28006423")), r.d)
                                if m.start() % 2 == 0 and r.d[m.start() + 32:m.start() + 36] == bytes.fromhex("32016419")])
    at["move_descs"] = one("move_descs", D.text_ptrs(r, "The target is physically pounded", False))
    at["ability_descs"] = one("ability_descs", [o for o in D.text_ptrs(r, "No special ability.")  # (and a copy of the
                                                              # first, its others junk)
                                                              if re.fullmatch(r"[\w .,'’%/!-]+", r.text(r.ptr(o + 4) or 0))])
    # species info (24 bytes): entry 0 empty, Kotora 80/55/50/40/55/60 Electric
    at["species_info"] = one("species_info", [o - 24 for o in al(r, bytes.fromhex("5037322837 3c0d0d")) if not any(r.d[o - 24:o])])
    # learnsets: a pointer a species to {move, level} pairs; Kotora's starts ThunderShock 1, Leer 1
    kot = al(r, bytes.fromhex("540001002b000100"), 2)
    at["learnsets"] = one("learnsets", [p - 4 for o in kot for p in al(r, struct.pack("<I", o + 0x08000000)) if r.ptr(p - 4) is not None])
    # evolutions: 64 bytes a species; Growlithe (15) to Arcanine (16) by Fire Stone, Exeggcute (13) to Exeggutor (14)
    # by Leaf Stone two rows before
    at["items"] = one("items", D.name_table(r, "Master Ball", "Ultra Ball", 32))  # (its names: each record's byte 6)
    item = {r.name(at["items"] + 32 * i, 14): i for i in range(1, 450)}
    at["evolutions"] = one("evolutions", [o - 64 * 15 for o in al(r, struct.pack("<4H", 7, item["Fire Stone"], 16, 0))
                                          if r.d[o - 128:o - 120] == struct.pack("<4H", 7, item["Leaf Stone"], 14, 0)])
    # sTMHMMoves: TM01-TM50, TM00 (K-Scissor), then the 8 HMs: Cut, Fly, Surf, Strength, Rock Smash, Waterfall, Dive
    # (its own move numbers past 200), Rock Climb
    hms = al(r, struct.pack("<8H", 15, 19, 57, 70, 246, 127, 288, 426), 2)
    at["tm_moves"] = one("tm_moves", [o - 2 * NTM for o in hms])
    # TM compatibility (8 bytes a species): entry 0 empty, Kotora's
    at["tm_compat"] = one("tm_compat", [o - 8 for o in al(r, bytes.fromhex("82c6d7cc031dc900")) if not any(r.d[o - 8:o])])
    at["egg_moves"] = one("egg_moves", [o for o in al(r, struct.pack("<H", 20001), 2)
                                        if all(v < r.nmoves or 20000 < v < 20000 + NSPECIES for v in struct.unpack_from("<20H", r.d, o))])
    # species to Pokédex number ([species - 1]), Kotora 64, Raitora 65, Farfetch'd 185, Madame 186: two equal copies
    # (regional and national)
    at["dex_num"] = al(r, struct.pack("<4H", 64, 65, 185, 186), 2)[-1]
    # Pokédex entries (40 bytes, [number - 1]): No. 1 Marmroot "Groundhog", No. 2 "Burrowing"
    gh = al(r, A.enc("Groundhog") + b"\xff", 1)
    at["dex_entries"] = one("dex_entries", [o - 40 for o in gh if r.d[o + 40:o + 50] == A.enc("Burrowing") + b"\xff"])
    # sprite sheets {picture, 0x800, species}: the back pictures right before the palettes {LZ77, species} and shiny
    # palettes (tags 5000 on); the front pictures the other table of them
    def run(o, tag, step=0):
        n = 0
        while r.ptr(o + 8 * n) is not None and r.u16(o + 8 * n + 4 + 2 * step) == tag + n:
            n += 1
        return n
    sheets = [m.start() for m in re.finditer(rb"...[\x08\x09]\x00\x08\x00\x00...[\x08\x09]\x00\x08\x01\x00", r.d, re.S) if m.start() % 4 == 0]
    back = one("back_pics", [o for o in sheets if run(o, 0, 1) == NSPECIES and run(o + 8 * NSPECIES, 0) > NSPECIES])
    at["back_pics"], at["palettes"] = back, back + 8 * NSPECIES
    at["shiny_palettes"] = at["palettes"] + 8 * run(at["palettes"], 0)
    assert r.u16(at["shiny_palettes"] + 4) == 5000, hex(at["shiny_palettes"])
    at["front_pics"] = one("front_pics", [o for o in sheets if o != back and run(o, 0, 1) >= NSPECIES])
    # trainer pictures: the LZ77 sheets of fewer, their palettes after them
    k, at["trainer_pics"] = max((run(o, 0, 1), o) for o in sheets if r.d[r.ptr(o)] == 0x10 and run(o, 0, 1) < NSPECIES)
    at["trainer_pals"] = at["trainer_pics"] + 8 * k
    # trainer classes (13 bytes): 0 and 1 "PKMN Trainer", 2 Spelunker, 3 Gangster
    at["trainer_class_names"] = one("trainer_class_names", [o - 13 for o in D.name_table(r, "Spelunker", "Gangster", 13)])
    at["item_icons"] = X.find_item_icons(r, [i for i in item.values()])
    at["map_groups"] = A.find_map_groups(r)
    r.nspecies = NSPECIES
    at["wild"], size, _ = X.find_wild(r)
    assert size == 20, size
    found = A.find_trainers(r)
    assert found and found[1] >= 1000, found
    at["trainers"] = found[0]
    # gRegionMapEntries: the run find_region_map() finds, widened over unnamed sections (pointer 0) and named ones
    # around it; section 0 Chamomile Town
    rm, _ = X.find_region_map(r)
    named = lambda o: r.ptr(o + 4) is not None and A.is_text(r, r.ptr(o + 4), 40)  # (some 0 by 0: Caelum)
    empty = lambda o: not any(r.d[o:o + 8])
    while named(rm - 8) or empty(rm - 8):
        rm -= 8
    while empty(rm):
        rm += 8
    n = 0
    while named(rm + 8 * n) or empty(rm + 8 * n):
        n += 1
    at["region_map"], r.nsec = rm, n
    # sTileBitAttributes: 47 of Emerald's first 64 behaviours' flags agree (import_exrom.find_tile_flags() asks 48)
    v = open(os.path.join(F.ROMS, "emerald.gba"), "rb").read()
    t = v[F.gen3_sites("e")[0]["tile_flags"][0]:][:0x40]
    best = max((sum(x == y for x, y in zip(r.d[m.start() - p:m.start() - p + 0x40], t)), m.start() - p)
               for p in range(0, 0x40, 8) for m in re.finditer(re.escape(t[p:p + 8]), r.d))
    assert best[0] >= 0x2C, best
    at["tile_flags"] = best[1]
    # WarpToPlayersRoom-like new game warp (import_frdecomp's search): movs r0, #group; movs r1, #num before
    # SetWarpDestination, WarpIntoMap
    starts = []
    for m in re.finditer(rb"\x01\xb0\x01\xbc\x00\x47", r.d):
        e = m.start() - 8
        if e % 2 or r.d[e + 1] & 0xF8 != 0xF0 or r.d[e + 5] & 0xF8 != 0xF0:
            continue
        ins = {}
        for h in range(e - 20, e, 2):
            ins.setdefault(r.d[h + 1], r.d[h])
        if ins.get(0x22) == 1 and ins.get(0x42) == 0x52 and 0x20 in ins and 0x21 in ins and 0x23 in ins:
            starts.append((ins[0x20], ins[0x21]))
    r.start = one("new game warp", starts)


def lz77_plain(data):
    """data as GBA LZ77 of literal blocks only (no compression): what import_frrom's lz77() reads."""
    out = bytearray(struct.pack("<I", 0x10 | len(data) << 8))
    for i in range(0, len(data), 8):
        out += b"\0" + data[i:i + 8]
    return bytes(out)


def translate(r):
    """Copies the tables whose records aren't Emerald's, in Emerald's layout, past the ROM's end (the module's
    docstring); r.at then points at the copies. Returns what build() can't carry: {species: (exp yield, hidden
    ability)}."""
    at, extra = r.at, {}
    # species names: blank (0xFF) past the last slot
    names = r.d[at["species_names"]:at["species_names"] + 11 * NSPECIES]
    at["species_names"] = r.put(names + b"\xff" * 11 * 64)
    # species info, 24 bytes to 28
    out = bytearray(28 * 4096)
    for sp in range(NSPECIES):
        b = r.d[at["species_info"] + 24 * sp:at["species_info"] + 24 * sp + 24]
        w = b[16] | b[17] << 8
        ev = b[17] >> 6 | (b[18] & 3) << 2 | (b[18] >> 2 & 3) << 4 | (b[18] >> 4 & 3) << 6 | (b[18] >> 6) << 8 | (b[19] & 3) << 10
        exp = (b[14] | b[15] << 8) & 0x1FF
        s = bytes(b[0:9]) + bytes([min(exp, 255)]) + struct.pack("<HHH", ev, (w & 0x3FFF) >> 4, 0) \
            + bytes([b[9], b[10], b[11], b[12], b[13] & 15, b[13] >> 4, b[20], b[21], 0, b[19] >> 2 & 15])
        out[28 * sp:28 * sp + 28] = s
        extra[sp] = (exp, b[22])
    out[28 * NSPECIES:] = b"\xff" * (len(out) - 28 * NSPECIES)  # past the species: no sane record (build() stops there)
    at["species_info"] = r.put(out)
    # moves, 16 bytes to 12: effect (unread), power, type, accuracy, PP, chance, target, priority, flags, -, category
    out = bytearray()
    for i in range(r.nmoves):
        m = r.d[at["moves"] + 16 * i:at["moves"] + 16 * i + 16]
        out += bytes([0, m[0], m[1], m[2], m[3], m[4], m[5], m[6], m[10], 0, m[7] if i else 0, 0])
    at["moves"] = r.put(out)
    # learnsets: {u16 move, u16 level} ... 0xFFFF to {u16 move, u8 level} ... level 0xFF
    ptrs = []
    for sp in range(NSPECIES):
        p, lv = r.ptr(at["learnsets"] + 4 * sp), bytearray()
        while p is not None and r.u16(p) != 0xFFFF and len(lv) < 3 * 64:
            lv += struct.pack("<HB", r.u16(p), r.u16(p + 2))
            p += 4
        ptrs.append(r.put(bytes(lv + b"\0\0\xff")))
    at["learnsets"] = r.put(b"".join(struct.pack("<I", p + 0x08000000) for p in ptrs))
    # Pokédex entries, 40 bytes to 32 (the category kept 14 bytes: DEX below)
    out = bytearray()
    for no in range(400):
        e = r.d[at["dex_entries"] + 40 * no:at["dex_entries"] + 40 * no + 40]
        out += e[:24] + bytes(8)
    at["dex_entries"] = r.put(out)
    r.DEX = (14, 14, 16, 20)
    # pictures: smol to LZ77
    for t in ("front_pics", "back_pics"):
        out = bytearray()
        for sp in range(NSPECIES):
            p = r.ptr(at[t] + 8 * sp)
            pic = lz77_plain(r.unsmol(p)[:0x800]) if sp else lz77_plain(bytes(0x800))
            out += struct.pack("<IHH", r.put(pic) + 0x08000000, 0x800, sp)
        at[t] = r.put(out)
    # region map: unnamed sections get an empty name
    blank = r.put(b"\xff")
    out = bytearray()
    for s in range(r.nsec):
        o = at["region_map"] + 8 * s
        out += r.d[o:o + 4] + struct.pack("<I", (r.ptr(o + 4) if r.ptr(o + 4) is not None else blank) + 0x08000000)
    at["region_map"] = r.put(out + bytes(8))
    # map grids: most layouts' are LZ77 (510 bytes of a 15 x 17 room...), copied out raw
    maps, head = F.read_maps(r), {}
    for g in range(64):
        base = r.ptr(at["map_groups"] + 4 * g)
        for n in range(256 if base is not None else 0):
            if (g, n) in maps:
                head[(g, n)] = r.ptr(base + 4 * n)
    packed = 0
    for lay in {r.ptr(h) for h in head.values()}:
        grid, size = r.ptr(lay + 12), 2 * r.s32(lay) * r.s32(lay + 4)
        if r.d[grid] == 0x10 and r.u32(grid) >> 8 == size:
            r.d[lay + 12:lay + 16] = struct.pack("<I", r.put(r.lz77(grid)) + 0x08000000)
            packed += 1
    print(f"  {packed} map grids LZ77-compressed")
    maps = F.read_maps(r)
    # a room in an unnamed section (the starters' lab, MAPSEC_DYNAMIC's rooms) takes the section its door leads to,
    # as the game's map name popup shows the last place's name
    unnamed = {s for s in range(r.nsec) if r.ptr(r.at["region_map"] + 8 * s + 4) == blank}
    for _ in range(4):  # (a room inside such a room)
        for c, m in maps.items():
            if r.d[head[c] + 0x14] in unnamed:
                to = [r.d[head[w["to"]] + 0x14] for w in m["warps"] if w["to"] in head]  # where its doors lead,
                to += [r.d[head[o] + 0x14] for o, x in maps.items() if any(w["to"] == c for w in x["warps"])]  # or come from
                to += [r.d[head[o] + 0x14] for o, x in maps.items() if any(c in F.script_facts(r, s)[4] for s in  # or its scripts
                       [ob["script"] for ob in x["objects"]] + [e["script"] for e in x["coords"]] + F.map_scripts(r, x))]
                to = [s for s in to if s not in unnamed]
                if to:
                    r.d[head[c] + 0x14] = to[0]
    # items: byte 3's pocket (top 5 bits) as the pocket number, at -3 from the name
    # (to the last name before 8 that aren't: its "çèé Case" has a glyph count_names() refuses)
    ok = [i for i in range(1, 600) if re.fullmatch(r"[A-Za-z0-9çèé][\w .,'’&:/♂♀-]*", r.name(at["items"] + 32 * i, 14))]
    r.nitems = next(i for i in ok if i + 8 not in ok and not any(i < j <= i + 8 for j in ok)) + 1
    for i in range(1, r.nitems):
        o = at["items"] + 32 * i - 3
        r.d[o] >>= 3
    r.ITEM = (32, 14, -2, 22, -3)  # from the name: price, description, pocket
    # evolutions: build() reads none (EVOS here)
    r.evo_table, at["evolutions"] = at["evolutions"], r.put(bytes(40 * NSPECIES))
    r.fairy = 18
    r.d = bytes(r.d)
    return extra


def species_of(r, c):
    """{species: its DX entry}: build() keeps the species with a name, in species order, then sorts them by Pokédex
    number (No. 0 last); checked by each entry's stats."""
    sps = [sp for sp in range(1, NSPECIES) if not re.fullmatch(r"\?*", r.name(r.at["species_names"] + 11 * sp, 11))]
    sps.sort(key=lambda sp: (r.u16(r.at["dex_num"] + 2 * (sp - 1)) == 0, r.u16(r.at["dex_num"] + 2 * (sp - 1))))
    assert len(sps) == len(c["DX"]), (len(sps), len(c["DX"]))
    for sp, e in zip(sps, c["DX"]):
        b = r.d[r.at["species_info"] + 28 * sp:]
        assert e["s"] == [b[0], b[1], b[2], b[4], b[5], b[3]] and e["no"] == r.u16(r.at["dex_num"] + 2 * (sp - 1)), (sp, e["n"])
    return dict(zip(sps, c["DX"]))


def evolutions(r, c, dx):
    """c["EDGES"] from Monomyth's own table (64 bytes a species: 8 entries {method, parameter, species, -})."""
    key = {sp: e["k"] for sp, e in dx.items()}
    move = lambda i: c["MV"].get(f"m{i}", {}).get("n", i)
    item_name = {i: r.name(r.at["items"] + 32 * i, 14) for i in range(1, r.nitems)}
    place = {s: r.text(r.ptr(r.at["region_map"] + 8 * s + 4)) for s in range(r.nsec)}
    for sp in sorted(key):
        for j in range(8):
            o = r.evo_table + 64 * sp + 8 * j
            how, prm, to = r.u16(o), r.u16(o + 2), r.u16(o + 4)
            if not how or how == 0xFFFF or to not in key:
                continue
            text = EVOS.get(how, "Special condition" if not prm else f"Special condition ({prm})")  # (31, 33, 34: logged)
            text = text.format(p=prm, item=item_name.get(prm, prm), move=move(prm), sec=place.get(prm, prm),
                               species=dx[prm]["n"] if prm in dx else prm)
            edge = {"a": key[sp], "b": key[to], "t": text, "mg": 0}
            if edge not in c["EDGES"]:  # (Magnezone: three map sections named Mt. Thunder)
                c["EDGES"].append(edge)


def main(args):
    if args:
        sys.exit(__doc__)
    path = os.path.join(F.ROMS, "monomyth.gba")
    sha = hashlib.sha1(open(path, "rb").read()).hexdigest()
    if sha != HACK["sha1"]:
        print(f"warning: {path} is not the ROM this was checked against (SHA-1 {sha})")
    r = Rom(path)
    print(f"{path}: {r.d[0xA0:0xAC].decode('ascii', 'replace').strip(chr(0))}, Monomyth's own engine")
    find_tables(r)
    for k, v in r.at.items():
        print(f"  found {k:20s} {v + 0x08000000:#09x}")
    extra = translate(r)
    c = F.build(r, kanto="Athanto", tutors=False)
    c["ITCATS"], c["DAYPARTS"] = ITCATS, []
    # what build() can't hold: exp yields past 255, hidden abilities, TM00, evolutions
    dx = species_of(r, c)
    for sp, e in dx.items():
        exp, hidden = extra[sp]
        e["ex"] = exp
        name = r.name(r.at["ability_names"] + 13 * hidden, 13)
        if hidden and name not in [a[0] for a in e["ab"]]:
            e["ab"].append([name, r.text(r.ptr(r.at["ability_descs"] + 4 * hidden)), 1])
    tm00 = f"m{r.u16(r.at['tm_moves'] + 2 * (NTM - 1))}"  # build() reads "TM00" as TM -1 and calls slot 51 TM51
    for it in c["ITEMS"]:
        if it["n"].startswith("TM00 "):
            it.update({"n": "TM00 " + c["MV"][tm00]["n"], "mv": tm00})
    for e in c["DX"]:
        e["tm"] = [["TM00" if t == "TM51" else t, m] for t, m in e["tm"]]
    evolutions(r, c, dx)
    globals()["check_monomyth"](c)
    c.update({"HACKNAME": HACK["name"], "CREDIT": HACK["credit"], "PACKDATE": HACK["date"], "PACKREV": HACK["rev"]})
    import_romdocs.import_guide(HACK["slug"], {}, page=("", lambda name: c.get(name)))


def check_monomyth(c):
    """Facts read by hand from the ROM's records (offsets as find_tables() prints them)."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert len(c["DX"]) == 401 and c["start"] == (5, 0)
    m = dx["marmroot"]  # No. 1, the Groundhog Pokémon
    assert m["no"] == 1 and (m["cat"], m["h"], m["w"]) == ("Groundhog", 4, 85) and m["tx"].startswith("Marmroot will bury itself")
    g = dx["growlithe"]  # species 15: 55/70/45/60/70/50, Fire, Intimidate / Flash Fire / Justified (hidden), Charcoal
    assert g["s"] == [55, 70, 45, 70, 50, 60] and g["t"] == ["fire"] and g["ev"] == [0, 1, 0, 0, 0, 0]
    assert [a[0] for a in g["ab"]] == ["Intimidate", "Flash Fire", "Justified"] and g["ab"][2][2] == 1 and g["hi"][0][0] == "Charcoal"
    t = dx["tyranitar"]  # exp yield 270 (9 bits), 3 Attack EVs, Rock/Dark
    assert t["ex"] == 270 and t["ev"] == [0, 3, 0, 0, 0, 0] and t["t"] == ["rock", "dark"]
    assert dx["kotora"]["lv"][:2] == [[1, "m84"], [1, "m43"]] and ["TM02", "m6"] in dx["kotora"]["tm"]
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("growlithe", "arcanine")] == "Use Fire Stone" and edges[("tangela", "tangrowth")] == "Level up knowing AncientPower"
    assert edges[("exeggcute", "exegglint")] == "Level up holding Electric Seed" and edges[("snorunt", "froslass")] == "Use Dawn Stone (female)"
    items = {i["k"]: i for i in c["ITEMS"]}
    assert items["potion"]["pr"] == 300 and c["ITCATS"][items["potion"]["c"]] == "Medicine"
    assert items["tm00"]["n"] == "TM00 K-Scissor" and items["hm08"]["n"] == "HM08 Rock Climb" and c["ITCATS"][items["tm01"]["c"]] == "TMs & HMs"
    assert c["ITCATS"][items["charcoal"]["c"]] == "Battle Items" and items["charcoal"].get("im") is not None
    # Route 1 (map 0.12): Shope, Kernut, Caroot, Leonte
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")["rows"][0]
    assert r1["m"] == "Walk" and r1["d"] == [["Shope", 41, "L2-6"], ["Kernut", 34, "L3-5"], ["Caroot", 15, "L3-4"], ["Leonte", 10, "L3-6"]], r1
    assert "" not in {a["name"] for a in c["DATA"]}
    # Mandrake City (0.5): Ace Trainer Kyan, trainer 7, his portrait; levels stored 76, 76, 77, 79, 80
    atlas = {mp["key"]: mp for mp in c["ATLASDATA"]["maps"]}
    kyan = next(p for p in atlas["0.5"]["pins"] if p[0] == "trainer" and p[3] == "Ace Trainer Kyan")
    tr = c["ATLASDATA"]["trainers"][kyan[6]]
    assert tr["mons"][0] == ["Zakurade", "cap−4"] and tr["mons"][-1] == ["Kodaismos", "cap"] and tr["pic"] is not None, tr
    assert {mp.get("region") for mp in atlas.values()} <= {None, "Athanto"}
    print("  Monomyth checks passed")


if __name__ == "__main__":
    main(sys.argv[1:])
