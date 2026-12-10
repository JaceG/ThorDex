#!/usr/bin/env python3
"""Builds a guide pack from a FireRed ROM hack by reading the ROM itself (for hacks with no published source).

  git clone -q --depth 1 https://github.com/pret/pokefirered.git data-src/pokefirered   # once: room labels, checks
  python3 tools/import_frrom.py ashgray        # reads data-src/roms/ashgray.gba, writes data-src/packs/ash-gray/
  python3 tools/import_frrom.py rocketedition  # data-src/roms/rocketedition.gba -> data-src/packs/rocket-edition/
  python3 tools/import_frrom.py ultraviolet    # data-src/roms/ultraviolet.gba -> data-src/packs/ultra-violet/
  python3 tools/import_frrom.py dnsperfectfirered   # also dnsperfectleafgreen, dnsperfectwaterblue: perfect-*/
  python3 -I tools/make_pack.py data-src/packs/ash-gray data-src/packs-out

A FireRed-layout hack keeps FireRed's engine and data formats (the pret decompilation, github.com/pret/pokefirered,
is the reference for every struct below) but moves tables when it grows them. So each table is found the way the
game finds it: by the pointer in the literal pool of the code that loads it (SITES, at its offset in FireRed 1.0 and
1.1, picked by the header's revision byte), and checked with known values. Each table's address is printed.

It builds the constants a ROMDocs guide page holds (DX, DATA, MV, EDGES, ITEMS, SPR, ATLASDATA...) and hands them to
import_romdocs.import_guide, like tools/import_pc.py does for a source tree. HACKS lists the hacks it knows; each
needs its facts checked by hand in check(). `python3 tools/import_frrom.py firered` reads the vanilla ROM through
the same code and checks it gives vanilla values (it writes no pack).

What a player can reach: the maps a new game gets to from its first map (read from the new-game code) through warps,
map connections and warp commands in the map's scripts (see reachable()). Wild tables, items, trainers and gifts are
read from those maps only, and a wild table only where the map has the tiles that start it (grass, water, a rock to
smash). Room labels: a map the hack kept at FireRed's slot, layout and size, in a place still named as pret's map
name starts, takes the rest of that name ("Player's House 2F", "Pokémon Center 1F"); any other room its floor, and
rooms that would still share a title are numbered ("Inside 2"). The overview places outdoor maps by connections both
maps make (a hack leaves one-way ones on story copies of a map), in two regions: Kanto, and the hack's name for the
map sections after Kanto's (HACKS: sevii), each group of connected maps going to the region most of it belongs to.
Scripts are followed through goto / call; a script handing out more than 8 different items is a random draw and
gives no item places. Moves take Gen 3's type-based physical/special kinds unless the hack has a split (the spare
byte in each move holding 0 / 1 / 2, as Ash Gray's and Rocket Edition's do). Moves and abilities are counted from
their name tables (Rocket Edition, on MrDollsteak's base, has 511 moves, 155 abilities and a Fairy type at 23).
"""
import base64, collections, functools, json, os, re, struct, subprocess, sys, tempfile, zlib

import import_romdocs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROMS = os.path.join(ROOT, "data-src", "roms")
PRET = os.path.join(ROOT, "data-src", "pokefirered")
# an expanded engine's evolution methods after FireRed's 15 (Gaia's: read from who uses each, Sylveon's 16 to
# Froslass's 25; 254 a Mega Evolution, the form's slot its target). {p}: the parameter, {item}, {move}, {species} it
# names, {map}: a map as group + number << 8
EVOS_EXPANDED = {16: "Level up with high friendship, knowing a Fairy-type move", 17: "Lv. {p} in the rain",
                 18: "Lv. {p} with a Dark-type Pokémon in the party", 19: "Lv. {p} (male)", 20: "Lv. {p} (female)",
                 21: "Level up knowing {move}", 22: "Level up with {species} in the party", 23: "Level up in {map}",
                 24: "Use {item} (male)", 25: "Use {item} (female)", 254: "Mega Evolution, holding {item}"}
# CFRU's (Complete Fire Red Upgrade: Unbound), its include/pokemon.h EvolutionMethods. {u}: the entry's fourth field
# (a held item, a time range, the map in EVO_MAP); 253 Gigantamax and 254 Mega Evolution make forms
EVOS_CFRU = {16: "Level up in rain or fog", 17: "Level up knowing a {type}-type move", 18: "Lv. {p} with a {utype}-type Pokémon in the party",
             19: "Level up in {bankmap}", 20: "Lv. {p} (male)", 21: "Lv. {p} (female)", 22: "Lv. {p} at night", 23: "Lv. {p} during the day",
             24: "Level up holding {item} at night", 25: "Level up holding {item} during the day", 26: "Level up knowing {move}",
             27: "Level up with {species} in the party", 28: "Lv. {p} between {hours}", 29: "Level up after a story event",
             30: "Land 3 critical hits in one battle", 31: "Lv. {p} with a high-key nature", 32: "Lv. {p} with a low-key nature",
             33: "Take 49 or more damage in one battle without fainting, then walk to a special place",
             34: "Use {item} on a special tile", 35: "Lv. {p} holding {uitem}", 36: "Use {item} while it holds {uitem}",
             37: "Level up knowing {move} (male)", 38: "Level up knowing {move} (female)", 39: "Use {item} at night",
             253: "Gigantamax", 254: "Mega Evolution, holding {item}"}
# Hyper Emerald's, read from who uses each (Magnezone: 17 with New Mauville's map section; Cosmoem: 18 Solgaleo, 19
# Lunala; Happiny's 0x3F14: its low byte, 20, the high byte for breeding). 251 Mega Evolution (holding a Wishing Piece:
# Gigantamax), 252 by a move (Rayquaza), 253 Primal Reversion, 250 Ultra Burst: the form's slot; 255 each form's way back
EVOS_HYPER = {16: "Level up knowing {move}", 17: "Level up in {sec}", 18: "Lv. {p} during the day", 19: "Lv. {p} at night",
              20: "Level up holding {item} during the day", 21: "Level up holding {item} at night", 22: "Lv. {p} (male)",
              23: "Lv. {p} (female)", 24: "Lv. {p} in the rain", 25: "Level up with {species} in the party",
              26: "Lv. {p} with a {utype}-type Pokémon in the party", 27: "Use {item} (male)", 28: "Use {item} (female)",
              30: "Lv. {p} at dusk", 250: "Ultra Burst", 251: "Mega Evolution, holding {item}", 252: "Mega Evolution, knowing {move}",
              253: "Primal Reversion, holding {item}", 255: None, "low_byte": True}
# Crystal Advance's, read from who uses each: 16 Politoed's King's Rock, Happiny's Oval Stone; 17 Tangrowth's AncientPower;
# 18 Froslass, Vespiquen, Wormadam and 19 Glalie, Gallade, Mothim at a level; 20 Mantine's Remoraid
EVOS_CRYSTAL = {16: "Level up holding {item}", 17: "Level up knowing {move}", 18: "Lv. {p} (female)", 19: "Lv. {p} (male)",
                20: "Level up with {species} in the party"}
REV = 1  # added to every guide's "rev": bump when what this reader writes changes for all of them. 1: rooms' names
# with their apostrophes (possessive()), no pins outside their maps; and with them GS Chronicles without FireRed's
# leftover maps (leftovers()), Odyssey's choice of three a gift, Ashes Journey's egg moves, Gaia's learnsets
HACKS = {
    "ashgray": {"slug": "ash-gray", "name": "Ash Gray", "sha1": "1ee1557db1e4c2e0e94c6306efcc40506bc40cc9",
                "credit": "Pokédex, encounters, items, maps and sprites read from the Ash Gray ROM (by metapod23), "
                          "using the pret FireRed decompilation for its formats.",
                "date": "2015-05-09", "rev": 2, "connected_first": True,  # rev 1: Pallet Town's overview label; 2: no junk items past the table
                "names": {389: "Crystal Onix"},  # blue Onix, a one-time battle in Crystal Cove; FireRed has no No. 389
                "sevii": "Orange Islands"},  # its map sections after Kanto's: Valencia, Mikan, Sunburst, Mandarin Island...
    "rocketedition": {"slug": "rocket-edition", "name": "Fire Red Rocket Edition", "sha1": "033d05374ae34eb84fae62c693ca8f3da23dd1bd",
                      "credit": "Pokédex, encounters, items, maps and sprites read from the Fire Red Rocket Edition ROM (by colonelsalt), "
                                "using the pret FireRed decompilation for its formats.",
                      "date": "2020-08-29", "rev": 1, "connected_first": True,  # v1.02's own date unconfirmed: the hack's source release on GitHub
                      # FireRed's Six Island, untouched (layout, people, doors), in the section the hack renamed "Courtroom"
                      # for its own room 1.119. No script in the ROM warps to it or to its four rooms; the reader walked in
                      # from Water Path, off the connection FireRed's Ruin Valley left on the hack's Cerulean Cave (3.61)
                      "leftover": [(3, 18)]},
    "ultraviolet": {"slug": "ultra-violet", "name": "Ultra Violet", "sha1": "3b6c51d8fb6b513bdd01b7bda3ed8965bc985d58",
                    "credit": "Pokédex, encounters, items, maps and sprites read from the Ultra Violet ROM (by LocksmithArmy), "
                              "using the pret FireRed decompilation for its formats.",
                    "date": "2018-06-10", "rev": 1, "connected_first": True, "ferry": True},  # v1.22's listed update; the ROM shows no version
    "dnsperfectfirered": {"slug": "perfect-fire-red", "name": "Perfect Fire Red", "sha1": "11f9915fc935d4345302b47fed07dddbab09d5d0",
                          "credit": "Pokédex, encounters, items, maps and sprites read from the Perfect Fire Red ROM (by DarthBR and "
                                    "CreamELDudJafar), using the pret FireRed decompilation for its formats.",
                          "date": "2025-01-22", "rev": 1, "connected_first": True, "ferry": True},  # v5.5's listed update; rev 1: the 2026-12-03 ROM
    # game code BPGE, but FireRed inside: Game Freak's header says "pokemon red version" and every table is at FireRed 1.0's
    "dnsperfectleafgreen": {"slug": "perfect-leaf-green", "name": "Perfect Leaf Green", "sha1": "eaeb2e92ace81d76b8a8bd1b9c0415037a80d575",
                            "credit": "Pokédex, encounters, items, maps and sprites read from the Perfect Leaf Green ROM (by DarthBR and "
                                      "CreamELDudJafar), using the pret FireRed decompilation for its formats.",
                            "date": "2025-01-22", "rev": 1, "connected_first": True, "ferry": True},  # rev 1: the 2026-12-03 ROM
    "dnsperfectwaterblue": {"slug": "perfect-water-blue", "name": "Perfect Water Blue", "sha1": "26bae0353f4a3a79d45ff5339257a1a07ee7dd6d",
                            "credit": "Pokédex, encounters, items, maps and sprites read from the Perfect Water Blue ROM (by DarthBR and "
                                      "CreamELDudJafar), using the pret FireRed decompilation for its formats.",
                            "date": "2025-01-22", "rev": 0, "connected_first": True, "ferry": True},
    "gaia": {"slug": "gaia", "name": "Gaia", "sha1": "d5b1e77975fcda831e0e9a7b527906bf3f40ecd0",
             "credit": "Pokédex, encounters, items, maps and sprites read from the Gaia ROM (by Spherical Ice), "
                       "using the pret FireRed decompilation for its formats.",
             "date": "2018-11-08", "rev": 2, "connected_first": True, "kanto": "Orbtus", "evos": EVOS_EXPANDED},  # v3.2's release
    "glazed": {"slug": "glazed", "name": "Glazed", "sha1": "cab1cb353deefc15498e7b37160aafe772d62776",
               "credit": "Pokédex, encounters, items, maps and sprites read from the Glazed ROM (by Lucbui), "
                         "using the pret Emerald decompilation for its formats.",
               "date": "2022-05-12", "rev": 1, "connected_first": True, "kanto": "Tunod",  # 9.1's patch file date
               # its map sections' names (gRegionMapEntries): Johto's among Tunod's, then Rankor's islands
               "regions": [("Johto", [(0x29, 0x30), (0x33, 0x34), (0x54, 0x55), (0x5E, 0x93), (0x9B, 0xA1), (0xAD, 0xB0)]),
                           ("Rankor", [(0x34, 0x35), (0xA1, 0xAB)])]},
    "lightplatinum": {"slug": "light-platinum", "name": "Light Platinum", "sha1": "625fcf5859bef24a8b5bdff642e078a79b19ff2d",
                      "credit": "Pokédex, encounters, items, maps and sprites read from the Light Platinum ROM (by WesleyFG; "
                                "English by Ruka Prince, Ash493 and Snakebyte), using the pret Ruby decompilation for its formats.",
                      "date": "2017-05-11", "rev": 1, "connected_first": True, "kanto": "Zhery",  # the English patch's upload
                      # Lauren's map sections: its 500 routes, towns and road (gRegionMapEntries); the rest are Zhery's
                      "regions": [("Lauren", [(0x1B, 0x1C), (0x29, 0x37), (0x3D, 0x3F), (0x42, 0x43), (0x50, 0x51)])]},
    "unbound": {"slug": "unbound", "name": "Unbound", "sha1": "b4776b82a4c7915d0fadeaa27e013523f99dfd94",
                "credit": "Pokédex, encounters, items, maps and sprites read from the Unbound ROM (by Skeli Games), "
                          "using the pret FireRed decompilation and CFRU's source for its formats.",
                "date": "2023-03-30", "rev": 3, "connected_first": True, "kanto": "Borrius", "sevii": "Borrius",  # rev 1: Shadow Base; 2: no Mega reverts; 3: CFRU learnsets
                "evos": EVOS_CFRU, "tutors": False,  # its tutor table runs into the TM list in a format not worked out
                # its map table, each group's address XORed with a key: what its Overworld_GetMapHeaderByGroupAndId
                # (replaced: ldr r2, =0x09ED15D5; bx r2) reads, ldr r3, =0x08B70498 ... ldr r3, =0x00B749DE; eors
                "map_groups": (0xB70498, 0xB749DE)},  # the ROM file's date: the ROM shows no version
    "odyssey": {"slug": "odyssey", "name": "Odyssey", "sha1": "8745ddbdbfadf6abaf66de4e9055923b62eb4668",
                "credit": "Pokédex, encounters, items, maps and sprites read from the Odyssey ROM (by PacoScarso), "
                          "using the pret FireRed decompilation for its formats.",
                "date": "2025-07-01", "rev": 1, "connected_first": True, "kanto": "Talrega", "sevii": "Talrega"},  # v4.1.1's month: the ROM shows no version; rev 1: item balls
    "ghostgrey": {"slug": "ghost-grey", "name": "Ghost Grey", "sha1": "fc52390b8cb831745620e1f0e02c34ba09406d55",
                  "credit": "Pokédex, encounters, items, maps and sprites read from the Ghost Grey ROM (by JoeyZeed), "
                            "using the pret FireRed decompilation for its formats.",
                  "date": "2026-10-06", "rev": 0, "connected_first": True, "sevii": "Kanto",  # v1.0.4's listed update: the ROM shows no version
                  "tutors": False,  # its tutor code moved: no table pointer at FireRed's site, table not looked for
                  "props": True},  # 116 species slots are cutscene pictures (all stats 1: "Car", "MirrorM", "BlueHoF")
    "hyperemerald": {"slug": "hyper-emerald", "name": "Hyper Emerald", "sha1": "f82238b71fe9ee27fd40dda727057b59d3b6578e",
                     "credit": "Pokédex, encounters, items, maps and sprites read from the Hyper Emerald ROM (by Destvol, Satochu "
                               "and others; English by Luciano fire, Gustavo Neves and Li Yun), using the pret Emerald "
                               "decompilation for its formats.",
                     "date": "2026-01-25", "rev": 1, "connected_first": True, "kanto": "Hoenn", "evos": EVOS_HYPER,  # v5.7's listed update; rev 1: learnsets
                     # Sinnoh's towns, routes and lakes among its map sections (gRegionMapEntries); the rest are Hoenn's
                     "regions": [("Sinnoh", [(0x33, 0x37), (0x5B, 0x65), (0x6D, 0x6E), (0x6F, 0x71), (0x7A, 0x7B), (0x7D, 0x7E),
                                             (0x7F, 0x81), (0x84, 0x8A), (0x8B, 0x8D), (0x8E, 0x96), (0x97, 0x9E), (0x9F, 0xA1),
                                             (0xA4, 0xAB), (0xAC, 0xB2), (0xB3, 0xB5), (0xB8, 0xB9), (0xBA, 0xC1), (0xC8, 0xC9)])]},
    # the DNS team's Emerald (not the decomp "Perfect Emerald" v8.6, a different hack): its slug keeps the two apart
    "dnsperfectemerald": {"slug": "dns-perfect-emerald", "name": "DNS Perfect Emerald", "sha1": "f63e1de9cdbb3f1736e28aedb75baaead5644f66",
                          "credit": "Pokédex, encounters, items, maps and sprites read from the Perfect Emerald ROM (by DarthBR and "
                                    "CreamELDudJafar), using the pret Emerald decompilation for its formats.",
                          "date": "2025-01-22", "rev": 0, "connected_first": True, "kanto": "Hoenn"},  # the series' listed update
    "ashesjourney": {"slug": "ashes-journey", "name": "Ashes Journey", "sha1": "838e41e058584769a572844ee44b3ba15f4f87ce",
                     "credit": "Pokédex, encounters, items, maps and sprites read from the Ashes Journey ROM, "
                               "using the pret FireRed decompilation and CFRU's source for its formats.",
                     "date": "2026-12-04", "rev": 2, "connected_first": True,  # rev 1: Megas from their species, not back; 2: CFRU learnsets
                     "evos": EVOS_CFRU, "tutors": False,  # CFRU (Dynamic Pokémon Expansion) on FireRed 1.0
                     "nmoves": 896,  # its last move, Rapid Flow (895), then script words: "Set Flag", "Item"
                     "colors": False,  # every species' is 0 (Red)
                     "fairy": 9,  # Clefairy, Togepi, Sylveon and an Arceus form are type 9 (FireRed's ???)
                     "at": {"type_names": 0x14B9AA4}},  # CFRU's names (23 Fairy, which its Sylveon evolution names)
    "radicalred": {"slug": "radical-red", "name": "Radical Red", "sha1": "964f951a0fdaf209e4ea1344883ef0d557bb3a80",
                   "credit": "Pokédex, encounters, items, maps and sprites read from the Radical Red ROM (by soupercell), "
                             "using the pret FireRed decompilation and CFRU's source for its formats.",
                   "date": "2024-03-22", "rev": 1, "connected_first": True,  # v4.1's release: the ROM shows no version; rev 1: learnsets
                   "evos": EVOS_CFRU, "tutors": False,  # CFRU on FireRed 1.0
                   "nmoves": 1004,  # its last move, Rapid Flow (1003), then garbage ("xo6HsTl5Uym1")
                   "colors": False,  # every species' is 0 (Red)
                   "at": {"type_names": 0x110140C}},  # CFRU's names (23 Fairy)
    "gschronicles": {"slug": "gs-chronicles", "name": "GS Chronicles", "sha1": "25f8840ecb58e584edf18ffde35f845e94f3f17c",
                     "credit": "Pokédex, encounters, items, maps and sprites read from the GS Chronicles ROM, "
                               "using the pret FireRed decompilation and CFRU's source for its formats.",
                     "date": "2026-06-30", "rev": 0, "connected_first": True,  # the Thor file's date: the ROM shows no version
                     "kanto": "Johto", "sevii": "Kanto",  # its map sections after Johto's: Pewter City, Routes 3-6
                     "evos": EVOS_CFRU, "tutors": False,  # CFRU on FireRed 1.0
                     "nmoves": 938,  # its last move, Rapid Flow (937), then "F-"
                     "colors": False,  # every species' is 0 (Red)
                     # no Pokédex number, used by no trainer or encounter the reader finds: 253 "Missingno." (all stats 0)
                     # and 706 "Warrior" (FireRed's "?" picture), 1274-1278 copies with 1 or 255 HP (Bellsprout, Seaking...)
                     "skip": (253, 706, 1274, 1275, 1276, 1277, 1278)},
    "vega": {"slug": "vega", "name": "Vega", "sha1": "fc5d3f5f24f33b8e595ae2fbe1afded740ed19bb",
             "credit": "Pokédex, encounters, items, maps and sprites read from the Vega ROM (by its Japanese team; English by "
                       "Dr. Akimbo), using the pret FireRed decompilation for its formats.",
             "date": "2020-08-23", "rev": 0, "connected_first": True, "kanto": "Tohoak"},  # GameBrew's last update: the ROM shows no version
    "crystaladvance": {"slug": "crystal-advance", "name": "Crystal Advance", "sha1": "8bbb95e3a9686b00eeadbde49e0118964a7c7a97",
                       "credit": "Pokédex, encounters, items, maps and sprites read from the Crystal Advance ROM (by Kertra, "
                                 "from Liquid Crystal by Linkandzelda and Zeikku), using the pret FireRed decompilation for its formats.",
                       "date": "2022-01-21", "rev": 0, "connected_first": True, "sevii": "Johto",  # Johto's sections after Kanto's
                       "evos": EVOS_CRYSTAL, "names": {29: "Nidoran♀", 32: "Nidoran♂"},  # it names both "Nidoran"
                       "mapsecs": (0x58, 0xF4)},  # its map sections run on past FireRed's to 0xF3 (Science Complex)
    "firered": {"sha1": "dd5945db9b930750cb39d00c84da8571feebf417"},  # vanilla FireRed (USA 1.1): the check only
}
# Where the game's code holds each table's address: literal pool offsets in FireRed (USA) 1.0, 1.1 (and the function
# that loads it, in pret's names). The pointer read there is the table, wherever the hack moved it.
SITES = {
    "species_info": (0x012754, 0x012768),  # gSpeciesInfo: GetMonData's stat lookups
    "species_names": (0x011450, 0x011464),  # gSpeciesNames
    "learnsets": (0x03EA7C, 0x03EA90),  # gLevelUpLearnsets: GiveMonInitialMoveset
    "evolutions": (0x042F6C, 0x042F80),  # gEvolutionTable: GetEvolutionTargetSpecies
    "moves": (0x00E3D8, 0x00E3EC),  # gBattleMoves
    "move_names": (0x0308A4, 0x0308B8),  # gMoveNames
    "move_descs": (0x0E5440, 0x0E5454),  # gMoveDescriptionPointers
    "items": (0x09A8D8, 0x09A8EC),  # gItems: ItemId_GetName...
    "item_icons": (0x09899C, 0x0989B0),  # gItemIconTable
    "tm_moves": (0x125A8C, 0x125B04),  # sTMHMMoves: ItemIdToBattleMoveId
    "tutor_moves": (0x120BE4, 0x120C5C),  # sTutorMoves
    "tutor_compat": (0x120C30, 0x120CA8),  # sTutorLearnsets
    "tm_compat": (0x043C68, 0x043C7C),  # sTMHMLearnsets: CanMonLearnTMHM
    "egg_moves": (0x045C50, 0x045C64),  # gEggMoves
    "dex_num": (0x04323C, 0x043250),  # sSpeciesToNationalPokedexNum
    "dex_entries": (0x088E34, 0x088E48),  # gPokedexEntries
    "ability_names": (0x0D8004, 0x0D8018),  # gAbilityNames
    "ability_descs": (0x1367A8, 0x136820),  # gAbilityDescriptionPointers
    "type_names": (0x0309C8, 0x0309DC),  # gTypeNames
    "front_pics": (0x00ECA8, 0x00ECBC),  # gMonFrontPicTable
    "back_pics": (0x00ED58, 0x00ED6C),  # gMonBackPicTable
    "palettes": (0x04410C, 0x044120),  # gMonPaletteTable: GetMonSpritePalFromSpeciesAndPersonality
    "shiny_palettes": (0x044144, 0x044158),  # gMonShinyPaletteTable
    "wild": (0x082990, 0x0829A4),  # gWildMonHeaders: GetCurrentMapWildMonHeaderId
    "map_groups": (0x05524C, 0x055260),  # gMapGroups: Overworld_GetMapHeaderByGroupAndId
    "map_names": (0x0C0C94, 0x0C0CA8),  # sMapNames: GetMapName
    "trainers": (0x00FC00, 0x00FC14),  # gTrainers
    "trainer_class_names": (0x0D80A0, 0x0D80B4),  # gTrainerClassNames
    "trainer_pics": (0x03473C, 0x034750),  # gTrainerFrontPicTable
    "trainer_pals": (0x03474C, 0x034760),  # gTrainerFrontPicPaletteTable
    "ferry": (0x1471B0, 0x147228),  # sWarpDestinations (seagallop.c): where the Seagallop ferry docks
    "new_game_warp": (0x054A04, 0x054A18),  # WarpToPlayersRoom's code itself (not a pointer): mov r0, #group / r1, #num
}
# Emerald and Ruby hacks (binary hacks keep the game's code): each table by its symbol in pret's decompilation
# (data-src/syms, from pret's "symbols" branches: pokeemerald.sym, pokeruby.sym), read where the vanilla game's code
# holds its address (vanilla ROMs in data-src/roms: emerald.gba, ruby.gba), as SITES does for FireRed. A number:
# a table with no symbol, at its vanilla address (Ruby's TM moves). region_map: gRegionMapEntries, the places' names.
GEN3 = {
    "e": ("emerald.gba", "pokeemerald.sym", {
        "species_info": "gSpeciesInfo", "species_names": "gSpeciesNames", "learnsets": "gLevelUpLearnsets",
        "evolutions": "gEvolutionTable", "moves": "gBattleMoves", "move_names": "gMoveNames",
        "move_descs": "gMoveDescriptionPointers", "items": "gItems", "item_icons": "gItemIconTable", "tm_moves": "sTMHMMoves",
        "tutor_moves": "gTutorMoves", "tutor_compat": "sTutorLearnsets", "tm_compat": "gTMHMLearnsets", "egg_moves": "gEggMoves",
        "dex_num": "sSpeciesToNationalPokedexNum", "dex_entries": "gPokedexEntries", "ability_names": "gAbilityNames",
        "ability_descs": "gAbilityDescriptionPointers", "type_names": "gTypeNames", "front_pics": "gMonFrontPicTable",
        "back_pics": "gMonBackPicTable", "palettes": "gMonPaletteTable", "shiny_palettes": "gMonShinyPaletteTable",
        "wild": "gWildMonHeaders", "map_groups": "gMapGroups", "region_map": "gRegionMapEntries", "trainers": "gTrainers",
        "trainer_class_names": "gTrainerClassNames", "trainer_pics": "gTrainerFrontPicTable",
        "trainer_pals": "gTrainerFrontPicPaletteTable", "tile_flags": "sTileBitAttributes"}),
    "r": ("ruby.gba", "pokeruby.sym", {
        "species_info": "gBaseStats", "species_names": "gSpeciesNames", "learnsets": "gLevelUpLearnsets",
        "evolutions": "gEvolutionTable", "moves": "gBattleMoves", "move_names": "gMoveNames",
        "move_descs": "gMoveDescriptions", "items": "gItems", "tm_moves": 0x08376504, "tm_compat": "gTMHMLearnsets",
        "egg_moves": "gEggMoves", "dex_num": "gSpeciesToNationalPokedexNum", "dex_entries": "gPokedexEntries",
        "ability_names": "gAbilityNames", "ability_descs": "gAbilityDescriptions", "type_names": "gTypeNames",
        "front_pics": "gMonFrontPicTable", "back_pics": "gMonBackPicTable", "palettes": "gMonPaletteTable",
        "shiny_palettes": "gMonShinyPaletteTable", "wild": "gWildMonHeaders", "map_groups": "gMapGroups",
        "region_map": "gRegionMapEntries", "trainers": "gTrainers", "trainer_class_names": "gTrainerClassNames",
        "trainer_pics": "gTrainerFrontPicTable", "trainer_pals": "gTrainerFrontPicPaletteTable",
        "tile_flags": "sTileBitAttributes"}),
}
SYMS = os.path.join(ROOT, "data-src", "syms")


