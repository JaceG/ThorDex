#!/usr/bin/env python3
"""Rebuilds every guide pack from this checkout's code into its data-src/packs, several at once:

  python3 -I tools/rebuild_packs.py [-j 8] [slug ...]    # then: tools/compare_packs.py data-src/packs --against ...

First the inputs the ROMDocs guides take from their ROMs (import_romgaps, then import_romatlas and import_gbcatlas,
which pin the items it read: all of them, data-src/romgaps and romatlas), then each guide by its reader (GUIDES); no
guide is built if an input failed. Each guide's output and time go to
data-src/rebuild-logs/<slug>.log; a line per guide as it finishes, the slowest last. Ghost Grey and Recharged Yellow
aren't rebuilt (they stay as published). A guide that fails is reported and the rest go on; exits 1 if any failed.
"""
import argparse, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS = os.path.join(ROOT, "data-src", "rebuild-logs")
PRE = [[["import_romgaps.py", "--all"]], [["import_romatlas.py", "--all"], ["import_gbcatlas.py", "--all"]]]  # in turn
ROMDOCS = ["aesthetic-red", "bills-secret-garden-dx", "brisk-emerald", "ceruleum", "classic", "crestfall", "crystal-inheritance",
           "elysium", "emerald-adventure", "gen-3-evolved", "lazarus", "mystic-crystal", "phoenix-red", "riverteal", "rowe",
           "silver-mirror"]
GUIDES = {s: ["import_romdocs.py", s] for s in ROMDOCS}
GUIDES.update({s: ["import_frrom.py", h] for h, s in [
    ("ashgray", "ash-gray"), ("rocketedition", "rocket-edition"), ("ultraviolet", "ultra-violet"),
    ("dnsperfectfirered", "perfect-fire-red"), ("dnsperfectleafgreen", "perfect-leaf-green"),
    ("dnsperfectwaterblue", "perfect-water-blue"), ("gaia", "gaia"), ("glazed", "glazed"), ("lightplatinum", "light-platinum"),
    ("unbound", "unbound"), ("odyssey", "odyssey"), ("hyperemerald", "hyper-emerald"), ("dnsperfectemerald", "dns-perfect-emerald"),
    ("ashesjourney", "ashes-journey"), ("radicalred", "radical-red"), ("gschronicles", "gs-chronicles"), ("vega", "vega"),
    ("crystaladvance", "crystal-advance")]})
GUIDES.update({s: ["import_exrom.py", h] for h, s in [("imperium", "emerald-imperium"), ("valiant", "valiant"),
                                                       ("heartandsoul", "heart-and-soul"), ("emeraldrogue", "emerald-rogue")]})
GUIDES.update({s: ["import_emdecomp.py", h] for h, s in [("runandbun", "run-and-bun"), ("emeraldextendedcut", "emerald-extended-cut"),
                                                          ("perfectemerald", "perfect-emerald"), ("eliteredux", "elite-redux"),
                                                          ("quetzal", "quetzal")]})
GUIDES.update({"anime-version": ["import_frdecomp.py", "animeversion"], "yellow-rediscovered": ["import_gb1rom.py", "yellowrediscovered"],
               "crystal-clear": ["import_gb2rom.py", "crystalclear"], "orange": ["import_orange.py"], "prism": ["import_prism.py"],
               "polished-crystal": ["import_pc.py"], "crystal-legacy": ["import_cl.py"], "lavender": ["import_lav.py"],
               "yellow-legacy": ["import_yl.py"], "static-yellow": ["import_yl.py", "staticyellow"], "monomyth": ["import_monomyth.py"]})
SKIP = {"ghost-grey", "recharged-yellow"}  # stay as published


def run(name, args):
    t = time.time()
    with open(os.path.join(LOGS, name + ".log"), "w") as log:
        ok = subprocess.run([sys.executable, os.path.join("tools", args[0])] + args[1:], cwd=ROOT, stdout=log,
                            stderr=subprocess.STDOUT).returncode == 0
    secs = time.time() - t
    print(f"{'ok  ' if ok else 'FAIL'} {name:24} {secs / 60:5.1f} min", flush=True)
    return name, ok, secs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-j", type=int, default=8)
    ap.add_argument("slugs", nargs="*")
    a = ap.parse_args()
    assert not SKIP & set(GUIDES) and len(GUIDES) == 54, len(GUIDES)
    unknown = set(a.slugs) - set(GUIDES)
    assert not unknown, f"not rebuilt here: {sorted(unknown)}"
    os.makedirs(LOGS, exist_ok=True)
    t = time.time()
    with ThreadPoolExecutor(a.j) as ex:
        pre = []
        for stage in PRE if not a.slugs or set(a.slugs) & set(ROMDOCS) else []:
            pre += ex.map(lambda p: run(p[0].removesuffix(".py"), p), stage)
            if not all(ok for _, ok, _ in pre):
                sys.exit("an input failed (see data-src/rebuild-logs); no guide built")
        done = list(ex.map(lambda s: run(s, GUIDES[s]), a.slugs or sorted(GUIDES)))
    failed = [n for n, ok, _ in pre + done if not ok]
    print(f"{len(done)} guides in {(time.time() - t) / 60:.1f} min; slowest: "
          + ", ".join(f"{n} {s / 60:.1f}" for n, _, s in sorted(done, key=lambda x: -x[2])[:5]))
    if failed:
        print("failed (see data-src/rebuild-logs):", " ".join(failed))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
