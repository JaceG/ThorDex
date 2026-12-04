#!/usr/bin/env python3
"""Builds a guide pack from an Emerald hack rebuilt from pret/pokeemerald's source with an engine of its own (a "decomp"
hack without pokeemerald-expansion's RHHEXP header), by reading its ROM.

  python3 tools/import_emdecomp.py runandbun   # data-src/roms/runandbun.gba -> data-src/packs/run-and-bun/
  python3 -I tools/make_pack.py data-src/packs/run-and-bun data-src/packs-out

Its code is compiled anew, so no table is where vanilla Emerald's code points (tools/import_frrom.py's way), and its
engine has its own structs (an early pokeemerald-expansion's, a hack's own), so tools/import_exrom.py's layouts don't fit
either. Each table is found by what it holds, as tools/import_frdecomp.py does for FireRed decomps: a name table by two
names a field apart, a struct table by known entries (Bulbasaur's stats after the empty entry 0, the power of moves 1
to 10), a pointer table by where its first entries point; the map, wild, trainer and region map tables by their shape
(tools/import_romatlas.py, tools/import_exrom.py). Each address is printed. Where a struct's fields are is the hack's
(HACKS "layout": read by hand from known species and moves, see each LAYOUT). The Pokédex is built here; the maps,
wild tables, items' places, trainers and Atlas by import_frrom.world().
"""
import base64, hashlib, os, re, struct, sys

import import_exrom as X
import import_frrom as F
import import_romatlas as A
import import_romdocs

# Run and Bun's structs (an early pokeemerald-expansion's battle engine), read from its ROM:
#  species: 36 bytes. 0-5 HP, Atk, Def, Spe, SpA, SpD; 6-7 types (Game Freak's numbers, 18 Fairy); 8 catch rate; 10 exp
#    yield (u16); 12 EV yield (u16 bits, as Emerald's: 0 in every species); 14, 16 held items; 18 gender; 19 egg cycles;
#    20 friendship; 21 growth; 22-23 egg groups; 24, 26, 28 abilities (u16; 28 the hidden one); 31 body colour; 32 flags
#    (1 legendary, 2 mythical, 4 Mega, 0x10 Alolan, 0x20 Galarian, 0x40 Hisuian); 34 weight
#  move: 20 bytes. 0 effect (u16), 2 power (u16), 4 type, 5 accuracy, 6 PP, 7 effect chance, 8 target, 10 priority,
#    12 flags, 16 split (0 physical, 1 special, 2 status)
#  names: species 11 bytes, moves 17 (the long names; a 13-byte table cuts them), abilities 17
#  learnsets: {u16 move, u16 level}, ended by move 0xFFFF; teachable moves (TMs and tutors) a u16 list per species,
#    ended by 0xFFFF, in a pointer table right after the learnsets' (as pokeemerald-expansion 1.8 on has them)
#  evolutions: 10 of {method, parameter, target, 0} a species; methods as pokeemerald-expansion 1.10's (EVOS_110), then
#    0xFFFF Mega Evolution (holding the item), 0xFFFE by a move (Rayquaza), 0xFFFD Primal Reversion
#  Pokédex entries: 36 bytes, category 0 (13), height 14, weight 16, description 20
#  trainers: Gen 3's struct Trainer, with party members of 44 bytes (RUNANDBUN "trainers")
RUNANDBUN = {"species": 36, "types": (6, 7), "catch": 8, "exp": 10, "ev": 12, "items": (14, 16), "gender": 18, "cycles": 19,
             "friend": 20, "growth": 21, "eggs": (22, 23), "abilities": (24, 26, 28), "color": 31, "flags": 32,
             "flag_bits": {1: "legendary", 2: "mythical", 4: "mega", 0x10: "alolan", 0x20: "galarian", 0x40: "hisuian"},
             "move": 20, "power": (2, 2), "type": 4, "acc": 5, "pp": 6, "chance": 7, "split": 16,
             "nlen": 11, "mlen": 17, "alen": 17, "learn": "pairs", "teach": "lists", "ntm": 100,
             "evo": (10, 8), "evos": X.EVOS_110, "forms": {0xFFFF: "mega", 0xFFFE: "mega-move", 0xFFFD: "primal"},
             "dex": (0x24, 13, 14, 16, 20), "fairy": 18,
             # Gen 3's 40-byte struct Trainer, its party members 44 bytes: EVs 0-5?, IVs 13-18, level 25, species 26, held
             # item 28, moves 30 (Calvin: Poochyena 5, Lillipup 6, Rookidee 6). Offsets from the name (import_romatlas)
             "trainers": {"stride": 40, "party": 32, "size": 28, "class": -3, "pic": -1, "mon": (44, 26, 25)}}

# Elite Redux's structs (its own engine on an early pokeemerald-expansion; its source's include/pokemon.h, checked against
# the ROM). Game Freak's ROM header (0x100) still points to the species names, move names, base stats, items, moves and
# battle sprites, so those are read from it; the rest is found by content (find_er_tables()).
#  species: 44 bytes, as RUNANDBUN's to 31 (catch rate, EXP, EVs, held items, egg cycles, friendship and growth all 0 in
#    the ROM), flags 32, then three innate abilities (u16) at 34, 36, 38: always active, beside the one chosen of 24-28
#  move: 24 bytes. 0 flags (u32), 4 effect, 10 power, 11 type, 12 second type, 13 accuracy, 14 PP, 15 effect chance,
#    16 priority, 17 split (0 physical, 1 special, 2 status)
#  names: species and abilities by pointer (abilities' records 192 bytes: name, description...), moves 19 bytes
#  items: 40 bytes. 0 name (pointer), 4 id, 8 price (u32), 16 description, 22 pocket
#  learnsets: {u16 move, u16 level} ended by move 0; teachable moves: a 256-bit set a species over gTutorMoveMapping's
#    moves (its TMs among them); no egg moves found
#  evolutions and form changes: a pointer a species to {u16 method, u16 parameter, u16 target, 0}, ended by method 0;
#    methods as pokeemerald-expansion 1.10's (16 female, 17 male), 34 back to Eevee (left out); form changes 0x66 Mega
#    Evolution, 0x68 Primal Reversion (by an item)
#  Pokédex entries: 24 bytes, category 0 (pointer), height 4, weight 6, description 8
#  trainers: 56 bytes, name 4 (pointer), class 1, picture 3; three parties, normal 24/28, Insane 32/36, Hell 40/44 (size,
#    pointer), their members 28 bytes: species 2 (levels: 0, the level cap)
ELITEREDUX = {"er": True, "species": 44, "types": (6, 7), "catch": 8, "exp": 10, "ev": 12, "items": (14, 16), "gender": 18,
              "cycles": 19, "friend": 20, "growth": 21, "eggs": (22, 23), "abilities": (24, 26, 28), "innates": (34, 36, 38),
              "color": 31, "flags": 32, "flag_bits": {},
              "move": 24, "power": (10, 1), "type": 11, "acc": 13, "pp": 14, "chance": 15, "split": 17, "mlen": 19,
              "learn": "pairs", "ntm": 100, "evos": X.EVOS_110[:34], "forms": {0x66: "mega", 0x68: "primal"}, "fairy": 18,
              "dex": (24, None, 4, 6, 8)}

# Emerald's own structs (pret/pokeemerald), for a hack that kept them: its Pokédex is read by import_frrom.build()
VANILLA = {"vanilla": True, "species": 28, "move": 12, "power": (1, 1), "nlen": 11, "mlen": 13, "alen": 13, "learn": "packed",
           "teach": "bits", "ntm": 50, "evo": (5, 8), "dex": (0x20, 12, 12, 14, 16)}

# Quetzal's: Run and Bun's species records; species names 13 bytes; moves 24 bytes (0 effect, 2 power, 3 type, 4 accuracy,
# 5 PP, 6 effect chance, 11 split); items 28 bytes (0 id, 4 price (u32), 12 description, 18 its own pocket numbers), their
# names in a table of their own, 20 bytes each (beside a Spanish one)
QUETZAL = {**RUNANDBUN, "nlen": 13, "move": 24, "power": (2, 1), "type": 3, "acc": 4, "pp": 5, "chance": 6, "split": 11,
           "item_rec": 28, "evo": (11, 8),
           # its own flag bits (by the species carrying them): 4 Mega, 8 Primal, 0x20 Alolan, 0x40 Galarian; no Mega
           # Evolution in its evolution table (the forms are listed, not linked to their species)
           "flag_bits": {4: "mega", 8: "primal", 0x20: "alolan", 0x40: "galarian"},
           "dex": (12, None, 4, 6, 8),  # Pokédex entries 12 bytes: category 0 (pointer), height 4, weight 6, description 8
           # trainers: 32 bytes, class 0, picture 2, name 3, party size 15, flags 16, party 20 (qz_trainers())
           "trainer_rec": 32, "smol": True,
           "region_langs": True}  # region map entries {x, y, w, h, pointer to 4 names: English, Spanish...}  # its Pokémon and trainer pictures smol-compressed (smol())
QUETZAL.pop("trainers")

PERFECTEMERALD = {**VANILLA, "species": 40, "evo": (8, 8), "dup_wild": True}  # Emerald's species records with 12 bytes more, 8 evolutions a species

HACKS = {
    "runandbun": {"slug": "run-and-bun", "name": "Run and Bun", "sha1": "cceadcd453d36e120b9a4e01e71f4003cf463716",
                  "credit": "Pokédex, encounters, items, maps and sprites read from the Run and Bun ROM (by dekzeh), "
                            "using the pret Emerald decompilation and pokeemerald-expansion's source for its formats.",
                  "date": "2026-12-03", "rev": 0, "region": "Hoenn", "layout": RUNANDBUN},  # the Thor file's date: the ROM shows no version
    "emeraldextendedcut": {"slug": "emerald-extended-cut", "name": "Emerald Extended Cut", "sha1": "1cba867852e3ce5d8b04e1534cabe49344296ad5",
                           "credit": "Pokédex, encounters, items, maps and sprites read from the Emerald Extended Cut ROM, "
                                     "using the pret Emerald decompilation for its formats.",
                           "date": "2026-12-03", "rev": 0, "region": "Hoenn", "layout": VANILLA, "split_regions": True,  # the Thor file's date: the ROM shows no version or author
                           # its map sections: Emerald's (Hoenn), FireRed's (Kanto, then the Sevii Islands') with Johto's routes in
                           # some of FireRed's Sevii slots, then Johto's towns and dungeons after Emerald's; its own places
                           # (Crossgate Town, Routes 98-100, The Moon...) go with the maps they join
                           "regions": [("Johto", [(0x63, 0x65), (0x9A, 0x9F), (0xA8, 0xA9), (0xAB, 0xAF), (0xB7, 0xB8), (0xBB, 0xC3), (0xD7, 0xF7)]),
                                       ("Kanto", [(0x58, 0x8F)]),
                                       ("Sevii Islands", [(0x8F, 0xC5)])]},
    "perfectemerald": {"slug": "perfect-emerald", "name": "Perfect Emerald", "sha1": "4ef6c0457745a359ba6b5fe475efe16d769bfba8",
                       "credit": "Pokédex, encounters, items, maps and sprites read from the Perfect Emerald (v8.6) ROM, using the "
                                 "pret Emerald decompilation for its formats.",
                       "date": "2026-12-03", "rev": 0, "region": "Hoenn", "layout": PERFECTEMERALD},  # the Thor file's date: the ROM shows no version
    "eliteredux": {"slug": "elite-redux", "name": "Elite Redux", "sha1": "f1323126bc043f3ce931bcc670957930559eb515",
                   "credit": "Pokédex, encounters, items, maps and sprites read from the Elite Redux ROM, using the pret "
                             "Emerald decompilation and Elite Redux's own source for its formats.",
                   "date": "2026-12-03", "rev": 0, "region": "Hoenn", "layout": ELITEREDUX},  # the Thor file's date: the ROM shows no version
    "quetzal": {"slug": "quetzal", "name": "Quetzal", "sha1": "c108cec750a35775084c0806cc704d8abd1994e7",
                "credit": "Pokédex, encounters, items, maps and sprites read from the Pokémon Quetzal ROM, using the pret "
                          "Emerald decompilation and pokeemerald-expansion's source for its formats.",
                "date": "2026-10-12", "rev": 0, "region": "Hoenn", "layout": QUETZAL},  # the Thor file's date: the ROM shows no version
}