@functools.lru_cache(maxsize=None)
def gen3_sites(game):
    """{table: (its vanilla address, [where the vanilla code holds it])}, and where WarpToTruck sets the new game's map."""
    rom, symfile, names = GEN3[game]
    v = open(os.path.join(ROMS, rom), "rb").read()
    sym = {}
    for line in open(os.path.join(SYMS, symfile)):
        a, _, _, name = line.split()[:4]
        sym.setdefault(name, int(a, 16))
    out = {}
    for key, s in names.items():
        a = s if isinstance(s, int) else sym[s]
        out[key] = (a - 0x08000000, [m.start() for m in re.finditer(re.escape(struct.pack("<I", a)), v) if m.start() % 4 == 0])
    return out, sym["WarpToTruck"] - 0x08000000 + 10  # movs r0, #group; movs r1, #num (Emerald and Ruby alike)


NUM_SPECIES, NUM_TMHM, NUM_TUTOR = 412, 58, 15  # FireRed's sizes; species, items, moves and abilities are counted
# (count_names()) where a hack has more. shortcut: FireRed's TM and tutor counts (Unbound's 120 TMs need its own reader)
KANTO_MAPSEC, MAPSEC_NONE, SEVII_MAPSEC = 0x58, 0xC5, 0x8F  # region_map_sections.json: names cover KANTO..NONE
TYPES = ["normal", "fighting", "flying", "poison", "ground", "rock", "bug", "ghost", "steel", "???",
         "fire", "water", "grass", "electric", "psychic", "ice", "dragon", "dark"]
SPECIAL_TYPES = {"fire", "water", "grass", "electric", "psychic", "ice", "dragon", "dark"}  # Gen 3: the type decides
GROWTH = ["Medium Fast", "Erratic", "Fluctuating", "Medium Slow", "Fast", "Slow"]  # GROWTH_* order
EGG_GROUPS = ["", "Monster", "Water 1", "Bug", "Flying", "Field", "Fairy", "Grass", "Human-Like", "Water 3", "Mineral",
              "Amorphous", "Water 2", "Ditto", "Dragon", "Undiscovered"]  # EGG_GROUP_* order
COLORS = ["Red", "Blue", "Yellow", "Green", "Black", "Brown", "Purple", "Gray", "White", "Pink"]  # BODY_COLOR_*
LAND_RATES = [20, 20, 10, 10, 10, 10, 5, 5, 4, 4, 1, 1]  # wild_encounter.c: ChooseWildMonIndex_Land
WATER_RATES = [60, 30, 5, 4, 1]  # ChooseWildMonIndex_WaterRock (surfing and Rock Smash)
FISH_RATES = [("OLD ROD", [70, 30], 0), ("GOOD ROD", [60, 20, 20], 2), ("SUPER ROD", [40, 40, 15, 4, 1], 5)]  # ChooseWildMonIndex_Fishing
ITCATS = ["Items", "Key Items", "Poké Balls", "TMs & HMs", "Berries"]  # the bag's pockets, POCKET_* order
KINDL = {"g": "Ground item", "h": "Hidden item", "n": "NPC gift", "s": "Shop"}
METHODS = ["Walk", "Surf", "Fish", "Rock Smash", "Static"]
BLOCK = STEP = 16  # a metatile and an event step are both 16 px
DIRS = {1: "South", 2: "North", 3: "West", 4: "East"}  # CONNECTION_*
# the length of every script command (asm/macros/event.inc), 0x5c trainerbattle by its type below
SCRIPT_LEN = bytes.fromhex(
    "010101010505060602020303010102060306060603090505050505030306060609050505050305010303030305010103010301040301"
    "030202080808080808080808050105050505030505030303030709030503050305070505010400010101030303070304010501010101"
    "010103050606010505050102050f03050304020404040404040605050503040101010103060606040304030203030205030403030105"
    "090103010203060509030505010505080103030306010505050606050506030303020801040205010101060303010308040506")
TRAINERBATTLE_PTRS = [2, 3, 3, 1, 3, 2, 4, 3, 4, 2]  # its text / script pointers by TRAINER_BATTLE_* type
GFX_ITEM_BALL = 92  # FireRed's OBJ_EVENT_GFX_ITEM_BALL
VAR_RESULT = 0x800D  # an item ball's shared script finds the item a native call put here
STD_GIVE, STD_FIND = 0, 1  # callstd STD_OBTAIN_ITEM / STD_FIND_ITEM after setorcopyvar 0x8000 item, 0x8001 amount
# the game's characters (charmap.txt), 0x00-0xF6; 0x53/0x54 are PK MN
CHARS = (" ÀÁÂÇÈÉÊËÌ\0ÎÏÒÓÔŒÙÚÛÑßàá\0çèéêëì\0îïòóôœùúûñºª\0&+" + "\0" * 6 + "=;" + "\0" * 26 + "¿¡" + "\0" * 7
         + "Í%()" + "\0" * 10 + "â" + "\0" * 6 + "í" + "\0" * 21 + "<>" + "\0" * 26 + "0123456789!?.-·…“”‘’♂♀¥,×/"
         + "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz▶:ÄÖÜäöü")
assert len(CHARS) == 0xF7 and CHARS[0xA1] == "0" and CHARS[0xBB] == "A" and CHARS[0x1B] == "é"


# ---------- reading the ROM ----------

