#!/usr/bin/env bash
# Cria a venv isolada de captura de movimento (MoCap offline via MediaPipe Pose Landmarker).
#
# Dependencias estritamente comerciais (Apache-2.0 / MIT / BSD, I7/D18):
#   - mediapipe (Apache-2.0) + pose_landmarker_full.task (Apache-2.0)
#   - opencv-python-headless (Apache-2.0)
#   - numpy (BSD-3-Clause)
#
# Uso:
#   bash tools/setup_mocap_venv.sh
#   FORGE3D_VENV_MOCAP=/caminho FORGE3D_CACHE_MOCAP=/cache bash tools/setup_mocap_venv.sh
set -euo pipefail

VENV_DIR="${FORGE3D_VENV_MOCAP:-$HOME/.venvs/mocap}"
CACHE_DIR="${FORGE3D_CACHE_MOCAP:-$HOME/.cache/forge3d/mocap}"
MODEL_PATH="$CACHE_DIR/pose_landmarker_full.task"
MODEL_URL="${FORGE3D_MOCAP_MODEL_URL:-https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/latest/pose_landmarker_full.task}"
UV="${UV:-$(command -v uv || true)}"

if [ ! -x "$VENV_DIR/bin/python" ]; then
  mkdir -p "$(dirname "$VENV_DIR")"
  if [ -n "$UV" ]; then
    "$UV" venv --python 3.12 "$VENV_DIR"
  elif command -v python3.12 >/dev/null 2>&1; then
    python3.12 -m venv "$VENV_DIR"
  else
    echo "erro: uv e python3.12 indisponiveis para criar $VENV_DIR" >&2
    exit 1
  fi
fi

PKGS=(
  "mediapipe>=0.10.14"
  "opencv-python-headless>=4.9"
  "numpy>=1.26,<3"
)

if [ -n "$UV" ]; then
  "$UV" pip install --python "$VENV_DIR/bin/python" "${PKGS[@]}"
else
  "$VENV_DIR/bin/python" -m pip install --upgrade "${PKGS[@]}"
fi

mkdir -p "$CACHE_DIR"
if [ ! -s "$MODEL_PATH" ]; then
  TMP_MODEL="${MODEL_PATH}.tmp.$$"
  trap 'rm -f "$TMP_MODEL"' EXIT
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$MODEL_URL" -o "$TMP_MODEL"
  else
    "$VENV_DIR/bin/python" -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' "$MODEL_URL" "$TMP_MODEL"
  fi
  "$VENV_DIR/bin/python" - "$TMP_MODEL" <<'PY'
import sys, zipfile
from pathlib import Path

p = Path(sys.argv[1])
if not p.is_file() or p.stat().st_size < 100_000:
    raise SystemExit(f"modelo .task invalido ou truncado: {p} ({p.stat().st_size if p.exists() else 0} B)")
if not zipfile.is_zipfile(p):
    raise SystemExit(f"modelo .task nao e arquivo MediaPipe valido (zip): {p}")
PY
  mv "$TMP_MODEL" "$MODEL_PATH"
  trap - EXIT
fi

"$VENV_DIR/bin/python" - "$MODEL_PATH" <<'PY'
import sys, zipfile
from pathlib import Path
import cv2
import mediapipe as mp
import numpy as np

model_path = Path(sys.argv[1])
if not model_path.is_file() or model_path.stat().st_size < 100_000 or not zipfile.is_zipfile(model_path):
    raise SystemExit(f"modelo pose_landmarker_full.task invalido em {model_path}")
if not hasattr(mp, "tasks"):
    raise SystemExit("mediapipe instalado sem API mediapipe.tasks")
print("MOCAP_STACK", mp.__version__, cv2.__version__, np.__version__, str(model_path))
PY
