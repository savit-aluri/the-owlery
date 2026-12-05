#!/usr/bin/env bash
# Build the pages into build/web for upload: fill in the site's address and stamp this build onto every
# script and stylesheet address. Used by scripts/deploy.sh and by the auto-fixer, so both ship the same thing.
#   scripts/build_web.sh https://the-owlery-gift.com
set -euo pipefail
cd "$(dirname "$0")/.."
SITE="${1:?usage: scripts/build_web.sh <site address>}"

rm -rf build/web && mkdir -p build && cp -R web build/web
rm -rf build/web/tests  # browser-code tests stay in the repo
find build/web \( -name '*.html' -o -name '*.xml' -o -name '*.txt' \) -exec sed -i.bak "s#__SITE__#$SITE#g" {} +

# Browsers keep files for 5 minutes. Without a stamp, a page opened just before a deploy could load a new
# script next to an old cached one that lacks what it needs, and show nothing. Each page asks for the
# scripts of its own build.
STAMP=$(date +%s)
find build/web -name '*.html' -exec sed -i.bak -E "s#(src|href)=\"assets/([a-z-]+\.(js|css))\"#\1=\"assets/\2?v=$STAMP\"#g" {} +
find build/web/assets -name '*.js' -exec sed -i.bak -E "s#from '\./([a-z-]+\.js)'#from './\1?v=$STAMP'#g" {} +
find build/web -name '*.bak' -delete
echo "    (Pages built for $SITE, version $STAMP.)"