class Rom:
    # a primary tileset's metatiles, tiles and palettes, a metatile's bytes (2 or 3 layers of 4 tiles), and the map
    # grid's metatile bits: FireRed's; Emerald and its hacks differ (tools/import_romatlas.py)
    NMETA, NTILE, NPAL, MTSIZE, IDMASK = 640, 640, 7, 16, 0x3FF
    new_battle = False  # pokeemerald-expansion's trainerbattle (tools/import_romatlas.py)
    group_xor = 0  # a hack that stores its map groups' addresses XORed with a key (HACKS "map_groups")
    # struct Item: its size, name length, and where price, description and pocket are; TUTORS: (count, bytes of flags
    # a species) and DEX: struct PokedexEntry's layout (build()), where a hack's aren't the game's (tools/import_frdecomp.py)
    ITEM, TUTORS, DEX = (44, 14, 0x10, 0x14, 0x1A), None, None
    nmoves = None  # HACKS "nmoves": where a hack's move names stop, when other strings follow them (Ashes Journey's "Set Flag")
    body_colors = True  # HACKS "colors": False where every species' body colour is 0 (CFRU's DPE leaves it unset)
    fairy = None  # HACKS "fairy": the type a hack made Fairy in ???'s place (Ashes Journey's 9)
    skip = ()  # HACKS "skip": species slots that are no Pokémon (GS Chronicles' "Missingno.", its scripted copies)

    game = "fr"

    def __init__(self, path, rev=None):
        self.d = open(path, "rb").read()
        # Game Freak's header (rom_header_gf.c) names the game, whatever game code a hack gives itself (Ultra Violet: PUVV;
        # Ashes Journey renames it "pokemon ASH version", FireRed 1.0 inside)
        gf = self.d[0x108:0x120]
        self.game = "fr" if gf.startswith((b"pokemon red version\0", b"pokemon ASH version\0")) else "e" if gf.startswith(b"pokemon emerald version") \
            else "r" if self.d[0xAC:0xAF] in (b"AXV", b"AXP") else None  # Ruby, Sapphire: no Game Freak header yet, their game code
        assert self.game, f"{path}: not built on FireRed, Emerald or Ruby"
        self.at = {}
        if self.game != "fr":
            # each table where the most of the vanilla code's places for it now point (a table the code doesn't name
            # where it was); Emerald's and Ruby's maps and tilesets: tools/import_romatlas.py tileset_format()
            self.rev = 0
            sites, self.start_site = gen3_sites(self.game)
            for name, (a, where) in sites.items():
                vals = [self.u32(o) - 0x08000000 for o in where if 0x08000000 <= self.u32(o) < 0x08000000 + len(self.d)]
                self.at[name] = max(set(vals), key=vals.count) if vals else a
            return
        self.rev = self.d[0xBC] if rev is None else rev
        assert self.rev in (0, 1), self.rev
        self.start_site = SITES["new_game_warp"][self.rev]
        for name, offs in SITES.items():
            if name != "new_game_warp":
                self.at[name] = self.ptr(offs[self.rev])
                if self.at[name] is None and name.startswith("tutor_"):  # tutor code a hack replaced (Ghost Grey's): HACKS tutors False
                    del self.at[name]
                    continue
                assert self.at[name] is not None, f"{name}: no table pointer at {offs[self.rev]:#x}"

    def trainer_info(self, tid):
        """(class, picture, name, [(species, level)]) of a trainer: Gen 3's struct Trainer, its party of 8-byte
        TrainerMonNoItemDefaultMoves or 16-byte entries with items or moves (partyFlags bit 0 / 1)."""
        o = self.at["trainers"] + 0x28 * tid
        size, party, step = self.d[o + 0x20], self.ptr(o + 0x24), 16 if self.d[o] & 1 else 8
        mons = [(self.u16(party + step * j + 4), self.d[party + step * j + 2]) for j in range(min(size, 6))] if party else []
        return self.d[o + 1], self.d[o + 3], self.name(o + 4, 12), mons

    def portrait(self, pic):
        """(4bpp tiles, colours) of a trainer picture, or None (tools/import_romatlas.py: tables it didn't find)."""
        if "trainer_pics" not in self.at:
            return None
        p, pal = self.ptr(self.at["trainer_pics"] + 8 * pic), self.ptr(self.at["trainer_pals"] + 8 * pic)
        if p is None or pal is None or self.d[p] != 0x10:
            return None
        return self.lz77(p), self.colors(pal, compressed=True)

    def tile_data(self, ts):
        """A tileset's tile pictures (4bpp), LZ77-compressed where it says so."""
        tiles = self.ptr(ts + 4)
        if self.d[ts] and self.d[tiles] != 0x10:
            print(f"  tileset {ts + 0x08000000:#x} says compressed but its tiles aren't LZ77: drawn as stored")
        return self.lz77(tiles) if self.d[ts] and self.d[tiles] == 0x10 else self.d[tiles:tiles + 32 * 1024]

    def ok(self, o, n=4):
        return 0 <= o <= len(self.d) - n

    def u8(self, o):
        return self.d[o]

    def u16(self, o):
        return struct.unpack_from("<H", self.d, o)[0]

    def s16(self, o):
        return struct.unpack_from("<h", self.d, o)[0]

    def u32(self, o):
        return struct.unpack_from("<I", self.d, o)[0]

    def s32(self, o):
        return struct.unpack_from("<i", self.d, o)[0]

    def ptr(self, o):
        """The ROM offset a pointer at o holds, or None if it isn't one."""
        v = self.u32(o)
        return v - 0x08000000 if 0x08000000 <= v < 0x08000000 + len(self.d) else None

    def text(self, o, limit=2000):
        """Game text as plain words: line breaks and page breaks are spaces, the player's name is "Player"."""
        if o is None:  # no text where a pointer should be
            return ""
        out, i = [], o
        while i < o + limit:
            b = self.d[i]
            i += 1
            if b == 0xFF:
                break
            if b in (0xFE, 0xFA, 0xFB):
                out.append(" ")
            elif b == 0xFD:  # a buffered name
                out.append({1: "Player", 6: "Rival"}.get(self.d[i], ""))
                i += 1
            elif b == 0xFC:  # a control code and its arguments (colours, pauses...)
                c = self.d[i]
                i += 1 + {1: 1, 2: 1, 3: 1, 4: 3, 5: 1, 6: 1, 8: 1, 0x0B: 2, 0x10: 2, 0x11: 2, 0x12: 1}.get(c, 0)
            elif b == 0x53:
                out.append("PK")
            elif b == 0x54:
                out.append("MN")
            elif b < len(CHARS) and CHARS[b] != "\0":
                out.append(CHARS[b])
        return re.sub(r"\s+", " ", "".join(out)).strip()

    def name(self, o, n):
        """A fixed-width name field (names, moves, items...), in the game's capitals tidied (tidy())."""
        return tidy(self.text(o, n))

    def lz77(self, o):
        """GBA BIOS LZ77 (type 0x10) data at o."""
        assert self.d[o] == 0x10, f"no LZ77 data at {o:#x}"
        size = self.u32(o) >> 8
        out, i = bytearray(), o + 4
        while len(out) < size:
            flags = self.d[i]
            i += 1
            for bit in range(8):
                if len(out) >= size:
                    break
                if flags & (0x80 >> bit):
                    a, b = self.d[i], self.d[i + 1]
                    i += 2
                    n, back = (a >> 4) + 3, ((a & 0xF) << 8 | b) + 1
                    for _ in range(n):  # before the start: what the BIOS finds in its buffer, taken as 0 (Vega's Syleafid)
                        out.append(out[-back] if back <= len(out) else 0)
                else:
                    out.append(self.d[i])
                    i += 1
        return bytes(out[:size])

    def colors(self, o, n=16, compressed=False):
        """n BGR555 colours at o as (r, g, b) bytes."""
        raw = self.lz77(o) if compressed else self.d[o:o + 2 * n]
        out = []
        for k in range(n):
            v = struct.unpack_from("<H", raw, 2 * k)[0]
            out.append(bytes(((v >> s) & 31) * 255 // 31 for s in (0, 5, 10)))
        return out


# Gen 3's names written as one word in capitals, as its games' guides write them
CAMEL = {w.lower(): w for w in ("DynamicPunch ThunderPunch ThunderShock SonicBoom DoubleSlap SmokeScreen SolarBeam PoisonPowder "
                                "BubbleBeam DragonBreath ExtremeSpeed AncientPower SmellingSalt GrassWhistle FeatherDance "
                                "FaintAttack SelfDestruct ViceGrip TwistedSpoon BlackGlasses SilverPowder NeverMeltIce "
                                "DeepSeaTooth DeepSeaScale BrightPowder").split()}


def count_names(r, base, size, stride=None):
    """How many entries a name table has: names run until one that isn't a name (a hack's added moves and abilities
    make the table longer). A name starts with a letter or digit and holds only the game's characters, ended by 0xFF
    or filling the field (Rocket Edition's "Mega Launcher")."""
    n = 0
    while n < 2048:
        f = r.d[base + (stride or size) * n:base + (stride or size) * n + size]
        f = f[:f.index(0xFF)] if 0xFF in f else f
        if not f or f[0] == 0 or not all(b in (0, 0x53, 0x54) or b < len(CHARS) and CHARS[b] != "\0" for b in f):
            break
        n += 1
    return n


def tidy(s):
    """The game's capitals as a guide writes them: "POKé BALL" is "Poké Ball", "TM01" and "HP UP" stay."""
    s = s.replace("PKMN", "Pokémon").replace("POKéMON", "Pokémon").replace("POKé", "Poké")
    def word(w):
        if w.lower() in CAMEL:
            return CAMEL[w.lower()]
        if re.fullmatch(r"(?:TM|HM)\d+|HP|PP|EXP\.?|SS|S\.S\.|TV|PC|GB|[IVX]+|\d\w*", w) or not re.search(r"[A-Z]{2}", w):
            return w
        return w[0] + w[1:].lower()
    return re.sub(r"[^\s\-]+", lambda m: word(m.group(0)), s)


def png(width, height, pixels, colors):
    """A 4-bit palette PNG (as ROMDocs' Gen 3 sprites are): pixels are colour indices, index 0 transparent."""
    rows = b"".join(b"\0" + bytes((pixels[y * width + x] << 4) | pixels[y * width + x + 1] for x in range(0, width, 2))
                    for y in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 4, 3, 0, 0, 0))
            + chunk(b"PLTE", b"".join(colors)) + chunk(b"tRNS", b"\0") + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def tiled(data, tw, th):
    """4bpp 8x8 tiles, row by row, tw x th of them -> colour indices of the (tw*8) x (th*8) picture."""
    w = tw * 8
    px = [0] * (w * th * 8)
    for t in range(tw * th):
        ox, oy = t % tw * 8, t // tw * 8
        for i in range(32):
            b = data[t * 32 + i]
            y, x = i // 4, i % 4 * 2
            px[(oy + y) * w + ox + x], px[(oy + y) * w + ox + x + 1] = b & 15, b >> 4
    return px


def key_of(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower().replace("é", "e").replace("♀", "-f").replace("♂", "-m")).strip("-")


def levels(lo, hi):
    return f"L{lo}" if lo == hi else f"L{lo}-{hi}"


def table(entries):
    """[(name, rate, lo, hi)] -> ROMDocs entries, one per species (rates summed, levels spanned), by rate."""
    out = {}
    for n, rate, lo, hi in entries:
        e = out.setdefault(n, [n, 0, lo, hi])
        e[1] += rate
        e[2], e[3] = min(e[2], lo), max(e[3], hi)
    return [[n, r, levels(lo, hi)] for n, r, lo, hi in sorted(out.values(), key=lambda e: -e[1])]


# ---------- scripts ----------

def walk(r, start, limit=3000, lens=None):
    """Every command a script can run from start, following goto / call (and their _if forms) and a trainer battle's
    after-battle script: [(opcode, offset of its arguments)]. Stops at an opcode FireRed doesn't have (a hack's own).
    A Rom with its own walk (tools/import_exrom.py: pokeemerald-expansion's commands) walks its way. lens: the
    commands' lengths, for a caller that knows more of them (import_romatlas.trips())."""
    if hasattr(r, "walk"):
        return r.walk(start, limit)
    lens = lens or getattr(r, "SCRIPT_LEN", SCRIPT_LEN)  # a hack's own commands' lengths (Elite Redux's: tools/import_emdecomp.py)
    out, seen, todo = [], set(), [start]
    while todo and len(out) < limit:
        o = todo.pop()
        while o is not None and o not in seen and 0 <= o < len(r.d) - 16 and len(out) < limit:
            seen.add(o)
            op = r.d[o]
            if op >= len(lens):
                break
            out.append((op, o + 1))
            n = lens[op]
            if op == 0x5C and r.new_battle:  # pokeemerald-expansion's: flags, local id, trainer, 3 pointers, the same for
                n = 41                        # a second trainer, 2 pointers, a byte; flag 0x10: retAddrA continues
                if r.d[o + 1] & 0x10:
                    todo.append(r.ptr(o + 13))
            elif op == 0x5C:  # trainerbattle type, trainer, local id, then pointers by type
                t = r.d[o + 1]
                if t >= len(TRAINERBATTLE_PTRS):
                    break
                n = 6 + 4 * TRAINERBATTLE_PTRS[t]
                if t in (1, 2, 6, 8):  # ...CONTINUE_SCRIPT: the last pointer is a script
                    todo.append(r.ptr(o + n - 4))
            if op in (0x04, 0x05):
                todo.append(r.ptr(o + 1))
            elif op in (0x06, 0x07):
                todo.append(r.ptr(o + 2))
            if op in (0x02, 0x03, 0x05, 0x08):  # end, return, goto, gotostd
                break
            o += n
    return out


def script_facts(r, start):
    """What a script does that a guide shows: items it gives (item, qty, "g" found / "n" given), Pokémon it gives or
    battles (species, level, note), marts (item lists), trainer battles (ids) and warps ((group, num))."""
    items, mons, marts, trainers, warps = [], [], [], [], []
    if start is None:
        return items, mons, marts, trainers, warps
    var = {}
    for op, a in walk(r, start):
        if op == 0x1A:  # setorcopyvar: giveitem / finditem put the item and amount in 0x8000 / 0x8001
            var[r.u16(a)] = r.u16(a + 2)
        elif op == 0x16:  # setvar does the same in some hacks' scripts
            var[r.u16(a)] = r.u16(a + 2)
        elif op == 0x09 and r.d[a] in (STD_GIVE, STD_FIND) and 0x8000 in var:
            items.append((var[0x8000], var.get(0x8001, 1), "g" if r.d[a] == STD_FIND else "n"))
        elif op == 0x44:  # additem: given without the usual message
            items.append((r.u16(a), r.u16(a + 2), "n"))
        elif op == 0x79:
            mons.append((r.u16(a), r.d[a + 2], "Gift"))
        elif op == 0x7A:
            mons.append((r.u16(a), 5, "Gift egg"))  # eggs hatch at level 5
        elif op == 0xB6:
            mons.append((r.u16(a), r.d[a + 2], "One-time battle"))
        elif op == 0x86 and r.ptr(a) is not None:
            p, lst = r.ptr(a), []
            while r.u16(p) and len(lst) < 64:
                lst.append(r.u16(p))
                p += 2
            marts.append(lst)
        elif op == 0x5C:
            trainers.append(r.u16(a + (2 if r.new_battle else 1)))
        elif op == 0x25 and r.u16(a) == 0x17B:  # special DoSeagallopFerryScene: a ferry ride (reachable() decides where)
            warps.append("ferry")
        elif 0x39 <= op <= 0x3D or op == 0xD1:  # warp, warpsilent, warpdoor, warphole, warpteleport, warpspinenter
            warps.append((r.d[a], r.d[a + 1]))
        elif op == 0x3F:  # setdynamicwarp: where the map's warps to MAP_DYNAMIC go (reachable() decides)
            warps.append(("dynamic", r.d[a], r.d[a + 1]))
    return items, mons, marts, trainers, warps


# ---------- maps ----------

def read_maps(r):
    """{(group, num): map} for every map header the game's map table lists."""
    mg, maps = r.at["map_groups"], {}
    groups, x = [], r.group_xor
    group = lambda i: r.ptr(mg + 4 * i) if not x else (r.u32(mg + 4 * i) ^ x) - 0x08000000 \
        if 0x08000000 <= r.u32(mg + 4 * i) ^ x < 0x08000000 + len(r.d) else None
    while group(len(groups)) is not None:
        groups.append(group(len(groups)))
    starts = set(groups) | {mg}
    for g, base in enumerate(groups):
        n = 0
        while True:
            h = r.ptr(base + 4 * n)
            if h is None or n and base + 4 * n in starts or n > 255:
                break
            lay, ev = r.ptr(h), r.ptr(h + 4)
            if lay is not None and 0 < r.s32(lay) <= 0x400 and 0 < r.s32(lay + 4) <= 0x400 and r.ptr(lay + 12) is not None:
                try:  # else a slot the hack left without a layout; and junk past a group's end reads as nonsense
                    maps[(g, n)] = read_map(r, h, lay, ev)
                except (struct.error, TypeError, IndexError):
                    pass
            n += 1
    return maps


def read_map(r, h, lay, ev):
    m = {"w": r.s32(lay), "h": r.s32(lay + 4), "grid": r.ptr(lay + 12), "ts": (r.ptr(lay + 16), r.ptr(lay + 20)),
         "scripts": r.ptr(h + 8), "layout_id": r.u16(h + 0x12), "mapsec": r.d[h + 0x14], "type": r.d[h + 0x17],
         "floor": struct.unpack_from("<b", r.d, h + 0x1A)[0], "objects": [], "warps": [], "coords": [], "bgs": [], "conns": []}
    nobj, nwarp, ncoord, nbg = (0, 0, 0, 0) if ev is None else (n if r.ptr(ev + 4 + 4 * j) is not None else 0 for j, n in enumerate(r.d[ev:ev + 4]))  # a count with no list: none
    for i in range(nobj):
        o = r.ptr(ev + 4) + 24 * i
        m["objects"].append({"gfx": r.d[o + 1], "kind": r.d[o + 2], "x": r.s16(o + 4), "y": r.s16(o + 6),
                             "trainer": r.u16(o + 12), "script": r.ptr(o + 16), "tree": r.u16(o + 14), "rx": r.d[o + 10] & 0xF,
                             "flag": r.u16(o + 20)})
    for i in range(nwarp):
        o = r.ptr(ev + 8) + 8 * i
        m["warps"].append({"x": r.s16(o), "y": r.s16(o + 2), "id": r.d[o + 5], "to": (r.d[o + 7], r.d[o + 6])})
    for i in range(ncoord):
        o = r.ptr(ev + 12) + 16 * i
        m["coords"].append({"x": r.u16(o), "y": r.u16(o + 2), "script": r.ptr(o + 12)})
    for i in range(nbg):
        o = r.ptr(ev + 16) + 12 * i
        m["bgs"].append({"x": r.u16(o), "y": r.u16(o + 2), "kind": r.d[o + 5], "arg": r.u32(o + 8), "script": r.ptr(o + 8)})
    c = r.ptr(h + 12)
    if c is not None and r.ptr(c + 4) is not None:
        for i in range(min(r.s32(c), 16)):
            o = r.ptr(c + 4) + 12 * i
            m["conns"].append((r.d[o], r.s32(o + 4), (r.d[o + 8], r.d[o + 9])))
    return m


def map_scripts(r, m):
    """The map's own scripts (on load, on frame...): each a script, or a table of (var, value, script)."""
    out, p = [], m["scripts"]
    while p is not None and r.d[p] and len(out) < 32:
        kind, s = r.d[p], r.ptr(p + 1)
        if s is None:
            break
        if kind in (2, 4):  # MAP_SCRIPT_ON_FRAME_TABLE, ON_WARP_INTO_MAP_TABLE
            while r.u16(s) and r.ptr(s + 4) is not None:
                out.append(r.ptr(s + 4))
                s += 8
        else:
            out.append(s)
        p += 5
    return out


def place_names(r):
    """{map section: name}, from the game's own table."""
    if r.game == "fr":
        # MAPSECS: a hack that names sections before Kanto's or after FireRed's (Anime Version's Orange Islands)
        return {s: tidy(r.text(r.ptr(r.at["map_names"] + 4 * (s - KANTO_MAPSEC)))) for s in range(*getattr(r, "MAPSECS", (KANTO_MAPSEC, MAPSEC_NONE)))}
    if getattr(r, "place", None):  # a reader that read them itself (tools/import_emdecomp.py: past a gap, past 0xFF)
        return r.place
    rm, place = r.at["region_map"], {}  # Emerald's and Ruby's region map entries: x, y, width, height, the name
    while len(place) < 0xFF and r.ptr(rm + 8 * len(place) + 4) is not None:
        place[len(place)] = tidy(r.text(r.ptr(rm + 8 * len(place) + 4)))
    return place


BASE_ROMS = {"fr": "firered.gba", "e": "emerald.gba", "r": "ruby.gba"}


@functools.lru_cache(maxsize=None)
def base_game(game):
    """(ROM, maps, place names) of the game a hack is built on: data-src/roms/firered.gba, emerald.gba or ruby.gba."""
    r = Rom(os.path.join(ROMS, BASE_ROMS[game]))
    return r, read_maps(r), place_names(r)


def leftovers(r, maps, reach, place):
    """(leftovers, inherited, old, base): the base game's maps a hack on a new region left in its ROM, among those reached.

    Such a hack builds its region in new map slots and renames the base game's map sections for its own places, so
    each untouched map left in a section takes the new place's name: Petalburg City's map as Ceruleum's "Pastoral
    Rd.", Seven Island's as GS Chronicles' "Pewter City", in front of the real one, with FireRed's or Emerald's
    trainers and items. inherited: every map with the base game's layout in the base game's slot under a name that
    isn't the base game's for that slot (place: {map section: name} as the hack's ROM has them); leftovers: those
    that were towns or routes there; old: every town and route of the base game still in its slot with its layout,
    whatever it is called; base: every such map, rooms too. A room among the inherited may be one the hack uses (its new town's door into Emerald's
    Pokémon Center, a ship boarded in a cutscene), so which rooms go with the leftovers is the caller's reach.

    Only in a hack whose region isn't the base game's: where at least half the towns and routes reached are still
    the base game's place in its slot, the base region is the game's, and a renamed map is that game's own
    (Ashes Journey calls Viridian City "Auora Springs"; Rocket Edition's courtroom hangs off Six Island's map)."""
    if not os.path.isfile(os.path.join(ROMS, BASE_ROMS[r.game])):  # (FireRed's is optional: main()'s vanilla check)
        print("  the base game's ROM isn't in data-src/roms: its leftover maps aren't looked for")
        return set(), set(), set(), set()
    br, bmaps, bplace = base_game(r.game)

    def is_base(c):  # the base game's layout in the base game's slot
        m, b = maps[c], bmaps.get(c)
        return b is not None and (m["w"], m["h"]) == (b["w"], b["h"]) \
            and r.d[m["grid"]:m["grid"] + 2 * m["w"] * m["h"]] == br.d[b["grid"]:b["grid"] + 2 * b["w"] * b["h"]]

    def named_as_base(c):
        return c in bmaps and key_of(place.get(maps[c]["mapsec"]) or "?") == key_of(bplace.get(bmaps[c]["mapsec"]) or "")
    open_air = lambda m: m["type"] in (1, 2, 3, 6)  # town, city, route, ocean route
    base = {c for c in maps if is_base(c)}
    inherited = {c for c in base if place.get(maps[c]["mapsec"]) and bplace.get(bmaps[c]["mapsec"]) and not named_as_base(c)}
    old = {c for c in base if open_air(bmaps[c])}
    left = inherited & reach & old
    roads = [c for c in reach if open_air(maps[c]) or maps[c]["conns"]]  # (a hack may not keep map types: Crestfall's are all 0)
    kept = sum(named_as_base(c) for c in roads)
    if left:
        print(f"  {len(left)} towns and routes are the base game's maps under new names; {kept} of {len(roads)} are the base game's "
              f"places in their slots: " + ("the base region is the game's, so they stay" if 2 * kept >= len(roads) else "leftovers"))
    return (left, inherited, old, base) if 2 * kept < len(roads) else (set(), set(), set(), set())


def reachable(r, maps, ferry=False, block=()):
    """The maps a new game reaches from its first map by warps, connections and the warps its scripts make. ferry: a
    script starting the Seagallop ferry reaches its docks too (Vermilion, One to Seven Island, Cinnabar; not Navel Rock
    or Birth Island, which take event tickets): Ultra Violet's 4-Points Isle is a ride from One Island's harbor.
    block: maps never entered (leftovers())."""
    start = getattr(r, "start", None)  # (tools/import_frdecomp.py finds it in the code itself)
    if start is None:
        site = r.start_site
        assert r.d[site + 1] == 0x20 and r.d[site + 3] == 0x21, "the new game's warp: not mov r0, #group; mov r1, #num"
        start = (r.d[site], r.d[site + 2])
    # seeds: maps a hack's own travel menus lead to, which no door does (tools/import_frdecomp.py)
    seen = {start} | {c for c in getattr(r, "seeds", ()) if c in maps}
    todo = list(seen)
    while todo:
        m = maps[todo.pop()]
        to = [w["to"] for w in m["warps"]] + [c[2] for c in m["conns"]]
        for s in [o["script"] for o in m["objects"]] + [c["script"] for c in m["coords"]] \
                + [b["script"] for b in m["bgs"] if b["kind"] < 5] + map_scripts(r, m):
            to += script_facts(r, s)[4]
        if (127, 127) in to:  # a warp to MAP_DYNAMIC goes where the map's scripts set it (Emerald's moving truck)
            to += [t[1:] for t in to if len(t) == 3]
        if ferry and "ferry" in to:
            to += [tuple(r.d[r.at["ferry"] + 4 * i:r.at["ferry"] + 4 * i + 2]) for i in range(9)]
        for t in to:
            if t in maps and t not in seen and t not in block:
                seen.add(t)
                todo.append(t)
    return start, seen


def possessive(name):
    """'Loreleis Room' -> "Lorelei's Room", 'Mr Brineys House' -> "Mr. Briney's House": pret's map names drop the
    apostrophe. Plurals stay ('Low Tide Stairs Room'). As tools/import_mmoatlas.py writes PokeMMO's, so a map both
    show is named alike; 'Resort Gorgeous House' is the one more it must leave."""
    name = re.sub(r"\bMr ", "Mr. ", name)
    return re.sub(r"\b([A-Z][a-z]+)s (Room|House)\b", lambda g: g[0] if g[1] in ("Stair", "Event", "Gorgeou") else f"{g[1]}'s {g[2]}", name)


assert possessive("Loreleis Room") == "Lorelei's Room" and possessive("Mr Brineys House") == "Mr. Briney's House"
assert possessive("Low Tide Stairs Room") == "Low Tide Stairs Room" and possessive("Winstrate Familys House") == "Winstrate Family's House"
assert possessive("Players House 2F") == "Player's House 2F" and possessive("Resort Gorgeous House") == "Resort Gorgeous House"


def pret_labels(maps, names):
    """{(group, num): room label} from pret's map names, for maps the hack kept as FireRed has them (same slot, layout,
    size and map section, still named as pret's name starts): "PalletTown_PlayersHouse_2F" in Pallet Town is "Player's
    House 2F" (possessive()). None without the clone."""
    gfile = os.path.join(PRET, "data", "maps", "map_groups.json")
    if not os.path.isfile(gfile):
        print("no pret clone: rooms are labelled by floor only")
        return {}
    groups = json.load(open(gfile))
    layouts = json.load(open(os.path.join(PRET, "data", "layouts", "layouts.json")))["layouts"]
    lay_ids = [l.get("id") for l in layouts]
    secs = [s["id"] for s in json.load(open(os.path.join(PRET, "src", "data", "region_map", "region_map_sections.json")))["map_sections"]]
    out = {}
    for g, gname in enumerate(groups["group_order"]):
        for n, mname in enumerate(groups[gname]):
            if (g, n) not in maps:
                continue
            j = json.load(open(os.path.join(PRET, "data", "maps", mname, "map.json")))
            m = maps[(g, n)]
            lay = layouts[lay_ids.index(j["layout"])] if j["layout"] in lay_ids else None
            if not lay or lay_ids.index(j["layout"]) + 1 != m["layout_id"] or secs.index(j["region_map_section"]) != m["mapsec"] \
                    or (lay["width"], lay["height"]) != (m["w"], m["h"]):
                continue
            words = re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Z][a-z])", " ", mname.replace("_", " ")).split()
            place = key_of(names.get(m["mapsec"], "")).split("-")
            k = 0
            while k < len(words) and k < len(place) and key_of(words[k]) == place[k]:
                k += 1
            if k < len(place):  # pret's name is of another place: the hack gave the map section a new name
                continue
            out[(g, n)] = possessive(" ".join(words[k:]).replace("Pokemon", "Pokémon").replace("Poke Mart", "Poké Mart"))
    return out


