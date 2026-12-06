# Plano de Monetização Externa & Extra Mile Unreal/Fab — Forge3D

> **Data:** 24/11/2026 · **Baseline:** `Forge3D v0.9.11` (`spec@6` / `manifest@7`)  
> **Status:** Documento de referência e planejamento (sem execução imediata — Forge3D em primeiro pipe produtivo com melhorias previstas).  
> **Rótulos:** `[medido]` observado no código/saídas locais do Forge3D · `[oficial]` política/taxa publicada pelas plataformas em 2026 · `[mercado]` faixas de preço e retorno praticadas no mercado.

---

## 1. Escopo, IP e Direitos Comerciais

- **Titularidade do acervo:** *Hera Dinossores* é um jogo próprio do operador — há **direito integral** para comercializar, licenciar ou reaproveitar os assets produzidos pelo pipe (packs completos ou derivados), salvo uso não-exclusivo se desejado manter os mesmos itens no jogo.
- **Segurança de licença dos geradores `[oficial]` `[medido]`:** o pipe local do Forge3D opera com modelos de uso comercial sem restrição territorial (`TRELLIS.2-4B` MIT, `TripoSR` MIT, `Pixal3D` MIT, `MPFB2` CC0, `Vault` CC0 — detalhamento em `docs/riscos-e-licencas.md`). Modelos com travas territoriais (ex.: Hunyuan3D fora da allowlist) seguem bloqueados pelo gate `G8`.
- **Posicionamento obrigatório:** o diferencial vendável do Forge3D não é competir com peça artesanal avulsa de US\$ 150+, e sim entregar **packs temáticos coesos e lotes B2B realmente *engine-ready*** (topologia fechada, PBR 4 canais, `UCX_`, LODs, rig e QC `G1–G16` verificáveis).

---

## 2. Auditoria Comercial do Pipe Real (*Hera Dinossores*, `v0.9.11`) `[medido]`

Auditoria dos **141 assets** distribuídos em **11 lotes** em `~/.local/state/forge3d/saida/dhera` (perfil `roblox-aa-80`):

| Lotes | Qtd. | Rota / Qualidade | Tris | Texturas | Rig / Anims | Versão |
|---|---:|---|---:|---|---|---|
| `lote_01a_npc_iris` .. `lote_01e_npc_kael` (Iris, Bento, Kiara, Aurélio, Kael) | 5 | `mesh` / `ultra` | `11.820` | `2048px` (`baseColor`, `normal`, `orm`, `roughness`, `metallic`) | `r15@1` (16 ossos skinned), `idle`/`walk` | `0.9.11` |
| `lote_03_dinos` | 21 | `i23d` / `standard` | `3.742–8.372` | `1024px` (4 canais + ORM) | `rig: None`, `animacoes: []`, `UCX_` | `0.9.11` |
| `lote_02_props` | 17 | `i23d` / `standard` | `246–4.432` | `1024px` | estático, `UCX_` | `0.9.11` |
| `lote_06_cosmetics` | 11 | `i23d` / `standard` | `442–1.476` | `1024px` | estático, `UCX_` | `0.9.11` |
| `lote_07_world_events` | 25 | `i23d` / `standard` | `1.218–10.762` | `1024px` | estático, `UCX_` | `0.9.11` |
| `lote_04_eggs_relics` | 31 | `import` | `332–1.032` | externas/nulas no manifesto | estático | `0.9.10` |
| `lote_05_gears_pets_items` | 31 | `import` | `60–808` | externas/nulas no manifesto | estático | `0.9.10` |

### Gates Medidos & Inspeção Visual (`tools/render_preview.py --turntable`)

- **NPCs `lote_01a..e`:** todos passaram `G1–G16` com `0` não-manifold, `G15` entre `0,8219` e `0,9156` (`iou` `0,7514–0,8888`) e `G16 max_stretch` entre `2,78×` e `5,24×`.
  - **`npc.iris_valenca.01`:** padrão comercial sólido para personagem *stylized AA/indie* — rosto limpo e expressivo, cabelo volumoso, jaleco coerente frente/costas, A-pose pronta e `G16 max_stretch = 2,7751×` (`0` arestas `>30×`).
