#!/usr/bin/env python3
"""Builds a guide pack from a pokeemerald-expansion hack by reading the ROM itself.

  python3 tools/import_exrom.py imperium      # data-src/roms/imperium.gba -> data-src/packs/emerald-imperium/
  python3 -I tools/make_pack.py data-src/packs/emerald-imperium data-src/packs-out

pokeemerald-expansion (github.com/rh-hideout/pokeemerald-expansion) is a rebuilt Emerald: every table sits wherever
the hack's build put it and has its own structs. Its ROM header says which version built it: "RHHEXP" at 0x1FC (or
0x204), then major, minor and patch (rom_header_rhh.c). The tables are found from that and from Game Freak's header,
which expansion repointed at its own tables (rom_header_gf.c: gSpeciesInfo at 0x1BC, gItemsInfo at 0x1C8,
gMovesInfo at 0x1CC), then checked by their content; the rest (wild headers, trainers, map groups, map section
names) by their shape. Each struct below is as that version's source has it (include/pokemon.h, item.h, data.h,
wild_encounter.h); a hack's own config changes a record's size (gender differences, footprints, overworld Pokémon),
so sizes and the pointers after the fixed part of a species are measured on the ROM (layout()).

Then it builds what tools/import_frrom.py builds for a FireRed or Emerald binary hack (DX, DATA, MV, ITEMS...) and
draws the Atlas with its build_atlas, and hands both to import_romdocs.import_guide. HACKS lists the hacks it
knows, each checked in its check_<name>().
"""
import array, base64, functools, hashlib, os, re, struct, sys

import import_frrom as F
import import_romatlas as A
import import_romdocs

ROOT, ROMS = F.ROOT, F.ROMS
HACKS = {
    "imperium": {"slug": "emerald-imperium", "name": "Emerald Imperium", "sha1": "1d20091c4d936f5eb122db8780554dd0829ffb63",
                 "credit": "Pokédex, encounters, items, maps and sprites read from the Emerald Imperium ROM (by Yakkie), "
                           "using pokeemerald-expansion 1.10's source for its formats.",
                 "date": "2026-12-03", "region": "Hoenn", "rev": 2},  # rev 1: no Mega-to-Mega links, no empty TMs; 2: item balls
    "valiant": {"slug": "valiant", "name": "Pokémon Valiant", "sha1": "4153c9741076810b8e2ff9673bd18b1580c747fe",
                "credit": "Pokédex, encounters, items, maps and sprites read from the Pokémon Valiant ROM (by Shahar), "
                          "using pokeemerald-expansion 1.16's source for its formats.",
                "date": "2026-12-04", "region": "Lavan", "sections": (210, 0x10000), "rev": 1},  # rev 1: item balls, hidden items
    "heartandsoul": {"slug": "heart-and-soul", "name": "Pokémon Heart & Soul", "sha1": "79ee6df0869c1773c8c6a5f764afc1f8d833d8bb",
                     "credit": "Pokédex, encounters, items, maps and sprites read from the Pokémon Heart & Soul ROM (by "
                               "lildill01 and the PokemonHnS team), using pokeemerald-expansion 1.15's source for its formats.",
                     "date": "2026-12-04", "rev": 1, "region": "Johto", "regions": [("Kanto", [(19, 63)]), ("Alola", [(9, 19)])]},  # rev 1: hidden items
    # a run strings its maps together at random and fills them anew: no wild tables, its maps as pages (rogue_pages())
    "emeraldrogue": {"slug": "emerald-rogue", "name": "Emerald Rogue", "sha1": "7600af1fe08444c850c3c1227fd7dfd81336ae8e",
                     "credit": "Pokédex and items read from the Emerald Rogue ROM (v2.2.1a, by Pokabbie), using its source "
                               "(github.com/Pokabbie/pokeemerald-rogue, on pokeemerald-expansion 1.7.4) for its formats.",
                     "date": "2026-12-04", "pages": True, "rev": 3},  # rev 1: map section names (Magnezone's New Mauville); 2: Atlas; 3: its run
}
# include/constants/pokemon.h: TYPE_NONE 0, TYPE_NORMAL 1 ... TYPE_MYSTERY 10 ... TYPE_FAIRY 19, TYPE_STELLAR 20
TYPES = ["none", "normal", "fighting", "flying", "poison", "ground", "rock", "bug", "ghost", "steel", "???", "fire", "water",
         "grass", "electric", "psychic", "ice", "dragon", "dark", "fairy", "stellar"]
# to 1.7: Game Freak's numbers, TYPE_NORMAL 0 ... TYPE_MYSTERY 9 ... TYPE_FAIRY 18 (TYPE_NONE 255)
TYPES_OLD = TYPES[1:20]
# 1.10's enum EvolutionMethods (EVO_NONE 0 ...): {p} the parameter, {item} / {move} / {species} / {type} / {mapsec} it names
EVOS_110 = [None, "Level up with high friendship", "Level up with high friendship (day)", "Level up with high friendship (night)",
            "Lv. {p}", "Trade", "Trade holding {item}", "Use {item}", "Lv. {p} with Attack higher than Defense",
            "Lv. {p} with Attack equal to Defense", "Lv. {p} with Attack lower than Defense", "Lv. {p} (by its personality)",
            "Lv. {p} (by its personality)", "Lv. {p}", "Lv. {p}, with a free party slot and a Poké Ball", "Level up with high Beauty",
            "Lv. {p} (female)", "Lv. {p} (male)", "Lv. {p} at night", "Lv. {p} during the day", "Lv. {p} at dusk",
            "Level up holding {item} during the day", "Level up holding {item} at night", "Level up knowing {move}",
            "Level up with high friendship, knowing a {type}-type move", "Level up in {mapsec}", "Use {item} (male)",
            "Use {item} (female)", "Lv. {p} in the rain", "Level up with {species} in the party",
            "Lv. {p} with a Dark-type Pokémon in the party", "Trade for {species}", "Level up in a special place",
            "Lv. {p} with a high-key nature", "Lv. {p} with a low-key nature", "Land {p} critical hits in one battle",
            "Take damage, then walk to a special place", "Train at the Tower of Darkness", "Train at the Tower of Waters",
            "Use {item} at night", "Use {item} during the day", "Level up holding {item}", "Lv. {p} in fog",
            "Level up knowing {move} (by its personality)", "Level up knowing {move} (by its personality)",
            "Lv. {p} (by its personality)", "Lv. {p} (by its personality)", "Use {move} 20 times, then level up",
            "Take {p} recoil damage, then level up (male)", "Take {p} recoil damage, then level up (female)",
            "Level up with 999 {item} in the bag", "Defeat 3 Bisharp holding {item}, then level up",
            "Walk {p} steps, then level up"]
# Emerald Rogue's (its include/constants/pokemon.h): 1.10's to 46, then its own
EVOS_ROGUE = EVOS_110[:47] + ["Lv. {p} (by its personality)", "Lv. {p} (by its personality)", "Lv. 30 with a {nature} nature",
                              "Level up holding {item}", "Level up knowing a {type}-type move"]
NATURES = ["Hardy", "Lonely", "Brave", "Adamant", "Naughty", "Bold", "Docile", "Relaxed", "Impish", "Lax", "Timid", "Hasty", "Serious",
           "Jolly", "Naive", "Modest", "Mild", "Quiet", "Bashful", "Rash", "Calm", "Gentle", "Sassy", "Careful", "Quirky"]
# 1.15's and 1.16's methods, and the conditions (enum EvolutionConditions) each can carry: {a} {b} {c} its arguments
EVOS_115 = [None, "Lv. {p}", "Trade", "Use {item}", "Lv. {p}, with a free party slot and a Poké Ball", "In a special place",
            "Lv. {p} in battle", "After a battle", "Spin around"]
CONDS_115 = ["{gender}", "{time}", "not {time}", "with high friendship", "with Attack higher than Defense",
             "with Attack equal to Defense", "with Attack lower than Defense", "holding {item}", "(by its personality)",
             "(by its personality)", "(by its personality)", "with high Beauty", "with high Coolness", "with high Smartness",
             "with high Toughness", "with high Cuteness", "with {species} in the party", "in a special place", "in {mapsec}",
             "knowing {move}", "for {species}", "with a {type}-type Pokémon in the party", "in special weather",
             "knowing a {type}-type move", "with a special nature", "with a high-key nature", "with a low-key nature",
             "after taking {a} recoil damage", "after losing {a} HP", "after {a} critical hits in one battle",
             "after using {move} {b} times", "after defeating {b} {species} holding {item}", "(by its personality)",
             "(by its personality)", "(by its personality)", "after walking {a} steps", "with {b} {item} in the bag",
             "in a special region", "outside a special region"]
TIMES = ["Morning", "Day", "Evening", "Night"]  # include/constants/rtc.h: TIME_MORNING 0 ... TIME_NIGHT 3
# every script command's length (asm/macros/event.inc), 0 for one whose length varies (dynmultichoice) or that the
# reader doesn't know: FireRed's (import_frrom) to 0xD2, then Emerald's and expansion's
SCRIPT_LEN = bytearray(F.SCRIPT_LEN[:0xD3]) + bytes([3, 1, 3, 1, 8, 1, 1, 1, 5, 2, 4, 4, 5, 8, 4, 6, 0, 7])
SCRIPT_LEN[0xAA], SCRIPT_LEN[0xB6] = 10, 11  # createvobject's graphics id, setwildbattle's second Pokémon


def tidy_name(s):
    """A name in capitals (Heart and Soul writes "POKé BALL") as a guide writes it, "of" and "the" inside it small
    ("Cave of Origin"); one already in mixed case stays."""
    return re.sub(r"(?<=\S) (Of|The|And) ", lambda m: " " + m.group(1).lower() + " ", F.tidy(s)) if re.search(r"[A-Z]{2}", s) else s


