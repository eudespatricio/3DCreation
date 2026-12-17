# Contratos — spec, manifesto, CLI

> Esta é a **fronteira** com os projetos de jogo. Mudança aqui quebra pipe de terceiro; por isso é
> versionada e nunca silenciosa (D20). Fonte de verdade executável: `schemas/*.json`.

## 1. Regras gerais

| Regra | Definição |
|---|---|
| Versionamento | `schema: forge3d/<tipo>@<major>`. Campo novo **opcional** → mesma major. Rename, remoção, mudança de tipo/semântica → major novo |
| stdout | **um único objeto JSON** com `--json`; caso contrário, texto humano. Nunca mistura |
| stderr | log humano, progresso, stack trace. **Nunca** consumido por pipe automático |
| Exit code | estável (§5). Ramificação de pipe acontece por exit code + `FORGE-E-*`, nunca por regex de mensagem |
| Caminhos | absolutos ou relativos ao arquivo de lote. `/mnt/*` e UNC são **recusados** (I12) |
| Encoding | UTF-8, LF. JSON de saída com chaves ordenadas e sem espaços variáveis (hash estável) |
| Relógio | `created_at` em UTC ISO-8601; nunca entra na chave de cache |

## 2. `spec@1`..`spec@7` — a entrada

Exemplo canônico: [`../examples/lote_01.yaml`](../examples/lote_01.yaml). O kit P3-D usa
[`../examples/lote_03_kit.yaml`](../examples/lote_03_kit.yaml) (`spec@2`), criaturas/montarias v0.7
usam [`../examples/lote_12_creatures_mounts.yaml`](../examples/lote_12_creatures_mounts.yaml) (`spec@5`),
cenas calibradas a 80 % AA usam [`../examples/lote_13_scene_budget_aa.yaml`](../examples/lote_13_scene_budget_aa.yaml) (`spec@6`),
e lotes com animação externa MoCap/BVH usam [`../examples/lote_16_mocap.yaml`](../examples/lote_16_mocap.yaml) (`spec@7`).

Cada revisão é superset aditivo da anterior (`spec@7` é o contrato corrente; `@1`–`@6` continuam
aceitos na leitura e o validador seleciona o schema pelo campo `schema`): `spec@2` adiciona `parte`,
`spec@3` adiciona `modular`, `spec@4` adiciona `estilo` por item, `retopologia`, `quadriflow_faces` e
`modo_rig_roblox`, `spec@5` adiciona criaturas/montarias (`criatura_quadrupede`, `criatura_alada`,
`montaria`), novas partes (`mochila`, `orbe`, `sela`, `asas`), `material_procedural`,
`suavizacao_normais`, `provider_conceito`, `clipes` e `sockets`, `spec@6` adiciona `orcamento_cena`
(Gate G11), `roblox_render`, `detalhe_alto` (Cycles High→Low), `pbr_zonas`, `smart_fit`, `alpha_cards`,
`quantidade_cena`, `render_fidelity_roblox`, qualidade `ultra` e o rig `godot-humanoid-aa@1` (56 ossos),
e **`spec@7`** estende `animacoes[]` para suportar clipes externos `bvh` e `motion_clip` (`origem`, `sha256`, `in_place`, `faixa_s`, `licenca`) com retargeting determinístico em CPU (D145).

### Raiz

| Campo | Tipo | Obrig. | Regra |
|---|---|---|---|
| `schema` | string | sim | `forge3d/spec@1` \| `spec@2` \| `spec@3` \| `spec@4` \| `spec@5` \| `spec@6` \| `spec@7` |
| `projeto` | string | sim | slug `^[a-z][a-z0-9_-]*$` |
| `perfil` | string | sim | `godot4` \| `godot4-aa` \| `roblox-r15` \| `roblox-aa-80` \| caminho para YAML de perfil |
| `destino_exportacao` | string | sim | sob allowlist (D23); `~` é expandido; recusa `/mnt/*` e UNC |
| `estilo_global` | string | não | `blocky_voxel` \| `lowpoly_lit` \| `stylized_pbr`. Default vem do perfil |
| `paleta` | string[] | não | 1–16 cores `#rrggbb`; usada pela rota `blocky` |
| `orcamento_cena` | objeto | não | `@6`: `{triangulos_max, draw_calls_max, vram_mb_max}` (default 80 % AA: `400000`, `400`, `200`) |
| `roblox_render` | objeto | não | `@6`: `{lighting_technology, render_fidelity_padrao, surface_appearance, strip_embedded_textures_glb}` |
| `politica` | objeto | não | `falha` (`continuar`\|`abortar`), `custo_max_min` (int), `seed_base` (int) |
| `lote` | objeto[] | sim | 1..1000 itens |

