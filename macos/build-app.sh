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
mkdir -p "$APP.build/Contents/MacOS"
swiftc -O -o "$APP.build/Contents/MacOS/Mindspace" macos/Launcher.swift
cp macos/Info.plist "$APP.build/Contents/Info.plist"
codesign --force --sign - --identifier local.mindspace "$APP.build"
rm -rf "$APP"
mv "$APP.build" "$APP"
echo "Built $PWD/$APP"
echo "Open it to start Mindspace. The first time, give Mindspace its permissions in Settings → Permissions."
