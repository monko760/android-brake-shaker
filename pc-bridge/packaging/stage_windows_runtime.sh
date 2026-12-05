#!/usr/bin/env bash
# Stage the embedded Windows runtime for NSIS. Safe to re-run.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
STAGE="$ROOT/pc-bridge/packaging/staged"
BUILD="${ABS_WINBUILD:-/tmp/abs-winbuild}"

if [[ ! -d "$BUILD/runtime" ]]; then
  echo "Missing $BUILD/runtime. Build the embeddable runtime first." >&2
  exit 1
fi

rm -rf "$STAGE"
mkdir -p "$STAGE/brand" "$STAGE/runtime"
cp -a "$BUILD/runtime/." "$STAGE/runtime/"
cp -a "$ROOT/brand/abs.ico" "$STAGE/brand/abs.ico"
cp -a "$ROOT/LICENSE" "$STAGE/LICENSE"
cp -a "$ROOT/pc-bridge/config.json" "$STAGE/config.json"
cp -a "$BUILD/AndroidBrakeShaker.bat" "$STAGE/AndroidBrakeShaker.bat"
cp -a "$BUILD/AndroidBrakeShaker-Console.bat" "$STAGE/AndroidBrakeShaker-Console.bat"
cp -a "$BUILD/SelfTest.bat" "$STAGE/SelfTest.bat"

# Ensure package is present and versioned.
rm -rf "$STAGE/runtime/Lib/site-packages/abs_bridge"
cp -a "$ROOT/pc-bridge/abs_bridge" "$STAGE/runtime/Lib/site-packages/abs_bridge"
find "$STAGE/runtime/Lib/site-packages/abs_bridge" -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true

echo "Staged at $STAGE"
du -sh "$STAGE"