**Aliases legados aceitos** (com aviso `FORGE-W-ALIAS`, D19):
`minecraft_bedrock` → `blocky_voxel` · `low_poly_pixel_lit` → `lowpoly_lit` · `stylized_pbr` → igual.
A normalização acontece **antes** da validação: o schema só aceita o valor canônico, então o alias
nunca aparece em manifesto publicado (I14).

### Item do lote

| Campo | Tipo | Obrig. | Regra |
|---|---|---|---|
| `id` | string | sim | `^[a-z][a-z0-9_]*(\.[a-z0-9_]+){1,4}$`, único, **estável** (mudar `id` = asset novo) |
| `tipo` | string | sim | `prop_estatico` \| `prop_equipavel` \| `personagem_humanoide` \| `criatura` \| `criatura_quadrupede` \| `criatura_alada` \| `montaria` \| `modulo_cenario` \| `textura` \| `mapa_setor` |
| `rota` | string | não | `blocky` \| `import` \| `mesh` \| `modular`. Default derivado de `estilo_global` |
| `prompt` | string | cond. | obrigatório em `blocky`/`mesh`; ≤ 2.000 caracteres |
| `altura_metros` | number | cond. | obrigatório exceto `textura`/`mapa_setor`; faixa `0.05–10.0` |
| `pivot` | string | não | `empunhadura` \| `base` \| `centro` \| `origem` \| `topo`; resolvido por regra no perfil |
| `limite_triangulos` | integer | não | `50–50.000`; default por `tipo` no perfil |
| `material` | string | não | `opaque` \| `alpha_clip` \| `transparent` \| `pbr`; default `opaque` |
| `material_procedural` | string | não | `@5`: `pele_humana` \| `escamas_dragao` \| `aco_forjado` \| `ouro_ornamentado` \| `couro_gasto` \| `cristal_arcano` \| `pedra_musgo` \| `tecido_nobre` \| `madeira_ancestral` \| `energia_espectral` |
| `suavizacao_normais` | objeto | não | `@5`: `{modo, angulo_graus, weighted_normals, corrective_smooth, soldar_componentes_organicos}` |
| `provider_conceito` | string | não | `@5`: `auto` \| `sd15` \| `gemini` \| `higgsfield` |
| `referencia_estilo` | string | não | `@6` (D113, 18/11/2026): PNG/JPG de referência de estilo para o concept via Gemini; exige rota `mesh` e provider `gemini`/`auto` (B23) |
| `colisao` | string | não | `none` \| `box` \| `convex` \| `ucx`; default do perfil por `tipo` |
| `lod` | integer[] | não | percentuais **decrescentes**, começando em `100`; default `[100]` |
| `seed` | integer | cond. | **obrigatório** em `rota: mesh`; opcional nas demais |
| `auto_rig` | boolean | não | default `false`; exige `tipo` humanoide/criatura/montaria |
| `esqueleto` | string | não | `godot-humanoid@1` \| `godot-humanoid-aa@1` \| `r15@1` \| `quadruped@1` \| `winged_mount@1`; default do perfil por `tipo` |
| `animacoes_base` | string[] | não | clipes procedurais embutidos no `.glb` (até 8; D66/G10); exige `auto_rig: true` |
| `animacoes` | objeto[] | não | `@7`: clipes declarativos `{nome, formato: keyframe\|glb_clip\|bvh\|motion_clip, alvo?, loop?, origem?, sha256?, in_place?, faixa_s?, licenca?}`; `bvh`/`motion_clip` exigem `origem` em ext4 (I12), `licenca` comercial (I7/D18) e `sha256` sob isolamento estrito (B22) |
| `clipes` | string[] | não | `@5`+: subconjunto dos 17 clipes procedurais biomecânicos (`idle`, `walk`, `run`, `jump`, `attack`, `slash_combo`, `cast`, `block`, `hit`, `death`, `ride_idle`, `ride_fly`, `gallop`, `wing_flap`, `glide`, `bite`, `roar`) |
| `sockets` | string[] | não | `@5`+: `Hand.R`, `Hand.L`, `Back`, `Head`, `Shoulder.L`, `Shoulder.R`, `MountSeat` |
| `detalhe_alto` | objeto | não | `@6`: `{ativo, subdiv_niveis, chanfro_bevel_m, crease_angulo_graus, ao_cavidade_forca}` (bake Cycles High→Low) |
| `pbr_zonas` | objeto[] | não | `@6`: zonas `{nome, cor_hex?, uv_faixa?, preset, cor_tinta?, roughness_escala?, metallic_override?, normal_forca?}` |
| `smart_fit` | objeto | não | `@6`: `{encaixar_contato?, folga_m?, conformar_superficie?, recorte_oculto?, auto_grip?}` (BVH/Laplacian/PCA) |
| `alpha_cards` | boolean | não | `@6`: permite bordas abertas (`n == 1`) de folhagem/cards em G1 mantendo `arestas_t == 0` |
| `quantidade_cena` | integer | não | `@6`: instâncias simultâneas previstas na cena (`0..500`, default `1`) para o Gate G11 |
| `render_fidelity_roblox` | string | não | `@6`: `Precise` \| `Automatic` \| `Performance` |
| `origem` | string | cond. | obrigatório em `rota: import`; na `mesh` é a imagem de concept (PNG/JPEG/WebP) |
| `parte` | string | não | `corpo` \| `capa` \| `arma` \| `cabelo` \| `elmo` \| `ombreiras` \| `peitoral` \| `luvas` \| `calcas` \| `botas` \| `escudo` \| `mochila` \| `orbe` \| `sela` \| `asas` (`blocky` ou `mesh`, B11–B13) |
| `tags` | string[] | não | `^[a-z0-9][a-z0-9_-]*$`, ≤ 8, sem nome de franquia (I14) |

