#!/bin/zsh
# Builds ThorDex.apk with only the Android SDK and Android Studio's bundled Java (no Gradle).
set -euo pipefail
cd "${0:A:h}"
JH="/Applications/Android Studio.app/Contents/jbr/Contents/Home"
SDK="$HOME/Library/Android/sdk"
BT="$SDK/build-tools/37.0.0"
AJ="$SDK/platforms/android-37.0/android.jar"
export PATH="$JH/bin:$PATH" # d8 and apksigner look for java on PATH
# VERSION holds e.g. 1.2.3; the release tag is v1.2.3 and the version code 10203, which the updater compares
VERSION_NAME=$(tr -d '[:space:]' < VERSION)
IFS=. read -r V1 V2 V3 <<< "$VERSION_NAME"
VERSION_CODE=$(( V1 * 10000 + V2 * 100 + V3 ))
# the signing key and its password stay on this Mac (signing/ is not in git). Every release must be signed with this
# same key, or installed copies can't update: keep a backup of signing/ somewhere safe.
KS_PASS=$(cat signing/password)

# PokeMMO's map pictures are downloads, one per region (regions/): an import that put them back needs tools/split_regions.py
[[ ! -d assets/maps && -z "$(find assets/atlas -name '*.webp' -print -quit)" ]] || { echo "map pictures in assets/: run python3 tools/split_regions.py"; exit 1; }
rm -rf build && mkdir -p build/classes build/test
"$JH/bin/javac" -source 17 -target 17 -Xlint:-options -classpath "$AJ" -d build/classes $(find src -name '*.java')
"$JH/bin/javac" -classpath "build/classes:$AJ" -d build/test test/SelfCheck.java
"$JH/bin/java" -classpath "build/test:build/classes:$AJ" SelfCheck

"$BT/aapt2" compile --dir res -o build/res.zip
"$BT/aapt2" link -o build/base.apk -I "$AJ" --manifest AndroidManifest.xml -A assets -R build/res.zip --auto-add-overlay \
  --min-sdk-version 26 --target-sdk-version 34 --version-code "$VERSION_CODE" --version-name "$VERSION_NAME"
"$BT/d8" --min-api 26 --lib "$AJ" --output build $(find build/classes -name '*.class')
cp build/base.apk build/unsigned.apk
(cd build && zip -q unsigned.apk classes.dex)
"$BT/zipalign" -f -p 4 build/unsigned.apk build/aligned.apk
PATH="$JH/bin:$PATH" "$BT/apksigner" sign --ks signing/key.jks --ks-pass "pass:$KS_PASS" \
  --ks-key-alias tracker --out ThorDex.apk build/aligned.apk 2>/dev/null
PATH="$JH/bin:$PATH" "$BT/apksigner" verify ThorDex.apk 2>/dev/null && echo "built: $(pwd)/ThorDex.apk ($VERSION_NAME)"
