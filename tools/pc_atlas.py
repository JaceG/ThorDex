"""The Atlas for the Polished Crystal guide (tools/import_pc.py): every map drawn from the game's own blocks, tiles and
palettes, the outdoor maps placed on one overview per region by their connections, and pins from each map's events.

It builds what a ROMDocs page holds in <script id="atlasdata"> / "atlasimgs" (see import_romdocs.import_atlas):
maps [{id, key, name, w, h, crop, links, part, wl, ws, pins, im, world, region, roomLabel}], trainers, portraits.
Maps are drawn at 1x (8-px tiles, 32-px blocks), as the game draws them by day: a map that is always dark (a cave)
keeps its own time of day. Event coordinates are 16-px steps; a pin sits at the middle of its step.
"""
import base64, os, re, subprocess, sys, tempfile

BLOCK, STEP = 32, 16
DIRS = {"north": "North", "south": "South", "west": "West", "east": "East"}
TOD = {"PALETTE_AUTO": 1, "PALETTE_DAY": 1, "PALETTE_NITE": 2, "PALETTE_MORN": 0, "PALETTE_EVE": 3}  # MORN DAY NITE EVE
NO_ROOF_PALS = {"TILESET_SNOWTOP_MOUNTAIN", "TILESET_FOREST", "TILESET_FARAWAY_ISLAND"}  # LoadMapPals' exceptions


