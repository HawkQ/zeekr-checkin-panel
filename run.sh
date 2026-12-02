#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
$PY -c "import flask" 2>/dev/null || $PY -m pip install -r requirements.txt
echo "启动面板： http://127.0.0.1:8000"
exec $PY app.py
