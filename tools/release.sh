#!/bin/zsh
# Publishes a new ThorDex version: tools/release.sh 1.1.0 $'First change\nSecond change'
# Version numbers (README, "Version numbers"): first = breaks what people have (settings reset, old guides stop
# working, new Android minimum), middle = something new you can see (third goes back to 0), third = fixes only.
# Guide changes never bump the app: they're tools/publish_packs.sh, with each pack's own version.
# The notes are one change per line; left out, they're NEXT_NOTES (collected between releases), which is then emptied.
# This adds them to assets/whatsnew.json (shown in the app after it updates),
# sets VERSION, builds and checks ThorDex.apk, commits, pushes main to JaceG/ThorDex (remote "origin"), then publishes
# the APK at dl.getthordex.com (S3 bucket getthordex-downloads behind CloudFront, in the ThorDex AWS account): releases/v1.1.0/ThorDex.apk, ThorDex.apk
# (the site's download link) and latest.json (what 1.2.1 and later read; GitHub's releases/latest shape).
# GITHUB=0 skips the GitHub release (tag v1.1.0 with the APK) that 1.2.0 and older still read for updates.
# Needs the AWS CLI signed in to the ThorDex account: aws sso login --profile thordex. Installed copies see it the next time they check for updates.
# Guide packs are published separately: tools/publish_packs.sh.
set -euo pipefail
cd "${0:A:h}/.."
REPO=JaceG/ThorDex REMOTE=origin BRANCH=main GITHUB=${GITHUB:-1}
BUCKET=getthordex-downloads DIST=E2YAOA9S1K8OYY DL=https://dl.getthordex.com
export AWS_PROFILE=${AWS_PROFILE:-thordex}
VERSION_NAME=${1:?usage: tools/release.sh 1.1.0 "notes, one change per line"}
NOTES=${2:-"$(<NEXT_NOTES)"}  # quoted: zsh would join the lines with spaces
[[ -n $NOTES ]] || { echo "no notes: pass them or fill NEXT_NOTES"; exit 1; }
[[ $VERSION_NAME =~ '^[0-9]+\.[0-9]{1,2}\.[0-9]{1,2}$' ]] || { echo "version must look like 1.1.0"; exit 1; }
[[ $(git branch --show-current) == $BRANCH ]] || { echo "release from $BRANCH"; exit 1; }
[[ -z $(git status --porcelain) ]] || { echo "commit your changes first"; exit 1; }
git fetch -q $REMOTE main && [[ $(git rev-parse HEAD) == $(git rev-parse $REMOTE/main) ]] \
  || { echo "$BRANCH differs from $REPO main; push or pull first"; exit 1; }
aws sts get-caller-identity >/dev/null || { echo "sign the AWS CLI in first: aws sso login --profile $AWS_PROFILE"; exit 1; }
aws s3 ls "s3://$BUCKET/releases/v$VERSION_NAME/" | grep -q . && { echo "v$VERSION_NAME is already on $DL"; exit 1; }
# tags live only on GitHub: this repo also holds the old app's v1.x tags, so none are made locally
(( GITHUB )) && gh release view "v$VERSION_NAME" --repo $REPO >/dev/null 2>&1 && { echo "v$VERSION_NAME already exists"; exit 1; }

python3 tools/whatsnew.py "$VERSION_NAME" "$NOTES"
: > NEXT_NOTES
printf '%s\n' "$VERSION_NAME" > VERSION
./build.sh
git add VERSION assets/whatsnew.json NEXT_NOTES
git commit -q -m "Release v$VERSION_NAME"
git push -q $REMOTE "$BRANCH:main"
BODY=$(printf '%s\n' "$NOTES" | sed 's/^/- /')
APK=application/vnd.android.package-archive
aws s3 cp ThorDex.apk "s3://$BUCKET/releases/v$VERSION_NAME/ThorDex.apk" --content-type $APK --only-show-errors
aws s3 cp ThorDex.apk "s3://$BUCKET/ThorDex.apk" --content-type $APK --only-show-errors
python3 -I -c 'import json,sys; v,body,size=sys.argv[1:4]; json.dump({"tag_name":"v"+v,"body":body,"assets":[{"name":"ThorDex.apk","browser_download_url":sys.argv[4]+"/releases/v"+v+"/ThorDex.apk","size":int(size)}]},sys.stdout,indent=1)' \
  "$VERSION_NAME" "$BODY" "$(stat -f %z ThorDex.apk)" "$DL" | aws s3 cp - "s3://$BUCKET/latest.json" --content-type application/json --cache-control no-cache --only-show-errors
aws cloudfront create-invalidation --distribution-id $DIST --paths /latest.json /ThorDex.apk --query Invalidation.Id --output text >/dev/null
(( GITHUB )) && gh release create "v$VERSION_NAME" ThorDex.apk --repo $REPO --target "$(git rev-parse HEAD)" --latest --title "ThorDex $VERSION_NAME" \
  --notes "$BODY"
echo "released v$VERSION_NAME"
