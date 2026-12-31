#!/bin/sh
set -eu
cd "$(dirname "$0")"
ESBUILD=../room/node_modules/.bin/esbuild
"$ESBUILD" vm.js --bundle --platform=browser --target=safari16 --minify --legal-comments=external --outfile=vm.txt
"$ESBUILD" runtime.js --bundle --platform=browser --target=safari16 --minify --loader:.txt=text --legal-comments=external --outfile=../workbench.js
cat node_modules/@jitl/quickjs-singlefile-browser-release-sync/LICENSE node_modules/quickjs-emscripten-core/LICENSE node_modules/dompurify/LICENSE node_modules/dompurify/LICENSE-MPL ../workbench.js.LEGAL.txt > ../ENGINE-LICENSE.txt
