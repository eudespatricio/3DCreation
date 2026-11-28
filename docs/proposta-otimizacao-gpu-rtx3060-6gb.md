# Proposta de Otimização de GPU (RTX 3060 Laptop 6 GB · Ampere `sm_86`) — Forge3D / 3DCreation

> **Data:** 26/11/2026 · **Alvo:** `Forge3D / 3DCreation` (`v0.9.14+`)  
> **Status:** Proposta técnica para análise da equipe/agentes e autorização do operador (`D1`). **Zero código ou pesos alterados nesta entrega.**  
> **Rótulos de evidência (`DECISOES.md` §1):** `[medido]` nesta máquina · `[oficial]` docs/README do fornecedor · `[paper]` arXiv/conferência · `[terceiro]` relato/benchmark externo · `[estimado]` projeção declarada.

---

## 1. Baseline Real de Hardware e Stack Auditada

Quase todos os artigos da internet sobre “RTX 3060” assumem o modelo **Desktop 12 GB**. A inspeção local em `26/11/2026` confirma que este host opera com **6 GB VRAM** e **23 GiB RAM no WSL2**:

| Recurso / Componente | Estado real (`[medido]` / auditado) | Implicação arquitetural |
|---|---|---|
| **GPU** | `NVIDIA GeForce RTX 3060 Laptop GPU` · `6.144 MiB` (`6 GB`), Ampere **`sm_86`**, driver `621.24` `[medido]` | **Tem** Tensor Cores 3ª gen nativos para `FP16`, `BF16`, `TF32`, `INT8` e `INT4`. **Não tem** hardware nativo `FP8` (`sm_89`/`sm_90`) nem `NVFP4` (`sm_100`/`sm_120`) `[oficial]`. |
| **CPU & RAM WSL2** | `Intel Core i7-11800H` (8c/16t) · `23 GiB` RAM (`~19 GiB` livres) `[medido]` | Suficiente para **offload híbrido explícito** (pesos em RAM *pinned*), insuficiente para modelos >20 GB residentes em RAM + SO. |
| **Imposto WSL2** | Shim WDDM/DXGI reserva ~`0,5–1,0 GB` da GPU `[terceiro/estimado]` | Teto útil sem disparar *sysmem fallback* é ~`4,8–5,3 GB` `[estimado]`; vazar via *sysmem fallback* derruba velocidade em `10×–30×` `[estimado]`. |
| **TRELLIS.2-4B** | `~/.cache/forge3d/trellis2` (`torch 2.9.1+cu128`, `flash_attn`, `o_voxel`, `flex_gemm`, `nvdiffrast`, `cumesh`); Iron Ram `BF16/512`: `301,01 s`, pico `4.488 MiB` `[medido]` | Onda 9 (`v0.9.12`) já entregou `pipeline_overlap.py`, `steps=12` em `standard`/props, `tools/trellis2_worker.py` e `cache_diag.py`. Restam otimizações nos **DiTs**, **transfer PCIe** e **steps por estágio**. |
| **Concept (SD 1.5)** | `~/.venvs/concept` (`torch 2.4.1+cu121`, `diffusers 0.31.0`); `5,5 s` geração + `2,0 s` carga, pico `2.675 MiB` `[medido]` | `tools/concept_infer.py:259-260` força `enable_attention_slicing()`, apesar da folga de ~2+ GB na VRAM. |
| **TripoSR (i23d)** | `~/.cache/forge3d/venv-i23d` (`torch 2.4.1+cu121`, `transformers==4.35`) `[medido]` | Rota legado de fallback; alterações em `venv-i23d` têm risco alto por conflito de pin (`docs/dependencias.md:94`). |
| **Ollama local** | `llama3.1:latest` e `qwen2.5-coder:7b` (`4,68 GB` `Q4_K_M` cada); contexto efetivo medido de `4.096` tokens (`MAPA.md:50`) `[medido]` | KV-cache FP16 padrão trava contexto longo dentro dos 6 GB. |