def room_labels(maps, reach, place, labels, connected_first=False, floors=True):
    """{map: room label}: pret's (pret_labels()), else the floor (FireRed's headers have one; Emerald's don't:
    floors=False); maps that would still share a title are numbered (Inside 2, Part 2...)."""
    room, same = {}, {}
    for c in sorted(reach):
        m = maps[c]
        label = labels.get(c)
        if label is None and floors and m["type"] in (4, 8) and m["floor"]:
            label = f"{m['floor']}F" if m["floor"] > 0 else f"B{-m['floor']}F"
        room[c] = label or ""
        same.setdefault((place.get(m["mapsec"]), room[c]), []).append(c)
    for (_, label), cs in same.items():
        if connected_first:  # the connected map keeps the plain title (Pallet Town, not "Part 3")
            cs.sort(key=lambda c: not any(t in reach for _, _, t in maps[c]["conns"]))
        for i, c in enumerate(cs[1:] if len(cs) > 1 else [], 2):
            room[c] = f"{label or ('Inside' if maps[c]['type'] in (4, 8) else 'Part')} {i}"
        if len(cs) > 1 and not label and maps[cs[0]]["type"] in (4, 8):
            room[cs[0]] = "Inside"

    return room


def map_facts(r, maps, reach):
    """{map: [(kind, x, y, data)]}: everything the reachable maps' scripts and events hold (script_facts())."""
    facts = {}  # map -> [(kind, x, y, data)]
    # pokeemerald-expansion 1.15 on packs a hidden item as 11 bits of item, 13 of flag, 7 of quantity: its low half
    # then reads past every item id (Gen 3's keeps the item alone there)
    args = [b["arg"] for c in reach for b in maps[c]["bgs"] if b["kind"] == 7]
    packed = r.game == "e" and sum(a & 0xFFFF > 0x7FF for a in args) > len(args) / 2
    for c in sorted(reach):
        m, f = maps[c], []
        sources = [(o["x"], o["y"], o["script"], o) for o in m["objects"]] + [(e["x"], e["y"], e["script"], None) for e in m["coords"]] \
            + [(b["x"], b["y"], b["script"], "bg") for b in m["bgs"] if b["kind"] < 5] + [(None, None, s, None) for s in map_scripts(r, m)]
        done = set()
        balls = collections.Counter((o["x"], o["y"]) for o in m["objects"] if o["gfx"] == GFX_ITEM_BALL)
        for x, y, s, obj in sources:
            if s in done and obj in (None, "bg"):  # one script on a row of step triggers (Route 1's Spearow flock): once
                continue
            if obj == "bg" and len({i for i, _, _ in script_facts(r, s)[0]}) > 3:  # a sign or bin handing out one of
                # several: a draw (Unbound's bins: six berries or Leftovers)
                continue
            done.add(s)
            items, mons, marts, trainers, _ = script_facts(r, s)
            if len({i for i, _, _ in items}) > 8:  # a random draw, not a place (Ash Gray's Rock Smash rocks: 47 items)
                items = []
            if any(i >= 0x4000 and how == "g" for i, _, how in items) and not (isinstance(obj, dict) and obj["tree"]):
                # found through a variable: the script draws what it holds, so what else it finds is part of the draw
                # (Elite Redux's Rock Smash rocks: an item by chance, or an Old Amber)
                items = [i for i in items if i[2] != "g"]
            for item, qty, how in items:
                if item == VAR_RESULT and isinstance(obj, dict) and obj["tree"]:  # pokeemerald-expansion's item ball: one
                    item, qty = obj["tree"], max(obj["rx"], 1)  # shared script; the item and amount are the object's own
                elif how == "n" and isinstance(obj, dict) and r.game == "fr" and obj["gfx"] == GFX_ITEM_BALL and len(items) == 1 \
                        and (balls[(x, y)] == 1 or obj["flag"]):
                    how = "g"  # an item ball whose own script hands the item over (Odyssey's: additem, no finditem); several
                    # on one tile with no flag to hide them are a choice someone offers (Etria's Choice Band, Specs or Scarf)
                f.append(("item", x, y, (item, qty, how)))
            if len({sp for sp, _, note in mons if note == "One-time battle"}) >= 3:  # a random battle: Glazed's headbutt trees
                mons = [x for x in mons if x[2] != "One-time battle"]
            lv = {}
            for sp, level, note in mons:  # one script, one Pokémon at several levels: one level range
                lv.setdefault((sp, note), []).append(level)
            for (sp, note), ls in lv.items():
                f.append(("mon", x, y, (sp, min(ls), max(ls), note)))
            for lst in marts:
                f.append(("mart", x, y, lst))
            if trainers and x is not None:  # the first battle an object or a step starts (a hack whose leaders' scripts
                # reach their rematches first, Elite Redux's: the lowest trainer id, the first fight's)
                f.append(("trainer", x, y, min(trainers) if getattr(r, "lowest_trainer", False) else trainers[0]))
        for b in m["bgs"]:
            if b["kind"] == 7:  # BG_EVENT_HIDDEN_ITEM: item, flag, quantity in one word
                f.append(("item", b["x"], b["y"], hidden_item(r, b["arg"], packed)))
        facts[c] = f
    return facts


# ---------- hidden items' flags (the app's item finder) ----------

# FLAG_HIDDEN_ITEMS_START, and where SaveBlock1 keeps its flags (pret's pokefirered, pokeemerald, pokeruby: flags.h,
# global.h). A hidden item's event holds its flag less FLAG_HIDDEN_ITEMS_START: FireRed in one byte (bits 16-23, the
# quantity above it), Emerald and Ruby in the high half.
HIDDEN_START = {"fr": 0x3E8, "e": 0x1F4, "r": 0x258}
FLAGS_AT = {"fr": 0xEE0, "e": 0x1270, "r": 0x1220}


def hidden_item(r, arg, packed=False):
    """(item, quantity, "h", flag) of a hidden item's word. Only FireRed's and the packed one hold a quantity: Emerald's
    and Ruby's high half is all flag (Monomyth's "×127" was its flag's top byte)."""
    if packed:
        return arg & 0x7FF, max(arg >> 24 & 0x7F, 1), "h", HIDDEN_START["e"] + (arg >> 11 & 0x1FFF)
    return arg & 0xFFFF, max(arg >> 24 & 0x7F, 1) if r.game == "fr" else 1, "h", hidden_flag(r, arg)


def hidden_flag(r, arg):
    # (Emerald adds in 16 bits: a hack's hidden item on a flag below the hidden items' own holds it less the start, wrapped)
    return HIDDEN_START[r.game] + (arg >> 16 & 0xFF) if r.game == "fr" else HIDDEN_START[r.game] + (arg >> 16) & 0xFFFF


def flags_at(r):
    """Where SaveBlock1 keeps the flags. An Emerald built anew can move them: its GetFlagPointer keeps 0x3FFF (the last
    saved flag), gSaveBlock1Ptr and the flags' offset side by side (pret's Emerald: 0x3FFF, 0x03005D8C, 0x1270; Run and
    Bun: 0x1614). FireRed's GetFlagAddr reads them differently, so a FireRed hack keeps FireRed's."""
    if getattr(r, "game", None) not in FLAGS_AT:
        return None  # a Game Boy reader using this Atlas builder (tools/import_gbcatlas.py) says its own
    if r.game == "e":
        i = r.d.find(struct.pack("<I", 0x3FFF))
        while i != -1:
            if i % 4 == 0 and i + 12 <= len(r.d):
                p, off = struct.unpack_from("<II", r.d, i + 4)
                if 0x03000000 <= p < 0x03008000 and 0x800 <= off <= 0x3800:
                    return off
            i = r.d.find(struct.pack("<I", 0x3FFF), i + 1)
    return FLAGS_AT[r.game]


# ---------- the guide ----------

