#!/usr/bin/env python3
"""Tidies the wording of PokeMMO's story checklist (assets/PokeMMODb.db, the TaskLabel of every *ProgressClass row).

The steps came from BirdKeeperSneg's tracker with names in lower case and run together ("pick a hidden rarecandy",
"go north to route 1"). This writes each name the way the rest of the app writes it, and changes nothing else:

  1. spacing   a space after a full stop that runs into the next sentence, where the app doesn't already break the
               line there. MainActivity.tidy() turns "house.Go north" into two bullet lines, so those stay as they are.
  2. capitals  places, Pokémon and items, spelled as assets/atlas/atlas.json, assets/dex.db and the checklist's own
               headings spell them. A word that is also plain English ("iron", "pearl") changes only as "a/the/hidden …".
               People, teams, regions and days are in PROPER: the app's data has no list of them.
  3. words     run-together and misspelled words, one by one (WORDS and MOVES below).

Only TaskLabel is written. Ids, order, tables and counts are checked before and after; ticks are stored by id.
Running it twice changes nothing the second time.

    python3 tools/fix_checklist_text.py            # fix the file in place
    python3 tools/fix_checklist_text.py --dry      # only count
    python3 tools/fix_checklist_text.py --samples 50
"""
import collections
import json
import random
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB, DEX, ATLAS = ROOT / "assets/PokeMMODb.db", ROOT / "assets/dex.db", ROOT / "assets/atlas/atlas.json"
REGIONS = ["Kanto", "Johto", "Hoenn", "Sinnoh", "Unova"]

# Where tidy() starts a new bullet line: a full stop after a lower-case letter, digit or ")" and before a capital.
BULLET = re.compile(r"(?<=[a-z0-9)])\.(?=[A-Z])")

# Names that are also plain English words: capitalised only right after one of BEFORE ("pick a hidden pearl").
COMMON = set("""revive nugget pearl ether elixir protein antidote iron calcium zinc awakening honey magnet charcoal
    protector lure potion repel stick leek mail leftovers metronome everstone thunderstone stardust carbos
    lighthouse""".split())
BEFORE = re.compile(r"(?:\b(?:a|an|the|hidden|another|free|x?\d+)\s+)$", re.I)

