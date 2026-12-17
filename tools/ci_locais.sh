#!/usr/bin/env bash
# Um grupo por chamada. O operador aplica a guarda de carga antes de cada chamada.
set -euo pipefail
cd "$(dirname "$0")/.."
grupo=${1:?coleta, recursos, captura, mpfb, raster, gpu ou comparar}
rel=${2:?diretorio de evidencias novo}
mkdir -p "$rel"
py=${PYTHON:-.venv/bin/python}
export FORGE3D_TEST_REPORT="$rel/$grupo.json"
case "$grupo" in
  coleta) exec "$py" -m pytest --collect-only -q ;;
  comparar) exec "$py" tools/cobertura_ci.py "$rel" ;;
  recursos|raster) : "${FORGE3D_VENV_TRELLIS2:?informe a venv isolada}" ;;
  captura|mpfb) ;;
  gpu) : "${FORGE3D_CONCEPT_E2E:?execute sob guarda e lock com o modelo local}" ;;
  *) exit 2 ;;
esac
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
FORGE3D_EXIGIR_EXECUCAO=1 "$py" -m pytest -m "$grupo" -ra
"$py" - <<'PY'
import json,os,sys
rel=json.load(open(os.environ["FORGE3D_TEST_REPORT"]))
falhas=[k for k,v in rel.items() if v!=["passed"]*3]
if not rel or falhas:
    sys.exit("execução incompleta "+str(falhas))
PY