### Regras de negócio (além do schema)

| # | Regra | Violação |
|---|---|---|
| B1 | `id` único no lote | erro |
| B2 | `seed` obrigatório em `mesh` | erro `FORGE-E-SPEC` |
| B3 | `origem` existe e extensão suportada em `import` | erro |
| B4 | `lod[0] == 100` e estritamente decrescente | erro |
| B5 | `limite_triangulos` coerente com a rota (`blocky` ≤ 5.000) | aviso se acima, erro se > 50.000 |
| B6 | `auto_rig` só em `personagem_humanoide`/`criatura` | erro |
| B7 | `destino_exportacao` sob allowlist e em filesystem local | erro `FORGE-E-DESTINO` |
| B8 | `paleta` ≤ 16 cores, todas `#rrggbb` | erro |
| B9 | `prompt` não vazio quando exigido | erro |
| B10 | Esqueleto declarado existe no perfil | erro |
| B11 | `parte` só existe em `blocky` ou `mesh` | erro (schema `spec@2`+) |
| B12 | `parte` de vestuário/armadura exige `personagem_humanoide`; `arma`/`escudo` exige `prop_equipavel` | erro |
| B13 | `parte: capa` e acessórios rígidos exigem `auto_rig: false` (salvo `skinned: true` em armadura) | erro |

## 3. `manifest@1`..`manifest@8` — a saída

Viaja **junto** do asset, no destino. É o que permite o jogo validar sem ter o Forge3D instalado.
`@2` acrescenta `unidades_export` (D62), `@3` acrescenta `animacoes` (D67), `@4` acrescenta papéis
`orm`/`roughness`/`metallic`/`manifesto` e metadados PBR/QC V2, `@5` acrescenta `orientacao_export`,
`sockets` locais de osso, `sombreamento` e rigs de criaturas/montarias, `@6` acrescenta rig
`godot-humanoid-aa@1` 56 ossos, `detalhe_alto`, `pbr_zonas`, `smart_fit`, `alpha_cards`,
`roblox_render` e Gate G11, `@7` acrescenta papel `partes_combinadas`, `rig.partes_combinadas`,
`partes[].centro_bbox` e Gate formal **G16** em `qc.gates` (D134), e **`@8` é o contrato corrente**
(D145: `animacoes[]` com `loop`, `origem_animacao` ∈ `procedural|keyframe|glb_clip|bvh|motion_clip` e `maxItems: 64`); `@1`–`@7` continuam aceitos na leitura.

