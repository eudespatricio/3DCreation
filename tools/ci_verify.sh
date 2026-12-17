#!/usr/bin/env bash
# Portao de PR com pipeline real (P6): roda um lote minimo, publica num destino temporario
# autorizado e prova que o `verify` passa no destino integro e FALHA no adulterado.
#
# Precisa de Blender 5.2.x no PATH (I9). Nao precisa de GPU: rota blocky.
# Roda hermetico: cache, indice, allowlist e destino vivem em $TMPDIR.
set -euo pipefail
cd "$(dirname "$0")/.."

FORGE3D="${FORGE3D:-.venv/bin/forge3d}"
RAIZ="$(mktemp -d)"
trap 'rm -rf "$RAIZ"' EXIT
export XDG_CONFIG_HOME="$RAIZ/config"
export XDG_STATE_HOME="$RAIZ/state"
unset FORGE3D_HOME FORGE3D_CONFIG FORGE3D_JSON_OUT PYTHONPATH FORGE3D_ROOT 2>/dev/null || true
DESTINO="$RAIZ/saida"

run() { "$FORGE3D" "$@"; }

echo "== Blender 5.2.x no PATH (I9) =="
command -v blender > /dev/null || { echo "FALHA: Blender fora do PATH (I9)" >&2; exit 1; }
blender --version | head -1 | grep -q "^Blender 5\.2\." || {
    echo "FALHA: Blender nao e 5.2.x: $(blender --version | head -1)" >&2
    exit 1
}

mkdir -p "$RAIZ/lote"
cat > "$RAIZ/lote/minimo.yaml" <<YAML
schema: forge3d/spec@4
projeto: ci
perfil: godot4
destino_exportacao: $DESTINO
estilo_global: blocky_voxel
politica:
  falha: abortar
  custo_max_min: 5
lote:
  - id: ci.bloco.01
    tipo: prop_estatico
    rota: blocky
    prompt: bloco do portao de ci
    altura_metros: 0.5
    tags: [ci]
YAML

run allowlist add "$DESTINO" > /dev/null
run run "$RAIZ/lote/minimo.yaml" --json > "$RAIZ/run.json"

echo "== verify no destino integro =="
run verify "$DESTINO" | tee "$RAIZ/verify_ok.txt"
grep -q "0 problema" "$RAIZ/verify_ok.txt"

echo "== verify tem que morder: um byte trocado no glb =="
GLB="$(find "$DESTINO" -name '*.glb' ! -name '*_colisao.glb' -print -quit)"
[ -n "$GLB" ] || { echo "FALHA: nenhum .glb de malha no destino" >&2; exit 1; }
cp "$GLB" "$GLB.bak"
printf 'x' >> "$GLB"
set +e
run verify "$DESTINO" > "$RAIZ/verify_ruim.txt" 2>&1
rc=$?
set -e
if [ "$rc" -ne 3 ]; then
    echo "FALHA: verify no destino adulterado saiu $rc (contrato: 3)" >&2
    cat "$RAIZ/verify_ruim.txt" >&2
    exit 1
fi
grep -q "hash divergente" "$RAIZ/verify_ruim.txt" || {
    echo "FALHA: verify saiu 3 sem apontar hash divergente" >&2
    cat "$RAIZ/verify_ruim.txt" >&2
    exit 1
}
mv "$GLB.bak" "$GLB"

echo "== suite Blender sem GPU (inclui regressao de orientacao GAP-048) =="
PY="${PYTHON:-.venv/bin/python}"
(
    export HOME="$RAIZ/home" XDG_CONFIG_HOME="$RAIZ/conf-limpa" XDG_STATE_HOME="$RAIZ/estado-limpo"
    mkdir -p "$HOME"
    FORGE3D_EXIGIR_EXECUCAO=1 "$PY" -m pytest -m "blender and not gpu and not captura and not mpfb and not raster and not recursos" -ra
)

echo "== contratos GLB Godot game-ready (Pacote 3) =="
"$PY" - "$GLB" <<'PY'
import ast, json, pathlib, struct, sys

glb_path = pathlib.Path(sys.argv[1])
data = glb_path.read_bytes()
jlen = struct.unpack_from("<I", data, 12)[0]
gltf = json.loads(data[20 : 20 + jlen])

for mat in gltf.get("materials", []):
    assert mat.get("doubleSided", False) is False, f"doubleSided inesperado: {mat}"
nos_malha = [n.get("name") for n in gltf.get("nodes", []) if "mesh" in n]
assert nos_malha == ["ci.bloco.01"], f"nome de no inesperado: {nos_malha}"

