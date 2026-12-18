#!/bin/sh
# Build Mindspace.app in this folder, next to start.sh (it has to stay there).
# Needs the Xcode command-line tools (xcode-select --install).
#
# The app is signed for this Mac only. macOS remembers permissions by that signature, so after a
# rebuild you grant them again.
set -e
cd "$(dirname "$0")/.."
APP=Mindspace.app
rm -rf "$APP.build"
mkdir -p "$APP.build/Contents/MacOS" "$APP.build/Contents/Resources"
swiftc -O -o "$APP.build/Contents/MacOS/Mindspace" macos/Launcher.swift
cp macos/Info.plist "$APP.build/Contents/Info.plist"
cp macos/icon.icns "$APP.build/Contents/Resources/AppIcon.icns"   # the orb (macos/make-icon.swift draws it)
codesign --force --sign - --identifier local.mindspace "$APP.build"
rm -rf "$APP"
mv "$APP.build" "$APP"
# Tell Finder and the Dock about the new icon.
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP" || true
echo "Built $PWD/$APP"
echo "Open it to start Mindspace. The first time, give Mindspace its permissions in Settings → Permissions."