| Campo | Tipo | Conteúdo |
|---|---|---|
| `schema` | string | `forge3d/manifest@1`..`@7` (legados) · `@8` (corrente) |
| `asset_id` / `projeto` / `perfil` / `rota` | string | identidade, alvo e técnica de geração |
| `tags` | string[] | rótulos do item; consultáveis por `forge3d query --tag` |
| `spec_hash` | string | `sha256:` do spec canônico que originou o asset |
| `pipeline_version` | string | versão do Forge3D (git describe) — entra na chave de cache |
| `determinism` | string | `D1` \| `D2` \| `D3` |
| `providers` | objeto | `geometry` e `texture`: `{name, version, license, seed}` |
| `geometry` | objeto | `triangulos`, `vertices`, `bbox_m[3]` (**sempre em metros**), `materiais`, `tangentes?`, `uv_lightmap?` |
| `unidades_export` | objeto | `@2`+: `{metros_por_unidade, escala_saida}` — a unidade do arquivo |
| `orientacao_export` | objeto | `@5`+: `{frente_gltf, cima_gltf, direita_gltf, det_matriz}` (`-Z`, `+Y`, `+X`, `1`) |
| `sockets` | objeto[] | `@5`+: `{nome, osso, posicao_local, rotacao_quat_wxyz, frente_local}` |
| `sombreamento` | objeto | `@5`+: `{smooth_normals, angulo_graus, weighted_normals, quadriflow_aplicado}` |
| `animacoes` | objeto[] | `@3`+: `{nome, duracao_s, ossos, loop?, origem_animacao?}` (`@8`: `loop` bool, `origem_animacao`, `maxItems: 64`) — clipes embutidos no glb |
| `rig` | objeto\|null | `{esqueleto, ossos, modo_rig_roblox?, modo?, partes_combinadas?, ancoras?}` (`godot-humanoid@1`, `godot-humanoid-aa@1`, `r15@1`, `quadruped@1`, `winged_mount@1`; `@7`: `partes_combinadas` aponta o GLB combinado R15) |
| `anexo` | objeto\|null | `{parte, osso, attachment_roblox, skinned?}` — peças modulares e armaduras (D88) |
| `partes` | objeto[] | `{nome, papel?, junta?, pivo?, ancora?, centro_bbox?, bbox?, triangulos?, arquivo?}` (`@7` inclui `centro_bbox[3]` por parte R15) |
| `lod` | objeto[] | `{nivel, triangulos, arquivo}` |
| `colisao` | objeto | `{tipo, partes, arquivo}` |
| `files` | objeto[] | `{caminho, papel, sha256, bytes}` — `papel` ∈ `mesh\|textura\|normal\|orm\|roughness\|metallic\|colisor\|lod\|animacao\|manifesto\|concept\|parte\|partes_combinadas` |
| `qc` | objeto | `{aprovado, gates: [{id, status, medido, limite}]}` (`G1`–`G16` no `@7`) |
| `licenca` | objeto | `{modelo, uso_comercial, notice}` registra o gate do provider. A autorização da entrega depende também de finalidade, recibo separado e NOTICE em [D151](validacao-0.9.21.md). |
| `origem_spec` | objeto | `{arquivo, hash}` |
| `run_id` / `created_at` | string | rastreabilidade (UTC) |

