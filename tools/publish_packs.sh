#!/bin/zsh
# Rebuilds every guide pack and publishes them: tools/publish_packs.sh [--no-build] [--dry-run]
# Packs and packs.json live in the "packs" release of JaceG/ThorDex (a pre-release, so it never counts as the app's
# latest release); the app reads https://github.com/JaceG/ThorDex/releases/download/packs/packs.json (Packs.FEED).
# --no-build zips what's already in data-src/packs; --dry-run builds and zips but uploads nothing.
# Needs the sources the importers read: data-src/romdocs, polishedcrystal, yellowlegacy, crystallegacy,
# pokelavender, pokefirered, pokeyellow, pokeemerald, pokeemerald-expansion (its compresSmol tool), pokecrystal (built), and the ROMs in
# data-src/roms and data-src/roms/romdocs (none of them are in git).
set -euo pipefail
cd "${0:A:h}/.."
REPO=JaceG/ThorDex
OUT=data-src/packs-release
BUILD=1 DRY=0
for a in "$@"; do case $a in --no-build) BUILD=0;; --dry-run) DRY=1;; *) echo "unknown option $a"; exit 1;; esac; done

if (( BUILD )); then
  python3 tools/import_romatlas.py --all  # Atlases for the ROMDocs guides whose pages have none
  python3 tools/import_gbcatlas.py --all  # ... and the Game Boy Color ones
  python3 tools/import_romdocs.py --all
  python3 tools/import_pc.py
  python3 tools/import_yl.py
  python3 tools/import_cl.py
  python3 tools/import_lav.py
  for h in ashgray rocketedition ultraviolet dnsperfectfirered dnsperfectleafgreen dnsperfectwaterblue; do
    python3 tools/import_frrom.py $h
  done
  python3 tools/import_gb1rom.py yellowrediscovered
fi

rm -rf $OUT && mkdir -p $OUT
for d in data-src/packs/*/; do
  [[ -f $d/pack.json ]] && python3 -I tools/make_pack.py $d $OUT
done
count=$(python3 -I -c "import json,sys; print(len(json.load(open(sys.argv[1]))['packs']))" $OUT/packs.json)
echo "$count packs in $OUT/packs.json"
(( DRY )) && { echo "dry run: nothing uploaded"; exit 0; }

gh release view packs --repo $REPO >/dev/null 2>&1 || \
  gh release create packs --repo $REPO --prerelease --title "Guide packs" \
    --notes "The guides ThorDex downloads (packs.json and one zip per guide). Install guides from the app: Options → Add a guide."
gh release upload packs $OUT/*.zip $OUT/packs.json --repo $REPO --clobber
# remove zips the new packs.json no longer lists (older versions of updated guides)
keep=(${(f)"$(cd $OUT && ls)"})
for old in ${(f)"$(gh release view packs --repo $REPO --json assets --jq '.assets[].name')"}; do
  (( ${keep[(Ie)$old]} )) || gh release delete-asset packs "$old" --repo $REPO --yes
done
echo "published $count packs to https://github.com/$REPO/releases/tag/packs"