class Rom(A.Rom):
    game = "e"
    new_battle = False

    def __init__(self, path):
        self.d = open(path, "rb").read()
        self.at = {}
        h = next((o for o in (0x1FC, 0x204) if self.d[o:o + 6] == b"RHHEXP"), None)
        assert h is not None, f"{path}: no RHHEXP header, not built on pokeemerald-expansion"
        self.version, self.rhh = tuple(self.d[h + 6:h + 9]), h
        # shortcut: 1.7's formats (moves apart from their names, items with their names inline) read on Emerald Rogue's
        # 1.7.4 only; 1.8 and 1.9 are neither, add them when a hack on one comes
        self.old = self.version < (1, 8, 0)
        self.new = self.version >= (1, 11, 0)  # struct Evolution's params, wild tables by time of day, ItemInfo's name pointer
        self.new_battle = self.version >= (1, 11, 0)  # the long trainerbattle (asm/macros/event.inc)
        self.nmoves, self.nspecies, self.nabilities = struct.unpack_from("<HHH", self.d, h + 10) if self.version >= (1, 9, 0) else (0, 0, 0)
        self.at["abilities"] = self.ptr(h + 16) if self.version >= (1, 9, 0) else None
        self.at["species_info"], self.at["items"], self.at["moves"] = self.ptr(0x1BC), self.ptr(0x1C8), self.ptr(0x1CC)

    def walk(self, start, limit=3000):
        """import_frrom.walk with expansion's commands (asm/macros/event.inc): Emerald's after FireRed's 0xD3, a
        2-byte graphics id in createvobject, two Pokémon in setwildbattle, the long trainerbattle from 1.11; givemon is
        callnative ScrCmd_createmon with its arguments inline (slot, species, level, flags, then 2 bytes for each flag
        set), given back as a givemon (0x79: species, level); setdynamicwarp (the truck's way out) as a warp."""
        out, seen, todo = [], set(), [start]
        while todo and len(out) < limit:
            o = todo.pop()
            while o is not None and o not in seen and 0 <= o < len(self.d) - 48 and len(out) < limit:
                seen.add(o)
                op = self.d[o]
                if op >= len(SCRIPT_LEN) or not SCRIPT_LEN[op] and op != 0x5C:
                    break
                n = SCRIPT_LEN[op]
                if op == 0x23:  # callnative: createmon's inline arguments
                    a = o + 5
                    sp, lvl, fl = self.u16(a + 2), self.u16(a + 4), self.u32(a + 6)
                    if self.d[a] == 0 and self.d[a + 1] <= 6 and 0 < sp < max(self.nspecies, 2000) and 0 < lvl <= 100 and fl < 1 << 25:
                        out.append((0x79, a + 2))
                        n = 5 + 10 + 2 * bin(fl).count("1")
                    else:
                        out.append((op, o + 1))
                elif op == 0x5C and self.new_battle:
                    n = 41
                    if self.d[o + 1] & 0x10:
                        todo.append(self.ptr(o + 13))
                    out.append((op, o + 1))
                elif op == 0x5C:
                    t = self.d[o + 1]
                    if t >= len(F.TRAINERBATTLE_PTRS):
                        break
                    n = 6 + 4 * F.TRAINERBATTLE_PTRS[t]
                    if t in (1, 2, 6, 8):
                        todo.append(self.ptr(o + n - 4))
                    out.append((op, o + 1))
                elif 0x3E <= op <= 0x41:  # setwarp, setdynamicwarp, setdivewarp, setholewarp: where a door, the truck,
                    out.append((0x39, o + 1))  # a dive or a hole leads (Sootopolis is reached by diving)
                else:
                    out.append((op, o + 1))
                if op in (0x04, 0x05):
                    todo.append(self.ptr(o + 1))
                elif op in (0x06, 0x07):
                    todo.append(self.ptr(o + 2))
                if op in (0x02, 0x03, 0x05, 0x08):
                    break
                o += n
        return out

    def trainer_info(self, tid):
        """import_romatlas's, with a level of 200 and up as the hack's level cap plus the rest (Imperium's 200-204:
        a guess, no source says so)."""
        cls, pic, name, mons = super().trainer_info(tid)
        return cls, pic, name, [(sp, lv if lv < 200 else "cap" + (f"+{lv - 200}" if lv > 200 else "")) for sp, lv in mons]

    def pic(self, o):
        """A picture's 4bpp tiles: LZ77 or expansion's smol."""
        return self.lz77(o) if self.d[o] == 0x10 else self.unsmol(o)

    def portrait(self, pic):
        """Through 1.16's gTrainerPicInfo when find_portraits() found that (Valiant), else import_romatlas's."""
        if not (self.pics and "index" in self.pics):
            return super().portrait(pic)
        info = self.ptr(self.pics["index"] + 8 * pic)
        p, pal = (self.ptr(info), self.ptr(info + 4)) if info is not None else (None, None)
        if p is None or pal is None:
            return None
        return self.pic(p), self.pal(pal)

    def pal(self, o):
        """16 colours: LZ77 (to 1.10) or plain (1.11 on)."""
        return self.colors(o, compressed=self.d[o] == 0x10 and self.u32(o) >> 8 == 0x20)


# SpeciesInfo's fixed part: name (and its length), natDexNum, height, weight, description, bodyColor, front and back
# pictures, palette and shiny palette; 1.10's to 1.16's, and 1.7's (Emerald Rogue's: 10-letter names)
OFF_110 = {"name": 44, "nlen": 13, "no": 60, "h": 62, "w": 64, "desc": 76, "color": 80, "front": 88, "back": 92, "pal": 96, "shiny": 100}
OFF_17 = {"name": 44, "nlen": 11, "no": 58, "h": 60, "w": 62, "desc": 72, "color": 76, "front": 84, "back": 92, "pal": 100, "shiny": 108}


def layout(r):
    """Sizes and offsets the hack's config decides: {species: record size, off: its fixed part's offsets, learn:
    levelUpLearnset's offset (then teachable and egg moves; None in Rogue, which keeps them in its profiles), flags,
    evo, fc: the flags', evolutions' and form changes' offsets, moves, items: record sizes}."""
    si = r.at["species_info"]
    off = OFF_17 if r.old else OFF_110
    S = next(s for s in range(0x80, 0x200, 4) if [r.u16(si + s * k + off["no"]) for k in (1, 2, 3)] == [1, 2, 3])  # natDexNum
    if r.old:  # Rogue's SpeciesInfo ends with the flags, evolutions, form ids and form changes (its pokemon.h)
        return {"species": S, "off": off, "learn": None, "flags": S - 16, "evo": S - 12, "fc": S - 4, "moves": 28, "items": 40}

    def moves_list(p, pair):
        if p is None:
            return False
        for j in range(64):
            m = r.u16(p + (4 if pair else 2) * j)
            if m == 0xFFFF:
                return j > 0
            if m == 0 or m >= max(r.nmoves, 1000) or pair and r.u16(p + 4 * j + 2) > 100:
                return False
        return False
    learn = next(k for k in range(104, S - 12, 4) if all(moves_list(r.ptr(si + S * sp + k), True) and moves_list(r.ptr(si + S * sp + k + 4), False)
                                                         for sp in (1, 4, 7)))
    mv = r.at["moves"]
    ms = next(s for s in range(16, 128, 4) if all(r.ptr(mv + s * k) is not None and r.ptr(mv + s * k + 4) is not None for k in range(1, 64)))
    it = r.at["items"]
    named = lambda s, k: A.is_name(r, r.ptr(it + s * k + 20) if r.new else it + s * k + 20)
    ist = next(s for s in (80, 44, 48, 40, 52, 84) if all(named(s, k) for k in range(1, 30)))
    return {"species": S, "off": off, "learn": learn, "flags": learn - 8, "evo": learn + 12, "fc": learn + 20, "moves": ms, "items": ist}