Schema completo: [`../schemas/manifest.v1.schema.json`](../schemas/manifest.v1.schema.json) ·
[`../schemas/manifest.v2.schema.json`](../schemas/manifest.v2.schema.json) ·
[`../schemas/manifest.v3.schema.json`](../schemas/manifest.v3.schema.json) ·
[`../schemas/manifest.v4.schema.json`](../schemas/manifest.v4.schema.json) ·
[`../schemas/manifest.v5.schema.json`](../schemas/manifest.v5.schema.json) ·
[`../schemas/manifest.v6.schema.json`](../schemas/manifest.v6.schema.json) ·
[`../schemas/manifest.v7.schema.json`](../schemas/manifest.v7.schema.json) ·
[`../schemas/manifest.v8.schema.json`](../schemas/manifest.v8.schema.json);
exemplos: [`../examples/manifest.exemplo.json`](../examples/manifest.exemplo.json),
[`../examples/manifest.exemplo.v2.json`](../examples/manifest.exemplo.v2.json),
[`../examples/manifest.exemplo.v6.json`](../examples/manifest.exemplo.v6.json),
[`../examples/manifest.exemplo.v7.json`](../examples/manifest.exemplo.v7.json) e
[`../examples/manifest.exemplo.v8.json`](../examples/manifest.exemplo.v8.json).

### 3.1 `unidades_export` (manifest@2, D62)

`geometry.bbox_m` continua em **metros**; `unidades_export` diz em que unidade o **arquivo** está:

| Campo | Significado | `godot4` | `roblox-r15` |
|---|---|---|---|
| `metros_por_unidade` | quantos metros vale 1 unidade do glb | `1.0` | `0.28` |
| `escala_saida` | fator aplicado sobre a medida em metros | `1.0` | `3.5714` |

Com o `roblox-r15` o `glb` sai em **studs** porque o importador do Studio lê 1 unidade glTF = 1 stud
(U1). Medido em 11/11/2026 no R15: glb `2,70855 × 6,60709 × 1,519631` studs para
`bbox_m = [0,7584; 1,85; 0,4255]` m, e o `Size` do package no Studio ficou `2,7086 × 6,6071 × 1,5196`
— glb e package coincidem.

Regras que o `verify` aplica:

- `manifest@1` é lido com `escala_saida = 1.0` (o arquivo dele está em metros) — destino antigo não
  quebra;
- `manifest@2` **exige** `unidades_export` (o schema reprova sem ele);
- `escala_saida × metros_por_unidade` tem que dar `1` (tolerância `1e-3`, do arredondamento do perfil);
- `escala_saida` declarada tem que ser a do perfil atual — se o perfil mudou, o asset é republicado.

### 3.2 `animacoes` (manifest@3, D66/D67)

O clipe base viaja **dentro do glb**; o manifesto declara o que existe para o consumidor não precisar
abrir o arquivo. Medido em 11/11/2026:

```json
"animacoes": [
  {"nome": "idle", "duracao_s": 2.042,
   "ossos": ["Head", "LeftUpperArm", "LowerTorso", "RightUpperArm", "UpperTorso"]}
]
```

- o G10 exige que todo clipe pedido em `animacoes_base`/`clipes`/`animacoes` exista, dure mais de 0,2 s e **mova** pelo
  menos um osso do rig (não basta o canal existir — o export amostra todos os ossos);
- o `verify` reexecuta o G10 com a lista de clipes e `loop` do manifesto (`@8` preserva `loop` e `origem_animacao`, até `64` clipes);
- `manifest@1`/`@2` continuam válidos sem o campo; quem lê `@8` pode confiar em `loop` e `origem_animacao` (consumidos também pelos sidecars `.glb.import` do Godot 4 e pelo Gate G14 do Roblox).

### 3.3 `motion_clip@1` — clipe intermediário canônico de MoCap (D145)

Schema: [`../schemas/motion_clip.v1.schema.json`](../schemas/motion_clip.v1.schema.json); exemplo:
[`../examples/clip_walk.motion.json`](../examples/clip_walk.motion.json). Desacopla captura/importação
offline (`forge3d capture-anim` / `forge3d import-anim`) do retargeting determinístico em CPU (`forge3d run`):

