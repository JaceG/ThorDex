#!/usr/bin/env python3
"""Builds a guide pack from a Pokémon Yellow ROM hack by reading the ROM itself (for hacks with no published source).

  git clone -q --depth 1 https://github.com/pret/pokeyellow.git data-src/pokeyellow   # once
  make -C data-src/pokeyellow pokeyellow.gbc    # RGBDS 1.0.x: pokeyellow.sym, the address of every table in Yellow
  cp ~/Downloads/"Pokemon - Yellow Version (USA, Europe).gbc" data-src/roms/yellow.gbc   # the vanilla check
  python3 tools/import_gb1rom.py yellowrediscovered   # data-src/roms/yellowrediscovered.gb -> data-src/packs/yellow-rediscovered/
  python3 tools/import_gb1rom.py yellow               # vanilla Yellow through the same reader, checked; writes no pack
  python3 -I tools/make_pack.py data-src/packs/yellow-rediscovered data-src/packs-out

A Yellow-layout hack keeps Yellow's engine and data formats (pret's disassembly is the reference for every table
below) but may move a table when it changes it. So each table is found the way the game finds it: the code that loads
it (SITES, by pret's label of that code) is looked up in the hack by its bytes with 16-bit operands masked, and the
pointer it loads there is the table; its bank is the code's own, or the `ld a, BANK` before it. Every table's address
is printed, and the vanilla ROM read the same way must give pret's addresses and data (check_vanilla()).

It builds the constants a ROMDocs guide page holds and hands them to import_romdocs.import_guide, as import_yl.py does
from Yellow Legacy's source (its helpers and choices are reused: Special shown as both Sp. Atk and Sp. Def, no shinies,
Game Boy Color palettes, the Kanto overview placed by map connections). What a player can reach: the maps a new game
gets to from NewGameWarp's map through warps and map connections (Gen 1's scripted warps are code: the maps they lead
to are reached by stairs as well); wild tables, items, trainers and gifts are read from those maps only. A map the
hack kept as Yellow has it (same size, tileset and town-map name) takes pret's room name; any other is "Inside".
Gifts and one-time battles are read from the map's script bank by their code patterns (lb bc + call GiveItem /
GivePokemon, ld [wCurOpponent] + ld [wCurEnemyLevel]).
"""
import base64, bisect, functools, hashlib, os, re, subprocess, sys, tempfile

import import_pc as P
import import_romdocs
import import_yl as Y

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROMS = os.path.join(ROOT, "data-src", "roms")
PRET = os.path.join(ROOT, "data-src", "pokeyellow")
Y.SRC = PRET  # import_yl's source readers (consts, lines, labelled) read pret's constants: names and formats only
HACKS = {
    "yellowrediscovered": {
        "slug": "yellow-rediscovered", "name": "Yellow Rediscovered", "sha1": "408edaf11439d3da7c0f7c45182ba72efcaee552",
        "credit": "Pokédex, encounters, items, maps and sprites read from the Yellow Rediscovered ROM (by Dragostino), "
                  "using the pret Yellow disassembly for its formats.",
        "date": "2026-09-11", "rev": 0},  # Hackdex: "What changed in V1.93.3 September 11, 2026", first uploaded the same day
    "yellow": {"sha1": "cc7d03262ebfaf2f06772c1a480c7d9d5f4a38e1"},  # Pokémon Yellow (USA, Europe): the check only
}
# table: (pret label of the code that loads it, which load there if it loads it more than once)
SITES = {
    "BaseStats": "GetMonHeader", "PokedexOrder": "IndexToPokedex", "PokedexEntryPointers": "DrawDexEntryOnScreen",
    "EvosMovesPointerTable": "GetMonLearnset", "Moves": "ReadMove", "TypeNames": "PrintType_", "NamePointers": "GetName",
    "TechnicalMachines": "TMToMove", "TechnicalMachinePrices": "GetMachinePrice", "ItemPrices": "InitList",
    "KeyItemFlags": "IsKeyItem_", "WildDataPointers": "LoadWildData", "WildMonEncounterSlotChances": "TryDoWildEncounter",
    "SuperRodFishingSlots": "ReadSuperRodData", "GoodRodMons": "ItemUseGoodRod", "MapHeaderPointers": "GetMapHeaderPointer",
    "MapHeaderBanks": "SwitchToMapRomBank", "Tilesets": "LoadTilesetHeader", "ExternalMapEntries": "LoadTownMapEntry",
    "InternalMapEntries": "LoadTownMapEntry", "HiddenEventMaps": "CheckForHiddenEvent", "TrainerDataPointers": "ReadTrainer",
    "TrainerPicAndMoneyPointers": "GetTrainerInformation", "MonsterPalettes": "DeterminePaletteIDOutOfBattle",
    "CGBBasePalettes": "GetCGBBasePalAddress", "PrizeDifferentMenuPtrs": "GetPrizeMenuId",
    "PrizeMonLevelDictionary": "GetPrizeMonLevel", "NewGameWarp": "LoadSpecialWarpData",
}
NAMES = {"MonsterNames": (0, "GetMonName"), "MoveNames": (1, "GetMoveName"), "ItemNames": (3, "GetItemName"),
         "TrainerNames": (6, "GetTrainerName_")}  # NamePointers index, and the routine that sets its bank
BANK_FROM = {"ItemPrices": "GetItemPrice"}  # a table loaded by pointer in one place, its bank set in another
CODE = ["Bankswitch", "GetItemPrice", "PrepareForSpecialWarp", "GiveItem", "GivePokemon", "HiddenItems", "UncompressMonSprite", "ItemUseOldRod", "_LoadTrainerPic",
        "GenerateRandomFishingEncounter", "GetDamageVarsForPlayerAttack", "SetPal_Overworld"]  # found by their own bytes
OP3 = {0x01, 0x11, 0x21, 0x31, 0x08, 0xC2, 0xC3, 0xC4, 0xCA, 0xCC, 0xCD, 0xD2, 0xD4, 0xDA, 0xDC, 0xEA, 0xFA}
OP2 = {0x06, 0x0E, 0x16, 0x1E, 0x26, 0x2E, 0x36, 0x3E, 0x18, 0x20, 0x28, 0x30, 0x38, 0xC6, 0xCE, 0xD6, 0xDE, 0xE6, 0xEE,
       0xF6, 0xFE, 0xE0, 0xF0, 0xE8, 0xF8, 0xCB, 0x10}
ITCATS, KINDL, METHODS = Y.ITCATS, Y.KINDL, Y.METHODS
BLOCK, STEP = Y.BLOCK, Y.STEP
DIRS = [(8, "north"), (4, "south"), (2, "west"), (1, "east")]  # connection bits, in the header's order


def off(bank, a):
    return a if a < 0x4000 else bank * 0x4000 + a - 0x4000


def oplen(op):
    return 3 if op in OP3 else 2 if op in OP2 else 1


def signature(d, p, n):
    """A regex of the n code bytes from p, 16-bit operands masked (a moved table or routine changes only those)."""
    out, q = b"", p
    while q < p + n:
        k = oplen(d[q])
        out += re.escape(d[q:q + 1]) + (b"(?s:..)" if k == 3 else re.escape(d[q + 1:q + k]))
        q += k
    return out


@functools.lru_cache(maxsize=None)
def pret():
    """(vanilla Yellow as pret builds it, {label: offset}, sorted offsets and labels) from pokeyellow.gbc / .sym."""
    v = open(os.path.join(PRET, "pokeyellow.gbc"), "rb").read()
    sym = {}
    for l in open(os.path.join(PRET, "pokeyellow.sym")):
        m = re.match(r"([0-9a-f]+):([0-9a-f]+) (\S+)", l)
        if m:  # ROM labels as offsets; RAM labels (wCurOpponent...) as their address
            x = int(m.group(2), 16)
            sym[m.group(3)] = off(int(m.group(1), 16), x) if x < 0x8000 else x
    order = sorted((a, n) for n, a in sym.items() if a < len(v))
    return v, sym, [a for a, _ in order], [n for _, n in order]


def label_at(p):
    _, _, addrs, names = pret()
    return names[bisect.bisect_right(addrs, p) - 1]


@functools.lru_cache(maxsize=None)
def charmap():
    """byte -> text as pret's source writes it (the first charmap line for each byte: the English one)."""
    out = {}
    for l in Y.lines("constants/charmap.asm"):
        m = re.match(r'\s*charmap\s+"([^"]*)",\s*\$([0-9a-f]{2})', l)
        if m:
            out.setdefault(int(m.group(2), 16), m.group(1))
    return out