- **Criaturas `lote_03_dinos`:**
  - **`dino.triceratops.11`:** silhueta limpa e pintura ornamental estilizada forte; excelente padrão visual para packs comerciais de criaturas.
  - **Ponto de atenção obrigatório — `dino.tiranossauro_rex.16`:** embora aprovado em `G1–G15` (`7.288` tris, `iou = 0,8699`, `score = 0,892`), o turntable revelou **rasgos/buracos escuros de bake no dorso** e **brilho metálico espúrio na mandíbula**. Isso comprova que métricas automáticas sozinhas não bastam: **triagem visual humana por turntable** é obrigatória antes de empacotar para venda.
- **Alavanca imediata nos dinossauros:** hoje estão em `standard` (`1024px`) sem rig. Subir para `ultra` (`2048px`) + rig (`quadruped@1` / bipedal) + clipes básicos dobra o valor percebido do mesmo catálogo.

---

## 3. Panorama de Mercado 3D Game-Ready (2026) `[mercado]`

- **Impacto da IA generativa 3D:** modelos soltos genéricos (móveis, pedras, barris sem otimização) sofreram deflação severa de preço por excesso de oferta automática.
- **Onde o dinheiro se concentrou:**
  1. **Integração *engine-ready* completa** (prefabs, materiais configurados, colisões, LODs, esqueletos padrão).
  2. **Packs temáticos e modulares coesos** (estilo uniforme, *texel density* consistente, grid pronto).
  3. **Direção de arte estilizada (*stylized AA/indie*)** com personalidade visual clara.
  4. **Rigging e animação verificados** (onde geradores de IA puros ainda quebram peso/eixo).
  5. **Segurança jurídica de IP** e transparência de origem.

### Expectativa Realista de Receita

| Canal / Modelo | Perfil / Escopo | Faixa Realista | Observações |
|---|---|---:|---|
| **Lojas de Assets** | Iniciante (< 30 itens / avulsos) | US\$ 0 – 50 / mês | Vendas esporádicas; maioria para aqui |
| **Lojas de Assets** | Intermediário (50–150 itens / packs coesos) | US\$ 200 – 800 / mês | Acúmulo em 6–18 meses; multi-loja |
| **Lojas de Assets** | Estabelecido (mega-packs *engine-ready*) | US\$ 1.500 – 5.000 / mês | Exige updates contínuos e suporte |
| **Lojas de Assets** | Top-tier / micro-estúdio | US\$ 10.000 – 20.000+ / mês | Nichos fortes + destaque em campanhas |
| **Eventos Fab (Epic)** | Campanhas sazonais / *Fab Friday* | ~25%–50% da receita do mês | Tráfego orgânico diário sem promo é bem menor |
| **Freelance (Hora)** | Júnior / Pleno / Sênior | US\$ 20–35 / 45–70 / 75–130+ | Caixa imediato em USD |
| **Freelance (Peça)** | Prop/arma · Veículo · Personagem rigged · Kit modular | US\$ 50–250 · 300–900+ · 1k–5k+ · 1,5k–5k+ | Escopo fechado por entrega |
| **Comissões Roblox** | Prop simples · Detalhado · Rigged mob · Boss `SkinnedMesh` | US\$ 5–15 · 15–40 · 40–120+ · 150–300+ | Mercado ativo em DevForum e Discords |

### Nichos de Maior ROI

- **Kits modulares de ambientes e interiores** (sci-fi, medieval, pós-apocalíptico, laboratórios) com props combinados em grid.
- **Personagens estilizados + roupas/acessórios modulares** compatíveis com rigs padrão (UE5 Mannequin / Unity Humanoid / R15).
- **Pacotes de criaturas/dinossauros/bosses** com rig e animações (`idle`, `walk`, `run`, `attack`).
- **Hard-surface funcional** (armas FPS com partes separadas para animação, veículos, equipamentos) e **biomas/folhagem** otimizados.
- **Avatares e vestuário VRChat / VTuber** (nicho próprio em alta no BOOTH).

---

## 4. Repositórios, Marketplaces, Taxas e Políticas de IA (2026) `[oficial]`