# Rule 3, one by one: what the steps write -> what it becomes. Matched as whole words, whatever their case or spacing.
WORDS = {
    # the app's own words (tab names, the Atlas's room names)
    "pokemon": "Pokémon", "pokemons": "Pokémon", "pokedex": "Pokédex", "pokemart": "Poké Mart",
    "pokecenter": "Pokémon Center", "pokeball": "Poké Ball", "pokemmo": "PokeMMO",
    "tm": "TM", "hm": "HM", "ev": "EV", "bp": "BP",
    # misspellings
    "similiar": "similar", "whitout": "without", "nothern": "northern", "saige": "sage", "randomitem": "random item",
    "suicine": "Suicune", "ghestis": "Ghetsis",
    # items the app's own list doesn't have: the step's own word, split and capitalised like the items it does have
    "potion": "Potion", "repel": "Repel", "superpotion": "Super Potion", "parlyzheal": "Parlyz Heal", "masterball": "Master Ball",
    "superrod": "Super Rod", "goodrod": "Good Rod", "oldrod": "Old Rod", "coincase": "Coin Case", "townmap": "Town Map",
    "cardkey": "Card Key", "runningshoes": "Running Shoes", "shoalsalt": "Shoal Salt", "energyroot": "Energy Root",
    "grnapricorn": "Grn Apricorn", "blkapricorn": "Blk Apricorn", "pnkapricorn": "Pnk Apricorn",
    "ylwapricorn": "Ylw Apricorn", "bluapricorn": "Blu Apricorn", "whtapricorn": "Wht Apricorn",
    "redapricorn": "Red Apricorn", "apricornbox": "Apricorn Box", "vs.recorder": "Vs. Recorder",
    "vsseeker": "Vs. Seeker", "vs.seeker": "Vs. Seeker", "s.s.ticket": "S.S. Ticket", "oak'sparcel": "Oak's Parcel",
    "itemfinder": "Item Finder", "bikevoucher": "Bike Voucher", "liftkey": "Lift Key", "silphscope": "Silph Scope",
    "pokeflute": "Poké Flute", "goldteeth": "Gold Teeth", "secretkey": "Secret Key", "tri-pass": "Tri-Pass",
    "rainbowpass": "Rainbow Pass", "wepearberry": "Wepear Berry", "sodapop": "Soda Pop", "pokegear": "Pokégear",
    "mapcard": "Map Card", "radiocard": "Radio Card", "squirtbottle": "Squirt Bottle", "berrypots": "Berry Pots",
    "mysteryegg": "Mystery Egg", "secretpotion": "Secret Potion", "redscale": "Red Scale",
    "basementkey": "Basement Key", "rainbowwing": "Rainbow Wing", "clearbell": "Clear Bell",
    "sacredash": "Sacred Ash", "unownreport": "Unown Report", "powderjar": "Powder Jar",
    "effortribbon": "Effort Ribbon", "wailmerpail": "Wailmer Pail", "devongoods": "Devon Goods", "pokenav": "PokéNav",
    "machbike": "Mach Bike", "acrobike": "Acro Bike", "sootsack": "Soot Sack", "lotaddoll": "Lotad Doll",
    "wailmerdoll": "Wailmer Doll", "go-goggles": "Go-Goggles", "devonscope": "Devon Scope",
    "pokeblockcase": "Pokéblock Case", "magmaemblem": "Magma Emblem", "storagekey": "Storage Key",
    "frontierpass": "Frontier Pass", "rm.1key": "Rm. 1 Key", "rm.2key": "Rm. 2 Key", "rm.4key": "Rm. 4 Key",
    "rm.6key": "Rm. 6 Key", "fashioncase": "Fashion Case", "palpad": "Pal Pad", "sprayduck": "Sprayduck",
    "oddkeystone": "Odd Keystone", "griseousorb": "Griseous Orb", "adamantorb": "Adamant Orb",
    "lustrousorb": "Lustrous Orb", "dowsingmchn": "Dowsing MCHN", "dowsingmachine": "Dowsing Machine",
    "carelessribbon": "Careless Ribbon", "relaxribbon": "Relax Ribbon", "smileribbon": "Smile Ribbon",
    "alertribbon": "Alert Ribbon", "downcastribbon": "Downcast Ribbon", "shockribbon": "Shock Ribbon",
    "snoozeribbon": "Snooze Ribbon", "legendribbon": "Legend Ribbon", "coupon1": "Coupon 1", "coupon2": "Coupon 2",
    "coupon3": "Coupon 3", "poketch": "Pokétch", "workskey": "Works Key", "suitekey": "Suite Key",
    "galactickey": "Galactic Key", "oldcharm": "Old Charm", "blackflute": "Black Flute",
    "glitterpowder": "Glitter Powder", "mildpoffin": "Mild Poffin", "dracoplate": "Draco Plate",
    "spookyplate": "Spooky Plate", "mindplate": "Mind Plate", "fistplate": "Fist Plate", "toxicplate": "Toxic Plate",
    "ironplate": "Iron Plate", "icicleplate": "Icicle Plate", "zapplate": "Zap Plate", "skyplate": "Sky Plate",
    "splashplate": "Splash Plate", "earthplate": "Earth Plate", "insectplate": "Insect Plate",
    "dreadplate": "Dread Plate", "meadowplate": "Meadow Plate", "stoneplate": "Stone Plate",
    "flameplate": "Flame Plate", "xtransceiver": "Xtransceiver", "c-gear": "C-Gear", "dragonskull": "Dragon Skull",
    "propcase": "Prop Case", "darkstone": "Dark Stone", "gram1": "Gram 1", "gram2": "Gram 2", "gram3": "Gram 3",
}

# People, teams, regions and days. The app's data has no list of people; each of these was read in its sentence.
PROPER = {
    "cheren": "Cheren", "bianca": "Bianca", "wallace": "Wallace", "wally": "Wally", "steven": "Steven",
    "cynthia": "Cynthia", "looker": "Looker", "fennel": "Fennel", "ghetsis": "Ghetsis",
    "professor oak": "Professor Oak", "professor birch": "Professor Birch", "professor elm": "Professor Elm",
    "professor rowan": "Professor Rowan", "professor juniper": "Professor Juniper",
    "to bill": "to Bill", "from bill": "from Bill", "to dawn": "to Dawn", "to alder": "to Alder",
    "team rocket": "Team Rocket", "team aqua": "Team Aqua", "team magma": "Team Magma",
    "team galactic": "Team Galactic", "team plasma": "Team Plasma", "rocket": "Rocket", "aqua": "Aqua",
    "magma": "Magma", "galactic": "Galactic", "plasma": "Plasma",
    "kanto": "Kanto", "johto": "Johto", "hoenn": "Hoenn", "sinnoh": "Sinnoh", "unova": "Unova",
    "monday": "Monday", "tuesday": "Tuesday", "wednesday": "Wednesday", "thursday": "Thursday",
    "friday": "Friday", "saturday": "Saturday", "sunday": "Sunday",
}

