#!/bin/sh
# Builds dist/HYB-AI-Kurulum.exe on Linux. Needs Node 22 and makensis (package "nsis").
set -eu
cd "$(dirname "$0")"
npm ci
npm test
npx electron-builder --win dir --x64 --publish never
makensis -V2 -DVERSION="$(node -p "require('./package.json').version")" installer.nsi
