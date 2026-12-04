#!/usr/bin/env python3
"""Builds a guide pack from a FireRed hack rebuilt from pret/pokefirered's source (a "decomp" hack), by reading its ROM.

  python3 tools/import_frdecomp.py animeversion     # data-src/roms/animeversion.gba -> data-src/packs/anime-version/
  python3 -I tools/make_pack.py data-src/packs/anime-version data-src/packs-out

A decomp hack is compiled anew, so FireRed's code sits elsewhere and tools/import_frrom.py's pointer sites (SITES) hold
other code. Each table is found instead by what it holds, as pret's source (data-src/pokefirered) writes it: a name
table by two names a field apart (Bulbasaur, then Ivysaur 11 bytes on), a struct table by a known entry (Bulbasaur's
base stats after the empty entry 0, Pound after the empty move 0), a pointer table by where its first entries point
(the description of Pound), and the map, wild, trainer and portrait tables by their shape (tools/import_romatlas.py).
Each address is printed, and find_tables() asserts what it checks. The guide is then built by import_frrom.build(),
with this hack's item record (HACKS "item": the hack grew struct Item) and bag pockets.
"""
import hashlib, os, re, struct, sys

import import_frrom as F
import import_romatlas as A
import import_romdocs

KANTO_MAPSEC = F.KANTO_MAPSEC

# item: struct Item as the hack has it: (size, name length, price, description, pocket); dex: struct PokedexEntry's
# (category length, height, weight, description); evos: its evolution methods after FireRed's (import_frrom.build()).
# pockets: the bag's pockets, POCKET_* order (an item's pocket - 1)
HACKS = {
    "animeversion": {"slug": "anime-version", "name": "Anime Version", "sha1": "a3a04fa4508fb53e8fbd51bb1f0df394d0572152",
                     "credit": "Pokédex, encounters, items, maps and sprites read from the Anime Version ROM (by HeavenAngle, "
                               "on Recharged Yellow by Jaizu), using the pret FireRed decompilation for its formats.",
                     "date": "2026-12-03", "rev": 0, "connected_first": True,  # the ROM file's date: it shows no version
                     # 48 bytes: an 18-byte name, no itemId; price 18, holdEffect 20, description 24, pocket 30
                     "item": (48, 18, 18, 24, 30),
                     # its evolution method 16 (Clamperl's): the Linking Cord used while it holds DeepSeaTooth / Scale
                     "evos": {16: "Use {item} while it holds {uitem}"},
                     # struct PokedexEntry: a 14-byte category, height 14, weight 16, description 20 (0x24 bytes still)
                     "dex": (14, 14, 16, 20),
                     "pockets": ["Items", "Medicine", "Poké Balls", "TMs & HMs", "Berries", "Key Items"],
                     # its GetCurrentMapWildMonHeaderId (hooked, 0x97A3C68): from 6:00 to 19:59 (a clock byte 6-19)
                     # it looks for the map's header from header 112, else from header 0
                     "day_headers": 112, "dayparts": [["Day", "6:00 AM – 7:59 PM"], ["Night", "8:00 PM – 5:59 AM"]],
                     # the travel menu that takes the player to the Orange Islands (at 0x92B2EF5, no map's script
                     # leads to it: a key item's, it seems): its warps' maps are reached too
                     "seed_scripts": [0x12B2EF5], "mapsecs": (0x01, 0xD5),
                     "regions": [("Orange Islands", [(0x01, KANTO_MAPSEC)])],
                     # its struct Trainer, packed in 36 bytes: class, pic, name, party size (low 3 bits), the party's
                     # pointer; a party member 32 bytes, species at 20 and level at 26 (Brock: Geodude 12, Onix 14).
                     # Its gTrainerClassNames isn't FireRed's 13-byte table: pins show trainers by name only
                     "trainers": {"anchor": "Brock", "stride": 36, "party": 13, "size": (12, 0), "class": -3, "pic": -1,
                                  "mon": (32, 20, 26)}},
    # Anime Version's base: the same engine, tables at the same addresses (its trainers the 885 Anime Version keeps)
    "rechargedyellow": {"slug": "recharged-yellow", "name": "Recharged Yellow", "sha1": "ed60654d7525ba005bfc8f799bf0ecba2ef08a2e",
                        "credit": "Pokédex, encounters, items, maps and sprites read from the Recharged Yellow ROM (by Jaizu), "
                                  "using the pret FireRed decompilation for its formats.",
                        "date": "2026-06-12", "rev": 0, "connected_first": True},  # the ROM file's date: it shows no version
}
for k in ("item", "evos", "dex", "pockets", "trainers"):
    HACKS["rechargedyellow"][k] = HACKS["animeversion"][k]


