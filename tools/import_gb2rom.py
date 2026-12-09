#!/usr/bin/env python3
"""Builds a guide pack from a Pokémon Crystal ROM hack by reading the ROM itself (for hacks with no published source).

  git clone -q --depth 1 https://github.com/pret/pokecrystal.git data-src/pokecrystal   # once
  make -C data-src/pokecrystal pokecrystal.gbc    # RGBDS: pokecrystal.sym, the address of every table in Crystal
  python3 tools/import_gb2rom.py crystalclear     # data-src/roms/crystalclear.gbc -> data-src/packs/crystal-clear/
  python3 tools/import_gb2rom.py pokecrystal      # pret's build of Crystal through the same reader, checked; no pack
  python3 -I tools/make_pack.py data-src/packs/crystal-clear data-src/packs-out

The Gen 2 counterpart of tools/import_gb1rom.py. A Crystal hack rebuilt from pret's disassembly keeps Crystal's data
formats (pret's source is the reference for every table below) but moves its tables, and may rewrite the code around
them. So each table is found the way the game finds it: the code that loads it (SITES, by pret's label of that code)
is looked up in the hack by its bytes with 16-bit operands masked, and the pointer it loads there is the table; its
bank is the code's own, or the `ld a, BANK` near it. A table whose loader the hack rewrote is found by its content
(CONTENT) or by the shape of its records. Every table's address is printed, and pret's build read the same way must
give pret's addresses (.sym) and data (check_vanilla()).

What it builds is what tools/import_cl.py builds from Crystal Legacy's source (the constants of a ROMDocs guide page,
handed to import_romdocs.import_guide); the maps, tilesets, palettes and events are read by tools/import_gbcatlas.py's
Crystal reader. Where a hack's engine differs from Crystal's, the hack's code is followed (HACKS[...]["notes"] and
the comments say what was found).
"""
import base64, bisect, functools, hashlib, os, re, struct, subprocess, sys, tempfile

import import_cl as C
import import_gbcatlas as A
import import_pc as P
import import_romdocs
import import_yl as Y

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROMS = os.path.join(ROOT, "data-src", "roms")
PRET = os.path.join(ROOT, "data-src", "pokecrystal")
C.SRC = PRET  # import_cl's source readers (lines, consts, labelled...) read pret's constants: names and formats only
HACKS = {
    "crystalclear": {
        "slug": "crystal-clear", "name": "Crystal Clear", "sha1": "84d5c4924c3f1f3fc690669148b7e392948fb23d",
        "credit": "Pokédex, encounters, items, maps and sprites read from the Crystal Clear ROM (by ShockSlayer), "
                  "using the pret Crystal disassembly for its formats.",
        # v2.6.0, Standard Colors build: the ROM names no version (its only date: a "CRYSTAL CLEAR 2018" trophy), but its
        # SHA-1 is v2.6.0's in published ROM hash lists; date: v2.6.0's release (2026-03-13 on a ROM site)
        "date": "2026-03-13", "rev": 0},
    "pokecrystal": {"sha1": None, "path": os.path.join(PRET, "pokecrystal.gbc")},  # pret's build: the check only
}
# table: the pret labels of code that loads it, tried in turn (the first whose bytes are in the ROM once)
SITES = {
    "PokemonNames": ["GetPokemonName"], "EvosAttacksPointers": ["EvolveAfterBattle_MasterLoop", "LearnLevelMoves"],
    "EggMovePointers": ["GetEggMove"], "PokedexDataPointerTable": ["GetDexEntryPointer"],
    "MoveDescriptions": ["PrintMoveDescription"], "TypeNames": ["PrintType", "GetTypeName"],
    "TMHMMoves": ["GetTMHMMove", "CanLearnTMHMMove"], "NamesPointers": ["GetName"], "ItemAttributes": ["GetItemAttr"],
    "ItemDescriptions": ["PrintItemDescription"],
    "JohtoGrassWildMons": ["_GrassWildmonLookup"], "KantoGrassWildMons": ["_GrassWildmonLookup"],
    "JohtoWaterWildMons": ["_WaterWildmonLookup"], "KantoWaterWildMons": ["_WaterWildmonLookup"],
    "GrassMonProbTable": ["ChooseWildEncounter"], "WaterMonProbTable": ["ChooseWildEncounter"],
    "TimeFishGroups": ["Fish"], "TreeMonMaps": ["TreeMonEncounter"], "RockMonMaps": ["RockMonEncounter"],
    "TreeMons": ["GetTreeMons"], "ContestMons": ["ChooseWildEncounter_BugContest"], "Landmarks": ["GetLandmarkCoords"],
    "Tilesets": ["LoadMapTileset"], "TrainerPicPointers": ["GetTrainerPic"], "TrainerPalettes": ["GetTrainerPalettePointer"],
    "PokemonPicPointers": ["GetFrontpicPointer"], "Marts": ["GetMart"],
    "FruitTreeItems": ["GetFruitTreeItem"], "TimesOfDay": ["GetTimeOfDay"], "RoamMaps": ["UpdateRoamMons", "JumpRoamMon"],
}
NAMES = {"MoveNames": 1, "ItemNames": 3, "TrainerClassNames": 6}  # NamesPointers' entries (dba: bank, address)
CONTENT = {  # first records, as pret's source has them (and the hack kept them): base data and moves
    "BaseData": (bytes.fromhex("012d31312d4141"), 32),  # BULBASAUR: 45 49 49 45 65 65; then a species every 32 bytes
    "Moves": (bytes.fromhex("01002800ff2300"), 7),  # POUND: effect 0, 40 power, Normal, 100%, 35 PP; a move every 7 bytes
}
OP3 = {0x01, 0x11, 0x21, 0x31, 0x08, 0xC2, 0xC3, 0xC4, 0xCA, 0xCC, 0xCD, 0xD2, 0xD4, 0xDA, 0xDC, 0xEA, 0xFA}
OP2 = {0x06, 0x0E, 0x16, 0x1E, 0x26, 0x2E, 0x36, 0x3E, 0x18, 0x20, 0x28, 0x30, 0x38, 0xC6, 0xCE, 0xD6, 0xDE, 0xE6, 0xEE,
       0xF6, 0xFE, 0xE0, 0xF0, 0xE8, 0xF8, 0xCB, 0x10}
JR = {0x18, 0x20, 0x28, 0x30, 0x38}  # a jump's distance changes with the code it jumps over
BLOCK, STEP = 32, 16  # a map's block in pixels; a pin's step (a tile is 16 px: 2 x 8)
RST = rb"[\xc7\xcf\xd7\xdf\xe7\xef\xf7\xff]"


def off(bank, a):
    return a if a < 0x4000 else bank * 0x4000 + a - 0x4000


def oplen(op):
    return 3 if op in OP3 else 2 if op in OP2 else 1


def signature(d, p, n):
    """A regex of the n code bytes from p: 16-bit operands and relative jumps masked (a moved table or routine changes
    only those), and a call that may be an rst in the hack (a rebuilt home bank moves the routines rst can reach)."""
    out, q = b"", p
    while q < p + n:
        k = oplen(d[q])
        out += (b"(?:\xcd(?s:..)|" + RST + b")") if d[q] == 0xCD else re.escape(d[q:q + 1]) + \
            (b"(?s:..)" if k == 3 else b"(?s:.)" if d[q] in JR else re.escape(d[q + 1:q + k]))
        q += k
    return out


@functools.lru_cache(maxsize=None)
def pret():
    """(Crystal as pret builds it, {label: offset}, sorted offsets and labels) from pokecrystal.gbc / .sym."""
    v = open(os.path.join(PRET, "pokecrystal.gbc"), "rb").read()
    sym, rom = {}, set()
    for l in open(os.path.join(PRET, "pokecrystal.sym")):
        m = re.match(r"([0-9a-f]+):([0-9a-f]+) (\S+)", l)
        if m:  # ROM labels as offsets; RAM labels as their address
            x = int(m.group(2), 16)
            sym.setdefault(m.group(3), off(int(m.group(1), 16), x) if x < 0x8000 else x)
            if x < 0x8000 and "." not in m.group(3):
                rom.add(m.group(3))
    order = sorted((sym[n], n) for n in rom)
    return v, sym, [a for a, _ in order], [n for _, n in order]


def routine(name):
    """(start, end) of pret's routine: to the next label that isn't one of its own."""
    v, sym, addrs, _ = pret()
    p = sym[name]
    return p, addrs[bisect.bisect_right(addrs, p)]


@functools.lru_cache(maxsize=None)
def charmap():
    return A.charmap(os.path.join(PRET, "constants", "charmap.asm"))


