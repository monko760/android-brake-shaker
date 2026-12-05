#!/usr/bin/env bash
# Publish Android Brake Shaker to public GitHub (monko760/android-brake-shaker).
# Requires: gh auth login  OR  GH_TOKEN with repo + workflow scopes.
set -euo pipefail

OWNER="${GITHUB_OWNER:-monko760}"
REPO="${GITHUB_REPO:-android-brake-shaker}"
TAG="${RELEASE_TAG:-v0.2.0}"
BRANCH_SRC="${SRC_BRANCH:-cursor/android-brake-shaker-0a9c}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

command -v gh >/dev/null || { echo "Install GitHub CLI (gh) first." >&2; exit 1; }
gh auth status >/dev/null

cd "$ROOT"
git fetch origin "$BRANCH_SRC"
git archive --format=tar "origin/$BRANCH_SRC" \
  --prefix=android-brake-shaker/ \
  ':!iracing-haptics-helper' \
  | tar -x -C "$STAGE"

# Drop Pages binaries if present in the archive; downloads go through Releases.
rm -f "$STAGE/android-brake-shaker/website/downloads/"*.apk \
      "$STAGE/android-brake-shaker/website/downloads/"*.exe \
      "$STAGE/android-brake-shaker/website/downloads/SHA256SUMS.txt" 2>/dev/null || true

cd "$STAGE/android-brake-shaker"

if gh repo view "$OWNER/$REPO" >/dev/null 2>&1; then
  echo "Repo $OWNER/$REPO already exists"
else
  gh repo create "$OWNER/$REPO" --public --description "Android Brake Shaker (ABS) — phone haptics for iRacing" --disable-wiki --disable-issues=false
fi

git init -b main
git add -A
git -c user.name="$(git -C "$ROOT" log -1 --format='%an')" \
    -c user.email="$(git -C "$ROOT" log -1 --format='%ae')" \
    commit -m "Initial public release of Android Brake Shaker $TAG"
git remote add origin "https://github.com/$OWNER/$REPO.git"
git push -u origin main --force-with-lease

# Stable-name release assets (also keep versioned copies).
APK="$ROOT/dist/AndroidBrakeShaker-0.2.0-debug.apk"
EXE="$ROOT/dist/AndroidBrakeShaker-Setup-0.2.0.exe"
SUMS="$ROOT/dist/SHA256SUMS.txt"
STABLE_DIR="$STAGE/release-assets"
mkdir -p "$STABLE_DIR"
cp -f "$APK" "$STABLE_DIR/AndroidBrakeShaker-debug.apk"
cp -f "$EXE" "$STABLE_DIR/AndroidBrakeShaker-Setup.exe"
cp -f "$APK" "$STABLE_DIR/AndroidBrakeShaker-0.2.0-debug.apk"
cp -f "$EXE" "$STABLE_DIR/AndroidBrakeShaker-Setup-0.2.0.exe"
{
  echo "$(sha256sum "$STABLE_DIR/AndroidBrakeShaker-debug.apk" | awk '{print $1}')  AndroidBrakeShaker-debug.apk"
  echo "$(sha256sum "$STABLE_DIR/AndroidBrakeShaker-Setup.exe" | awk '{print $1}')  AndroidBrakeShaker-Setup.exe"
  echo "$(sha256sum "$STABLE_DIR/AndroidBrakeShaker-0.2.0-debug.apk" | awk '{print $1}')  AndroidBrakeShaker-0.2.0-debug.apk"
  echo "$(sha256sum "$STABLE_DIR/AndroidBrakeShaker-Setup-0.2.0.exe" | awk '{print $1}')  AndroidBrakeShaker-Setup-0.2.0.exe"
} > "$STABLE_DIR/SHA256SUMS.txt"

NOTES="$STABLE_DIR/notes.md"
cat > "$NOTES" <<'EOF'
## Android Brake Shaker v0.2.0

Phone haptics for iRacing over USB or Wi-Fi.

### Install — Android
1. Download `AndroidBrakeShaker-debug.apk`.
2. Open it on the phone. Allow installs from that app if Android asks.
3. Open **Android Brake Shaker**, leave the notification up, tap **Battery** → unrestricted.
4. Press a Test button to confirm the motor.

This is a debug/sideload APK (not Play Store). Package id: `com.androidbrakeshaker.abs` (fresh install next to any older build).

### Install — Windows
1. Download `AndroidBrakeShaker-Setup.exe` and run it.
2. If SmartScreen says “Windows protected your PC,” choose **More info → Run anyway**. This build is not Authenticode-signed.
3. Allow Private networks if the firewall asks (Wi-Fi / USB tether). USB cable mode does not need that rule.
4. Pick USB cable, USB tether, or Wi-Fi → Start → Test.
5. Start an iRacing session and get in the car.

### Checksums
See `SHA256SUMS.txt` attached to this release.
EOF

if gh release view "$TAG" --repo "$OWNER/$REPO" >/dev/null 2>&1; then
  gh release upload "$TAG" \
    "$STABLE_DIR/AndroidBrakeShaker-debug.apk" \
    "$STABLE_DIR/AndroidBrakeShaker-Setup.exe" \
    "$STABLE_DIR/AndroidBrakeShaker-0.2.0-debug.apk" \
    "$STABLE_DIR/AndroidBrakeShaker-Setup-0.2.0.exe" \
    "$STABLE_DIR/SHA256SUMS.txt" \
    --repo "$OWNER/$REPO" --clobber
else
  gh release create "$TAG" \
    "$STABLE_DIR/AndroidBrakeShaker-debug.apk" \
    "$STABLE_DIR/AndroidBrakeShaker-Setup.exe" \
    "$STABLE_DIR/AndroidBrakeShaker-0.2.0-debug.apk" \
    "$STABLE_DIR/AndroidBrakeShaker-Setup-0.2.0.exe" \
    "$STABLE_DIR/SHA256SUMS.txt" \
    --repo "$OWNER/$REPO" \
    --title "Android Brake Shaker $TAG" \
    --notes-file "$NOTES"
fi

# GitHub Pages from /website
gh api -X PUT "repos/$OWNER/$REPO/pages" \
  -f "build_type=legacy" \
  -f "source[branch]=main" \
  -f "source[path]=/website" || \
gh api -X POST "repos/$OWNER/$REPO/pages" \
  -f "build_type=legacy" \
  -f "source[branch]=main" \
  -f "source[path]=/website" || true

echo "Repo:    https://github.com/$OWNER/$REPO"
echo "Release: https://github.com/$OWNER/$REPO/releases/tag/$TAG"
echo "Pages:   https://$OWNER.github.io/$REPO/"
echo "APK:     https://github.com/$OWNER/$REPO/releases/latest/download/AndroidBrakeShaker-debug.apk"
echo "Setup:   https://github.com/$OWNER/$REPO/releases/latest/download/AndroidBrakeShaker-Setup.exe"
