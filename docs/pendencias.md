# Pendências e correções que demandam atenção

> Regra: item sem critério de aceitação não entra aqui — vira conversa.
> Prioridade: **A** = destrava a fase seguinte · **B** = correção que já morde · **C** = dívida aceitável.

Última revisão: 11/11/2026 (P2 fechada com `manifest@2`/D62; suíte 99 + 1 GPU; CI 84; R15 medido no Studio).

## 1. Bloqueiam a próxima fase (P4/P5)

Nada bloqueando: a P2 fechou em 11/11/2026 (ver §4). A próxima fase é P5 (animação/retarget), que
depende de decisão do operador, não de correção.

## 2. Correções que já mordem

Nenhuma pendente: a C12 fechou em 11/11/2026 (ver §4).

## 3. Decisões que precisam do operador

Nada pendente: Q1 fechou em **D72** (`forge3d` fica) e Q7 em **D73** (LFS no repo do jogo).

## 4. Fechado nesta janela (não reabrir)

- **Q1/D72 e Q7/D73** em 11/11/2026: o produto continua `forge3d` (a marca, se houver, na vitrine) e
  os assets dos jogos vão para **Git LFS** (`*.glb`, `*.png`, `*.rbxm/rbxmx`, `*.blend`, `*.fbx`,
  áudio, fontes) antes do primeiro asset real. Ação do operador no projeto Godot consumidor (155 MB
  de assets no `.git`, sem `.gitattributes`): decidir se migra a história ou aplica LFS daqui pra
  frente — o projeto Roblox já está em LFS. O `pyproject.toml` foi sincronizado em 0.3.x e
  `tools/conformidade.py` acusa divergência entre `pyproject` e `__init__`.

- **P4 — portão cumprido** em 11/11/2026 (D77): `spec@3` com bloco `modular` (D75), WFC próprio
  (D74), catálogo de 7 módulos e grade 5x2 = 10 setores (24–48 tris cada, 1 mesh/1 material, colisão
  `ucx` por peça com 2–4 hulls). `verify` 0 problemas nos 8 destinos. A parede cheia do lado fechado
  fechou em 11/11/2026 (GAP-047/D79): vão inteiro, sem boolean, G1 em 0.
- **P6 — produto fechada** em 11/11/2026 (D80/D81): `forge3d migrate` (textual, sem inventar valor),
  `verify` no CI de PR com Blender 5.2.5 LTS conferido por sha256 e distribuição provada por
  `tools/ci_dist.sh` (wheel → venv limpo → CLI fora do repo). `query` ganhou teste de índice e
  filtros no CI.
- **Republicar `kit_mesh/arma.02`** quando a VRAM folgar: o lote ficou 1 bloqueado
  (`VRAM livre 3278 MiB < 3500`) e aquele manifesto ficou na versão anterior; `verify` não acusa.
- **P5 — LOD (GAP-013/GAP-046)** em 11/11/2026: critério de silhueta medido (IoU global, faixa
  vertical e bbox) em `tools/lod_qualidade.py`. O LOD do blocky foi reprovado (decimate vira espinho;
  ilha perde antebraço) e os exemplos passam a não pedir LOD de blocky; o LOD de malha gerada passa no
  prop (bule a 50%: 0,993/0,994, faixa 0,948) e no personagem `corpo.02` (0,980/0,987, faixa 0,971).
- **Publish limpa órfão**: arquivo do manifesto anterior que o novo não lista é removido do destino
  (o `_LOD2.glb` do android ficou para trás).
- **P5-B — clipe no Roblox** em 11/11/2026: `KeyframeSequence` no `.rbxlx` (D69), `.rbxmx` e
  `upload-animation` (Open Cloud aceita `Animation`), asset **116049702979137** com `Priority=Core`
  tocando no rig Motor6D no client do Play mode (**Head 0,0949 / 0,0662 studs**). O que destravou foi
  a prioridade, não o nome da pose.
- **P5-A — animação base** em 11/11/2026: clipe `idle` procedural de 2,042 s, retarget semântico nos
  dois esqueletos (D66), `manifest@3` com `animacoes` (D67) e G10 medindo movimento real; Godot 4.3
  headless validou os dois esqueletos. Fica para a P5-B o clipe tocando no Roblox (GAP-045) e o LOD de
  mesh com critério visual (GAP-013).
- **Republish completo em 0.2.7**: os 7 destinos e os 16 manifestos ficaram em `manifest@3`, com
  `verify` 0 problemas; o bloqueio por VRAM foi temporário (Studio/Chrome) e passou.
- **C12 — destinos antigos republicados** em 11/11/2026: **7 destinos, 16 manifestos** em
  `manifest@2` 0.2.6, `verify` **0 problemas** em todos. O caminho achou dois defeitos reais: o
  `convex_hull` herdava faces de entrada (**D64**, hull em nuvem de pontos) e a convexidade media com
  tolerância apertada demais (**D65**, 1 mm/m). O órfão `personagem.sentinel.scout.03` (versão antiga
  do lote 08) foi para `~/.local/state/forge3d/arquivo_morto/kit_mesh/`.