def build(P, ctx):
    """(ATLASDATA, ATLASIMGS). P: the import_pc module (its source readers); ctx: what import_pc already worked out,
    and what another game on this engine does its own way (tools/import_lav.py), each left out is Polished Crystal's:
    first_tileset, no_roof_from (the first tileset without roof tiles), roof_envs, no_roof_pals, pal_file (where
    TilesetBGPalette and RoofPals are), name (text to names), objects (a map line -> x, y, type, script), parties
    (ctx -> {(class, id): party}), region_of (a landmark's index -> its region)."""
    lines, args, code = P.lines, P.args, P.code
    maps, landmark = ctx["maps"], ctx["landmark"]
    event_flag = sys.modules["import_romdocs"].event_flags(P.SRC)  # the item finder: hidden items' event flags

    # ---------- the game's map table, with what drawing needs ----------
    consts = [args(l, "map_const")[0] for l in lines("constants/map_constants.asm") if args(l, "map_const") and len(args(l, "map_const")) == 3]
    group, number, groups = {}, {}, 0
    for l in lines("constants/map_constants.asm"):
        if code(l) == "newgroup":
            groups += 1
        a = args(l, "map_const")
        if a and len(a) == 3:
            group[a[0]] = groups
            number[a[0]] = sum(g == groups for g in group.values())  # from 1 within its group, as map_const counts
    rows = [(args(l, "map"), l) for l in lines("data/maps/maps.asm") if args(l, "map") and len(args(l, "map")) == 8]
    info = {}
    for c, (a, line) in zip(consts, rows):
        info[c] = {"camel": a[0], "tileset": a[1], "env": a[2], "lm": a[4], "tod": TOD.get(a[7], 1),
                   "stitch": (a[2] in ("TOWN", "ROUTE", "ISOLATED") and "no-stitch" not in line) or "yes-stitch" in line}
    dims = {c: (int(w), int(h)) for c, w, h in (args(l, "map_const") for l in lines("constants/map_constants.asm")
                                                  if args(l, "map_const") and len(args(l, "map_const")) == 3)}

    # block data and connections (data/maps/attributes.asm; fake_connection is there for map-stitching tools)
    blk_file, pending = {}, []
    for l in lines("data/maps/blocks.asm"):
        pending += re.findall(r"^(\w+)_BlockData:", l)
        m = re.search(r'INCBIN "(maps/\w+\.ablk)', l)
        if m:
            blk_file.update((x, m.group(1)) for x in pending)
            pending = []
    conns, cur = {}, None
    for l in lines("data/maps/attributes.asm"):
        a = args(l, "map_attributes")
        if a:
            cur = a[1]
            conns[cur] = []
        for kind in ("connection", "fake_connection"):
            a = args(l, kind)
            if a and cur and len(a) >= 4:
                conns[cur].append((a[0], a[2], float(a[3]), float(a[4]) if len(a) > 4 else 0.0, kind == "connection"))

    # ---------- tilesets: metatiles, attributes and tile pictures ----------
    ts_consts = list(P.enum("constants/tileset_constants.asm", ctx.get("first_tileset", "TILESET_JOHTO_TRADITIONAL"), r"DEF NUM_TILESETS"))
    ts_labels = [args(l, "tileset")[0] for l in lines("data/tilesets.asm") if args(l, "tileset")]
    no_roof_from = ts_consts.index(ctx.get("no_roof_from", "TILESET_KANTO"))  # NO_ROOF_TILESETS: the first tileset without roof tiles
    incbin, pending = {}, []
    for l in lines("data/tilesets.asm"):
        pending += re.findall(r"^(\w+)::", l)
        m = re.search(r'INCBIN "([^"]+)"', l)
        if m:
            incbin.update((x, m.group(1)) for x in pending)
            pending = []

    def tiles_of(path, cache={}):
        """A tile picture file (.2bpp[.vramN].lzp in the build) -> its 8x8 tiles as shade rows."""
        if path is None:
            return []
        m = re.match(r"(.+?)\.2bpp(?:\.vram(\d))?", path)
        png, part = m.group(1) + ".png", int(m.group(2) or 0)
        if png not in cache:
            if not os.path.isfile(os.path.join(P.SRC, png)):
                cache[png] = []
            else:
                w, h, px = P.png_shades(png)
                cache[png] = [[px[ty * 8 + y][tx * 8:tx * 8 + 8] for y in range(8)] for ty in range(h // 8) for tx in range(w // 8)]
        return cache[png][part * 128:part * 128 + 128]

    def tileset(t):
        label = ts_labels[ts_consts.index(t)]
        meta = open(os.path.join(P.SRC, re.sub(r"\.lzp?$", "", incbin[label + "Meta"])), "rb").read()  # .lz: an older engine
        attr = open(os.path.join(P.SRC, re.sub(r"\.lzp?$", "", incbin[label + "Attr"])), "rb").read()
        return meta, attr, [tiles_of(incbin.get(label + f"GFX{i}")) for i in range(3)]

    roof_path = {m.group(1): m.group(2) + ".png" for m in (re.match(r'^(\w+)RoofGFX::\s*INCBIN "(gfx/tilesets/roofs/\w+)', l)
                                                       for l in lines("gfx/misc.asm")) if m}
    roof_order = [re.search(r"fardw (\w+)RoofGFX", l).group(1) for l in lines("engine/tilesets/mapgroup_roofs.asm") if "fardw" in l]
    roof_c = P.enum("constants/tileset_constants.asm", "ROOF_NEW_BARK")  # MapGroupRoofGFX's order
    group_roof = [code(l).split()[1] for l in lines("data/maps/roofs.asm") if re.match(r"\s*db\s", l)]

    def roof_tiles(g):
        """The 9 roof tiles a map group swaps in at $0a (LoadMapGroupRoof), or None."""
        r = group_roof[g] if g < len(group_roof) else "-1"
        if r not in roof_c:
            return None
        w, h, px = P.png_shades(roof_path[roof_order[roof_c[r]]])
        return [[px[ty * 8 + y][tx * 8:tx * 8 + 8] for y in range(8)] for ty in range(h // 8) for tx in range(w // 8)]

    # ---------- palettes, as LoadMapPals chooses them ----------
    def colours(rel_lines):
        out = []
        for l in rel_lines:
            a = args(l, "RGB")
            if a:
                v = [int(x) for x in a]
                out += [bytes((c << 3) | (c >> 2) for c in v[i:i + 3]) for i in range(0, len(v), 3)]
            m = re.match(r'\s*INCLUDE "(.+\.pal)"', l)
            if m:
                out += colours(lines(m.group(1)))
        return out

    def label_block(rel, label):
        src = lines(rel)
        i = next(i for i, l in enumerate(src) if re.match(r"^" + label + r"::?", l))
        out = []
        for l in src[i + 1:]:
            if re.match(r"^\w+::?", l) and any(x.strip() for x in out):  # labels in a row share what follows
                break
            out.append(l)
        return out

    pal_file = ctx.get("pal_file", "data/tileset_palettes.asm")
    bg = colours(label_block(pal_file, "TilesetBGPalette"))
    pal = lambda i: bg[i * 4:i * 4 + 4]
    env_labels = re.findall(r"^\s*dr\s+\.(\w+)", "\n".join(lines("data/maps/environment_colors.asm")), re.M)
    env_rows, pending = {}, []
    for l in lines("data/maps/environment_colors.asm"):
        pending += [x.lstrip(".") for x in re.findall(r"^(\.\w+):", l)]
        m = re.match(r"\s*db\s+(\$.*)", code(l))
        if m and pending:
            row = [P.value(x) for x in m.group(1).split(",")]
            for x in pending:
                env_rows.setdefault(x, []).append(row)
            if len(env_rows[pending[0]]) == 4:
                pending = []
    env_order = list(P.enum("constants/map_data_constants.asm", "TOWN"))
    roof_pals = colours(label_block(pal_file, "RoofPals"))
    bg_pal = P.enum("constants/tileset_constants.asm", "PAL_BG_GRAY")
    specials = []
    for l in lines("data/maps/palettes.asm"):
        a = args(l, "special_bg_pal")
        if a and len(a) in (5, 6):
            kind, key = a[0], a[1] if len(a) == 6 else None
            typ, first, count, src = a[-4:]
            specials.append((kind, key, typ, bg_pal["PAL_BG_" + first], int(count), src, int(count)))
        elif a and len(a) == 4:  # an older engine: 7 palettes from the first, a time of day's set every 8 (PAL_TIMEOFDAY)
            specials.append((a[0], a[1], a[2][4:], 0, 7, a[3], 8))

    def palettes(c):
        """The map's 8 background palettes by day (or its fixed time of day)."""
        mp = info[c]
        tod = mp["tod"]
        base = env_rows[env_labels[env_order.index(mp["env"])]][tod]
        pals = [pal(i) for i in base]
        for kind, key, typ, first, count, src, stride in specials:
            if kind == "map" and key != c or kind == "landmark" and key != mp["lm"] or kind == "tileset" and key != mp["tileset"] \
                    or kind in ("darkness", "overcast"):
                continue
            if typ == "SPECIAL":
                break  # worked out by code at run time: the defaults stay
            if src.startswith("wBGPals1"):
                cols = pals[bg_pal[src.split()[-1]]]
            else:
                cols = colours(label_block("data/maps/palettes.asm", src))
                if typ in ("TIMEOFDAY", "TIMEWEATHER"):
                    cols = cols[tod * stride * 4:]
            for i in range(count):
                pals[first + i] = cols[i * 4:i * 4 + 4]
            break
        if (mp["env"] in ctx["roof_envs"] if "roof_envs" in ctx else env_order.index(mp["env"]) < env_order.index("INDOOR")) \
                and mp["tileset"] not in ctx.get("no_roof_pals", NO_ROOF_PALS):
            g = group[c] * 6 + (0 if tod in (0, 1) else 2 if tod == 2 else 4)
            pals[6] = [pals[6][0]] + roof_pals[g:g + 2] + [pals[6][3]]
        return pals

    # ---------- drawing ----------
    def render(c):
        """RGB bytes (w*32 x h*32) of a map."""
        mp, (w, h) = info[c], dims[c]
        meta, attr, gfx = tileset(mp["tileset"])
        roof = roof_tiles(group[c]) if ts_consts.index(mp["tileset"]) < no_roof_from else None
        pals = palettes(c)
        blocks = open(os.path.join(P.SRC, blk_file[mp["camel"]]), "rb").read()
        tile_cache, block_cache = {}, {}

        def tile(t, a):
            k = (t, a & 0x6f)
            if k not in tile_cache:
                bank, p = (a >> 3) & 1, pals[a & 7]
                if bank == 0 and roof and 0x0a <= t < 0x0a + len(roof):
                    src = roof[t - 0x0a]
                else:
                    g = gfx[0] if bank == 0 and t < 0x80 else gfx[1] if bank == 1 and t < 0x80 else gfx[2] if bank == 1 else []
                    i = t & 0x7f
                    src = g[i] if i < len(g) else [[3] * 8] * 8
                rows_ = [b"".join(p[3 - v] for v in (r[::-1] if a & 0x20 else r)) for r in src]
                tile_cache[k] = rows_[::-1] if a & 0x40 else rows_
            return tile_cache[k]

        def block(b):
            if b not in block_cache:
                ts = [tile(meta[b * 16 + i], attr[b * 16 + i]) if b * 16 + i < len(meta) else tile(0, 0) for i in range(16)]
                block_cache[b] = [b"".join(ts[ty * 4 + tx][y] for tx in range(4)) for ty in range(4) for y in range(8)]
            return block_cache[b]
        out = []
        for by in range(h):
            row = [block(blocks[by * w + bx]) for bx in range(w)]
            out += [b"".join(r[y] for r in row) for y in range(BLOCK)]
        return w * BLOCK, h * BLOCK, b"".join(out)

    # ---------- which maps, and their names ----------
    keep = [c for c in consts if c in maps and not c.endswith("_DUAL") and os.path.isfile(os.path.join(P.SRC, maps[c]["file"]))
            and info[c]["camel"] in blk_file]
    ids = {c: i for i, c in enumerate(keep)}
    sub = ctx["sub_of"]
    title = lambda c: landmark[info[c]["lm"]] + (" · " + sub(c, info[c]["lm"]) if sub(c, info[c]["lm"]) else "")

    # events
    def events(c):
        src = ctx["map_lines"](c)
        body, cur = {}, None
        for l in src:
            m = re.match(r"^(\w+):", l)
            if m:
                cur = m.group(1)
                body[cur] = []
            elif cur:
                body[cur].append(l)
        return src, body
    warps = {c: [(int(a[0]), int(a[1]), a[2], int(a[3])) for a in (args(l, "warp_event") for l in ctx["map_lines"](c)) if a and len(a) == 4]
             for c in keep}

    # trainers: parties by class and id; portraits per class
    classes = [args(l, "trainerclass")[0] for l in lines("constants/trainer_constants.asm") if args(l, "trainerclass")]
    class_names = [ctx.get("name", P.gb)(x.replace("<PK><MN>", "Pokémon")) for x in P.li("data/trainers/class_names.asm", "TrainerClassNames")]
    class_names = class_names[1:] if class_names[0] == "?" else class_names  # an older engine names TRAINER_NONE "?"
    parties, cur_class, cur = ctx["parties"](ctx) if "parties" in ctx else {}, None, None
    for l in lines("data/trainers/parties.asm") if "parties" not in ctx else ():
        a = args(l, "def_trainer_class")
        if a:
            cur_class, n = a[0], 0
        a = args(l, "def_trainer")
        if a and cur_class:
            n += 1
            cur = {"name": P.gb(a[1].strip('"')), "mons": []}
            parties[(cur_class, a[0])] = parties[(cur_class, str(n))] = cur
        a = args(l, "tr_mon")
        if a and cur:
            rest = [x for x in a[1:] if not x.startswith('"')]
            sp = rest[0].split("@")[0].strip()
            forms = re.findall(r"\w+_FORM", rest[1]) if len(rest) > 1 else []
            lo, hi = ctx["level"](a[0])
            cur["mons"].append([ctx["mon"]([sp] + forms[:1]), str(lo) if lo == hi else f"{lo}–{hi}"])
    pic_labels = P.labels("data/trainers/pic_pointers.asm", "TrainerPicPointers")
    pic_path = {}
    for l in lines("gfx/trainers.asm"):
        m = re.match(r'^(\w+):+\s*INCBIN "(gfx/trainers/\w+)\.', l)
        if m:
            pic_path[m.group(1)] = m.group(2)
    pal_files = re.findall(r'INCLUDE "(gfx/trainers/\w+\.pal)"', "\n".join(lines("data/trainers/palettes.asm")))
    trainers, portraits, portrait_of, trainer_of = [], [], {}, {}

    def portrait(cls):
        i = classes.index(cls) - 1  # TrainerPicPointers starts at the first class after TRAINER_NONE
        if cls in portrait_of or not (0 <= i < len(pic_labels)) or pic_labels[i] not in pic_path:
            return portrait_of.get(cls)
        path = pic_path[pic_labels[i]] + ".png"
        if not os.path.isfile(os.path.join(P.SRC, path)) or i >= len(pal_files):
            portrait_of[cls] = None
            return None
        _, _, px = P.png_shades(path)
        light, dark = (colours(lines(pal_files[i])) + [b"\x80\x80\x80"] * 2)[:2]
        portraits.append(base64.b64encode(P.png(px, light, dark)).decode())
        portrait_of[cls] = len(portraits) - 1
        return portrait_of[cls]

    def trainer(cls, tid):
        if (cls, tid) not in parties:
            return None, None
        if (cls, tid) not in trainer_of:
            trainers.append({"mons": parties[(cls, tid)]["mons"], "pic": portrait(cls)})
            trainer_of[(cls, tid)] = len(trainers) - 1
        name = class_names[classes.index(cls) - 1] + " " + parties[(cls, tid)]["name"]
        return name, trainer_of[(cls, tid)]

    def gifts(script_lines):
        """Items and Pokémon a script hands over: [(item const, qty)], [(species args, level, note)]."""
        items, mons = [], []
        for l in script_lines:
            for cmd in ("verbosegiveitem", "giveitem", "verbosegivekeyitem", "givekeyitem", "verbosegivetmhm", "givetmhm"):
                a = args(l, cmd)
                if a and re.fullmatch(r"[A-Z_0-9]+", a[0]) and a[0] not in ("ITEM_FROM_MEM", "USE_SCRIPT_VAR"):
                    items.append((a[0], int(a[1]) if len(a) > 1 and a[1].isdigit() else 1))
            for cmd, note in (("givepoke", "Gift"), ("loadwildmon", "One-time battle")):
                a = args(l, cmd)
                if a and a[0] in ctx["species"]:
                    form = a[1] if len(a) > 2 and not re.match(r"\d|LEVEL_FROM", a[1]) else None
                    mons.append(([a[0]] + ([form] if form else []), ctx["level"](a[2] if form else a[1]), note))
        return items, mons

    # ---------- pins ----------
    pin_count, out_maps = {}, []
    for c in keep:
        src, body = events(c)
        pins = []

        def at(x, y):
            return int(x) * STEP + STEP // 2, int(y) * STEP + STEP // 2

        def item_pin(x, y, item, how, note="", flag=None):
            it = ctx["item_of"](item)
            if it:  # a hidden item's event flag, set once it's picked up (the app's item finder)
                pins.append(["item", *at(x, y), it["k"], [], how, note] + ([flag] if flag is not None else []))
        for x, y, dest, n in warps[c]:
            if dest not in ids:
                continue
            px, py = at(x, y)
            if any(p[0] == "warp" and p[4][0] == ids[dest] and abs(p[1] - px) + abs(p[2] - py) <= 2 * STEP for p in pins):
                continue  # a two-tile doorway is one entrance
            tw = warps[dest][n - 1] if 0 < n <= len(warps[dest]) else None
            pins.append(["warp", px, py, title(dest), [ids[dest]] + (list(at(tw[0], tw[1])) if tw else []), "Entrance"])
        for l in src:
            a = args(l, "itemball_event")
            if a:
                item_pin(a[0], a[1], a[2], "g", f"×{a[3]}" if a[3].isdigit() and int(a[3]) > 1 else "")
            for cmd in ("keyitemball_event", "tmhmball_event"):
                a = args(l, cmd)
                if a:
                    item_pin(a[0], a[1], a[2], "g")
            a = args(l, "bg_event")
            if a and len(a) > 2:
                m = re.match(r"BGEVENT_ITEM\s*\+\s*(\w+)", a[2])
                if m:
                    item_pin(a[0], a[1], m.group(1), "h", flag=event_flag.get(a[3]) if len(a) > 3 else None)
            a = args(l, "fruittree_event")
            if a:
                item_pin(a[0], a[1], a[3], "b")
            if "objects" in ctx:
                o = ctx["objects"](l)
            else:
                a = args(l, "object_event")
                o = (a[0], a[1], a[8], a[10]) if a and len(a) >= 12 else None
            if o:
                x, y, kind, script = o
                if kind in ("OBJECTTYPE_TRAINER", "OBJECTTYPE_GENERICTRAINER") and script in body:
                    t = next((args(b, "generictrainer") or args(b, "trainer") for b in body[script] if args(b, "generictrainer") or args(b, "trainer")), None)
                    name, tr = trainer(t[0], t[1]) if t else (None, None)
                    if name:
                        pins.append(["trainer", *at(x, y), name, [], "Trainer battle", tr])
                elif kind == "OBJECTTYPE_SCRIPT" and script in body:
                    items, mons = gifts(body[script])
                    for item, qty in items:
                        item_pin(x, y, item, "n", f"×{qty}" if qty > 1 else "")
                    for sp, (lo, hi), note in mons:
                        pins.append(["pokemon", *at(x, y), ctx["mon"](sp), [], f"{note} · Lv. {lo}" + (f"–{hi}" if hi != lo else "")])
        for p in pins:
            pin_count[p[0]] = pin_count.get(p[0], 0) + 1
        w, h = dims[c]
        name, room = landmark[info[c]["lm"]], sub(c, info[c]["lm"])
        m = {"id": ids[c], "key": c, "rom": [group[c], number[c]], "name": name, "w": w * BLOCK, "h": h * BLOCK, "crop": [0, 0], "part": 0,
             "links": [[DIRS[d], title(t), [ids[t]]] for d, t, _, _, real in conns.get(c, []) if real and t in ids],
             "wl": 1 if c in ctx["rows"] else 0, "pins": pins, "im": ids[c]}
        if room:
            m["roomLabel"] = room
        out_maps.append(m)
    # which wild tables a map shows: an area drawn on several maps shows each map its own rows (import_atlas: wl / ws)
    for m in out_maps:
        c = m["key"]
        if m["wl"] and sum(1 for x in out_maps if x["name"] == m["name"] and x["wl"]) > 1:
            m["ws"] = list(dict.fromkeys(r["sub"] for r in ctx["rows"][c]))

    # ---------- the overviews: outdoor maps placed by their connections ----------
    outdoor = [c for c in keep if info[c]["stitch"]]
    region = {}
    for c in keep:
        i = ctx["lm_index"][info[c]["lm"]]
        region[c] = ctx["region_of"](i) if "region_of" in ctx else "Johto" if i < ctx["kanto_from"] else "Kanto" if i < ctx["orange_from"] else "Orange Islands"
    pos, comps = {}, []
    edges = {c: [] for c in outdoor}
    for c in outdoor:
        (cw, ch) = dims[c]
        for d, t, off, dist, _ in conns.get(c, []):
            if t not in edges:
                continue
            tw, th = dims[t]
            dx, dy = {"north": (off, -th - dist), "south": (off, ch + dist), "west": (-tw - dist, off), "east": (cw + dist, off)}[d]
            edges[c].append((t, dx, dy))
            edges[t].append((c, -dx, -dy))
    for c in outdoor:
        if c in pos:
            continue
        pos[c], comp, todo = (0.0, 0.0), [c], [c]
        while todo:
            a = todo.pop()
            for t, dx, dy in edges[a]:
                if t not in pos:
                    pos[t] = (pos[a][0] + dx, pos[a][1] + dy)
                    comp.append(t)
                    todo.append(t)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    placed_box = {}  # region -> [x0, y0, x1, y1] of what is placed so far (blocks)
    for comp in comps:
        r = max(set(region[c] for c in comp), key=lambda x: sum(region[c] == x for c in comp))
        x0 = min(pos[c][0] for c in comp)
        y0 = min(pos[c][1] for c in comp)
        if r in placed_box:  # a separate island: below what the region already has
            bx = placed_box[r]
            shift = (bx[0] - x0, bx[3] + 8 - y0)
        else:
            shift = (-x0, -y0)
        for c in comp:
            pos[c] = (pos[c][0] + shift[0], pos[c][1] + shift[1])
        for rr in set(region[c] for c in comp):  # what each region now holds
            part = [c for c in comp if region[c] == rr]
            xs = [pos[c][0] for c in part] + [pos[c][0] + dims[c][0] for c in part]
            ys = [pos[c][1] for c in part] + [pos[c][1] + dims[c][1] for c in part]
            old = placed_box.get(rr, [min(xs), min(ys), max(xs), max(ys)])
            placed_box[rr] = [min(old[0], min(xs)), min(old[1], min(ys)), max(old[2], max(xs)), max(old[3], max(ys))]
    for m in out_maps:
        c = m["key"]
        if c in pos:
            m["world"] = [round(pos[c][0] * BLOCK), round(pos[c][1] * BLOCK)]
            m["region"] = region[c]
    reached = {p[4][0] for m in out_maps for p in m["pins"] if p[0] == "warp"} | {m["id"] for m in out_maps if "world" in m}
    reached |= {int(l[2][0]) for m in out_maps for l in m["links"]}
    other = [m["id"] for m in out_maps if m["id"] not in reached]

    # ---------- pictures ----------
    imgs = []
    with tempfile.TemporaryDirectory() as tmp:
        for c in keep:
            w, h, rgb = render(c)
            open(os.path.join(tmp, f"{ids[c]:04d}.ppm"), "wb").write(b"P6 %d %d 255\n" % (w, h) + rgb)
        subprocess.run(["magick", "mogrify", "-format", "webp", "-define", "webp:lossless=true", "-define", "webp:method=6",
                        os.path.join(tmp, "*.ppm")], check=True)
        for c in keep:
            imgs.append(base64.b64encode(open(os.path.join(tmp, f"{ids[c]:04d}.webp"), "rb").read()).decode())
    print(f"atlas: {len(out_maps)} maps ({sum(1 for m in out_maps if 'world' in m)} on overviews: "
          f"{', '.join(sorted({m['region'] for m in out_maps if 'region' in m}))}), pins {pin_count}, {len(trainers)} trainers, "
          f"{len(portraits)} portraits, {sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures")
    return {"maps": out_maps, "trainers": trainers, "portraits": portraits, "other": other}, imgs
