#!/bin/zsh
# Publishes a new version: tools/release.sh 1.2.0 "What's new, one line per change"
# Sets VERSION, builds and checks the APK, commits, tags v1.2.0, pushes main and the tag, and creates a GitHub release
# with the APK attached. Installed copies see it the next time they check for updates.
set -euo pipefail
cd "${0:A:h}/.."
VERSION_NAME=${1:?usage: tools/release.sh 1.2.0 "notes"}
NOTES=${2:?usage: tools/release.sh 1.2.0 "notes"}
[[ $VERSION_NAME =~ '^[0-9]+\.[0-9]{1,2}\.[0-9]{1,2}$' ]] || { echo "version must look like 1.2.0"; exit 1; }
[[ $(git branch --show-current) == main ]] || { echo "release from main"; exit 1; }
[[ -z $(git status --porcelain) ]] || { echo "commit or stash your changes first"; exit 1; }
git fetch -q origin main && [[ $(git rev-parse HEAD) == $(git rev-parse origin/main) ]] || { echo "main differs from GitHub; pull or push first"; exit 1; }
git rev-parse -q --verify "refs/tags/v$VERSION_NAME" >/dev/null && { echo "v$VERSION_NAME already exists"; exit 1; }

printf '%s\n' "$VERSION_NAME" > VERSION
./build.sh
git add VERSION
git commit -q -m "Release v$VERSION_NAME"
git tag -a "v$VERSION_NAME" -m "v$VERSION_NAME"
git push -q origin main "v$VERSION_NAME"
gh release create "v$VERSION_NAME" ThorPokeMMODex.apk --repo JaceG/ThorPokeMMODex --title "v$VERSION_NAME" --notes "$NOTES"
echo "released v$VERSION_NAME"