- Referencial fixo `espaco_coordenadas`: `{up: "+Z", frente: "+Y", direita: "+X", mao: "right"}` e `pose_rest_referencia` (`apose_45` \| `tpose` \| `natural_14` \| `custom`).
- Amostras `frames[]`: `{t_s, rotacoes_quat_wxyz, deslocamento_raiz_m, confianca?, contato_pe?}` + metadados `fps`, `duracao_s`, `loop`, `in_place`, `ossos_semanticos`, `confianca` e `proveniencia` (`origem_sha256`, `extrator`, `faixa_s?`, `licenca`).
- Comandos dedicados:
  - `forge3d capture-anim <video> --extrator mediapipe --out <clip.motion.json> [--nome] [--fps] [--faixa] [--in-place|--no-in-place] [--loop|--no-loop] [--device auto|cpu|gpu] [--suavizar|--no-suavizar] [--json]`
  - `forge3d import-anim <origem> --out <saida> [--formato auto|bvh|motion_clip] [--perfil] [--alvo <rig.glb>] [--nome] [--faixa] [--in-place|--no-in-place] [--loop|--no-loop] [--licenca] [--suavizar] [--modo-rig motor6d|bone] [--manifesto <man.json>] [--json]`

## 4. Saída do CLI (`--json`)

```json
{
  "schema": "forge3d/report@1",
  "comando": "run",
  "run_id": "01JB0X8K2Q",
  "exit": 7,
  "resumo": {
    "total": 3, "publicados": 2, "reprovados": 0, "bloqueados": 1,
    "falhas": 0, "cache_hits": 1, "trabalho_executado": 2, "duracao_s": 12.4
  },
  "itens": [
    {
      "id": "weapon.sword.fire.01",
      "estado": "publicado",
      "rota": "blocky",
      "determinism": "D1",
      "qc": "aprovado",
      "artefatos": [{"caminho": "weapon.sword.fire.01.glb", "sha256": "sha256:ab…"}]
    },
    {
      "id": "mob.skeleton.guard",
      "estado": "bloqueado",
      "rota": "mesh",
      "codigo": "FORGE-E-RECURSO",
      "razao": "VRAM livre 812 MiB < 6144 MiB exigidos pelo provider sf3d"
    }
  ],
  "artifacts": [
    {"id": "weapon.sword.fire.01", "caminho": "weapon.sword.fire.01.glb", "sha256": "sha256:ab…"}
  ]
}
```

`estado` ∈ `publicado` · `aprovado_nao_publicado` · `reprovado` · `bloqueado` · `falhou` · `cache_hit`.

**`verify --only`** recorta o escopo sem mudar o exit code: `manifesto` (proveniência, acrescenta
`faltando[]` e não abre o glb), `hash` (QC aprovado + sha256 dos arquivos), `escala`/`pivo` (reexecuta
o G2 e devolve `escala.delta_pct` / `pivo.delta_mm`) e `gates` (G1–G10). Aspecto desconhecido sai `2`
com `FORGE-E-SPEC`. Sem `--only`, o comportamento é o completo.

## 5. Exit codes

| Código | Significado | O pipe deve |
|---|---|---|
| `0` | tudo publicado (ou tudo cache-hit) | seguir |
| `2` | entrada inválida: spec, destino, caminho, allowlist | **falhar o build**, corrigir spec |
| `3` | QC reprovou ou manifesto inválido | falhar o build, abrir relatório |
| `4` | ambiente: blender ausente/versão, perfil, schema, disco | falhar o build, rodar `doctor` |
| `5` | provider falhou ou licença não permite | decidir: retry ou remover item |
| `6` | recurso ocupado/insuficiente (GPU, lock) | **retry depois**, não é bug |
| `7` | parcial: parte publicada, parte bloqueada/falhou | tratar como sucesso com pendência |

Quando **nada** foi publicado, vale a causa mais grave (`4 > 2 > 6 > 5 > 3`). Quando **algo** foi
publicado e algo falhou ou ficou bloqueado, o lote é **parcial**: `7`. `0` só quando todo item
publicou ou veio do cache.

## 6. Códigos de erro e aviso

