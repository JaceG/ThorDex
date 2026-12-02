#!/bin/zsh
# Publishes a new ThorDex version: tools/release.sh 1.1.0 $'First change\nSecond change'
# Version numbers (README, "Version numbers"): first = breaks what people have (settings reset, old guides stop
# working, new Android minimum), middle = something new you can see (third goes back to 0), third = fixes only.
# Guide changes never bump the app: they're tools/publish_packs.sh, with each pack's own version.
# The notes are one change per line; left out, they're NEXT_NOTES (collected between releases), which is then emptied.
# This adds them to assets/whatsnew.json (shown in the app after it updates),
# sets VERSION, builds and checks ThorDex.apk, commits, tags v1.1.0, pushes main to JaceG/ThorDex (remote "origin")
# and creates a GitHub release with the APK. Installed copies see it the next time
# they check for updates. Guide packs are published separately: tools/publish_packs.sh.
set -euo pipefail
cd "${0:A:h}/.."
REPO=JaceG/ThorDex REMOTE=origin BRANCH=main
VERSION_NAME=${1:?usage: tools/release.sh 1.1.0 "notes, one change per line"}
NOTES=${2:-$(<NEXT_NOTES)}
[[ -n $NOTES ]] || { echo "no notes: pass them or fill NEXT_NOTES"; exit 1; }
[[ $VERSION_NAME =~ '^[0-9]+\.[0-9]{1,2}\.[0-9]{1,2}$' ]] || { echo "version must look like 1.1.0"; exit 1; }
[[ $(git branch --show-current) == $BRANCH ]] || { echo "release from $BRANCH"; exit 1; }
[[ -z $(git status --porcelain) ]] || { echo "commit your changes first"; exit 1; }
git fetch -q $REMOTE main && [[ $(git rev-parse HEAD) == $(git rev-parse $REMOTE/main) ]] \
  || { echo "$BRANCH differs from $REPO main; push or pull first"; exit 1; }
# tags live only on GitHub: this repo also holds the old app's v1.x tags, so none are made locally
gh release view "v$VERSION_NAME" --repo $REPO >/dev/null 2>&1 && { echo "v$VERSION_NAME already exists"; exit 1; }

python3 tools/whatsnew.py "$VERSION_NAME" "$NOTES"
: > NEXT_NOTES
printf '%s\n' "$VERSION_NAME" > VERSION
./build.sh
git add VERSION assets/whatsnew.json NEXT_NOTES
git commit -q -m "Release v$VERSION_NAME"
git push -q $REMOTE "$BRANCH:main"
gh release create "v$VERSION_NAME" ThorDex.apk --repo $REPO --target "$(git rev-parse HEAD)" --latest --title "ThorDex $VERSION_NAME" \
  --notes "$(printf '%s\n' "$NOTES" | sed 's/^/- /')"
echo "released v$VERSION_NAME"
