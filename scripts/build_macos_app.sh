#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
TASK_ROOT="$PWD"
TASK_APP="$TASK_ROOT/dist/Kairos.app"
TASK_BUILD="$TASK_ROOT/dist/macos-build"
mkdir -p "$TASK_APP/Contents/MacOS" "$TASK_APP/Contents/Resources" "$TASK_BUILD"
xcrun swiftc -swift-version 5 -O -module-cache-path "$TASK_BUILD/module-cache" scripts/macos/Launcher.swift -o "$TASK_APP/Contents/MacOS/Kairos"
xcrun swiftc -swift-version 5 -O -module-cache-path "$TASK_BUILD/module-cache" scripts/macos/Icon.swift -o "$TASK_BUILD/create-icon"
"$TASK_BUILD/create-icon" "$TASK_BUILD/Kairos.iconset"
"$TASK_ROOT/.venv/bin/python" - "$TASK_ROOT" "$TASK_APP" <<'PY'
import plistlib, sys
from pathlib import Path
from PIL import Image
root, app = sys.argv[1:]
Image.open(Path(root) / "dist/macos-build/Kairos.iconset/icon_512x512@2x.png").save(Path(app) / "Contents/Resources/Kairos.icns")
with (Path(app) / 'Contents/Info.plist').open('wb') as stream:
    plistlib.dump(dict(CFBundleExecutable='Kairos', CFBundleIdentifier='com.dreamertoby.kairos.daily',
        CFBundleName='Kairos', CFBundleDisplayName='Kairos', CFBundleIconFile='Kairos',
        CFBundlePackageType='APPL', CFBundleShortVersionString='0.1.0', CFBundleVersion='1',
        LSMinimumSystemVersion='12.0', LSUIElement=True, NSHighResolutionCapable=True,
        KairosProjectPath=root), stream)
PY
codesign --force --sign - "$TASK_APP"
echo "已生成 $TASK_APP"