def variants(s):
    return list(dict.fromkeys((s, s.upper())))


def name_table(r, first, second, size):
    """Where a table of size-byte names starts whose entry 1 is first and entry 2 second (entry 0 a placeholder):
    candidates in the case the hack writes them, title case first."""
    out = []
    for a, b in zip(variants(first), variants(second)):
        for m in re.finditer(re.escape(A.enc(a) + b"\xff"), r.d):
            if r.d[m.start() + size:m.start() + size + len(b) + 1] == A.enc(b) + b"\xff":
                out.append(m.start() - size)
    return out


def text_ptrs(r, s, end=True):
    """Aligned pointers to the text s (as written, or in capitals); end=False: to text starting with s."""
    out = []
    for v in variants(s):
        for m in re.finditer(re.escape(A.enc(v) + b"\xff" * end), r.d):
            p = struct.pack("<I", m.start() + 0x08000000)
            out += [x.start() for x in re.finditer(re.escape(p), r.d) if x.start() % 4 == 0]
    return out


def aligned(r, pat, align=4):
    return [m.start() for m in re.finditer(re.escape(pat), r.d) if m.start() % align == 0]


def find_tables(r):
    """r.at: every table import_frrom.build() reads, found by its content; r.start: the new game's map."""
    at = r.at
    one = lambda name, xs: xs[0] if len(set(xs)) == 1 else (_ for _ in ()).throw(AssertionError(f"{name}: {[hex(x) for x in xs]}"))

    at["species_names"] = name_table(r, "Bulbasaur", "Ivysaur", 11)[0]
    at["move_names"] = name_table(r, "Pound", "Karate Chop", 13)[0]
    at["ability_names"] = name_table(r, "Stench", "Drizzle", 13)[0]
    at["type_names"] = next(x - 7 for x in name_table(r, "Normal", "Fight", 7) if A.is_text(r, x + 7 + 7))  # entry 0 is Normal
    # gSpeciesInfo (28 bytes): entry 0 empty, Bulbasaur 45/49/49/45/65/65, Grass/Poison
    at["species_info"] = one("species_info", [o - 28 for o in aligned(r, bytes.fromhex("2d31312d41410c03"))
                                              if not any(r.d[o - 28:o])])
    # gBattleMoves (12 bytes): move 0 empty, Pound (effect 0, power 40, Normal, 100%, 35 PP), Karate Chop (power 50, Fighting)
    at["moves"] = one("moves", aligned(r, bytes(12) + bytes.fromhex("002800642300000033000000 2b320164")))
    at["move_descs"] = one("move_descs", [o for o in text_ptrs(r, "Pounds the foe with", False)
                                          if r.text(r.ptr(o)).startswith("Pounds the foe with forelegs or tail")])
    # (Anime Version holds two copies; the one next to the names)
    at["ability_descs"] = min(text_ptrs(r, "No special ability."), key=lambda o: abs(o - at["ability_names"]))
    # gEvolutionTable (5 x 8 bytes): Bulbasaur to Ivysaur (2) at Lv. 16 (EVO_LEVEL 4), Ivysaur to Venusaur (3) at 32
    at["evolutions"] = one("evolutions", [o - 40 for o in aligned(r, bytes.fromhex("04001000020000000000000000000000"))
                                          if r.d[o + 40:o + 46] == bytes.fromhex("040020000300") and not any(r.d[o - 40:o])])
    # gLevelUpLearnsets: each species' pointer to its moves ((level << 9) | move, ended by 0xFFFF); entries 0 and 1 both
    # Bulbasaur's (level_up_learnset_pointers.h), which starts with Tackle at 1 and Growl at 4
    at["learnsets"] = one("learnsets", [p - 4 for o in aligned(r, bytes.fromhex("21022d08"), 2)
                                        for p in aligned(r, struct.pack("<I", o + 0x08000000)) if r.ptr(p - 4) == o])
    # sTMHMMoves: the 8 HMs (Cut, Fly, Surf, Strength, Flash, Rock Smash, Waterfall, Dive) after the TMs, as many as
    # the item table has
    hms = aligned(r, struct.pack("<8H", 15, 19, 57, 70, 148, 249, 127, 291), 2)
    nmoves = F.count_names(r, at["move_names"], 13)
    at["tm_moves"] = one("tm_moves", [o - 2 * r.ntm for o in hms if all(0 < r.u16(o - 2 * k) < nmoves for k in range(1, r.ntm + 1))])
    # sTutorMoves (Mega Punch... Substitute, then a hack's more), as many as come before the zeros padding it to a word;
    # sTutorLearnsets right after it (party_menu.c): 2, 4 or 8 bytes a species, entry 0 empty
    def tutors(o):
        n = 0
        while r.u16(o + 2 * n):
            n += 1
        size = 2 if n <= 16 else 4 if n <= 32 else 8
        compat = o + 2 * n + (-(o + 2 * n)) % min(size, 4)  # (8 bytes: two u32s, word-aligned)
        return n, size, compat
    tut = [o for o in aligned(r, struct.pack("<15H", 5, 14, 25, 34, 38, 68, 69, 102, 118, 135, 138, 86, 153, 157, 164), 2)
           if not any(r.d[tutors(o)[2]:tutors(o)[2] + tutors(o)[1]]) and any(r.d[tutors(o)[2] + tutors(o)[1]:tutors(o)[2] + 2 * tutors(o)[1]])]
    at["tutor_moves"] = one("tutor_moves", tut)
    n, size, at["tutor_compat"] = tutors(at["tutor_moves"])
    r.TUTORS = (n, size)
    # sTMHMLearnsets (8 bytes a species): entry 0 empty, then FireRed's Bulbasaur, Ivysaur
    v = F.Rom(os.path.join(F.ROMS, "firered.gba"))
    bulba = v.d[v.at["tm_compat"] + 8:v.at["tm_compat"] + 24]  # FireRed's Bulbasaur and Ivysaur
    at["tm_compat"] = one("tm_compat", [o - 8 for o in aligned(r, bulba) if not any(r.d[o - 8:o])])
    # gEggMoves: 20000 + species, then its moves; Bulbasaur's list first, Charmander's (20004) next, ended by 0xFFFF
    def eggs_ok(o):
        vals = struct.unpack_from("<20H", r.d, o)
        return vals[0] == 20001 and 20004 in vals and all(v < nmoves or 20000 < v < 22000 for v in vals[:vals.index(20004)])
    at["egg_moves"] = one("egg_moves", [o for o in aligned(r, b"\x21\x4e", 2) if eggs_ok(o)])
    # pokemon.c's sSpeciesToHoennPokedexNum, sSpeciesToNationalPokedexNum, sHoennToNationalOrder, one after another:
    # each starts 1, 2... 251 in Anime Version (its Hoenn numbers are national ones), so the national table is the
    # second; FireRed's starts so alone
    dex = aligned(r, struct.pack("<251H", *range(1, 252)), 2)
    at["dex_num"] = dex[1] if len(dex) == 3 else one("dex_num", dex)
    # gPokedexEntries (0x24 bytes): entry 1 "Seed", entry 4 "Lizard"
    seed = [o - 0x24 for v_ in variants("Seed") for o in aligned(r, A.enc(v_) + b"\xff", 1)
            if r.d[o + 3 * 0x24:o + 3 * 0x24 + 7] in (A.enc("Lizard") + b"\xff", A.enc("LIZARD") + b"\xff")]
    at["dex_entries"] = one("dex_entries", seed)
    # sprites (data.c): CompressedSpriteSheets {LZ77 data, 0x800, species} for species 0, 1, 2... (a front picture may
    # hold two frames, as Emerald's do), CompressedSpritePalettes {LZ77 data, species}. gMonBackPicTable is the sheet
    # table right before gMonPaletteTable, gMonShinyPaletteTable (tags species + SPECIES_SHINY_TAG, 500) right after
    # that; gMonFrontPicTable the other sheet table as long, the one the code points to most (Anime Version keeps
    # FireRed's front pictures, unused, beside the two-frame ones it shows)
    def run(o, tag, size=None):
        n = 0
        while r.ptr(o + 8 * n) is not None and r.d[r.ptr(o + 8 * n)] == 0x10 and r.u16(o + 8 * n + 4 + 2 * (size is not None)) == tag + n \
                and (size is None or r.u16(o + 8 * n + 4) in (size, 2 * size)):  # (a trainer pair's picture is twice the size)
            n += 1
        return n
    allsheets = [m.start() for m in re.finditer(rb"...[\x08\x09]\x00\x08\x00\x00...[\x08\x09]\x00\x08\x01\x00", r.d, re.S)
                 if m.start() % 4 == 0 and r.u32(r.ptr(m.start() + 8)) >> 8 in (0x800, 0x1000)]
    sheets = {o: run(o, 0, 0x800) for o in allsheets if run(o, 0, 0x800) >= 400}
    at["back_pics"] = one("back_pics", [o for o, n in sheets.items() if run(o + 8 * n, 0) == n and run(o + 16 * n, 500) == n])
    nsp = sheets[at["back_pics"]]
    at["palettes"], at["shiny_palettes"] = at["back_pics"] + 8 * nsp, at["back_pics"] + 16 * nsp
    refs = lambda o: len(aligned(r, struct.pack("<I", o + 0x08000000)))
    at["front_pics"] = max((o for o, n in sheets.items() if n == nsp and o != at["back_pics"]), key=refs)
    # gItems: entry 1 Master Ball, entry 2 Ultra Ball, at the hack's record size
    size = r.ITEM[0]
    at["items"] = one("items", [o for o in name_table(r, "Master Ball", "Ultra Ball", size)])
    # gItemIconTable: {icon, palette} for item 0 (the "?"), Master Ball, Ultra Ball...: LZ77 icons of 3 x 3 tiles
    # (0x120 bytes) and LZ77 palettes; the longest run of them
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
    at["item_icons"] = best[1]
    # FireRed's sMapNames: pointers to each map section's name from Kanto's first (Pallet Town, then Viridian City)
    at["map_names"] = one("map_names", [o for o in text_ptrs(r, "Pallet Town") if r.ptr(o + 4) is not None
                                        and F.key_of(r.text(r.ptr(o + 4), 20)) == "viridian-city"])
    at["map_groups"] = A.find_map_groups(r)
    # gWildMonHeaders: {group, num, land, water, Rock Smash, fishing}, ended by group 0xFF: a run of them the code
    # points to (a hack's leftover copies are not). HACKS "day_headers": where the day's headers start, the game
    # looking from there by day and from the first by night (Anime Version)
    def hdr(o):
        return r.d[o + 2:o + 4] == b"\0\0" and all(r.ptr(o + 4 + 4 * j) is not None or not r.u32(o + 4 + 4 * j) for j in range(4))
    def table_ok(o):  # headers up to the 0xFF, at least 20 of them with Pokémon
        k = full = 0
        while r.d[o + 20 * k] != 0xFF:
            if not hdr(o + 20 * k):
                return False
            full += any(r.u32(o + 4 + 20 * k + 4 * j) for j in range(4))
            k += 1
        return full >= 20
    wild = [m.start() for m in re.finditer(rb"(?:[\x00-\x7f][\x00-\xff]\x00\x00(?:...[\x08\x09]|\x00{4}){4}){10,}", r.d, re.S)
            if m.start() % 4 == 0 and table_ok(m.start()) and aligned(r, struct.pack("<I", m.start() + 0x08000000))]
    w = one("wild", wild)
    if r.day_headers:
        at["wild"] = w + 20 * r.day_headers
        r.night_wild = {}
        for k in range(r.day_headers):
            r.night_wild.setdefault((r.d[w + 20 * k], r.d[w + 20 * k + 1]), w + 20 * k)
    else:
        at["wild"] = w
    # gTrainers: Gen 3's 40-byte struct Trainer (import_romatlas.find_trainers()), or the hack's own (HACKS "trainers",
    # import_romatlas.Rom.trainer_info()'s layout, offsets from the name): the longest run of records around the anchor's
    t = r.layout
    if t is None:
        found = A.find_trainers(r)
        assert found, "no trainers"
        at["trainers"], count = found
    else:
        def rec(n):  # a record: a name (or none), its party pointer (or none)
            return r.ok(n, 24) and (A.is_text(r, n, 12) or r.d[n] == 0xFF or not any(r.d[n:n + 12])) and \
                (r.ptr(n + t["party"]) is not None or not any(r.d[n + t["party"]:n + t["party"] + 4]))
        runs = []
        for m in re.finditer(re.escape(A.enc(t["anchor"]) + b"\xff"), r.d):
            n = m.start()
            while rec(n - t["stride"]):
                n -= t["stride"]
            k = 0
            while rec(n + t["stride"] * k):
                k += 1
            runs.append((k, n))
        count, at["trainers"] = max(runs)
    # gTrainerFrontPicTable: sheets as the Pokémon's, of fewer pictures, gTrainerFrontPicPaletteTable right after it;
    # the longest (Anime Version keeps Recharged Yellow's 169 pictures and has its own table of 184)
    pics = [(run(o, 0, 0x800), o) for o in allsheets if run(o, 0, 0x800) < nsp and run(o + 8 * run(o, 0, 0x800), 0) >= run(o, 0, 0x800)]
    if pics:
        k, at["trainer_pics"] = max(pics)
        at["trainer_pals"] = at["trainer_pics"] + 8 * k
    # gTrainerClassNames (13 bytes): Youngster is class 57 and Leader 84, as in FireRed
    cls = [m.start() - 13 * 57 for v_ in variants("Youngster") for m in re.finditer(re.escape(A.enc(v_) + b"\xff"), r.d)
           if r.name(m.start() - 13 * 57 + 13 * 84, 13) == "Leader"]
    if cls:
        at["trainer_class_names"] = one("trainer_class_names", cls)
    # WarpToPlayersRoom: SetWarpDestination(group, num, -1, x, y); WarpIntoMap(): a small function whose two calls are
    # followed by add sp, #4; pop {r0}; bx r0, its arguments set before them (movs r0, #group; movs r1, #num; movs r2, #1;
    # negs r2, r2; movs r3, #x) in whatever order the compiler chose (Anime Version's is not agbcc's)
    starts = []
    for m in re.finditer(rb"\x01\xb0\x01\xbc\x00\x47", r.d):
        e = m.start() - 8
        if e % 2 or r.d[e + 1] & 0xF8 != 0xF0 or r.d[e + 5] & 0xF8 != 0xF0:  # two bl
            continue
        ins = {}
        for h in range(e - 20, e, 2):
            ins.setdefault(r.d[h + 1], r.d[h])
        if ins.get(0x22) == 1 and ins.get(0x42) == 0x52 and 0x20 in ins and 0x21 in ins and 0x23 in ins and r.d[e - 22:e].count(b"\x00\xb5"):
            starts.append((ins[0x20], ins[0x21]))
    r.start = one("new game warp", starts)