class Rom(A.Rom):
    def __init__(self, path, hack):
        self.d = open(path, "rb").read()
        self.at, self.game, self.rev = {}, "e", 0
        gf = self.d[0x108:0x120]  # Game Freak's header: Emerald's, or a hack's own name for it (Quetzal's)
        assert gf.startswith(b"pokemon ") and not gf.startswith(b"pokemon red version"), f"{path}: not built on Emerald"
        assert not any(self.d[o:o + 6] == b"RHHEXP" for o in (0x1FC, 0x204)), f"{path}: pokeemerald-expansion: tools/import_exrom.py"
        self.L = hack["layout"]
        self.fairy = self.L.get("fairy")
        self.split_regions = hack.get("split_regions", False)  # import_frrom.world(): one overview per region
        self.lowest_trainer = bool(self.L.get("er"))  # import_frrom.map_facts(): a leader's first fight, not a rematch
        if self.L.get("er"):  # its script commands from 0xD3 (its asm/macros/event.inc; 0xEE registerbattleevent)
            self.SCRIPT_LEN = bytes(F.SCRIPT_LEN[:0xD3]) + bytes([3, 1, 3, 1, 8, 2, 1, 1, 5, 2, 4, 4, 5, 8, 4, 6, 3, 3, 10, 1, 30, 5,
                                                                  3, 30, 5, 3, 3, 4])
        if self.L.get("vanilla"):  # import_frrom.build()'s Emerald tables: its own sizes
            self.ITEM, self.TUTORS, self.DEX = F.Rom.ITEM, None, None
            self.SPECIES_SIZE = self.L["species"]

    def packed(self, o):
        """Compressed data at o: LZ77, or smol where the layout uses it."""
        return self.d[o] == 0x10 or bool(self.L.get("smol")) and smol_header(self.d, o) is not None

    def lz77(self, o):
        return super().lz77(o) if self.d[o] == 0x10 or not self.L.get("smol") else smol(self.d, o)

    def portrait(self, pic):
        if not self.L.get("smol") or "trainer_pics" not in self.at:
            return super().portrait(pic)
        p, pal = self.ptr(self.at["trainer_pics"] + 8 * pic), self.ptr(self.at["trainer_pals"] + 8 * pic)
        return None if p is None or pal is None or not self.packed(p) else (self.lz77(p), self.colors(pal, compressed=True))

    def colors(self, o, n=16, compressed=False):
        """As import_frrom's, a short palette (Elite Redux's Gen 9 species: 13 to 15 colours) padded with black."""
        raw = self.lz77(o) if compressed else self.d[o:o + 2 * n]
        raw += bytes(max(0, 2 * n - len(raw)))
        return [bytes(((v >> s) & 31) * 255 // 31 for s in (0, 5, 10)) for v in struct.unpack_from(f"<{n}H", raw)]

    def trainer_info(self, tid):
        if self.L.get("trainer_rec"):  # Quetzal's 32-byte records
            o = self.at["trainers"] + 32 * tid
            n, p = min(self.d[o + 15], 6), self.ptr(o + 20)
            # its party members: 8 bytes (level 2, species 4), 16 (with moves) or 28 (flag 4: level 8, species 10), and the
            # flags don't always tell which (a guess): of the readings giving real species at levels 1-100, the one whose
            # levels are closest together, the flags' first on a tie
            cands = ([(28, 8, 10)] if self.d[o + 16] & 4 else []) + [(8, 2, 4), (16, 2, 4), (28, 8, 10)]
            reads = [[(self.u16(p + z * j + sp), self.d[p + z * j + lv]) for j in range(n)] for z, lv, sp in cands] if p else []
            reads = [m for m in reads if all(0 < s < self.nspecies and 0 < lv <= 100 for s, lv in m)]
            mons = min(reads, key=lambda m: max(lv for _, lv in m) - min(lv for _, lv in m)) if reads and n else []
            return self.d[o], self.d[o + 2], self.name(o + 3, 12), mons
        if not self.L.get("er"):
            return super().trainer_info(tid)
        # Elite Redux: (class, picture, name, {difficulty: [(species, level)]}); no levels in its parties: the level cap's
        o = self.at["trainers"] + 56 * tid
        teams = {}
        for label, at in (("Normal", 24), ("Insane", 32), ("Hell", 40)):
            p = self.ptr(o + at + 4)
            team = [(self.u16(p + 28 * j + 2), "cap") for j in range(min(self.d[o + at], 6))] if p else []
            if team and team not in teams.values():
                teams[label] = team
        name = self.text(self.ptr(o + 4), 12) if self.ptr(o + 4) is not None else ""
        return self.d[o + 1], self.d[o + 3], name, teams


def smol_header(d, o):
    """smol()'s header at o: (mode, size, symbols, start state, bitstream words, LO bytes), or None."""
    if o + 8 > len(d):
        return None
    w0, w1 = struct.unpack_from("<II", d, o)
    h = (w0 & 15, (w0 >> 4 & 0x3FFF) * 4, w0 >> 18, w1 & 63, w1 >> 6 & 0x1FFF, w1 >> 19)
    return h if 1 <= h[0] <= 6 and h[1] and h[2] and h[5] and h[2] <= h[1] else None


def smol(d, o):
    """pokeemerald-expansion's "smol" compression (its src/decompress.c, SmolDecompressData()): an 8-byte header (mode 4
    bits, image size / 4 14, symbol count 14; tANS start state 6, bitstream words 13, LO byte count 13), then for each
    tANS-coded part 3 words of 16 packed symbol frequencies, the bitstream (read LSB first, one state across both parts),
    the parts not coded, and LZ-like instructions (LO bytes: length, offset) over 16-bit symbols. Quetzal's Pokémon
    pictures. Returns the bytes, or None if o holds no such header."""
    if smol_header(d, o) is None:
        return None
    mode, size, nsym, state, nbits, nlo = smol_header(d, o)
    lo_coded, sym_coded, delta = mode in (4, 5, 6), mode in (2, 3, 5, 6), mode in (3, 6)
    data = o + 8

    def table(at):  # tANS decoding table: per state (symbol, bits to read, next state base)
        ws = struct.unpack_from("<3I", d, at)
        f = [ws[i] >> 6 * j & 63 for i in range(3) for j in range(5)] + [sum((ws[i] >> 30) << 2 * i for i in range(3))]
        out = []
        for s, n in enumerate(f):
            for x in range(n, 2 * n):
                k = 0 if x >= 64 else 6 - x.bit_length() + 1
                out.append((s, k, (x << k) - 64))
        return out
    freqs = [data, data + 12] if lo_coded and sym_coded else [data]
    stream = data + 12 * (lo_coded + sym_coded)
    bits, pos = int.from_bytes(d[stream:stream + 4 * nbits + 4], "little"), 0

    def nibbles(t, n, acc=False):
        nonlocal state, pos
        out, cur = [], 0
        for _ in range(n):
            s, k, y = t[state]
            cur = (cur + s) & 15 if acc else s
            out.append(cur)
            state, pos = y + (bits >> pos & ((1 << k) - 1)), pos + k
        return out
    rest = stream + 4 * nbits if (lo_coded or sym_coded) else data
    if lo_coded:
        nb = nibbles(table(freqs[0]), 2 * nlo)
        lo = bytes(nb[2 * i] | nb[2 * i + 1] << 4 for i in range(nlo))
    if sym_coded:
        nb = nibbles(table(freqs[-1]), 4 * nsym, delta)
        sym = [nb[4 * i] | nb[4 * i + 1] << 4 | nb[4 * i + 2] << 8 | nb[4 * i + 3] << 12 for i in range(nsym)]
    else:
        sym = list(struct.unpack_from(f"<{nsym}H", d, rest))
        rest += 2 * nsym
    if not lo_coded:
        lo = d[rest:rest + nlo]
    out, i, si = [], 0, 0
    while i < nlo:
        if lo[i] & 0x80:
            length, off = (lo[i] & 0x7F) | lo[i + 1] << 7, lo[i + 2] & 0x7F
            i, more = i + 3, lo[i + 2] & 0x80
        else:
            length, off = lo[i] & 0x7F, lo[i + 1] & 0x7F
            i, more = i + 2, lo[i + 1] & 0x80
        if more:
            off |= lo[i] << 7
            i += 1
        if length:
            out.append(sym[si])
            si += 1
            for _ in range(length):
                out.append(out[-off])
        else:
            out += sym[si:si + off]
            si += off
    return struct.pack(f"<{len(out)}H", *out)[:size]


def aligned(r, pat, align=4):
    return [m.start() for m in re.finditer(re.escape(pat), r.d) if m.start() % align == 0]


def refs(r, o):
    return aligned(r, struct.pack("<I", o + 0x08000000))


def one(name, xs):
    xs = list(dict.fromkeys(xs))
    assert len(xs) == 1, f"{name}: {[hex(x) for x in xs]}"
    return xs[0]


def name_table(r, first, second, size):
    """Where a table of size-byte names starts whose entry 1 is first and entry 2 second, in capitals or as written."""
    out = []
    for a, b in dict.fromkeys(((first, second), (first.upper(), second.upper()))):
        for m in re.finditer(re.escape(A.enc(a) + b"\xff"), r.d):
            if r.d[m.start() + size:m.start() + size + len(b) + 1] == A.enc(b) + b"\xff":
                out.append(m.start() - size)
    return out


def text_ptr(r, s, near):
    """The aligned pointer to text starting with s (as written or in capitals) nearest the offset near."""
    out = []
    for v in dict.fromkeys((s, s.upper())):
        for m in re.finditer(re.escape(A.enc(v)), r.d):
            out += refs(r, m.start())
    assert out, f"no pointer to {s!r}"
    return min(out, key=lambda o: abs(o - near))


def sprite_run(r, o, tag, size=None):
    """How many {LZ77 data, (size,) tag + n} records in a row start at o (8 bytes each; a trainer's picture may be of
    two frames, twice the size)."""
    n = 0
    while r.ok(o + 8 * n + 8) and r.ptr(o + 8 * n) is not None and r.packed(r.ptr(o + 8 * n)) \
            and r.u16(o + 8 * n + 4 + 2 * (size is not None)) == tag + n and (size is None or r.u16(o + 8 * n + 4) in (size, 2 * size)):
        n += 1
    return n


def find_tables(r):
    """r.at: every table the Pokédex and import_frrom.world() read, found by its content; r.nspecies, r.nmoves..."""
    at, L = r.at, r.L
    if L.get("er"):
        return find_er_tables(r)
    names = name_table(r, "Bulbasaur", "Ivysaur", L["nlen"])
    at["species_names"] = one("species_names", [o for o in names if o == r.ptr(0x144)] if len(names) > 1 else names)  # (Quetzal's two: the header's)
    r.nspecies = F.count_names(r, at["species_names"], L["nlen"])
    if r.nspecies >= 2048:  # count_names()'s limit: Quetzal's 1529 names, "??????????" and a second copy of them
        r.nspecies = next(sp for sp in range(1, 2048) if r.text(at["species_names"] + L["nlen"] * sp, L["nlen"]).startswith("?"))
    at["move_names"] = one("move_names", name_table(r, "Pound", "Karate Chop", L["mlen"]))
    r.nmoves = F.count_names(r, at["move_names"], L["mlen"])
    at["ability_names"] = one("ability_names", name_table(r, "Stench", "Drizzle", L["alen"]))
    r.nabilities = F.count_names(r, at["ability_names"], L["alen"]) or 1 + F.count_names(r, at["ability_names"] + L["alen"], L["alen"])  # (entry 0 empty: Perfect Emerald's)
    at["type_names"] = next((x + 7 for x in name_table(r, "Normal", "Fight", 7) if A.is_text(r, x + 21)), None)  # entry 0 Normal (none in Quetzal: Gen 3's types and Fairy only)
    # species info: entry 0 empty, Bulbasaur 45/49/49/45/65/65, Grass/Poison (Game Freak's 12, 3)
    S = L["species"]
    at["species_info"] = one("species_info", [o - S for o in aligned(r, bytes.fromhex("2d31312d41410c03")) if not any(r.d[o - S:o])])
    # moves: entry 0 empty, then the powers of Pound, Karate Chop, Double Slap, Comet Punch, Mega Punch, Pay Day, Fire,
    # Ice and Thunder Punch, Scratch
    M, (po, pz) = L["move"], L["power"]
    power = lambda o: r.u16(o + po) if pz == 2 else r.d[o + po]
    pw = [40, 50, 15, 18, 80, 40, 75, 75, 75, 40]
    moves = [o - M - po for o in aligned(r, bytes([40]), 1) if o - M - po >= 0 and (o - M - po) % 4 == 0
             and not any(r.d[o - M - po:o - po]) and all(power(o - po + M * k) == p for k, p in enumerate(pw))]
    hdr = r.ptr(0x1CC)  # else Game Freak's header's gBattleMoves, where Pound (40) and Karate Chop (50) are (Perfect Emerald
    if not moves and hdr is not None and [power(hdr + M), power(hdr + 2 * M)] == [40, 50]:  # changed others; Quetzal's entry 0 has flags)
        moves = [hdr]
    at["moves"] = one("moves", moves)
    at["move_descs"] = text_ptr(r, "Pounds the foe with", at["move_names"])
    try:
        at["ability_descs"] = text_ptr(r, "No special ability.", at["ability_names"])
    except AssertionError:  # its own text for ability 0: the header's gAbilityDescriptionPointers (Perfect Emerald's)
        at["ability_descs"] = r.ptr(0x1C4)
        assert r.text(r.ptr(at["ability_descs"] + 4)).startswith("Helps repel wild"), "no ability descriptions"  # Stench
    if L.get("item_rec"):  # Quetzal's: Game Freak's header's gItems, its names' table by Poké Ball's and Great Ball's (1, 2)
        at["items"], at["item_names"] = r.ptr(0x1C8), one("item_names", name_table(r, "Poké Ball", "Great Ball", 20))
        own = lambda i: r.u16(at["items"] + L["item_rec"] * i) == i
    else:
        # items: Emerald's 44-byte struct Item (name at 0, its id at 14), found by Master Ball's record, its id telling the table's start
        for v in ("Master Ball", "MASTER BALL"):
            for m in re.finditer(re.escape(A.enc(v) + b"\xff"), r.d):
                if r.u16(m.start() + 14) < 16 and A.is_name(r, m.start() + 44) and A.is_name(r, m.start() - 44):
                    at["items"] = m.start() - 44 * r.u16(m.start() + 14)
        assert "items" in at, "no item table"
        own = lambda i: A.is_name(r, at["items"] + 44 * i) and r.u16(at["items"] + 44 * i + 14) == i
    # past the last item whose id is its index, over gaps of up to 64 (import_frrom.build() reads r.item_count)
    r.nitems, i = 1, 1
    while i < r.nitems + 64:
        r.nitems, i = (i + 1, i + 1) if own(i) else (r.nitems, i + 1)
    r.item_count = r.nitems
    at["item_icons"] = item_icons(r)
    # learnsets: the pointer table whose entries 0 and 1 both point to Bulbasaur's moves, which start with Tackle at 1,
    # and that the code points to (forms sharing a species' moves are two pointers alike too)
    tackle = struct.pack("<HH", 33, 1) if L["learn"] == "pairs" else struct.pack("<H", 1 << 9 | 33)
    learnsets = [p - 4 for o in aligned(r, tackle, 2) for p in refs(r, o) if r.ptr(p - 4) == o and refs(r, p - 4)]
    if len(learnsets) == 2:  # Perfect Emerald keeps Emerald's beside its own (an option, a guess): its own, Bulbasaur's longer
        size = lambda t: next(k for k in range(0, 400, 2 if L["learn"] == "packed" else 4) if r.u16(r.ptr(t + 4) + k) == 0xFFFF)
        learnsets = [max(learnsets, key=size)]
    at["learnsets"] = one("learnsets", learnsets)
    if L["teach"] == "lists":  # right after, entries 0 and 1 alike again; the species count is where it starts (the
        # names table may hold more: Run and Bun's 1234th, "-")
        at["teach"] = one("teach", [o for o in range(at["learnsets"] + 4 * (r.nspecies - 8), at["learnsets"] + 4 * (r.nspecies + 8), 4)
                                    if r.ptr(o) is not None and r.ptr(o) == r.ptr(o + 4) and r.ptr(o - 4) != r.ptr(o)])
        r.nspecies = (at["teach"] - at["learnsets"]) // 4
    if L["teach"] == "bits":
        find_teach_bits(r)
    # TM and HM moves: the 8 HMs (Cut, Fly, Surf, Strength, Flash, Rock Smash, Waterfall, Dive) after the TMs, the
    # table's start one the code points to
    hms = aligned(r, struct.pack("<8H", 15, 19, 57, 70, 148, 249, 127, 291), 2)
    at["tm_moves"] = one("tm_moves", [h - 2 * L["ntm"] for h in hms if refs(r, h - 2 * L["ntm"])])
    # egg moves: 20000 + species, then its moves; Bulbasaur's first, Charmander's (20004) next, ended by 0xFFFF
    def eggs_ok(o):
        v = struct.unpack_from("<20H", r.d, o)
        return v[0] == 20001 and 20004 in v and all(x < r.nmoves or 20000 < x < 22000 for x in v[:v.index(20004)])
    eggs = [o for o in aligned(r, b"\x21\x4e", 2) if eggs_ok(o)]
    if len(eggs) == 2:  # Perfect Emerald's own beside Emerald's: the longer
        eggs = [max(eggs, key=lambda o: next(k for k in range(0, 0x4000, 2) if r.u16(o + k) == 0xFFFF))]
    at["egg_moves"] = one("egg_moves", eggs)
    # evolutions: n entries a species; Bulbasaur to Ivysaur (2) at Lv. 16 (4), Ivysaur to Venusaur (3) at 32
    n, z = L["evo"]
    at["evolutions"] = one("evolutions", [o - n * z for o in aligned(r, bytes.fromhex("040010000200"))
                                          if not any(r.d[o - n * z:o]) and r.d[o + n * z:o + n * z + 6] == bytes.fromhex("040020000300")])
    # national Pokédex numbers ([species - 1]): of the tables starting 1, 2, 3..., the one giving the most species their
    # national number, by name (Emerald's species after Celebi aren't in national order; a hack's regional Pokédex,
    # Extended Cut's, may start 1, 2, 3... too)
    known = {"Treecko": 252, "Torchic": 255, "Mudkip": 258, "Wurmple": 265, "Rayquaza": 384, "Jirachi": 385, "Deoxys": 386,
             "Turtwig": 387, "Snivy": 495, "Chespin": 650, "Rowlet": 722, "Grookey": 810}
    sp_of = {F.tidy(r.text(at["species_names"] + L["nlen"] * sp, L["nlen"])).lower(): sp for sp in range(r.nspecies - 1, 0, -1)}
    known = {sp_of[n.lower()]: no for n, no in known.items() if n.lower() in sp_of}
    cands = aligned(r, struct.pack("<20H", *range(1, 21)), 2)
    at["dex_num"] = max(cands, key=lambda o: sum(r.u16(o + 2 * (sp - 1)) == no for sp, no in known.items()))
    assert sum(r.u16(at["dex_num"] + 2 * (sp - 1)) == no for sp, no in known.items()) == len(known), "no national Pokédex numbers"
    # Pokédex entries: entry 1's category "Seed", entry 4's "Lizard"
    dz = L["dex"][0]
    if L["dex"][1] is None:  # categories by pointer (Quetzal's)
        at["dex_entries"] = one("dex_entries", [p - dz for m in re.finditer(re.escape(A.enc("Seed") + b"\xff"), r.d) for p in refs(r, m.start())
                                                if r.text(r.ptr(p + 3 * dz) or 0, 8) == "Lizard"])
    else:
        at["dex_entries"] = one("dex_entries", [m.start() - dz for v in ("Seed", "SEED") for m in re.finditer(re.escape(A.enc(v) + b"\xff"), r.d)
                                                if r.d[m.start() + 3 * dz:m.start() + 3 * dz + 7] in (A.enc("Lizard") + b"\xff", A.enc("LIZARD") + b"\xff")])
    # sprites: {LZ77 data, 0x800, species} sheets for species 0, 1, 2... (two of them: the front pictures, of two frames
    # (0x1000 bytes), and the back ones), the palettes {LZ77 data, species} and the shiny ones (tags from 500 or 5000)
    sheets = [m.start() for m in re.finditer(rb"...[\x08\x09]\x00\x08\x00\x00...[\x08\x09]\x00\x08\x01\x00", r.d, re.S) if m.start() % 4 == 0]
    # (vanilla Emerald's third, gMonStillFrontPicTable, of one frame, is the one the code points to least)
    mons = [o for o in sheets if sprite_run(r, o, 0, 0x800) >= r.nspecies - 1]
    frames = lambda o: r.u32(r.ptr(o + 8)) >> 8
    if mons and not L.get("smol"):
        at["front_pics"] = max(mons, key=lambda o: (frames(o), len(refs(r, o))))
        at["back_pics"] = max((o for o in mons if o != at["front_pics"] and frames(o) == 0x800), key=lambda o: len(refs(r, o)))
        pals = [m.start() for m in re.finditer(rb"...[\x08\x09]\x00\x00..", r.d, re.S) if m.start() % 4 == 0 and r.d[r.ptr(m.start()) or 0] == 0x10]
        at["palettes"] = one("palettes", [o for o in pals if sprite_run(r, o, 0) >= r.nspecies - 1])
        at["shiny_palettes"] = one("shiny_palettes", [o for t in (500, 5000) for o in aligned(r, struct.pack("<H", t))
                                                      if r.ptr(o - 4) is not None and sprite_run(r, o - 4, t) >= r.nspecies - 1])
        at["shiny_palettes"] -= 4
    else:  # sheets whose tags don't run 0, 1, 2... to the end (Perfect Emerald's), or smol (Quetzal's): Game Freak's header's four tables
        at["front_pics"], at["back_pics"], at["palettes"], at["shiny_palettes"] = (r.ptr(o) for o in (0x128, 0x12C, 0x130, 0x134))
        mons = [at["front_pics"], at["back_pics"]]
        assert r.u16(at["front_pics"] + 8 + 6) == 1 and r.d[r.ptr(at["palettes"] + 8)] == 0x10 and r.packed(r.ptr(at["front_pics"] + 8)), "no battle sprites"
    # trainer pictures: a sheet table of fewer pictures with their palettes right after it
    pics = [(sprite_run(r, o, 0, 0x800), o) for o in sheets if o not in mons]
    if L.get("smol") and pics:  # Quetzal's: the palettes elsewhere, a run of {LZ77 palette, tag} as long as the pictures'
        k, at["trainer_pics"] = max(pics)
        pals = [m.start() for m in re.finditer(rb"...[\x08\x09]\x00\x00..", r.d, re.S) if m.start() % 4 == 0 and r.d[r.ptr(m.start()) or 0] == 0x10]
        at["trainer_pals"] = one("trainer_pals", [o for o in pals if sprite_run(r, o, 0) == k and not sprite_run(r, o - 8, 0)])
        pics = []
    pics = [(k, o) for k, o in pics if sprite_run(r, o + 8 * k, 0) >= k]
    if pics:
        k, at["trainer_pics"] = max(pics)
        at["trainer_pals"] = at["trainer_pics"] + 8 * k
    world_tables(r)
    if not L.get("vanilla"):
        fixed_accessors(r)
    show(r)


def show(r):
    for k, v in r.at.items() if not r.L.get("vanilla") else ():  # (import_frrom.build() prints them)
        if v is None:
            continue
        print(f"  {k:20s} {v + 0x08000000:#09x}" if isinstance(v, int) and k != "trainer_count" else f"  {k:20s} {v if isinstance(v, int) else len(v)}")
    print(f"  {r.nspecies - 1} species, {r.nmoves - 1} moves, {r.nabilities - 1} abilities")


def fixed_accessors(r):
    """pokedex()'s readers for a layout of fixed-size names and records (Run and Bun's)."""
    at, L = r.at, r.L
    nevo, zevo = L["evo"]
    r.sp_name = lambda sp: r.name(at["species_names"] + L["nlen"] * sp, L["nlen"])
    r.mv_name = lambda i: r.name(at["move_names"] + L["mlen"] * i, L["mlen"])
    r.mv_desc = lambda i: r.text(r.ptr(at["move_descs"] + 4 * (i - 1)))
    r.ab_name = lambda i: r.name(at["ability_names"] + L["alen"] * i, L["alen"])
    r.ab_desc = lambda i: r.text(r.ptr(at["ability_descs"] + 4 * i))
    if L.get("item_rec"):  # Quetzal's (QUETZAL)
        r.ITEMSZ, r.it_fields = L["item_rec"], (12, 18)
        r.it_name = lambda i: r.name(at["item_names"] + 20 * i, 20)
        r.it_price = lambda i: min(r.u32(at["items"] + L["item_rec"] * i + 4), 0xFFFF)
    else:
        r.ITEMSZ, r.it_fields = 44, (20, 26)  # its record size; description, pocket
        r.it_name = lambda i: r.name(at["items"] + 44 * i, 14)
        r.it_price = lambda i: r.u16(at["items"] + 44 * i + 16)
    r.species_ids = range(1, r.nspecies)
    r.evo_of = lambda sp: [(r.u16(q), r.u16(q + 2), r.u16(q + 4)) for q in range(at["evolutions"] + nevo * zevo * sp,
                                                                              at["evolutions"] + nevo * zevo * (sp + 1), zevo) if r.u16(q)]
    r.forms_of = lambda sp: [e for e in r.evo_of(sp) if e[0] in L["forms"]]
    r.learn_end = (0xFFFF,)

    def teach(sp):
        out, p = [], r.ptr(at["teach"] + 4 * sp)
        while p is not None and r.u16(p) not in (0, 0xFFFF) and len(out) < 512:
            out.append(r.u16(p))
            p += 2
        return out
    r.teach_of = teach
    r.dex_no = lambda sp: r.u16(at["dex_num"] + 2 * (sp - 1))
    dz, catlen, dh, dw, dtx = L["dex"]
    cat = (lambda d: r.text(r.ptr(d), 14)) if catlen is None else (lambda d: r.name(d, catlen))  # (Quetzal's by pointer)
    ok = (lambda d: r.ptr(d) is not None and A.is_text(r, r.ptr(d))) if catlen is None else None
    if catlen is None:
        ndex = 0
        while ok(at["dex_entries"] + dz * (ndex + 1)):
            ndex += 1
    else:
        ndex = F.count_names(r, at["dex_entries"], catlen, dz) - 1

    def dex(no):
        d = at["dex_entries"] + dz * no if 0 < no <= ndex else None
        return None if d is None else (cat(d), r.u16(d + dh), r.u16(d + dw), r.text(r.ptr(d + dtx)) if r.ptr(d + dtx) else "")
    r.dex_of = dex


def find_er_tables(r):
    """Elite Redux: what Game Freak's ROM header points to, the rest found by content (ELITEREDUX)."""
    at, L, hdr = r.at, r.L, lambda o: r.ptr(o)
    at["species_names"], at["move_names_short"] = hdr(0x144), hdr(0x148)
    at["front_pics"], at["back_pics"], at["palettes"], at["shiny_palettes"] = hdr(0x128), hdr(0x12C), hdr(0x130), hdr(0x134)
    at["species_info"], at["items"], at["moves"] = hdr(0x1BC), hdr(0x1C0), hdr(0x1C4)
    assert r.text(r.ptr(at["species_names"] + 4), 12) == "Bulbasaur" and r.d[at["species_info"] + 44 + 6:at["species_info"] + 44 + 8] == b"\x0c\x03"
    sname = lambda sp: r.text(r.ptr(at["species_names"] + 4 * sp), 14) if r.ptr(at["species_names"] + 4 * sp) is not None else ""
    # species: every named one; forms past the real species in blocks (1501 on: Megas...), a gap of NULLs between
    named, gap, sp = [], 0, 1
    while gap < 512:
        named.append(sp) if r.ptr(at["species_names"] + 4 * sp) is not None and A.is_text(r, r.ptr(at["species_names"] + 4 * sp)) else None
        gap = 0 if named and named[-1] == sp else gap + 1
        sp += 1
    r.species_ids, r.nspecies = named, named[-1] + 1
    at["move_names"] = one("move_names", name_table(r, "Pound", "Karate Chop", L["mlen"]))
    r.nmoves = F.count_names(r, at["move_names"], L["mlen"])
    at["move_descs"] = text_ptr(r, "Pounds the foe with", at["move_names"])
    at["type_names"] = next(x + 7 for x in name_table(r, "Normal", "Fight", 7) if A.is_text(r, x + 21))  # 19 "Stellr": Stellar
    # abilities: records of the distance between Stench's (1) and Drizzle's (2) name pointers, name first, description next
    st, dr = (one(n, [p for m in re.finditer(re.escape(A.enc(n) + b"\xff"), r.d) for p in refs(r, m.start())]) for n in ("Stench", "Drizzle"))
    az = dr - st
    at["abilities"] = st - az
    r.nabilities = 1
    while r.ptr(at["abilities"] + az * r.nabilities) is not None and A.is_text(r, r.ptr(at["abilities"] + az * r.nabilities)):
        r.nabilities += 1
    # items: ids are indexes; on over gaps
    own = lambda i: r.ptr(at["items"] + 40 * i) is not None and A.is_text(r, r.ptr(at["items"] + 40 * i)) and r.u16(at["items"] + 40 * i + 4) == i
    r.nitems, i = 1, 1
    while i < r.nitems + 256:  # (none from 440 to 525: Z-crystals and TMs after)
        r.nitems, i = (i + 1, i + 1) if own(i) else (r.nitems, i + 1)
    # learnsets: the code's pointer table whose entry 1 is a list of {move, level 1}... holding Tackle at Lv. 1, ended by move 0
    def learn_ok(t):
        p = r.ptr(t + 4)
        pairs = [] if p is None else [(r.u16(p + 4 * k), r.u16(p + 4 * k + 2)) for k in range(40)]
        return (33, 1) in pairs[:pairs.index((0, 0))] if (0, 0) in pairs else False
    tackle = struct.pack("<HH", 33, 1)
    at["learnsets"] = one("learnsets", [p - 4 for o in aligned(r, tackle, 2) for k in range(12) for p in refs(r, o - 4 * k)
                                        if r.ptr(p - 4) is not None and refs(r, p - 4) and learn_ok(p - 4)])
    # teachable moves: gTutorMoveMapping, the code's list of moves (up to 256) that each species' 256-bit set indexes; the
    # sets' pointer table, entries 1 and 2 (Bulbasaur, Ivysaur) alike, the one whose Bulbasaur gets Solar Beam and Sludge Bomb
    lists = []
    for m in re.finditer(rb"(?:[\x01-\xff][\x00-\x03]|\x00[\x01-\x03]){200,256}\x00\x00", r.d):  # moves under 1024, none 0
        o = m.start() + m.start() % 2
        if refs(r, o):
            lists.append((o, (m.end() - 2 - o) // 2))
    mv_of = lambda i: r.name(at["move_names"] + L["mlen"] * i, L["mlen"])
    def sets_ok(t, lst):
        b = r.ptr(t + 4)
        o, n = lst
        if b is None or not r.ok(b, 32) or r.ptr(t + 8) != b:
            return False
        got = {mv_of(r.u16(o + 2 * k)) for k in range(n) if r.d[b + k // 8] >> (k % 8) & 1}
        return {"Solar Beam", "Sludge Bomb", "Energy Ball"} <= got
    sets = [(t, lst) for m in re.finditer(rb"(?:...[\x08\x09]){1000,}", r.d, re.S) for t in range(m.start() + (-m.start()) % 4, m.start() + 16, 4)
            for lst in lists if sets_ok(t, lst) and refs(r, t)]
    (at["tutor_sets"], (at["tutor_moves"], r.ntutors)), = sets
    hms = aligned(r, struct.pack("<8H", 15, 19, 57, 70, 148, 249, 127, 291), 2)
    at["tm_moves"] = one("tm_moves", [h - 2 * L["ntm"] for h in hms if refs(r, h - 2 * L["ntm"])])
    # evolutions and form changes: pointer tables a species, Bulbasaur's to {4 (Lv.), 16, Ivysaur}, Venusaur's to {0x66
    # (Mega Evolution), its Mega Stone, its Mega form}
    evo = [p - 4 for o in aligned(r, bytes.fromhex("040010000200")) for p in refs(r, o) if r.ptr(p - 4) is not None]
    at["evolutions"] = one("evolutions", [t for t in evo if r.u16(r.ptr(t + 8)) == 4 and r.u16(r.ptr(t + 8) + 4) == 3])
    def forms_ok(t):
        p = r.ptr(t + 12)  # Venusaur's
        return p is not None and r.u16(p) == 0x66 and r.ptr(t + 4) == r.ptr(t + 8) and r.u16(r.ptr(t + 4)) == 0
    at["form_changes"] = one("form_changes", [t for m in re.finditer(rb"(?:...[\x08\x09]){1000,}", r.d, re.S)
                                              for t in range(m.start() + (-m.start()) % 4, m.start() + 16, 4) if forms_ok(t)])
    # national Pokédex numbers ([species - 1]), Mega forms numbered as their species (Mega Venusaur 3)
    known = {"Treecko": 252, "Torchic": 255, "Mudkip": 258, "Wurmple": 265, "Rayquaza": 384, "Turtwig": 387, "Snivy": 495,
             "Chespin": 650, "Rowlet": 722, "Grookey": 810}
    sp_of = {F.tidy(sname(sp)).lower(): sp for sp in reversed(named)}
    known = {sp_of[n.lower()]: no for n, no in known.items() if n.lower() in sp_of}
    at["dex_num"] = one("dex_num", [o for o in aligned(r, struct.pack("<20H", *range(1, 21)), 2)
                                    if all(r.u16(o + 2 * (sp - 1)) == no for sp, no in known.items())])
    # Pokédex entries: 24 bytes, entry 1's category a pointer to "Seed", entry 4's to "Lizard"
    seeds = [p for m in re.finditer(re.escape(A.enc("Seed") + b"\xff"), r.d) for p in refs(r, m.start())]
    at["dex_entries"] = one("dex_entries", [p - 24 for p in seeds if r.text(r.ptr(p + 72) or 0, 8) == "Lizard"])
    r.nreal = 0  # the species the per-species tables cover (learnsets, evolutions...: the real ones, before the forms)
    while r.ptr(at["learnsets"] + 4 * r.nreal) is not None:
        r.nreal += 1
    at["item_icons"] = item_icons(r)
    world_tables(r)
    # readers
    r.sp_name = sname
    r.mv_name = mv_of
    r.mv_desc = lambda i: r.text(r.ptr(at["move_descs"] + 4 * (i - 1)))
    r.ab_name = lambda i: r.text(r.ptr(at["abilities"] + az * i), 24)
    r.ab_desc = lambda i: r.text(r.ptr(at["abilities"] + az * i + 4)) if r.ptr(at["abilities"] + az * i + 4) else ""
    r.ITEMSZ, r.it_fields = 40, (16, 22)
    r.it_name = lambda i: r.text(r.ptr(at["items"] + 40 * i), 24)
    r.it_price = lambda i: min(r.u32(at["items"] + 40 * i + 8), 0xFFFF)
    def chain(t, sp, limit):
        p, out = r.ptr(t + 4 * sp) if sp < limit else None, []
        while p is not None and r.u16(p) and len(out) < 16:
            out.append((r.u16(p), r.u16(p + 2), r.u16(p + 4)))
            p += 8
        return out
    r.evo_of = lambda sp: [e for e in chain(at["evolutions"], sp, r.nreal) if e[0] != 34]  # 34: back to Eevee
    r.forms_of = lambda sp: chain(at["form_changes"], sp, r.nreal)
    r.learn_end = (0, 0xFFFF)
    r.teach_of = lambda sp: [r.u16(at["tutor_moves"] + 2 * k) for k in range(r.ntutors)
                             if sp < r.nreal and r.d[r.ptr(at["tutor_sets"] + 4 * sp) + k // 8] >> (k % 8) & 1]
    r.dex_no = lambda sp: r.u16(at["dex_num"] + 2 * (sp - 1))
    def dex(no):
        d = at["dex_entries"] + 24 * no
        if not 0 < no < 1100 or r.ptr(d) is None or not A.is_text(r, r.ptr(d)):
            return None
        return r.text(r.ptr(d), 14), r.u16(d + 4), r.u16(d + 6), r.text(r.ptr(d + 8)) if r.ptr(d + 8) else ""
    r.dex_of = dex
    show(r)


def item_icons(r):
    """The longest run of {LZ77 icon of 3 x 3 tiles, LZ77 palette}: the item icons."""
    def icon(o):
        i, p = r.ptr(o), r.ptr(o + 4)
        return i is not None and p is not None and r.d[i] == 0x10 and r.u32(i) >> 8 == 0x120 and r.d[p] == 0x10
    best = (0, 0)
    for m in re.finditer(rb"(?:...[\x08\x09]){64,}", r.d, re.S):
        o = m.start() + (-m.start()) % 4
        while o < m.end() - 8:
            k = 0
            while icon(o + 8 * k):
                k += 1
            best = max(best, (k, o))
            o += 8 * k + 4
    assert best[0] >= 300, best
    return best[1]


def world_tables(r):
    """The world: map groups, wild headers, metatile behaviours' flags, region map names, trainers and their classes,
    the new game's first map."""
    at, L = r.at, r.L
    at["map_groups"] = A.find_map_groups(r)
    at["wild"], size, _ = X.find_wild(r)
    assert size in (20, 28), f"wild headers of {size} bytes: Emerald's 20 or Elite Redux's 28 only"
    r.WILDSIZE = size  # (Elite Redux's two more table pointers aren't read)
    if L.get("dup_wild"):  # Perfect Emerald: a map's headers in a row, Emerald's own first (unused, as its other kept tables),
        # then its own, a third its night table (a guess: Route 101's is mostly Poochyena); 4 or more (Altering Cave's 9) as Emerald's
        runs, k = [], 0
        while r.d[at["wild"] + size * k] != 0xFF:
            c = (r.d[at["wild"] + size * k], r.d[at["wild"] + size * k + 1])
            runs[-1][1].append(at["wild"] + size * k) if runs and runs[-1][0] == c else runs.append((c, [at["wild"] + size * k]))
            k += 1
        r.skip_wild, r.night_wild = set(), {}
        for c, hs in runs:
            if len(hs) in (2, 3):
                r.skip_wild.add(hs[0])
            if len(hs) == 3:
                r.skip_wild.add(hs[2])
                r.night_wild[c] = hs[2]
    at["tile_flags"] = X.find_tile_flags(r)
    if L.get("region_langs"):  # Quetzal's: section 0 Littleroot Town's, its names by language, English first
        name = lambda s: r.text(r.ptr(r.ptr(at["region_map"] + 8 * s + 4)), 40)
        lr = [m.start() for m in re.finditer(re.escape(A.enc("LITTLEROOT TOWN") + b"\xff"), r.d)]
        at["region_map"] = one("region_map", [e - 4 for o in lr for a in refs(r, o) for e in refs(r, a) if r.d[e - 4:e] == b"\x04\x0b\x01\x01"])
        n = 0
        while r.ptr(at["region_map"] + 8 * n + 4) is not None and r.ptr(r.ptr(at["region_map"] + 8 * n + 4)) is not None:
            n += 1
        r.place = {s: X.tidy_name(name(s)) for s in range(n)}
    else:
        at["region_map"], n = X.find_region_map(r)
        # map section names: every entry, across one with no name (Extended Cut's 0xEE, between Johto's places)
        r.place = {s: X.tidy_name(r.text(r.ptr(at["region_map"] + 8 * s + 4), 40)) for s in range(n) if r.ptr(at["region_map"] + 8 * s + 4) is not None}
    found = er_trainers(r) if L.get("er") else qz_trainers(r) if L.get("trainer_rec") else A.find_trainers(r)
    assert found, "no trainers"
    at["trainers"], at["trainer_count"] = found
    if L.get("er"):  # its trainer pictures: a sheet table of fewer pictures than species, their palettes right after it
        sheets = [m.start() for m in re.finditer(rb"...[\x08\x09]\x00\x08\x00\x00...[\x08\x09]\x00\x08\x01\x00", r.d, re.S) if m.start() % 4 == 0]
        pics = [(sprite_run(r, o, 0, 0x800), o) for o in sheets if o not in (at["front_pics"], at["back_pics"])]
        k, at["trainer_pics"] = max((k, o) for k, o in pics if 50 <= k < 1000 and sprite_run(r, o + 8 * k, 0) >= k)
        at["trainer_pals"] = at["trainer_pics"] + 8 * k
    if "trainers" in L:  # the hack's party members: import_romatlas.Rom.trainer_info() by the layout, from trainer 0's name
        r.layout = dict(L["trainers"])
        at["trainers"] += 4
    cls = A.name_list(r, "HIKER", "TEAM AQUA")
    if cls:
        at["trainer_class_names"] = {k: X.tidy_name(v) for k, v in cls.items()}
    # the new game's first map: WarpToTruck's SetWarpDestination(group, num, ...): push {lr}; sub sp, #4; movs r3, #1; negs
    # r3, r3; str r3, [sp]; movs r0, #group; movs r1, #num; adds r2, r3, #0; bl; bl; add sp, #4; pop {r0}; bx r0 (Emerald's
    # InsideOfTruck, 25.40; Extended Cut's 34.40)
    pat = rb"\x00\xb5\x81\xb0\x01\x23\x5b\x42\x00\x93(.)\x20(.)\x21\x1a\x1c.[\xf0-\xf7].[\xf8-\xff].[\xf0-\xf7].[\xf8-\xff]\x01\xb0\x01\xbc\x00\x47"
    starts = [(m.group(1)[0], m.group(2)[0]) for m in re.finditer(pat, r.d, re.S)]
    # a newer compiler's: movs r2, #1; negs r2, r2; movs r3, r2; movs r1, #num; movs r0, #group; str r2, [sp] (Perfect Emerald's)
    starts += [(m.group(2)[0], m.group(1)[0]) for m in re.finditer(rb"\x01\x22\x52\x42\x13\x00(.)\x21(.)\x20\x00\x92", r.d, re.S)]
    if not starts:  # its body alone, in another function's (Quetzal's, twice, both 25.40)
        starts = [(m.group(1)[0], m.group(2)[0]) for m in re.finditer(rb"\x01\x23\x5b\x42\x00\x93(.)\x20(.)\x21\x1a\x1c", r.d, re.S)]
    if starts:
        r.start = one("WarpToTruck", starts)
    else:  # no truck (Elite Redux's new game): Littleroot Town's outdoor map (a guess)
        hdr = lambda g, n: r.ptr(r.ptr(at["map_groups"] + 4 * g) + 4 * n)
        r.start = next((0, n) for n in range(64) if hdr(0, n) is not None and r.place.get(r.d[hdr(0, n) + 0x14]) == "Littleroot Town")
        print(f"  no truck: starting at Littleroot Town, {r.start}")


def qz_trainers(r):
    """Quetzal's trainers: the longest run of 32-byte records with a name at 3 and, where the party size (15) isn't 0, a
    party pointer at 20; from trainer 0's (no name), past the class names just before it; (record 0's address, count)."""
    ok = lambda s: r.ok(s, 32) and r.d[s + 15] <= 6 and (r.ptr(s + 20) is not None or r.d[s + 15] == 0) \
        and (A.is_text(r, s + 3, 12) or r.d[s + 3] == 0xFF)
    best, seen = (0, None), set()
    for m in re.finditer(rb"[\x01-\x06][\x00-\x1f]\x00\x00\x00...[\x08\x09]", r.d, re.S):
        s = m.start() - 15
        if s % 4 or s in seen or not ok(s):
            continue
        while ok(s - 32):
            s -= 32
        k = 0
        while ok(s + 32 * k):
            seen.add(s + 32 * k)
            k += 1
        best = max(best, (k, s))
    k, s = best
    skip = next(j for j in range(8) if r.d[s + 32 * j + 3] == 0xFF)
    return (s + 32 * skip, k - skip) if k >= 100 else None


def er_trainers(r):
    """Elite Redux's trainers: the longest run of 56-byte records with a name pointer at 4 and parties (size 24, pointer
    28) of 28-byte members; (record 0's address, count)."""
    ok = lambda o: r.ok(o, 56) and r.ptr(o + 4) is not None and A.is_text(r, r.ptr(o + 4), 12) and r.d[o + 24] <= 6 \
        and (r.ptr(o + 28) is not None or r.d[o + 24] == 0)
    best = (0, None)
    for m in re.finditer(rb"[\x01-\x06]\x00\x00\x00...[\x08\x09]", r.d, re.S):
        o = m.start() - 24
        if o % 4 or not ok(o) or ok(o - 56):
            continue
        k = 0
        while ok(o + 56 * k):
            k += 1
        best = max(best, (k, o))
    k, o = best
    return (o - 56, k + 1) if k >= 100 else None


def find_teach_bits(r):
    """Emerald's TM and tutor tables: gTMHMLearnsets (8 bytes of flags a species, entry 0 empty; Bulbasaur's and Ivysaur's
    as vanilla Emerald has them, else the run of entries with flags only for the 58 TMs and HMs in which Bulbasaur's are
    Ivysaur's and Ivysaur's Venusaur's), gTutorMoves (Mega Punch, Swords Dance... 30 moves) and sTutorLearnsets right
    after it (4 bytes a species; 8 with more than 32 tutors)."""
    at = r.at
    v = F.Rom(os.path.join(F.ROMS, "emerald.gba"))
    bulba = v.d[v.at["tm_compat"] + 8:v.at["tm_compat"] + 24]
    cands = [o - 8 for o in aligned(r, bulba) if not any(r.d[o - 8:o])]
    if not cands:
        q = lambda o: int.from_bytes(r.d[o:o + 8], "little")
        for o in range(0, len(r.d) - 8 * r.nspecies, 4):
            if r.d[o + 8] and not any(r.d[o:o + 8]) and q(o + 8) & ~q(o + 16) == 0 and q(o + 16) & ~q(o + 24) == 0 \
                    and all(q(o + 8 * k) >> 58 == 0 for k in range(1, r.nspecies)) and bin(q(o + 8)).count("1") >= 8:
                cands.append(o)
    if len(cands) == 2:  # Perfect Emerald's own beside Emerald's (as its learnsets): its own, the one with more bits
        cands = [max(cands, key=lambda o: sum(bin(b).count("1") for b in r.d[o:o + 8 * r.nspecies]))]
    at["tm_compat"] = one("tm_compat", cands)
    tut = aligned(r, struct.pack("<15H", 5, 14, 25, 34, 38, 68, 69, 102, 118, 135, 138, 86, 153, 157, 164), 2)
    at["tutor_moves"] = one("tutor_moves", tut)
    n = 0  # as many as come before the zeros padding it (a hack's more: Extended Cut's 33), 2, 4 or 8 bytes of flags a species
    while r.u16(at["tutor_moves"] + 2 * n):
        n += 1
    size = 2 if n <= 16 else 4 if n <= 32 else 8
    at["tutor_compat"] = at["tutor_moves"] + 2 * n + (-(at["tutor_moves"] + 2 * n)) % min(size, 4)
    if any(r.d[at["tutor_compat"]:at["tutor_compat"] + size]):  # lists instead (Perfect Emerald's): a species' tutor numbers,
        # ended by 0xFF, from there on, in the pointer table the code reads (entry 0 the first list)
        at["tutor_lists"] = one("tutor_lists", refs(r, at["tutor_compat"]))
        def tutor_bits(sp):
            p, bits = r.ptr(at["tutor_lists"] + 4 * sp), 0
            while p is not None and r.d[p] != 0xFF and r.d[p] < n:
                bits, p = bits | 1 << r.d[p], p + 1
            return bits
        r.tutor_bits = tutor_bits
        del at["tutor_compat"]
    else:
        assert any(r.d[at["tutor_compat"] + size:at["tutor_compat"] + 2 * size]), "no tutor learnsets"
    r.TUTORS = (n, size)


def pokedex(r):
    """DX, MV, EDGES, SPR, IM, PL, ITEMS, ITIMG; name_of {species: name}, ikey {item: ITEMS entry}, place {mapsec: name}."""
    at, L = r.at, r.L
    type_of = lambda i: "fairy" if i == r.fairy else F.TYPES[i] if i < len(F.TYPES) else \
        r.name(at["type_names"] + 7 * i, 7).lower() if at["type_names"] is not None else str(i)
    place = r.place

    # ---------- moves ----------
    MV, (po, pz) = {}, L["power"]
    for i in range(1, r.nmoves):
        o, n = at["moves"] + L["move"] * i, r.mv_name(i)
        if n in ("-", ""):
            continue
        power, chance, t = r.u16(o + po) if pz == 2 else r.d[o + po], r.d[o + L["chance"]], type_of(r.d[o + L["type"]])
        MV[f"m{i}"] = {"n": n, "t": t, "k": "pso"[r.d[o + L["split"]]] if r.d[o + L["split"]] < 3 else "o",
                       "p": "—" if power <= 1 else str(power), "a": "—" if r.d[o + L["acc"]] == 0 else str(r.d[o + L["acc"]]),
                       "pp": r.d[o + L["pp"]], "d": r.mv_desc(i),
                       "x": f"{chance}% chance of the extra effect." if chance and chance < 100 else ""}
    ab_name = {i: r.ab_name(i) for i in range(r.nabilities)}
    ab_desc = {i: r.ab_desc(i) for i in range(r.nabilities)}

    # ---------- items ----------
    it0, nitems, IZ, (idesc, ipocket) = at["items"], r.nitems, r.ITEMSZ, r.it_fields
    tm_moves = [r.u16(at["tm_moves"] + 2 * i) for i in range(L["ntm"] + 8)]
    item_name = {i: r.it_name(i) for i in range(1, nitems)}
    # each pocket number's category (F.ITCATS), by items known to be in each
    known = {"Poké Ball": 2, "Great Ball": 2, "Potion": 0, "Antidote": 0, "Oran Berry": 4, "Pecha Berry": 4, "TM01": 3, "TM02": 3,
             "Mach Bike": 1, "Acro Bike": 1, "Town Map": 1}
    votes = {}
    for i, n in item_name.items():
        if n in known:
            votes.setdefault(r.d[it0 + IZ * i + ipocket], []).append(known[n])
    cat_of = {p: max(set(v), key=v.count) for p, v in votes.items()}
    ITEMS, ITIMG, ikey, icon_of, tm_of = [], [], {}, {}, {}
    for i, n in item_name.items():
        o = it0 + IZ * i
        if n in ("????????", "") or n.startswith("?"):
            continue
        tm, mv_key = re.fullmatch(r"(TM|HM)(\d+)", n), None
        if tm:
            mv = tm_moves[int(tm.group(2)) - 1 + (L["ntm"] if tm.group(1) == "HM" else 0)]
            if not mv:  # a TM slot the hack leaves unused (Run and Bun's TM51 to TM100)
                continue
            mv_key, n = f"m{mv}", f"{n} {MV[f'm{mv}']['n']}"
            tm_of[mv] = n.split()[0]
        it = {"k": F.key_of(n.split()[0] if tm else n), "n": n, "c": cat_of.get(r.d[o + ipocket], 0),
              "d": r.text(r.ptr(o + idesc)) if r.ptr(o + idesc) else "", "loc": []}
        if any(x["k"] == it["k"] for x in ITEMS):
            it["k"] += f"-{i}"
        if r.it_price(i):
            it["pr"] = r.it_price(i)
        if mv_key:
            it["mv"] = mv_key
        ic, pal = r.ptr(at["item_icons"] + 8 * i), r.ptr(at["item_icons"] + 8 * i + 4)
        if ic is not None and pal is not None and r.d[ic] == 0x10 and r.d[pal] == 0x10 and r.u32(pal) >> 8 >= 0x20:  # (16 colours)
            if (ic, pal) not in icon_of:
                icon_of[(ic, pal)] = len(ITIMG)
                ITIMG.append(base64.b64encode(F.png(24, 24, F.tiled(r.lz77(ic), 3, 3), r.colors(pal, compressed=True))).decode())
            it["im"] = icon_of[(ic, pal)]
        ITEMS.append(it)
        ikey[i] = it
    print(f"  {len(ITEMS)} items, {len(tm_of)} TMs and HMs, pockets {cat_of}")

    # ---------- Pokédex ----------
    si, S = at["species_info"], L["species"]
    abilities_of = lambda sp: [r.u16(si + S * sp + a) for a in L["abilities"] + L.get("innates", ())]
    species, seen_data, alias, flags_of = [], {}, {}, {}
    for sp in r.species_ids:
        o = si + S * sp
        n, no = r.sp_name(sp), r.dex_no(sp)
        if n in ("", "-", "?") or n.startswith("?") or not any(r.d[o:o + 6]) or r.ptr(at["palettes"] + 8 * sp) is None:
            continue
        fl = r.u16(o + L["flags"])
        flags_of[sp] = {f for bit, f in L["flag_bits"].items() if fl & bit}
        # a cosmetic form (Unown's letters, Vivillon's patterns): the same stats, types and abilities as one before it
        sig = (no, n, r.d[o:o + 8], tuple(abilities_of(sp)))
        if sig in seen_data:
            alias[sp] = seen_data[sig]
            continue
        seen_data[sig] = sp
        species.append((sp, no, n))
    # forms an item, a move or a battle makes (from the evolution table's form methods): Mega, Primal
    forms = L["forms"]
    form_of, form_edges = {}, []
    for sp, _, _ in species:
        for how, prm, to in r.forms_of(sp):
            if how in forms:
                kind = forms[how]
                form_of[to] = (kind, item_name.get(prm, "") if kind != "mega-move" else "")
                text = {"mega": f"Mega Evolution, holding {item_name.get(prm, prm)}", "primal": f"Primal Reversion, holding {item_name.get(prm, prm)}",
                        "mega-move": f"Mega Evolution, knowing {MV.get(f'm{prm}', {}).get('n', prm)}"}[kind]
                form_edges.append((sp, to, text))
    egg_moves, p = {}, at.get("egg_moves")
    while p is not None and r.u16(p) != 0xFFFF:
        v = r.u16(p)
        if v > 20000:
            cur = egg_moves.setdefault(v - 20000, [])
        else:
            cur.append(f"m{v}")
        p += 2
    prefix = [("mega", "Mega"), ("primal", "Primal"), ("alolan", "Alolan"), ("galarian", "Galarian"), ("hisuian", "Hisuian")]
    DX, SPR, IM, PL, key, name_of, used, first = [], {}, [], [], {}, {}, set(), {}
    for sp, no, n in species:
        o = si + S * sp
        b = r.d[o:o + S]
        types = "/".join(type_of(x).title() for x in dict.fromkeys((b[L["types"][0]], b[L["types"][1]])))
        orig, fl = n, flags_of[sp] | ({form_of[sp][0].replace("mega-move", "mega")} if sp in form_of else set())
        pre = next((p for f, p in prefix if f in fl), None)
        if pre:
            xy = re.search(r"[\sa-z]([XY])$", form_of.get(sp, ("", ""))[1])  # Charizardite X, CharizarditeX
            n = f"{pre} {n}" + (f" {xy.group(1)}" if xy else "")
        elif (no, n) in first:  # another form under its species' name: by its types, else numbered
            n = f"{n} ({types})" if f"{n} ({types})" not in used and types != first[(no, n)] else \
                next(f"{n} (Form {j})" for j in range(2, 99) if f"{n} (Form {j})" not in used)
        if n in used:
            n = next(f"{n} (Form {j})" for j in range(2, 99) if f"{n} (Form {j})" not in used)
        first.setdefault((no, orig), types)
        used.add(n)
        k = F.key_of(n)
        key[sp], name_of[sp] = k, n
        ev = r.u16(o + L["ev"])
        abilities = []
        for j, a in enumerate(abilities_of(sp)):
            if j >= 3 and a and a in ab_name:  # an innate (Elite Redux's): always active, beside the chosen one
                abilities.append([f"{ab_name[a]} (innate)", ab_desc[a], 0])
            elif a and a in ab_name and ab_name[a] not in [x[0] for x in abilities]:
                abilities.append([ab_name[a], ab_desc[a], 1 if j == 2 else 0])
        g = b[L["gender"]]
        e = {"k": k, "n": n, "no": no, "rn": 0, "mg": 1 if fl & {"mega", "primal"} else 0, "tg": "",
             "s": [b[0], b[1], b[2], b[4], b[5], b[3]], "ev": [(ev >> s) & 3 for s in (0, 2, 4, 8, 10, 6)],
             "t": list(dict.fromkeys(type_of(x) for x in (b[L["types"][0]], b[L["types"][1]]))), "ab": abilities,
             "g": {"none": True} if g == 255 else {"f": {0: 0, 31: 12.5, 63: 25, 127: 50, 191: 75, 254: 100}.get(g, round(g * 100 / 255, 1))},
             "eg": list(dict.fromkeys(F.EGG_GROUPS[b[x]] for x in L["eggs"] if 0 < b[x] < len(F.EGG_GROUPS))),
             "cy": b[L["cycles"]], "fr": b[L["friend"]], "ex": r.u16(o + L["exp"]), "ca": b[L["catch"]],
             "gr": F.GROWTH[b[L["growth"]]] if b[L["growth"]] < len(F.GROWTH) else "",
             "co": F.COLORS[b[L["color"]] & 0x7F] if (b[L["color"]] & 0x7F) < 10 else ""}
        d = r.dex_of(no)
        if d is not None:
            e.update({"cat": d[0], "h": d[1], "w": d[2], "tx": d[3]})
        lv, p = [], r.ptr(at["learnsets"] + 4 * sp) if sp < getattr(r, "nreal", r.nspecies) else None
        while p is not None and r.u16(p) not in r.learn_end and len(lv) < 128:
            if f"m{r.u16(p)}" in MV:
                lv.append([r.u16(p + 2), f"m{r.u16(p)}"])
            p += 4
        e["lv"] = lv
        teach = list(dict.fromkeys(r.teach_of(sp)))
        e["tm"] = [[t, f"m{m}"] for t, m in sorted(((tm_of[m], m) for m in teach if m in tm_of), key=lambda x: (x[0][:2] == "HM", x[0]))]
        e["tu"] = [f"m{m}" for m in teach if m not in tm_of and f"m{m}" in MV]
        e["eggm"] = egg_moves.get(sp, [])
        common, rare = (r.u16(o + x) for x in L["items"])
        if common and common == rare and common in item_name:
            e["hi"] = [[item_name[common], 100, ""]]
        elif common or rare:
            e["hi"] = [[item_name[x], pct, ""] for x, pct in ((common, 50), (rare, 5)) if x in item_name]
        DX.append(e)
        pal = r.colors(r.ptr(at["palettes"] + 8 * sp), compressed=True)
        shiny = r.colors(r.ptr(at["shiny_palettes"] + 8 * sp), compressed=True)
        SPR[k] = [len(IM), len(IM) + 1, len(PL)]
        for t in ("front_pics", "back_pics"):
            pic = r.ptr(at[t] + 8 * sp)
            if pic is None or not r.packed(pic):
                print(f"  {n}: {t[:-5]} picture isn't LZ77, left empty")
                IM.append(base64.b64encode(F.png(64, 64, [0] * 4096, pal)).decode())
                continue
            IM.append(base64.b64encode(F.png(64, 64, F.tiled(r.lz77(pic)[:0x800], 8, 8), pal)).decode())
        PL.append(b"".join(pal).hex() + "|" + b"".join(shiny).hex())
    DX.sort(key=lambda e: (e["no"] == 0, e["no"]))
    for sp, base in alias.items():  # a cosmetic form in a wild table or a party: as its species
        if base in name_of:
            key[sp], name_of[sp] = key[base], name_of[base]
    print(f"  {len(DX)} Pokémon (of {r.nspecies - 1} species slots, {len(alias)} cosmetic forms as their species)")

    # ---------- evolutions ----------
    EDGES, evos = [], L["evos"]
    for sp, _, _ in species:
        for how, prm, to in r.evo_of(sp):
            if how in forms or to not in key or how >= len(evos) or (to in alias and key[to] == key[sp]):
                if how not in forms and to in key and how >= len(evos):
                    EDGES.append({"a": key[sp], "b": key[to], "t": f"Evolution method {how} ({prm})", "mg": 0})
                continue
            f = dict(p=prm, item=item_name.get(prm, prm), move=MV.get(f"m{prm}", {}).get("n", prm), species=name_of.get(prm, prm),
                     type=type_of(prm).title() if prm < 32 else prm, mapsec=place.get(prm, prm), nature=X.NATURES[prm] if prm < 25 else prm)
            EDGES.append({"a": key[sp], "b": key[to], "t": evos[how].format(**f), "mg": 0})
    for sp, to, text in form_edges:
        if sp in key and to in key:
            EDGES.append({"a": key[sp], "b": key[to], "t": text, "mg": 1})
    return {"DX": DX, "MV": MV, "EDGES": EDGES, "SPR": SPR, "IM": IM, "PL": PL, "ITEMS": ITEMS, "ITIMG": ITIMG}, name_of, ikey, place


def main(args):
    if len(args) != 1 or args[0] not in HACKS:
        sys.exit(__doc__)
    hack = HACKS[args[0]]
    path = os.path.join(F.ROMS, args[0] + ".gba")
    sha = hashlib.sha1(open(path, "rb").read()).hexdigest()
    if sha != hack["sha1"]:
        print(f"warning: {path} is not the ROM this was checked against (SHA-1 {sha})")
    r = Rom(path, hack)
    print(f"{path}: {r.d[0xA0:0xAC].decode('ascii', 'replace').strip(chr(0))}, a pokeemerald build")
    find_tables(r)
    if r.L.get("vanilla"):
        c = F.build(r, connected_first=True, kanto=hack.get("region", hack["name"]), regions=hack.get("regions"))
    else:
        c, name_of, ikey, place = pokedex(r)
        c.update(F.world(r, place, name_of, ikey, connected_first=True, kanto=hack.get("region", hack["name"]), regions=hack.get("regions")))
    c.update({"NAMEKEY": {e["n"]: e["k"] for e in c["DX"]}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in c["DX"]},
              "ITCATS": F.ITCATS, "KINDL": F.KINDL, "METHODS": F.METHODS, "DAYPARTS": [], "REGION": ""})
    globals()["check_" + args[0]](c)
    c.update({"HACKNAME": hack["name"], "CREDIT": hack["credit"], "PACKDATE": hack["date"], "PACKREV": hack.get("rev", 0)})
    import_romdocs.import_guide(hack["slug"], {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    print(f"{len(c['DX'])} Pokémon, {len(c['DATA'])} areas with {sum(len(a['rows']) for a in c['DATA'])} encounter tables, "
          f"{len(c['ITEMS'])} items ({locs} with places), {len(c['SPR'])} sprite sets, {len(c['ITIMG'])} item icons, "
          f"{len(c['EDGES'])} evolutions")


def check_emeraldextendedcut(c):
    """Emerald Extended Cut: Emerald's 386 with its own maps: the truck at 34.40, Hoenn, Kanto, the Sevii Islands and
    Johto, 33 tutors, 4 items past Emerald's. Facts read by hand from the ROM (offsets as find_tables() prints them); its
    tables found on vanilla Emerald give vanilla's addresses."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert len(dx) == 386 and c["start"] == (34, 40) and dx["treecko"]["no"] == 252 and dx["treecko"]["cat"] == "Wood Gecko"
    assert dx["bulbasaur"]["lv"][:2] == [[1, "m33"], [4, "m45"]] and "m338" in dx["venusaur"]["tu"]  # Frenzy Plant, tutor 31
    assert {"Emerald", "Gs Ball", "Wish Star", "Giant Hook"} <= {i["n"] for i in c["ITEMS"]}
    r101 = next(a for a in c["DATA"] if a["name"] == "Route 101")["rows"][0]
    assert r101["d"][:2] == [["Wurmple", 45, "L2-3"], ["Poochyena", 45, "L2-3"]], r101
    ad = c["ATLASDATA"]
    party = {p[3]: ad["trainers"][p[6]] for m in ad["maps"] for p in m["pins"] if p[0] == "trainer"}
    assert party["Leader Roxanne"]["mons"] == [["Geodude", 15], ["Larvitar", 16], ["Nosepass", 17]] and party["Leader Roxanne"]["pic"] is not None
    assert party["Leader Falkner"]["mons"][0] == ["Doduo", 36] and "Leader Brock" in party
    assert {m.get("region") for m in ad["maps"]} >= {"Hoenn", "Johto", "Kanto", "Sevii Islands"}
    assert {"Littleroot Town", "Newbark Town", "Pallet Town", "Crossgate Town"} <= {m["name"] for m in ad["maps"]}
    print("  Emerald Extended Cut checks passed")


def check_perfectemerald(c):
    """Perfect Emerald (v8.6): Emerald's structs, 40-byte species, its own learnsets, TM and tutor sets, egg moves and wild
    tables kept beside Emerald's. Facts read by hand from the ROM (offsets as find_tables() prints them)."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    b = dx["bulbasaur"]
    assert len(dx) == 431 and c["start"] == (25, 40) and b["s"] == [45, 49, 49, 65, 65, 45] and [a[0] for a in b["ab"]] == ["Overgrow"]
    assert b["lv"][:3] == [[1, "m33"], [4, "m45"], [7, "m73"]] and [27, "m36"] in b["lv"]  # Take Down: its own list, not Emerald's
    assert "m14" in b["tu"] and ["TM09", "m331"] in b["tm"] and "mime-jr" in dx and c["MV"]["m3"]["p"] == "20"  # Double Slap 20
    r101 = next(a for a in c["DATA"] if a["name"] == "Route 101")["rows"]
    assert len(r101) == 1 and r101[0]["d"][:3] == [["Wurmple", 40, "L2-3"], ["Poochyena", 40, "L2-3"], ["Zigzagoon", 9, "L2-3"]]
    assert r101[0]["n"][0] == ["Poochyena", 60, "L2-3"], r101
    ad = c["ATLASDATA"]
    pins = {(m["name"], p[3]): ad["trainers"][p[6]] for m in ad["maps"] for p in m["pins"] if p[0] == "trainer"}
    assert pins[("Route 102", "Youngster Calvin")]["mons"] == [["Poochyena", 5]]
    assert pins[("Rustboro City", "Leader Roxanne")]["mons"] == [["Geodude", 12], ["Geodude", 12], ["Nosepass", 15]]
    print("  Perfect Emerald checks passed")


def check_eliteredux(c):
    """Elite Redux: facts read by hand from the ROM (offsets as find_er_tables() prints them)."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    b = dx["bulbasaur"]
    assert b["s"] == [47, 49, 49, 65, 65, 45] and b["t"] == ["grass", "poison"] and b["cat"] == "Seed" and (b["h"], b["w"]) == (7, 69)
    assert [a[0] for a in b["ab"]] == ["Chloroplast", "Pastel Veil", "Chlorophyll", "Overgrow (innate)", "Thick Fat (innate)",
                                       "Poison Absorb (innate)"], b["ab"]
    assert b["lv"][:2] == [[1, "m331"], [1, "m45"]] and len(b["lv"]) == 25 and ["TM06", "m92"] in b["tm"] and b["tu"]
    assert dx["treecko"]["no"] == 252 and dx["terapagos"]["t"] == ["normal"] and len(dx) > 1700
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("bulbasaur", "ivysaur")] == "Lv. 16" and edges[("kirlia", "gallade")] == "Lv. 30 (male)"
    assert edges[("venusaur", "mega-venusaur-y")] == "Mega Evolution, holding Venusaurite Y" and ("eevee", "vaporeon") in edges
    assert edges[("kyogre", "primal-kyogre")] == "Primal Reversion, holding Blue Orb" and ("vaporeon", "eevee") not in edges
    assert c["MV"]["m85"] == {**c["MV"]["m85"], "n": "Thunderbolt", "k": "s", "p": "90", "pp": 15}
    assert {"TM01 Focus Punch", "HM01 Cut", "Venusaurite X"} <= {i["n"] for i in c["ITEMS"]}
    r101 = next(a for a in c["DATA"] if a["name"] == "Route 101")["rows"][0]
    assert r101["m"] == "Walk" and r101["d"][:2] == [["Zigzagoon", 20, "L2"], ["Poochyena", 20, "L2"]], r101
    ad = c["ATLASDATA"]
    pins = [(m["name"], m.get("roomLabel"), p[3], ad["trainers"][p[6]]) for m in ad["maps"] for p in m["pins"] if p[0] == "trainer"]
    calvin = next(t for n, room, who, t in pins if n == "Route 102" and who == "Youngster Calvin")
    assert [x[0] for x in calvin["teams"]] == ["Normal", "Insane", "Hell"] and calvin["mons"][0] == ["Tinkatink", "cap"]
    rox = next(t for n, room, who, t in pins if room == "Gym" and who == "Leader Roxanne")
    assert rox["mons"][:2] == [["Anorith", "cap"], ["Lileep", "cap"]] and rox["pic"] is not None
    assert c["start"] == (0, 9) and {"Littleroot Town", "Route 101", "Ever Grande City"} <= {m["name"] for m in ad["maps"]}
    print("  Elite Redux checks passed")


def check_quetzal(c):
    """Quetzal: facts read by hand from the ROM (offsets as find_tables() prints them)."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    b = dx["bulbasaur"]
    assert b["s"] == [45, 49, 49, 65, 65, 45] and b["t"] == ["grass", "poison"] and b["cat"] == "Seed" and (b["h"], b["w"]) == (7, 69)
    assert [a[0] for a in b["ab"]] == ["Overgrow", "Chlorophyll"] and b["lv"][:3] == [[1, "m33"], [1, "m45"], [3, "m22"]]
    assert ["TM06", "m92"] in b["tm"] and b["tu"] and b["eggm"] and "mega-venusaur" in dx and "alolan-rattata" in dx
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("bulbasaur", "ivysaur")] == "Lv. 16" and edges[("eevee", "vaporeon")] == "Use Water Stone"
    assert c["MV"]["m85"] == {**c["MV"]["m85"], "n": "Thunderbolt", "k": "s", "p": "90", "pp": 15}
    assert {"TM01 Focus Punch", "HM01 Cut", "Poké Ball"} <= {i["n"] for i in c["ITEMS"]} and len(c["IM"]) == 2 * len(c["DX"])
    r101 = next(a for a in c["DATA"] if a["name"] == "Route 101")["rows"][0]
    assert r101["m"] == "Walk" and r101["d"][:2] == [["Sentret", 20, "L2"], ["Zigzagoon", 20, "L2"]], r101
    ad = c["ATLASDATA"]
    pins = {(m["name"], p[3]): ad["trainers"][p[6]] for m in ad["maps"] for p in m["pins"] if p[0] == "trainer"}
    assert pins[("Route 102", "Youngster Calvin")]["mons"] == [["Bidoof", 5]]
    rox = pins[("Rustboro City", "Leader Roxanne")]
    assert rox["mons"] == [["Scraggy", 16], ["Flamigo", 16], ["Lucario", 19]] and rox["pic"] is not None
    assert c["start"] == (25, 40) and {"Littleroot Town", "Route 101", "Ever Grande City"} <= {m["name"] for m in ad["maps"]}
    print("  Quetzal checks passed")


def check_runandbun(c):
    """Run and Bun: facts read by hand from the ROM (offsets as find_tables() prints them)."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    b = dx["bulbasaur"]
    assert b["s"] == [45, 49, 49, 65, 65, 45] and b["t"] == ["grass", "poison"] and b["ex"] == 64
    assert [a[0] for a in b["ab"]] == ["Overgrow", "Chlorophyll"] and b["ab"][1][2] == 1, b["ab"]
    assert b["lv"][:2] == [[1, "m33"], [1, "m45"]] and b["cat"] == "Seed"
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("bulbasaur", "ivysaur")] == "Lv. 16" and edges[("venusaur", "mega-venusaur")] == "Mega Evolution, holding Venusaurite"
    assert edges[("kyogre", "primal-kyogre")].startswith("Primal Reversion") and not any("method" in t for t in edges.values())
    assert dx["hisuian-samurott"]["t"] == ["water", "dark"] and dx["alolan-rattata"]["no"] == 19 and not any(any(e["ev"]) for e in c["DX"])
    assert {"TM01 Struggle Bug", "HM08 Dive"} <= {i["n"] for i in c["ITEMS"]} and not any(i["n"].startswith("TM51") for i in c["ITEMS"])
    r101 = next(a for a in c["DATA"] if a["name"] == "Route 101")["rows"][0]
    assert r101["m"] == "Walk" and r101["d"][:2] == [["Bunnelby", 30, "L2-3"], ["Lillipup", 20, "L2-3"]], r101
    ad = c["ATLASDATA"]
    party = {p[3]: ad["trainers"][p[6]] for m in ad["maps"] for p in m["pins"] if p[0] == "trainer"}
    assert party["Youngster Calvin"]["mons"] == [["Poochyena", 5], ["Lillipup", 6], ["Rookidee", 6]]
    assert party["Leader Roxanne"]["mons"][0] == ["Bisharp", 23] and party["Leader Roxanne"]["pic"] is not None
    assert {"Littleroot Town", "Route 101", "Rustboro City", "Ever Grande City"} <= {m["name"] for m in ad["maps"]}
    print("  Run and Bun checks passed")


if __name__ == "__main__":
    main(sys.argv[1:])