tree = ast.parse(pathlib.Path("blender/postprocess.py").read_text(encoding="utf-8"))
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "desdobrar_uv")
assert abs(ast.literal_eval(fn.args.defaults[0]) - 0.004) < 1e-9
print("GLB_PACOTE3_OK", nos_malha)
PY

GODOT_BIN="${FORGE3D_GODOT:-$(command -v godot || true)}"
if [ -z "$GODOT_BIN" ] && [ -x "$HOME/.gemini/antigravity/bin/godot" ]; then
    GODOT_BIN="$HOME/.gemini/antigravity/bin/godot"
fi
if [ -z "$GODOT_BIN" ] && [ -x "$HOME/tools/godot/Godot_v4.3-stable_linux.x86_64" ]; then
    GODOT_BIN="$HOME/tools/godot/Godot_v4.3-stable_linux.x86_64"
fi
rodar_godot_check() {
    local log rc
    log="$(mktemp "${RAIZ:-/tmp}/godot_check.XXXXXX.log")"
    set +e
    "$GODOT_BIN" "$@" > "$log" 2>&1
    rc=$?
    set -e
    if [ "$rc" -ne 0 ] || grep -Eq 'SCRIPT ERROR|Parse Error|ERROR: [0-9]+ resources? still in use at exit' "$log"; then
        echo "FALHA: Godot headless check falhou (rc=$rc): $*" >&2
        cat "$log" >&2
        return 1
    fi
    cat "$log"
}

if [ -z "$GODOT_BIN" ]; then
    echo "FALHA: Godot ausente para a integração headless" >&2
    exit 1
else
    versao=$("$GODOT_BIN" --version)
    echo "== Godot headless check (addons/forge3d) $versao =="
    if [ -n "${FORGE3D_GODOT_ESPERADO:-}" ] && [[ "$versao" != "$FORGE3D_GODOT_ESPERADO".stable.* ]]; then
        echo "FALHA: versão divergente de $FORGE3D_GODOT_ESPERADO" >&2
        exit 1
    fi
    rodar_godot_check --headless --path tools/godot_project --check-only --quit --script "$(pwd)/addons/forge3d/plugin.gd"
    rodar_godot_check --headless --path tools/godot_project --check-only --quit --script "$(pwd)/addons/forge3d/post_import.gd"
    rodar_godot_check --headless --path tools/godot_project --check-only --quit --script "$(pwd)/addons/forge3d/post_import_lod_col.gd"
    rodar_godot_check --headless --path tools/godot_project --check-only --quit --script "$(pwd)/addons/forge3d/post_import_materials.gd"
    rodar_godot_check --headless --path tools/godot_project --check-only --quit --script "$(pwd)/addons/forge3d/post_import_sockets.gd"
    rodar_godot_check --headless --path tools/godot_project --check-only --quit --script "$(pwd)/addons/forge3d/post_import_textures.gd"
    rodar_godot_check --headless --path tools/godot_project --check-only --quit --script "$(pwd)/addons/forge3d/post_import_rig.gd"
    rodar_godot_check --headless --path tools/godot_project --check-only --quit --script "$(pwd)/addons/forge3d/scene_post_import_plugin.gd"
    rodar_godot_check --headless --path tools/godot_project --script "$(pwd)/tools/godot_post_import_check.gd" -- "$GLB"
    if [ -f "tools/godot_rig_axes_check.gd" ]; then
        DESTINO_RIG="$RAIZ/saida_rig"
        cat > "$RAIZ/lote/rig.yaml" <<YAML
schema: forge3d/spec@4
projeto: ci_rig
perfil: godot4
destino_exportacao: $DESTINO_RIG
estilo_global: blocky_voxel
politica:
  falha: abortar
  custo_max_min: 5
lote:
  - id: ci.rig.01
    tipo: personagem_humanoide
    rota: blocky
    prompt: sentinela blocky para portao ci
    altura_metros: 1.80
    limite_triangulos: 3000
    auto_rig: true
    esqueleto: godot-humanoid@1
    animacoes_base: [idle, jump]
    lod: [100]
    tags: [ci]
YAML
        run allowlist add "$DESTINO_RIG" > /dev/null
        run run "$RAIZ/lote/rig.yaml" --json > "$RAIZ/run_rig.json"
        RIG_GLB="$(find "$DESTINO_RIG" -name '*.glb' ! -name '*_colisao.glb' -print -quit)"
        [ -n "$RIG_GLB" ] || { echo "FALHA: nenhum .glb rigged gerado" >&2; exit 1; }
        rodar_godot_check --headless --path tools/godot_project --script "$(pwd)/tools/godot_rig_axes_check.gd" -- "$RIG_GLB"
    fi
fi

echo "CI_VERIFY_OK"