| Código | Quando | Exit |
|---|---|---|
| `FORGE-E-SPEC` | schema ou regra de negócio violada | 2 |
| `FORGE-E-DESTINO` | destino fora da allowlist | 2 |
| `FORGE-E-PATH` | caminho em `/mnt/*`, UNC ou fora do escopo | 2 |
| `FORGE-E-AMBIENTE` | blender, perfil, schema ou disco inválido | 4 |
| `FORGE-E-PROVIDER` | provider não instalado/registrado | 5 |
| `FORGE-E-PROVIDER-RUN` | provider falhou durante geração | 5 |
| `FORGE-E-LICENCA` | modelo sem permissão de uso comercial | 5 |
| `FORGE-E-RECURSO` | VRAM, lock, disco, timeout de recurso | 6 |
| `FORGE-E-BPY` | falha no script Blender (2 tentativas) | 5 |
| `FORGE-E-QC` | gate G1–G10 reprovado | 3 |
| `FORGE-E-QC-SCENE` | gate G11 (`orcamento_cena`: triângulos, draw calls ou VRAM da cena) reprovado | 3 |
| `FORGE-E-UPLOAD` | upload Open Cloud recusado/falhou (key, creator, HTTP) | 5 |
| `FORGE-E-MANIFEST` | manifesto ausente, inválido ou hash divergente | 3 |
| `FORGE-E-INTERNO` | bug do Forge3D | 4 |
| `FORGE-W-ALIAS` | alias legado de estilo usado | — |
| `FORGE-W-ANIM` | `animacoes_base` com clipe sem gerador nesta fase | — |
| `FORGE-W-LOD` | LOD de `blocky` abaixo de 50% (perde a silhueta, medido em GAP-013) | — |
| `FORGE-W-QC` | reservado: gate em `warn` **não emite código** hoje (só `falhou` vira `FORGE-E-QC`) | — |

### spec@3 — bloco `modular` (D75)

Aditivo sobre `spec@2`: um item com `rota: modular` declara

```yaml
modular:
  grade: [2, 2]                                  # colunas x linhas, em setores
  modulos: [corredor, sala, curva]               # catálogo sorteável pelo WFC
  setor: [0, 0]                                  # setor exportado por este item (default 0,0)
  tamanho_modulo: 4.0                            # lado em metros (default 4,0)
```

Regras: `B15` — `modular` só existe na rota `modular`, e a rota `modular` exige o bloco com `grade`;
`B16` — `setor` dentro da grade; `B17` — nomes de módulo do catálogo (`corredor`, `sala`, `curva`);
`B2` vale para `modular` também (seed vem de `politica.seed_base` quando ausente). `altura_metros`
default **2,4 m** (pé-direito) quando a rota é `modular` e o item não declara.

### spec@4 — retopologia, rig Roblox e estilo por item (D89)

Aditivo sobre `spec@3`: `estilo` (`blocky_voxel` \| `lowpoly_lit` \| `stylized_pbr`) por item,
`retopologia` (`padrao` \| `quadriflow` \| `decimate`), `quadriflow_faces` (`250..50000`) e
`modo_rig_roblox` (`motor6d` \| `bone`).

### spec@5 — normais suaves, PBR 3D procedural, criaturas/montarias e sockets (D94–D98)

Aditivo sobre `spec@4`: tipos `criatura_quadrupede`, `criatura_alada` e `montaria`, partes
`mochila`/`orbe`/`sela`/`asas`, `material_procedural` (10 presets PBR 3D em coordenadas `OBJECT`),
`suavizacao_normais` (65° orgânico / 38° hard-surface + `soldar_componentes_organicos`),
`provider_conceito` (`auto`/`sd15`/`gemini`/`higgsfield`), `clipes` (17 clipes 24fps C1) e `sockets`
locais de osso (`Hand.R`, `Hand.L`, `Back`, `Head`, `Shoulder.L`, `Shoulder.R`, `MountSeat`).

### spec@6 — orçamento de cena AA 80 % (G11), `detalhe_alto`, `pbr_zonas`, `smart_fit` e rig 56 ossos (D103–D106)