class Rom(A.Rom):
    def __init__(self, path, hack):
        super().__init__(path)
        assert self.game == "fr", f"{path}: not built on FireRed"
        self.rev = 0
        self.ITEM = hack.get("item", F.Rom.ITEM)
        self.layout = hack.get("trainers")
        self.DEX = hack.get("dex")
        self.day_headers = hack.get("day_headers")
        self.seeds = [w for o in hack.get("seed_scripts", []) for w in F.script_facts(self, o)[4] if w != "ferry"]
        if "mapsecs" in hack:
            self.MAPSECS = hack["mapsecs"]
        self.ntm = 50  # shortcut: FireRed's 50 TMs before the HMs in sTMHMMoves; a hack with more needs its count here


def main(args):
    if len(args) != 1 or args[0] not in HACKS:
        sys.exit(__doc__)
    hack = HACKS[args[0]]
    path = os.path.join(F.ROMS, args[0] + ".gba")
    sha = hashlib.sha1(open(path, "rb").read()).hexdigest()
    if sha != hack["sha1"]:
        print(f"warning: {path} is not the ROM this was checked against (SHA-1 {sha})")
    r = Rom(path, hack)
    print(f"{path}: {r.d[0xA0:0xAC].decode('ascii', 'replace').strip(chr(0))}, a pokefirered build")
    find_tables(r)
    c = F.build(r, sevii=hack.get("sevii", "Sevii Islands"), names=hack.get("names"), connected_first=hack.get("connected_first", False),
                kanto=hack.get("kanto", "Kanto"), evos=hack.get("evos"), regions=hack.get("regions"))
    if "pockets" in hack:
        c["ITCATS"] = hack["pockets"]
    c["DAYPARTS"] = hack.get("dayparts", [])
    globals()["check_" + args[0]](c)
    c.update({"HACKNAME": hack["name"], "CREDIT": hack["credit"], "PACKDATE": hack["date"], "PACKREV": hack.get("rev", 0)})
    import_romdocs.import_guide(hack["slug"], {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    print(f"{len(c['DX'])} Pokémon, {len(c['DATA'])} areas with {sum(len(a['rows']) for a in c['DATA'])} encounter tables, "
          f"{len(c['ITEMS'])} items ({locs} with places), {len(c['SPR'])} sprite sets, {len(c['ITIMG'])} item icons, "
          f"{len(c['EDGES'])} evolutions, moves {'with' if c['split'] else 'without'} a physical/special split")


def check_rechargedyellow(c):
    """Recharged Yellow: facts read by hand from the ROM (its tables are where Anime Version's are)."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert c["start"] == (4, 1) and len(dx) == len(c["DX"]) == 386
    assert dx["pikachu"]["s"] == [35, 55, 30, 50, 40, 90] and dx["bulbasaur"]["cat"] == "Seed" and dx["bulbasaur"]["w"] == 69
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("kadabra", "alakazam")] == "Use Linking Cord" and edges[("golbat", "crobat")] == "Level up with high friendship"
    assert not any("method" in t for t in edges.values())
    items = {i["k"]: i for i in c["ITEMS"]}
    assert items["potion"]["pr"] == 300 and c["ITCATS"][items["potion"]["c"]] == "Medicine" and items["tm01"]["n"] == "TM01 Focus Punch"
    # Route 1 (3.19): Pidgey, Rattata, Oddish, Bellsprout (no night tables: GetCurrentMapWildMonHeaderId is FireRed's)
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")["rows"][0]
    assert r1["d"] == [["Pidgey", 40, "L3"], ["Rattata", 30, "L2-3"], ["Oddish", 15, "L2-3"], ["Bellsprout", 15, "L3-5"]] and r1["n"] == "same", r1
    # Pewter Gym (6.2): Brock, trainer 414 of its 885: Geodude 12, Omanyte 13, with his portrait
    atlas = {m["key"]: m for m in c["ATLASDATA"]["maps"]}
    brock = next(p for p in atlas["6.2"]["pins"] if p[0] == "trainer" and p[3] == "Brock")
    t = c["ATLASDATA"]["trainers"][brock[6]]
    assert t["mons"] == [["Geodude", 12], ["Omanyte", 13]] and t["pic"] is not None, t
    assert {m.get("region") for m in atlas.values()} == {None, "Kanto"}
    print("  Recharged Yellow checks passed")


def check_animeversion(c):
    """Anime Version: facts read by hand from the ROM (offsets as find_tables() prints them)."""
    F.common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert c["start"] == (4, 1) and len(dx) == len(c["DX"]) == 387  # Kanto's 386 and Crystal Onix
    assert dx["bulbasaur"]["s"] == [45, 49, 49, 65, 65, 45] and dx["bulbasaur"]["cat"] == "Seed" and (dx["bulbasaur"]["h"], dx["bulbasaur"]["w"]) == (7, 69)
    assert dx["bulbasaur"]["lv"][:2] == [[1, "m33"], [4, "m45"]] and dx["bulbasaur"]["tx"].startswith("It can go for days")
    # species 252: Onix's number, Ice/Ground (gSpeciesInfo + 28 * 252: 41 60 a0 32 1e 46 0f 04)
    assert dx["onix-ice-ground"]["no"] == 95 and dx["onix-ice-ground"]["s"] == [65, 96, 160, 30, 70, 50]
    # 42 tutor moves (sTutorMoves: Emerald's 30 and 12 more), 8 bytes of flags a species: Bulbasaur 0x25B4409A
    assert "m14" in dx["bulbasaur"]["tu"] and len(dx["bulbasaur"]["tu"]) == bin(0x25B4409A).count("1")
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("kadabra", "alakazam")] == "Use Linking Cord" and edges[("bulbasaur", "ivysaur")] == "Lv. 16"
    assert edges[("clamperl", "huntail")] == "Use Linking Cord while it holds DeepSeaTooth" and not any("method" in t for t in edges.values())
    items = {i["k"]: i for i in c["ITEMS"]}
    assert items["potion"]["pr"] == 300 and c["ITCATS"][items["potion"]["c"]] == "Medicine" and c["ITCATS"][items["orange-pass"]["c"]] == "Key Items"
    assert items["tm01"]["n"] == "TM01 Focus Punch" and c["ITCATS"][items["linking-cord"]["c"]] == "Key Items"
    # Route 1 (3.19): header 112 on (day) Pidgey, Rattata, Spearow; header 0 on (night) Zubat and Rattata
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")["rows"][0]
    assert r1["d"] == [["Pidgey", 34, "L2-4"], ["Rattata", 34, "L2-4"], ["Spearow", 32, "L3-5"]], r1
    assert r1["n"] == [["Zubat", 66, "L2-5"], ["Rattata", 34, "L2-4"]], r1["n"]
    areas = {a["name"] for a in c["DATA"]}
    assert {"Pallet Town", "Viridian Forest", "Valencia Island", "Shamouti Island", "Trovitopolis"} <= areas
    atlas = {m["key"]: m for m in c["ATLASDATA"]["maps"]}
    assert {m.get("region") for m in atlas.values()} >= {"Kanto", "Orange Islands"}
    # Pewter Gym's Brock: his script's first battle, trainer 751 (Rhydon, Kabutops, Omastar, Aerodactyl, Golem at 51,
    # Onix at 53; trainer 10 is the Geodude 12, Onix 14 one), with his portrait
    brock = [p for m in atlas.values() for p in m["pins"] if p[0] == "trainer" and p[3] == "Brock"]
    assert brock and c["ATLASDATA"]["trainers"][brock[0][6]]["mons"][-2:] == [["Golem", 51], ["Onix", 53]], brock
    assert c["ATLASDATA"]["trainers"][brock[0][6]]["pic"] is not None
    print("  Anime Version checks passed")


if __name__ == "__main__":
    main(sys.argv[1:])