class Rom(A.Gbc):
    """A Crystal-engine ROM: import_gbcatlas's reader (LZ, colours, text), the tables found, and the hack's text
    dictionary if it has one."""

    def __init__(self, path):
        super().__init__(path, charmap())
        self.where = {}  # table -> ROM offset
        self.dict = self.find_dictionary()

    def u8(self, o):
        return self.d[o]

    def find_dictionary(self):
        """{byte: bytes}: a hack that prints some bytes as words (Crystal Clear's "ぞ" is "ing"). Its PlaceNextChar
        sends $16-$5F through a table of 3-byte entries: 0 and a string's address, or 1 and a routine's (a control
        character). Crystal has none (its `dict` chain is all control characters)."""
        m = re.search(rb"\xfe\x16\x38.\xfe\x60\x30.(?s:.{0,24})\xd6\x16\x4f\x06\x00\x21(..)\x09\x09\x09", self.d[:0x4000], re.S)
        if not m:
            return {}
        t, out = self.u16(m.start(1)), {}
        for b in range(0x16, 0x60):
            kind, a = self.d[t + 3 * (b - 0x16)], self.u16(t + 3 * (b - 0x16) + 1)
            if kind == 0 and a < 0x4000 and self.d[a] != 0x50:  # $1F (<BSP>) is an empty one: kept, as a space
                out[b] = self.d[a:self.d.index(0x50, a)]
        return out

    def expand(self, raw):
        out = bytearray()
        for b in raw:
            out += self.expand(self.dict[b]) if b in self.dict else bytes([b])
        return bytes(out)

    def string(self, o, stop=(0x50,), limit=600):
        """Text from o to its terminator, with line and page breaks as "\n" (import_yl.text joins lines), other
        control codes dropped, the hack's dictionary words spelled out."""
        cm, out = self.chars, ""
        raw = bytearray()
        for b in self.d[o:o + limit]:
            if b in stop:
                break
            raw.append(b)
        for b in self.expand(bytes(raw)):
            c = cm.get(b, "")
            out += "\n" if c in ("<NEXT>", "<LINE>", "<PARA>", "<CONT>", "<_CONT>", "<PAGE>", "<SCROLL>", "<LF>") else \
                " " if c == "<BSP>" else \
                "" if c.startswith("<") and c not in ("<PK>", "<MN>", "<PKMN>", "<PO>", "<KE>", "<PLAYER>", "<RIVAL>") else \
                {"<PK>": "PK", "<MN>": "MN", "<PKMN>": "#MON", "<PO>": "PO", "<KE>": "Ké", "<PLAYER>": "you", "<RIVAL>": "your rival"}.get(c, c)
        return out

    def strings(self, o, n):
        out = []
        for _ in range(n):
            out.append(self.string(o))
            o = self.d.index(0x50, o) + 1
        return out

    # ---------- finding the tables ----------

    def unique(self, v, p, start, what):
        """Where the vanilla code at p is in this ROM: the one place its bytes (operands masked) match, as they match
        only p in pret's build, by the shortest such signature, from p or from an instruction before it in its routine (start: the routine's start). Failing
        that, code that matches as many places here as in pret's build, at the same rank (a hack rebuilt from the
        disassembly keeps its routines in order: TreeMonEncounter's and RockMonEncounter's code look alike)."""
        before = [start]
        while before[-1] < p:
            before.append(before[-1] + oplen(v[before[-1]]))
        ranked = None
        for back in [0] + [p - q for q in reversed(before[:-1]) if p - q <= 24]:
            for n in (3, 6, 12, 16, 24, 32, 48, 64):
                if n + back < 8:
                    continue
                sig = signature(v, p - back, n + back)
                hits = [m.start() + back for m in re.finditer(sig, self.d)]
                vhits = [m.start() + back for m in re.finditer(sig, v)]  # it must pick out p in pret's build too
                if len(hits) == 1 and vhits == [p]:
                    return hits[0]
                if ranked is None and 1 < len(hits) == len(vhits) and p in vhits:
                    ranked = hits[vhits.index(p)]
                if not hits:
                    break
        if ranked is not None:
            return ranked
        raise LookupError(f"{what}: no one place in the ROM looks like it")

    def bank_near(self, v, p, start, end, vb, h, what):
        """The bank a `ld a, BANK(table)` (or ld d / ld b / ld e) loads near vanilla site p, read from the same place in
        this ROM's copy of the code (h: the site there), or from the nearest code like it there (the instruction before
        and after it the same, operands masked: Crystal Clear's GetFrontpicPointer has a branch of its own between)."""
        qs = [x for x in range(max(start, p - 64), min(end, p + 64)) if v[x] in (0x3E, 0x16, 0x06, 0x1E) and v[x + 1] == vb]
        for q in sorted(qs, key=lambda x: abs(x - p)):
            if self.d[h + q - p] == v[q]:
                return self.d[h + q - p + 1]
        ins = [start]
        while ins[-1] < end:
            ins.append(ins[-1] + oplen(v[ins[-1]]))
        for q in sorted((x for x in qs if x in ins and x != start), key=lambda x: abs(x - p)):
            prev, nxt = ins[ins.index(q) - 1], q + 2
            sig = signature(v, prev, q - prev) + re.escape(v[q:q + 1]) + b"(.)" + signature(v, nxt, oplen(v[nxt]))
            near = [m for m in re.finditer(sig, self.d[max(0, h - 96):h + 96], re.S)]
            if near:
                m = min(near, key=lambda m: abs(max(0, h - 96) + m.start(1) - 1 - (h + q - p)))
                return m.group(1)[0]
        raise LookupError(f"{what}: no ld a, BANK near {h:x} (pret's {p:x})")

    def locate(self, show=True):
        """Every table in SITES, NAMES and CONTENT found in this ROM, and those found by their own code or shape
        (find_*); printed for the record. Returns what wasn't found."""
        v, sym, _, _ = pret()
        failed, self.site = [], {}
        for name, fns in SITES.items():
            t = sym[name]
            lo = t if t < 0x4000 else t % 0x4000 + 0x4000
            for fn in fns:
                start, end = routine(fn)
                sites = [q for q in range(start, end - 2) if v[q] in (0x01, 0x11, 0x21) and v[q + 1:q + 3] == bytes((lo & 255, lo >> 8))]
                try:
                    if not sites:
                        raise LookupError(f"{name}: not loaded in {fn}")
                    p = sites[0]
                    h = self.unique(v, p, start, f"{name} in {fn}")
                    vb = t // 0x4000
                    bank = 0 if t < 0x4000 else h // 0x4000 if vb == p // 0x4000 else self.bank_near(v, p, start, end, vb, h, name)
                    self.where[name], self.site[name] = off(bank, self.u16(h + 1)), h
                    break
                except LookupError as e:
                    err = str(e)
            else:
                failed.append(err)
        if "NamesPointers" in self.where:
            for name, i in NAMES.items():
                e = self.where["NamesPointers"] + 3 * i
                self.where[name] = off(self.d[e], self.u16(e + 1))
        for name, (first, size) in CONTENT.items():  # each record starts with its own number (species, animation)
            hits = [m.start() for m in re.finditer(re.escape(first), self.d)]
            hits = [x for x in hits if all(self.d[x + size * j] == j + 1 for j in range(251))]
            if len(hits) == 1:
                self.where[name] = hits[0]
            else:
                failed.append(f"{name}: {len(hits)} places hold its first record")
        for f in (self.find_palettes, self.find_fish, self.find_parties, self.find_roamers, self.find_code):
            try:
                f(v, sym)
            except (LookupError, AssertionError, ValueError) as e:
                failed.append(f"{f.__name__}: {e}")
        if show:
            print("  tables:", ", ".join(f"{k} {x // 0x4000:02x}:{x % 0x4000 + (0x4000 if x >= 0x4000 else 0):04x}" for k, x in self.where.items()))
        return failed

    def find_palettes(self, v, sym):
        """PokemonPalettes: the table _GetMonPalettePointer loads (ld l, a / ld h, 0 / add hl, hl x3 / ld bc, table),
        of 8-byte entries that are all colours, and most like Crystal's. Crystal Clear's loads its own first and
        Crystal's ("USE OLD PALETTES") when an option is on: its own are the default."""
        want = v[sym["PokemonPalettes"]:sym["PokemonPalettes"] + 8 * 252]
        best = []
        for m in re.finditer(rb"\x6f\x26\x00\x29\x29\x29(?:\xf5\xe5)?\x01(..)", self.d, re.S):
            o = off(m.start() // 0x4000, self.u16(m.start(1)))
            t = self.d[o:o + 8 * 252]
            if len(t) == len(want) and all(t[2 * i + 1] < 0x80 for i in range(4 * 252)):
                best.append((sum(x == y for x, y in zip(t, want)) / len(want), o))
        assert best and max(best)[0] > 0.5, f"no palette table like Crystal's ({max(best) if best else None})"
        self.where["PokemonPalettes"] = max(best)[1]

    def find_fish(self, v, sym):
        """FishGroups through Fish's code: ld hl, FishGroups / add hl, de (once a byte of a record) / call .Fish.
        Crystal's records are a bite chance and three rods' lists (7 bytes), whose entries' thresholds are out of 256;
        Crystal Clear's are the three lists (6 bytes; a fixed 75% bite chance, cp $c0), thresholds out of 100 (ld a,
        100 / call RandomRange / inc a), and a fished Pokémon gets 0-4 levels more as a surfing one does."""
        hits = [m for m in re.finditer(rb"\x21(..)(\x19{6,7})\xcd(..)", self.d, re.S)]
        assert len(hits) == 1, f"{len(hits)} places look like Fish"
        m = hits[0]
        bank = m.start() // 0x4000
        self.where["FishGroups"] = off(bank, self.u16(m.start(1)))
        self.fish_size = len(m.group(2))
        body = self.d[off(bank, self.u16(m.start(3))):off(bank, self.u16(m.start(3))) + 128]
        self.fish_percent = bool(re.search(rb"\x3e\x64\xcd..\x3c\xbe", body, re.S))
        self.fish_bonus = bool(re.search(rb"\xfe\x59\xd8\x1c\xfe\xa5\xd8\x1c", body))

    def find_parties(self, v, sym):
        """TrainerGroups by its shape (import_gbcatlas.find_parties: Crystal's are in-bank words, Crystal Clear's bank +
        word), and which party format the ROM's reader takes: Crystal's TRAINERTYPE_* (bit 0 moves, bit 1 an item),
        or Crystal Clear's ($0E:4000): bit 1 a team for each badge count, each its own type byte and Pokémon ended by
        $FE, the one for the badges you have (0-15) fought; bit 2 an item, bit 3 a nickname, bit 4 moves."""
        g = A.find_parties(self)
        assert g, "no trainer parties"
        self.where["TrainerGroups"], self.groups = g[0], g
        clear = rb"\xcb\x4f\x28.\xcd..\x38.\xe5\x21..\x06\x02\xcd..\xe1\xcb\x61\x28\x01\x0d"
        self.party_format = "clear" if re.search(clear, self.d, re.S) else "crystal"

    def find_roamers(self, v, sym):
        """The roaming Pokémon a script sets loose: ld a, species / ld [wRoamMon<n>Species], a, and its level the same
        way (Crystal's InitRoamMons; Crystal Clear sets each apart, and a third, Mew). A roamer whose map is updated
        from a list other than RoamMaps (Crystal Clear's Mew: the list right after RoamMaps, read where the code reads
        wRoamMon3MapGroup) roams that one."""
        lo = lambda x: bytes((x & 255, x >> 8))
        self.roamers = []
        for n in (1, 2, 3):
            sp = {m.group(1)[0] for m in re.finditer(rb"\x3e(.)\xea" + re.escape(lo(sym[f"wRoamMon{n}Species"])), self.d, re.S)}
            lv = {m.group(1)[0] for m in re.finditer(rb"\x3e(.)(?:\xea..){0,2}?\xea" + re.escape(lo(sym[f"wRoamMon{n}Level"])), self.d, re.S)}
            sp, lv = {x for x in sp if 0 < x < 252}, {x for x in lv if 0 < x <= 100}
            if len(sp) == 1 and len(lv) == 1:
                self.roamers.append((n, sp.pop(), lv.pop()))
        rm = self.where.get("RoamMaps")
        if rm:
            o = rm
            while self.d[o] != 0xFF:
                o += 3 + self.d[o + 2] * 2 + 1  # map, count, maps, 0
            nxt = o + 1
            uses = [m.start() for m in re.finditer(rb"\x21" + re.escape(lo(nxt % 0x4000 + 0x4000)), self.d[rm // 0x4000 * 0x4000:rm // 0x4000 * 0x4000 + 0x4000])]
            if any(lo(sym["wRoamMon3MapGroup"]) in self.d[rm // 0x4000 * 0x4000 + u - 40:rm // 0x4000 * 0x4000 + u] for u in uses):
                self.where["RoamMaps3"] = nxt

    def find_code(self, v, sym):
        """Routines whose bytes say how the game works: FixPicBank (the pictures' banks), PlayerAttackDamage (cp SPECIAL:
        types from there on are special), GetTreeMons (Crystal's: set n is TreeMons' entry n, a common and a rare list;
        Crystal Clear's: entry n - 1, one list, no rare trees), GetDexEntryPointer's banks of the Pokédex entries."""
        h = self.unique(v, sym["FixPicBank"], sym["FixPicBank"], "FixPicBank")
        m = re.match(rb"\xe5\xc5\xd6(.)\x4f\x06\x00\x21(..)", self.d[h:h + 12], re.S)
        self.pic_fix = (m.group(1)[0], off(h // 0x4000, self.u16(h + 8)))
        h = self.unique(v, sym["PlayerAttackDamage"], sym["PlayerAttackDamage"], "PlayerAttackDamage")
        self.special_from = re.search(rb"\xfe(.)\x30", self.d[h:h + 48], re.S).group(1)[0]
        h = self.site["TreeMons"]  # Crystal Clear's GetTreeMons: dec a before ld e, a / ld d, 0 (sets from 1, a list each)
        self.tree_lists = 1 if self.d[h - 4:h] == b"\x3d\x5f\x16\x00" else 2
        h = self.site["PokedexDataPointerTable"]
        m = re.search(rb"\x07\x07\xe6\x03\x21(..)", self.d[h:h + 40], re.S)
        self.dex_banks = self.d[off(h // 0x4000, self.u16(h + m.start(1))):][:4]

    def script_commands(self):
        """{opcode: (pret's command name, length)}: pret's commands (import_gbcatlas.script_commands), each at the place
        its handler has in this ROM's ScriptCommandTable (RunScriptCommand: call GetScriptByte / ld hl, table / rst
        JumpTable / ret; the table whose handlers are most like pret's). A handler is matched by its first 10 bytes,
        operands masked; a hack adds commands, so pret's command n is at n + k here with k never less than the one
        before and at most 2 more (Crystal Clear inserts one at $65: from there each is one later; a command whose
        handler the hack rewrote keeps the k before it)."""
        v, sym, _, _ = pret()
        cmds = A.script_commands(os.path.join(PRET, "macros", "scripts", "events.asm"))
        vt = sym["ScriptCommandTable"]
        vh = [off(vt // 0x4000, v[vt + 2 * i] | v[vt + 2 * i + 1] << 8) for i in range(len(cmds))]
        sigs = [signature(v, a, 10) for a in vh]
        best = None
        for m in re.finditer(rb"\xcd..\x21(..)\xef\xc9", self.d, re.S):
            t = off(m.start() // 0x4000, self.u16(m.start(1)))
            hh = [off(t // 0x4000, self.u16(t + 2 * j)) if 0x4000 <= self.u16(t + 2 * j) < 0x8000 else None for j in range(len(cmds) + 64)]
            score = sum(1 for i in range(32) if hh[i] and re.match(sigs[i], self.d[hh[i]:hh[i] + 40], re.S))
            if not best or score > best[0]:
                best = (score, hh)
        assert best and best[0] > 24, f"no script command table like Crystal's ({best and best[0]})"
        hh, out, k = best[1], {}, 0
        for i in range(len(cmds)):
            ks = [x for x in (k, k + 1, k + 2) if i + x < len(hh) and hh[i + x] and re.match(sigs[i], self.d[hh[i + x]:hh[i + x] + 40], re.S)]
            k = ks[0] if ks else k
            out[i + k] = cmds[i]
        # the hack's own commands, where their length can be read off the handler: every path through it to a ret calls
        # GetScriptByte the same n times (Crystal Clear's $65 reads 5, $CD-$CF one, $CC none), or ld c, n / ld e, 0 /
        # call GetScriptByte, a loop reading n ($B8: a one-time battle's 4 moves into wd9ee); others stay unknown, and
        # a walk stops there
        gsb = self.d[hh[next(o for o, c_ in out.items() if c_[0] == "setval")] + 1:][:2]
        for op in range(hh.index(None) if None in hh else len(hh)):  # the table ends at its first word outside a bank
            if op in out:
                continue
            m = re.match(rb"\x0e(.)\x1e\x00\xcd" + re.escape(gsb), self.d[hh[op]:hh[op] + 8], re.S)
            n = {m.group(1)[0]} if m else self.reads(hh[op], gsb)
            if n and len(n) == 1:
                out[op] = (f"hack_{op:02x}", 1 + n.pop())
        return out

    def reads(self, a, gsb, depth=0):
        """{times GetScriptByte is called} over every path through the code at a to its return (forward jumps only; a
        call into the same bank counted through, one elsewhere taken to read nothing), or None if it can't tell (a
        loop, a jump table, a jump out, too long)."""
        d, bank, out, todo = self.d, a // 0x4000, set(), [(a, 0)]
        while todo:
            q, n = todo.pop()
            for _ in range(64):
                op = d[q]
                to = off(bank, self.u16(q + 1)) if op in (0xC2, 0xC3, 0xCA, 0xD2, 0xDA) else None
                if op == 0xC9:
                    out.add(n)
                    break
                if op in (0xE9, 0xEF) or op in (0xC4, 0xCC, 0xD4, 0xDC) and d[q + 1:q + 3] == gsb:
                    return None
                if op in (0xC0, 0xC8, 0xD0, 0xD8):
                    out.add(n)
                elif op == 0xCD and d[q + 1:q + 3] == gsb:
                    n += 1
                elif op == 0xCD and 0x4000 <= self.u16(q + 1) < 0x8000:
                    sub = self.reads(off(bank, self.u16(q + 1)), gsb, depth + 1) if depth < 2 else None
                    if not sub or len(sub) != 1:
                        return None
                    n += min(sub)
                elif to is not None:
                    if d[q + 1:q + 3] == gsb:  # jp GetScriptByte: read one, and its ret is ours
                        out.add(n + 1)
                    elif to > q and to // 0x4000 == bank:
                        todo.append((to, n))
                    elif 0x4000 <= self.u16(q + 1) < 0x8000 and depth < 2:  # a jump back: a routine's tail, counted through
                        sub = self.reads(to, gsb, depth + 1)
                        if sub is None:
                            return None
                        out |= {n + x for x in sub}
                    else:
                        return None
                    if op == 0xC3:
                        break
                elif op in JR:
                    dist = d[q + 1] - 256 * (d[q + 1] > 127)
                    if dist < 0:
                        return None
                    if op == 0x18:
                        q += 2 + dist
                        continue
                    todo.append((q + 2 + dist, n))
                q += oplen(op)
            else:
                return None
        return out

    def mart_types(self):
        """The pokemart types that sell Marts' list: OpenMartDialog's jumptable (ld [wMartType], a ... ld a, [wMartType]
        / ld hl, table / rst JumpTable), less the handlers that load a list of their own first (ld b, BANK / ld de,
        list: Crystal's bargain shop and rooftop sale). Crystal: 0, 1, 3; Crystal Clear has 7 types: 0-3 and 5."""
        m = re.search(rb"\xea(..)(?:\xcd..){1,2}\xfa\1\x21(..)\xef", self.d, re.S)
        t = off(m.start() // 0x4000, self.u16(m.start(2)))
        first = self.u16(t)
        n = (first - (t % 0x4000 + 0x4000)) // 2
        return {k for k in range(n) if self.d[off(t // 0x4000, self.u16(t + 2 * k))] != 0x06}

    def pic_bank(self, b):
        """FixPicBank: a picture's bank byte as the bank it's in."""
        return self.d[self.pic_fix[1] + b - self.pic_fix[0]]


# ---------- pictures ----------

def pic(r, o, n, frames_skip=0):
    """Shade rows (3 white - 0 black) of an LZ picture n x n tiles, its tiles column by column (pret's -Z)."""
    raw = r.lz(o)
    rows = [[3] * (8 * n) for _ in range(8 * n)]
    for t in range(n * n):
        x0, y0 = 8 * (t // n), 8 * (t % n)
        for y in range(8):
            lo_, hi = raw[16 * t + 2 * y], raw[16 * t + 2 * y + 1]
            for x in range(8):
                rows[y0 + y][x0 + x] = 3 - ((lo_ >> (7 - x) & 1) | (hi >> (7 - x) & 1) << 1)
    return rows


def colours(r, o, n):
    return [C.colour([(r.u16(o + 2 * i) >> s) & 31 for s in (0, 5, 10)]) for i in range(n)]


def png64(rows, light, dark):
    return base64.b64encode(P.png(rows, light, dark)).decode()


# ---------- the guide ----------

def build(r, atlas=True, sprites=True):
    """Every constant import_guide reads, as a dict (plus what the checks read)."""
    failed = r.locate()
    assert not failed, failed
    w, d = r.where, r.d
    mon_c = {}
    for k, v in C.consts("constants/pokemon_constants.asm").items():  # (then Unown's letters, from 1 again)
        mon_c.setdefault(v, k)
    data_c = C.consts("constants/pokemon_data_constants.asm", True)
    gender_of = {v % 256: k for k, v in data_c.items() if k.startswith("GENDER_")}
    egg_of = {v: k[4:] for k, v in C.consts("constants/pokemon_data_constants.asm").items() if k.startswith("EGG_")}
    growth = [C.consts("constants/pokemon_data_constants.asm")]
    growth = {v: Y.proper(k[7:].replace("_", " ")) for k, v in growth[0].items() if k.startswith("GROWTH_") and not k.startswith("GROWTH_RATE")}

    # names, types; physical / special by type: PlayerAttackDamage's cp SPECIAL
    name_of = {i: Y.proper(r.string(w["PokemonNames"] + 10 * (i - 1), limit=10)) for i in range(1, 252)}
    key_of = {i: mon_c[i].lower() for i in range(1, 252)}
    tp = w["TypeNames"]
    type_name = lambda t: r.string(off(tp // 0x4000, r.u16(tp + 2 * t))).lower()

    # moves: "m<N>", N its place in the move table; accuracy and effect chance are `n percent` of 255
    pct = lambda x: next(p for p in range(101) if p * 255 // 100 >= x)
    move_names = [Y.proper(x) for x in r.strings(w["MoveNames"], 251)]
    md = w["MoveDescriptions"]
    MV = {}
    for i in range(251):
        _, _, power, mtype, acc, pp, chance = d[w["Moves"] + 7 * i:w["Moves"] + 7 * i + 7]
        desc = Y.text(r.string(off(md // 0x4000, r.u16(md + 2 * i))).split("\n"))
        MV[f"m{i}"] = {"n": move_names[i], "t": type_name(mtype), "k": "o" if power == 0 else "s" if mtype >= r.special_from else "p",
                       "p": "—" if power <= 1 else str(power), "a": str(pct(acc)), "pp": pp, "d": desc,
                       "x": f"{pct(chance)}% chance of the extra effect." if chance else ""}

    # items: names, attributes (price, ..., pocket), descriptions; a TM or HM is the item of its name
    item_names = [Y.proper(x) for x in r.strings(w["ItemNames"], 255)]
    n_tm, n_hm = (sum(1 for x in item_names if re.fullmatch(k + r"\d\d", x)) for k in ("TM", "HM"))
    attr = lambda i: d[w["ItemAttributes"] + 7 * (i - 1):w["ItemAttributes"] + 7 * i]
    idesc = w["ItemDescriptions"]
    item_desc = lambda i: Y.text(r.string(off(idesc // 0x4000, r.u16(idesc + 2 * (i - 1)))).split("\n"))
    # TMs, HMs and move tutors: TMHMMoves (to its 0): as many TMs and HMs as items are named "TM01"..., then tutors;
    # the base data's bits follow it
    tmhm = list(d[w["TMHMMoves"]:d.index(0, w["TMHMMoves"])])
    tm_label = lambda j: f"TM{j + 1:02d}" if j < n_tm else f"HM{j - n_tm + 1:02d}" if j < n_tm + n_hm else f"MT{j - n_tm - n_hm + 1:02d}"

    tm_item = {j: item_names.index(tm_label(j)) + 1 for j in range(n_tm + n_hm)}  # the item named "TM01"...

    # ---------- Pokédex ----------
    evb, egb, pal = w["EvosAttacksPointers"] // 0x4000, w["EggMovePointers"] // 0x4000, w["PokemonPalettes"]
    pics = w["PokemonPicPointers"]
    DX, EDGES, SPR, IM, PL, unknown_evos = [], [], {}, [], [], []
    for i in range(1, 252):
        b = w["BaseData"] + 32 * (i - 1)
        st = d[b:b + 32]
        hp, atk, df, spe, sat, sdf = st[1:7]
        e = off(r.dex_banks[(i - 1) >> 6], r.u16(w["PokedexDataPointerTable"] + 2 * (i - 1)))
        cat = r.string(e)
        e = d.index(0x50, e) + 1
        h, wt = r.u16(e), r.u16(e + 2)
        page1 = r.string(e + 4)
        page2 = r.string(d.index(0x50, e + 4) + 1)
        ev = off(evb, r.u16(w["EvosAttacksPointers"] + 2 * (i - 1)))
        evos = []
        while d[ev]:
            kind = d[ev]
            if kind not in (1, 2, 3, 4, 5):
                unknown_evos.append((i, d[ev:ev + 4].hex()))
                break
            n = 4 if kind == 5 else 3
            evos.append(d[ev:ev + n])
            ev += n
        while d[ev]:
            ev += 1
        ev += 1
        lv = []
        while d[ev]:
            lv.append([d[ev], f"m{d[ev + 1] - 1}"])
            ev += 2
        eg = off(egb, r.u16(w["EggMovePointers"] + 2 * (i - 1)))
        eggm = []
        while d[eg] != 0xFF:
            eggm.append(f"m{d[eg] - 1}")
            eg += 1
        bits = [j for j in range(len(tmhm)) if st[24 + j // 8] >> (j % 8) & 1]
        g = gender_of[st[13]]
        ent = {"k": key_of[i], "n": name_of[i], "no": i, "rn": 0, "mg": 0, "tg": "", "s": [hp, atk, df, sat, sdf, spe], "ev": [0] * 6,
               "t": list(dict.fromkeys([type_name(st[7]), type_name(st[8])])),
               "g": {"none": True} if g == "GENDER_UNKNOWN" else {"f": float(g[8:].replace("_", ".")) if "_" in g[8:] else int(g[8:])},
               "eg": list(dict.fromkeys(C.EGG_NAMES.get(egg_of[x], egg_of[x].title()) for x in (st[23] >> 4, st[23] & 15))),
               "cy": st[15], "fr": data_c["BASE_HAPPINESS"], "ex": st[10], "ca": st[9], "gr": growth[st[22]], "cat": Y.proper(cat),
               "h": round((h // 100 * 12 + h % 100) * 0.254), "w": round(wt * 0.45359237),  # feet/inches, 0.1 lb -> dm, hg
               "tx": Y.text((page1 + "\n" + page2).split("\n")), "lv": lv,
               "tm": [[tm_label(j), f"m{tmhm[j] - 1}"] for j in bits if j < n_tm + n_hm],
               "tu": [f"m{tmhm[j] - 1}" for j in bits if j >= n_tm + n_hm], "eggm": eggm}
        # held items: the first 25% of the time less the second's share, the second 25% x 20/256 (LoadEnemyMon)
        hi = {}
        for item, p in zip(st[11:13], (25 * 236 / 256, 25 * 20 / 256)):
            if item:
                hi[item_names[item - 1]] = hi.get(item_names[item - 1], 0) + p
        if hi:
            ent["hi"] = [[n, round(p) if abs(p - round(p)) < 0.1 else round(p, 1), ""] for n, p in hi.items()]
        DX.append(ent)
        for x in evos:
            kind, p = x[0], x[1:]
            text = {1: lambda: f"Lv. {p[0]}", 2: lambda: f"Use {item_names[p[0] - 1]}",
                    3: lambda: "Trade" if p[0] == 0xFF else f"Trade holding {item_names[p[0] - 1]}",
                    4: lambda: "Level up with high friendship" + {2: " (morning or day)", 3: " (night)"}.get(p[0], ""),
                    5: lambda: f"Lv. {p[0]} with Attack " + {1: "higher than", 2: "lower than", 3: "equal to"}[p[1]] + " Defense"}[kind]()
            EDGES.append({"a": ent["k"], "b": key_of[p[-1]], "t": text, "mg": 0})
        if sprites:  # front (first frame) and back, in the Pokémon's palette; Unown as Unown A
            # (Unown: UnownPicPointers, the same address in the next bank, as GetFrontpicPointer reads it)
            o = pics + 6 * (i - 1) if i != 201 else off(pics // 0x4000 + 1, pics % 0x4000 + 0x4000)
            size = st[17] & 15
            front = pic(r, off(r.pic_bank(d[o]), r.u16(o + 1)), size)
            back = pic(r, off(r.pic_bank(d[o + 3]), r.u16(o + 4)), 6)
            light, dark, slight, sdark = colours(r, pal + 8 * i, 4)
            SPR[ent["k"]] = [len(IM), len(IM) + 1, len(PL)]
            IM += [png64(front, light, dark), png64(back, light, dark)]
            PL.append((b"\xff\xff\xff" + light + dark + b"\0\0\0").hex() + "|" + (b"\xff\xff\xff" + slight + sdark + b"\0\0\0").hex())
    if unknown_evos:
        print("  evolutions of a kind Crystal doesn't have, left out:", unknown_evos)

    # ---------- maps (import_gbcatlas's Crystal reader), landmarks ----------
    maps, draw, info = A.crystal(r, {})
    lmk = w["Landmarks"]
    landmark = {i: C.place(r.string(off(lmk // 0x4000, r.u16(lmk + 4 * i + 2))).replace("\n", " ")) for i in range(max(m["lm"] for m in maps.values()) + 1)}
    kanto_from = next(i for i, n in landmark.items() if n == "Pallet Town")
    print(f"  {len(maps)} maps, {len(landmark)} landmarks, the Kanto ones from {kanto_from}")
    order = {c: k for k, c in enumerate(sorted(maps))}

    # ---------- wild encounters ----------
    rows = {}

    def add(c, row):
        rows.setdefault(c, []).append(row)

    def table(entries):
        """[(species, rate, (lo, hi))] -> ROMDocs entries, one per species (rates summed, levels spanned)."""
        out = {}
        for sp, rate, (lo, hi) in entries:
            n = name_of[sp]
            if n in out:
                out[n][1] += rate
                out[n][2] = (min(out[n][2][0], lo), max(out[n][2][1], hi))
            else:
                out[n] = [n, rate, (lo, hi)]
        return [[n, round(x, 1) if round(x, 1) != int(x) else int(x), f"L{p}" if p == q else f"L{p}-{q}"] for n, x, (p, q) in out.values()]

    def timed(tables):
        """[morn, day, nite] -> ROMDocs "g": parts that share a table are grouped."""
        g = []
        for label, t in zip(["Morning", "Day", "Night"], tables):
            same = next((x for x in g if x[1] == t), None)
            if same:
                same[0].append(label)
            else:
                g.append([[label], t])
        return g

    def slots(o, n):  # mon_prob: cumulative percent, offset; each slot's own share
        cuts = [d[o + 2 * j] for j in range(n)]
        return [y - x for x, y in zip([0] + cuts, cuts)]
    grass_slots, water_slots = slots(w["GrassMonProbTable"], 7), slots(w["WaterMonProbTable"], 3)
    assert sum(grass_slots) == sum(water_slots) == 100, (grass_slots, water_slots)
    for part in ("Johto", "Kanto"):  # grass: map, 3 rates, 3 times of 7 (level, species); water: map, rate, 3 slots
        o = w[part + "GrassWildMons"]
        while d[o] != 0xFF:
            t = [table([(d[o + 6 + 14 * k + 2 * j], s_, (d[o + 5 + 14 * k + 2 * j],) * 2) for j, s_ in enumerate(grass_slots)]) for k in range(3)]
            add((d[o], d[o + 1]), {"sub": "", "m": "Walk", "hm": "None", "g": timed(t)})
            o += 47
        o = w[part + "WaterWildMons"]
        while d[o] != 0xFF:  # surfing: 0-4 levels more (ChooseWildEncounter: 35, 30, 20, 10, 5%)
            t = table([(d[o + 4 + 2 * j], s_, (d[o + 3 + 2 * j], d[o + 3 + 2 * j] + 4)) for j, s_ in enumerate(water_slots)])
            add((d[o], d[o + 1]), {"sub": "", "m": "Surf", "hm": "Surf", "d": t, "n": "same"})
            o += 9

    # fishing (Fish, as find_fish() reads it); species 0 reads TimeFishGroups: its first Pokémon by morning and day, its
    # second by night. Only on maps with water to fish in (a block with a WATER_TILE collision, pret's permissions)
    perm = [x for x in (C.args(l, "db") for l in C.labelled("data/collision/collision_permissions.asm")["CollisionPermissionTable"]) if x]
    water_coll = {k for k, x in enumerate(perm) if x[0].split("|")[0].strip() == "WATER_TILE"}
    ts_size = A.find_tilesets(r)[1]

    def has_water(m):
        o = A.find_tilesets(r)[0] + ts_size * m["tileset"]
        coll = off(d[o + 6], r.u16(o + 7))
        return any(d[coll + 4 * b + k] in water_coll for b in set(m["blockdata"]) for k in range(4))

    def fish_table(group):
        """{"fish": [[rod, entries]]} by morning / day and by night."""
        out = []
        g = w["FishGroups"] + r.fish_size * (group - 1) + (r.fish_size - 6)
        for night in (False, True):
            rods = []
            for k, rod in enumerate(("OLD ROD", "GOOD ROD", "SUPER ROD")):
                o, prev, t = off(w["FishGroups"] // 0x4000, r.u16(g + 2 * k)), 0 if r.fish_percent else -1, []
                while True:
                    thr, sp, lv = d[o:o + 3]
                    if sp == 0:
                        tf = w["TimeFishGroups"] + 4 * lv
                        sp, lv = d[tf + 2:tf + 4] if night else d[tf:tf + 2]
                    t.append((sp, (thr - prev) * (1 if r.fish_percent else 100 / 256), (lv, lv + 4 if r.fish_bonus else lv)))
                    prev, o = thr, o + 3
                    if thr >= (100 if r.fish_percent else 255):
                        break
                rods.append([rod, table(t)])
            out.append({"fish": rods})
        return out
    for c in sorted(maps):
        m = maps[c]
        if m["fish"] and has_water(m):
            day, nite = fish_table(m["fish"])
            g = {"d": day, "n": "same"} if day == nite else {"g": [[["Morning", "Day"], day], [["Night"], nite]]}
            add(c, {"sub": "", "m": "Fish", "hm": "Old / Good / Super Rod", **g})

    # headbutt trees (GetTreeMons, as find_code() reads it: set 0 has none) and Rock Smash rocks
    def tree_lists(s_, n):
        s_ -= 2 - r.tree_lists
        o, out = off(w["TreeMons"] // 0x4000, r.u16(w["TreeMons"] + 2 * s_)), []
        for _ in range(n):
            t = []
            while d[o] != 0xFF:
                t.append((d[o + 1], d[o], (d[o + 2],) * 2))
                o += 3
            out.append(table(t))
            o += 1
        return out
    for name, rock in (("TreeMonMaps", False), ("RockMonMaps", True)):
        o = w[name]
        while d[o] != 0xFF:
            c, s_ = (d[o], d[o + 1]), d[o + 2]
            if s_ and rock:
                add(c, {"sub": "", "m": "Rock Smash", "hm": "Rock Smash", "d": tree_lists(s_, 1)[0], "n": "same"})
            elif s_ and r.tree_lists == 1:
                add(c, {"sub": "", "m": "Headbutt", "hm": "Headbutt", "d": tree_lists(s_, 1)[0], "n": "same"})
            elif s_:
                common, rare = tree_lists(s_, 2)
                add(c, {"sub": "Normal trees", "m": "Headbutt", "hm": "Headbutt", "d": common, "n": "same"})
                add(c, {"sub": "Rare trees", "m": "Headbutt", "hm": "Headbutt", "d": rare, "n": "same"})
            o += 3

    # Bug-Catching Contest: a 0-99 roll less each chance in turn, on pret's NATIONAL_PARK_BUG_CONTEST map
    contest, o = [], w["ContestMons"]
    while d[o] != 0xFF:
        contest.append((d[o + 1], d[o], (d[o + 2], d[o + 3])))
        o += 4
    add(map_ids()["NATIONAL_PARK_BUG_CONTEST"], {"sub": "", "m": "Bug Contest", "hm": "None", "d": table(contest), "n": "same"})

    # ---------- scripts: gifts, one-time battles, trainers, marts, fruit trees ----------
    cmds = r.script_commands()
    marts, fruit, statics, gifts, fights = [], [], [], [], []  # (map, x, y or None, ...)

    by = {v_[0]: k for k, v_ in cmds.items()}
    sym, lo16 = pret()[1], lambda x: bytes((x & 255, x >> 8))
    ends = {by[x] for x in ("end", "sjump", "farsjump", "jumptext", "jumpstd", "endcallback", "return", "reloadend") if x in by}

    def battle(o):
        """A one-time battle at loadwildmon o: (species, level) if startbattle follows within a few commands (Crystal
        Clear puts a farscall and its moves command between). A level of 0 means Crystal Clear's: the farscall's
        script runs code (7c:52a6) that sets wCurPartyLevel to 5 x (badges + 1, at most 16), at most 50."""
        sp, lv, q, scaled = d[o + 1], d[o + 2], o + 3, False
        for _ in range(6):
            name, n = cmds.get(d[q], ("", 0))
            if name == "startbattle":
                return sp, 0 if scaled else lv
            if not n or d[q] in ends:
                return None
            if name == "farscall":
                t = off(d[q + 1], r.u16(q + 2))
                while cmds.get(d[t], ("",))[0] == "callasm":
                    asm = off(d[t + 1], r.u16(t + 2))  # ld hl, wBadges / ld b, 2 / call CountSetBits ... ld [wCurPartyLevel], a
                    if d[asm:asm + 5] == b"\x21" + lo16(sym["wBadges"]) + b"\x06\x02" and b"\xea" + lo16(sym["wCurPartyLevel"]) in d[asm:asm + 40]:
                        scaled = True
                    t += 4
            q += n
        return None

    def walk(c, x, y, s_):
        extra = {"loadtrainer": [], "pokemart": [], "fruittree": [], "loadwildmon": [], "verticalmenu": [], "_2dmenu": []}
        its, mons = A.script_gifts(r, cmds, maps[c]["script_bank"], s_, extra)
        if any(not 1 <= q <= 99 or not 0 < i < 255 for i, q in its):  # a walk gone astray into data
            return
        # more than 8: a random draw, not a place; after a menu: a vendor's (Crystal Clear's bulk sellers) or a prize
        if len({i for i, _ in its}) <= 8 and not extra["verticalmenu"] and not extra["_2dmenu"]:
            gifts.extend((c, x, y, i, q) for i, q in its)
        mons = [m_ for m_ in mons if m_[2] == "Gift"]
        for o in extra["loadwildmon"]:
            b = battle(o)
            if b:
                mons.append((*b, "One-time battle"))
        mons = list(dict.fromkeys(m_ for m_ in mons if 0 <= m_[1] <= 100 and 0 < m_[0] < 252))
        if len({m_[0] for m_ in mons}) <= 8:
            statics.extend((c, x, y, *m_) for m_ in mons)
        fights.extend((c, x, y, d[o + 1], d[o + 2]) for o in extra["loadtrainer"])
        marts.extend((c, r.u16(o + 2), d[o + 1]) for o in extra["pokemart"])
        fruit.extend((c, x, y, d[o + 1]) for o in extra["fruittree"])
    for c in sorted(maps):
        m = maps[c]
        for x, y, kind, s_ in m["objects"]:
            if kind == 0:
                walk(c, x, y, s_)
        for x, y, kind, s_ in m["bgs"]:
            if kind == 0:  # BGEVENT_READ
                walk(c, x, y, s_)
        for x, y, s_ in m["coords"]:  # a step on a tile (Tin Tower's Suicune, the rival's ambushes)
            walk(c, x, y, s_)
        o = m["scripts"]  # scene scripts (dw script, dw 0) and callbacks (db type, dw script): no place on the map
        for k in range(d[o]):
            walk(c, None, None, off(m["script_bank"], r.u16(o + 1 + 4 * k)))
        o += 1 + 4 * d[o]
        for k in range(d[o]):
            walk(c, None, None, off(m["script_bank"], r.u16(o + 2 + 3 * k)))
    statics = list(dict.fromkeys(statics))
    for c, x, y, sp, lv, note in statics:
        st = next((x_ for x_ in rows.get(c, []) if x_["m"] == "Static"), None)
        if not st:
            add(c, {"sub": "", "m": "Static", "hm": "None", "d": [], "n": "same"})
            st = rows[c][-1]
        row = [name_of[sp], f"L{lv}" if lv else "L5-50", note if lv else f"{note}; Lv. 5 × (badges + 1), at most 50"]
        if row not in st["d"]:
            st["d"].append(row)

    # areas: one per landmark, in the game's landmark order; a map other than the landmark's own is its "sub": pret's
    # room name if the hack kept the room as Crystal has it (import_gbcatlas.vanilla_labels), else a plain label
    kept = A.vanilla_labels(r, "crystal", maps, landmark)
    labels, main = {}, {}
    for c in sorted(maps):
        lm = maps[c]["lm"]
        if lm not in main and maps[c]["env"] in (1, 2):
            main[lm] = c
    for c in sorted(maps):
        lm = maps[c]["lm"]
        main.setdefault(lm, c)
        labels[c] = "" if main[lm] == c else kept.get(c) or ("Inside" if maps[c]["env"] in (3, 6) else "Part")
    same = {}
    for c in sorted(maps):
        if labels[c] in ("Inside", "Part"):
            same.setdefault((maps[c]["lm"], labels[c]), []).append(c)
    for (_, lbl), cs in same.items():
        for k, c in enumerate(cs, 1):
            labels[c] = f"{lbl} {k}" if len(cs) > 1 else lbl
    kind_of = {1: "city", 2: "land", 3: "city", 4: "cave", 5: "land", 6: "land", 7: "cave"}
    areas = {}
    for c in sorted(rows, key=lambda c: (maps[c]["lm"], order[c])):
        lm = maps[c]["lm"]
        area = areas.setdefault(lm, {"name": landmark[lm], "kind": kind_of.get(maps[main[lm]]["env"], "land"), "rows": []})
        for x in rows[c]:
            x["sub"] = " ".join(y for y in (labels[c], x["sub"]) if y)
            area["rows"].append(x)
    DATA = list(areas.values())
    for ar in DATA:
        if ar["kind"] != "city" and all(x["m"] in ("Surf", "Fish") for x in ar["rows"]):
            ar["kind"] = "water"
    area_index = {ar["name"]: k for k, ar in enumerate(DATA)}

    # roamers: the routes of their map list, at their level; never while you surf (CheckEncounterRoamMon)
    ROAM = {}
    for n, sp, lv in r.roamers:
        o, nos = w["RoamMaps3" if n == 3 and "RoamMaps3" in w else "RoamMaps"], []
        while d[o] != 0xFF:
            nos.append(landmark[maps[(d[o], d[o + 1])]["lm"]])
            o += 3 + 2 * d[o + 2] + 1
        nums = sorted(int(x.split()[-1]) for x in nos if re.fullmatch(r"Route \d+", x))
        runs = []
        for x in nums:
            if runs and x == runs[-1][1] + 1:
                runs[-1][1] = x
            else:
                runs.append([x, x])
        where = ", ".join(f"{a}–{b}" if a != b else str(a) for a, b in runs)
        ROAM[key_of[sp]] = f"Roams Routes {where} at Lv. {lv} once an event sets it loose; never while you surf"

    # ---------- items ----------
    ITEMS, ikey = [], {}
    for i in range(1, 256):
        n = item_names[i - 1]
        if not n or "?" in n or n == "Teru-Sama" or n[:2] in ("TM", "HM") and n[2:].isdigit() or not re.fullmatch(r"[\w .'é-]+", n):
            continue
        k = re.sub(r"[^a-z0-9]+", "-", n.lower().replace("é", "e")).strip("-")
        if k in {x["k"] for x in ITEMS}:
            continue
        a_ = attr(i)
        it = {"k": k, "n": n, "c": a_[5] - 1 if 1 <= a_[5] <= 4 else 0, "d": item_desc(i), "loc": []}
        if r.u16(w["ItemAttributes"] + 7 * (i - 1)):
            it["pr"] = r.u16(w["ItemAttributes"] + 7 * (i - 1))
        ITEMS.append(it)
        ikey[i] = it
    for j in range(n_tm + n_hm):
        i = tm_item[j]
        it = {"k": tm_label(j).lower(), "n": f"{tm_label(j)} {move_names[tmhm[j] - 1]}", "c": 3, "d": MV[f"m{tmhm[j] - 1}"]["d"], "loc": [],
              "mv": f"m{tmhm[j] - 1}"}
        if r.u16(w["ItemAttributes"] + 7 * (i - 1)):
            it["pr"] = r.u16(w["ItemAttributes"] + 7 * (i - 1))
        ITEMS.append(it)
        ikey[i] = it
    unknown = set()

    def found(item, c, how, note=""):
        it = ikey.get(item)
        if it is None:
            unknown.add((item, how, c))
            return False
        nm = landmark[maps[c]["lm"]]
        place_ = [nm, area_index.get(nm, -1), how, note]
        if how != "s" or place_ not in it["loc"]:  # a town's two clerks are one shop here
            it["loc"].append(place_)
        return True
    hidden = {}
    for c in sorted(maps):
        for x, y, kind, s_ in maps[c]["objects"]:
            if kind == 1:  # OBJECTTYPE_ITEMBALL: itemball's item and quantity
                found(d[s_], c, "g", f"×{d[s_ + 1]}" if d[s_ + 1] > 1 else "")
        for x, y, kind, s_ in maps[c]["bgs"]:
            if kind == 7:  # BGEVENT_ITEM: hiddenitem's flag, then the item
                hidden.setdefault(c, []).append((x, y, d[s_ + 2], d[s_] | d[s_ + 1] << 8))  # the item, the event flag
                found(d[s_ + 2], c, "h")
    fruit_item = lambda t: d[w["FruitTreeItems"] + t - 1]
    for c, x, y, t in fruit:
        found(fruit_item(t), c, "b")
    for c, x, y, i, q in gifts:
        found(i, c, "n", f"×{q}" if q > 1 else "")
    sells, bad_marts = r.mart_types(), set()
    for c, mart, mt in marts:
        o = off(w["Marts"] // 0x4000, r.u16(w["Marts"] + 2 * mart))
        its = d[o + 1:o + 1 + d[o]]
        # a list is a count, that many items, $FF; anything else is a script walk gone into data
        if mt not in sells:  # the bargain shop's and rooftop sale's own lists: not read
            continue
        if mart > 200 or not 0 < d[o] <= 30 or d[o + 1 + d[o]] != 0xFF or any(i not in ikey for i in its):
            bad_marts.add((c, mart, mt))
            continue
        for i in its:
            found(i, c, "s", f"¥{ikey[i].get('pr', 0):,}")
    if bad_marts:
        print("  marts left out:", sorted(bad_marts))
    if unknown:
        print("  items placed but not in the item tables:", sorted(unknown))

    # the times of day: TimesOfDay's (hour it ends before, time of day) entries
    tod, o, start = {}, w["TimesOfDay"], 0
    while d[o] != 0xFF:
        tod.setdefault(d[o + 1], []).append((start, d[o]))
        start, o = d[o], o + 2
    clock = lambda h: f"{h % 12 or 12}:00 {'AM' if h % 24 < 12 else 'PM'}"
    end = lambda h: f"{(h - 1) % 12 or 12}:59 {'AM' if (h - 1) % 24 < 12 else 'PM'}"
    span = lambda parts: f"{clock(parts[-1][0] if len(parts) > 1 else parts[0][0])} – {end(parts[0][1] if len(parts) > 1 else parts[0][1])}"
    DAYPARTS = [[n, span(tod[k])] for k, n in enumerate(["Morning", "Day", "Night"])]

    out = {"DX": DX, "DATA": DATA, "MV": MV, "EDGES": EDGES, "SPR": SPR, "IM": IM, "PL": PL,
           "NAMEKEY": {e["n"]: e["k"] for e in DX}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in DX},
           "ITEMS": ITEMS, "ITCATS": C.ITCATS, "ITIMG": [], "DAYPARTS": DAYPARTS, "REGION": "", "KINDL": C.KINDL,
           "METHODS": C.METHODS, "ROAM": ROAM, "maps": maps, "rows": rows, "landmark": landmark, "labels": labels,
           "statics": statics, "gifts": gifts, "hidden": hidden, "table": table, "timed": timed, "fruit": fruit, "fights": fights}
    if atlas:
        out["ATLASDATA"], out["ATLASIMGS"] = build_atlas(r, maps, draw, rows, landmark, kanto_from, labels, hidden, gifts,
                                                         statics, fights, fruit, fruit_item, ikey, name_of)
    return out


@functools.lru_cache(maxsize=None)
def map_ids():
    """{pret's map constant: (group, number)}."""
    out, g, n = {}, 0, 0
    for l in C.lines("constants/map_constants.asm"):
        if re.match(r"\s*newgroup\b", l):
            g, n = g + 1, 0
        m = re.match(r"\s*map_const\s+(\w+)", l)
        if m:
            n += 1
            out[m.group(1)] = (g, n)
    return out


# ---------- trainers ----------

def parties(r, cls):
    """[(party name, [(team label or None, [(level, species)])])] of trainer class cls, as the ROM's reader reads them."""
    o, size, bank, _ = r.groups
    d = r.d
    p = off(bank, r.u16(o + 2 * (cls - 1))) if size == 2 else off(d[o + 3 * (cls - 1)], r.u16(o + 3 * (cls - 1) + 1))
    nxt = sorted({off(bank, r.u16(o + 2 * k)) if size == 2 else off(d[o + 3 * k], r.u16(o + 3 * k + 1)) for k in range(r.groups[3])} | {len(d)})
    end = next(x for x in nxt if x > p)
    out = []
    while p < end and d[p] != 0xFF and len(out) < 64:
        name = r.string(p)
        q = d.index(0x50, p) + 1
        kind, q = d[q], q + 1

        def mons(q, kind):
            team = []
            while d[q] not in (0xFF, 0xFE) and len(team) < 6:
                team.append((d[q], d[q + 1]))
                if r.party_format == "clear":  # an item, a nickname, moves
                    q += 2 + (kind >> 2 & 1)
                    if kind & 8:
                        q = d.index(0x50, q) + 1
                    q += 4 * (kind >> 4 & 1)
                else:  # TRAINERTYPE_*: bit 1 an item, bit 0 moves
                    q += 2 + (kind >> 1 & 1) + 4 * (kind & 1)
            return team, q
        teams = []
        if r.party_format == "clear" and kind & 2:
            while True:
                team, q = mons(q + 1, d[q])
                teams.append(team)
                if d[q] == 0xFF or len(teams) > 16:
                    break
                q += 1
        else:
            team, q = mons(q, kind)
            teams.append(team)
        out.append((name, teams))
        p = d.index(0xFF, p) + 1 if r.party_format == "clear" else q + 1  # Crystal Clear's reader skips to the next $FF
    return out


def badge_teams(teams, name_of):
    """A trainer whose team goes by your badges (the team for 0-15 of them; 16 fight the last): the axis and its
    variants as the app's team picker takes them, one per run of badge counts that meet the same team."""
    spans = []
    for b in range(17):
        t = teams[min(b, len(teams) - 1, 15)]
        if spans and spans[-1][1] == t:
            spans[-1][0].append(b)
        else:
            spans.append([[b], t])
    lbl = lambda bs: (f"{bs[0]}–{bs[-1]} badges" if len(bs) > 1 else f"{bs[0]} badge" + ("" if bs[0] == 1 else "s"))
    labels = [lbl(bs) for bs, _ in spans]
    mons = lambda t: [[name_of.get(sp, "?"), lv] for lv, sp in t]
    return {"mons": mons(spans[0][1]), "teams": [[labels[k], mons(t), [k]] for k, (_, t) in enumerate(spans)],
            "axes": [["Badges", labels]]}


# ---------- the Atlas ----------

def build_atlas(r, maps, draw, rows, landmark, kanto_from, labels, hidden, gifts, statics, fights, fruit, fruit_item, ikey, name_of):
    """(ATLASDATA, ATLASIMGS) as import_cl.atlas makes them: every map drawn by day by import_gbcatlas's reader, towns
    and routes placed on a Johto and a Kanto overview by the connections both maps make, and pins (warps, items,
    hidden items, fruit trees, trainers with parties and portraits, gifts and one-time battles)."""
    d, w = r.d, r.where
    keep = sorted(maps)
    ids = {c: i for i, c in enumerate(keep)}
    title = lambda c: landmark[maps[c]["lm"]] + (" · " + labels[c] if labels[c] else "")
    at = lambda x, y: [x * STEP + STEP // 2, y * STEP + STEP // 2]
    class_names = [Y.proper(x) for x in r.strings(w["TrainerClassNames"], r.groups[3])]
    trainers, portraits, portrait_of, trainer_of, party_cache = [], [], {}, {}, {}

    def trainer(cls, tid):
        if not 0 < cls <= r.groups[3]:
            return None
        if cls not in party_cache:
            party_cache[cls] = parties(r, cls)
        ps = party_cache[cls]
        if not 0 < tid <= len(ps):
            return None
        if (cls, tid) not in trainer_of:
            if cls not in portrait_of:
                o = w["TrainerPicPointers"] + 3 * (cls - 1)
                light, dark = colours(r, w["TrainerPalettes"] + 4 * cls, 2)
                portraits.append(png64(pic(r, off(r.pic_bank(d[o]), r.u16(o + 1)), 7), light, dark))
                portrait_of[cls] = len(portraits) - 1
            name, teams = ps[tid - 1]
            t = badge_teams(teams, name_of) if len(teams) > 1 else {"mons": [[name_of.get(sp, "?"), lv] for lv, sp in teams[0]]}
            trainers.append({**t, "pic": portrait_of[cls]})
            trainer_of[(cls, tid)] = (f"{class_names[cls - 1]} {Y.proper(name)}".strip(), len(trainers) - 1)
        return trainer_of[(cls, tid)]

    pin_count, out_maps = {}, []
    for c in keep:
        m, pins = maps[c], []

        def item(x, y, i, how, note="", flag=None):
            if i in ikey:  # a hidden item's event flag, set once it's picked up (the app's item finder)
                pins.append(["item", *at(x, y), ikey[i]["k"], [], how, note] + ([flag] if flag is not None else []))
        for x, y, n, dest in m["warps"]:
            if dest not in ids:
                continue
            px, py = at(x, y)
            if any(p[0] == "warp" and p[4][0] == ids[dest] and abs(p[1] - px) + abs(p[2] - py) <= 2 * STEP for p in pins):
                continue  # a two-tile doorway is one entrance
            tw = maps[dest]["warps"]
            pins.append(["warp", px, py, title(dest), [ids[dest]] + (at(*tw[n - 1][:2]) if 0 < n <= len(tw) else []), "Entrance"])
        for x, y, kind, s_ in m["objects"]:
            if kind == 1:
                item(x, y, d[s_], "g", f"×{d[s_ + 1]}" if d[s_ + 1] > 1 else "")
            elif kind == 2:  # OBJECTTYPE_TRAINER: the trainer header's flag, class, id
                t = trainer(d[s_ + 2], d[s_ + 3])
                if t:
                    pins.append(["trainer", *at(x, y), t[0], [], "Trainer battle", t[1]])
        for x, y, i, flag in hidden.get(c, []):
            item(x, y, i, "h", flag=flag)
        for mc, x, y, t in fruit:
            if mc == c and x is not None:
                item(x, y, fruit_item(t), "b")
        for mc, x, y, i, q in gifts:
            if mc == c and x is not None:
                item(x, y, i, "n", f"×{q}" if q > 1 else "")
        fought = {}
        for mc, x, y, cls, tid in fights:  # a script's battles: the first team written (a leader's first, then rematches)
            if mc == c and x is not None:
                fought.setdefault((x, y), []).append((cls, tid))
        for (x, y), fs in fought.items():
            fs = list(dict.fromkeys(fs))
            t = trainer(*fs[0])
            if t:
                pins.append(["trainer", *at(x, y), t[0], [], "Trainer battle" + (f" · first of {len(fs)} teams" if len(fs) > 1 else ""), t[1]])
        for mc, x, y, sp, lv, note in statics:
            if mc == c and x is not None:
                pins.append(["pokemon", *at(x, y), name_of[sp], [], f"{note} · Lv. {lv}" if lv else f"{note} · Lv. 5 × (badges + 1), at most 50"])
        for p in pins:
            pin_count[p[0]] = pin_count.get(p[0], 0) + 1
        e = {"id": ids[c], "key": f"{c[0]}.{c[1]}", "name": landmark[m["lm"]], "w": m["w"] * BLOCK, "h": m["h"] * BLOCK,
             "crop": [0, 0], "part": 0, "links": [[dr, title(t), [ids[t]]] for dr, t, _ in m["conns"] if t in ids],
             "wl": 1 if c in rows else 0, "pins": pins, "im": ids[c]}
        if labels[c]:
            e["roomLabel"] = labels[c]
        out_maps.append(e)
    for e, c in zip(out_maps, keep):
        if e["wl"] and sum(1 for x in out_maps if x["name"] == e["name"] and x["wl"]) > 1:
            e["ws"] = list(dict.fromkeys(x["sub"] for x in rows[c]))

    # the overviews: towns and routes placed by the connections both maps make (import_gbcatlas.read's way)
    outdoor = lambda c: maps[c]["env"] in (1, 2)
    region = lambda c: "Kanto" if maps[c]["lm"] >= kanto_from else "Johto"
    back = {"North": "South", "South": "North", "West": "East", "East": "West"}
    edges = {}
    for c in keep:
        if not outdoor(c):
            continue
        for dr, t, o in maps[c]["conns"]:
            if t in ids and outdoor(t) and any(d2 == back[dr] and t2 == c for d2, t2, _ in maps[t]["conns"]):
                dx, dy = {"North": (o, -maps[t]["h"]), "South": (o, maps[c]["h"]), "West": (-maps[t]["w"], o), "East": (maps[c]["w"], o)}[dr]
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
        shift = (box[rg][0] - x0, box[rg][3] + 8 - y0) if rg in box else (-x0, -y0)  # an island: below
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
    print(f"  atlas: {len(out_maps)} maps ({sum(1 for e in out_maps if 'world' in e)} on overviews: "
          f"{', '.join(sorted({e['region'] for e in out_maps if 'region' in e}))}), pins {pin_count}, {len(trainers)} trainers, "
          f"{len(portraits)} portraits, {sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures")
    return {"maps": out_maps, "trainers": trainers, "portraits": portraits, "other": [e["id"] for e in out_maps if e["id"] not in reached]}, imgs


# ---------- checks ----------

def rows_of(c, name, sub=""):
    return [x for x in next(a for a in c["DATA"] if a["name"] == name)["rows"] if x["sub"] == sub]


def check_common(c):
    """What every pack must hold: each wild table's rates sum to 100, item pins name real items, one picture per map."""
    for a in c["DATA"]:
        for x in a["rows"]:
            if x["m"] == "Static":
                continue
            for t in ([g for _, g in x["g"]] if "g" in x else [x["d"]]):
                for tt in ([y for _, y in t["fish"]] if isinstance(t, dict) else [t]):
                    assert abs(sum(e[1] for e in tt) - 100) < 0.6, (a["name"], x)
    keys = {i["k"] for i in c["ITEMS"]}
    if "ATLASDATA" in c:
        assert all(p[3] in keys for m in c["ATLASDATA"]["maps"] for p in m["pins"] if p[0] == "item")
        assert len(c["ATLASIMGS"]) == len(c["ATLASDATA"]["maps"]) and not c["PL"] or len(c["PL"]) == len(c["DX"])
        return {(m["name"], m.get("roomLabel")): m for m in c["ATLASDATA"]["maps"]}


def check_crystalclear(r, c):
    """Facts read by hand from the Crystal Clear ROM (SHA-1 84d5c492...) with xxd, offsets as locate() found them."""
    dx, items = {e["k"]: e for e in c["DX"]}, {i["k"]: i for i in c["ITEMS"]}
    assert len(c["DX"]) == 251 and r.special_from == 0x14
    # BaseData 14:5698 + 32 * 24 = 14:5998: 19 23 37 1e 5a 32 28 17 17 be 52 00 ad: Pikachu, 35 55 30 90 50 40 (hp atk
    # def spd sat sdf), Electric, catch 190, exp 82, items none and Berry
    pika = dx["pikachu"]
    assert pika["s"] == [35, 55, 30, 50, 40, 90] and pika["t"] == ["electric"] and pika["ca"] == 190 and pika["ex"] == 82, pika
    assert pika["hi"] == [["Berry", 2, ""]], pika["hi"]
    # 14:5d18 (Persian, 0x51d18): items 00 / $93: the second, Amulet Coin (Crystal's has none)
    assert dx["persian"]["hi"] == [["Amulet Coin", 2, ""]], dx["persian"].get("hi")
    # EvosAttacksPointers 10:4d0e, Pikachu's -> 10:5111: 02 17 1a 00 | 01 54 01 2d 06 27 08 56 0b 62 ...: Thunderstone
    # -> Raichu; level 11 Quick Attack ($62)
    assert {"a": "pikachu", "b": "raichu", "t": "Use Thunderstone", "mg": 0} in c["EDGES"]
    assert [11, "m97"] in pika["lv"] and c["MV"]["m97"]["n"] == "Quick Attack", pika["lv"]
    # Eevee's (species 133): 02 18 86 02 17 87 02 16 88 ...: Water Stone first here (Crystal: Thunderstone)
    assert [x["b"] for x in c["EDGES"] if x["a"] == "eevee"][:3] == ["vaporeon", "jolteon", "flareon"]
    # Moves 10:4166 + 7 * 84 = 10:43b2: 55 06 5f 17 ff 0f 19: Thunderbolt, 95 power, Electric ($17), 100%, 15 PP, 10%
    tb = c["MV"]["m84"]
    assert (tb["n"], tb["p"], tb["t"], tb["k"], tb["a"], tb["pp"]) == ("Thunderbolt", "95", "electric", "s", "100", 15), tb
    # TMHMMoves 04:4f8f: df 1d ae ...: TM01 DynamicPunch ($df), TM02 Headbutt ($1d)
    assert items["tm01"]["n"] == "TM01 Dynamicpunch" and items["tm02"]["n"] == "TM02 Headbutt", (items["tm01"], items["tm02"])
    # JohtoGrassWildMons 11:5db4: 03 02 | 05 05 05 | 03 13 04 13 05 13 03 45 06 13 05 13 05 13 | (day the same) |
    # 03 5c 04 5c 03 13 05 45 06 5c 05 13 05 c6 (Sprout Tower's first map); slots 11:5be7 30 30 20 10 5 4 1 %:
    # Rattata 30+30+20+5+4+1 = 90% L3-6, Bellsprout 10%; night Gastly 30+30+5 = 65%, Rattata 20+4 = 24%, Murkrow 1%
    st = rows_of(c, "Sprout Tower", "Part 1")[0]
    assert st["m"] == "Walk" and st["g"] == [[["Morning", "Day"], [["Rattata", 90, "L3-6"], ["Bellsprout", 10, "L3"]]],
                                             [["Night"], [["Gastly", 65, "L3-6"], ["Rattata", 24, "L3-5"], ["Bellsprout", 10, "L5"], ["Murkrow", 1, "L5"]]]], st
    # JohtoWaterWildMons 11:6b1c: 03 16 | 05 | 0d c2 0d 76 14 c3 (Ruins of Alph); slots 11:5bf5 60 30 10 %, +0-4 levels
    surf = next(x for x in rows_of(c, "Ruins of Alph") if x["m"] == "Surf")
    assert surf["d"] == [["Wooper", 60, "L13-17"], ["Goldeen", 30, "L13-17"], ["Quagsire", 10, "L20-24"]], surf
    # FishGroups 11:7d25, group 1 (Shore, Olivine City's): old rod 11:7d7f 4b 81 06 5a 62 08 64 00 00: Magikarp to 75%,
    # Krabby to 90%, TimeFishGroups 11:7f1b entry 0 (de 08 78 08: Corsola by day, Staryu by night, L8) to 100;
    # super rod 11:7d91 3c 62 17 5a 63 1c 64 00 02: Krabby 60%, Kingler 30%, entry 2 (de 1c 79 1c) 10%; +0-4 levels
    fish = next(x for x in rows_of(c, "Olivine City") if x["m"] == "Fish")["g"]
    assert fish[0][1]["fish"][0] == ["OLD ROD", [["Magikarp", 75, "L6-10"], ["Krabby", 15, "L8-12"], ["Corsola", 10, "L8-12"]]], fish
    assert fish[1][1]["fish"][2] == ["SUPER ROD", [["Krabby", 60, "L23-27"], ["Kingler", 30, "L28-32"], ["Starmie", 10, "L28-32"]]], fish
    # TreeMonMaps 11:7ac8: 18 04 01: New Bark Town, set 1 -> TreeMons 11:7aa4 entry 0 (GetTreeMons' dec a) -> 11:791e:
    # 14 be 0b 14 7f 0b 0f d6 0b ...: Aipom 20% L11, Pinsir 20% L11, Heracross 15% L11 ...
    hb = next(x for x in rows_of(c, "New Bark Town") if x["m"] == "Headbutt")["d"]
    assert hb[:3] == [["Aipom", 20, "L11"], ["Pinsir", 20, "L11"], ["Heracross", 15, "L11"]] and len(hb) == 8, hb
    # RockMonMaps 11:7b31: 16 04 0a: Cianwood City, set 10 -> 11:7a02: 23 62 08 1e 78 0b ...: Krabby 35% L8, Staryu 30% L11
    rs = next(x for x in rows_of(c, "Cianwood City") if x["m"] == "Rock Smash")["d"]
    assert rs[:2] == [["Krabby", 35, "L8"], ["Staryu", 30, "L11"]], rs
    # ContestMons 11:5d58: 0a 0a 04 06 0a 0d 04 06 ...: Caterpie 10% L4-6, Weedle 10% L4-6
    bc = next(x for a in c["DATA"] for x in a["rows"] if x["m"] == "Bug Contest")["d"]
    assert bc[:2] == [["Caterpie", 10, "L4-6"], ["Weedle", 10, "L4-6"]], bc
    # Suicune: Cianwood City's script 0x171aa8: 5d f5 28 5f: loadwildmon SUICUNE, 40 / startbattle
    assert ["Suicune", "L40", "One-time battle"] in next(x for x in rows_of(c, "Cianwood City") if x["m"] == "Static")["d"]
    # Snorlax by Vermilion City: 0x1169cb 5d 8f 32 01 7c 9d 52 b8 46 00 00 00 5f: loadwildmon SNORLAX, 50, farscall
    # 7c:529d (callasm 7c:52a6: wCurPartyLevel = 5 x (badges + 1), at most 50), moves Strength, startbattle
    assert any(x[0] == "Snorlax" and x[1] == "L5-50" for x in next(x for x in rows_of(c, "Vermilion City") if x["m"] == "Static")["d"])
    # roamers: ld a, $97 / ld [wRoamMon3Species]: Mew at 40, on RoamMaps3 69:62a0
    assert c["ROAM"]["mew"].startswith("Roams Routes") and "Lv. 40" in c["ROAM"]["mew"], c["ROAM"]
    # Route 30 (map 26:1) objects: an item ball at x 8, y 35 (script 67:716c: 09 01, Antidote), a hidden item at x 8,
    # y 6 (67:7172: a4 00 12, Potion)
    r30 = next(i for i, a in enumerate(c["DATA"]) if a["name"] == "Route 30")
    assert ["Route 30", r30, "g", ""] in items["antidote"]["loc"] and ["Route 30", r30, "h", ""] in items["potion"]["loc"]
    atlas = check_common(c)
    pins = atlas[("Route 30", None)]["pins"]
    assert ["item", 8 * 16 + 8, 35 * 16 + 8, "antidote", [], "g", ""] in pins and ["item", 8 * 16 + 8, 6 * 16 + 8, "potion", [], "h", ""] in [p[:7] for p in pins]  # its flag after
    # Route 30's trainer at x 2, y 28: trainer header a9 05 15 01: class $15 (Youngster), party 1: TrainerGroups 0e:4416
    # entry $14 -> 13:63b2: "JOEY@" 02 | 00 03 13 fe | 00 07 13 fe ...: a team per badge count, Rattata L3 with none
    t = next(p for p in pins if p[0] == "trainer" and p[1:3] == [2 * 16 + 8, 28 * 16 + 8])
    joey = c["ATLASDATA"]["trainers"][t[6]]
    assert t[3] == "Youngster Joey" and joey["mons"] == [["Rattata", 3]] and joey["axes"][0][0] == "Badges", (t, joey)
    assert joey["teams"][-1][1] == [["Rattata", 100]], joey["teams"]
    # New Bark Town's header 25:515c: ... 03 | 18 03 1b d0 30 c8 09 1e 00 3b 42 c8: west to Route 29 (24:3), y 0: level
    nbt, r29 = atlas[("New Bark Town", None)], atlas[("Route 29", None)]
    assert r29["world"][0] + r29["w"] == nbt["world"][0] and r29["world"][1] == nbt["world"][1], (r29["world"], nbt["world"])
    print("  checks passed")


def src_rows(rel, macro):
    """The arguments of every `macro` line in a pret file, comments dropped."""
    out = []
    for l in open(os.path.join(PRET, rel), encoding="utf-8"):
        m = re.match(rf"\s*{macro}\s+(.*)", l.split(";")[0])
        if m:
            out.append([x.strip() for x in m.group(1).split(",")])
    return out


def check_vanilla(r, c):
    """The same reader on pret's build of Crystal gives pret's addresses and data: every table where the .sym has it,
    every base stat entry, move, wild grass and water table, learnset and evolution as the source has them, and a
    decoded front picture equal to pret's PNG."""
    _, sym, _, _ = pret()
    for name, x in r.where.items():
        assert x == sym[name], (name, hex(x), hex(sym[name]))
    mon = C.consts("constants/pokemon_constants.asm")
    dx = {e["no"]: e for e in c["DX"]}
    tname = lambda t: {"PSYCHIC_TYPE": "psychic", "CURSE_TYPE": "???"}.get(t, t.lower())
    for f in sorted(os.listdir(os.path.join(PRET, "data", "pokemon", "base_stats"))):
        db = src_rows(f"data/pokemon/base_stats/{f}", "db")
        e = dx[mon[db[0][0]]]
        hp, atk, df, spd, sat, sdf = (int(x) for x in db[1])
        assert e["s"] == [hp, atk, df, sat, sdf, spd] and e["ca"] == int(db[3][0]) and e["ex"] == int(db[4][0]), (f, e["s"])
        assert e["t"] == list(dict.fromkeys(tname(x) for x in db[2])), (f, e["t"])
    moves = src_rows("data/moves/moves.asm", "move")
    for i, (_, _, power, mtype, acc, pp, _) in enumerate(moves):
        m = c["MV"][f"m{i}"]
        assert (m["p"], m["t"], m["a"], m["pp"]) == ("—" if int(power) <= 1 else power, tname(mtype), acc, int(pp)), (i, m)
    ids, compared = map_ids(), 0
    for part in ("johto", "kanto"):
        for kind, n_slots, cuts in (("grass", 7, [30, 30, 20, 10, 5, 4, 1]), ("water", 3, [60, 30, 10])):
            cur = None
            for l in open(os.path.join(PRET, "data", "wild", f"{part}_{kind}.asm"), encoding="utf-8"):
                l = l.split(";")[0]
                m = re.match(r"\s*def_(?:grass|water)_wildmons\s+(\w+)", l)
                if m:
                    cur = (ids[m.group(1)], [])
                    continue
                m = re.match(r"\s*db\s+(\d+),\s*(\w+)\s*$", l)
                if cur and m:
                    cur[1].append((mon[m.group(2)], int(m.group(1))))
                if cur and re.match(r"\s*end_(?:grass|water)_wildmons", l):
                    mc, es = cur
                    if kind == "grass":
                        want = c["timed"]([c["table"]([(sp, p, (lv, lv)) for (sp, lv), p in zip(es[7 * k:7 * k + 7], cuts)]) for k in range(3)])
                        got = next(x for x in c["rows"][mc] if x["m"] == "Walk")["g"]
                    else:
                        want = c["table"]([(sp, p, (lv, lv + 4)) for (sp, lv), p in zip(es, cuts)])
                        got = next(x for x in c["rows"][mc] if x["m"] == "Surf")["d"]
                    assert got == want, (mc, got, want)
                    compared, cur = compared + 1, None
    assert compared > 150, compared
    evo_src, label = {}, None
    for l in open(os.path.join(PRET, "data", "pokemon", "evos_attacks.asm"), encoding="utf-8"):
        m = re.match(r"(\w+)EvosAttacks:", l)
        if m:
            label = m.group(1).lower()
            evo_src[label] = []
        elif label and re.match(r"\s*db\s", l):
            evo_src[label].append([x.strip() for x in l.split(";")[0].split("db", 1)[1].split(",")])
    move_c = C.consts("constants/move_constants.asm")
    for e in c["DX"]:
        src_ = evo_src[re.sub(r"[^a-z0-9]", "", e["k"].replace("nidoran_f", "nidoranf").replace("nidoran_m", "nidoranm"))]
        k = src_.index(["0"])
        assert [x["b"] for x in c["EDGES"] if x["a"] == e["k"]] == [x[-1].lower() for x in src_[:k]], e["k"]
        assert e["lv"] == [[int(x[0]), f"m{move_c[x[1]] - 1}"] for x in src_[k + 1:-1]], e["k"]
    pika = next(e for e in c["DX"] if e["k"] == "pikachu")
    o = r.where["PokemonPicPointers"] + 6 * 24
    front = pic(r, off(r.pic_bank(r.d[o]), r.u16(o + 1)), r.d[r.where["BaseData"] + 32 * 24 + 17] & 15)  # 5 x 5 tiles
    w, h, want = Y.shades(os.path.join(PRET, "gfx", "pokemon", "pikachu", "front.png"))  # its frames, one under another
    assert front == want[:w], "Pikachu's front isn't pret's"
    assert pika["s"] == [35, 55, 30, 50, 40, 90]
    print(f"  vanilla checks passed (every table at pret's address, 251 base stats, {len(moves)} moves, {compared} wild "
          f"tables, learnsets and evolutions equal to pret's, Pikachu's front picture)")


def main(args):
    if len(args) != 1 or args[0] not in HACKS:
        sys.exit(__doc__)
    hack = HACKS[args[0]]
    path = hack.get("path") or os.path.join(ROMS, args[0] + ".gbc")
    r = Rom(path)
    sha = hashlib.sha1(r.d).hexdigest()
    if hack["sha1"] and sha != hack["sha1"]:
        print(f"warning: {path} is not the ROM this was checked against (SHA-1 {sha})")
    print(f"{path}: {r.d[0x134:0x143].decode('ascii', 'replace').strip(chr(0))}, {len(r.d) // 1024} KB")
    if "slug" not in hack:
        check_vanilla(r, build(r, atlas=False))
        return
    c = build(r)
    globals()["check_" + args[0]](r, c)
    c.update({"HACKNAME": hack["name"], "CREDIT": hack["credit"], "PACKDATE": hack["date"], "PACKREV": hack.get("rev", 0)})
    import_romdocs.import_guide(hack["slug"], {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    print(f"{len(c['DX'])} Pokémon, {len(c['DATA'])} areas with {sum(len(a['rows']) for a in c['DATA'])} encounter tables, "
          f"{len(c['ITEMS'])} items ({locs} with places), {len(c['SPR'])} sprite sets, {len(c['MV'])} moves, "
          f"{len(c['EDGES'])} evolutions, {len(c['ATLASDATA']['maps'])} Atlas maps, {len(c['ATLASDATA']['trainers'])} trainers")


if __name__ == "__main__":
    main(sys.argv[1:])
