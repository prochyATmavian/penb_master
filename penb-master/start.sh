#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -z "${REBUILD_ROOT:-}" ]; then
  if [ -f ../backend/penb_pipeline.py ]; then
    REBUILD_ROOT=$(cd .. && pwd)
  elif [ -f runtime/engine/backend/penb_pipeline.py ]; then
    REBUILD_ROOT=$(cd runtime/engine && pwd)
    PENB_PYTHON=${PENB_PYTHON:-"../semestrální projekt/.venv/bin/python"}
  else
    REBUILD_ROOT=$(cd '../semestrální projekt' && pwd)
  fi
fi
export REBUILD_ROOT PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
runtime=${PENB_PYTHON:-"$REBUILD_ROOT/.venv/bin/python"}
if [ ! -x "$runtime" ]; then
  echo 'Chybí Python se závislostmi RE:BUILD. Nastavte REBUILD_ROOT nebo PENB_PYTHON.' >&2
  exit 1
fi
exec "$runtime" -m uvicorn studio.server:app --host 127.0.0.1 --port "${PENB_PORT:-8788}" --no-access-log
