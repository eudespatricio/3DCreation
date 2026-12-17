#!/usr/bin/env bash
# Prova a distribuicao (P6): build do wheel, instalacao num venv limpo, e a CLI rodando FORA do
# repositorio — se `schemas/` e `profiles/` nao tiverem entrado no pacote, o `validate` quebra.
#
# Nao precisa de Blender nem de GPU: `validate`, `migrate` e `plan` sao CPU puro.
set -euo pipefail
cd "$(dirname "$0")/.."

RAIZ="$(mktemp -d)"
trap 'rm -rf "$RAIZ"' EXIT
export XDG_CONFIG_HOME="$RAIZ/config"
export XDG_STATE_HOME="$RAIZ/state"
unset FORGE3D_HOME FORGE3D_CONFIG FORGE3D_JSON_OUT PYTHONPATH FORGE3D_ROOT 2>/dev/null || true

echo "== build do wheel =="
uv build --wheel --out-dir "$RAIZ/dist" > "$RAIZ/build.log" 2>&1 || {
    echo "FALHA no build do wheel" >&2
    cat "$RAIZ/build.log" >&2
    exit 1
}
WHEEL="$(find "$RAIZ/dist" -name 'forge3d-*.whl' -print -quit)"
[ -n "$WHEEL" ] || { echo "FALHA: wheel nao gerado" >&2; exit 1; }
echo "  $(basename "$WHEEL")"

echo "== instalacao em venv limpo =="
uv venv --python 3.12 "$RAIZ/venv" > /dev/null 2>&1
uv pip install --python "$RAIZ/venv/bin/python" "$WHEEL" > "$RAIZ/install.log" 2>&1 || {
    echo "FALHA na instalacao" >&2
    cat "$RAIZ/install.log" >&2
    exit 1
}
FORGE3D="$RAIZ/venv/bin/forge3d"
"$FORGE3D" --version

echo "== CLI fora do repositorio, com dados do pacote =="
mkdir -p "$RAIZ/fora"
cp examples/lote_01.yaml "$RAIZ/fora/lote.yaml"
# o exemplo aponta para ~/.local/state: redireciona para o estado isolado deste teste
sed -i "s|^destino_exportacao:.*|destino_exportacao: $RAIZ/state/forge3d/saida/lote_01|" "$RAIZ/fora/lote.yaml"
cd "$RAIZ/fora"
"$FORGE3D" audit-licenses --json > "$RAIZ/sbom.json"
if [ -n "${FORGE3D_TEST_ZIP:-}" ]; then
    "$FORGE3D" audit-licenses --zip "$FORGE3D_TEST_ZIP" --finalidade game-ready --json > "$RAIZ/offline.json"
    grep -q '"exit": 0' "$RAIZ/offline.json"
    echo "WHEEL_ZIP_OK"
fi
"$FORGE3D" validate lote.yaml
"$FORGE3D" migrate lote.yaml --json | grep -q '"para": "forge3d/spec@7"'
"$FORGE3D" plan lote.yaml --json > "$RAIZ/plan.json"
grep -q '"tarefas"' "$RAIZ/plan.json"

# Verifica o rasterizador instalado fora da árvore com a venv técnica opcional.
if [ -n "${FORGE3D_VENV_TRELLIS2:-}" ]; then
    DADOS=$("$RAIZ/venv/bin/python" -I -c 'from forge3d.paths import raiz_dados; print(raiz_dados())')
    HOME="$RAIZ/home" "$FORGE3D_VENV_TRELLIS2/bin/python" -I - "$DADOS/tools" "$FORGE3D_TRELLIS2_REPO" <<'WHEEL'
import sys
from pathlib import Path
pasta = Path(sys.argv[1]).resolve()
sys.path.insert(0,str(pasta))
import trellis_runtime
trellis_runtime.validar(Path(sys.argv[2]))
import raster_uv
assert Path(raster_uv.__file__).resolve() == pasta/"raster_uv.py"
m, xyz = raster_uv.rasterizar([[0,0],[1,0],[0,1]], [[0,0,0],[1,0,0],[0,1,0]], [[0,1,2]], 4)
assert m[0,0] and xyz[0,0,0] == .125
print("WHEEL_UV_OK",trellis_runtime._hash(pasta/"raster_uv.py"))
WHEEL
fi

echo "CI_DIST_OK"