Aditivo sobre `spec@5`: perfis `godot4-aa` (`godot-humanoid-aa@1`, 56 ossos) e `roblox-aa-80` (16k tris/parte,
16 MB GLB), `orcamento_cena` no topo (`triangulos_max`, `draw_calls_max`, `vram_mb_max` auditados antes da
publicação pelo Gate G11 e estimáveis via `forge3d plan <lote> --scene-budget`), `roblox_render` (`Future`,
`Precise`, `strip_embedded_textures_glb`), `detalhe_alto` (bake Cycles High→Low com chanfro `use_clamp_overlap`
e AO de cavidade), `pbr_zonas` (múltiplos presets PBR num único material/SurfaceAppearance), `smart_fit`
(encaixe BVH com folga `0,0015 m`, conformação Laplaciana, recorte oculto e `auto_grip` PCA), `alpha_cards` e
`quantidade_cena`. `forge3d migrate <lote>` reescreve `schema:` até `forge3d/spec@7` mantendo comentários e
validando o resultado sem inventar valores.

### spec@7 — animações MoCap externas (`bvh` / `motion_clip`) e `manifest@8` (D145)

Aditivo sobre `spec@6`: `animacoes[]` aceita `formato: bvh | motion_clip` (além de `keyframe`/`glb_clip`),
`origem` em ext4 (I12), `sha256` obrigatório sob isolamento estrito (B22), `in_place`, `faixa_s: [ini, fim]`
e `licenca` comercial (SPDX ou `{modelo, uso_comercial, notice?}`, bloqueando extratores restritos via `FORGE-E-LICENCA`).
O `sha256` da origem e os parâmetros de recorte/loop entram na chave de cache (`D6`). A saída publica
`manifest@8` com `animacoes[].loop`, `animacoes[].origem_animacao` e `maxItems: 64`.

## 7. Compatibilidade

- **Neste projeto, mudança de schema sempre sobe a versão**, mesmo aditiva: é a regra do operador
  (10/11/2026). `spec@2` é o exemplo — `parte` é opcional, mas `spec@1` fica congelado e continua
  validando.
- **Aditivo** (campo opcional novo, valor novo em enum com default): mantém `@1` fora do caso acima.
- **Quebra** (renomear, tornar obrigatório, mudar unidade, mudar default): `@2`, com o `@1` congelado
  por uma major.
- **`forge3d migrate <lote>`** é o caminho de subida: reescreve só a linha `schema:` (e canonicaliza
  `estilo_global` legado), preservando comentários e ordem, e **valida** o resultado com o mesmo
  `spec.preparar` do `validate`. Não inventa valor: lote que o contrato alvo recusa sai `2` com
  `FORGE-E-SPEC`, sem arquivo escrito. `--saida` grava cópia, `--em-lugar` sobrescreve o original
  (obrigatório para isso) e sem flag é dry-run. `--json` devolve `forge3d/report@1` com `mudancas`.
- O manifesto carrega a major do spec **com** a do manifesto: asset velho continua verificável.

## 8. Exemplo ilustrativo

[`../examples/manifest.exemplo.json`](../examples/manifest.exemplo.json) é um manifesto completo de
referência, com valores e hashes **ilustrativos**. Serve para três coisas: validar o schema, servir de
fixture de teste e mostrar ao consumidor do jogo exatamente o que ele recebe.


<a id="publicacao-recuperavel"></a>
### Publicação recuperável

A partir de 0.9.18, o orçamento efetivo de G11 considera os IDs mantidos e as versões candidatas,
com o menor teto aplicável dos perfis e manifestos. O plano continua sendo uma estimativa do lote.
Em falha parcial a limpeza é ignorada. Uma reprovação de cena impede a ativação do lote inteiro.
A contagem por SHA-256 de texturas é informativa. A estimativa de VRAM mantém cada entrada, inclusive
as embutidas. Os campos de diagnóstico são aditivos e os schemas de intercâmbio permanecem iguais.

O lock de destino cobre G11, preparação, cópias de segurança, troca e confirmação no índice.
O diário na mesma base SQLite determina se o próximo acesso coordenado restaura os arquivos anteriores
ou conclui o evento `publish` no ledger. Preserve a raiz de estado, o destino e as pastas ocultas durante
a recuperação. `verify` e `sync` usam o mesmo protocolo. Cada rename é atômico. Uma leitura externa
entre renames pode combinar versões de arquivos. Para obter um conjunto consistente, aguarde o fim
do comando e evite escritores concorrentes ou use `sync` com a mesma raiz de estado.
