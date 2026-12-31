#!/bin/bash
cd "$(dirname "$0")"
if [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
else
  PY="python3"
fi
if ! "$PY" -c "import webview" >/dev/null 2>&1; then
  echo "Installing pywebview…"
  "$PY" -m pip install -r requirements.txt
fi
"$PY" -m ableton_live_arrangement_2_session