# "tm-fireblast", "HM04-Strength": the app's items read "TM - Fire Blast". A move the steps write in one lower-case
# word is spelled here; one written "WaterGun" is split at its capitals.
MOVES = ["Dig", "Snatch", "Flash", "Embargo", "Headbutt", "Taunt", "Payback", "Captivate", "Scald", "Spikes", "Cut",
         "Surf", "Fly", "Strength", "Whirlpool", "Waterfall", "Dive", "Defog", "Fire Blast", "Drain Punch",
         "Aerial Ace", "Stone Edge", "ThunderPunch", "Ice Punch", "Fire Punch", "Power Gem", "Foul Play", "Rain Dance",
         "Silver Wind", "Dark Pulse", "Psych Up", "Energy Ball", "Work Up", "Echoed Voice", "Sky Drop", "Sand Tomb",
         "Fire Spin", "Wild Charge", "Focus Blast", "Low Sweep", "Hone Claws", "Cosmic Power", "Power Swap",
         "Ally Switch", "Psycho Cut", "Rock Smash", "Rock Climb", "Psywave", "Magical Leaf"]
MOVES = {m.replace(" ", "").lower(): m for m in MOVES}
MACHINE = re.compile(r"(tm|hm)(\d\d)?-([A-Za-z][A-Za-z\-]*)", re.I)


def machine(word):
    """ "tm-fireblast" -> "TM - Fire Blast", or None for a word that isn't one or a move not known here."""
    m = MACHINE.fullmatch(word)
    if not m:
        return None
    move = MOVES.get(m.group(3).lower()) or (re.sub(r"(?<=[a-z])(?=[A-Z])", " ", m.group(3)) if m.group(3)[0].isupper() else None)
    return move and f"{m.group(1).upper()}{m.group(2) or ''} - {move}"


def key(s):
    return re.sub(r"[^a-z0-9]", "", s.lower().replace("é", "e"))


def heading(s):
    """A checklist heading ("MT.EMBER", "LAKE OF RAGE") in the Atlas's style ("Mt. Ember", "Lake of Rage")."""
    s = re.sub(r"\b(MT|ST)\.\s*", lambda m: m.group(1).title() + ". ", s)
    words = []
    for i, w in enumerate(s.split()):
        if re.fullmatch(r"(?:[A-Z]\.)+[A-Z]?\.?|B?\d+F|N", w):
            words.append(w)
        elif i and w.lower() in ("of", "the", "and"):
            words.append(w.lower())
        else:
            words.append(w[:1].upper() + w[1:].lower())
    return " ".join(words)


def names():
    """key -> the name as the app spells it, and what kind of name it is. Earlier sources win."""
    out = {}

    def add(name, kind):
        name = name.strip()
        k = key(name)
        if len(k) < 3 or k in out:
            return
        if kind != "item" and re.search(r"[a-z][A-Z]|[A-Z]{2}[a-z]|[A-Z]{4}", name):
            return  # a slip in the map data ("Saffron CIty", "GoldenRod", "SLOWPOKE Well"): another source has it right
        if k in ("winter", "spring", "summer", "autumn"):
            return  # a season in these steps, not the place or filter of that name
        if re.search(r"[♀♂]", name):
            name = re.sub(r"[♀♂]", "", name)  # "nidoran male" keeps its own word for which
        out[k] = (name, kind)

    dex = sqlite3.connect(f"file:{DEX}?mode=ro", uri=True)
    for m in json.loads(ATLAS.read_text())["maps"]:
        add(m["name"], "place")
    for (n,) in dex.execute("SELECT name FROM item"):
        add(n, "item")
    for (n,) in dex.execute("SELECT name FROM pokemon"):
        add(n, "Pokémon")
    for sql in ("SELECT DISTINCT name FROM area", "SELECT DISTINCT label FROM marker", "SELECT DISTINCT name FROM location"):
        for (n,) in dex.execute(sql):
            add(n, "place")
    guide = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    for r in REGIONS:
        for (t,) in guide.execute(f"SELECT DISTINCT Title FROM {r}Class"):
            add(heading(t), "place")
    for k, v in WORDS.items():
        out[key(k)] = (v, "word")
    for k, v in PROPER.items():
        out[key(k)] = (v, "proper")
    return out


WORD = re.compile(r"[A-Za-z0-9é][A-Za-z0-9é'’\-]*(?:\.[A-Za-z0-9é][A-Za-z0-9é'’\-]*)*")