**Lição de qualidade obrigatória (`CONTINUAR.md:86`):** no `v0.9.11`, Pass A (`512 BF16`) passou em `G1–G16` (`walk=3,67×`, `verify exit=0`), enquanto Pass B (`1024_cascade Q8_0`) **reprovou** (`G16 walk=14,79×`). **Nenhuma otimização de VRAM/velocidade pode ser promovida sem passar integralmente em `G1–G16`.**

---

## 2. Frentes de Otimização Propostas (Priorizadas por ROI em `sm_86` 6 GB)

### Frente 1 — Feature Caching *Training-Free* nos DiTs + Orçamento de Passos por Estágio (`TRELLIS.2`)

- **Gargalo atual no código:** `tools/trellis2_infer.py:395-397` e `tools/trellis2_worker.py:156-158` passam o **mesmo** `args.steps` para os três samplers sequenciais (`sparse_structure_sampler_params`, `shape_slat_sampler_params`, `tex_slat_sampler_params`). No perfil `hero` (`steps=25`), são `75` passos totais com CFG duplo sem reuso de features entre timesteps.
- **Soluções de literatura e GitHub (`0 MB` extras de VRAM):**
  - **1A. Desacoplar passos por estágio:** manter `sparse_structure` em `12–16` passos mesmo em `hero` (só define ocupação grosseira `32³`) e reservar `20–25` passos para `shape_slat`/`tex_slat`, expondo env vars separadas em `src/forge3d/providers/mesh_trellis.py`.
  - **1B. Feature Caching nos DiTs SLAT:**
    - **MagCache** (`arXiv:2506.09045`, NeurIPS 2025, `github.com/zehong-ma/MagCache`): usa lei monotônica de decaimento de magnitude residual para pular passos redundantes com apenas 1 amostra de calibração (`2,5×–2,8×` em DiTs `[paper]`).
    - **TaylorSeer** (`arXiv:2503.06923`, ICCV 2025, `github.com/Shenyi-Z/TaylorSeer`): substitui reuso estático por previsão de features via expansão de Taylor (`2×–5×` em FLUX/HunyuanVideo `[paper]`).
    - **TeaCache** (CVPR, `github.com/ali-vilab/TeaCache`): baseline plug-and-play guiado por *timestep embeddings* `[paper]`.
- **Implementação sugerida:** flag opt-in `FORGE3D_TRELLIS2_STEP_CACHE=none|magcache|taylorseer` no `trellis2_infer.py`/`trellis2_worker.py`, obrigatoriamente refletida em `cache_tag_trellis2()` (`D6`).
- **Ganho esperado:** redução de `1,6×–2,5×` na fase `inferencia` sem aumentar o pico de `4.488 MiB` `[estimado]`.

---

### Frente 2 — Transferência PCIe (`mmgp` / *Pinned RAM*), A/B `512` em `Q8_0`/`Q4_K_M` e `torch.compile` (`TRELLIS.2`)

- **Gargalo atual no código:**
  - `tools/trellis2_worker.py:102-105,151,165` carrega o pipeline com `keep_models_loaded=False`, `pipe.low_vram = True` e chama `pipe.cuda()` / `pipe.move_all_to_cpu()` por job, sem memória *pinned* (`pin_memory`) nem prefetch assíncrono por blocos.
  - `_StandaloneGGMLSparseLinear` (`tools/trellis2_infer.py:175-184`) executa `self.cast_bias_weight(x)` + `F.linear` a cada camada linear esparsa, pagando overhead de dequantização em PyTorch puro em vez de kernel fundido.
- **Soluções de literatura e GitHub:**
  - **`mmgp` (Memory Management for the GPU Poor)** (`github.com/deepbeepmeep/mmgp`): substitui offload síncrono tradicional por fatiamento de blocos + *pinned RAM* + streaming assíncrono + quantização *on-the-fly* INT8/INT4 `[oficial]`.
  - **Marlin W4A16** (`arXiv:2408.11743`, `github.com/IST-DASLab/marlin`) / **TorchAO** (`github.com/pytorch/ao`): kernels **nativos para Ampere (`sm_80`/`sm_86`)** que fazem `FP16×INT4` com dequantização em registradores (`~3×–4×` sobre FP16 sem kernel fundido `[paper]`).
