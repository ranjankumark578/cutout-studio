#!/usr/bin/env bash
# Downloads the AI engine + model with npm (needs internet, runs in CI) and bundles
# them into assets/web so the finished app works fully offline.
set -euo pipefail
cd "$(dirname "$0")/.."
VER="${IMGLY_VERSION:-1.5.5}"
MODELS="${MODELS:-isnet_fp16}"     # add isnet for the larger "Best" model (bigger app)

rm -rf .web_build && mkdir .web_build
echo '{"name":"webbuild","version":"1.0.0","private":true}' > .web_build/package.json
( cd .web_build && npm install --no-audit --no-fund "@imgly/background-removal@$VER" esbuild )

# Model data is NOT on npm for this version; IMG.LY publishes it as a tarball matching the library version.
mkdir -p .web_build/datapkg
curl -fL --retry 4 --retry-delay 3 -o .web_build/data.tgz \
  "https://staticimgly.com/@imgly/background-removal-data/$VER/package.tgz"
tar -xzf .web_build/data.tgz -C .web_build/datapkg

mkdir -p assets/web/vendor assets/web/data
find assets/web/vendor assets/web/data -mindepth 1 ! -name .gitkeep -delete 2>/dev/null || true

printf "export { removeBackground } from '@imgly/background-removal';\n" > .web_build/entry.mjs
( cd .web_build && npx esbuild entry.mjs --bundle --format=esm --platform=browser \
    --target=es2020 --minify --outfile=../assets/web/vendor/bgremover.bundle.mjs )

RES="$(find .web_build/datapkg -name resources.json | head -1)"
test -n "$RES" || { echo "::error::resources.json not found in data package"; find .web_build/datapkg | head -30; exit 1; }
DATA="$(dirname "$RES")"
cp -R "$DATA"/. assets/web/data/
node tool/prune_models.mjs assets/web/data "$MODELS"
echo "Engine bundle: $(du -h assets/web/vendor/bgremover.bundle.mjs | cut -f1)  Data: $(du -sh assets/web/data | cut -f1)"
