#!/usr/bin/env python3
"""Rewrites the guide table in site/index.html from the published packs: python3 -I tools/site_guides.py [packs-dir]

packs-dir (default data-src/packs-release, what tools/publish_packs.sh uploads) holds packs.json and the zips; each
row is read from the zip's own pack.json, so the page shows exactly what the app downloads. The table sits between
<!-- guides:start --> and <!-- guides:end --> in site/index.html.
"""
import html, json, os, re, sys, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "site", "index.html")
# the guides for Game Boy and Game Boy Color games; every other guide is for a Game Boy Advance game
GB = {"crystal-clear", "crystal-inheritance", "crystal-legacy", "lavender", "mystic-crystal", "orange", "polished-crystal",
      "prism", "silver-mirror", "static-yellow", "yellow-legacy", "yellow-rediscovered"}
TABS = [("dex", "Pokédex"), ("wild", "Wild"), ("items", "Items"), ("info", "Info"), ("atlas", "Atlas")]


def row(meta, pack):
    note = ""
    if meta["versions"]:
        names = " and ".join(v[1] for v in meta["versions"])
        note = f'<small>{html.escape(names)} {"modes" if "mode" in meta["versionsTitle"] else "versions"}</small>'
    cells = "".join(f'<td class="t{" on" if k in meta["tabs"] else ""}" data-label="{label}">'
                    + (f'<span class="yes" role="img" aria-label="Yes"></span>' if k in meta["tabs"]
                       else '<span class="no" role="img" aria-label="No"></span>') + "</td>" for k, label in TABS)
    times = ", ".join(meta["times"]) if meta["times"] else '<span class="none">–</span>'
    return (f'<tr><th scope="row">{html.escape(meta["name"])}{note}</th>{cells}'
            f'<td class="time" data-label="Times of day">{times}</td><td class="size">{pack["size"] / 1e6:.1f} MB</td></tr>')


def table(folder):
    packs = {p["id"]: p for p in json.load(open(os.path.join(folder, "packs.json")))["packs"]}
    meta = {i: json.loads(zipfile.ZipFile(os.path.join(folder, p["url"])).read("pack.json")) for i, p in packs.items()}
    out = []
    for name, ids in (("Game Boy Advance", [i for i in packs if i not in GB]), ("Game Boy and Game Boy Color", [i for i in packs if i in GB])):
        ids.sort(key=lambda i: packs[i]["name"].lower())
        out += ["<tbody>", f'<tr class="group"><th colspan="8" scope="rowgroup">{name} <span>{len(ids)} guides</span></th></tr>']
        out += [row(meta[i], packs[i]) for i in ids] + ["</tbody>"]
    return "\n".join(out), len(packs)


def main(folder):
    page = open(PAGE, encoding="utf-8").read()
    body, n = table(folder)
    new, k = re.subn(r"(<!-- guides:start[^>]*-->\n).*?(\n<!-- guides:end -->)", lambda m: m.group(1) + body + m.group(2), page, flags=re.S)
    assert k == 1, "markers not found in site/index.html"
    new = re.sub(r"The \d+ downloadable guides", f"The {n} downloadable guides", new)
    open(PAGE, "w", encoding="utf-8").write(new)
    print(f"site/index.html: {n} guides")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data-src", "packs-release"))