- **Ações propostas para análise/A-B:**
  1. **Perfilar quebra de tempo no warm worker (`512`):** separar quanto dos atuais ~`301 s` (cold) é `carga`, `inferencia` (compute vs PCIe swap) e `to_glb` (`o_voxel`/`CuMesh`).
  2. **Avaliar `mmgp` ou `pin_memory` + prefetch assíncrono** para os módulos de `Trellis2ImageTo3DPipeline` dentro de `tools/trellis2_worker.py` (aproveitando os `23 GiB` de RAM do host).
  3. **Rodar A/B `512 BF16` vs `512 Q8_0` vs `512 Q4_K_M`** (opções já existentes em `trellis2_infer.py:61`): validar se `512 Q8_0` ou `512 Q4_K_M` preserva `G1–G16` (diferente do `1024_cascade Q8_0` reprovado) e corta trocas PCIe; se `Q4_K_M` sofrer dequantização lenta em `_StandaloneGGMLSparseLinear`, testar backend W4A16 (`Marlin` / `TorchAO`).
  4. **Avaliar `torch.compile(mode="reduce-overhead")`** sobre os DiTs no `trellis2_worker.py` (`torch 2.9.1+cu128`): o custo de compilação é pago apenas no 1º job do worker residente e amortizado no lote.
  5. **Ajuste de alocador PyTorch:** definir `PYTORCH_ALLOC_CONF` **e** `PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True,max_split_size_mb:512"` antes do `import torch` nos scripts de inferência (`trellis2_*` e `concept_infer.py`), garantindo compatibilidade tanto em `2.4.1` quanto em `2.9.1`.

---

### Frente 3 — Experimento Isolado de Atenção `sm_86`: `SageAttention v1 (INT8)` e `SpargeAttn`

- **Hook já pronto:** `ATTN_BACKEND` em `tools/trellis2_infer.py:25` e `tools/trellis2_worker.py:19` (hoje fixo em `flash_attn`).
- **Referências:** `SageAttention` (`arXiv:2410.02367`, Tsinghua THUML, `github.com/thu-ml/SageAttention`) e `SpargeAttn` (`github.com/thu-ml/SpargeAttn`, atenção esparsa em blocos *training-free*).
- **Realismo de hardware (`sm_86`):** ao contrário de GPUs Ada (`sm_89`) ou Hopper (`sm_90`) onde SageAttention2/3 entrega `2×–3×`, na **RTX 3060 (`sm_86`)** o ganho real esperado de `SageAttention v1` (`INT8` em Q/K + `FP16` em V) é **modesto (`~1,1×–1,4×` `[terceiro]`)**, com `SpargeAttn` potencialmente útil apenas nos estágios SLAT com muitos tokens esparsos (`max_tokens=49.152`).
- **Critério de promoção:** testar em flag isolada; só promover se reduzir `inferencia` em **`>= 15%` `[medido]`** sem degradar `G15`/`G16`.

---

### Frente 4 — Pipeline Concept 2D (`tools/concept_infer.py`) e Evolução para Concept Art de Alta Qualidade

- **Quick wins no SD 1.5 atual (`tools/concept_infer.py`):**
  - Avaliar tornar `pipe.enable_attention_slicing()` (`tools/concept_infer.py:259-260`) opt-in: em `512²` com pico medido de `2.675 MiB` (`docs/dependencias.md:91`), há >2 GB livres; desativar o slicing libera SDPA/FlashAttention fundida no PyTorch.
  - Adicionar `PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True,max_split_size_mb:512"` antes do `import torch` (essencial na venv `torch 2.4.1+cu121`).
  - Manter `cudnn.deterministic = True` (`D2`) e `vae` em `float32` (`tools/concept_infer.py:140,232`).
- **Salto de qualidade de concept (respeitando `D22` sem ComfyUI e `D18` licenças):**
  - **Opção A (recomendada — alinhada a `docs/riscos-e-licencas.md:41`):** integrar **`Z-Image-Turbo`** (Apache-2.0, 6B, 8 steps, `Q3_K`/`Q4_K` em `<= 4 GB` VRAM `[oficial]`) via binário **`stable-diffusion.cpp` (`sd-cli`)**, zero dependência Python nova.
  - **Opção B (se exigir FLUX.1-schnell Apache-2.0):** usar **`Nunchaku` / SVDQuant INT4** (`github.com/mit-han-lab/nunchaku`, MIT HAN Lab), cujo kernel **INT4 é nativo para Ampere `sm_86`** (`~3×` mais rápido que GGUF puro `[paper/terceiro]`), com `T5-XXL` em CPU RAM.

