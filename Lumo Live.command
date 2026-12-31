#!/bin/zsh
set -eu
cd "${0:A:h}"
# Finder and development shells may have very different Python search paths.
# Use the packaged environment even when the parent editor has a project open.
unset PYTHONHOME PYTHONPATH
export PYTHONNOUSERSITE=1
export PATH="$HOME/.local/opt/node-v22.24.0-darwin-arm64/bin:$HOME/.local/bin:$PATH"
url=http://127.0.0.1:8766
if curl --noproxy '*' -fsS --max-time 2 "$url" | grep -q '<title>Lumo Live</title>'; then
  if [[ "${1:-}" != "--native" ]]; then open "$url"; fi
  exit
fi
if [[ ! -x .venv/bin/python ]]; then
  uv venv --python 3.12
  uv pip install -r requirements.txt
fi
if ! curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:1234/v1/models >/dev/null; then
  if [[ -x "$HOME/.lmstudio/bin/lms" ]]; then
    "$HOME/.lmstudio/bin/lms" server start --port 1234 --bind 127.0.0.1 || true
  fi
fi
if [[ "${1:-}" == "--native" ]]; then exec .venv/bin/python server.py; fi
( for n in {1..30}; do
  if curl --noproxy '*' -fsS --max-time 2 "$url" 2>/dev/null | grep -q '<title>Lumo Live</title>'; then open "$url"; break; fi
  sleep .5
done ) &
exec .venv/bin/python server.py
