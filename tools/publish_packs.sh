#!/bin/zsh
# Rebuilds every guide pack and publishes them: tools/publish_packs.sh [--no-build] [--dry-run]
# Packs and packs.json live at https://dl.getthordex.com/packs/ (S3 bucket getthordex-downloads behind CloudFront, in the ThorDex AWS account), which
# 1.2.1 and later read (Packs.FEED). 1.2.0 and older read packs.json from the "packs" pre-release of JaceG/ThorDex:
# unless GITHUB=0, that release gets a copy whose urls point at dl.getthordex.com, and nothing else (needs the AWS CLI
# signed in to the ThorDex account: aws sso login --profile thordex, and gh for GitHub).
# --no-build zips what's already in data-src/packs; --dry-run builds and zips but uploads nothing.
# Needs the sources the importers read: data-src/romdocs, polishedcrystal, yellowlegacy, crystallegacy,
# pokelavender, pokefirered, pokeyellow, pokeemerald, pokeemerald-expansion (its compresSmol tool), pokecrystal (built), and the ROMs in
# data-src/roms and data-src/roms/romdocs (none of them are in git).
set -euo pipefail
cd "${0:A:h}/.."
REPO=JaceG/ThorDex GITHUB=${GITHUB:-1}
BUCKET=getthordex-downloads DIST=E2YAOA9S1K8OYY DL=https://dl.getthordex.com
export AWS_PROFILE=${AWS_PROFILE:-thordex}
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
for d in data-src/packs/*/ regions/*/; do  # regions/: PokeMMO's map pictures, one guide per region (tools/split_regions.py)
  [[ -f $d/pack.json ]] && python3 -I tools/make_pack.py $d $OUT
done
count=$(python3 -I -c "import json,sys; print(len(json.load(open(sys.argv[1]))['packs']))" $OUT/packs.json)
echo "$count packs in $OUT/packs.json"
# paused guides (tools/paused_guides.json): each one built carries "paused", and no other guide does
python3 -I -c '
import json, sys
packs, want = json.load(open(sys.argv[1]))["packs"], set(json.load(open(sys.argv[2])))
marked, built = {p["id"] for p in packs if "paused" in p}, {p["id"] for p in packs}
assert marked == want & built, f"marked paused: {sorted(marked)}, tools/paused_guides.json wants {sorted(want & built)}"
assert all(isinstance(p["paused"], str) and p["paused"] for p in packs if "paused" in p), "a paused guide without its message"
print(f"{len(marked)} paused: {sorted(marked)}" if marked else "none paused")' $OUT/packs.json tools/paused_guides.json || { echo "nothing uploaded"; exit 1; }
# the feed must keep PokeMMO's region maps: a checkout without regions/ would publish a list without them, and --delete their zips
regions=(regions/*/pack.json(N))
listed=$(python3 -I -c "import json,sys; print(len(json.load(open(sys.argv[1])).get('regions', [])))" $OUT/packs.json)
(( $#regions > 0 && listed == $#regions )) || { echo "packs.json lists $listed region guides, regions/ has $#regions: nothing uploaded"; exit 1; }
python3 -I tools/check_ids.py  # a Pokémon id that moved since the live pack would move people's caught ticks: stops here
(( DRY )) && { echo "dry run: nothing uploaded"; exit 0; }

# zips first and packs.json last, so the list never names a zip that isn't there yet; old zips go after
aws s3 sync $OUT s3://$BUCKET/packs --exclude packs.json --only-show-errors
aws s3 cp $OUT/packs.json s3://$BUCKET/packs/packs.json --content-type application/json --cache-control no-cache --only-show-errors
aws cloudfront create-invalidation --distribution-id $DIST --paths /packs/packs.json --query Invalidation.Id --output text >/dev/null
aws s3 sync $OUT s3://$BUCKET/packs --exclude packs.json --delete --only-show-errors  # removes zips packs.json no longer lists
echo "published $count packs to $DL/packs/packs.json"
(( GITHUB )) || exit 0
mkdir -p $OUT-github

python3 -I -c 'import json,sys; j=json.load(open(sys.argv[1])); [p.update(url=sys.argv[2]+"/packs/"+p["url"]) for p in j["packs"]]; json.dump(j,open(sys.argv[3],"w"),indent=1)' \
  $OUT/packs.json $DL $OUT-github/packs.json
gh release upload packs $OUT-github/packs.json --repo $REPO --clobber
for old in ${(f)"$(gh release view packs --repo $REPO --json assets --jq '.assets[].name')"}; do
  [[ $old == packs.json ]] || gh release delete-asset packs "$old" --repo $REPO --yes
done
echo "and its copy for older versions to https://github.com/$REPO/releases/tag/packs"