def text_pointer_runs(r, least):
    """Every run of at least `least` pointers in a row to text: (length, offset)."""
    w = r.u32s if hasattr(r, "u32s") else array.array("I", r.d[:len(r.d) // 4 * 4])
    r.u32s = w
    top, out, i = 0x08000000 + len(r.d), [], 0
    letter = lambda p: 0x08000000 <= p < top and 0xBB <= r.d[p - 0x08000000] <= 0xEE
    while i < len(w):
        if letter(w[i]):
            j = i
            while j < len(w) and letter(w[j]):
                j += 1
            if j - i >= least:
                out.append((j - i, 4 * i))
            i = j
        else:
            i += 1
    return out


def find_move_descriptions(r, nmoves):
    """To 1.7, gMoveDescriptionPointers ([move - 1]): the run of text pointers nearest its length without passing it
    (one starting with no letter, a quote or a digit, ends a run early: Rogue's reads 821 of 848)."""
    runs = [(n, o) for n, o in text_pointer_runs(r, 256) if n < nmoves]
    return max(runs)[1] if runs else None


def find_item_icons(r, named):
    """To 1.7, gItemIconTable ([item] = {icon, palette}, LZ77): the longest run of {0x120-byte icon, palette} pairs, moved
    back to where the most named items have a pair (a run breaks where ids are unused: Rogue's 29 to 38)."""
    w = r.u32s if hasattr(r, "u32s") else array.array("I", r.d[:len(r.d) // 4 * 4])
    r.u32s = w
    top = 0x08000000 + len(r.d) - 4

    lz = lambda p, sizes: 0x08000000 <= p < top and r.d[p - 0x08000000] == 0x10 and r.u32(p - 0x08000000) >> 8 in sizes
    pal = range(4, 0x21)
    best, i = (0, None), 0
    while i < len(w) - 1:
        if lz(w[i], (0x120,)) and lz(w[i + 1], pal):
            j = i
            while j < len(w) - 1 and lz(w[j], (0x120,)) and lz(w[j + 1], pal):
                j += 2
            best = max(best, (j - i, 4 * i))
            i = j
        else:
            i += 1
    if best[1] is None:
        return None
    ok = lambda o: r.ok(o, 8) and lz(r.u32(o), (0x120,)) and lz(r.u32(o + 4), pal)
    return max((best[1] - 8 * k for k in range(64)), key=lambda t: (sum(ok(t + 8 * i) for i in named), -abs(t - best[1])))


def find_profiles(r, si, S, nspecies):
    """Rogue's gRoguePokemonProfiles (its rogue.h: evolutions, competitive sets, level-up moves, tutor moves, then the
    base stats, types and abilities; 40 bytes a record in this build): where Bulbasaur's stats, types and abilities
    sit after four pointers, the table that agrees with gSpeciesInfo on the most species. Its twin
    gRoguePokemonProfiles_Revised (the "revised" option, off by default: a guess) changes some."""
    key = r.d[si + S:si + S + 8]
    cands = []
    for m in re.finditer(re.escape(key), r.d):
        b = m.start() - 16  # Bulbasaur's record
        if b % 4 == 0 and r.ptr(b + 8) is not None:
            z = next((z for z in range(36, 64, 4) if all(r.ptr(b + z * k + 8) is not None for k in range(1, 30))), None)
            if z:
                cands.append((b - z, z))
    score = lambda c: sum(r.d[c[0] + c[1] * sp + 16:c[0] + c[1] * sp + 24] == r.d[si + S * sp:si + S * sp + 8] for sp in range(1, nspecies))
    return max(cands, key=score) if cands else (None, 0)


def find_region_map(r):
    """gRegionMapEntries: the longest run of 8-byte {x, y, width, height, name} entries (a name may be empty: Valiant's
    section 88, between Emerald's and its own)."""
    def ok(o):
        return r.ok(o, 8) and r.d[o + 2] and r.d[o + 3] and r.d[o] < 64 and r.d[o + 1] < 64 and \
            (A.is_text(r, r.ptr(o + 4), 40) or r.ptr(o + 4) is not None and r.d[r.ptr(o + 4)] == 0xFF)
    best = (-1, None, 0)  # (-1: a first run that names nothing still compares)
    for m in re.finditer(rb"(?=[\x00-\x3f][\x00-\x3f][\x01-\x3f][\x01-\x3f]...[\x08\x09])", r.d, re.S):  # overlapping
        o = m.start()
        if o % 4 or not ok(o) or ok(o - 8):
            continue
        k = named = 0
        while ok(o + 8 * k) or ok(o + 8 * k + 8):
            named += A.is_text(r, r.ptr(o + 8 * k + 4), 40) if r.ptr(o + 8 * k + 4) is not None else 0
            k += 1
        best = max(best, (named, o, k))  # by the names it holds
    _, o, k = best
    if o is not None and o >= 8 and not any(r.d[o - 8:o]):  # section 0 left empty, all zero (Heart and Soul's)
        o, k = o - 8, k + 1
    return o, k if o is not None else 0


def find_wild(r):
    """(gWildMonHeaders, record size, tables per time of day): {group, num, then the tables' pointers}, ended by group
    0xFF. 20 bytes (land, water, Rock Smash, fishing) to 1.10, 24 where a hack added hidden ones (Imperium), 84 from
    1.11 (those five for each of four times of day). Found through the land tables: {rate, 12 slots of level, level,
    species}, the most common distance between the pointers to them being the record size."""
    def slots_ok(p, n=12):
        if p is None or not r.ok(p, 4 * n):
            return False
        return all(1 <= r.d[p + 4 * s] <= r.d[p + 4 * s + 1] <= 100 and 0 < r.u16(p + 4 * s + 2) < max(r.nspecies, 2000) for s in range(n))
    refs = []
    for m in re.finditer(rb"[\x01-\xff]\x00\x00\x00...[\x08\x09]", r.d, re.S):
        o = m.start()
        if o % 4 == 0 and slots_ok(r.ptr(o + 4)):
            p = struct.pack("<I", o + 0x08000000)
            refs += [x.start() for x in re.finditer(re.escape(p), r.d) if x.start() % 4 == 0]
    refs.sort()
    best = (0, 0, -1, 0)
    for size in (20, 24, 28, 44, 64, 84):  # the size whose run covers the most (a larger size on a tie); 44 and 64: 2 or 3 times
        # (28: Elite Redux's, tools/import_emdecomp.py)
        ok = lambda o: r.ok(o, size) and r.d[o] != 0xFF and r.u16(o + 2) == 0 \
            and all(r.u32(o + j) == 0 or r.ptr(o + j) is not None for j in range(4, size, 4))
        for ref, at in ((ref, at) for ref in refs for at in range(4, size, 20)):  # a land table in any time's slot
            o = ref - at  # (Heart and Soul leaves the morning's empty)
            if not ok(o):
                continue
            while ok(o - size):
                o -= size
            k = 0
            while ok(o + size * k):
                k += 1
            if r.d[o + size * k] == 0xFF:
                best = max(best, (k * size, size, o, k))
    _, size, o, k = best
    assert k >= 20 and r.d[o + size * k] == 0xFF, f"no wild headers ({best}, size {size})"
    return o, size, 20 if size in (44, 64, 84) else size - 4


def find_tile_flags(r):
    """sTileBitAttributes (metatile_behavior.c): where the first 0x40 behaviors' flags are most like vanilla Emerald's
    (a hack adds encounters to a behavior or two: Heart and Soul's 0x2A, 0x2B; Quetzal sets a flag of its own, 0x80, on many)."""
    v = open(os.path.join(ROMS, "emerald.gba"), "rb").read()
    sites, _ = F.gen3_sites("e")
    a = sites["tile_flags"][0]
    t = v[a:a + 0x40]
    best = (0, None)
    for p in range(0, 0x40, 8):
        for m in re.finditer(re.escape(t[p:p + 8]), r.d):
            o = m.start() - p
            if o >= 0:
                best = max(best, (sum(x & 0x7F == y for x, y in zip(r.d[o:o + 0x40], t)), o))
    assert best[0] >= 0x30, f"no tile flags ({best})"
    return best[1]


# struct Trainer by version (include/data.h), offsets from the trainer's name: party pointer, party size (or (offset,
# shift) of its 3 bits), class, picture, the record's size, and a TrainerMon's size, species and level offsets
TRAINERS = {(1, 10): {"stride": 36, "party": -15, "size": 13, "class": -3, "pic": -1, "mon": (32, 20, 26)},
            # 1.15 as Heart and Soul's build has it (its 8-byte startingStatus): 52 bytes
            (1, 15): {"stride": 52, "party": -23, "size": 12, "class": -3, "pic": -1, "mon": (36, 20, 26)},
            # 1.16 as Valiant's build has it: an 8-byte startingStatus, the class, the bitfield (party size in bits 11-13), an
            # 8-bit picture, then the name; 52 bytes
            (1, 16): {"stride": 52, "party": -24, "size": (-2, 3), "class": -4, "pic": -1, "mon": (36, 20, 26)}}


def find_trainers(r, t):
    """(address of trainer 0's name, count): the longest run of records (layout t) holding a name and, where the
    party size isn't 0, a party pointer."""
    def size(n):
        return r.d[n + t["size"][0]] >> t["size"][1] & 7 if isinstance(t["size"], tuple) else r.d[n + t["size"]]

    def ok(n, loose=False):
        if not r.ok(n + t["party"]) or not r.ok(n, 12):
            return False
        named = A.is_name(r, n) or loose and r.d[n] in (0, 0xFF)  # (is_name: not the 0x01 of a misaligned record's aiFlags)
        return named and size(n) <= 6 and (r.ptr(n + t["party"]) is not None or loose and size(n) == 0)
    best, base = (0, None, 0, 0), t["stride"]
    hits = [m.start() for m in re.finditer(rb"[\xbb-\xd4][\xbb-\xee\x00]{1,10}\xff", r.d) if ok(m.start())]

    def run(n, step):  # from a named trainer on: (named ones, the last record), across at most 4 empty in a row
        named, last, gap = 0, n, 0
        while gap <= 4 and ok(n, True):
            if ok(n):
                named, last, gap = named + 1, n, 0
            else:
                gap += 1
            n += step
        return named, last
    for stride in range(base, base + 100, 4):  # a hack's own fields at the end (Imperium's records are 120 bytes)
        seen = set()
        for n in hits:
            if n in seen:
                continue
            _, lo = run(n, -stride)
            named, hi = run(lo, stride)
            seen.update(range(lo, hi + 1, stride))
            best = max(best, (named, lo, stride, (hi - lo) // stride + 1))
    named, n, stride, k = best
    best = (k, n, stride)
    k, n, stride = best
    assert k >= 100, f"no trainers ({best})"
    t["stride"] = stride
    if A.is_name(r, n):  # trainer 0 (TRAINER_NONE) has no name: the run starts at 1
        n, k = n - stride, k + 1
    # TrainerMon's size (32 in 1.10's source, 36 with 1.11's tags and in Imperium): the one whose members past the first
    # hold species and levels
    def mons_ok(z):
        return sum(all(0 < r.u16(r.ptr(m + t["party"]) + z * j + 20) < max(r.nspecies, 2000) and 0 < r.d[r.ptr(m + t["party"]) + z * j + 26] <= 100
                       for j in range(size(m))) for m in range(n + stride, n + stride * k, stride) if ok(m) and size(m) > 1)
    z = max((32, 36, 40), key=mons_ok)
    t["mon"] = (z, 20, 26)
    return n, k


def find_portraits(r):
    """{pics, pals, stride}: gTrainerSprites, records of {y offset, picture {data, 0x800, tag n}, palette {data, tag n},
    ...}, n = 0, 1, 2..."""
    for m in re.finditer(rb"...[\x08\x09]\x00\x08\x00\x00...[\x08\x09]\x00\x00", r.d, re.S):
        o = m.start()
        if o % 4:
            continue
        for s in (32, 36, 40, 28, 24):
            if all(r.ok(o + s * k + 12) and r.u16(o + s * k + 4) == 0x800 and r.u16(o + s * k + 6) == k and r.u16(o + s * k + 12) == k
                   and r.ptr(o + s * k) is not None and r.ptr(o + s * k + 8) is not None for k in range(1, 8)):
                return {"pics": o, "pals": o + 8, "stride": s}
    # 1.16 (Valiant): gTrainerPicInfo[TRAINER_PIC_...] = {frontPic, backPic}, each frontPic a TrainerFrontPicInfo
    # {picture, palette, animation, mugshot} (20 bytes, the records in a block of their own): the longest run of
    # entries pointing into that block, walked back over entries with no front picture (Pokédude's, the old man's)
    # to TRAINER_PIC_NONE's
    w = r.u32s if hasattr(r, "u32s") else array.array("I", r.d[:len(r.d) // 4 * 4])
    r.u32s = w
    top, best, i = 0x08000000 + len(r.d), (0, None), 0
    ptr = lambda v: 0x08000000 <= v < top
    while i < len(w) - 64:  # the TrainerFrontPicInfo block: two pointers and the same animation, 20 bytes apart
        if ptr(w[i]) and ptr(w[i + 1]) and ptr(w[i + 5]) and w[i] != w[i + 5] and w[i + 2] == w[i + 7]:
            k = 0
            while i + 5 * k + 2 < len(w) and ptr(w[i + 5 * k]) and ptr(w[i + 5 * k + 1]) and w[i + 5 * k + 2] == w[i + 2]:
                k += 1
            best = max(best, (k, 4 * i))
            i += 5 * k
        else:
            i += 1
    if best[0] < 64:
        return None
    block = {0x08000000 + best[1] + 20 * k for k in range(best[0])}
    run, i = (0, None), 0
    while i < len(w):
        if w[i] in block:
            k = 0
            while i + 2 * k < len(w) and w[i + 2 * k] in block:
                k += 1
            run = max(run, (k, 4 * i))
            i += 2 * k
        else:
            i += 1
    o = run[1]
    info_ok = lambda f: f == 0 or ptr(f) and r.ptr(f - 0x08000000) is not None and r.ptr(f - 0x08000000 + 4) is not None
    while o >= 8 and info_ok(r.u32(o - 8)):
        o -= 8
    return {"index": o, "stride": 8}


def find_universal(r):
    """To 1.10, sUniversalMoves (pokemon.c): moves every species can be taught unless it's tmIlliterate, kept out of
    the teachable learnsets (Bide, Frustration, Hidden Power, Mimic, Return, Substitute... a hack adds its own:
    Imperium's 15). From 1.11 the build puts them in the learnsets. The u16 run of move ids holding those six."""
    core = {117, 218, 237, 102, 216, 164}
    for m in re.finditer(re.escape(struct.pack("<H", 117)), r.d):
        o = m.start()
        if o % 2 == 0 and core <= {r.u16(o + 2 * k) for k in range(-20, 21) if r.ok(o + 2 * k, 2)}:
            lo, hi = o, o
            while 0 < r.u16(lo - 2) < r.nmoves:
                lo -= 2
            while 0 < r.u16(hi) < r.nmoves:
                hi += 2
            return [r.u16(x) for x in range(lo, hi, 2)]
    return []


def find_start(r, maps, hack):
    """Where the reachable world is walked from: the new game's truck (InsideOfTruck, Emerald's 25.40, which Imperium
    keeps); in a hack that moved it (Valiant) the maps joined to another by a connection (its towns and routes) in the
    hack's own map sections (HACKS "sections": Valiant keeps Hoenn's maps unused beside Lavan's), or in all of them
    (shortcut: WarpToTruck's call compiles differently in each build; a connected map the hack never uses counts as
    reachable without "sections")."""
    lo, hi = hack.get("sections", (0, 0x10000))
    if (25, 40) in maps and "sections" not in hack:
        return [(25, 40)]
    return sorted(c for c, m in maps.items() if m["conns"] and lo <= m["mapsec"] < hi)


def mapsec_names(r):
    rm, n = find_region_map(r)
    assert rm is not None, "no region map entries"
    r.at["region_map"] = rm
    return {s: tidy_name(r.text(r.ptr(rm + 8 * s + 4), 40)) for s in range(n)}


def build(r, hack):
    L = layout(r)
    S, LEARN, OFF = L["species"], L["learn"], L["off"]
    print(f"  expansion {'.'.join(map(str, r.version))}: species {S} bytes (learnsets at {LEARN}), moves {L['moves']}, items {L['items']}")
    for k, v in r.at.items():
        if v is not None:
            print(f"  {k:20s} {v + 0x08000000:#09x}")
    type_of = (lambda i: TYPES_OLD[i] if i < len(TYPES_OLD) else "none" if i == 255 else "???") if r.old else \
        (lambda i: TYPES[i] if i < len(TYPES) else "???")

    # ---------- moves ----------
    mv, MS, MV = r.at["moves"], L["moves"], {}
    if r.old:  # 1.7: gBattleMoves (effect, power, type, accuracy, pp ... split at 11), the names apart (Game Freak's
        names = r.ptr(0x148)  # header's moveNames, 13 bytes each) and gMoveDescriptionPointers
        nmoves = next(i for i in range(1, 2000) if not r.text(names + 13 * i, 13))
        descs = find_move_descriptions(r, nmoves)
        for i in range(1, nmoves):
            o, dp = mv + MS * i, r.ptr(descs + 4 * (i - 1)) if descs is not None else None
            cat, power, acc = r.d[o + 11], r.d[o + 2], r.d[o + 4]
            MV[f"m{i}"] = {"n": tidy_name(r.text(names + 13 * i, 13)), "t": type_of(r.d[o + 3]), "k": "pso"[cat] if cat < 3 else "o",
                           "p": "—" if power <= 1 else str(power), "a": "—" if acc == 0 else str(acc), "pp": r.d[o + 5],
                           "d": r.text(dp) if dp is not None else "", "x": ""}
    nmoves = 0 if r.old else r.nmoves or next(i for i in range(1, 2000) if r.ptr(mv + MS * i) is None)
    for i in range(1, nmoves):
        o = mv + MS * i
        n = tidy_name(r.text(r.ptr(o), 40))
        if not n or n == "-":
            continue
        w = r.u16(o + 10)
        t, cat, power = type_of(w & 31), w >> 5 & 3, w >> 7
        acc = r.u16(o + 12) & 0x7F
        MV[f"m{i}"] = {"n": n, "t": t, "k": "pso"[cat] if cat < 3 else "o", "p": "—" if power <= 1 else str(power),
                       "a": "—" if acc == 0 else str(acc), "pp": r.d[o + 14], "d": r.text(r.ptr(o + 4)), "x": ""}
    print(f"  {len(MV)} moves")

    # ---------- abilities ----------
    ab, ab_name, ab_desc = r.at["abilities"], {}, {}
    if ab is not None:
        for i in range(r.nabilities):
            ab_name[i], ab_desc[i] = tidy_name(r.text(ab + 28 * i, 17)), r.text(r.ptr(ab + 28 * i + 20))
    elif r.old:  # 1.7: gAbilityNames (17 bytes each) and gAbilityDescriptionPointers, in Game Freak's header
        an, ad, i = r.ptr(0x1C0), r.ptr(0x1C4), 0
        while A.is_text(r, an + 17 * i, 17) and r.ptr(ad + 4 * i) is not None:
            ab_name[i], ab_desc[i] = tidy_name(r.text(an + 17 * i, 17)), r.text(r.ptr(ad + 4 * i))
            i += 1

    # ---------- items ----------
    it0, IS = r.at["items"], L["items"]
    nitems, inline = 0, 16 if r.old else 20  # the name: inline at 20 to 1.10 (at 16 in 1.7's 40-byte Item), a pointer from 1.11
    named = lambda i: A.is_name(r, r.ptr(it0 + IS * i + 20) if r.new else it0 + IS * i + inline)
    while named(nitems + 1) or r.old and any(named(nitems + 1 + j) for j in range(1, 32)):  # Rogue leaves ids 29-38 empty
        nitems += 1
    if r.new:  # ITEMS_COUNT in the RHH header, past the gaps (shortcut: 1.10's has it too; Imperium's guide counts names)
        nitems = r.u16(r.rhh + 0x14) - 1
    name_at = (lambda o: r.text(r.ptr(o + 20), 40)) if r.new else (lambda o: r.text(o + inline, 36 - inline))
    pocket_at = (lambda o: r.d[o + 30] >> 3) if r.new else (lambda o: r.d[o + 35]) if r.old else (lambda o: r.d[o + 65])
    if r.old:  # gItemIconTable, apart
        itab = find_item_icons(r, [i for i in range(1, nitems + 1) if named(i)])
        icon_at = lambda i, o: (r.ptr(itab + 8 * i), r.ptr(itab + 8 * i + 4)) if itab is not None else (None, None)
    else:
        icon_at = lambda i, o, z=((36, 40) if r.new else (72, 76)): (r.ptr(o + z[0]), r.ptr(o + z[1]))
    item_name = {i: tidy_name(name_at(it0 + IS * i)) for i in range(1, nitems + 1)}
    # each pocket number's category, by items known to be in each (a hack may reorder its pockets: Heart and Soul)
    known = {"Poké Ball": 2, "Great Ball": 2, "Potion": 0, "Antidote": 0, "Oran Berry": 4, "Pecha Berry": 4, "TM01": 3,
             "Bicycle": 1, "Mach Bike": 1, "Town Map": 1}
    votes = {}
    for i, n in item_name.items():
        if n in known:
            votes.setdefault(pocket_at(it0 + IS * i), []).append(known[n])
    cat_of = {p: max(set(v), key=v.count) for p, v in votes.items()}
    ITEMS, ITIMG, ikey, icon_of = [], [], {}, {}
    tm_move = {}
    # a TM's move: its secondaryId to 1.14; from 1.15 gTMHMItemMoveIds (item.c), {item, move} pairs from [1] on, found
    # by the TM items' ids in a row
    tm_ids = sorted(i for i, n in item_name.items() if re.fullmatch(r"(TM|HM)\s?\d+", n))
    move_of = {i: r.u16(it0 + IS * i + 4) for i in tm_ids}
    if tm_ids and not any(move_of.values()):
        for m in re.finditer(re.escape(struct.pack("<H", tm_ids[0])), r.d):
            o = m.start()
            z = next((z for z in (4, 8) if r.u16(o + z) == tm_ids[1] and r.u16(o + 2 * z) == tm_ids[2]), None)
            if o % 2 == 0 and z:
                move_of = {r.u16(o + z * j): r.u16(o + z * j + z // 2) for j in range(len(tm_ids))}
                break
    for i, n in item_name.items():
        o = it0 + IS * i
        if n in ("????????", "") or n.startswith("?"):
            continue
        tm = re.fullmatch(r"(TM|HM)\s?(\d+)", n)
        if tm and not move_of.get(i) and any(move_of.values()):  # a TM that teaches nothing: unused (Rogue's TM51 to TM100)
            continue
        mv_key = None
        if tm and f"m{move_of.get(i)}" in MV:
            mv_key = f"m{move_of[i]}"
            n = f"{tm.group(1)}{int(tm.group(2)):02d} {MV[mv_key]['n']}"
            tm_move[move_of[i]] = n.split()[0]
        it = {"k": F.key_of(n.split()[0] if tm else n), "n": n, "c": cat_of.get(pocket_at(o), 0),
              "d": r.text(r.ptr(o + 12)) if r.ptr(o + 12) else "", "loc": []}
        if any(x["k"] == it["k"] for x in ITEMS):
            it["k"] += f"-{i}"
        if r.u32(o):
            it["pr"] = r.u32(o)
        if mv_key:
            it["mv"] = mv_key
        ic, pal = icon_at(i, o)
        if ic is not None and pal is not None:
            if (ic, pal) not in icon_of:
                try:
                    icon_of[(ic, pal)] = len(ITIMG)
                    ITIMG.append(base64.b64encode(F.png(24, 24, F.tiled(r.pic(ic), 3, 3), r.pal(pal))).decode())
                except Exception:  # an icon it can't decode: none
                    icon_of[(ic, pal)] = None
                    ITIMG.pop() if len(ITIMG) > len([x for x in icon_of.values() if x is not None]) else None
            if icon_of[(ic, pal)] is not None:
                it["im"] = icon_of[(ic, pal)]
        ITEMS.append(it)
        ikey[i] = it
    print(f"  {len(ITEMS)} items, {len(tm_move)} TMs and HMs, pockets {cat_of}")

    # ---------- Pokédex ----------
    si = r.at["species_info"]
    live = lambda sp: A.is_text(r, si + S * sp + OFF["name"], OFF["nlen"]) and r.ptr(si + S * sp + OFF["front"]) is not None
    if r.nspecies:
        nspecies = r.nspecies
    else:  # to 1.8 no count in the header: past the last live slot, over gaps (Rogue's 1435-1488, between its forms)
        nspecies, gap = 1, 0
        while gap < 128:
            nspecies, gap = (nspecies + gap + 1, 0) if live(nspecies + gap) else (nspecies, gap + 1)
    flag_bits = ["legendary", "mythical", "ub", "paradox", "totem", "mega", "primal", "ultra", "gmax", "tera", "alolan",
                 "galarian", "hisuian", "paldean"]
    if r.new:  # 1.11 split isLegendary in two
        flag_bits.insert(0, "restricted")
    if r.old:  # no isTotem in 1.7
        flag_bits.remove("totem")
    species, seen_data, alias, rawflags = [], {}, {}, {}
    universal = [] if r.new or r.old else find_universal(r)
    for sp in range(1, nspecies):
        o = si + S * sp
        b = r.d[o:o + S]
        n = tidy_name(r.text(o + OFF["name"], OFF["nlen"]))
        no = r.u16(o + OFF["no"])
        if not n or n == "?" or not any(b[:6]) or r.ptr(o + OFF["front"]) is None:  # an empty slot (a family the hack switched off)
            continue
        if r.old and not re.match(r"[A-Z]", n):  # past Rogue's table's end, something else's bytes
            continue
        fl = r.u32(o + L["flags"])
        flags = {f for j, f in enumerate(flag_bits) if fl >> j & 1}
        # a cosmetic form (Unown's letters, Vivillon's patterns): the same stats, types and abilities as one before it
        sig = (no, n, b[:8], b[24:30])
        if sig in seen_data:
            alias[sp] = seen_data[sig]
            continue
        seen_data[sig] = sp
        species.append((sp, no, n, flags))
        rawflags[sp] = fl
    # Mega Evolutions' stones: the base species' form changes (method, target, item ...); an entry is 10 bytes in 1.10's
    # source, 12 in Imperium's and from 1.11, 8 in Rogue's: the size whose entries hold species up to the terminator (method 0)
    fc_tables = [(sp, r.ptr(si + S * sp + L["fc"])) for sp, _, _, _ in species if r.ptr(si + S * sp + L["fc"]) is not None]
    def ok_fc(p, z):  # methods are small, targets species, and the terminator is all zero
        n = next((j for j in range(32) if not r.u16(p + z * j)), None)
        return n is not None and not any(r.d[p + z * n:p + z * n + z]) and all(r.u16(p + z * j) < 64 and r.u16(p + z * j + 2) < max(r.nspecies, 2000) for j in range(n))
    fcs = max((8, 10, 12, 14), key=lambda z: sum(ok_fc(p, z) for _, p in fc_tables))
    flags_of = {sp: f for sp, _, _, f in species}
    mega_stone, fc_edges = {}, {}
    for sp, p in fc_tables:
        for j in range(32):
            q = p + fcs * j
            if not r.u16(q):
                break
            to, kind = r.u16(q + 2), next((k for k in ("mega", "primal", "gmax") if k in flags_of.get(r.u16(q + 2), set())), None)
            if kind and (sp, to) not in fc_edges and sp != to and not {"mega", "primal", "gmax"} & flags_of.get(sp, set()):
                fc_edges[(sp, to)] = (kind, item_name.get(r.u16(q + 4), "") if kind != "gmax" else "")
                if kind == "mega" and r.u16(q + 4) in item_name:
                    mega_stone[to] = item_name[r.u16(q + 4)]
    # two Mega Evolutions of one species whose stones have no names (Rogue's Mega Raichu, its stones past the item
    # table): X and Y in their order, as Legends Z-A has them (a guess; Imperium's two Mega Empoleon are D and O, so
    # Rogue's alone)
    for base in {a for a, _ in fc_edges} if r.old else ():
        megas = [to for (a, to), (kind, _) in fc_edges.items() if a == base and kind == "mega"]
        if len(megas) == 2 and not any(to in mega_stone for to in megas):
            mega_stone.update({megas[0]: " X", megas[1]: " Y"})
    DX, EDGES, SPR, IM, PL, key, name_of = [], [], {}, [], [], {}, {}
    if LEARN is None:
        prof, PZ = find_profiles(r, si, S, nspecies)
        assert prof is not None, "no Rogue profiles (learnsets)"
        print(f"  profiles at {prof + 0x08000000:#x}, {PZ} bytes each")
    used, first = set(), {}
    prefix = [("mega", "Mega"), ("primal", "Primal"), ("gmax", "Gigantamax"), ("totem", "Totem"), ("alolan", "Alolan"), ("galarian", "Galarian"),
              ("hisuian", "Hisuian"), ("paldean", "Paldean")]
    for sp, no, n, flags in species:
        o = si + S * sp
        b, fl = r.d[o:o + S], rawflags[sp]
        types = "/".join(type_of(x).title() for x in dict.fromkeys(b[6:8]))
        orig = n
        pre = next((p for f, p in prefix if f in flags), None)
        if pre:
            xy = re.search(r"[\sa-z]([XY])$", mega_stone.get(sp, ""))  # "Charizardite X" (Imperium: "CharizarditeX")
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
        ev = r.u16(o + 12)
        ev = [(ev >> s) & 3 for s in (0, 2, 4, 8, 10, 6)]  # hp atk def spe spa spd -> hp atk def spa spd spe
        g = b[18]
        abilities = []
        for j in range(3):
            a = r.u16(o + 24 + 2 * j)
            if a and a in ab_name and ab_name[a] not in [x[0] for x in abilities]:
                abilities.append([ab_name[a], ab_desc[a], 1 if j == 2 else 0])
        e = {"k": k, "n": n, "no": no, "rn": 0, "mg": 1 if "mega" in flags or "primal" in flags else 0, "tg": "",
             "s": [b[0], b[1], b[2], b[4], b[5], b[3]], "ev": ev, "t": list(dict.fromkeys(type_of(x) for x in b[6:8])), "ab": abilities,
             "g": {"none": True} if g == 255 else {"f": {0: 0, 31: 12.5, 63: 25, 127: 50, 191: 75, 254: 100}.get(g, round(g * 100 / 255, 1))},
             "eg": list(dict.fromkeys(F.EGG_GROUPS[x] for x in b[22:24] if 0 < x < len(F.EGG_GROUPS))), "cy": b[19], "fr": b[20],
             "ex": r.u16(o + 10), "ca": b[8], "gr": F.GROWTH[b[21]] if b[21] < len(F.GROWTH) else "",
             "co": F.COLORS[b[OFF["color"]] & 0x7F] if (b[OFF["color"]] & 0x7F) < 10 else ""}
        cat = tidy_name(r.text(o + 31, 13))
        if cat:
            e.update({"cat": cat, "h": r.u16(o + OFF["h"]), "w": r.u16(o + OFF["w"]),
                      "tx": r.text(r.ptr(o + OFF["desc"])) if r.ptr(o + OFF["desc"]) else ""})
        # level-up and teachable moves: in SpeciesInfo, or in Rogue's profile (ended by move 0, not 0xFFFF)
        lp, tp = (r.ptr(o + LEARN), r.ptr(o + LEARN + 4)) if LEARN is not None else (r.ptr(prof + PZ * sp + 8), r.ptr(prof + PZ * sp + 12))
        lv, p = [], lp
        while p is not None and r.u16(p) not in (0, 0xFFFF) and len(lv) < 128:
            if f"m{r.u16(p)}" in MV:
                lv.append([r.u16(p + 2), f"m{r.u16(p)}"])
            p += 4
        e["lv"] = lv
        teach, p = [] if fl >> 19 & 1 and not r.old else list(universal), tp  # 1.10's tmIlliterate
        while p is not None and r.u16(p) not in (0, 0xFFFF) and len(teach) < 512:
            teach.append(r.u16(p))
            p += 2
        teach = list(dict.fromkeys(teach))
        tms = sorted((tm_move[m], f"m{m}") for m in teach if m in tm_move)
        e["tm"] = [[t, m] for t, m in sorted(tms, key=lambda x: (x[0][:2] == "HM", x[0]))]
        e["tu"] = [f"m{m}" for m in teach if m not in tm_move and f"m{m}" in MV]
        eggm, p = [], r.ptr(o + LEARN + 8) if LEARN is not None else None  # Rogue has no eggs
        while p is not None and r.u16(p) != 0xFFFF and len(eggm) < 64:
            eggm.append(f"m{r.u16(p)}")
            p += 2
        e["eggm"] = eggm
        common, rare = r.u16(o + 14), r.u16(o + 16)
        if common and common == rare and common in item_name:
            e["hi"] = [[item_name[common], 100, ""]]
        elif common or rare:
            e["hi"] = [[item_name[x], pct, ""] for x, pct in ((common, 50), (rare, 5)) if x in item_name]
        DX.append(e)
        if r.ptr(o + OFF["pal"]) is None or r.ptr(o + OFF["shiny"]) is None:  # (Brisk Emerald 1.17.0: one without)
            print(f"  {n}: no palette, no sprites")
            continue
        pal, shiny = r.pal(r.ptr(o + OFF["pal"])), r.pal(r.ptr(o + OFF["shiny"]))
        SPR[k] = [len(IM), len(IM) + 1, len(PL)]
        for off in (OFF["front"], OFF["back"]):
            pic = r.ptr(o + off)
            try:
                IM.append(base64.b64encode(F.png(64, 64, F.tiled(r.pic(pic)[:0x800].ljust(0x800, b"\0"), 8, 8), pal)).decode())
            except Exception:  # (a picture it can't decode: empty)
                print(f"  {n}: picture at {pic + 0x08000000:#x} unreadable, left empty")
                IM.append(base64.b64encode(F.png(64, 64, [0] * 4096, pal)).decode())
        PL.append(b"".join(pal).hex() + "|" + b"".join(shiny).hex())
    DX.sort(key=lambda e: (e["no"] == 0, e["no"]))
    for sp, base in alias.items():  # a cosmetic form in a wild table or a party: as its species
        if base in name_of:
            key[sp], name_of[sp] = key[base], name_of[base]
    print(f"  {len(DX)} Pokémon (of {nspecies - 1} species slots)")

    # ---------- evolutions ----------
    place = mapsec_names(r)
    mapsec_name = lambda s: place.get(s, "?")
    # evolutions (they name map sections): {method, parameter, target species} (6 bytes in 1.10's source, 8 in
    # Imperium's, 12 with 1.11's conditions pointer), ended by method 0xFFFF: the size at which Bulbasaur's ends after one
    evp = lambda sp: r.ptr(si + S * sp + L["evo"])
    evsize = next(z for z in (6, 8, 12) if r.u16(evp(1) + z) == 0xFFFF and r.u16(evp(1) + 4) == 2)
    for sp, _, _, _ in species:
        p = r.ptr(si + S * sp + L["evo"])
        for j in range(16 if p is not None else 0):
            q = p + evsize * j
            how, prm, to = r.u16(q), r.u16(q + 2), r.u16(q + 4)
            if how == 0xFFFF:
                break
            if to not in key or not how or how == 0xFFFE:  # EVO_NONE: only says which form an egg hatches as
                continue
            f = dict(p=prm, item=item_name.get(prm, prm), move=MV.get(f"m{prm}", {}).get("n", prm), species=name_of.get(prm, prm),
                     type=type_of(prm).title(), mapsec=mapsec_name(prm),
                     nature=NATURES[prm] if prm < 25 else prm)
            if not r.new:
                evos = EVOS_ROGUE if LEARN is None else EVOS_110
                text = (evos[how] if how < len(evos) else f"Evolution method {how} ({prm})").format(**f)
            else:
                text = (EVOS_115[how] if how < len(EVOS_115) else f"Evolution method {how} ({prm})").format(**f)
                cp, conds = r.ptr(q + 8), []
                while cp is not None and r.u16(cp) < len(CONDS_115) and len(conds) < 8:
                    c, a1, a2 = r.u16(cp), r.u16(cp + 2), r.u16(cp + 4)
                    conds.append(CONDS_115[c].format(a=a1, b=a2, gender={0: "(male)", 1: "(female)"}.get(a1, ""),
                                                     time=["in the morning", "during the day", "in the evening", "at night"][a1] if a1 < 4 else "",
                                                     item=item_name.get(a2 if c == 30 else a1, a1), move=MV.get(f"m{a1}", {}).get("n", a1),
                                                     species=name_of.get(a1, a1), type=type_of(a1).title(), mapsec=mapsec_name(a1)))
                    cp += 8
                text = " ".join([text] + conds)
                if how == 1 and conds and not prm:  # EVO_LEVEL with no level: "Level up ..."
                    text = text.replace("Lv. 0", "Level up")
            EDGES.append({"a": key[sp], "b": key[to], "t": text, "mg": 0})
            if not r.new and how == 13 and "shedinja" in key.values():  # EVO_LEVEL_NINJASK: the game adds Shedinja itself
                EDGES.append({"a": key[sp], "b": "shedinja", "t": f"Lv. {prm}, with a free party slot and a Poké Ball", "mg": 0})

    for (sp, to), (kind, item) in fc_edges.items():  # Mega Evolution, Primal Reversion, Gigantamax: in battle
        if sp in key and to in key:
            text = {"mega": "Mega Evolution", "primal": "Primal Reversion", "gmax": "Gigantamax"}[kind] + (f", holding {item}" if item else "")
            EDGES.append({"a": key[sp], "b": key[to], "t": text, "mg": 1})

    G = {"DX": DX, "MV": MV, "EDGES": EDGES, "SPR": SPR, "IM": IM, "PL": PL, "ITEMS": ITEMS, "ITIMG": ITIMG,
         "NAMEKEY": {e["n"]: e["k"] for e in DX}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in DX},
         "ITCATS": F.ITCATS, "KINDL": F.KINDL, "METHODS": F.METHODS, "DAYPARTS": [], "REGION": ""}
    if hack.get("pages"):  # Emerald Rogue: no wild tables (random), an Atlas of its fixed maps as pages
        G.update({"DATA": []})
        G["ATLASDATA"], G["ATLASIMGS"] = rogue_pages(r, name_of, ikey)
        G["ROGUERUN"] = rogue_run(r, r.at["rogue_consts"], name_of)
        return G
    if hack.get("dex_only"):
        G.update({"DATA": [], "ATLASDATA": None, "ATLASIMGS": []})
        return G


    # ---------- maps ----------
    r.at["map_groups"] = A.find_map_groups(r)
    maps = F.read_maps(r)
    r.NMETA, r.NTILE, r.NPAL, r.MTSIZE, r.IDMASK = A.tileset_format(r, maps)
    r.at["tile_flags"] = find_tile_flags(r)
    # ObjectEventTemplate's graphicsId is 2 bytes: packed at 1 (1.10's source), or at 2 after a padding byte (Imperium):
    # where byte 1 is 0 in every object
    objs = []
    for (g, n), m in maps.items():
        ev = r.ptr(r.ptr(r.ptr(r.at["map_groups"] + 4 * g) + 4 * n) + 4)
        objs += [(ob, r.ptr(ev + 4) + 24 * i) for i, ob in enumerate(m["objects"])]
    at2 = all(r.d[o + 1] == 0 for _, o in objs)
    for ob, o in objs:
        ob["gfx"], ob["kind"] = r.u16(o + 2 if at2 else o + 1), 0

    seeds = find_start(r, maps, hack)
    lo, hi = hack.get("sections", (0, 0x10000))
    start = seeds[0]
    r.start_site = None
    seen, todo = set(seeds), list(seeds)
    while todo:
        m = maps[todo.pop()]
        to = [w["to"] for w in m["warps"]] + [c[2] for c in m["conns"]]
        for s in [o["script"] for o in m["objects"]] + [c["script"] for c in m["coords"]] \
                + [b["script"] for b in m["bgs"] if b["kind"] < 5] + F.map_scripts(r, m):
            to += [t for t in F.script_facts(r, s)[4] if t != "ferry"]
        for t in to:
            # an outdoor map outside the hack's own sections is a leftover, reached only by the unused exits of an
            # interior the hack reuses (Valiant's League is Ever Grande's, Peaks of Arbel's houses are Fallarbor's)
            if t in maps and t not in seen and not (maps[t]["conns"] and not lo <= maps[t]["mapsec"] < hi):
                seen.add(t)
                todo.append(t)
    reach = seen
    F.PRET = os.path.join(ROOT, "data-src", "pokeemerald")
    labels = F.pret_labels(maps, place)
    print(f"  {len(maps)} maps, {len(reach)} reachable from {start if len(seeds) == 1 else f"{len(seeds)} connected maps"}, {len(place)} map sections")
    room = F.room_labels(maps, reach, place, labels, True, floors=False)
    title_parts = lambda c: (place.get(maps[c]["mapsec"], "?"), room.get(c, ""))
    mon_name = lambda sp: name_of.get(sp, f"#{sp}")

    def tile_kinds(c):
        m, ts, found = maps[c], maps[c]["ts"], set()
        nmeta = F.prim_split(r, ts[0])[0]
        for i in set(r.u16(m["grid"] + 2 * j) & r.IDMASK for j in range(m["w"] * m["h"])):
            base, k = (ts[0], i) if i < nmeta else (ts[1], i - nmeta)
            if base is not None and r.ptr(base + 16) is not None:
                f = r.d[r.at["tile_flags"] + (r.u16(r.ptr(base + 16) + 2 * k) & 0xFF)]
                if f & 1:
                    found.add(2 if f & 2 else 1)
        return found

    # ---------- wild ----------
    w0, wsize, per = find_wild(r)
    r.at["wild"] = w0
    rows = {}
    ntimes = (wsize - 4) // 20 if wsize in (44, 64, 84) else 1
    nheaders = next(h for h in range(0x1000) if r.d[w0 + wsize * h] == 0xFF)
    # the times of day any table is for, the first being the fallback (OW_TIME_OF_DAY_FALLBACK: morning, or day where a
    # hack keeps Gen 3's day and night alone, as Heart and Soul does: a guess from which slots hold tables)
    used = [t for t in range(ntimes) if any(r.u32(w0 + wsize * h + 4 + per * t + 4 * j) for h in range(nheaders) for j in range(4))]
    for h in range(0x1000):
        o = w0 + wsize * h
        if r.d[o] == 0xFF:
            break
        c = (r.d[o], r.d[o + 1])
        if c not in reach:
            continue
        kinds = tile_kinds(c)

        def mons(info, n):
            p = r.ptr(info + 4) if info is not None else None
            return [(r.u16(p + 4 * s + 2), r.d[p + 4 * s], r.d[p + 4 * s + 1]) for s in range(n)] if p is not None else None

        for j, (method, hm, n, rates) in enumerate((("Walk", "None", 12, F.LAND_RATES), ("Surf", "Surf", 5, F.WATER_RATES),
                                                    ("Rock Smash", "Rock Smash", 5, F.WATER_RATES), ("Fish", "Old / Good / Super Rod", 10, None))):
            if method == "Walk" and 1 not in kinds or method in ("Surf", "Fish") and 2 not in kinds \
                    or method == "Rock Smash" and not any(ob["gfx"] == 86 for ob in maps[c]["objects"]):  # OBJ_EVENT_GFX_BREAKABLE_ROCK
                continue
            per_time = [mons(r.ptr(o + 4 + per * t + 4 * j), n) for t in used]
            if not per_time[0] or not all(sp for sp, _, _ in per_time[0]):
                continue

            def tbl(slots):
                if method == "Fish":
                    return {"fish": [[rod, F.table([(mon_name(slots[first + s][0]), rate, *slots[first + s][1:]) for s, rate in enumerate(rr)])]
                                     for rod, rr, first in F.FISH_RATES]}
                return F.table([(mon_name(sp), rate, lo, hi) for (sp, lo, hi), rate in zip(slots, rates)])
            row = {"sub": "", "m": method, "hm": hm, "n": "same"}
            # a time of day with no table of its own uses the fallback
            tables = [tbl(t if t else per_time[0]) for t in per_time]
            if all(t == tables[0] for t in tables):
                row["d"] = tables[0]
            else:
                row["g"] = []
                for label, t in zip([TIMES[u] for u in used], tables):
                    same = next((x for x in row["g"] if x[1] == t), None)
                    if same:
                        same[0].append(label)
                    else:
                        row["g"].append([[label], t])
            rows.setdefault(c, []).append(row)

    facts = F.map_facts(r, maps, reach)
    for c, f in facts.items():  # one gift on a row of step triggers, each its own script (Rustboro's Great Ball): one pin
        keep = []
        for x in f:
            if x[0] == "item" and x[1] is not None and any(y[0] == "item" and y[3] == x[3] and y[1] is not None
                                                          and abs(y[1] - x[1]) + abs(y[2] - x[2]) <= 2 for y in keep):
                continue
            keep.append(x)
        facts[c] = keep
    for c, f in facts.items():
        for kind, x, y, (sp, lo, hi, note) in (x for x in f if x[0] == "mon"):
            if sp in name_of:
                st = next((x for x in rows.setdefault(c, []) if x["m"] == "Static"), None)
                if st is None:
                    st = {"sub": "", "m": "Static", "hm": "None", "d": [], "n": "same"}
                    rows[c].append(st)
                if [name_of[sp], F.levels(lo, hi), note] not in st["d"]:
                    st["d"].append([name_of[sp], F.levels(lo, hi), note])
    areas = {}
    for c in sorted(rows, key=lambda c: (maps[c]["mapsec"], c)):
        nm = mapsec_name(maps[c]["mapsec"])
        types = {m["type"] for m in maps.values() if m["mapsec"] == maps[c]["mapsec"]}
        kind = "city" if types & {1, 2} else "land" if 3 in types else "cave" if 4 in types else "city"
        area = areas.setdefault(nm, {"name": nm, "kind": kind, "rows": []})
        for row in rows[c]:
            row["sub"] = title_parts(c)[1]
            area["rows"].append(row)
    DATA = [a for a in areas.values() if a["rows"]]
    for a in DATA:
        if all(x["m"] in ("Surf", "Fish") for x in a["rows"]):
            a["kind"] = "water"
    area_index = {a["name"]: i for i, a in enumerate(DATA)}
    for c in sorted(facts):
        nm = mapsec_name(maps[c]["mapsec"])
        for kind, x, y, data in facts[c]:
            if kind == "item" and data[0] in ikey:
                item, qty, how = data[:3]
                spot = [nm, area_index.get(nm, -1), how, f"×{qty}" if qty > 1 else ""]
                if spot not in ikey[item]["loc"]:
                    ikey[item]["loc"].append(spot)
            elif kind == "mart":
                for item in data:
                    spot = [nm, area_index.get(nm, -1), "s", ""]
                    if item in ikey and spot not in ikey[item]["loc"]:
                        ikey[item]["loc"].append(spot)

    G.update({"DATA": DATA, "maps": maps, "reach": reach, "start": start, "rows": rows, "place": place})
    # ---------- trainers ----------
    r.layout = dict(TRAINERS[max(v for v in TRAINERS if v <= r.version[:2])])
    r.at["trainers"], r.at["trainer_count"] = find_trainers(r, r.layout)
    cls = A.name_list(r, "HIKER", "TEAM AQUA") or A.name_list(r, "HIKER", "BUG CATCHER")
    if cls:
        r.at["trainer_class_names"] = {k: tidy_name(v) for k, v in cls.items()}
    r.pics = find_portraits(r)
    if r.pics:
        r.at["trainer_pics"] = r.pics.get("pics", r.pics.get("index"))
        r.at["trainer_pals"] = r.pics.get("pals", r.at["trainer_pics"])
    print(f"  {r.at['trainer_count']} trainers at {r.at['trainers'] + 0x08000000:#x}, {len(cls)} classes, "
          f"portraits {'at %#x' % (r.at['trainer_pics'] + 0x08000000) if r.pics else 'not found'}")
    # HACKS "region" names the hack's region; "regions": [(name, [(first, after last map section)...])] for others
    region = lambda m: next((n for n, rs in hack.get("regions", []) if any(a <= m["mapsec"] < b for a, b in rs)),
                            hack.get("region", hack["name"]))
    G["ATLASDATA"], G["ATLASIMGS"] = F.build_atlas(r, maps, reach, rows, facts, title_parts, region, name_of, ikey, place)
    return G


# Emerald Rogue's pages: its maps (include/constants/map_groups.h) in groups 6 to 8, the routes, encounters, boss rooms
# and legendaries' rooms a run strings together; groups 1 to 5 are the hub, its rooms, templates and tile tests
ROGUE_GROUPS = {"KANTO": "Kanto", "JOHTO": "Johto", "SINNOH": "Sinnoh"}
ROGUE_KINDS = {"FIELD": "Field", "FOREST": "Forest", "CAVE": "Cave", "MOUNTAIN": "Mountain", "WATER_FRONT": "Waterfront",
               "URBAN": "Urban", "CHAOS": "Chaos"}
ROGUE_NAMES = {"ETERNA_FOREST": "Eterna Forest", "MT_CORONET": "Mt. Coronet", "IRON_ISLAND": "Iron Island",
               "SILPH_CO": "Silph Co.", "MT_CHIMNEY": "Mt. Chimney", "GALACTIC_HQ": "Galactic HQ", "POKE_BALL_FACTORY": "Poké Ball Factory",
               "BOSS_0": "Gym", "BOSS_8": "Elite Four 1", "BOSS_9": "Elite Four 2", "BOSS_10": "Elite Four 3", "BOSS_11": "Elite Four 4",
               "BOSS_12": "Champion", "BOSS_13": "Final Champion", "BOSS_FINAL": "Hall of Fame", "BOSS_VICTORY_LAP": "Victory Lap",
               "HOOH": "Ho-Oh", "REGI": "Regis", "LAKE_GUARDIAN": "Lake Guardians", "GENERIC_WILD_MON": "Wild Pokémon",
               "SOUTHERN_ISLAND_LATIOS": "Southern Island (Latios)", "SOUTHERN_ISLAND_LATIAS": "Southern Island (Latias)"}


def rogue_pages(r, name_of, ikey):
    """Emerald Rogue's Atlas: each of its route, encounter, boss and legendary maps on a page of its own, grouped (the
    app lists a group's pages where a guide has no overview). A run picks the order and fills the routes with random
    wild Pokémon, trainers and items, so the pages hold the maps and their fixed doors only; an exit whose destination
    the run picks (a warp back to its own map) says so. ADVENTURE_PATHS (the path chooser) and 1x1 stubs are left out."""
    src = open(os.path.join(ROOT, "data-src", "rogue-src", "include", "constants", "map_groups.h")).read()
    consts = {(int(g), int(n)): k for k, n, g in re.findall(r"#define MAP_ROGUE_(\w+)\s+\((\d+) \| \((\d+) << 8\)\)", src)}
    r.at["map_groups"] = A.find_map_groups(r, 9)
    maps = F.read_maps(r)
    r.NMETA, r.NTILE, r.NPAL, r.MTSIZE, r.IDMASK = A.tileset_format(r, maps)
    keep = {c: k for c, k in consts.items() if c[0] >= 6 and c in maps and k != "ADVENTURE_PATHS" and maps[c]["w"] * maps[c]["h"] >= 4}
    kinds = {}  # (group, kind) -> how many: "Field 1", "Field 2", but "Kanto Field"
    for k in keep.values():
        m = re.fullmatch(r"ROUTE_(?:(KANTO|JOHTO)_)?([A-Z_]+?)(\d+)", k)
        if m:
            kinds[m.group(1), m.group(2)] = kinds.get((m.group(1), m.group(2)), 0) + 1

    def page(c, k):
        if k.startswith("ROUTE_"):
            if k.startswith("ROUTE_SINNOH_"):  # Sinnoh's: named for the places they copy
                n = k[13:]
                return "Sinnoh", ROGUE_NAMES.get(n) or "Route " + n
            grp, kind, n = re.fullmatch(r"(?:(KANTO|JOHTO)_)?([A-Z_]+?)(\d+)", k[6:]).groups()
            name = (ROGUE_GROUPS[grp] + " " if grp else "") + ROGUE_KINDS[kind]
            return ROGUE_GROUPS.get(grp, "Routes"), name + (f" {int(n) + 1}" if kinds[grp, kind] > 1 else "")
        if k.startswith("BOSS_"):
            return "Bosses", ROGUE_NAMES[k]
        if c[0] == 8:
            k = k.removeprefix("SPECIAL_")
            return "Legendaries", ROGUE_NAMES.get(k) or re.sub(r"Gen(\d) Mon", r"Gen \1 Pokémon", k.replace("_", " ").title())
        k = k.removeprefix("ENCOUNTER_")
        return "Encounters", ROGUE_NAMES.get(k) or k.replace("_", " ").title()
    pages = {c: page(c, k) for c, k in keep.items()}
    r.at["rogue_consts"] = consts
    ad, imgs = F.build_atlas(r, maps, set(pages), {}, {c: [] for c in pages}, lambda c: (pages[c][1], ""), lambda m: None,
                             name_of, ikey, {})
    order = ["Routes", "Kanto", "Johto", "Sinnoh", "Encounters", "Bosses", "Legendaries"]
    for e in ad["maps"]:
        e.pop("world", None)
        e["region"] = pages[tuple(map(int, e["key"].split(".")))][0]
        for p in e["pins"]:
            if p[0] == "warp" and p[4] and p[4][0] == e["id"]:  # a warp to its own map: where the run sends you on
                p[3], p[4], p[5] = "Exit", [], "To the run's next stop"
    ad.update({"regions": order, "other": []})
    return ad, imgs


# Emerald Rogue's run, as Follow reads it from memory (the Atlas's "This run"). Measured in mGBA on v2.2.1a (SHA-1
# above) on 2026-12-09, one run in: the source (EX-v2.1 + 270 commits) gives the fields' order, but this build's
# structs are larger. gRogueRun: wildEncounters.species, 9 grass + 3 water u16s at 24 (rolled when you pick a route),
# legendarySpecies at 1886 (three in a row found it: Zeraora, Marshadow, Xerneas); adventureRoomId at 2135, 4 later
# than the source has it (it went 0 -> 5 as the run entered room 5). gRogueAdvPath: currentRoomParams (8 bytes), then
# 32 rooms of 16: coords x, y (s8), roomParams.roomIdx at 4, perType at 8 (u16: a boss's trainer, a den's or honey
# tree's species), rngSeed at 12, roomType at 14, connectionMask at 15; then routeHistoryBuffer (18 u16),
# currentRoomType at 556, roomCount at 557. Room 0 is the gym (type 16, trainer 135 = bossTrainerNums[0]).
ROGUE_RUN = {"run": 0x02038334, "wild": 24, "grass": 9, "water": 3, "room": 2135,
             "path": 0x02038B94, "rooms": 8, "roomSize": 16, "count": 557, "x": 0, "idx": 4, "param": 8, "type": 14}
# ADVPATH_ROOM_* (include/constants/rogue.h) and the maps ApplyCurrentNodeWarp sends the fixed ones to
ROGUE_ROOMS = ["", "Route", "Rest stop", "Legendary", "Mini-boss", "Team hideout", "Wild den", "Honey tree", "Game show",
               "Dark deal", "Lab", "Shrine", "Catching contest", "Sign", "Battle sim", "Battle tower", "Boss"]
ROGUE_FIXED = {4: "MINI_BOSS", 6: "DEN", 7: "HONEY_TREE", 8: "GAME_SHOW", 9: "GRAVEYARD", 10: "LAB", 11: "SHRINE",
               12: "CATCHING_CONTEST", 13: "SIGN", 14: "BATTLE_SIM", 15: "BATTLE_TOWER"}


def rogue_run(r, consts, name_of):
    """pack.json "rogueRun": where the run sits in memory (ROGUE_RUN), and what its rooms mean: gRogueRouteTable
    (16-byte routes, the map's group and number at 6 and 8) and the legendary, team and rest-stop gRogue*EncounterInfo
    tables (8-byte entries: encounterId, layout, group, number), each found by its header {u8 count; pointer}."""
    key = {c: f"{c[0]}.{c[1]}" for c in consts}
    for a in (ROGUE_RUN["run"], ROGUE_RUN["path"]):  # the code's literal pools load both, often
        assert r.d.count(struct.pack("<I", a)) > 20, f"{a:#x} isn't one of this ROM's variables"
    routes, enc = None, {}
    for m in re.finditer(rb"[\x01-\xff]\x00\x00\x00[\s\S]{3}[\x08\x09]", r.d):
        o, n = m.start(), r.d[m.start()]
        p = r.ptr(o + 4)
        if o % 4 or p is None or not r.ok(p, 16 * n):
            continue
        if routes is None and all(r.u16(p + 16 * i + 6) == 6 and (6, r.u16(p + 16 * i + 8)) in consts for i in range(n)) and n >= 20:
            routes = [key[6, r.u16(p + 16 * i + 8)] for i in range(n)]
            continue
        ent = [struct.unpack_from("<4H", r.d, p + 8 * i) for i in range(n)]
        if n >= 4 and all((g, mn) in consts for _, _, g, mn in ent) and len({g for _, _, g, _ in ent}) == 1:
            names = {consts[g, mn] for _, _, g, mn in ent}
            kind = "legends" if ent[0][2] == 8 else "teams" if "ENCOUNTER_ROCKET_HIDEOUT" in names else \
                "rests" if "ENCOUNTER_REST_STOP" in names else None
            if kind:
                enc.setdefault(kind, [[name_of.get(e, f"#{e}"), key[g, mn]] if kind == "legends" else key[g, mn] for e, _, g, mn in ent])
    assert routes and routes[22] == "6.24", routes  # the run's room 5: route 22, Johto Urban (6.24), as walked into
    assert enc["legends"][0] == ["Articuno", "8.2"] and "7.0" in enc["rests"] and "7.16" in enc["teams"], enc
    fixed = {t: key[next(c for c, k in consts.items() if k == "ENCOUNTER_" + n)] for t, n in ROGUE_FIXED.items()}
    return dict(ROGUE_RUN, types=ROGUE_ROOMS, routes=routes, fixed=fixed, species={sp: n for sp, n in name_of.items()}, **enc)


def main(args):
    if len(args) != 1 or args[0] not in HACKS:
        sys.exit(__doc__)
    hack = HACKS[args[0]]
    path = os.path.join(ROMS, args[0] + ".gba")
    sha = hashlib.sha1(open(path, "rb").read()).hexdigest()
    if sha != hack["sha1"]:
        print(f"warning: {path} is not the ROM this was checked against (SHA-1 {sha})")
    r = Rom(path)
    print(f"{path}: {r.d[0xA0:0xAC].decode('ascii', 'replace').strip(chr(0))}, pokeemerald-expansion {'.'.join(map(str, r.version))}")
    c = build(r, hack)
    globals()["check_" + args[0]](c)
    c.update({"HACKNAME": hack["name"], "CREDIT": hack["credit"], "PACKDATE": hack["date"], "PACKREV": hack.get("rev", 0)})
    import_romdocs.import_guide(hack["slug"], {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    print(f"{len(c['DX'])} Pokémon, {len(c['DATA'])} areas with {sum(len(a['rows']) for a in c['DATA'])} encounter tables, "
          f"{len(c['ITEMS'])} items ({locs} with places), {len(c['SPR'])} sprite sets, {len(c['ITIMG'])} item icons, "
          f"{len(c['EDGES'])} evolutions")


def check_imperium(c):
    """Emerald Imperium: checked against its fan dex (github.com/miriamlefae/eidex, built from the hack's source):
    every species' stats, abilities and level-up moves (all 1534 equal), and 145 wild tables equal (the rest its
    forms' names, or a table changed since: Ever Grande City's Shroodle)."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    b = dx["bulbasaur"]
    assert b["s"] == [45, 49, 49, 65, 65, 45] and b["t"] == ["grass", "poison"] and [a[0] for a in b["ab"]] == ["Overgrow", "Chlorophyll"]
    assert b["lv"][:3] == [[1, "m33"], [3, "m45"], [7, "m73"]] and b["eggm"][0] == "m130"
    tms = {m for _, m in b["tm"]} | set(b["tu"])
    assert {"m182", "m92", "m216"} <= tms  # Protect, Toxic, Return: Imperium's universal moves (sUniversalMoves)
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("bulbasaur", "ivysaur")] == "Lv. 16" and edges[("charizard", "mega-charizard-x")].startswith("Mega Evolution")
    assert edges[("eevee", "sylveon")] == "Level up with high friendship, knowing a Fairy-type move"
    assert not any("method" in t for t in edges.values())
    r101 = next(a for a in c["DATA"] if a["name"] == "Route 101")
    assert next(x for x in r101["rows"] if x["m"] == "Walk")["d"][:4] == [["Shinx", 20, "L2-5"], ["Poochyena", 20, "L2-5"],
                                                                          ["Pidgey", 10, "L2-5"], ["Blipbug", 10, "L2-5"]]
    ad = c["ATLASDATA"]
    party = {p[3]: ad["trainers"][p[6]] for m in ad["maps"] for p in m["pins"] if p[0] == "trainer"}
    assert party["Youngster Calvin"]["mons"] == [["Poochyena", 5]] and party["Leader Roxanne"]["mons"][0] == ["Rhyhorn", 14]
    assert {"Littleroot Town", "Route 101", "Sootopolis City", "Cave of Origin"} <= {m["name"] for m in ad["maps"]}
    print("  Emerald Imperium checks passed")


def check_valiant(c):
    """Pokémon Valiant (Beta 4, expansion 1.16.1): Lavan's maps alone (Hoenn's stay in the ROM unused), its route
    tables, trainers and Leaders, read as its build lays them out (52-byte trainers, 1.16's portrait table)."""
    F.common_checks(c)
    names = {m["name"] for m in c["ATLASDATA"]["maps"]}
    assert {"Hawam City", "Route A", "Peaks of Arbel", "Median Sea"} <= names and not names & {"Littleroot Town", "Route 101"}
    ra = next(a for a in c["DATA"] if a["name"] == "Route A")
    assert next(x for x in ra["rows"] if x["m"] == "Walk")["d"][:2] == [["Poochyena", 20, "L3"], ["Zigzagoon", 20, "L3"]]
    ad = c["ATLASDATA"]
    party = {p[3]: ad["trainers"][p[6]]["mons"] for m in ad["maps"] for p in m["pins"] if p[0] == "trainer"}
    assert party["Youngster Dor"] == [["Skitty", 5]] and sum(n.startswith("Leader ") for n in party) >= 8 and ad["portraits"]
    tms = [i["n"] for i in c["ITEMS"] if re.match(r"(TM|HM)\d", i["n"])]
    assert len(tms) == 58 and "TM01 Focus Punch" in tms
    print("  Pokémon Valiant checks passed")


def check_heartandsoul(c):
    """Pokémon Heart & Soul (2.0, expansion 1.15.2): Johto's routes as HGSS has them, by day and night (its morning
    slots are empty), names from a region map whose section 0 is blank, trainers from its 52-byte records."""
    F.common_checks(c)
    r29 = next(a for a in c["DATA"] if a["name"] == "Route 29")
    walk = dict((tuple(l), t) for l, t in next(x for x in r29["rows"] if x["m"] == "Walk")["g"])
    assert walk[("Day",)][0] == ["Pidgey", 50, "L2-3"] and walk[("Night",)][0][0] == "Hoothoot"
    ad = c["ATLASDATA"]
    party = [(p[3], ad["trainers"][p[6]]["mons"]) for m in ad["maps"] for p in m["pins"] if p[0] == "trainer"]
    assert ("Youngster Joey", [["Rattata", 4]]) in party and any(n == "Leader Falkner" for n, _ in party) and ad["portraits"]
    assert {"New Bark Town", "Route 29", "Pallet Town", "Mt. Silver"} <= {m["name"] for m in ad["maps"]}
    print("  Pokémon Heart & Soul checks passed")


def check_emeraldrogue(c):
    """Emerald Rogue: a Pokédex, and its maps as pages (its routes' order and contents are random). Mega Raichu X's
    stats as its source has them (src/data/pokemon/species_info/gen_1.h), Bulbasaur's moves from its profile, TMs from
    their items."""
    dx = {e["k"]: e for e in c["DX"]}
    assert not c["DATA"] and len(dx) == len(c["DX"]) > 1200
    ms = {(m["region"], m["name"]): m for m in c["ATLASDATA"]["maps"]}
    assert len(ms) == len(c["ATLASDATA"]["maps"]) == 102 and not any("world" in m or m["wl"] for m in ms.values())
    assert {("Kanto", "Kanto Urban 2"), ("Sinnoh", "Route 205"), ("Routes", "Field 1"), ("Bosses", "Hall of Fame"),
            ("Legendaries", "Ho-Oh"), ("Encounters", "Silph Co.")} <= set(ms), sorted(ms)
    assert not any(p[0] in ("item", "trainer", "pokemon") for m in ms.values() for p in m["pins"])
    assert any(p[0] == "warp" and p[3] == "Exit" and not p[4] for p in ms["Routes", "Field 1"]["pins"])
    b = dx["bulbasaur"]
    assert b["s"] == [45, 49, 49, 65, 65, 45] and b["t"] == ["grass", "poison"] and [a[0] for a in b["ab"]] == ["Overgrow", "Chlorophyll"]
    assert b["lv"][:3] == [[1, "m33"], [1, "m45"], [3, "m22"]] and ["TM06", "m92"] in b["tm"] and b["tu"]
    assert dx["mega-raichu-x"]["s"] == [60, 135, 95, 90, 95, 110] and dx["mega-raichu-x"]["ab"][0][0] == "Electric Surge"
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("bulbasaur", "ivysaur")] == "Lv. 16" and edges[("charizard", "mega-charizard-x")].startswith("Mega Evolution")
    assert edges[("nincada", "shedinja")] and not any("method" in t or a == b for (a, b), t in edges.items())
    assert c["MV"]["m1"]["n"] == "Pound" and c["MV"]["m1"]["d"] and {"TM01 Focus Punch", "HM03 Surf"} <= {i["n"] for i in c["ITEMS"]}
    print("  Emerald Rogue checks passed")


if __name__ == "__main__":
    main(sys.argv[1:])