class Rom:
    def __init__(self, path):
        self.d = open(path, "rb").read()
        self.at = {}  # table / routine -> ROM offset

    def u8(self, o):
        return self.d[o]

    def u16(self, o):
        return self.d[o] | self.d[o + 1] << 8

    def bcd(self, o, n):
        return int(self.d[o:o + n].hex())

    def string(self, o, stop=(0x50,), limit=400):
        """Text from o to its terminator: line breaks as "\n" (import_yl.text joins them), control codes dropped."""
        cm, out = charmap(), ""
        for b in self.d[o:o + limit]:
            if b in stop:
                break
            c = cm.get(b, "")
            out += "\n" if c in ("<NEXT>", "<LINE>", "<PARA>", "<CONT>", "<_CONT>", "<PAGE>") else "" if c in ("<NULL>",) else c
        return out

    def strings(self, o, n):
        out = []
        for _ in range(n):
            out.append(self.string(o))
            o = self.d.index(0x50, o) + 1
        return out

    def locate(self, show=True):
        """Every table in SITES and NAMES and routine in CODE, found in this ROM; printed for the record."""
        v, sym, _, _ = pret()
        for name in CODE + [fn for _, fn in NAMES.values()]:
            self.at[name] = self.unique(v, sym[name], name)
        for name, fn in SITES.items():
            t = sym[name]
            lo = t if t < 0x4000 else t % 0x4000 + 0x4000
            sites = [p - 1 for p in (m.start() for m in re.finditer(re.escape(bytes((lo & 255, lo >> 8))), v))
                     if v[p - 1] in (0x01, 0x11, 0x21) and label_at(p - 1).split(".")[0] == fn]
            assert sites, (name, fn)
            p = sites[0]
            h = self.unique(v, p, f"{name} in {fn}")
            vb = t // 0x4000
            bank = 0 if vb == 0 else h // 0x4000 if vb == p // 0x4000 else \
                self.bank_set(BANK_FROM[name], vb) if name in BANK_FROM else self.bank_set(p, vb, h)
            self.at[name] = off(bank, self.u16(h + 1))
        for name, (i, fn) in NAMES.items():  # GetName's NamePointers, in the bank its caller switches to
            self.at[name] = off(self.bank_set(fn, sym[name] // 0x4000), self.u16(self.at["NamePointers"] + 2 * i))
        if show:
            print("  tables:", ", ".join(f"{k} {x // 0x4000:02x}:{x % 0x4000 + (0x4000 if x >= 0x4000 else 0):04x}" for k, x in self.at.items()))

    def imm(self, fn, label):
        """The byte an `ld a, n` at pret's label (in routine fn) loads, read from this ROM's copy of fn."""
        v, sym, _, _ = pret()
        h = self.at[fn] + sym[label] - sym[fn]
        assert v[sym[label]] == 0x3E and self.d[h] == 0x3E, f"{label}: not ld a, n"
        return self.d[h + 1]

    def bank_set(self, p, vb, h=None):
        """The bank a `ld a, BANK(table)` loads near vanilla code p (a label: its routine), read from the same place in
        this ROM's copy of the code (at h, or the routine found by locate())."""
        v, sym, _, _ = pret()
        if isinstance(p, str):
            p, h = sym[p], self.at[p]
        q = min((x for x in range(p - 96, p + 64) if v[x] == 0x3E and v[x + 1] == vb), key=lambda x: abs(x - p))
        assert self.d[h + q - p] == 0x3E, f"no ld a, BANK at {h + q - p:x}"
        return self.d[h + q - p + 1]

    def unique(self, v, p, what):
        """Where the vanilla code at p is in this ROM: the one place its bytes (operands masked) match, by the shortest
        such signature."""
        for n in (12, 16, 24, 32, 48, 64):
            hits = [m.start() for m in re.finditer(signature(v, p, n), self.d)]
            if len(hits) <= 1:
                break
        assert len(hits) == 1, f"{what}: {len(hits)} places in the ROM look like it"
        return hits[0]


# ---------- pictures ----------

def uncompress_pic(d, o):
    """(width, height, rows of shades 0 black - 3 white) of a Gen 1 compressed picture (home/uncompress.asm)."""
    pos = [o * 8]

    def bit():
        b = d[pos[0] >> 3] >> (7 - (pos[0] & 7)) & 1
        pos[0] += 1
        return b

    def bits(n):
        x = 0
        for _ in range(n):
            x = x << 1 | bit()
        return x
    w, h = bits(4), bits(4)
    size = w * h * 8  # bytes in each of the two bit planes

    def plane():
        groups, rle = [], not bit()
        while len(groups) < size * 4:
            if rle:
                i = 0
                while bit():
                    i += 1
                groups += [0] * ((2 << i) - 1 + bits(i + 1))
            else:
                while len(groups) < size * 4:
                    g = bits(2)
                    if not g:
                        break
                    groups.append(g)
            rle = not rle
        # groups run down columns two pixels wide, 8*h tall; to a column-major byte buffer (8 px wide columns)
        out = bytearray(size)
        for i, g in enumerate(groups[:size * 4]):
            col2, y = divmod(i, h * 8)  # col2: which 2-pixel-wide column
            out[(col2 // 4) * h * 8 + y] |= g << (6 - 2 * (col2 % 4))
        return out

    def delta(buf):
        """Each row, left to right across the byte columns: a 1 bit toggles the pixel, a 0 keeps it."""
        for y in range(h * 8):
            prev = 0
            for c in range(w):
                i, out = c * h * 8 + y, 0
                for k in range(7, -1, -1):
                    prev ^= buf[i] >> k & 1
                    out |= prev << k
                buf[i] = out
    second_in_1 = bit()  # the first chunk goes to buffer 2 when set
    first = plane()
    mode = bit()
    if mode:
        mode += bit()
    second = plane()
    lo, hi = (second, first) if second_in_1 else (first, second)  # sSpriteBuffer1: low bit plane, 2: high
    if mode == 0:
        delta(lo), delta(hi)
    else:  # XorSpriteChunks: the second chunk is XORed with the decoded first (mode 2 decodes the second too)
        if mode == 2:
            delta(second)
        delta(first)
        for i in range(size):
            second[i] ^= first[i]
    rows = []
    for y in range(h * 8):
        r = []
        for c in range(w):
            a, b = lo[c * h * 8 + y], hi[c * h * 8 + y]
            r += [3 - ((b >> k & 1) << 1 | (a >> k & 1)) for k in range(7, -1, -1)]
        rows.append(r)
    return w * 8, h * 8, rows


def picture(r, bank, ptr, pal):
    """A compressed picture as an indexed PNG in a GBC palette (white, light, dark, black), as import_yl draws them."""
    _, _, rows = uncompress_pic(r.d, off(bank, ptr))
    _, light, dark, black = pal
    return base64.b64encode(Y.recolor(P.png(rows, light, dark), black)).decode()


# ---------- maps ----------

def read_maps(r):
    """{map id: header, events, text pointers...} for every slot of MapHeaderPointers that holds a map (an unused slot
    points at whatever: its counts break the limits of map_data_constants.asm)."""
    a = r.at
    lim = Y.consts("constants/map_data_constants.asm", True)
    n_ts = Y.consts("constants/tileset_constants.asm", True)["NUM_TILESETS"]
    n = (a["MapHeaderBanks"] - a["MapHeaderPointers"]) // 2  # the bank list follows the pointer list
    maps = {}
    for i in range(n):
        bank, h = r.u8(a["MapHeaderBanks"] + i), off(r.u8(a["MapHeaderBanks"] + i), r.u16(a["MapHeaderPointers"] + 2 * i))
        if not 0 < bank < len(r.d) // 0x4000:
            continue
        m = {"id": i, "bank": bank, "ts": r.u8(h), "h": r.u8(h + 1), "w": r.u8(h + 2), "blk": off(bank, r.u16(h + 3)),
             "texts": off(bank, r.u16(h + 5)), "script": off(bank, r.u16(h + 7)), "conns": [], "warps": [], "bgs": [], "objects": []}
        flags, o = r.u8(h + 9), h + 10
        if m["ts"] >= n_ts or not 0 < m["w"] <= 128 or not 0 < m["h"] <= 128 or flags & 0xF0:
            continue
        for bit, d in DIRS:
            if flags & bit:
                y, x = ((r.u8(o + k) ^ 0x80) - 0x80 for k in (7, 8))  # connection: map, dw, dw, len, width, y, x, dw
                m["conns"].append((d, r.u8(o), -(x if d in ("north", "south") else y) // 2))
                o += 11
        ev = off(bank, r.u16(o))
        m["border"] = r.u8(ev)
        o = ev + 1
        if r.u8(o) > lim["MAX_WARP_EVENTS"] or r.u8(o + 1 + 4 * r.u8(o)) > lim["MAX_BG_EVENTS"]:
            continue
        for _ in range(r.u8(o)):
            m["warps"].append((r.u8(o + 2), r.u8(o + 1), r.u8(o + 4), r.u8(o + 3) + 1))  # x, y, map, warp number
            o += 4
        o += 1
        for _ in range(r.u8(o)):
            m["bgs"].append((r.u8(o + 2), r.u8(o + 1), r.u8(o + 3)))
            o += 3
        o += 1
        if r.u8(o) > lim["MAX_OBJECT_EVENTS"]:
            continue
        for _ in range(r.u8(o)):
            t = r.u8(o + 6)
            obj = {"sprite": r.u8(o + 1), "x": r.u8(o + 3) - 4, "y": r.u8(o + 2) - 4, "text": t & 0x3F}
            if t & 0x40:  # TRAINER: a trainer class + 200 and its party number, or a species and its level
                obj["opp"], obj["n"] = r.u8(o + 7), r.u8(o + 8)
                o += 8
            elif t & 0x80:  # ITEM (item 0: a person after all, as pret writes it)
                if r.u8(o + 7):
                    obj["item"] = r.u8(o + 7)
                o += 7
            else:
                o += 6
            m["objects"].append(obj)
        n_text = max([len(m["objects"])] + [b[2] for b in m["bgs"]])
        m["text_ptrs"] = [r.u16(m["texts"] + 2 * j) for j in range(n_text)]
        maps[i] = m
    return maps


def reachable(r, maps, first_indoor):
    """The maps a new game reaches from NewGameWarp's map by warps and connections. A warp to LAST_MAP leads to the
    last outdoor map (wLastMap), which a new game sets in PrepareForSpecialWarp (Pallet Town)."""
    start = r.u8(r.at["NewGameWarp"])
    first = (start, r.imm("PrepareForSpecialWarp", "PrepareForSpecialWarp.setNewGameMatWarp"))
    seen, todo = {first}, [first]
    while todo:
        c, last = todo.pop()
        m = maps[c]
        for t in [w[2] for w in m["warps"]] + [x[1] for x in m["conns"]]:
            t = last if t == 0xFF else t
            nxt = (t, t if t < first_indoor else last)
            if t in maps and nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return start, {c for c, _ in seen}


def town_map_names(r, maps, first_indoor):
    """{map id: (name offset, name)}: the town map's name for each map (LoadTownMapEntry's lookup)."""
    out = {}
    for i in maps:
        if i < first_indoor:
            p = r.at["ExternalMapEntries"] + 3 * i
        else:
            p = r.at["InternalMapEntries"]
            while r.u8(p) != 0xFF and i >= r.u8(p):
                p += 4
            if r.u8(p) == 0xFF:
                continue
            p += 1
        o = off(r.at["ExternalMapEntries"] // 0x4000, r.u16(p + 1))
        out[i] = (o, Y.proper(r.string(o)))
    return out


# ---------- the guide ----------

def build(r, atlas=True, sprites=True):
    """Every constant import_guide reads, as a dict (plus what the checks read: maps, reach)."""
    r.locate()
    v = Rom(os.path.join(PRET, "pokeyellow.gbc"))
    v.locate(show=False)
    a, d = r.at, r.d
    mon_c = Y.consts("constants/pokemon_constants.asm")
    by_index = {i: k for k, i in mon_c.items() if i > 0}
    item_c = Y.consts("constants/item_constants.asm", True)
    item_k = {}
    for k, i in Y.consts("constants/item_constants.asm").items():  # the first name of each id (SAFARI_BAIT is BOULDERBADGE's alias)
        item_k.setdefault(i, k)
    map_c = Y.consts("constants/map_constants.asm", True)
    map_k = {}
    for k, i in Y.consts("constants/map_constants.asm").items():
        map_k.setdefault(i, k)
    first_indoor, num_city = map_c["FIRST_INDOOR_MAP"], map_c["NUM_CITY_MAPS"]
    pal_c = Y.consts("constants/palette_constants.asm")

    # species: dex number by internal index (PokedexOrder); names by internal index
    order = d[a["PokedexOrder"]:a["PokedexOrder"] + max(by_index)]
    index_of = {no: i + 1 for i, no in enumerate(order) if no}
    count = len(index_of)
    assert sorted(index_of) == list(range(1, count + 1)), "the Pokédex numbers have gaps"
    name_of = {i: Y.proper(r.string(a["MonsterNames"] + 10 * (i - 1), limit=10)) for i in by_index}
    key_of = {i: by_index[i].lower() for i in by_index}
    display = lambda i: name_of[i]
    species = set(index_of.values())

    # types; moves are physical or special by type: GetDamageVarsForPlayerAttack's `cp SPECIAL`
    tp = a["TypeNames"]
    type_name = lambda t: r.string(off(tp // 0x4000, r.u16(tp + 2 * t))).lower()
    dv = a["GetDamageVarsForPlayerAttack"]
    k = d.index(b"\x7e\xfe", dv, dv + 24) + 1  # ld a, [hl] (the move's type); cp SPECIAL
    special_from = d[k + 1]

    n_moves = Y.consts("constants/move_constants.asm", True)["NUM_ATTACKS"]
    move_names = [Y.proper(s) for s in r.strings(a["MoveNames"], n_moves + 1)]
    assert move_names[n_moves] == "", f"more than {n_moves} moves: {move_names[n_moves]!r}"
    move_names = move_names[:n_moves]
    tms = list(d[a["TechnicalMachines"]:a["TechnicalMachines"] + 55])  # 50 TMs, then 5 HMs
    tm_label = {mv: f"TM{i:02d}" for i, mv in enumerate(tms[:50], 1)} | {mv: f"HM{i:02d}" for i, mv in enumerate(tms[50:], 1)}
    # item descriptions: vanilla Yellow has none; a hack that took Yellow Legacy's (engine/menus/item_descriptions.asm)
    # has DisplayItemDescription: ld hl, ItemDescriptionPointers; ld bc, 5 (text_far + text_end per entry); call AddNTimes
    # with its entries in item order, then HMs, then TMs
    m = re.search(rb"\x3d\xfe\xc3\x38\x02\xd6.\x21(..)\x01\x05\x00\xcd", d, re.S)
    desc = lambda i: ""
    if m:
        a["ItemDescriptionPointers"] = off(m.start() // 0x4000, r.u16(m.start(1)))
        print(f"  ItemDescriptionPointers {m.start() // 0x4000:02x}:{r.u16(m.start(1)):04x} (from DisplayItemDescription at {m.start():x})")

        def desc(i):
            e = a["ItemDescriptionPointers"] + 5 * i
            assert d[e] == 0x17 and d[e + 4] == 0x50, f"item description {i}: not a text_far"
            t = Y.text(r.string(off(d[e + 3], r.u16(e + 1)), stop=(0x50, 0x57, 0x58)).split("\n"))
            return "" if t in ("?????", "") else t
    item_desc = lambda i: desc(i - 1) if i <= 0x53 else desc(0x53 + i - 0xC4) if i < 0xC9 else desc(0x53 + 5 + i - 0xC9)
    tm_item = {mv: 0xC9 + j if j < 50 else 0xC4 + j - 50 for j, mv in reversed(list(enumerate(tms)))}  # TM01 is item $C9, HM01 $C4
    MV = {}
    for i in range(n_moves):
        _, _, power, mtype, acc, pp = d[a["Moves"] + 6 * i:a["Moves"] + 6 * i + 6]
        pct = next(p for p in range(101) if p * 255 // 100 >= acc)  # `db N percent` is N * 255 / 100
        MV[f"m{i}"] = {"n": move_names[i], "t": type_name(mtype), "k": "o" if power == 0 else "s" if mtype >= special_from else "p",
                       "p": "—" if power <= 1 else str(power), "a": str(pct), "pp": pp, "x": "",
                       "d": item_desc(tm_item[i + 1]) if i + 1 in tm_item else ""}  # a move is described on its TM / HM only

    # items: names to NUM_ITEMS (the floor names an elevator shows come next), prices, key items, TMs / HMs
    num_items = item_c["NUM_ITEMS"]
    item_names = [Y.proper(s) for s in r.strings(a["ItemNames"], num_items + 1)]
    assert item_names[num_items] == "B2F", f"more than {num_items} items: {item_names[num_items]!r}"
    price = lambda i: r.bcd(a["ItemPrices"] + 3 * (i - 1), 3)
    key_item = lambda i: d[a["KeyItemFlags"] + (i - 1) // 8] >> ((i - 1) % 8) & 1
    tm_price = lambda n: (d[a["TechnicalMachinePrices"] + (n - 1) // 2] >> (0 if n % 2 == 0 else 4) & 15) * 1000
    item_name = lambda i: item_names[i - 1] if i <= num_items else (f"TM{i - 0xC8:02d}" if i > 0xC8 else f"HM{i - 0xC3:02d}")

    # ---------- Pokédex ----------
    growth = [Y.proper(c[7:].replace("_", " ")) for c, _ in sorted(Y.consts("constants/pokemon_data_constants.asm").items(), key=lambda x: x[1]) if c.startswith("GROWTH_")]
    cgb = [[bytes((c << 3 | c >> 2) for c in (x & 31, x >> 5 & 31, x >> 10 & 31)) for x in (r.u16(a["CGBBasePalettes"] + 8 * p + 2 * j) for j in range(4))]
           for p in range(max(pal_c.values()) + 1)]
    pics = [(cp, bank, kind) for cp, bank, kind in re.findall(rb"\xfe(.)\x3e(.)([\x28\x38])", d[a["UncompressMonSprite"]:a["UncompressMonSprite"] + 64], re.S)]
    last_bank = re.search(rb"\x3e(.)\xc3", d[a["UncompressMonSprite"]:a["UncompressMonSprite"] + 64], re.S).group(1)[0]

    def pic_bank(i):
        for cp, bank, kind in pics:
            if (kind == b"\x28" and i == cp[0]) or (kind == b"\x38" and i < cp[0]):
                return bank[0]
        return last_bank
    evo_bank = a["EvosMovesPointerTable"] // 0x4000
    dex_bank = a["PokedexEntryPointers"] // 0x4000
    DX, EDGES, SPR, IM = [], [], {}, []
    for no in range(1, count + 1):
        i = index_of[no]
        b = a["BaseStats"] + 28 * (no - 1)
        st = d[b:b + 28]
        assert st[0] == no, (no, st[0])
        hp, atk, df, spd, spc = st[1:6]
        e = off(dex_bank, r.u16(a["PokedexEntryPointers"] + 2 * (i - 1)))
        cat = r.string(e)
        e = d.index(0x50, e) + 1
        ft, inch, wt = d[e], d[e + 1], r.u16(e + 2)
        assert d[e + 4] == 0x17, f"{name_of[i]}: dex entry text is not a text_far"
        tx = r.string(off(d[e + 7], r.u16(e + 5)), stop=(0x50, 0x5F))
        ev = off(evo_bank, r.u16(a["EvosMovesPointerTable"] + 2 * (i - 1)))
        evos = []
        while d[ev]:
            kind = d[ev]
            n = {1: 3, 2: 4, 3: 3}[kind]
            evos.append(d[ev:ev + n])
            ev += n
        ev += 1
        lv = [[1, f"m{m - 1}"] for m in st[15:19] if m]
        while d[ev]:
            lv.append([d[ev], f"m{d[ev + 1] - 1}"])
            ev += 2
        tmhm = [tms[j] for j in range(55) if st[20 + j // 8] >> (j % 8) & 1]
        ent = {"k": key_of[i], "n": name_of[i], "no": no, "rn": 0, "mg": 0, "tg": "",
               "s": [hp, atk, df, spc, spc, spd], "ev": [0] * 6, "t": list(dict.fromkeys([type_name(st[6]), type_name(st[7])])),
               "ca": st[8], "ex": st[9], "gr": growth[st[19]], "cat": Y.proper(cat),
               "h": round((ft * 12 + inch) * 0.254), "w": round(wt * 0.45359237),  # feet/inches, 0.1 lb -> dm, hg
               "tx": Y.text(tx.split("\n"), "."), "lv": lv,
               "tm": [[tm_label[m], f"m{m - 1}"] for m in sorted(tmhm, key=lambda m: (tm_label[m][:2] == "HM", tm_label[m]))]}
        DX.append(ent)
        for x in evos:
            how = f"Lv. {x[1]}" if x[0] == 1 else f"Use {item_name(x[1])}" if x[0] == 2 else "Trade"
            EDGES.append({"a": ent["k"], "b": key_of[x[-1]], "t": how, "mg": 0})
        if sprites:  # front and back in the Pokémon's GBC palette (MonsterPalettes by dex number)
            pal = cgb[d[a["MonsterPalettes"] + no]]
            SPR[ent["k"]] = [len(IM), len(IM) + 1, None]
            IM += [picture(r, pic_bank(i), r.u16(b + 11), pal), picture(r, pic_bank(i), r.u16(b + 13), pal)]

    # ---------- maps: what a new game reaches ----------
    maps = read_maps(r)
    start, reach = reachable(r, maps, first_indoor)
    print(f"  {len(maps)} maps, {len(reach)} reachable from {map_k.get(start, start)}")
    vmaps = read_maps(v)
    place = town_map_names(r, maps, first_indoor)
    vplace = town_map_names(v, vmaps, first_indoor)
    area_of = {c: place[c][1] for c in place}
    place_rank = {n: k for k, (_, n) in enumerate(sorted(set(place.values())))}  # areas in the order the ROM keeps their names
    city_names = {place[c][1] for c in place if c < num_city}
    out_names = {place[c][1] for c in place if c < first_indoor}

    def words(s):
        return re.sub(r"[^a-z0-9]", "", s.lower().replace("poké", "poke"))
    rooms, labels = {}, {}
    for c in sorted(reach):
        if c < first_indoor or c not in place:
            continue
        vm, m = vmaps.get(c), maps[c]
        if vm and (vm["w"], vm["h"], vm["ts"]) == (m["w"], m["h"], m["ts"]) and vplace.get(c, (0, ""))[1] == place[c][1] and c in map_k:
            w, lm = map_k[c].split("_"), words(place[c][1])  # pret's name less the area's: "MT_MOON_B1F" in Mt. Moon is "B1F"
            for k in range(len(w), 0, -1):
                if words("".join(w[:k])) == lm:
                    w = w[k:]
                    break
            labels[c] = " ".join(x if re.fullmatch(r"B?\d+F", x) else Y.proper(x) for x in w)
        else:
            labels[c] = "Inside"
        rooms.setdefault((place[c][1], labels[c]), []).append(c)
    for (_, lbl), cs in rooms.items():
        if len(cs) > 1 and lbl == "Inside":
            for k, c in enumerate(cs, 1):
                labels[c] = f"Inside {k}"
    sub_of = lambda c: labels.get(c, "")

    # ---------- wild encounters ----------
    cuts = [d[a["WildMonEncounterSlotChances"] + 2 * j] for j in range(10)]
    slots = [(y - x) * 100 / 256 for x, y in zip([-1] + cuts, cuts)]
    assert len(slots) == 10 and sum(slots) == 100, slots

    def table(entries):
        """[(species index, rate, level)] -> ROMDocs entries, one per species (rates summed, levels spanned)."""
        out = {}
        for sp, rate, lo in entries:
            n = display(sp)
            if n in out:
                out[n][1] += rate
                out[n][2] = (min(out[n][2][0], lo), max(out[n][2][1], lo))
            else:
                out[n] = [n, rate, (lo, lo)]
        return [[n, round(x, 1) if round(x, 1) != int(x) else int(x), f"L{p}" if p == q else f"L{p}-{q}"] for n, x, (p, q) in out.values()]
    rows = {}

    def add(c, row):
        rows.setdefault(c, []).append(row)
    surf_maps = set()
    wb = a["WildDataPointers"] // 0x4000
    for c in sorted(reach):
        p = off(wb, r.u16(a["WildDataPointers"] + 2 * c))
        for part in ("grass", "water"):
            rate, p = d[p], p + 1
            if rate:
                t = table([(d[p + 2 * j + 1], slots[j], d[p + 2 * j]) for j in range(10)])
                add(c, {"sub": "", "m": "Walk" if part == "grass" else "Surf", "hm": "None" if part == "grass" else "Surf", "d": t, "n": "same"})
                if part == "water":
                    surf_maps.add(c)
                p += 20
    # fishing (engine/items/item_effects.asm): the Old Rod's one Pokémon; the Good Rod bites half the time and picks
    # one of GoodRodMons evenly; the Super Rod picks from the map's four slots by GenerateRandomFishingEncounter's cuts
    o = d.index(0x01, a["ItemUseOldRod"], a["ItemUseOldRod"] + 12)  # lb bc, level, species
    old = [(d[o + 1], 100, d[o + 2])]
    good = [(d[a["GoodRodMons"] + 2 * j + 1], 50, d[a["GoodRodMons"] + 2 * j]) for j in range(2)]
    gf = a["GenerateRandomFishingEncounter"]
    cuts = [d[gf + m.start() + 1] for m in re.finditer(rb"\xfe", d[gf:gf + 24])][:3]  # cp 40 percent, 70, 90
    super_slots = [(y - x) * 100 / 256 for x, y in zip([0] + cuts, cuts + [256])]
    super_rod, p = {}, a["SuperRodFishingSlots"]
    while d[p] != 0xFF:
        super_rod[d[p]] = [(d[p + 1 + 2 * j], super_slots[j], d[p + 2 + 2 * j]) for j in range(4)]
        p += 9
    for c in sorted(set(super_rod) | surf_maps):
        if c in reach:
            fish = [["OLD ROD", table(old)], ["GOOD ROD", table(good)]] + ([["SUPER ROD", table(super_rod[c])]] if c in super_rod else [])
            add(c, {"sub": "", "m": "Fish", "hm": "Old / Good / Super Rod", "d": {"fish": fish}, "n": "same"})

    # ---------- scripts: gifts, one-time battles, marts (texts and scripts of the reachable maps) ----------
    _, sym, _, _ = pret()
    lo16 = lambda x: bytes((x & 255, x >> 8 & 255))
    starts = {}  # bank -> sorted starts of every map's texts and script: a text's code runs to the next one
    for m in maps.values():
        for t in m["text_ptrs"] + [m["script"] % 0x4000 + 0x4000]:
            o = off(m["bank"], t)
            starts.setdefault(o // 0x4000, set()).add(o)
    starts = {b: sorted(x) for b, x in starts.items()}

    def region(o, cap=400):
        s = starts.get(o // 0x4000, [])
        k = bisect.bisect_right(s, o)
        return d[o:min(s[k] if k < len(s) else o + cap, o + cap, (o // 0x4000 + 1) * 0x4000)]

    bs = re.escape(lo16(a["Bankswitch"]))
    far = re.compile(rb"\x06(.)\x21(..)[\xcd\xc3]" + bs + rb"|\x21(..)\x06(.)[\xcd\xc3]" + bs, re.S)  # farcall / callfar

    def calls(o, cap=400):
        """Where the code at o farcalls (Yellow moved most map texts' code to other banks that way)."""
        return [off((m.group(1) or m.group(4))[0], r.u16(o + m.start(2 if m.group(2) else 3))) for m in far.finditer(region(o, cap))]
    entries = [off(m["bank"], t) + 1 for c in reach for m in [maps[c]] for t in m["text_ptrs"] if d[off(m["bank"], t)] == 0x08]
    entries += [maps[c]["script"] for c in reach]
    for _ in range(2):  # a farcalled routine runs to the next one (each is a start)
        entries = [t for o in entries for t in calls(o, 1500)]
        for t in entries:
            starts.setdefault(t // 0x4000, []).append(t)
        starts = {b: sorted(set(x)) for b, x in starts.items()}

    def facts(o, cap=400, depth=0):
        """(items given, Pokémon given or battled) by the code at o and the routines it farcalls, found by the code the
        game uses for them."""
        code = region(o, cap)
        items, mons = [], []
        if depth < 2:
            for t in calls(o, cap):
                x, y = facts(t, 400, depth + 1)
                items += x
                mons += y
        for m in re.finditer(rb"\x01(.)(.)\xcd" + re.escape(lo16(a["GiveItem"])), code, re.S):  # lb bc, item, quantity
            items.append((m.group(2)[0], m.group(1)[0], ""))
        for m in re.finditer(rb"\x01(.)(.)\xcd" + re.escape(lo16(a["GivePokemon"])), code, re.S):  # lb bc, species, level
            if m.group(2)[0] in species:
                mons.append((m.group(2)[0], m.group(1)[0], "Gift"))
        for m in re.finditer(rb"\x3e(.)\xe0" + bytes((sym["hOaksAideRewardItem"] & 255,)), code, re.S):  # engine/events/oaks_aide.asm
            need = re.search(rb"\x3e(.)\xe0" + bytes((sym["hOaksAideRequirement"] & 255,)), code, re.S)
            items.append((m.group(1)[0], 1, f"Oak's aide, for {need.group(1)[0] if need else '?'} Pokémon owned"))
        for m in re.finditer(rb"\x3e(.)\xea" + re.escape(lo16(sym["wCurOpponent"])), code, re.S):
            near = code[max(0, m.start() - 16):m.end() + 16]
            lv = re.search(rb"\x3e(.)\xea" + re.escape(lo16(sym["wCurEnemyLevel"])), near, re.S)
            if m.group(1)[0] in species and lv and lo16(sym["wBattleType"]) not in near and \
                    not (c_now[0] == map_c["POKEMON_TOWER_6F"] and m.group(1)[0] == mon_c["MAROWAK"]):  # not a trainer, not
                # the catching demo, not Pokémon Tower's ghost Marowak (RESTLESS_SOUL: not a catch)
                mons.append((m.group(1)[0], lv.group(1)[0], "One-time battle"))
        return items, mons

    gifts, statics, marts, c_now = [], [], [], [None]  # (map, text number or None, ...); the map being read
    for c in sorted(reach):
        m, c_now[0] = maps[c], c
        for j, t in enumerate(m["text_ptrs"], 1):
            o = off(m["bank"], t)
            if d[o] == 0xFE:  # TX_SCRIPT_MART: count, items, $FF
                marts.append((c, j, list(dict.fromkeys(d[o + 2:o + 2 + d[o + 1]]))))
            elif d[o] == 0x08:  # TX_ASM: code follows
                items, mons = facts(o + 1)
                gifts += [(c, j, *x) for x in items]
                statics += [(c, j, *x) for x in mons]
        items, mons = facts(m["script"], 1500)  # the map's own scripts
        gifts += [(c, None, *x) for x in items]
        statics += [(c, None, *x) for x in mons]
        for o in m["objects"]:
            if "opp" in o and o["opp"] < 200:
                statics.append((c, None, o["opp"], o["n"], "One-time battle"))
    gifts = list(dict.fromkeys(gifts))
    statics = list(dict.fromkeys(statics))

    # Celadon's prize corner: three menus of (entries, costs); Pokémon levels from PrizeMonLevelDictionary
    # Celadon's prize corner: three menus of (entries, costs), the first two Pokémon (GetPrizeMenuId); their levels
    # from PrizeMonLevelDictionary's (species, level) pairs, searched from its start like GetPrizeMonLevel
    pz, pd, prize_items = a["PrizeDifferentMenuPtrs"], a["PrizeMonLevelDictionary"], []
    prize_room = map_c["GAME_CORNER_PRIZE_ROOM"]
    for j in range(3):
        ent, cost = off(pz // 0x4000, r.u16(pz + 4 * j)), off(pz // 0x4000, r.u16(pz + 4 * j + 2))
        for x, w in enumerate(d[ent:d.index(0x50, ent)]):
            n = r.bcd(cost + 2 * x, 2)
            if j < 2:
                lvl = d[pd + next(k for k in range(0, 64, 2) if d[pd + k] == w) + 1]
                statics.append((prize_room, None, w, lvl, f"Prize Corner · {n:,} coins"))
            else:
                prize_items.append((w, f"{n:,} coins"))

    for c, j, sp, lvl, note in statics:
        if c not in reach:
            continue
        st = next((x for x in rows.get(c, []) if x["m"] == "Static"), None)
        if not st:
            add(c, {"sub": "", "m": "Static", "hm": "None", "d": [], "n": "same"})
            st = rows[c][-1]
        if [display(sp), f"L{lvl}", note] not in st["d"]:
            st["d"].append([display(sp), f"L{lvl}", note])

    # areas: one per town-map name, in the order the ROM keeps the names; a room other than the area's own is its "sub"
    areas = {}
    for c in sorted(rows, key=lambda c: (place_rank[place[c][1]], c)):
        n = place[c][1]
        area = areas.setdefault(n, {"name": n, "kind": "city" if n in city_names else "land" if n in out_names else "cave", "rows": []})
        for x in rows[c]:
            x["sub"] = " ".join(y for y in (sub_of(c), x["sub"]) if y)
            area["rows"].append(x)
    DATA = list(areas.values())
    for ar in DATA:
        if ar["kind"] != "city" and all(x["m"] in ("Surf", "Fish") for x in ar["rows"]):
            ar["kind"] = "water"
    area_index = {ar["name"]: i for i, ar in enumerate(DATA)}

    # ---------- items ----------
    ITEMS, ikey = [], {}

    def add_item(i, k, n, cat, pr=0, mv=None):
        it = {"k": k, "n": n, "c": cat, "d": item_desc(i), "loc": []}
        if pr:
            it["pr"] = pr
        if mv:
            it["mv"] = mv
        ITEMS.append(it)
        ikey[i] = it
    for i in range(1, num_items + 1):
        c = item_k.get(i, "")
        if item_names[i - 1] != "?????" and not c.endswith("BADGE") and not re.fullmatch(r"ITEM_\w\w", c) and c:  # unused slots
            add_item(i, c.lower().replace("_", "-"), item_names[i - 1], 1 if key_item(i) else 0, price(i))
    for n, mv in enumerate(tms[:50], 1):
        add_item(0xC8 + n, f"tm{n:02d}", f"TM{n:02d} {move_names[mv - 1]}", 2, tm_price(n), f"m{mv - 1}")
    for n, mv in enumerate(tms[50:], 1):
        add_item(0xC3 + n, f"hm{n:02d}", f"HM{n:02d} {move_names[mv - 1]}", 2, 0, f"m{mv - 1}")
    unknown = set()

    def found(item, c, how, note=""):
        it = ikey.get(item)
        if it is None or c not in reach:
            unknown.add(item)
            return False
        pl = [area_of[c], area_index.get(area_of[c], -1), how, note]
        if how != "s" or pl not in it["loc"]:
            it["loc"].append(pl)
        return True
    hidden, p = {}, a["HiddenEventMaps"]
    while d[p] != 0xFF:
        c, q = d[p], off(p // 0x4000, r.u16(p + 1))
        while d[q] != 0xFF:
            if off(d[q + 3], r.u16(q + 4)) == a["HiddenItems"] and c in reach:
                hidden.setdefault(c, []).append((d[q + 1], d[q], d[q + 2]))
            q += 6
        p += 3
    for c in sorted(reach):
        for o in maps[c]["objects"]:
            if "item" in o:
                found(o["item"], c, "g")
        for x, y, item in hidden.get(c, []):
            found(item, c, "h")
    for c, j, item, qty, note in gifts:
        found(item, c, "n", note or (f"×{qty}" if qty > 1 else ""))
    for c, j, items in marts:
        for item in items:
            found(item, c, "s", f"¥{ikey[item].get('pr', 0):,}" if item in ikey else "")
    for item, note in prize_items:
        found(item, prize_room, "s", note)
    if unknown:
        print("  items placed but not in the item tables (or on maps out of reach):", sorted(unknown))

    out = {"DX": DX, "DATA": DATA, "MV": MV, "EDGES": EDGES, "SPR": SPR, "IM": IM, "PL": [],
           "NAMEKEY": {e["n"]: e["k"] for e in DX}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in DX},
           "ITEMS": ITEMS, "ITCATS": ITCATS, "ITIMG": [], "DAYPARTS": [], "REGION": "", "KINDL": KINDL, "METHODS": METHODS,
           "maps": maps, "reach": reach, "start": start, "rows": rows, "special_from": special_from, "labels": labels,
           "gifts": gifts, "statics": statics, "marts": marts, "hidden": hidden}
    if atlas:
        out["ATLASDATA"], out["ATLASIMGS"] = build_atlas(r, maps, reach, rows, area_of, sub_of, hidden, gifts, statics, ikey,
                                                         display, cgb, pal_c, map_c, first_indoor, num_city)
        out["ATLASDATA"]["flagsAt"] = hidden_flags(r, out["ATLASDATA"])
    return out


def hidden_flags(r, ad):
    """The item finder's flags: a hidden item is picked up once bit i of wObtainedHiddenItemsFlags is set, i its place in
    HiddenItemCoords (map, y, x). pret's HiddenItems loads both in a row: ld hl, HiddenItemCoords / call
    FindHiddenItemOrCoinsIndex / ld [wHiddenItemOrCoinsIndex], a / ld hl, wObtainedHiddenItemsFlags / ld a,
    [wHiddenItemOrCoinsIndex] (Yellow: 0x75F74; Yellow Rediscovered: its flags at D703, 0x14 past Yellow's, as its map
    is). Puts each hidden-item pin's flag on it; gives the flags' address, None if the routine isn't found."""
    d = r.d
    m = re.search(rb"\x21(..)\xcd..\xea(..)\x21(..)\xfa\2", d, re.S)
    if not m:
        return None
    coords = m.start() // 0x4000 * 0x4000 + int.from_bytes(m.group(1), "little") - 0x4000
    index, i = {}, 0
    while d[coords + 3 * i] != 0xFF:
        index.setdefault((d[coords + 3 * i], d[coords + 3 * i + 2], d[coords + 3 * i + 1]), i)  # (map, x, y)
        i += 1
    for mp in ad["maps"]:
        for pin in mp["pins"]:
            if pin[0] == "item" and pin[5] == "h":
                f = index.get((int(mp["rom"][0]), (pin[1] - STEP // 2) // STEP, (pin[2] - STEP // 2) // STEP))
                if f is not None:
                    pin.append(f)
    return int.from_bytes(m.group(3), "little")


# ---------- the Atlas ----------

def build_atlas(r, maps, reach, rows, area_of, sub_of, hidden, gifts, statics, ikey, display, cgb, pal_c, map_c, first_indoor, num_city):
    """(ATLASDATA, ATLASIMGS) as import_yl.atlas makes them, from the ROM: every reachable map drawn from its blocks
    and tileset in the GBC palette SetPal_Overworld picks, towns and routes placed on one Kanto overview by their
    connections, and pins (warps, items, hidden items, trainers with parties, gifts and one-time battles)."""
    a, d = r.at, r.d
    v, sym, _, _ = pret()
    n = sym["SetPal_Overworld.trade_center_colosseum"] + 5 - sym["SetPal_Overworld"]
    if not re.fullmatch(signature(v, sym["SetPal_Overworld"], n), d[a["SetPal_Overworld"]:a["SetPal_Overworld"] + n], re.S):
        print("  warning: SetPal_Overworld differs from Yellow's: maps are drawn in Yellow's palette choice")
    ts_c = Y.consts("constants/tileset_constants.asm")
    keep = sorted(reach)
    ids = {c: i for i, c in enumerate(keep)}
    names = {c: Y.proper(k.replace("_", " ")) for k, c in Y.consts("constants/map_constants.asm").items()}
    into = {}
    for c in keep:
        for _, _, dest, _ in maps[c]["warps"]:
            into.setdefault(dest, []).append(c)

    @functools.lru_cache(maxsize=None)
    def outside(c, seen=()):
        """wLastMap: the outdoor map whose warps lead in (through other indoor maps if need be)."""
        if c < first_indoor:
            return c
        for o in into.get(c, []):
            if o not in seen:
                x = outside(o, seen + (c,))
                if x is not None:
                    return x
        return None

    def palette(c):
        """SetPal_Overworld: the map's GBC base palette."""
        ts = maps[c]["ts"]
        if ts == ts_c["CEMETERY"] or c in (map_c["TRADE_CENTER"], map_c["COLOSSEUM"]):
            return cgb[pal_c["PAL_GRAYMON"]]
        if ts == ts_c["CAVERN"] or map_c["CERULEAN_CAVE_2F"] <= c <= map_c["CERULEAN_CAVE_1F"] or c == map_c["BRUNOS_ROOM"]:
            return cgb[pal_c["PAL_CAVE"]]
        if c == map_c["LORELEIS_ROOM"]:
            return cgb[pal_c["PAL_PALLET"]]  # xor a, then the town path's inc a: palette 1
        o = (outside(c) if c >= first_indoor else c)
        o = c if o is None else o
        return cgb[o + 1] if o < num_city else cgb[pal_c["PAL_ROUTE"]]  # a town's palette is its map id + 1

    @functools.lru_cache(maxsize=None)
    def tileset(ts):
        h = a["Tilesets"] + 12 * ts
        bank = d[h]
        gfx = off(bank, r.u16(h + 3))
        tiles = []
        for t in range(0x60):  # the tileset half of VRAM
            o = gfx + 16 * t
            tiles.append([[(d[o + 2 * y] >> (7 - x) & 1) | (d[o + 2 * y + 1] >> (7 - x) & 1) << 1 for x in range(8)] for y in range(8)])
        return tiles, off(bank, r.u16(h + 1))

    def render(c):
        m = maps[c]
        w, h = m["w"], m["h"]
        gfx, bst = tileset(m["ts"])
        pal = palette(c)
        blocks = d[m["blk"]:m["blk"] + w * h]
        cache = {}

        def block(b):
            if b not in cache:
                ts = [gfx[t] if t < len(gfx) else [[0] * 8] * 8 for t in d[bst + 16 * b:bst + 16 * b + 16]]
                cache[b] = [b"".join(pal[ci] for tx in range(4) for ci in ts[ty * 4 + tx][y]) for ty in range(4) for y in range(8)]
            return cache[b]
        out = []
        for by in range(h):
            row = [block(blocks[by * w + bx]) for bx in range(w)]
            out += [b"".join(x[y] for x in row) for y in range(BLOCK)]
        return w * BLOCK, h * BLOCK, b"".join(out)

    def title(c):
        return area_of[c] + (" · " + sub_of(c) if sub_of(c) else "")

    # trainers: parties by class and number; portraits in PAL_MEWMON (DeterminePaletteID of species 0)
    class_names = [Y.proper(s) for s in r.strings(a["TrainerNames"], 47)]
    tpb = r.bank_set("_LoadTrainerPic", sym["YoungsterPic"] // 0x4000)
    trainers, portraits, portrait_of, trainer_of = [], [], {}, {}

    def trainer(cls, num):
        if (cls, num) not in trainer_of:
            p = off(a["TrainerDataPointers"] // 0x4000, r.u16(a["TrainerDataPointers"] + 2 * (cls - 1)))
            for _ in range(num - 1):
                p = d.index(0, p + 1) + 1  # a party ends at its 0 (a level byte is never 0)
            if d[p] == 0xFF:
                mons, p = [], p + 1
                while d[p]:
                    mons.append([display(d[p + 1]), str(d[p])])
                    p += 2
            else:
                mons, lvl, p = [], d[p], p + 1
                while d[p]:
                    mons.append([display(d[p]), str(lvl)])
                    p += 1
            if cls not in portrait_of:
                pic = r.u16(a["TrainerPicAndMoneyPointers"] + 5 * (cls - 1))
                portraits.append(picture(r, tpb, pic, cgb[pal_c["PAL_MEWMON"]]))
                portrait_of[cls] = len(portraits) - 1
            trainers.append({"mons": mons, "pic": portrait_of[cls]})
            trainer_of[(cls, num)] = len(trainers) - 1
        name = class_names[cls - 1]
        return ("Rival" if re.fullmatch(r"Rival\d", name) else name), trainer_of[(cls, num)]

    at = lambda x, y: (int(x) * STEP + STEP // 2, int(y) * STEP + STEP // 2)

    def spot(c, j):
        """(x, y) of the person whose text is number j on map c, or None (a sign, or a map script)."""
        o = maps[c]["objects"]
        return (o[j - 1]["x"], o[j - 1]["y"]) if j and j <= len(o) else None

    pin_count, out_maps = {}, []
    for c in keep:
        mp, pins = maps[c], []

        def item_pin(x, y, item, how, note=""):
            if item in ikey:
                pins.append(["item", *at(x, y), ikey[item]["k"], [], how, note])
        for x, y, dest, num in mp["warps"]:
            if dest == 0xFF:  # LAST_MAP: back outside
                dest = next((o for o in into.get(c, []) if o in ids), None)
            if dest not in ids:
                continue
            px, py = at(x, y)
            if any(p[0] == "warp" and p[4][0] == ids[dest] and abs(p[1] - px) + abs(p[2] - py) <= 2 * STEP for p in pins):
                continue  # a two-tile doorway is one entrance
            tw = maps[dest]["warps"][num - 1] if 0 < num <= len(maps[dest]["warps"]) else None
            pins.append(["warp", px, py, title(dest), [ids[dest]] + (list(at(tw[0], tw[1])) if tw else []), "Entrance"])
        for o in mp["objects"]:
            if "item" in o:
                item_pin(o["x"], o["y"], o["item"], "g")
            elif "opp" in o and o["opp"] >= 200:
                name, tr = trainer(o["opp"] - 200, o["n"])
                pins.append(["trainer", *at(o["x"], o["y"]), name, [], "Trainer battle", tr])
            elif "opp" in o:
                pins.append(["pokemon", *at(o["x"], o["y"]), display(o["opp"]), [], f"One-time battle · Lv. {o['n']}"])
        for x, y, item in hidden.get(c, []):
            item_pin(x, y, item, "h")
        for g in gifts:
            if g[0] == c and spot(c, g[1]):
                item_pin(*spot(c, g[1]), g[2], "n", g[4] or (f"×{g[3]}" if g[3] > 1 else ""))
        for s in statics:
            if s[0] == c and spot(c, s[1]):
                pins.append(["pokemon", *at(*spot(c, s[1])), display(s[2]), [], f"{s[4]} · Lv. {s[3]}"])
        for p in pins:
            pin_count[p[0]] = pin_count.get(p[0], 0) + 1
        m = {"id": ids[c], "key": names.get(c, str(c)), "rom": [c], "name": area_of[c], "w": mp["w"] * BLOCK, "h": mp["h"] * BLOCK,
             "crop": [0, 0], "part": 0, "links": [[Y.DIRS[dr], title(t), [ids[t]]] for dr, t, _ in mp["conns"] if t in ids],
             "wl": 1 if c in rows else 0, "pins": pins, "im": ids[c], "_c": c}
        if sub_of(c):
            m["roomLabel"] = sub_of(c)
        out_maps.append(m)
    for m in out_maps:
        if m["wl"] and sum(1 for x in out_maps if x["name"] == m["name"] and x["wl"]) > 1:
            m["ws"] = list(dict.fromkeys(x["sub"] for x in rows[m["_c"]]))

    # the overview: towns and routes placed by their connections (offsets in blocks, as the connection macro takes them)
    outdoor = [c for c in keep if c < first_indoor]
    pos, todo = {outdoor[0]: (0, 0)}, [outdoor[0]]
    while todo:
        x = todo.pop()
        aw, ah = maps[x]["w"], maps[x]["h"]
        for dr, t, o in maps[x]["conns"]:
            if t in pos or t not in outdoor:
                continue
            tw, th = maps[t]["w"], maps[t]["h"]
            dx, dy = {"north": (o, -th), "south": (o, ah), "west": (-tw, o), "east": (aw, o)}[dr]
            pos[t] = (pos[x][0] + dx, pos[x][1] + dy)
            todo.append(t)
    x0, y0 = min(p[0] for p in pos.values()), min(p[1] for p in pos.values())
    for m in out_maps:
        if m["_c"] in pos:
            m["world"] = [(pos[m["_c"]][0] - x0) * BLOCK, (pos[m["_c"]][1] - y0) * BLOCK]
            m["region"] = "Kanto"
    reached = {p[4][0] for m in out_maps for p in m["pins"] if p[0] == "warp"} | {m["id"] for m in out_maps if "world" in m}
    reached |= {int(x[2][0]) for m in out_maps for x in m["links"]}
    other = [m["id"] for m in out_maps if m["id"] not in reached]
    for m in out_maps:
        del m["_c"]

    imgs = []
    with tempfile.TemporaryDirectory() as tmp:
        for c in keep:
            w, h, rgb = render(c)
            open(os.path.join(tmp, f"{ids[c]:04d}.ppm"), "wb").write(b"P6 %d %d 255\n" % (w, h) + rgb)
        subprocess.run(["magick", "mogrify", "-format", "webp", "-define", "webp:lossless=true", "-define", "webp:method=6",
                        os.path.join(tmp, "*.ppm")], check=True)
        for c in keep:
            imgs.append(base64.b64encode(open(os.path.join(tmp, f"{ids[c]:04d}.webp"), "rb").read()).decode())
    print(f"  atlas: {len(out_maps)} maps ({len(pos)} on the Kanto overview), pins {pin_count}, {len(trainers)} trainers, "
          f"{len(portraits)} portraits, {sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures")
    return {"maps": out_maps, "trainers": trainers, "portraits": portraits, "other": other}, imgs


# ---------- checks ----------

def rows_of(c, name):
    return next(a for a in c["DATA"] if a["name"] == name)["rows"]


def check_common(c):
    """What every pack must hold: rates of each wild table sum to 100, item pins name real items, one picture per map."""
    for a in c["DATA"]:
        for x in a["rows"]:
            for t in ([x["d"]] if isinstance(x["d"], list) else [y for _, y in x["d"]["fish"]]):
                if x["m"] != "Static":
                    assert abs(sum(e[1] for e in t) - 100) < 0.6, (a["name"], x, t)
    keys = {i["k"] for i in c["ITEMS"]}
    if "ATLASDATA" in c:
        assert all(p[3] in keys for m in c["ATLASDATA"]["maps"] for p in m["pins"] if p[0] == "item")
        assert len(c["ATLASIMGS"]) == len(c["ATLASDATA"]["maps"]) and not c["PL"]
        atlas = {(m["name"], m.get("roomLabel")): m for m in c["ATLASDATA"]["maps"]}
        # SuperRodFishingSlots' first entry, as Yellow has it: 00 1b 0a 18 0a 1b 05 18 14 (Staryu 10, Tentacool 10, Staryu 5,
        # Tentacool 20) by GenerateRandomFishingEncounter's cp $66 / $b2 / $e5 (40%, 70%, 90% of 255)
        fish = dict(next(x for x in rows_of(c, "Pallet Town") if x["m"] == "Fish")["d"]["fish"])
        assert fish["SUPER ROD"] == [["Staryu", 59.8, "L5-10"], ["Tentacool", 40.2, "L10-20"]], fish
        pallet, r1 = atlas[("Pallet Town", None)], atlas[("Route 1", None)]
        # Pallet Town's header: connection north to ROUTE_1 at offset 0, so Route 1 sits right above it
        assert r1["world"][1] + r1["h"] == pallet["world"][1] and r1["world"][0] == pallet["world"][0], (r1["world"], pallet["world"])
        return atlas


def check_yellowrediscovered(c):
    """Facts read by hand from the v1.93.3 ROM with xxd (offsets as found by locate())."""
    dx = {e["k"]: e for e in c["DX"]}
    assert len(c["DX"]) == 151 and [e["no"] for e in c["DX"]] == list(range(1, 152)) and c["special_from"] == 0x14
    pika = dx["pikachu"]
    # BaseStats 0e:43de + 24 * 28 = 0x3867e: 19 23 37 1e 5a 32 17 17 be 52 .. 54 2d 00 00 00 (dex 25, 35 55 30 90 50,
    # Electric, catch 190, exp 82, Thundershock + Growl at level 1, growth 0)
    assert pika["s"] == [35, 55, 30, 50, 50, 90] and pika["t"] == ["electric"] and pika["ca"] == 190 and pika["ex"] == 82, pika
    assert pika["gr"] == "Medium Fast" and pika["cat"] == "Mouse" and pika["lv"][:2] == [[1, "m83"], [1, "m44"]], pika["lv"]
    # EvosMovesPointerTable 0e:67e4, Haunter's entry: 02 35 01 0e 02 36 01 0e: Revive or Max Revive, not a trade
    assert {"a": "haunter", "b": "gengar", "t": "Use Revive", "mg": 0} in c["EDGES"]
    assert {"a": "kadabra", "b": "alakazam", "t": "Use Lemonade", "mg": 0} in c["EDGES"]
    # Moves 0e:4000, Slam (move $15): 15 00 50 1a e5 14: power 80, Dragon (special), 90%, 20 PP
    slam = c["MV"]["m20"]
    assert (slam["n"], slam["t"], slam["k"], slam["p"], slam["a"], slam["pp"]) == ("Slam", "dragon", "s", "80", "90", 20), slam
    # TechnicalMachines 04:656d: 05 0d 0e 35 ...: TM04 is Flamethrower ($35) here (Whirlwind in Yellow)
    items = {i["k"]: i for i in c["ITEMS"]}
    assert items["tm04"]["n"] == "TM04 Flamethrower" and c["MV"][items["tm04"]["mv"]]["n"] == "Flamethrower"
    # Route 1: WildDataPointers 03:4b98 entry 12 -> 03:4d8e: 19 | 03 24 04 24 02 a5 03 a5 02 24 03 24 05 24 04 a5 06 24 07 24
    # | 00: rate 25, Rattata ($a5) in slots 3, 4 and 8; slot chances 04:7b22 (51 51 39 25 25 25 13 13 11 3 /256): as Yellow
    walk = next(x for x in rows_of(c, "Route 1") if x["m"] == "Walk")["d"]
    assert walk == [["Pidgey", 69.9, "L2-7"], ["Rattata", 30.1, "L2-4"]], walk
    # Viridian Forest (map $33), objects at 18:5251: 52 0f 1d ff ff 87 14: a Potion ball at x 25, y 11
    vf = next(i for i, a in enumerate(c["DATA"]) if a["name"] == "Viridian Forest")
    assert ["Viridian Forest", vf, "g", ""] in items["potion"]["loc"], items["potion"]["loc"]
    atlas = check_common(c)
    assert ["item", 25 * 16 + 8, 11 * 16 + 8, "potion", [], "g", ""] in atlas[("Viridian Forest", None)]["pins"]
    assert any(p[0] == "trainer" for p in atlas[("Viridian Forest", None)]["pins"])
    print("  checks passed")


def check_vanilla(c):
    """The same reader on Pokémon Yellow (USA, Europe) gives pret's data: every base stat entry, move, item price, wild
    table, learnset and evolution compared with the disassembly's source."""
    dx = {e["no"]: e for e in c["DX"]}
    dex_c = Y.consts("constants/pokedex_constants.asm")
    for f in sorted(os.listdir(os.path.join(PRET, "data", "pokemon", "base_stats"))):
        db = [Y.args(l, "db") for l in Y.lines(f"data/pokemon/base_stats/{f}") if Y.args(l, "db")]
        e = dx[dex_c[db[0][0]]]
        hp, atk, df, spd, spc = (int(x) for x in db[1])
        assert e["s"] == [hp, atk, df, spc, spc, spd] and e["ca"] == int(db[3][0]) and e["ex"] == int(db[4][0]), (f, e["s"])
        assert e["t"] == list(dict.fromkeys(x.lower().replace("_type", "") for x in db[2])), (f, e["t"])
    move_rows = [Y.args(l, "move") for l in Y.labelled("data/moves/moves.asm")["Moves"] if Y.args(l, "move")]
    for i, (_, _, power, mtype, acc, pp) in enumerate(move_rows):
        m = c["MV"][f"m{i}"]
        assert (m["p"], m["t"], m["a"], m["pp"]) == ("—" if int(power) <= 1 else power, mtype.lower().replace("_type", ""), acc, int(pp)), (i, m)
    prices = [int(Y.args(l, "bcd3")[0]) for l in Y.labelled("data/items/prices.asm")["ItemPrices"] if Y.args(l, "bcd3")]
    names = Y.consts("constants/item_constants.asm")
    for it in c["ITEMS"]:
        k = it["k"].upper().replace("-", "_")
        if k in names and names[k] <= len(prices):
            assert it.get("pr", 0) == prices[names[k] - 1], it
    # wild tables: data/wild/maps/*.asm by WildDataPointers' labels, through the same table()
    labels = [Y.args(l, "dw")[0] for l in Y.labelled("data/wild/grass_water.asm")["WildDataPointers"] if Y.args(l, "dw")]
    wild = {}
    for f in os.listdir(os.path.join(PRET, "data", "wild", "maps")):
        for label, src in Y.labelled(f"data/wild/maps/{f}").items():
            part = None
            for l in src:
                m = re.match(r"\s*def_(grass|water)_wildmons", l)
                if m:
                    part = "Walk" if m.group(1) == "grass" else "Surf"
                elif part and Y.args(l, "db"):
                    wild.setdefault(label, {}).setdefault(part, []).append(Y.args(l, "db"))
    names_of = {e["k"]: e["n"] for e in c["DX"]}
    cuts = [Y.value(Y.args(l, "wild_chance")[0]) for l in Y.labelled("data/wild/probabilities.asm")["WildMonEncounterSlotChances"] if Y.args(l, "wild_chance")]
    compared = 0
    for mid, label in enumerate(labels):
        for part, entries in wild.get(label, {}).items():
            row = next((x for x in c["rows"].get(mid, []) if x["m"] == part), None)
            if mid not in c["reach"]:
                continue
            want = {}
            for (lv, sp), rate in zip(entries, cuts):
                n = names_of[sp.lower()]
                w = want.setdefault(n, [n, 0, int(lv), int(lv)])
                w[1] += rate * 100 / 256
                w[2], w[3] = min(w[2], int(lv)), max(w[3], int(lv))
            want = [[n, round(x, 1) if round(x, 1) != int(x) else int(x), f"L{p}" if p == q else f"L{p}-{q}"] for n, x, p, q in want.values()]
            assert row and row["d"] == want, (label, part, row, want)
            compared += 1
    assert compared > 60, compared
    # learnsets and evolutions: data/pokemon/evos_moves.asm
    evo_src = Y.labelled("data/pokemon/evos_moves.asm")
    move_c = Y.consts("constants/move_constants.asm")
    for e in c["DX"]:
        label = next(k for k in evo_src if k.lower() == re.sub(r"[^a-z]", "", e["k"]) + "evosmoves")
        want_lv, want_evo, on = [], [], "evo"
        for x in (Y.args(l, "db") for l in evo_src[label] if Y.args(l, "db")):
            if x == ["0"]:
                on = "lv" if on == "evo" else "end"
            elif on == "evo":
                want_evo.append(x)
            elif on == "lv":
                want_lv.append([int(x[0]), f"m{move_c[x[1]] - 1}"])
        assert [x for x in e["lv"] if x[0] > 1 or x in want_lv] == want_lv, (e["k"], e["lv"], want_lv)  # past the level-1 moves
        got = [x for x in c["EDGES"] if x["a"] == e["k"]]
        assert [g["b"] for g in got] == [x[-1].lower() for x in want_evo], (e["k"], got, want_evo)
    # map connections: data/maps/headers/*.asm
    map_c = Y.consts("constants/map_constants.asm")
    n_conn = 0
    for f in os.listdir(os.path.join(PRET, "data", "maps", "headers")):
        hdr = Y.lines(f"data/maps/headers/{f}")
        mid = map_c[next(Y.args(l, "map_header") for l in hdr if Y.args(l, "map_header"))[1]]
        want = [(x[0], map_c[x[2]], Y.value(x[3])) for x in (Y.args(l, "connection") for l in hdr) if x]
        if mid in c["maps"]:
            assert c["maps"][mid]["conns"] == want, (f, c["maps"][mid]["conns"], want)
            n_conn += len(want)
    assert n_conn > 70, n_conn
    # a picture: Pikachu's front, decoded, is pret's PNG
    v, sym, _, _ = pret()
    assert uncompress_pic(v, sym["PikachuPicFront"]) == Y.shades(os.path.join(PRET, "gfx", "pokemon", "front", "pikachu.png"))
    dxk = {e["k"]: e for e in c["DX"]}
    assert dxk["pikachu"]["s"] == [35, 55, 30, 50, 50, 90] and dxk["pikachu"]["cat"] == "Mouse"
    assert next(i for i in c["ITEMS"] if i["k"] == "tm04")["n"] == "TM04 Whirlwind"
    check_common(c)
    print(f"  vanilla checks passed (151 base stats, {len(move_rows)} moves, item prices, {compared} wild tables, {n_conn} "
          f"map connections, learnsets and evolutions equal to pret's)")


def main(args):
    if len(args) != 1 or args[0] not in HACKS:
        sys.exit(__doc__)
    hack = HACKS[args[0]]
    path = os.path.join(ROMS, args[0] + (".gb" if "slug" in hack else ".gbc"))
    sha = hashlib.sha1(open(path, "rb").read()).hexdigest()
    if sha != hack["sha1"]:
        print(f"warning: {path} is not the ROM this was checked against (SHA-1 {sha})")
    r = Rom(path)
    print(f"{path}: {r.d[0x134:0x143].decode('ascii', 'replace').strip(chr(0))}, {len(r.d) // 1024} KB")
    if "slug" not in hack:
        check_vanilla(build(r))
        return
    c = build(r)
    globals()["check_" + args[0]](c)
    vanilla = os.path.join(ROMS, "yellow.gbc")
    if os.path.isfile(vanilla):  # the same reader on the vanilla ROM must give pret's values
        print(f"{vanilla}: the vanilla check")
        check_vanilla(build(Rom(vanilla), sprites=False))
    c.update({"HACKNAME": hack["name"], "CREDIT": hack["credit"], "PACKDATE": hack["date"], "PACKREV": hack.get("rev", 0)})
    import_romdocs.import_guide(hack["slug"], {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    print(f"{len(c['DX'])} Pokémon, {len(c['DATA'])} areas with {sum(len(a['rows']) for a in c['DATA'])} encounter tables, "
          f"{len(c['ITEMS'])} items ({locs} with places), {len(c['SPR'])} sprite sets, {len(c['MV'])} moves, {len(c['EDGES'])} evolutions")


if __name__ == "__main__":
    main(sys.argv[1:])