| Plataforma | Repasse ao Criador | Política de IA (`i23d`) | Notas Operacionais & Foco |
|---|---|---|---|
| **[Fab](https://www.fab.com)** (Epic Games) | **88%** fixo (Epic 12%) | **Permitida c/ tag obrigatória `CreatedWithAI`** | Unificou Unreal Marketplace, Sketchfab Store e Quixel (`420k+` itens). Comprador tem filtro *Hide AI*; há limites diários de envio e tags `NoAI` para conteúdo 100% humano. |
| **[Unity Asset Store](https://assetstore.unity.com)** | **70%** fixo (Unity 30%) | **Permitida c/ disclaimer obrigatório** | Integrada ao Unity Editor (alta conversão). Regra dura de **2 strikes = ban** por omitir IA. Exige atualização contínua para versões LTS/URP/HDRP. |
| **[itch.io](https://itch.io)** | **0%–100%** (padrão **90%**) menos gateway (`~2,9% + US\$ 0,30`) | **Permitida** (transparência recomendada) | Melhor vitrine inicial para **Godot 4**, packs *stylized* indie e validação rápida de preço. |
| **[Gumroad](https://gumroad.com) + ArtStation** | **~87%** direto (`10% + US\$ 0,50` + gateway) / **70%** Discover | **Permitida** (transparência recomendada) | Atua como *Merchant of Record* (resolve VAT/impostos). **Mudança 2026:** Epic vendeu ArtStation/Sketchfab à KitBash; checkout nativo do ArtStation encerra em **18/12/2026** (migração até **28/02/2027**) passando o checkout para Gumroad (`0%` taxa extra do ArtStation). |
| **[Superhive](https://superhivemarket.com)** *(ex-Blender Market)* | **70%** (Free), **80%** (US\$ 49/mês), **90%** (US\$ 199/mês) menos US\$ 0,49 + `4%–5,5%` | Foco em nativos Blender / ferramentas | Melhor loja para `.blend`, kitbash, shaders e **add-ons/ferramentas** de pipeline. |
| **[Cubebrush](https://cubebrush.co)** | **95%** link próprio / **70%** busca (`- US\$ 0,50`) | Proíbe uso de uploads para treino | Bom para personagens, esculturas e texturas. |
| **[BOOTH](https://booth.pm)** | **~94%–96%** (só taxa `3,6%–5,4%`) | Varia por categoria/transparência | Líder para avatares/roupas **VRChat**, VRoid e estética anime/indie japonesa. |
| **[CGTrader](https://www.cgtrader.com)** | **55%–80%** (26 níveis; **85%** link próprio) | **Restrita** (exige IP/autoria clara) | Tabela revisada em **15/09/2026** (janela móvel de 365 dias). Não subir lote bruto de IA externa; serve melhor para itens polidos manualmente ou projetos sob medida (`10%`, teto US\$ 20). |
| **[TurboSquid](https://www.turbosquid.com)** | **40%** livre / **50%–60%** SquidGuild | **BANIDA (Proibição total)** | Política estrita contra IA generativa por autoria de dataset. **Não enviar outputs `i23d` do Forge3D.** |
| **[Roblox Avatar Marketplace (UGC)](https://create.roblox.com)** | **30%–70% progressivo** (catálogo) · **70% in-experience** (`30%` criador + `40%` afiliado) | Regras UGC/moderação Roblox | **100% suportado no Brasil** (Robux → DevEx via **Tipalti**). Exige ID verificado + 2SV + **Roblox Premium (1000/2200)**; upload **80 Robux** (`500` c/ `EmissiveMask`, não reembolsável se rejeitado) + *publishing advance* recuperável (`~1.000` Back/Shoulder/Neck/Waist, `~1.500` Hat/Face/Head, `6.000–20.000+` Limited). |
| **[Roblox Creator Store (Toolbox USD)](https://create.roblox.com/store)** | **Bloqueada no Brasil** (100% menos Stripe nos países elegíveis) | — | Onboarding Stripe não suporta Brasil (faixa US\$ 2,99–49,99 inacessível). Usar só com 1–2 modelos gratuitos para tráfego/portfólio. |
| **[BuiltByBit](https://builtbybit.com)** | Repasse direto USD (taxa padrão de plataforma/gateway) | Permitida c/ transparência | Canal externo em USD muito forte para devs Roblox comprarem packs `.rbxmx`/`.fbx`/`.glb` (ex.: *Prehistoric / Amber Island Asset Pack*). |

> **Plataformas encerradas / absorvidas:** **FlippedNormals** encerrou seu marketplace digital; a loja antiga do **Sketchfab** foi absorvida pelo **Fab**.

---

## 5. Sites e Canais para Freelance & Encomendas B2B `[oficial]` `[mercado]`

- **Ecossistema Roblox & Indies (maior aderência imediata ao Forge3D):**
  - **[Roblox DevForum](https://devforum.roblox.com)** (`Collaboration > Find and Hire Talent` — substituiu o antigo Talent Hub, que foi descontinuado).
  - **Comunidades Discord:** servidores especializados como **HiddenDevs** e discords oficiais de Godot/Unreal/Roblox.
  - **[WorkWithIndies](https://www.workwithindies.com):** contratos fechados e part-time para estúdios independentes.
  - **[Hitmarker](https://hitmarker.net):** maior agregador global de games (filtrar por *Contract / Freelance* em *Game Art*).
  - **[Polycount (Freelance Job Postings)](https://polycount.com/categories/freelance-job-postings):** fórum clássico com moderação ativa anti-golpe.
  - **[Contra](https://contra.com):** portfólio + contratação com **0% de comissão** para o freelancer.
  - **[ArtStation](https://www.artstation.com):** vitrine principal de portfólio para captação direta sem intermediários.
  - **[CGTrader Projects](https://www.cgtrader.com/3d-design-jobs):** pedidos sob medida publicados por clientes (taxa `10%`, teto US\$ 20).
- **Generalistas (fluxo alto, maior competição de preço):**
  - **[Upwork](https://www.upwork.com):** bom para contratos médios/longos por marcos com proteção (*escrow*); taxa de `10%`.
  - **[Fiverr](https://www.fiverr.com):** gigs empacotados de escopo curto e fixo; taxa de `20%`.

---

## 6. Estratégia de Monetização do Forge3D — 5 Trilhas Pós-Pipe Produtivo

### Trilha 1 — Packs Temáticos Prontos (`itch.io` + `Gumroad/ArtStation` + `Fab`)
- **Pack A — Personagens Estilizados Rigged (5–10 NPCs no padrão Iris):** `qualidade: ultra` (`2048px`), rigged + animações, prontos para Godot 4 / Roblox / FBX → faixa **US\$ 29 – 59** por pack.
- **Pack B — Dinossauros & Criaturas Estilizadas (15–21 dinos no padrão Triceratops):**
  - Versão estática (`1024px–2048px`, `UCX_`) → **US\$ 19 – 35**.
  - Versão completa após melhorias (rig + `idle`/`walk`/`run`/`attack` + `2048px`) → **US\$ 49 – 89**.
- **Pack C — Props, Relíquias, Ovos & Estruturas de Exploração:** pacotes temáticos de *Hera Dinossores* e derivados em grid para cenários estilizados → **US\$ 15 – 29**.

### Trilha 2 — Serviço B2B de Produção Rápida (Roblox R15 & Indies Godot)
- **Proposta de valor:** entrega de pacotes de **5–10 mobs, NPCs ou bosses sob medida em 48–72h**, já validados no Studio/Godot (`R15`, `SurfaceAppearance` 4 canais, `G14/G16` sem rasgo), com transparência de pipeline assistido por IA + revisão humana.
- **Ticket alvo:** **US\$ 80 – 200** por personagem custom ou **US\$ 400 – 1.200** por lote fechado de 5–8 assets.

### Trilha 3 — Expansão para Unity Asset Store (`profiles/unity-urp.yaml`)
- Adicionar exportador FBX compatível com **Unity Humanoid**, geração de **Prefabs URP/HDRP** e empacotamento `.unitypackage`, sempre publicando com o **disclaimer de IA obrigatório** (evitando a regra de 2 strikes).

### Trilha 4 — Monetizar o Próprio Forge3D como Produto/Ferramenta *(zero restrição de IA)*
- **Dor real do mercado:** milhares de devs geram `.glb` no Meshy/Tripo/TRELLIS e não conseguem fazê-los rodar direito no Roblox ou Godot.
- **Formatos sem risco de ban por conteúdo de IA:**
  - **Micro-SaaS / API paga por asset:** cliente envia `.glb` bruto → recebe pacote validado (`retopo/reparo` + `ORM` + `auto-rig` + `UCX_` + `R15`/`Godot 4`/`UE5`) cobrando US\$ 1–3/asset ou assinatura US\$ 19–49/mês.
  - **Add-on Blender / CLI Pro** vendido no **Superhive**, **Gumroad** e **itch.io** (ferramentas costumam ter ticket e retenção superiores a packs de arte).

### Trilha 5 — Roblox Avatar Marketplace (UGC Acessórios Rígidos)
Baseada no levantamento técnico de `GUIA_COMERCIALIZACAO_ATIVOS_ROBLOX_UGC.md` (`150` malhas PBR 4 canais em `art/forge3d_catalog_report.json`):
- **Regra rígida de hierarquia UGC:** somente `Accessory` → `Handle` (`MeshPart`) → `Attachment` + `SurfaceAppearance` (proibidos `WeldConstraint`, `Motor6D`, `Script`, `LocalScript`, `ParticleEmitter`, `PointLight`, múltiplos `MeshParts` ou pastas extras).
- **Lote 1 (10 cosméticos `442–1.476` tris + 7 props/gears `508–1.726` tris):** os 10 `.rbxmx` atuais possuem `WeldConstraint` interno proibido e 5 exigem correção de `Attachment` + `CFrame`/fit R15 (`FieldPack`, `AmberVisor`, `WindScarf`, `AmberMonocle`, `RecruitBadge`); os 7 props/gears exigem wrapper `Accessory` → `Handle` → `Attachment`. **Orçamento piloto (4 itens: `PatronCape`, `AmberCrown`, `FieldPack`, `AmberVisor`):** `~320` Robux de upload não reembolsável + `~5.000` Robux de *publishing advance* recuperável.
- **Lote 2 (Maior potencial comercial — `Shoulder Pals` & `Back Buddies`, Top 6 Dinos + Top 4 Pets, `6.400–14.774` tris):** fluxo Blender → pose estática → remover `Armature` → decimate/retopo para `<= 3.600` tris (teto UGC `4.000` tris) → malha única *watertight* + `SurfaceAppearance` `<= 1024px` **sem `EmissiveMask`** (economiza `420` Robux por upload).
- **Lote 3 (Expansão futura — Avatar Bundles R15):** baixa prioridade inicial (os 5 NPCs de `11.820` tris exigem split estrito em 15 partes R15, cabeça dinâmica FACS e cages de *layered clothing*).
- **Canal complementar em USD para devs Roblox:** como a Creator Store bloqueia vendas em USD no Brasil, publicar packs `.rbxmx`/`.fbx`/`.glb` (ex.: *Prehistoric / Amber Island Asset Pack*) em **BuiltByBit**, **Fab**, **CGTrader** e **itch.io**.

---

## 7. Checklist de Melhorias & Qualidade Pré-Publicação

Executar antes de colocar qualquer pack do pipe produtivo à venda:

1. **Gate visual humano em lote:** gerar turntable 4 vistas (`tools/render_preview.py --turntable`) de 100% do lote e reprovar/regerar/polir manualmente qualquer falha de bake ou especular espúrio (caso observado no dorso do `dino.tiranossauro_rex.16`).
2. **Padronização `ultra` (`2048px`) nos packs de venda:** manter texturas limpas em `2048×2048` (`_baseColor`, `_normal`, `_orm`, `_roughness`, `_metallic`) e validar ausência de vazamento metálico em materiais orgânicos/couro/tecido.
3. **Rig + pacote mínimo de animações em criaturas:** adicionar rig + 3–5 clipes (`idle`, `walk`, `run`, `attack`, `hit`) antes de precificar packs de dinossauros acima de US\$ 45.
4. **Higiene comercial:** remover nomes/referências exclusivas da marca do jogo caso queira vender como pack genérico e garantir 100% de consistência de estilo via `referencia_estilo` (`spec@6`).
5. **Kit obrigatório de vitrine na página do produto:**
   - 1 imagem hero renderizada na engine-alvo (Godot / Roblox / UE5);
   - turntable 4 vistas + wireframe com contagem exata de triângulos e resolução de textura;
   - tabela técnica (`LODs`, colisões `UCX_`, canais PBR, esqueleto, lista de clipes);
   - vídeo curto (15–30s) mostrando animações funcionando em tempo real;
   - declaração clara e honesta do uso de geração assistida por IA + pós-processo/QC técnico.

---

## 8. Extra Mile — Plano Básico para Unreal Engine 5 (Fab Native)

Publicar no **Fab** com suporte nativo UE5 (`.uasset` / `.uproject`) dá acesso ao melhor repasse entre grandes lojas (**88%**) e permite cobrar tickets maiores que um `.glb`/`.fbx` solto, porque o comprador apenas arrasta o pack para dentro do projeto.

### 8.1 O que o Forge3D já entrega compatível 1:1 com UE5 `[medido]`
- **Packing ORM nativo (`_orm.png`):** `R = Ambient Occlusion`, `G = Roughness`, `B = Metallic` — exatamente o layout padrão da Unreal (`Compression = Masks`, `sRGB = false`).
- **Colisões com prefixo `UCX_`:** o Forge3D já gera `UCX_<asset_id>_00` convexo (`G7`), que é a convenção oficial do importador FBX da Unreal Engine.
- **Saneamento geométrico (`G1–G9`):** malha fechada (`0` não-manifold), tangentes calculadas, UVs sem sobreposição e orçamento de LODs controlável.

### 8.2 Deltas Técnicos Necessários (Mantendo `D26` Núcleo Leve no WSL2)

| Requisito UE5 / Fab `[oficial]` | Estado Atual Forge3D `[medido]` | Adaptação Planejada |
|---|---|---|
| **Normal Map DirectX (`-Y`)** | OpenGL `+Y` (`G4`) | Na etapa de exportação UE5, gerar `T_<Nome>_N.png` invertendo o canal G (`255 - G`) **ou** setar `bFlipGreenChannel = True` no import UE5 (sem alterar o artefato canônico G4). |
| **Unidades e Eixos** | Metros (`1.0`) / glTF Y-up (`G2`) | Novo perfil `profiles/ue5-fab.yaml` com `escala_saida: 100.0` (centímetros), Z-up e frente `+X` na exportação FBX. |
| **Formato e Nomenclatura** | `.glb` (`manifest@7`) | Exportador Blender headless para FBX limpo: `SM_<Nome>.fbx` (Static Mesh + `UCX_*` + LODs), `SK_<Nome>.fbx` (Skeletal Mesh) e `A_<Nome>_<Clip>.fbx` (root em `0,0,0`), nomes estritamente em inglês alfanumérico. |
| **Esqueleto de Personagens** | `godot-humanoid-aa@1` (56 ossos) / `r15@1` | Mapear hierarquia para `SK_Mannequin` (Manny/Quinn UE5) **ou** entregar `IK Rig` + `IK Retargeter` (`IK_Forge3D` → `IK_UE5_Mannequin`) pronto para animações padrão UE5/MetaHuman. |
| **Pacote `.uasset` / `.zip` Fab** | Saída em pasta por lote | Script Editor Python no Windows (`UnrealEditor-Cmd.exe ... -ExecutePythonScript=...`) consumindo os FBXs gerados no WSL2, montando `Content/<PackName>/` sem acoplar o motor UE5 ao núcleo Linux (`D26`). |

### 8.3 Estrutura Obrigatória de Submissão Fab (`.zip` UE5) `[oficial]`
- Nunca proteger o `.zip` com senha; incluir `.uproject` limpo na raiz e uma única pasta do pack dentro de `Content/`:
  - `Content/<PackName>/Meshes/` (`SM_*`, `SK_*`)
  - `Content/<PackName>/Materials/` (1 Master Material `M_Forge3D_ORM` + Material Instances `MI_*`)
  - `Content/<PackName>/Textures/` (`T_*_BC` em *Default sRGB*, `T_*_N` em *Normalmap*, `T_*_ORM` em *Masks* sem sRGB)
  - `Content/<PackName>/Animations/` (`A_*`, `IK_*`)
  - `Content/<PackName>/Maps/` (`L_Overview` iluminado compatível com Lumen, exibindo todos os itens)
- Antes de fechar o `.zip`: remover assets órfãos, pastas vazias e executar *Fix Up Redirectors*. Submeter marcando `CreatedWithAI` quando houver uso de `i23d`/`TRELLIS.2`.

### 8.4 Roadmap Enxuto em 3 Fases *(executar apenas após estabilizar o pipe produtivo)*
1. **Fase U1 — Exportação FBX Unreal-ready (sem precisar do UE Editor):** criar `profiles/ue5-fab.yaml` + exportador FBX no Blender (`cm`, Z-up, `SM_`/`UCX_`, `_BC`, `_N` DirectX, `_ORM`). Já permite subir packs FBX+GLB no **Fab** (`88%` repasse).
2. **Fase U2 — Empacotador `.uasset` para Estáticos/Props/Dinos:** script `UnrealEditor-Cmd` para importar os FBXs da Fase U1, instanciar `M_Forge3D_ORM` → `MI_*`, habilitar LODs/Nanite opcional, gerar `L_Overview` e compactar `.zip` validado para submissão nativa UE5 no Fab.
3. **Fase U3 — Empacotador `.uasset` para Personagens & Criaturas Rigged:** suporte a `SK_Mannequin` / `IK Retargeter` e clipes `A_*`, elevando o catálogo para packs premium (`US\$ 39–89+`).