---

### Frente 5 — Ollama / LLM Local para `draft` e Vault CC0 (Zero Edição no Núcleo)

- **Gargalo documentado:** `MAPA.md:50` registra que o Ollama local (`llama3.1` e `qwen2.5-coder:7b`, `4,68 GB` `Q4_K_M` cada) entrega apenas `4.096` tokens efetivos de contexto, restringindo prompts de `draft` e curadoria CC0.
- **Ganho imediato (configuração do daemon Ollama, sem alterar código do `3DCreation`):**
  - Habilitar `OLLAMA_FLASH_ATTENTION=1` e `OLLAMA_KV_CACHE_TYPE=q8_0` (corta memória de KV-cache pela metade com perda desprezível `[oficial]`; `q4_0` reduz para 1/4 se precisar de `32k` tokens na RTX 3060 6 GB).
- **Radar 2026 para evolução futura (se precisar de LLM local mais capaz em `6 GB VRAM + 23 GiB RAM`):**
  - **Offload seletivo MoE (`llama.cpp` / `ik_llama.cpp` `-ot` / `--n-cpu-moe`) + Unsloth Dynamic 2.0 GGUF:** manter atenção/KV nos 6 GB da GPU e rodar *routed experts* nos `23 GiB` de RAM permite servir modelos `~30B-A3B` (ex.: Qwen3 MoE) a `~5–12 tok/s` `[terceiro/estimado]`.
  - **TurboQuant** (Google Research, ICLR 2026, `arXiv:2504.19874`): compressão de KV-cache para 3–4 bits via *PolarQuant* + *1-bit QJL*; aguardar amadurecimento upstream no `llama.cpp`/Ollama antes de adotar.

---

## 3. O que NÃO Adotar (Descartes Explícitos para `sm_86` / 6 GB / Governança)

| Tecnologia / Projeto | Motivo objetivo de descarte |
|---|---|
| **FlashAttention-3 (`sm_90`) e FlashAttention-4 (`sm_100`)** | Exigem instruções Hopper/Blackwell (`WGMMA`/CuTe); na `sm_86` falham ou fazem *fallback* para FlashAttention-2 `[oficial]`. |
| **NVFP4 / MXFP4 hardware & SageAttention3 FP4 (`arXiv:2505.11594`)** | Exclusivos Blackwell (`sm_100`/`sm_120`); inexistentes na RTX 3060 `[oficial]`. |
| **FP8 (`e4m3`) & SageAttention2++ FP8 (`arXiv:2411.10958`)** | Ampere `sm_86` **não tem Tensor Cores FP8**; emulação reduz VRAM mas costuma rodar igual ou mais lento que FP16/BF16 `[terceiro]`. |
| **Hunyuan3D-2GP / Hunyuan3D-2.1** | Vetado pela cláusula territorial da licença Tencent (UE/UK/Coreia do Sul) registrada em `D18` e `docs/riscos-e-licencas.md:54`. |
| **ComfyUI completo no pipeline padrão** | Já descartado por `D22` (`docs/dependencias.md:54`); usar apenas código enxuto ou `sd-cli` em subprocesso (`I9`). |
| **SF3D** | Encerrado em 6 GB por `D27` (`~8 min/imagem`, bake exige CUDA toolkit). |
| **AirLLM / vLLM / SGLang / ExLlamaV3 (para LLM em 6 GB)** | AirLLM é lento demais (`< 0,5 tok/s` `[terceiro]`); vLLM/ExLlamaV3 são *GPU-only* sem offload híbrido CPU/GPU fino em 6 GB. |

---

## 4. Protocolo de Benchmark A/B e Portão de Aceite (Pré-requisito de Promoção)