- **P8/C15/D62 — escala do Roblox (P2 fechada)** em 11/11/2026: `manifest@2` com `unidades_export`,
  `roblox-r15` com `escala_saida: 3,5714` (glb em studs), G2 dividindo pela escala declarada, `verify`
  aceitando `@1` e `@2`. Package novo (asset **134628989553440**, 39.004 B) medido no Studio via MCP:
  `2,7086 × 6,6071 × 1,5196` studs, 16 Bones, textura `AssetFetchStatus.Success`. O `.rbxlx` mede
  6,6071 studs de extensão — mesma escala; o resíduo de 3,05 % era o tamanho de Part com Y/Z trocado
  (D68) e fechou em **0**.
- **C13/D58** `empunhadura` virou regra numérica (20 % da altura) usada pelas duas rotas, e o
  G2 passou a medir os quatro casos (base/centro/topo/empunhadura); a regra do perfil
  ("menor secção transversal") fica em GAP-042.
- **C6/Q9** decidido em 11/11/2026 por **D57**: `delegar.py` fica no `agentapi`, que exige a IDE
  (Antigravity) aberta; sem chave de API e sem caminho headless.
- **C5–C11** fechados em 11/11/2026: 10 execuções seguidas do e2e (C5); `verify` reprova manifesto
  sem `pivo_regra` (C7); G7 mede convexidade por componente e o `convex_hull` foi corrigido — o gate
  achou colisor com 22–146 arestas não-manifold (C8); `rembg` decidido por procedência/alfa (C9);
  `preflight` acha pesos em `FORGE3D_MODELOS` (C10); prompt do CLIP medido/truncado em 77 e sufixo sem
  duplicata (C11). Suíte 68 verdes + 1 GPU; CI verde no GitHub (run 42942191684).
- **P3-A** bake próprio de UV+textura no `blender/postprocess.py` para malha `COLOR_0`: `smart_project` +
  bake `DIFFUSE/COLOR` 512² em Cycles CPU; G3/G5 verdes; `tests/test_p3_bake.py`.
- **P3-B** provider `i23d` real: TripoSR na venv `~/.cache/forge3d/venv-i23d` via `FORGE3D_VENV_I23D`,
  normalização canônica no pós-processo, lock de GPU, publicação atômica; `prop.bule.exemplo.01` com
  G1–G9 verdes.
- **P3-C** venvs consolidadas: `~/.venvs/triposr` (5,8 GB) removida; só `venv-i23d` (torch 2.4.1).
- **P3-D** kit blocky corpo/capa/arma: `examples/lote_03_kit.yaml`, 3 assets publicados e montados no
  Godot (`Chest`, `Hand.R`).
- **P2 export nativo** — `forge3d export-r15` gera `.rbxlx` com 16 Parts + 15 Motor6D, sem upload;
  abre no Studio e passa `R15_RBXLX_PASS partes=16 motores=15`; textura/MeshPart seguem em P8.
- **P2 pivô por membro** — R15 com 16 ossos; `R15_STUDIO_PASS motores=15 partes=16` no Studio e bone
  heads do GLB nos joints (D47); import de malha/textura segue em P8.
- **P7** A/B de **3 personagens híbridos**: .02/.05/.04 + capa .03 + arma `blocky` .01, `AB_OK`,
  G1–G9; imagem `docs/preview/p3_ab_3personagens.png`.
- **C3** `forge3d gc --manter-dias 30` com 2 testes; não toca publicado/índice/ledger.
- **Q8** TripoSR escolhido: 3 personagens híbridos medidos; SF3D encerrado (D27).
- **P5** split do input mesh: 3 concepts → **corpo 7.954 / capa 4.972 / arma 1.988 tris** publicados
  (`personagem.sentinel.*.02`) e montados no Godot (`SPLIT_OK`); corpo utilizável, capa/arma blobs
  (GAP-041).
- **P6** concept **SD1.5** local: `examples/lote_05_mesh_concept.yaml` publicou
  `personagem.sentinel.concept.01` **sem `origem`** (7.940 tris, 37,2 s, G1–G9, `providers.texture`
  `concept/sd15`, importado no Godot com AABB idêntico).
- **C1** `doctor` do `mesh`: reporta `pronto (TripoSR, torch 2.4.1+cu121, venv venv-i23d)`.
- **C4** `MAPA.md` reorganizado: **49/60 linhas**, 11 de folga; spec@2, mesh, concept, split e gc entram no mapa.
- **C2** `verify` reexecuta G1–G9 contra o perfil atual, com topologia em Python puro; manifesto com
  `esperado_m` adulterado reprova em G2.
- **SF3D** encerrado em 6 GB (GAP-032/033/034/035 fechados por **D27**); não reinstalar.
- **Godot 4.3**: bule importado com AABB idêntico ao manifesto; kit montado sem ajuste manual.
- **Schema**: `spec@2` com `parte` (corpo/capa/arma), retrocompatível com `spec@1`; manifesto `@1`.

## 5. Como usar este documento

1. Item concluído sai daqui e vira linha em `DECISOES.md` §1 (fato medido) + commit.
2. Item que cresce vira `GAP` em `docs/gaps.md`.
3. Revisão obrigatória no fim de cada fase — documento de pendência que ninguém poda vira ficção.