def fix_names(sentence, known, count, ends_line=False):
    """Rules 2 and 3 on one bullet line: the longest run of up to four words that spells a known name."""
    words = [(m.start(), m.end()) for m in WORD.finditer(sentence)]
    out, at, i = [], 0, 0
    while i < len(words):
        for n in (4, 3, 2, 1):
            if i + n > len(words):
                continue
            s, e = words[i][0], words[i + n - 1][1]
            found = sentence[s:e]
            if re.search(r"[,;:!?()]", found):
                continue
            name, kind = known.get(key(found)) or (n == 1 and machine(found), "word")
            if not name:
                continue
            if ends_line and e == len(sentence) and (found + "." == name or not re.search(r"[a-z0-9)]\.?$", name)):
                continue  # "npc.Surf": tidy() only breaks the line after a small letter, so "NPC.Surf" would run on
            if found != name and not (n == 1 and found.lower() in COMMON and not BEFORE.search(sentence[:s])):
                same = found.lower().replace("é", "e") == name.lower().replace("é", "e")  # only its capitals differ
                what = {"proper": "people, teams, regions, days", "word": "Pokémon, Potion and other words"}.get(kind, kind)
                count["capitals: " + what if same or kind == "proper" else "words run together or misspelled"] += 1
                out.append(sentence[at:s] + name)
                at = e
            i += n - 1
            break
        i += 1
    return "".join(out) + sentence[at:]


def fix_spacing(sentence, count):
    """Rule 1 on one bullet line: full stops tidy() doesn't break at, and doubled spaces."""
    out, n = sentence, 0
    for pattern, to in ((r"(?<=[a-z])\.(?=\d+ ?times?\b)", ". "),  # "west.1 time south"
                        (r"(?<=[A-Z0-9])\.(?=[A-Z][a-z])", ". "),  # "fight N.Now go", "10BP.Exit"
                        (r"(?<=\d)(?=times?\b)", " ")):  # "3times"
        out, k = re.subn(pattern, to, out)
        n += k
    count["a space after a full stop or number"] += n
    out, k = re.subn(r"  +", " ", out)
    count["doubled spaces"] += k
    return out


def fix(label, known, count):
    if label.isupper():
        return label  # "MT.MOON", "THE END!": a place announced in capitals inside a heading's steps, left as it is
    label, k = re.subn(r"(?<=[a-z])(?=Go (?:north|south|east|west)\b)", ".", label)  # "avoiding himGo west": a lost full stop
    count["a full stop that was missing"] += k
    label, k = re.subn(r"(?<![-A-Za-z])rockclimb\b", "rock climb", label)  # "use rockclimb", as the other 102 steps write it
    label, j = re.subn(r"LuckyEgg\(small\)", "Lucky Egg (Small)", label)  # the item's name in the app
    count["words run together or misspelled"] += k + j
    parts = BULLET.split(label)
    done = []
    for i, p in enumerate(parts):
        last = i == len(parts) - 1
        p = fix_names(fix_spacing(p, count), known, count, not last)
        # a name with a full stop of its own ("Guard Spec.") shares it with the end of its line, or tidy() can't break there
        done.append(p[:-1] if p.endswith(".") and not last else p)
    out = re.sub(r"\.\.$", ".", ".".join(done))
    assert len(BULLET.split(out)) == len(parts), label  # every bullet line is still its own line
    return out


def read(con):
    return {r: con.execute(f"SELECT rowid, {r}ProgressId, {r}Id, TaskLabel FROM {r}ProgressClass ORDER BY rowid").fetchall() for r in REGIONS}


def main():
    dry = "--dry" in sys.argv
    samples = int(sys.argv[sys.argv.index("--samples") + 1]) if "--samples" in sys.argv else 0
    known = names()
    con = sqlite3.connect(DB)
    before = read(con)
    count, changed = collections.Counter(), []
    for r in REGIONS:
        for rowid, pid, hid, label in before[r]:
            new = fix(label, known, count)
            if new != label:
                changed.append((r, rowid, pid, label, new))
    again = sum(fix(new, known, collections.Counter()) != new for *_, new in changed)
    assert again == 0, f"{again} steps would change again on a second run"
    if not dry:
        for r, rowid, _, _, new in changed:
            con.execute(f"UPDATE {r}ProgressClass SET TaskLabel = ? WHERE rowid = ?", (new, rowid))
        con.commit()
        after = read(con)
        for r in REGIONS:  # nothing but the wording moved
            assert [x[:3] for x in after[r]] == [x[:3] for x in before[r]], r
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    total = sum(len(v) for v in before.values())
    print(f"{len(changed)} of {total} steps {'would change' if dry else 'changed'}")
    for k, n in sorted(count.items()):
        if n:
            print(f"  {n:5}  {k}")
    if samples:
        random.seed(1)
        for r, _, pid, old, new in random.sample(changed, min(samples, len(changed))):
            print(f"\n{r} {pid}\n  - {old}\n  + {new}")


if __name__ == "__main__":
    main()