Qualquer mudança nas Frentes 1–4 deve seguir rigorosamente os invariantes do projeto:

1. **Fixtures fixas e `--no-cache`:** rodar no mínimo **1 boss `hero`** (ex.: Iron Ram ou Kragor), **1 NPC R15** (regressão obrigatória de `G16` após lição do `1024_cascade Q8_0`) e **1 prop `standard`**.
2. **Métricas obrigatórias por execução** (usando o JSON já emitido por `trellis2_infer.py` / `trellis2_worker.py`):
   - `tempos_s.carga`, `tempos_s.inferencia`, `tempos_s.to_glb`, `tempos_s.total`
   - `vram_pico_mb` e `vram_reservada_mb` (teto operacional desejado `<= 5.000 MiB` para evitar *sysmem fallback* WSL2)
   - `faces` e `to_glb_meta.remesh_fallback` (`False` esperado)
3. **Portão de qualidade e integridade:**
   - `G1–G16` verdes + `forge3d verify` (`exit=0`) sem regressão em `G15` (fidelidade) nem `G16` (deformação/Motor6D).
   - Preservar `flock` GPU (`I6`), fronteira JSON em disco (`I9`), core `forge3d` livre de `torch` (`D26`) e execução sem GPU para `blocky`/`import` (`D11`).
4. **Invalidação de cache (`D6`) e registro:**
   - Toda nova flag que altere saída (`FORGE3D_TRELLIS2_STEP_CACHE`, passos por estágio, `ATTN_BACKEND`, compilador/backend) **deve** entrar em `cache_tag_trellis2()` (`src/forge3d/providers/mesh_trellis.py:171`) e em `mesh_diag.VERSAO`.
   - Toda medição própria entra em `DECISOES.md` §1 com rótulo `[medido]`.

---

## 5. Ordem Recomendada de Execução e Checklist de Autorização (`D1`)

| Ordem | Frente | Escopo | Requer autorização `D1`? |
|---|---|---|---|
| **Fase 0** | Ollama + env alloc | Ativar `OLLAMA_FLASH_ATTENTION=1` e `OLLAMA_KV_CACHE_TYPE=q8_0` no serviço Ollama | Config de ambiente (fora do código do repo) |
| **Fase 1** | TRELLIS.2 perfilamento + passos por estágio + A/B `512` | Medir breakdown do warm worker, desacoplar `steps` por estágio (`sparse_structure` vs `shape_slat`/`tex_slat`) e testar A/B `512 BF16` vs `Q8_0`/`Q4_K_M` + `PYTORCH_CUDA_ALLOC_CONF` | **Sim (`D1`)** se editar `tools/` ou `src/` |
| **Fase 2** | `MagCache`/`TaylorSeer` + `mmgp`/*pinned RAM* + `torch.compile` | Feature caching *training-free* nos DiTs SLAT + offload assíncrono em *pinned RAM* + `torch.compile` amortizado no `trellis2_worker.py` | **Sim (`D1`)** (dependência `mmgp` opcional na venv `trellis2` + edição de código) |
| **Fase 3** | Concept 2D (`Z-Image-Turbo` via `sd.cpp`) + `SageAttention v1`/`SpargeAttn` | Testar remoção de `attention_slicing` no SD 1.5; prototipar `Z-Image-Turbo` (`sd-cli`, Apache-2.0) e avaliar `SageAttention v1`/`SpargeAttn` isolado em `ATTN_BACKEND` | **Sim (`D1`)** (download de pesos/binário + edição de código) |

### Perguntas objetivas para autorização do operador (`D1`) antes de iniciar código:
1. Autoriza **Fase 1** (perfilamento + desacoplamento de `steps` por estágio + A/B `512 Q8_0`/`Q4_K_M` no `trellis2`)?
2. Autoriza instalar/testar **`mmgp` + `MagCache`/`TaylorSeer`** exclusivamente dentro da venv isolada `~/.cache/forge3d/trellis2/venv` para benchmark A/B?
3. Autoriza baixar **`sd.cpp` + pesos `Z-Image-Turbo` (`Q3_K`/`Q4_K`, Apache-2.0)** como sucessor opt-in do SD 1.5 em `concept`?