def build(r, atlas=True, sprites=True, sevii="Sevii Islands", names=None, connected_first=False, ferry=False, kanto="Kanto", evos=None,
          regions=None, tutors=True, props=False):
    """Every constant import_guide reads, as a dict. Without atlas / sprites, the quick read the vanilla check uses.
    sevii: what the hack calls the region of the map sections after Kanto's; names: {dex number: name} for a hack's
    own forms that share a species' name, named by hand."""
    names, evos = names or {}, evos or {}
    for k, v in r.at.items():
        print(f"  {k:20s} {v + 0x08000000:#09x}" if isinstance(v, int) else f"  {k:20s} {len(v)} entries")  # ({class: name}: import_emdecomp)
    place = place_names(r)

    # ---------- moves ----------
    mv, MV = r.at["moves"], {}
    # ability names of 13 bytes, or 17 (CFRU: Unbound): the size whose table holds names past the first few
    absize = max((13, 17), key=lambda z: count_names(r, r.at["ability_names"], z))
    NUM_MOVES, NUM_ABILITIES = r.nmoves or count_names(r, r.at["move_names"], 13), getattr(r, "nabilities", 0) or count_names(r, r.at["ability_names"], absize)
    print(f"  {NUM_MOVES - 1} moves, {NUM_ABILITIES - 1} abilities")
    cats = {r.d[mv + 12 * i + 10] for i in range(1, NUM_MOVES)}
    split = cats <= {0, 1, 2} and len(cats) > 1  # a physical/special split patch: the spare byte holds each move's kind
    type_of = lambda i: "fairy" if i == r.fairy else TYPES[i] if i < len(TYPES) else r.name(r.at["type_names"] + 7 * i, 7).lower()  # Rocket Edition's 23 Fairy
    for i in range(1, NUM_MOVES):
        o = mv + 12 * i
        if r.name(r.at["move_names"] + 13 * i, 13) == "-":  # a slot a hack keeps free (Rocket Edition's 355, 500-511)
            continue
        t = type_of(r.d[o + 2])
        power, chance = r.d[o + 1], r.d[o + 5]
        kind = "pso"[r.d[o + 10]] if split else "o" if power == 0 else "s" if t in SPECIAL_TYPES else "p"
        MV[f"m{i}"] = {"n": r.name(r.at["move_names"] + 13 * i, 13), "t": t, "k": kind,
                       "p": "—" if power <= 1 else str(power), "a": "—" if r.d[o + 3] == 0 else str(r.d[o + 3]),
                       "pp": r.d[o + 4], "d": r.text(r.ptr(r.at["move_descs"] + 4 * (i - 1))),
                       "x": f"{chance}% chance of the extra effect." if chance and chance < 100 else ""}
    # FireRed's 50 TMs and 8 HMs (8 bytes of flags a species), or an engine's more (Unbound: 120 TMs, 16 bytes):
    # the TMs end where HM01, Cut, is
    ntm = next((i for i in range(50, 256) if r.u16(r.at["tm_moves"] + 2 * i) == 15), 50)
    ntmhm, tmsize = ntm + 8, 8 if ntm + 8 <= 64 else 16
    tm_moves = [r.u16(r.at["tm_moves"] + 2 * i) for i in range(ntmhm)]
    # move tutors: FireRed's 15 (2 bytes of flags a species), Emerald's 30 (4 bytes), none in Ruby
    ntutor, tsize = (r.TUTORS or {"fr": (NUM_TUTOR, 2), "e": (30, 4), "r": (0, 0)}[r.game]) if tutors else (0, 0)
    tutor_moves = [r.u16(r.at["tutor_moves"] + 2 * i) for i in range(ntutor)]

    # ---------- items ----------
    it0 = r.at["items"]
    isize, ilen, iprice, idesc, ipocket = r.ITEM
    # FireRed's 375 items, or a hack's more: to the last name before 16 empty slots in a row (Unbound's have gaps)
    nitems, gap = 375, 0
    while gap < 16 and nitems < 4096:
        gap = 0 if count_names(r, it0 + isize * nitems, ilen) else gap + 1
        nitems += 1
    # an expanded table has real names right after the game's own items (FireRed's 375, Emerald's 377, Ruby's 349);
    # an unexpanded one has other data there that reads as names ("Ë)?ÌËË?", "Razz"): it stops at the game's count
    base = {"fr": 375, "e": 377, "r": 349}[r.game]
    if sum(bool(re.fullmatch(r"[A-Z0-9][A-Za-z0-9 .'’\-é♂♀&:/]*", r.name(it0 + isize * i, ilen))) for i in range(base, base + 16)) < 8:
        nitems, gap = base, 0
    if getattr(r, "item_count", None):  # a reader that counted them by their ids (tools/import_emdecomp.py: Extended Cut's 4 more)
        nitems, gap = r.item_count, 0
    item_name = {i: r.name(it0 + isize * i, ilen) for i in range(1, nitems - gap)}
    ITEMS, ITIMG, ikey, icon_of = [], [], {}, {}
    for i, n in item_name.items():
        o = it0 + isize * i
        if n in ("????????", "", "-Dont Use-", "New Item") or re.fullmatch(r"Free Space ?\d*", n):  # (Ashes Journey's fillers, Hyper Emerald's empty slots) (not by its id field: an expanded table has its own ids, Unbound's TMs, Odyssey's Shards)
            continue
        tm = re.fullmatch(r"(TM|HM)(\d+)", n)
        mv_key = None
        if tm:
            mv_key = f"m{tm_moves[int(tm.group(2)) - 1 + (ntm if tm.group(1) == 'HM' else 0)]}"
            n = f"{n} {MV[mv_key]['n']}"
        it = {"k": key_of(n.split()[0] if tm else n), "n": n, "c": max(r.d[o + ipocket] - 1, 0), "d": r.text(r.ptr(o + idesc)) if r.ptr(o + idesc) else "", "loc": []}
        if any(x["k"] == it["k"] for x in ITEMS):
            it["k"] += f"-{i}"
        if r.u16(o + iprice):
            it["pr"] = r.u16(o + iprice)
        if mv_key:
            it["mv"] = mv_key
        if sprites and "item_icons" in r.at:  # (Ruby's bag has no item pictures)
            ic, pal = r.ptr(r.at["item_icons"] + 8 * i), r.ptr(r.at["item_icons"] + 8 * i + 4)
            if ic is not None and pal is not None and r.d[ic] == 0x10:
                if (ic, pal) not in icon_of:
                    icon_of[(ic, pal)] = len(ITIMG)
                    ITIMG.append(base64.b64encode(png(24, 24, tiled(r.lz77(ic), 3, 3), r.colors(pal, compressed=r.d[pal] == 0x10))).decode())
                it["im"] = icon_of[(ic, pal)]
        ITEMS.append(it)
        ikey[i] = it

    # ---------- Pokédex ----------
    si, dexnum = r.at["species_info"], r.at["dex_num"]
    SZ = getattr(r, "SPECIES_SIZE", 28)  # a species' record (Perfect Emerald's 40: Gen 3's 28, then 12 of its own)
    ab_name = [r.name(r.at["ability_names"] + absize * i, absize) for i in range(NUM_ABILITIES)]
    ab_desc = [r.text(r.ptr(r.at["ability_descs"] + 4 * i)) for i in range(NUM_ABILITIES)]
    egg_moves, p = {}, r.at["egg_moves"]
    while r.u16(p) not in (0xFFFF, 0):  # (CFRU ends the table with 0: Ashes Journey's; no egg move is move 0)
        v = r.u16(p)
        if v > 20000:
            cur = egg_moves.setdefault(v - 20000, [])
        else:
            cur.append(f"m{v}")
        p += 2
    DX, EDGES, SPR, IM, PL, key, name_of = [], [], {}, [], [], {}, {}
    species = []
    # a hack that adds species: as many as have names (from No. 1: Hyper Emerald leaves No. 0 blank), up to the first
    # slot whose base data isn't (Gaia names 1110, its base data runs out at 914: the names of form sprites it has no
    # stats for)
    nspecies, gap = 1, 0  # past a few names stored another way (Hyper Emerald's 990-993): the last name before 16 slots of none
    while gap < 16 and nspecies < 4096:
        gap = 0 if count_names(r, r.at["species_names"] + 11 * nspecies, 11) else gap + 1
        nspecies += 1
    nspecies, sane = max(NUM_SPECIES, nspecies - gap), lambda b: (
        b[19] < 6 and b[6] < 24 and b[7] < 24 and b[20] < 16 and b[21] < 16 and max(struct.unpack_from("<HH", b, 12)) < 1000)
    nspecies = next((sp for sp in range(NUM_SPECIES, nspecies) if not sane(r.d[si + SZ * sp:si + SZ * sp + 28])), nspecies)
    for sp in range(1, nspecies):
        no, n = r.u16(dexnum + 2 * (sp - 1)), r.name(r.at["species_names"] + 11 * sp, 11)
        # dex number 0: a hack's own species outside the Pokédex (Rocket Edition's MissingNo.); FireRed's slots after
        # its species ("Bad Egg", the Unown letters), which an expanded table names; a form with no stats of its own
        # (Meowstic-F); a name stored another way ("ÈÎwËÌs"), a slot with no picture data (Hyper Emerald's 990-993, its last Bulbasaur)
        if sp not in r.skip and not re.fullmatch(r"\?*", n) and n != "Bad Egg" and not re.fullmatch(r"Unown ?[A-Z!?]", n) and not re.match(r"[À-ÿŒœ]", n) \
                and (sp < NUM_SPECIES or any(r.d[si + SZ * sp:si + SZ * sp + 6])) \
                and r.d[r.ptr(r.at["palettes"] + 8 * sp) or 0] == 0x10:
            species.append((sp, no, n))
    count = {}
    for _, _, n in species:
        count[n] = count.get(n, 0) + 1
    # 5 evolutions a species (40 bytes), or 16 in an expanded engine (Gaia, Unbound): the size that has Bulbasaur
    # evolving into Ivysaur at Lv. 16
    evo = r.at["evolutions"]
    stride = next((s for s in (40, 128, 120, 64) if (r.u16(evo + s), r.u16(evo + s + 2), r.u16(evo + s + 4)) == (4, 16, 2)), 40)  # 64: Crystal Advance's 8
    # 120: Ashes Journey's 16 a species, each moved back to a 40-byte row (40 * (128 * sp // 40)), where its CFRU code
    # reads 128 * sp: all of FireRed's 184 evolutions fit the rows, 84 fit the code's reading (logged for review)
    evo_slots = (lambda sp: range(evo + 40 * (128 * sp // 40), evo + 40 * (128 * (sp + 1) // 40), 8)) if stride == 120 else \
        (lambda sp: range(evo + stride * sp, evo + stride * sp + stride, 8))
    megas = {r.u16(o + 4): ("Mega" if r.u16(o) == 254 else "Gigantamax", item_name.get(r.u16(o + 2), "") if r.u16(o) == 254 else "")
             for sp, _, _ in species for o in evo_slots(sp)
             if r.u16(o) in (253, 254) and r.u16(o) in evos and r.u16(o + 4) > sp and 255 not in evos}  # EVO_MEGA,
    # EVO_GIGANTAMAX: the form's slot (after its species; the form's own entry back to it is the battle's revert), its Mega Stone
    if stride == 120:  # Ashes Journey's species have no entry forward, only the form's revert: X, Y by slot order
        back = [(sp, r.u16(o), r.u16(o + 4)) for sp, _, _ in species for o in evo_slots(sp)
                if r.u16(o) in (253, 254) and r.u16(o) in evos and r.u16(o + 4) < sp]
        for sp, how, base in back:
            twin = [s for s, h, b in back if h == how == 254 and b == base]
            megas[sp] = ("Mega" if how == 254 else "Gigantamax", " " + "XY"[twin.index(sp)] if len(twin) == 2 else "")
    if 255 in evos:  # Hyper Emerald's forms (EVOS_HYPER); a form outside the Pokédex with only a way back: Gigantamax
        entries = [(sp, r.u16(o), r.u16(o + 2), r.u16(o + 4)) for sp, _, _ in species for o in evo_slots(sp)]
        for sp, how, prm, to in entries:
            if how in (251, 253):
                megas[to] = ("Gigantamax", "") if item_name.get(prm) == "Wishing Piece" else ("Mega" if how == 251 else "Primal", item_name.get(prm, ""))
            elif how == 252:
                megas[to] = ("Mega", "")
        back = {sp for sp, how, _, _ in entries if how == 255 and sp not in megas}
        for sp in back:
            if r.u16(dexnum + 2 * (sp - 1)) == 0:
                megas[sp] = ("Gigantamax", "")
        for sp in back:  # one keeping its species' number between two of them (Venusaur's, 254); not a battle form (Meloetta's)
            if megas.get(sp - 1, ("",))[0] == megas.get(sp + 1, ("",))[0] == "Gigantamax":
                megas.setdefault(sp, ("Gigantamax", ""))
    # level-up moves: CFRU's 3-byte entries where Bulbasaur's first move reads as level 0 in FireRed's packed u16
    lv3 = (r.u16(r.ptr(r.at["learnsets"] + 4) or 0) >> 9) == 0
    first, used = {}, set()
    # the header's dex count (FireRed's 386), or as many entries as have a category name: an expanded Pokédex that
    # kept the header (Gaia's 721, Unbound's 800 and more)
    dexsize = 0x20 if r.game == "e" else 0x24  # Emerald's entries drop Ruby's and FireRed's second description
    # struct PokedexEntry: category name length, where height, weight and description are (a hack's own: DEX)
    catlen, dh, dw, dtx = r.DEX or (12, 12, 14, 16)
    ndex = max(r.u32(0x170) if r.game == "fr" else 386, count_names(r, r.at["dex_entries"], catlen, dexsize) - 1)
    for sp, no, n in species:
        b = r.d[si + SZ * sp:si + SZ * sp + 28]
        d = r.at["dex_entries"] + dexsize * no if 0 < no <= ndex else None  # past the Pokédex's entries, no entry
        types, orig = "/".join(type_of(x).title() for x in dict.fromkeys(b[6:8])), n
        if no in names:
            n = names[no]
        elif sp in megas:  # "Mega Charizard X", by its stone; "Gigantamax Charizard"
            n = f"{megas[sp][0]} {n}" + (" " + megas[sp][1][-1] if re.search(r"[a-z ][XY]$", megas[sp][1]) else "")  # Charizardite X, CharizarditeX
        elif (no, n) in first:  # a form under its species' name and number (Rotom's, Pumpkaboo's sizes): by its types
            n = f"{n} ({types})" if f"{n} ({types})" not in used and types != first[(no, n)] else \
                next(f"{n} (Form {j})" for j in range(2, 99) if f"{n} (Form {j})" not in used)
        elif count[n] > 1 and d is None and any(x == n and y != no for _, y, x in species):
            # a hack's own species under another's name (Ash Gray's No. 388 Onix); one outside the Pokédex with other
            # types is a form: by its types (Radical Red's Paldean Tauros, No. 0)
            n = f"{n} ({types})" if no == 0 and f"{n} ({types})" not in used and all(t != types for (_, x), t in first.items() if x == n) \
                else f"{n} (No. {no})"
        if n in used:  # two forms of one name (Gigantamax Urshifu's two styles)
            n = next(f"{n} (Form {j})" for j in range(2, 99) if f"{n} (Form {j})" not in used)
        first.setdefault((no, orig), types)
        used.add(n)
        k = key_of(n)
        key[sp], name_of[sp] = k, n
        ev = struct.unpack_from("<H", b, 10)[0]
        ev = [(ev >> s) & 3 for s in (0, 2, 4, 8, 10, 6)]  # hp atk def spe spa spd -> hp atk def spa spd spe
        g = b[16]
        abilities = []
        for j, a in enumerate(b[22:24]):
            if a and a < NUM_ABILITIES and ab_name[a] not in [x[0] for x in abilities]:
                abilities.append([ab_name[a], ab_desc[a], 0])
        e = {"k": k, "n": n, "no": no, "rn": 0, "mg": 0, "tg": "", "s": [b[0], b[1], b[2], b[4], b[5], b[3]], "ev": ev,
             "t": list(dict.fromkeys(type_of(x) for x in b[6:8])), "ab": abilities,
             "g": {"none": True} if g == 255 else {"f": {0: 0, 31: 12.5, 63: 25, 127: 50, 191: 75, 254: 100}.get(g, round(g * 100 / 255, 1))},
             "eg": list(dict.fromkeys(EGG_GROUPS[x] for x in b[20:22] if 0 < x < len(EGG_GROUPS))), "cy": b[17], "fr": b[18],
             "ex": b[9], "ca": b[8], "gr": GROWTH[b[19]] if b[19] < len(GROWTH) else "", "co": COLORS[b[25] & 0x7F] if (b[25] & 0x7F) < 10 and r.body_colors else "",
             }
        if d is not None:
            e.update({"cat": r.name(d, catlen), "h": r.u16(d + dh), "w": r.u16(d + dw), "tx": r.text(r.ptr(d + dtx)) if r.ptr(d + dtx) else ""})
        lv, p = [], r.ptr(r.at["learnsets"] + 4 * sp)
        while p is not None and lv3 and r.d[p + 2] != 0xFF and len(lv) < 64:  # CFRU's: u16 move, u8 level; level 0xFF ends
            lv.append([r.d[p + 2], f"m{r.u16(p)}"])
            p += 3
        # FireRed's: move | level << 9; move 0 is padding before the end (Gaia's "Lv. 101", up to three)
        while p is not None and not lv3 and r.u16(p) != 0xFFFF and r.u16(p) & 0x1FF and len(lv) < 64:
            lv.append([r.u16(p) >> 9, f"m{r.u16(p) & 0x1FF}"])
            p += 2
        e["lv"] = lv
        bits = int.from_bytes(r.d[r.at["tm_compat"] + tmsize * sp:r.at["tm_compat"] + tmsize * sp + tmsize], "little")
        e["tm"] = [[f"TM{j + 1:02d}" if j < ntm else f"HM{j - ntm + 1:02d}", f"m{tm_moves[j]}"] for j in range(ntmhm) if bits >> j & 1]
        tbits = r.tutor_bits(sp) if hasattr(r, "tutor_bits") else \
            int.from_bytes(r.d[r.at["tutor_compat"] + tsize * sp:r.at["tutor_compat"] + tsize * sp + tsize], "little") if tsize else 0
        e["tu"] = [f"m{tutor_moves[j]}" for j in range(ntutor) if tbits >> j & 1]
        e["eggm"] = egg_moves.get(sp, [])
        common, rare = struct.unpack_from("<HH", b, 12)
        if common and common == rare:
            e["hi"] = [[item_name[common], 100, ""]]
        elif common or rare:
            e["hi"] = [[item_name[x], pct, ""] for x, pct in ((common, 50), (rare, 5)) if x]  # pokemon.c SetWildMonHeldItem: rolls 45-94 and 95-99 of 100
        DX.append(e)
        if sprites:
            pal = r.colors(r.ptr(r.at["palettes"] + 8 * sp), compressed=True)
            shiny = r.colors(r.ptr(r.at["shiny_palettes"] + 8 * sp), compressed=True)
            SPR[k] = [len(IM), len(IM) + 1, len(PL)]
            for t in ("front_pics", "back_pics"):
                pic = r.ptr(r.at[t] + 8 * sp)
                if r.d[pic] != 0x10:  # no picture of its own (Ultra Violet's White Hand has no back): an empty one
                    print(f"  {n}: {t[:-5]} picture at {pic + 0x08000000:#x} isn't LZ77, left empty")
                    IM.append(base64.b64encode(png(64, 64, [0] * 4096, pal)).decode())
                    continue
                IM.append(base64.b64encode(png(64, 64, tiled(r.lz77(pic), 8, 8), pal)).decode())
            PL.append(b"".join(pal).hex() + "|" + b"".join(shiny).hex())
    DX.sort(key=lambda e: (e["no"] == 0, e["no"]))

    evo_words = {1: "Level up with high friendship", 2: "Level up with high friendship (day)", 3: "Level up with high friendship (night)",
                 5: "Trade", 15: "Level up with high Beauty"}
    def mapsec_of(prm):  # a map as group + number << 8: its place's name
        h = r.ptr(r.at["map_groups"] + 4 * (prm & 0xFF))
        h = r.ptr(h + 4 * (prm >> 8)) if h is not None else None
        return place.get(r.d[h + 0x14], "?") if h is not None else "?"
    for sp in key:
        for o in evo_slots(sp):
            how, prm, to = r.u16(o), r.u16(o + 2), r.u16(o + 4)
            if not how or to not in key:
                continue
            if how > 0xFF and evos.get("low_byte"):  # Hyper Emerald's baby Pokémon: the method in the low byte
                how &= 0xFF
            if how in evos and evos[how] is None:  # a form's way back: an edge only to a Gigantamax form it has no other
                if megas.get(sp, ("",))[0] == "Gigantamax" and not any(e["b"] == key[sp] for e in EDGES):
                    EDGES.append({"a": key[to], "b": key[sp], "t": "Gigantamax", "mg": 0})
                continue
            if how in (253, 254) and how in evos and 255 not in evos and to < sp and sp in megas:  # CFRU's form back to its
                # species (the battle's revert): no edge, or the form's only one turned forward (Ashes Journey's)
                if not any(e["b"] == key[sp] for e in EDGES):
                    EDGES.append({"a": key[to], "b": key[sp], "t": "Mega Evolution" if how == 254 else "Gigantamax", "mg": 0})
                continue
            if how in evos:
                u = r.u16(o + 6)
                if 255 in evos and megas.get(to, ("",))[0] == "Gigantamax" and how in (251, 252, 253):  # (Hyper Emerald's Wishing Piece)
                    EDGES.append({"a": key[sp], "b": key[to], "t": f"Gigantamax, holding {item_name.get(prm, prm)}", "mg": 0})
                    continue
                text = evos[how].format(p=prm, u=u, item=item_name.get(prm, prm), uitem=item_name.get(u, u), sec=place.get(prm, prm),
                                        move=MV.get(f"m{prm}", {}).get("n", prm), species=name_of.get(prm, prm),
                                        type=type_of(prm).title(), utype=type_of(u).title(), hours=f"{u >> 8}:00 and {u & 0xFF}:00",
                                        map=mapsec_of(prm) if "{map}" in evos[how] else "",
                                        bankmap=mapsec_of(prm | u << 8) if "{bankmap}" in evos[how] else "")
                EDGES.append({"a": key[sp], "b": key[to], "t": text, "mg": 0})
                continue
            text = evo_words.get(how) or {
                4: f"Lv. {prm}", 6: f"Trade holding {item_name.get(prm, prm)}", 7: f"Use {item_name.get(prm, prm)}",
                8: f"Lv. {prm} with Attack higher than Defense", 9: f"Lv. {prm} with Attack equal to Defense",
                10: f"Lv. {prm} with Attack lower than Defense", 11: f"Lv. {prm} (by its personality)", 12: f"Lv. {prm} (by its personality)",
                13: f"Lv. {prm}", 14: f"Lv. {prm}, with a free party slot and a Poké Ball"}.get(how, f"Evolution method {how} ({prm})")
            EDGES.append({"a": key[sp], "b": key[to], "t": text, "mg": 0})

    # ---------- maps, wild tables, items' places, trainers and the Atlas ----------
    W = world(r, place, name_of, ikey, atlas=atlas, connected_first=connected_first, ferry=ferry, kanto=kanto, sevii=sevii,
              regions=regions)
    DATA, maps, reach, start, rows = W["DATA"], W["maps"], W["reach"], W["start"], W["rows"]
    if props:  # species slots a hack uses for cutscene pictures (Ghost Grey's "Car", "BlueHoF"): every base stat 0 or 1,
        # or a leftover name ("h Poké", ".exeggcute"); out of the Pokédex unless met in a wild table or a script
        met = {e[0] for a in DATA for x in a["rows"] for t in tables_of(x) for e in t}
        gone = {e["k"] for e in DX if (max(e["s"]) <= 1 or not re.match(r"[A-Z0-9]", e["n"])) and e["n"] not in met}
        DX[:] = [e for e in DX if e["k"] not in gone]
        EDGES[:] = [e for e in EDGES if e["a"] not in gone and e["b"] not in gone]
        for k in gone:
            SPR.pop(k, None)
    c = {"DX": DX, "DATA": DATA, "MV": MV, "EDGES": EDGES, "SPR": SPR, "IM": IM, "PL": PL, "ITEMS": ITEMS, "ITIMG": ITIMG,
         "NAMEKEY": {e["n"]: e["k"] for e in DX}, "DEX": {e["n"]: {"t": e["t"], "e": []} for e in DX},
         "ITCATS": ITCATS, "KINDL": KINDL, "METHODS": METHODS, "DAYPARTS": [], "REGION": "",
         "maps": maps, "reach": reach, "start": start, "split": split, "rows": rows}
    if atlas:
        c["ATLASDATA"], c["ATLASIMGS"] = W["ATLASDATA"], W["ATLASIMGS"]
    return c


@functools.lru_cache(maxsize=None)
def prim_split(r, prim):
    """(metatiles, tiles, palettes) of a map's primary tileset. A hack built on Emerald may mix Emerald's primaries
    with FireRed's for its Kanto maps (Brisk Emerald, Heart and Soul), so in one that kept Emerald's sizes each primary
    has its own: more than 512 tiles is FireRed's 640 / 640 / 7, else Emerald's 512 / 512 / 6 (one split for the whole
    game drew the other kind in stripes and magenta). A hack that grew the metatiles (R.O.W.E.'s 2048) keeps its own."""
    if r.NMETA > 640 or prim is None or r.ptr(prim + 4) is None or not r.d[prim]:
        return r.NMETA, r.NTILE, r.NPAL
    if r.game == "fr":
        # a FireRed hack whose primaries are Emerald's size, 512 tiles of picture and 512 metatiles before their
        # attributes (GS Chronicles): its secondary's start there, with FireRed's 7 palettes. Read as 640, the
        # secondary's first 128 tiles and metatiles came out blank: dark patches over its towns.
        small = len(r.tile_data(prim)) <= 32 * 512 and None not in (r.ptr(prim + 12), r.ptr(prim + 20)) \
            and r.ptr(prim + 20) - r.ptr(prim + 12) == 512 * r.MTSIZE
        return (512, 512, r.NPAL) if small else (r.NMETA, r.NTILE, r.NPAL)
    return (640, 640, 7) if len(r.tile_data(prim)) > 32 * 512 else (512, 512, 6)


def world(r, place, name_of, ikey, atlas=True, connected_first=False, ferry=False, kanto="Kanto", sevii="Sevii Islands", regions=None):
    """build()'s second half, apart so a reader with its own Pokédex (tools/import_emdecomp.py) can use it: the maps a new
    game reaches, their wild tables (DATA, rows), the items' places (into ikey's items) and the Atlas, from r.at's
    tables; place: {map section: name}, name_of: {species: name}, ikey: {item id: ITEMS entry}."""
    # ---------- maps: what a new game reaches ----------
    global PRET
    PRET = os.path.join(ROOT, "data-src", {"fr": "pokefirered", "e": "pokeemerald", "r": "pokeruby"}[r.game])
    maps = read_maps(r)
    if len(maps) < 20:  # the code site no longer holds the map table: found by its shape instead
        import import_romatlas
        r.at["map_groups"] = import_romatlas.find_map_groups(r)
        maps = read_maps(r)
    if r.game != "fr":  # Emerald's and Ruby's metatile counts and layers (a hack may grow them)
        import import_romatlas
        r.NMETA, r.NTILE, r.NPAL, r.MTSIZE, r.IDMASK = import_romatlas.tileset_format(r, maps)
    else:  # FireRed's metatiles have 2 layers, but a hack may give them 3 (Anime Version, Recharged Yellow): a
        # primary's 640 metatiles are followed by their attributes, so the gap says which (all of them, scrambled)
        gaps = collections.Counter(r.ptr(p + 20) - r.ptr(p + 12) for p in {m["ts"][0] for m in maps.values()}
                                   if p is not None and r.ptr(p + 12) is not None and r.ptr(p + 20) is not None)
        if gaps and gaps.most_common(1)[0][0] == 640 * 24:
            r.MTSIZE = 24
    start, reach = reachable(r, maps, ferry)
    left = leftovers(r, maps, reach, place)[0] | getattr(r, "leftover", set()) & reach  # (and HACKS' own: Rocket Edition's)
    if left:  # without them, and without what only they lead to
        was, reach = reach, reachable(r, maps, ferry, left)[1]
        print(f"  left out with them: {len(was - reach - left)} maps only they lead to")
    labels = pret_labels(maps, place)
    print(f"  {len(maps)} maps, {len(reach)} reachable from {start}")
    if r.game == "fr":
        # kanto: a new region on Kanto's sections (Gaia's Orbtus); regions: others, as for Emerald (Anime Version's)
        region = lambda m: next((n for n, rs in regions or [] if any(a <= m["mapsec"] < b for a, b in rs)),
                                kanto if m["mapsec"] < SEVII_MAPSEC else sevii)
    else:  # Emerald, Ruby: kanto names the hack's region; regions: [(name, [(first, after last map section)...])] for others
        region = lambda m: next((n for n, rs in regions or [] if any(a <= m["mapsec"] < b for a, b in rs)), kanto)

    room = room_labels(maps, reach, place, labels, connected_first, floors=r.game == "fr")

    def title_parts(c):
        return place.get(maps[c]["mapsec"], "?"), room.get(c, "")
    # a table naming one of Unown's letter slots (Hyper Emerald's Solaceon Ruins): Unown
    unown = next((n for n in name_of.values() if n == "Unown"), None)
    mon_name = lambda sp: name_of.get(sp) or (unown if unown and re.fullmatch(r"Unown ?[A-Z!?]", r.name(r.at["species_names"] + 11 * sp, 11))
                                              else f"#{sp}")

    # tile kinds, for which wild tables a map can start
    def tile_kinds(c):
        m, ts = maps[c], maps[c]["ts"]
        found = set()
        nmeta = prim_split(r, ts[0])[0]
        for i in set(r.u16(m["grid"] + 2 * j) & r.IDMASK for j in range(m["w"] * m["h"])):
            base, k = (ts[0], i) if i < nmeta else (ts[1], i - nmeta)
            if base is None:
                continue
            if r.game == "fr" and r.ptr(base + 20) is not None:  # FireRed: each metatile's encounter type (1 land, 2 water)
                found.add(r.u32(r.ptr(base + 20) + 4 * k) >> 24 & 7)
            elif r.game != "fr" and r.ptr(base + 16) is not None:  # Emerald, Ruby: its behavior's flags (encounters, surfable)
                f = r.d[r.at["tile_flags"] + (r.u16(r.ptr(base + 16) + 2 * k) & 0xFF)]
                if f & 1:
                    found.add(2 if f & 2 else 1)
        return found

    def slots(info, rates):
        p = r.ptr(r.ptr(info) + 4)
        return table([(mon_name(r.u16(p + 4 * s + 2)), rate, r.d[p + 4 * s], r.d[p + 4 * s + 1]) for s, rate in enumerate(rates)])

    def header_rows(o, c, kinds):
        """The encounter rows a wild header gives map c, by the tiles it has."""
        out = []
        land, water, rock, fish = (r.ptr(o + 4 + 4 * j) for j in range(4))
        # a table whose Pokémon list isn't in the ROM: junk on a map the hack doesn't use (Gaia's 3.18)
        land, water, rock, fish = (x if x is not None and r.ptr(x + 4) is not None else None for x in (land, water, rock, fish))
        # a table with empty slots (species 0): one the hack left unfinished (Gaia's Katosurf Town water)
        land, water, rock, fish = (x if x is None or all(r.u16(r.ptr(x + 4) + 4 * s + 2) for s in range(n)) else None
                                   for x, n in ((land, 12), (water, 5), (rock, 5), (fish, 10)))
        if land is not None and 1 in kinds:
            out.append({"sub": "", "m": "Walk", "hm": "None", "d": slots(o + 4, LAND_RATES), "n": "same"})
        if water is not None and 2 in kinds:
            out.append({"sub": "", "m": "Surf", "hm": "Surf", "d": slots(o + 8, WATER_RATES), "n": "same"})
        if rock is not None and any(ob["gfx"] == 96 for ob in maps[c]["objects"]):  # OBJ_EVENT_GFX_ROCK_SMASH_ROCK
            out.append({"sub": "", "m": "Rock Smash", "hm": "Rock Smash", "d": slots(o + 12, WATER_RATES), "n": "same"})
        if fish is not None and 2 in kinds:
            p = r.ptr(r.ptr(o + 16) + 4)
            rods = [[rod, table([(mon_name(r.u16(p + 4 * (first + s) + 2)), rate, r.d[p + 4 * (first + s)], r.d[p + 4 * (first + s) + 1])
                                 for s, rate in enumerate(rates)])] for rod, rates, first in FISH_RATES]
            out.append({"sub": "", "m": "Fish", "hm": "Old / Good / Super Rod", "d": {"fish": rods}, "n": "same"})
        return out

    rows = {}
    w0 = r.at["wild"]
    night = getattr(r, "night_wild", None)  # {map: its night header} in a hack with night tables (tools/import_frdecomp.py)
    for h in range(0, 0x1000):
        o = w0 + getattr(r, "WILDSIZE", 20) * h  # (Elite Redux's are 28 bytes: two more pointers, not read)
        if r.d[o] == 0xFF:
            break
        if o in getattr(r, "skip_wild", ()):  # a header the hack keeps but doesn't use (Perfect Emerald's Emerald tables)
            continue
        c = (r.d[o], r.d[o + 1])
        if c not in reach:
            continue
        kinds = tile_kinds(c)
        got = header_rows(o, c, kinds)
        if night and night.get(c, o) != o:
            alt = {x["m"]: x["d"] for x in header_rows(night[c], c, kinds)}
            for x in got:
                if alt.get(x["m"], x["d"]) != x["d"]:
                    x["n"] = alt[x["m"]]
        if got:
            rows.setdefault(c, []).extend(got)

    facts = map_facts(r, maps, reach)
    for c, f in facts.items():
        for kind, x, y, (sp, lo, hi, note) in (x for x in f if x[0] == "mon"):
            if sp in name_of:
                st = next((x for x in rows.setdefault(c, []) if x["m"] == "Static"), None)
                if st is None:
                    st = {"sub": "", "m": "Static", "hm": "None", "d": [], "n": "same"}
                    rows[c].append(st)
                if [name_of[sp], levels(lo, hi), note] not in st["d"]:
                    st["d"].append([name_of[sp], levels(lo, hi), note])

    # areas: one per map section, in the game's order; a map other than the section's own is its "sub"
    def sub_of(c):
        return title_parts(c)[1]
    areas = {}
    for c in sorted(rows, key=lambda c: (maps[c]["mapsec"], c)):
        nm = place[maps[c]["mapsec"]]
        types = {m["type"] for m in maps.values() if m["mapsec"] == maps[c]["mapsec"]}
        kind = "city" if types & {1, 2} else "land" if 3 in types else "cave" if 4 in types else "city"
        area = areas.setdefault(nm, {"name": nm, "kind": kind, "rows": []})
        for row in rows[c]:
            row["sub"] = sub_of(c)
            area["rows"].append(row)
    DATA = [a for a in areas.values() if a["rows"]]
    for a in DATA:
        if all(x["m"] in ("Surf", "Fish") for x in a["rows"]):
            a["kind"] = "water"
    area_index = {a["name"]: i for i, a in enumerate(DATA)}

    unknown = set()
    for c in sorted(facts):
        nm = place[maps[c]["mapsec"]]
        for kind, x, y, data in facts[c]:
            if kind == "item":
                item, qty, how = data[:3]
                spot = [nm, area_index.get(nm, -1), how, f"×{qty}" if qty > 1 else ""]
                if item not in ikey:
                    if 0 < item < 0x4000:  # 0x4000 and up: setorcopyvar copied a variable, not an item
                        unknown.add(item)
                elif spot not in ikey[item]["loc"] or how != "s":
                    ikey[item]["loc"].append(spot)
            elif kind == "mart":
                for item in data:
                    spot = [nm, area_index.get(nm, -1), "s", ""]
                    if item in ikey and spot not in ikey[item]["loc"]:
                        ikey[item]["loc"].append(spot)
    if unknown:
        print("  items handed out that the item table lacks:", sorted(unknown))

    out = {"DATA": DATA, "maps": maps, "reach": reach, "start": start, "rows": rows}
    if atlas:
        out["ATLASDATA"], out["ATLASIMGS"] = build_atlas(r, maps, reach, rows, facts, title_parts, region, name_of, ikey, place)
    return out


# ---------- the Atlas ----------

def build_atlas(r, maps, reach, rows, facts, title_parts, region, name_of, ikey, place):
    """(ATLASDATA, ATLASIMGS), as tools/pc_atlas.py builds them: every reachable map drawn at 1x from its layout and
    tilesets (16-px metatiles), the outdoor ones placed on an overview by their connections, pins from its events."""
    keep = sorted(reach)
    ids = {c: i for i, c in enumerate(keep)}

    def title(c):
        n, label = title_parts(c)
        return n + (" · " + label if label else "")

    # ---------- drawing ----------
    @functools.lru_cache(maxsize=None)
    def tileset(ts):
        """(tile picture bytes, palettes ptr, metatiles ptr) of a tileset."""
        return r.tile_data(ts), r.ptr(ts + 8), r.ptr(ts + 12)

    @functools.lru_cache(maxsize=None)
    def tile(ts, t):
        data = tileset(ts)[0]
        raw = data[32 * t:32 * t + 32].ljust(32, b"\0")
        return [v for b in raw for v in (b & 15, b >> 4)]

    @functools.lru_cache(maxsize=None)
    def palette(ts, p):
        return r.colors(tileset(ts)[1] + 32 * p)

    @functools.lru_cache(maxsize=None)
    def metatile(prim, sec, i):
        """16 rows of RGB bytes: the bottom layer, then the top one over it (colour 0 is see-through)."""
        nmeta, n, npal = prim_split(r, prim)
        sz = r.MTSIZE
        meta = tileset(prim)[2] + sz * i if i < nmeta else tileset(sec)[2] + sz * (i - nmeta)
        back = palette(prim, 0)[0]
        px = [back] * 256
        for layer in range(sz // 8):
            for q in range(4):
                v = r.u16(meta + 2 * (layer * 4 + q))
                t, pal = v & 0x3FF, v >> 12
                pix = tile(prim, t) if t < n else tile(sec, t - n)
                cols = palette(prim if pal < npal else sec, pal)
                ox, oy = q % 2 * 8, q // 2 * 8
                for y in range(8):
                    sy = 7 - y if v & 0x800 else y
                    for x in range(8):
                        ci = pix[sy * 8 + (7 - x if v & 0x400 else x)]
                        if ci:
                            px[(oy + y) * 16 + ox + x] = cols[ci]
        return [b"".join(px[y * 16:y * 16 + 16]) for y in range(16)]

    def render(c):
        m = maps[c]
        prim, sec = m["ts"]
        out = []
        for by in range(m["h"]):
            row = [metatile(prim, sec, r.u16(m["grid"] + 2 * (by * m["w"] + bx)) & r.IDMASK) for bx in range(m["w"])]
            out += [b"".join(mt[y] for mt in row) for y in range(BLOCK)]
        return m["w"] * BLOCK, m["h"] * BLOCK, b"".join(out)

    # ---------- trainers ----------
    trainers, portraits, portrait_of, trainer_of = [], [], {}, {}

    def portrait(pic):
        if pic not in portrait_of:
            art = r.portrait(pic)
            portrait_of[pic] = None
            if art:
                portraits.append(base64.b64encode(png(64, 64, tiled(art[0][:0x800], 8, 8), art[1])).decode())
                portrait_of[pic] = len(portraits) - 1
        return portrait_of[pic]

    def trainer(tid):
        """(name, index in trainers) of a trainer id."""
        cid, pic, own, party = r.trainer_info(tid)
        cn = r.at.get("trainer_class_names")  # the table, or {class: name} (tools/import_romatlas.py)
        cls = cn.get(cid, "") if isinstance(cn, dict) else r.name(cn + 13 * cid, 13) if cn is not None else ""
        name = (cls + " " + own).strip()
        if tid not in trainer_of:
            if isinstance(party, dict):  # a party for each difficulty (Elite Redux's): the app shows each, labelled
                teams = [[k, [[name_of.get(sp, "?"), lv] for sp, lv in t]] for k, t in party.items()]
                trainers.append({"mons": teams[0][1] if teams else [], "pic": portrait(pic)})
                if len(teams) > 1:
                    trainers[-1]["teams"] = teams
            else:
                mons = [[name_of.get(sp, "?"), lv] for sp, lv in party]
                trainers.append({"mons": mons, "pic": portrait(pic)})
            trainer_of[tid] = len(trainers) - 1
        return name, trainer_of[tid]

    # ---------- pins ----------
    at = lambda x, y: (x * STEP + STEP // 2, y * STEP + STEP // 2)
    out_maps, pin_count, outside = [], {}, 0
    # an event outside its map (a hack's leftover: Heart & Soul's Route 26 door at y = -24) gets no pin: there is no
    # picture under it to tap, and the item finder would count it. A door that lands outside its target keeps no spot.
    within = lambda t, x, y: 0 <= x < maps[t]["w"] and 0 <= y < maps[t]["h"]
    for c in keep:
        m, pins = maps[c], []
        outside += sum(not within(c, e["x"], e["y"]) for e in m["warps"] if e["to"] in ids) \
            + sum(x is not None and not within(c, x, y) for _, x, y, _ in facts[c])
        for w in m["warps"]:
            if w["to"] not in ids or not within(c, w["x"], w["y"]):
                continue
            px, py = at(w["x"], w["y"])
            dest = ids[w["to"]]
            if any(p[0] == "warp" and p[4][0] == dest and abs(p[1] - px) + abs(p[2] - py) <= 2 * STEP for p in pins):
                continue  # a two-tile doorway is one entrance
            tw = maps[w["to"]]["warps"]
            spot = (tw[w["id"]]["x"], tw[w["id"]]["y"]) if w["id"] < len(tw) else None
            to = [dest] + (list(at(*spot)) if spot and within(w["to"], *spot) else [])
            pins.append(["warp", px, py, title(w["to"]), to, "Entrance"])
        seen_tr = set()
        for kind, x, y, data in facts[c]:
            if x is None or not within(c, x, y):
                continue
            if kind == "item" and data[0] in ikey:
                item, qty, how = data[:3]
                # a hidden item's flag (set once it's picked up), for the app's item finder
                pins.append(["item", *at(x, y), ikey[item]["k"], [], how, f"×{qty}" if qty > 1 else ""] + list(data[3:]))
            elif kind == "mon" and data[0] in name_of:
                sp, lo, hi, note = data
                pins.append(["pokemon", *at(x, y), name_of[sp], [], f"{note} · Lv. {lo}" + (f"–{hi}" if hi != lo else "")])
            elif kind == "trainer" and data not in seen_tr and 0 < data < r.at.get("trainer_count", 0x400) and "trainers" in r.at:
                seen_tr.add(data)
                name, tr = trainer(data)
                pins.append(["trainer", *at(x, y), name, [], "Trainer battle", tr])
        for p in pins:
            pin_count[p[0]] = pin_count.get(p[0], 0) + 1
        name, label = title_parts(c)
        e = {"id": ids[c], "key": f"{c[0]}.{c[1]}", "name": name, "w": m["w"] * BLOCK, "h": m["h"] * BLOCK, "crop": [0, 0], "part": 0,
             "links": [[DIRS[d], title(t), [ids[t]]] for d, _, t in m["conns"] if d in DIRS and t in ids],
             "wl": 1 if any(x["m"] != "Static" for x in rows.get(c, [])) or c in rows else 0, "pins": pins, "im": ids[c]}
        if label:
            e["roomLabel"] = label
        out_maps.append(e)
    for e in out_maps:  # an area drawn on several maps shows each map its own wild tables (import_atlas: wl / ws)
        c = keep[e["id"]]
        if e["wl"] and sum(1 for x in out_maps if x["name"] == e["name"] and x["wl"]) > 1:
            e["ws"] = list(dict.fromkeys(x["sub"] for x in rows[c]))

    # ---------- the overview: outdoor maps placed by their connections ----------
    # only connections both maps make (the hack leaves one-way ones on story copies of a map: an Ash Gray Shamouti
    # Island "connects" to Pallet Town); a map with none isn't on an overview, nor are caves and rooms
    opposite = {1: 2, 2: 1, 3: 4, 4: 3}
    edges = {}
    for c in keep:
        cw, ch = maps[c]["w"], maps[c]["h"]
        for d, off, t in maps[c]["conns"]:
            if t in ids and d in opposite and (opposite[d], -off, c) in maps[t]["conns"] and {maps[c]["type"], maps[t]["type"]}.isdisjoint({4, 8}):
                tw, th = maps[t]["w"], maps[t]["h"]
                dx, dy = {2: (off, -th), 1: (off, ch), 3: (-tw, off), 4: (cw, off)}[d]
                edges.setdefault(c, []).append((t, dx, dy))
    outdoor = sorted(edges)
    split = getattr(r, "split_regions", False)  # a hack that joins its regions by road (Emerald Extended Cut): one overview each
    pos, comps = {}, []
    for c in outdoor:
        if c in pos:
            continue
        pos[c], comp, todo = (0, 0), [c], [c]
        while todo:
            a = todo.pop()
            for t, dx, dy in edges[a]:
                if t not in pos and not (split and region(maps[t]) != region(maps[a])):
                    pos[t] = (pos[a][0] + dx, pos[a][1] + dy)
                    comp.append(t)
                    todo.append(t)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    box = {}  # region -> [x0, y0, x1, y1] placed so far (metatiles)
    for comp in comps:
        rg = max(dict.fromkeys(region(maps[c]) for c in comp), key=lambda x: sum(region(maps[c]) == x for c in comp))
        x0, y0 = min(pos[c][0] for c in comp), min(pos[c][1] for c in comp)
        shift = (box[rg][0] - x0, box[rg][3] + 8 - y0) if rg in box else (-x0, -y0)  # an island: below what's placed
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
    other = [e["id"] for e in out_maps if e["id"] not in reached]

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
    if outside:
        print(f"  {outside} doors, items, trainers and Pokémon outside their maps: no pin")
    print(f"  atlas: {len(out_maps)} maps ({sum(1 for e in out_maps if 'world' in e)} on overviews: "
          f"{', '.join(sorted({e['region'] for e in out_maps if 'region' in e}))}), pins {pin_count}, {len(trainers)} trainers, "
          f"{len(portraits)} portraits, {sum(len(i) * 3 // 4 for i in imgs) / 1e6:.1f} MB of pictures")
    return {"maps": out_maps, "trainers": trainers, "portraits": portraits, "other": other, "flagsAt": flags_at(r)}, imgs


def main(args):
    if len(args) != 1 or args[0] not in HACKS:
        sys.exit(__doc__)
    import hashlib
    hack = HACKS[args[0]]
    path = os.path.join(ROMS, args[0] + ".gba")
    sha = hashlib.sha1(open(path, "rb").read()).hexdigest()
    if sha != hack["sha1"]:
        print(f"warning: {path} is not the ROM this was checked against (SHA-1 {sha})")
    r = Rom(path)
    print(f"{path}: {r.d[0xA0:0xAC].decode('ascii', 'replace').strip(chr(0))} ({r.d[0xAC:0xB0].decode('ascii', 'replace')}), "
          + (f"FireRed (USA) 1.{r.rev} layout" if r.game == "fr" else {"e": "Emerald", "r": "Ruby"}[r.game] + " (USA) layout"))
    if "slug" not in hack:
        check_vanilla(build(r, atlas=False, sprites=False))
        return
    if "map_groups" in hack:
        r.at["map_groups"], r.group_xor = hack["map_groups"]
    r.at.update(hack.get("at", {}))
    r.fairy, r.nmoves, r.body_colors, r.skip = hack.get("fairy"), hack.get("nmoves"), hack.get("colors", True), hack.get("skip", ())
    r.leftover = set(hack.get("leftover", ()))
    if "mapsecs" in hack:  # map sections named past FireRed's (Crystal Advance's to 0xF3)
        r.MAPSECS = hack["mapsecs"]
    c = build(r, sevii=hack.get("sevii", "Sevii Islands"), names=hack.get("names"), connected_first=hack.get("connected_first", False),
              ferry=hack.get("ferry", False), kanto=hack.get("kanto", "Kanto"), evos=hack.get("evos"), regions=hack.get("regions"),
              tutors=hack.get("tutors", True), props=hack.get("props", False))
    globals()["check_" + args[0]](c)
    vanilla = os.path.join(ROMS, "firered.gba")
    if os.path.isfile(vanilla):  # the same reader on the vanilla ROM must give vanilla values
        print(f"{vanilla}: the vanilla check")
        check_vanilla(build(Rom(vanilla), atlas=False, sprites=False))
    c.update({"HACKNAME": hack["name"], "CREDIT": hack["credit"], "PACKDATE": hack["date"], "PACKREV": hack.get("rev", 0) + REV})
    import_romdocs.import_guide(hack["slug"], {}, page=("", lambda name: c.get(name)))
    locs = sum(1 for i in c["ITEMS"] if i["loc"])
    print(f"{len(c['DX'])} Pokémon, {len(c['DATA'])} areas with {sum(len(a['rows']) for a in c['DATA'])} encounter tables, "
          f"{len(c['ITEMS'])} items ({locs} with places), {len(c['SPR'])} sprite sets, {len(c['ITIMG'])} item icons, "
          f"{len(c['EDGES'])} evolutions, moves {'with' if c['split'] else 'without'} a physical/special split")


def tables_of(row):
    """A row's tables: its one, or each time of day's ("g"), fishing's rod by rod."""
    ds = [d for _, d in row["g"]] if "g" in row else [row["d"]]
    return [x for d in ds for x in ([x for _, x in d["fish"]] if isinstance(d, dict) else [d])]


def check_ashgray(c):
    """Ash Gray: facts read by hand from the ROM with xxd."""
    dx = {e["k"]: e for e in c["DX"]}
    # 0x254A40 (gSpeciesInfo + 28 * 25): 23 37 1e 5a 32 28 0d 0d be 52 8000 ... genderRatio 00: an all-male Pikachu
    pika = dx["pikachu"]
    assert pika["s"] == [35, 55, 30, 50, 40, 90] and pika["t"] == ["electric"] and pika["ca"] == 190 and pika["ex"] == 82, pika
    assert pika["ev"] == [0, 0, 0, 0, 0, 2] and pika["g"] == {"f": 0}
    assert dx["bulbasaur"]["s"] == [45, 49, 49, 65, 65, 45] and dx["bulbasaur"]["t"] == ["grass", "poison"]
    assert dx["crystal-onix"]["no"] == 389 and dx["crystal-onix"]["t"] == ["steel", "grass"] and "cat" not in dx["crystal-onix"]
    # sTMHMMoves at 0x45A80C: 0801 5101 6001 5b01 f200: TM05 is move 242, named "CRUNCH" at 0x247094 + 13 * 242
    tm = {i["k"]: i for i in c["ITEMS"]}
    assert tm["tm01"]["n"] == "TM01 Focus Punch" and tm["tm05"]["n"] == "TM05 Crunch" and tm["tm05"]["mv"] == "m242"
    # the moves' spare byte holds the physical/special split: Tackle 0, Water Gun 1, Growl 2
    assert c["split"] and [c["MV"][m]["k"] for m in ("m33", "m55", "m45")] == ["p", "s", "o"]
    # Route 1 is map 3.67 (header 0x7313BC): its land table at 0x71EFE4, slots (lv, lv, species): 2 Pidgey, 2 Spearow,
    # 2 Rattata, 3 Pidgey, 3 Spearow, 3 Rattata, 4 Pidgey, 4 Rattata, 3 Sandshrew, 3 Sandshrew, 4 Mankey, 4 Sandshrew
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")
    walk = next(x for x in r1["rows"] if x["m"] == "Walk" and x["sub"] == "")
    assert walk["d"] == [["Pidgey", 35, "L2-4"], ["Spearow", 30, "L2-3"], ["Rattata", 25, "L2-4"], ["Sandshrew", 9, "L3-4"],
                         ["Mankey", 1, "L4"]], walk["d"]
    for a in c["DATA"]:
        for x in a["rows"]:
            for t in tables_of(x) if x["m"] != "Static" else []:
                assert sum(e[1] for e in t) == 100, (a["name"], x)
    # Pallet Town's lab: givemon PIKACHU, 5
    pallet = next(a for a in c["DATA"] if a["name"] == "Pallet Town")
    assert ["Pikachu", "L5", "Gift"] in next(x for x in pallet["rows"] if x["m"] == "Static")["d"]
    # Viridian City (3.1) object 4 at 0x7412D4: item ball at 8, 5, script 0x821123: setorcopyvar 0x8000, 3 (Great Ball),
    # setorcopyvar 0x8001, 1, callstd 1 (find item)
    gb = tm["great-ball"]
    assert ["Viridian City", next(i for i, a in enumerate(c["DATA"]) if a["name"] == "Viridian City"), "g", ""] in gb["loc"], gb["loc"]
    atlas = {m["key"]: m for m in c["ATLASDATA"]["maps"]}
    assert ["item", 8 * 16 + 8, 5 * 16 + 8, "great-ball", [], "g", ""] in atlas["3.1"]["pins"]
    # Pallet Town 3.66 (40 x 40) connects north to 3.67 at offset 0; Route 1 (60 x 80) north to Viridian 3.1 at offset 32
    p, r1m, v = atlas["3.66"], atlas["3.67"], atlas["3.1"]
    assert p["region"] == r1m["region"] == v["region"] == "Kanto" and (p["w"], r1m["h"]) == (40 * 16, 80 * 16)
    assert r1m["world"] == [p["world"][0], p["world"][1] - 80 * 16] and v["world"] == [r1m["world"][0] + 32 * 16, r1m["world"][1] - 40 * 16]
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert len(c["ATLASIMGS"]) == len(atlas) and all(i in range(len(c["ATLASDATA"]["trainers"])) for m in atlas.values()
                                                       for p in m["pins"] if p[0] == "trainer" for i in [p[6]])
    print("  Ash Gray checks passed")


def check_rocketedition(c):
    """Rocket Edition: facts read by hand from the ROM with xxd."""
    dx = {e["k"]: e for e in c["DX"]}
    # new game, 0x54A04: 01 20 2b 21 (mov r0, #1; mov r1, #43): the player starts in map 1.43, Rocket Hideout B1F
    assert c["start"] == (1, 43)
    # 0x254B58 (gSpeciesInfo + 28 * 35): 46 2d 30 23 3c 41 17 17 96 44: Clefairy 70/45/48/35/60/65, type 23 both, which
    # gTypeNames (moved to 0x961B50) names "Fairy" at + 7 * 23 (c0 d5 dd e6 ed); abilities 0x38 Cute Charm, 0x73 Magic Guard
    clef = dx["clefairy"]
    assert clef["s"] == [70, 45, 48, 60, 65, 35] and clef["t"] == ["fairy"] and clef["ca"] == 150 and clef["ex"] == 68, clef
    assert [a[0] for a in clef["ab"]] == ["Cute Charm", "Magic Guard"]
    # Latios's slot (408) is "MissingNo.", dex number 0, a one-time battle at Lv. 50 in "Cinnabar Island?" (map 3.58)
    assert dx["missingno"]["no"] == 0 and dx["missingno"]["t"] == ["flying", "???"] and "latios" not in dx
    # the move table moved to 0x900000, its names to 0x901800: move 356 "Air Slash": 1f 4b 02 5f 0f 1e ... 01 (special)
    assert c["split"] and c["MV"]["m356"] == {**c["MV"]["m356"], "n": "Air Slash", "t": "flying", "k": "s", "p": "75", "a": "95", "pp": 15}
    assert "m355" not in c["MV"] and len(c["MV"]) == 485  # 355 and 500-511 are free "-" slots
    items = {i["k"]: i for i in c["ITEMS"]}
    assert items["tm01"]["n"] == "TM01 Focus Punch" and items["tm26"]["n"] == "TM26 Earthquake"  # 0x45A80C: FireRed's TMs
    # Route 1 (3.19) land table at 0x3C8E60 (17-20 Pidgey, 17-20 Rattata, x2, 18-20 Pidgeotto, 20 Raticate, 18-20
    # Pidgeotto, 17-20 Rattata, 18-20 Pidgeotto, 17-20 Rattata, 17-20 Pidgey, 17-20 Rattata)
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")
    walk = next(x for x in r1["rows"] if x["m"] == "Walk")
    assert walk["d"] == [["Rattata", 40, "L17-20"], ["Pidgey", 31, "L17-20"], ["Pidgeotto", 19, "L18-20"], ["Raticate", 10, "L20"]], walk["d"]
    for a in c["DATA"]:
        for x in a["rows"]:
            for t in tables_of(x) if x["m"] != "Static" else []:
                assert sum(e[1] for e in t) == 100, (a["name"], x)
    # Viridian City (3.1) object 8 at 0x74E744: item ball at 17, 5, script 0x1BEB8C: setorcopyvar 0x8000, 13 (Potion),
    # setorcopyvar 0x8001, 21, callstd 1: a pile of 21 Potions
    vc = next(i for i, a in enumerate(c["DATA"]) if a["name"] == "Viridian City")
    assert ["Viridian City", vc, "g", "×21"] in items["potion"]["loc"], items["potion"]["loc"]
    atlas = {m["key"]: m for m in c["ATLASDATA"]["maps"]}
    assert ["item", 17 * 16 + 8, 5 * 16 + 8, "potion", [], "g", "×21"] in atlas["3.1"]["pins"]
    # Pallet Town 3.0 (24 x 20) connects north to Route 1 3.19 at offset 0; Route 1 (24 x 40) north to Viridian at -12
    p, r1m, v = atlas["3.0"], atlas["3.19"], atlas["3.1"]
    assert p["region"] == r1m["region"] == v["region"] == "Kanto" and "roomLabel" not in p
    assert r1m["world"] == [p["world"][0], p["world"][1] - 40 * 16] and v["world"] == [r1m["world"][0] - 12 * 16, r1m["world"][1] - 40 * 16]
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert len(c["ATLASIMGS"]) == len(atlas)
    print("  Rocket Edition checks passed")


def check_ultraviolet(c):
    """Ultra Violet: facts read by hand from the ROM with xxd."""
    dx = {e["k"]: e for e in c["DX"]}
    # species 252 (an unused FireRed slot): name at 0x2469B4 "WHITE HAND", dex number 0x183 = 387 at 0x2521E4, base data
    # 0x256314: 32 96 32 96 96 32 00 00 03: the placeholder's 50/150/50/150/150/50, Normal, catch rate 3, no ability
    wh = dx["white-hand"]
    assert wh["no"] == 387 and wh["s"] == [50, 150, 50, 150, 50, 150] and wh["t"] == ["normal"] and wh["ca"] == 3 and wh["ab"] == []
    # Pikachu's base data differs from FireRed's only in its common held item: ca 00 = 202, LIGHT BALL (0x3DD2E0)
    assert dx["pikachu"]["s"] == [35, 55, 30, 50, 40, 90] and dx["pikachu"]["hi"] == [["Light Ball", 50, ""]]
    assert not c["split"] and len(c["MV"]) == 354
    items = {i["k"]: i for i in c["ITEMS"]}
    assert items["white-ball"]["pr"] == 200 and "premier-ball" not in items  # item 12 at 0x3DB238: "WHITE BALL"
    assert items["tm01"]["n"] == "TM01 Focus Punch"
    # Route 1 (3.19): the header moved (0x73408C) but its land slots are still FireRed's at 0x3C8E60
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")
    assert next(x for x in r1["rows"] if x["m"] == "Walk")["d"] == [["Pidgey", 50, "L2-5"], ["Rattata", 50, "L2-4"]]
    for a in c["DATA"]:
        for x in a["rows"]:
            for t in tables_of(x) if x["m"] != "Static" else []:
                assert sum(e[1] for e in t) == 100, (a["name"], x)
    # 4-Points Isle: One Island's harbor (32.4) runs, on resume (map script table 0x71A738: 05, 0x750500), compare
    # 0x8004, 10 / call_if 0x750550, which warps to 43.0 (39 2b 00 ff 08 00 05 00): reached by the ferry
    assert {(32, 4), (43, 0), (43, 1), (43, 4)} <= c["reach"]
    # Haunted Forest (43.4) object 0 at 0x71B610: item ball at 36, 37, script 0x7516C5: setorcopyvar 0x8000, 0xB3
    # (BRIGHTPOWDER), setorcopyvar 0x8001, 1, callstd 1
    hf = next(i for i, a in enumerate(c["DATA"]) if a["name"] == "Haunted Forest")
    assert ["Haunted Forest", hf, "g", ""] in items["brightpowder"]["loc"], items["brightpowder"]["loc"]
    atlas = {m["key"]: m for m in c["ATLASDATA"]["maps"]}
    assert ["item", 36 * 16 + 8, 37 * 16 + 8, "brightpowder", [], "g", ""] in atlas["43.4"]["pins"]
    # Pallet Town 3.0 north to Route 1 3.19 at 0, Route 1 (24 x 40) north to Viridian at -12; 4-Points Isle 43.1 north
    # to 43.2 (54 x 50) at 9
    p, r1m, v, f1, f2 = atlas["3.0"], atlas["3.19"], atlas["3.1"], atlas["43.1"], atlas["43.2"]
    assert p["region"] == r1m["region"] == v["region"] == "Kanto" and f1["region"] == f2["region"]
    assert r1m["world"] == [p["world"][0], p["world"][1] - 40 * 16] and v["world"] == [r1m["world"][0] - 12 * 16, r1m["world"][1] - 40 * 16]
    assert f2["world"] == [f1["world"][0] + 9 * 16, f1["world"][1] - 50 * 16]
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert len(c["ATLASIMGS"]) == len(atlas)
    print("  Ultra Violet checks passed")


def check_dnsperfectfirered(c):
    """The Perfect series (Fire Red, Leaf Green, Water Blue v5.5, Day & Night + PSS builds): facts read by hand with
    xxd from Perfect Fire Red; the other two hold the same bytes there (the three ROMs differ only in 14-25 runs of
    title, credits and palette data)."""
    dx = {e["k"]: e for e in c["DX"]}
    # gSpeciesInfo at FireRed's 0x254784: Geodude (0x254F9C) 28 50 64 14 1e 1e 05 04 ff 56 ...: FireRed's stats, with a
    # rare held item 0xC3 = 195 EVERSTONE; Pikachu's rare item 0xCA LIGHT BALL; Clefairy's items 8a 00 5e 00: LEPPA BERRY, and Moon Stone as in FireRed
    assert dx["geodude"]["s"] == [40, 80, 100, 30, 30, 20] and dx["geodude"]["hi"] == [["Everstone", 5, ""]]
    assert dx["pikachu"]["hi"] == [["Light Ball", 5, ""]] and dx["clefairy"]["hi"] == [["Leppa Berry", 50, ""], ["Moon Stone", 5, ""]]
    assert len(c["DX"]) == 386 and len(c["MV"]) == 354
    assert c["split"] and [c["MV"][m]["k"] for m in ("m33", "m55", "m45")] == ["p", "s", "o"]  # PSS: the spare byte
    items = {i["k"]: i for i in c["ITEMS"]}
    assert items["tm01"]["n"] == "TM01 Focus Punch" and items["gb-sounds"]["n"] == "GB Sounds"  # item 272 (the Acro Bike)
    # Route 1 (3.19) land slots at 0x3C8E60: 3 Pidgey, 3 Rattata, 3 Pidgey, 3 Rattata, 2 Pidgey, 2 Rattata, 5 Oddish,
    # 4 Oddish, 4 Bellsprout, 4 Bellsprout, 5 Oddish, 4 Oddish
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")
    assert next(x for x in r1["rows"] if x["m"] == "Walk")["d"] == [["Pidgey", 40, "L2-3"], ["Rattata", 40, "L2-3"],
                                                                   ["Oddish", 12, "L4-5"], ["Bellsprout", 8, "L4"]]
    for a in c["DATA"]:
        for x in a["rows"]:
            for t in tables_of(x) if x["m"] != "Static" else []:
                assert sum(e[1] for e in t) == 100, (a["name"], x)
    # Viridian Forest (1.0) object 5 at 0x328538: item ball at 5, 41, script 0x1BE5A8: setorcopyvar 0x8000, 4 (Poké Ball)
    vf = next(i for i, a in enumerate(c["DATA"]) if a["name"] == "Viridian Forest")
    assert ["Viridian Forest", vf, "g", ""] in items["poke-ball"]["loc"]
    atlas = {m["key"]: m for m in c["ATLASDATA"]["maps"]}
    assert ["item", 5 * 16 + 8, 41 * 16 + 8, "poke-ball", [], "g", ""] in atlas["1.0"]["pins"]
    # map section 0x9D (Sevii Isle 8 in FireRed) is "ROCKET TUNNEL"; the Seagallop ferry reaches the Sevii Islands
    assert any(m["name"] == "Rocket Tunnel" for m in atlas.values()) and "32.4" in atlas  # One Island's harbor
    # Pallet Town 3.0 north to Route 1 3.19 at 0, Route 1 (24 x 40) north to Viridian 3.1 at -12
    p, r1m, v = atlas["3.0"], atlas["3.19"], atlas["3.1"]
    assert p["region"] == r1m["region"] == v["region"] == "Kanto"
    assert r1m["world"] == [p["world"][0], p["world"][1] - 40 * 16] and v["world"] == [r1m["world"][0] - 12 * 16, r1m["world"][1] - 40 * 16]
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert len(c["ATLASIMGS"]) == len(atlas)
    print("  Perfect series checks passed")


check_dnsperfectleafgreen = check_dnsperfectwaterblue = check_dnsperfectfirered


def check_gaia(c):
    """Gaia v3.2: facts checked against the games it takes them from (its evolutions are Gen 6's)."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert dx["bulbasaur"]["s"] == [45, 49, 49, 65, 65, 45] and dx["turtwig"]["no"] == 387 and dx["turtwig"]["cat"] == "Tiny Leaf"
    assert {"mega-charizard-x", "mega-charizard-y", "rotom-electric-fire", "wormadam-bug-steel"} <= set(dx)
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("bulbasaur", "ivysaur")] == "Lv. 16" and edges[("charizard", "mega-charizard-x")] == "Mega Evolution, holding Charizite X"
    assert edges[("lickitung", "lickilicky")] == "Level up knowing Rollout" and edges[("mime-jr", "mr-mime")] == "Level up knowing Mimic"
    assert edges[("mantyke", "mantine")] == "Level up with Remoraid in the party" and edges[("kirlia", "gallade")] == "Use Dawn Stone (male)"
    assert not any(e["t"].startswith("Evolution method") for e in c["EDGES"])
    assert len({e["k"] for e in c["DX"]}) == len(c["DX"]) and {m.get("region") for m in c["ATLASDATA"]["maps"]} == {None, "Orbtus"}
    print("  Gaia checks passed")


def common_checks(c):
    """Every encounter table's chances add to 100, every item pin is an item, every map has its picture."""
    for a in c["DATA"]:
        for x in a["rows"]:
            for t in tables_of(x) if x["m"] != "Static" else []:
                assert sum(e[1] for e in t) == 100, (a["name"], x)
    atlas = {m["key"]: m for m in c["ATLASDATA"]["maps"]}
    keys = {i["k"] for i in c["ITEMS"]}
    assert all(p[3] in keys for m in atlas.values() for p in m["pins"] if p[0] == "item")
    assert len(c["ATLASIMGS"]) == len(atlas)


def check_glazed(c):
    """Glazed 9.1: read on Emerald's code sites; its places are Tunod's and Johto's (gRegionMapEntries)."""
    common_checks(c)
    areas = {a["name"] for a in c["DATA"]}
    assert {"Glenwood Town", "Temporal Tower", "New Bark Town", "Ilex Forest"} <= areas
    assert {m.get("region") for m in c["ATLASDATA"]["maps"]} >= {"Tunod", "Johto"} and len({e["k"] for e in c["DX"]}) == len(c["DX"])
    print("  Glazed checks passed")


def check_lightplatinum(c):
    """Light Platinum (English): read on Ruby's code sites; Gen 4 and 5 Pokémon in Gen 3's slots, two regions."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert {"turtwig", "chimchar", "piplup"} <= set(dx) and len(dx) == len(c["DX"])
    assert {m.get("region") for m in c["ATLASDATA"]["maps"]} >= {"Zhery", "Lauren"}
    assert {"Yellow Town", "Route 401"} <= {a["name"] for a in c["DATA"]}
    print("  Light Platinum checks passed")


def check_unbound(c):
    """Unbound (CFRU): its evolutions, forms and map table read as CFRU's source and its own code have them."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert len(dx) == len(c["DX"]) and {"mega-charizard-x", "gigantamax-charizard", "sylveon", "toxtricity"} <= set(dx)
    assert dx["bulbasaur"]["lv"][:4] == [[1, "m33"], [1, "m45"], [3, "m22"], [6, "m74"]]  # CFRU's 3-byte learnsets
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("rockruff", "lycanroc")] == "Lv. 25 during the day" and edges[("eevee", "sylveon")] == "Level up knowing a Fairy-type move"
    assert edges[("sneasel", "weavile")] == "Level up holding Razor Claw at night" and not any("method" in e["t"] for e in c["EDGES"])
    assert len(dx["bulbasaur"]["tm"]) > 20 and {"Dresco Town", "Route 1"} <= {a["name"] for a in c["DATA"]}
    print("  Unbound checks passed")


def check_odyssey(c):
    """Odyssey: its own species and places on FireRed 1.0's tables, facts read with xxd."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    # species 405 at 0x2573D0 (gSpeciesInfo + 28 * 405): 64 aa a0 78 64 64 0b 03 05 fa: "DINOGATOR", No. 383 (Groudon's)
    dino = dx["dinogator"]
    assert dino["no"] == 383 and dino["s"] == [100, 170, 160, 100, 100, 120] and dino["t"] == ["water", "poison"] and dino["ca"] == 5
    assert c["start"] == (4, 1) and c["split"] and len(c["DX"]) == 411 and len(dx) == len(c["DX"])
    areas = {a["name"]: a for a in c["DATA"]}
    assert {"Fibernia Woods", "Yggdrasil", "Cave of Athari", "Coastal Road"} <= set(areas)
    fw = next(x for x in areas["Fibernia Woods"]["rows"] if x["m"] == "Walk")
    assert fw["d"][:2] == [["Bellsprout", 20, "L2-4"], ["Spearow", 20, "L2-4"]], fw["d"]
    assert {m.get("region") for m in c["ATLASDATA"]["maps"]} == {None, "Talrega"}
    # items stop at FireRed's 375: what follows the table ("Ë)?ÌËË?") isn't items
    assert not any(re.search(r"[ËÌÒÙŒ]", i["n"]) for i in c["ITEMS"]) and any(i["n"] == "Red Shard" for i in c["ITEMS"])
    print("  Odyssey checks passed")


def check_ghostgrey(c):
    """Ghost Grey: Kanto in 2049 on FireRed 1.0's tables, with cutscene pictures in species slots left out."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    # "CAR" (species 385, every stat 1) is a cutscene picture; "SabrinaEye" (363, stats 1 too) is met in a table
    assert "car" not in dx and "bluehof" not in dx and "sabrinaeye" in dx and len(dx) == len(c["DX"]) == 292
    assert dx["gengar"]["s"] == [60, 65, 60, 130, 75, 110] and dx["gengar"]["t"] == ["ghost", "poison"]
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")
    assert next(x for x in r1["rows"] if x["m"] == "Walk")["d"][0] == ["Greavard", 45, "L2-4"]
    atlas = {m["key"]: m for m in c["ATLASDATA"]["maps"]}
    assert atlas["3.19"]["world"][1] == atlas["3.0"]["world"][1] - 40 * 16 and {m.get("region") for m in atlas.values()} == {None, "Kanto"}
    assert not any(re.search(r"[ËÌÒÙŒ]", i["n"]) for i in c["ITEMS"])
    print("  Ghost Grey checks passed")


def check_hyperemerald(c):
    """Hyper Emerald 5.7: Hoenn and Sinnoh on Emerald's code sites, species to Gen 8 with Mega and Gigantamax forms."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert len(dx) == len(c["DX"]) > 1100 and dx["toxtricity"]["no"] == 849 and dx["garbodor"]["no"] == 569
    # species 262: SNORLAX, No. 0, its front picture the tree-on-the-belly one; Charizard's 251 entries: CharizarditeX
    # (item 304) to 903, CharizarditeY to 904, Wishing Piece (702) to 252
    assert {"gigantamax-snorlax", "gigantamax-charizard", "gigantamax-venusaur", "mega-charizard-x", "mega-charizard-y", "primal-kyogre",
            "mega-rayquaza"} <= set(dx) and "gigantamax-meloetta" not in dx
    assert dx["mega-charizard-x"]["t"] == ["fire", "dragon"] and dx["gigantamax-snorlax"]["s"] == dx["snorlax"]["s"]
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("magneton", "magnezone")] == "Level up in New Mauville" and edges[("kirlia", "gallade")] == "Use Dawn Stone (male)"
    assert edges[("cosmoem", "solgaleo")] == "Lv. 53 during the day" and edges[("cosmoem", "lunala")] == "Lv. 53 at night"
    assert edges[("charizard", "mega-charizard-x")] == "Mega Evolution, holding CharizarditeX"
    assert edges[("snorlax", "gigantamax-snorlax")] == "Gigantamax" and edges[("happiny", "chansey")] == "Level up holding Oval Stone during the day"
    assert not any(e["t"].startswith("Evolution method") for e in c["EDGES"]), [e for e in c["EDGES"] if e["t"].startswith("Evolution")][:5]
    assert not any(i["n"] == "New Item" for i in c["ITEMS"]) and {m.get("region") for m in c["ATLASDATA"]["maps"]} == {None, "Hoenn", "Sinnoh"}
    areas = {a["name"]: a for a in c["DATA"]}
    assert {"Route 201", "Lake Verity", "Littleroot Town", "Solaceon Ruins"} <= set(areas)
    assert any(e[0] == "Unown" for x in areas["Solaceon Ruins"]["rows"] for t in tables_of(x) for e in t)
    assert dx["bulbasaur"]["lv"][:4] == [[1, "m33"], [1, "m45"], [3, "m22"], [6, "m74"]]  # 3-byte learnsets, as CFRU's
    print("  Hyper Emerald checks passed")


def check_dnsperfectemerald(c):
    """DNS Perfect Emerald: Emerald's code sites; the new game starts in the moving truck, whose way out is a dynamic warp."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    # WarpToTruck: movs r0, #25; movs r1, #40 (Inside of Truck); its step script: setdynamicwarp 0, 9 (Littleroot Town)
    assert c["start"] == (25, 40) and (0, 9) in c["reach"] and len(c["reach"]) > 400
    assert len(c["DX"]) == 389 and c["split"] and [c["MV"][m]["k"] for m in ("m33", "m55", "m45")] == ["p", "s", "o"]
    assert dx["bulbasaur"]["s"] == [45, 49, 49, 65, 65, 45] and dx["deoxys"]["no"] == 386
    areas = {a["name"]: a for a in c["DATA"]}
    assert {"Littleroot Town", "Route 101", "Petalburg Woods", "Sky Pillar"} <= set(areas)
    assert {m.get("region") for m in c["ATLASDATA"]["maps"]} == {None, "Hoenn"}
    print("  DNS Perfect Emerald checks passed")


def check_ashesjourney(c):
    """Ashes Journey (CFRU on FireRed 1.0): evolutions from its 40-byte rows, Megas by their reverts, Fairy as type 9."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert len(dx) == len(c["DX"]) and c["start"] == (4, 1)
    assert {"mega-charizard-x", "mega-charizard-y", "mega-venusaur", "gigantamax-lapras"} <= set(dx)
    assert c["split"] and len(c["MV"]) == 895 and c["MV"]["m55"]["k"] == "s"
    assert not any(e["co"] for e in c["DX"])
    assert dx["clefairy"]["t"] == ["fairy"] and dx["sylveon"]["t"] == ["fairy"] and dx["bulbasaur"]["s"] == [45, 49, 49, 65, 65, 45]
    assert dx["bulbasaur"]["lv"][:4] == [[1, "m33"], [3, "m45"], [7, "m73"], [9, "m22"]]  # CFRU's 3-byte learnsets
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("bulbasaur", "ivysaur")] == "Lv. 16" and edges[("charmander", "charmeleon")] == "Lv. 16"
    assert edges[("eevee", "sylveon")] == "Level up knowing a Fairy-type move" and len(edges) > 550
    assert not any("holding 0" in t for t in edges.values())  # the forms' reverts: no edges back
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")
    assert next(x for x in r1["rows"] if x["m"] == "Walk")["d"][:2] == [["Starly", 46, "L2-4"], ["Zigzagoon", 25, "L3"]]
    assert {m.get("region") for m in c["ATLASDATA"]["maps"]} == {None, "Kanto"}
    assert not any(re.search(r"[ËÌÒÙŒ]|Free Space|Dont Use", i["n"]) for i in c["ITEMS"])
    print("  Ashes Journey checks passed")


def check_radicalred(c):
    """Radical Red (CFRU on FireRed 1.0): evolutions from its 40-byte rows, Fairy as type 23, Paldean Tauros outside the Pokédex."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert len(dx) == len(c["DX"]) == 1346 and c["start"] == (4, 1) and c["split"] and len(c["MV"]) == 1003
    assert dx["clefairy"]["t"] == ["fairy"] and dx["bulbasaur"]["s"] == [45, 49, 49, 65, 65, 45] and dx["pecharunt"]["no"] == 1025
    assert {"mega-charizard-x", "mega-mewtwo-y", "mega-butterfree", "mega-alcremie"} <= set(dx)
    assert dx["bulbasaur"]["lv"][:4] == [[1, "m33"], [3, "m45"], [7, "m73"], [9, "m345"]]  # CFRU's 3-byte learnsets
    assert [(dx[k]["no"], dx[k]["t"]) for k in ("tauros", "tauros-fighting")] == [(128, ["normal"]), (0, ["fighting"])]
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("bulbasaur", "ivysaur")] == "Lv. 16" and edges[("eevee", "sylveon")] == "Level up knowing a Fairy-type move"
    assert edges[("charizard", "mega-charizard-x")] == "Mega Evolution, holding CharzarditeX" and ("mega-charizard-x", "charizard") not in edges
    assert not any("holding 0" in t for t in edges.values()) and len(edges) > 600
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")
    assert next(x for x in r1["rows"] if x["m"] == "Walk")["d"][:2] == [["Rattata", 20, "L2"], ["Pidgey", 20, "L2"]]
    assert {m.get("region") for m in c["ATLASDATA"]["maps"]} == {None, "Kanto", "Sevii Islands"}
    assert not any(re.search(r"[ËÌÒÙŒ]|Free Space|Dont Use", i["n"]) for i in c["ITEMS"])
    print("  Radical Red checks passed")


def check_gschronicles(c):
    """GS Chronicles (CFRU on FireRed 1.0, a Gold and Silver remake): Johto, no junk species. Its "Kanto" (Pewter
    City, Routes 3-6, Routes 27 and 28, Tohjo Falls) is FireRed's Sevii Islands and Routes 21-23 under those names:
    leftovers() leaves them out."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert len(dx) == len(c["DX"]) == 1252 and c["start"] == (0, 4) and c["split"] and len(c["MV"]) == 937
    assert not any(e["no"] == 0 for e in c["DX"]) and dx["clodsire"]["no"] == 910  # the skipped slots: none left outside the Pokédex
    assert dx["chikorita"]["no"] == 152 and dx["clefairy"]["t"] == ["fairy"] and dx["bulbasaur"]["s"] == [45, 50, 50, 65, 65, 45]
    assert dx["bulbasaur"]["lv"][:4] == [[1, "m33"], [1, "m45"], [1, "m74"], [4, "m71"]]  # CFRU's 3-byte learnsets
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("chikorita", "bayleef")] == "Lv. 16" and edges[("eevee", "sylveon")] == "Level up knowing a Fairy-type move"
    assert edges[("charizard", "mega-charizard-x")] == "Mega Evolution, holding Charizite X" and len(edges) > 600
    r29 = next(a for a in c["DATA"] if a["name"] == "Route 29")
    assert [x["d"][:2] for x in r29["rows"] if x["m"] == "Walk" and not x["sub"]] == [[["Sentret", 25, "L2-3"], ["Hoothoot", 25, "L2-3"]]]
    assert {"New Bark Town", "Ruins of Alph", "Sprout Tower", "Lake of Rage"} <= {a["name"] for a in c["DATA"]}
    assert {m.get("region") for m in c["ATLASDATA"]["maps"]} == {None, "Johto"}
    assert not {"Pewter City", "Route 27", "Tohjo Falls"} & {m["name"] for m in c["ATLASDATA"]["maps"]}  # Seven Island, Route 21, Route 22
    assert not any(re.search(r"[ËÌÒÙŒ]|Free Space|Dont Use", i["n"]) for i in c["ITEMS"])
    print("  GS Chronicles checks passed")


def check_vega(c):
    """Vega (FireRed 1.0 with its creators' patch): the Tohoak region, its own Pokémon in Kanto's slots, boss copies after No. 386."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert len(dx) == len(c["DX"]) == 397 and c["start"] == (4, 1) and not c["split"]
    assert (dx["nimbleaf"]["no"], dx["nimbleaf"]["t"], dx["nimbleaf"]["s"]) == (1, ["grass"], [42, 53, 40, 63, 40, 70])
    assert dx["nimbleaf"]["lv"][:2] == [[1, "m10"], [1, "m39"]] and dx["asphere-no-392"]["t"] == ["ice", "dragon"]
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("nimbleaf", "leafrond")] == "Lv. 16" and edges[("leafrond", "syleafid")] == "Lv. 34" and len(edges) > 190
    porcelia = next(a for a in c["DATA"] if a["name"] == "Porcelia Town")
    assert porcelia["rows"][0]["d"][:2] == [["Buizel", 90, "L10-20"], ["Cuppa", 10, "L10-25"]]
    assert {"Route 501", "Junopsis City", "Sphere Ruins"} <= {a["name"] for a in c["DATA"]}
    assert {m.get("region") for m in c["ATLASDATA"]["maps"]} == {None, "Tohoak"}
    print("  Vega checks passed")


def check_crystaladvance(c):
    """Crystal Advance (FireRed 1.0 binary hack): map sections past FireRed's, 8 evolutions a species, its own methods."""
    common_checks(c)
    dx = {e["k"]: e for e in c["DX"]}
    assert len(dx) == len(c["DX"]) == 700 and c["start"] == (6, 17) and c["split"] and len(c["MV"]) == 510
    assert not any(e["n"].startswith("?") for e in c["DX"]) and dx["nidoran-f"]["no"] == 29 and dx["nidoran-m"]["no"] == 32
    edges = {(e["a"], e["b"]): e["t"] for e in c["EDGES"]}
    assert edges[("gastly", "haunter")] == "Lv. 25" and edges[("dratini", "dragonair")] == "Lv. 30" and len(edges) > 350
    assert edges[("seadra", "kingdra")] == "Level up holding Dragon Scale" and edges[("kirlia", "gallade")] == "Lv. 30 (male)"
    assert edges[("mantyke", "mantine")] == "Level up with Remoraid in the party" and not any("method" in t for t in edges.values())
    assert {"New Bark Town", "Ruins Of Alph", "Pallet Town", "Valencia Port", "Mt. Silver"} <= {a["name"] for a in c["DATA"]}
    assert {m.get("region") for m in c["ATLASDATA"]["maps"]} == {None, "Kanto", "Johto"}
    print("  Crystal Advance checks passed")


def check_vanilla(c):
    """The same reader on vanilla FireRed 1.1 gives FireRed's values, and every wild table it shows is pret's."""
    dx = {e["k"]: e for e in c["DX"]}
    assert len(c["DX"]) == 386 and len(c["maps"]) == 425 and not c["split"]
    assert dx["bulbasaur"]["s"] == [45, 49, 49, 65, 65, 45] and dx["pikachu"]["g"] == {"f": 50} and dx["deoxys"]["no"] == 386
    assert dx["bulbasaur"]["cat"] == "Seed" and dx["bulbasaur"]["lv"][:2] == [[1, "m33"], [4, "m45"]]
    items = {i["k"]: i for i in c["ITEMS"]}
    assert items["tm01"]["n"] == "TM01 Focus Punch" and items["tm05"]["n"] == "TM05 Roar" and items["potion"]["pr"] == 300
    assert [c["MV"][m]["k"] for m in ("m33", "m55", "m45")] == ["p", "s", "o"]
    assert (2, 0, (3, 19)) in c["maps"][(3, 0)]["conns"]  # Pallet Town north to Route 1
    assert ["Viridian Forest", next(i for i, a in enumerate(c["DATA"]) if a["name"] == "Viridian Forest"), "g", ""] in items["poke-ball"]["loc"]
    r1 = next(a for a in c["DATA"] if a["name"] == "Route 1")
    assert next(x for x in r1["rows"] if x["m"] == "Walk")["d"] == [["Pidgey", 50, "L2-5"], ["Rattata", 50, "L2-4"]]
    wfile = os.path.join(PRET, "src", "data", "wild_encounters.json")
    if os.path.isfile(wfile):
        groups = json.load(open(os.path.join(PRET, "data", "maps", "map_groups.json")))
        at = {json.load(open(os.path.join(PRET, "data", "maps", m, "map.json")))["id"]: (g, n)
              for g, gname in enumerate(groups["group_order"]) for n, m in enumerate(groups[gname])}
        by_name = {key_of(e["n"]).replace("-", ""): e["n"] for e in c["DX"]}  # pret's SPECIES_MR_MIME is "Mr. Mime"
        compared = 0
        for e in json.load(open(wfile))["wild_encounter_groups"][0]["encounters"]:
            if not e["base_label"].endswith("_FireRed") or at.get(e["map"]) not in c["rows"]:
                continue
            for field, method, rates in (("land_mons", "Walk", LAND_RATES), ("water_mons", "Surf", WATER_RATES)):
                row = next((x for x in c["rows"][at[e["map"]]] if x["m"] == method), None)
                if field in e and row:
                    want = table([(by_name[s["species"][8:].lower().replace("_", "")], rate, s["min_level"], s["max_level"])
                                  for s, rate in zip(e[field]["mons"], rates)])
                    assert row["d"] == want, (e["map"], method, row["d"], want)
                    compared += 1
        assert compared > 50, compared
        print(f"  vanilla checks passed ({compared} wild tables equal to pret's)")
    else:
        print("  vanilla checks passed (no pret clone: wild tables not compared)")


if __name__ == "__main__":
    main(sys.argv[1:])
