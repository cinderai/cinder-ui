#!/bin/sh
set -e
here=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d "$HOME/cinder-sdk-XXXXXX")
cd "$work"
npm init -y >/dev/null
npm install --ignore-scripts --no-audit --no-fund @discord/embedded-app-sdk@2.5.0 esbuild@0.24.2
printf 'import { DiscordSDK } from "@discord/embedded-app-sdk";\nwindow.DiscordSDK = DiscordSDK;\n' > entry.js
npx esbuild entry.js --bundle --minify --format=iife --legal-comments=none --target=es2019 --outfile="$here/ui/vendor/discord-sdk.js"
rm -rf "$work"
echo "built ui/vendor/discord-sdk.js"
