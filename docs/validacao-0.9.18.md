# Forge3D 0.9.18 · validação técnica local

**Base de comparação** · master limpo em `22db2181f039f1fef8ac0c9d7785d7c9b4605846`, versão 0.9.17, 15/12/2026. Trabalho local sob D1. [Inventário dos arquivos e contagem física](validacao-0.9.18-arquivos.md). As referências a logs abaixo são relativas a [esta pasta local de evidências](../.scratch/audit18/), ignorada pelo Git. Os resultados se referem à máquina do operador.

**Resultado local** · 67 arquivos acima de 500 linhas na base e zero no fechamento. Os 1.480 testes passaram em seleções complementares. Os quatro lotes reais de duas entradas passaram em QC e verify. Duas limitações permanecem visíveis nos ensaios. O bule original reprovou no G15 e o perfil godot4-aa ultra 4K atingiu o tempo máximo nas duas tentativas. As medições aprovadas usam a opção de alça vazada e a personagem em 2K, respectivamente.

## Integridade dos dados

A fixture de `test_atomico.py` publicou a primeira versão de uma malha e de uma textura, depois inverteu os bytes de ambas e recalculou os hashes. Em `red`, as oito verificações de integridade falharam na implementação original. Na segunda cópia a malha nova ficou ao lado da textura anterior. No orçamento, duas execuções concorrentes chegaram a retornar sucesso para uma cena acima do limite.

| Condição testada | Resultado após correção |
|---|---|
| Falha na segunda cópia, no segundo rename ou na ativação do manifesto | A comparação byte a byte preservou a versão anterior |
| Processo interrompido por saída imediata depois da primeira troca | O acesso seguinte por verify restaurou o conjunto anterior |
| Interrupção antes e depois de anexar o evento ao ledger | Após duas leituras, um evento por versão, índice e arquivos na versão confirmada |
| Hash de staging adulterado | Recusa antes da troca, índice preservado |
| Observador externo durante a troca | Detectou a malha nova e o hash antigo. Verify e sync leram o conjunto final consistente |
| Interrupção da escrita de plano e relatório | Sobreviveu o JSON anterior. A interface recusou arquivos vazios, truncados e objetos sem campos obrigatórios |
| G11 concorrente | Uma execução saiu 0 e a outra saiu 3. Destino verificável |

**Como funciona.** O bloqueio por destino abrange a revalidação dos itens mantidos, a medição conjunta e a ativação do lote. As cópias preparadas recebem verificação de tamanho e SHA-256 e sincronização em disco. Links físicos guardam os arquivos anteriores no mesmo filesystem. A confirmação do diário e a atualização do índice compartilham a transação SQLite. Uma recuperação anterior à confirmação repõe os originais. Depois da confirmação ela completa o evento de publicação com identificação da transação. Cada append ao ledger reserva os bytes da linha e o deslocamento em arquivo separado, sob lock global. Se o processo cai durante a gravação, o próximo escritor confere o prefixo e anexa apenas os bytes ausentes. Uma divergência bloqueia a escrita. O replay compara o campo de transação exato. Verify e sync recuperam sob o mesmo bloqueio e podem aninhá-lo sem deadlock.

**Limite da garantia.** Há atomicidade de arquivo e recuperação de lote para clientes cooperativos que compartilham o estado. Caminhos fixos continuam acessíveis a consumidores alheios ao lock. Uma queda antes de registrar o diário ou depois de removê-lo pode deixar uma pasta temporária oculta. Os testes cobrem interrupção de processo e erros injetados. Perda física do disco, corrupção do próprio índice e interrupção de energia não foram simuladas.

**G11 incremental.** Segundo item de `examples/lote_01.yaml`, spec@7, perfil godot4, três IDs, 48 triângulos por unidade, teto 10.000. As quantidades 1, 187 e 187 resultam em 48, 9.024 e 18.000 triângulos acumulados. Antes, o terceiro run media apenas 8.976 e saía 0. Agora sai 3 com `FORGE-E-QC-SCENE` antes da escrita. Verify manteve 9.024 e a comparação de arquivos confirmou destino inalterado. O teste também cobre repetição com cache, substituição de quantidade, limpeza e execução sem publicação. A limpeza parcial mantém os órfãos. A fixture de legado passou a gerar um manifesto válido para o item mantido. Os tetos mais restritivos dos perfis e manifestos aplicáveis prevalecem.

## Estrutura e compatibilidade

| Domínio | Acima de 500 no HEAD | Após extração |
|---|---:|---:|
| tests | 34 | 0 |
| blender | 15 | 0 |
| src | 8 | 0 |
| tools | 8 | 0 |
| addons | 2 | 0 |
| **Total** | **67** | **0** |

O controle `tools/check_linhas.py` varre código rastreado e novos arquivos não ignorados. Conta comentários e linhas vazias com `splitlines()`. Há testes para subpastas, 500 e 501 linhas sem quebra final. Os limites dos documentos são independentes. O inventário usa `antes.tsv` e os caminhos atuais.

As extrações preservam as entradas de CLI, os imports de Blender como script e pacote, as fachadas de providers e a descoberta de testes. Entre os módulos separados estão transferência de armaduras, UV e bake, ferramentas TRELLIS.2, regras de contrato do verify, texturas e sockets Godot. Os testes grandes foram agrupados por comportamento, mantendo fixtures compartilhadas e scripts auxiliares de Blender. Para comparar coletas, a chave é o nome parametrizado com os marcadores, contando repetições. Mudanças de caminho acompanham o domínio extraído.

Mudanças funcionais incluem o diário de publicação, G11, observabilidade, isolamento, retenção, correções de botas, luvas e desempenho do rig e compatibilidade do addon. A versão de pipeline e distribuição subiu para 0.9.18 pela D6. O cache cobre os auxiliares de inferência e worker. Continuam vigentes `spec@7`, `manifest@8` e `motion_clip@1`, com leitura legada. Nenhum schema foi alterado.

## Ambiente e operação

Em `base` e `doctor.initial`, às 21h17 locais, Python 3.12.14, Blender 5.2.5 LTS, Godot 4.7.2, RTX 3060 Laptop, 6.144 MiB de VRAM e 4.417 MiB livres. RAM total 17.985 MiB, disponível 13.900 MiB, swap 4.096 MiB com 2.058 usados. Carga 1,03 / 0,84 / 0,77. Ext4 com 716 GiB livres. O volume físico do VHDX foi identificado como C pelo registro da distribuição, com 9.438.879.744 bytes livres na coleta inicial. A capacidade virtual não representa espaço físico disponível.

O limite configurado de 18 GB e o MemTotal do kernel têm semânticas distintas. 18 GiB equivalem a 18.432 MiB, enquanto 18 GB decimais equivalem a cerca de 17.166 MiB. O kernel expôs 17.985 MiB, 15 MiB abaixo do mínimo de 18.000. A diferença para o limite não foi atribuída a uma reserva específica. A guarda automática também exige 10.000 MiB disponíveis. Foram simulados total 17.999 e 18.000 e disponibilidade 9.999 e 10.000. A proteção permaneceu ativa em toda a matriz.

O doctor informa prontidão por rota, justificativa, memória, swap, VRAM, decisão de overlap, disco virtual e volume físico quando identificável. A consulta ao Windows é opcional. Antigravity/Gemini permanece integrado, com uso funcional confirmado pelo operador. A configuração ausente na sessão isolada é reportada como tal. O serviço externo não foi sondado, nenhum prompt foi enviado e o teste não mede saúde remota.

A leitura da configuração real em `read_only.json` registrou 397 raízes, 377 temporárias e 378 inexistentes. A referência anterior era 372 inexistentes. São retratos em momentos diferentes. A suíte usa estado e configuração temporários, preserva sandboxes definidos por fixtures de módulo e o acesso aos dados MPFB2 instalados. Para a simulação de retenção, as células indicam quantidade e bytes.

| Janela | Staging | Runs | Cache |
|---|---:|---:|---:|
| 30 dias | 362 / 2.338.296.425 | 495 / 8.826.190 | 655 / 552.758.262 |
| 14 dias | 1.101 / 30.251.320.563 | 2.402 / 55.315.603 | 2.374 / 12.100.534.826 |

Nenhuma remoção aplicada. Publicados, índice e ledger ficam fora dessas categorias. O GC aplicado requer uso exclusivo do estado e ignora entradas bloqueadas. Liberar bytes dentro do ext4 não implica redução imediata do VHDX.

## Inferência local e medições

SD1.5 foi executado duas vezes com `FORGE3D_CONCEPT_E2E=1` e lock. A segunda execução de `tests/test_concept_gpu.py` passou em 26,59 s pelo pytest. TRELLIS.2 foi acionado separadamente. As execuções de GPU foram sequenciais. As suítes e os renders de CPU concorreram por recursos. O tempo de parede inclui a espera entre amostras. VRAM é a memória ocupada global da GPU. RAM é MemTotal menos MemAvailable. Swap é total menos livre. Os picos em MiB são amostrados aproximadamente a cada segundo, sem atribuição exclusiva ao processo. Inferência e conversão são subetapas do provider.

A entrada foi `examples/concepts/teapot.png`, SHA-256 `66b0b8f7dd759e97d20665999885e0548f96c95dadee6bf9762ccd877c596b8c`. Na especificação original, single1 gerou malha, mas G15 detectou uma abertura interna de razão 0,04844 na silhueta. A execução saiu 3 e o resultado não foi publicado. Para os experimentos seguintes foi usada uma cópia spec@7 com `permitir_vazado=true` para a alça, 2.400 triângulos e LOD 100. É uma condição de entrada diferente, sem alteração dos limiares de QC. O lote original permanece reprovado nesse ensaio.

A matriz foi executada na cópia local `benchbase` da revisão intermediária 0.9.18, após a correção de integridade e antes das extrações. Todas as células usaram o mesmo PNG, seeds, BF16/512, 12 passos, SDNQ desligado e cache desabilitado. Os arquivos de estágio confirmam `trellis2_local`, com pico interno de 2.826,9 MiB nas oito inferências. O modo automático permaneceu serial. Cold indica subprocesso novo por item e warm indica processo residente por lote. No segundo item quente a carga registrada foi 0 s em ambos os lotes. A retenção integral dos pesos em VRAM permaneceu desligada. Os hashes dos GLBs finais variaram entre as repetições de cada seed. As medições não demonstram determinismo binário nessa rota.

| Ensaio | Parede (s) | VRAM livre inicial | VRAM pico | RAM pico | Swap pico | Amostras | Exit | Verify |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| sd1 | 39.12 | 4461 | 3983 | 7498 | 2120 | 34 | 0 | — |
| single1 | 373.16 | 4450 | 4731 | 8743 | 2307 | 351 | 3 | — |
| serialcold | 324.32 | 4454 | 4708 | 7921 | 2596 | 307 | 0 | OK |
| serialwarm | 379.46 | 4502 | 4676 | 15061 | 4096 | 362 | 0 | OK |
| autocold | 443.29 | 4579 | 4627 | 11495 | 4096 | 413 | 0 | OK |
| autowarm | 409.48 | 4462 | 4753 | 8976 | 3809 | 389 | 0 | OK |
| sd2 | 27.28 | 4635 | 3795 | 7727 | 3446 | 25 | 0 | — |
| single2 | 232.37 | 4638 | 4654 | 12946 | 3451 | 209 | 0 | OK |
| singlewarm | 250.59 | 4618 | 4653 | 12636 | 4021 | 227 | 0 | OK |

| Ensaio | Seed | Provider (s) | Inferência (s) | Conversão GLB (s) | Pós (s) | QC (s) | Estado |
|---|---:|---:|---:|---:|---:|---:|---|
| single1 | 20261110 | — | 74.18 | 16.91 | — | — | reprovado |
| serialcold | 20261110 | 96.14 | 70.25 | 15.11 | 47.08 | 0.44 | publicado |
| serialcold | 20261111 | 114.49 | 67.32 | 35.71 | 57.99 | 0.86 | publicado |
| serialwarm | 20261110 | 94.04 | 65.70 | 16.83 | 50.21 | 0.52 | publicado |
| serialwarm | 20261111 | 111.49 | 67.10 | 36.76 | 104.40 | 0.89 | publicado |
| autocold | 20261110 | 119.27 | 82.53 | 19.67 | 48.69 | 1.00 | publicado |
| autocold | 20261111 | 124.70 | 70.37 | 39.92 | 140.09 | 0.81 | publicado |
| autowarm | 20261110 | 99.78 | 70.43 | 17.45 | 74.38 | 1.12 | publicado |
| autowarm | 20261111 | 117.60 | 76.85 | 34.73 | 101.46 | 0.54 | publicado |
| single2 | 20261110 | 127.69 | 72.05 | 34.83 | 100.18 | 0.80 | publicado |
| singlewarm | 20261110 | 140.23 | 93.43 | 21.37 | 102.41 | 0.55 | publicado |


O lote serial sem worker foi o mais rápido desta amostra. A variação no pós-processamento foi grande. Um único lote por célula com carga de fundo variável é insuficiente para recomendar a troca do padrão. Nos dois ensaios com swap a 4.096 MiB, a margem amostrada chegou a zero. Recomendo manter BF16/512, uma tarefa GPU por vez e a proteção de RAM. GAP-071 permanece aberto. Não foi testado 1024 em blocos.

## Qualidade e aplicações

**Piloto de três partes.** Revalidação somente leitura do run `20261215T223113Z-2d59da` em `piloto.json`, exit 0. Foram medidos 23.640 triângulos, 16 imagens externas e 9 embutidas. As 25 entradas totalizaram 67.224.821 bytes antes de desduplicação, com 16 conteúdos distintos. As 9 embutidas têm correspondentes externos. G11 manteve 113,33 MiB de VRAM e três draw calls [estimado]. Bytes idênticos podem gerar alocações independentes conforme material, canal, uso e formato da engine. Não foi creditada economia por hash.

**Humanoide original.** Importações locais com SHA-256 de origem `14f93bc9b2243dd95542c8bf7e1d20204933f39b5be9c6aa6baafff6b6aea739`, altura 1,88 m, material PBR, orçamento 16.000, um LOD, seed 202612153 e oito clipes. Os previews são renders ortográficos no Blender em CPU. Para cada clipe mediu-se o maior deslocamento de vértice em 25%, 50% e 75% do intervalo em relação ao início, normalizado pela altura. Essa amostragem detecta animações estáticas, mas não exclui colisões em outros quadros.

**Roblox AA 80.** Em `roblox-aa-80`, run em 293,175 s, verify em 4,788 s, 15.760 triângulos, 16 ossos e 12.101 vértices importados, nenhum sem peso positivo. Um material, UV entre 0,00333 e 0,99667, 6 arquivos externos e 3 imagens embutidas. G11 idêntico em run e verify, com 38,67 MiB e uma chamada [estimado]. Em frente e costas a malha preservou a leitura da face, cabelo, juntas e filetes da armadura. Em corrida e conjuração a malha acompanhou o gesto. As mãos têm detalhe limitado. Os oito clipes apresentaram deslocamento em pelo menos uma amostra.

| Frente | Costas | Corrida | Conjuração |
|---|---|---|---|
| ![Frente](../.scratch/audit18/roblox-aa-80/frente.png) | ![Costas](../.scratch/audit18/roblox-aa-80/costas.png) | ![Corrida](../.scratch/audit18/roblox-aa-80/corrida.png) | ![Conjuração](../.scratch/audit18/roblox-aa-80/magia.png) |

**Studio.** No place de testes, a consulta em modo Edit encontrou a vitrine `_PilotQueenR2Showcase`. Cada variante R1 tinha dois MeshParts e dois SurfaceAppearances. Cada R2 tinha três de cada, 16 Bones e um Animator visíveis na consulta. Evidência em `studio.json`. A árvore não prova que os bytes sejam os do ensaio local. Nenhum arquivo foi enviado ao Roblox.

**Godot.** A CI usa 4.7.2 e 4.3. Os ZIPs oficiais foram confrontados com os SHA-512 publicados para [4.7.2](https://github.com/godotengine/godot-builds/releases/download/4.7.2-stable/SHA512-SUMS.txt) e [4.3](https://github.com/godotengine/godot-builds/releases/download/4.3-stable/SHA512-SUMS.txt). O SHA-256 do binário extraído foi comparado ao instalado e fixado no workflow. Ver `hashes`. O 4.3 exigiu substituir a escala local de Basis pelo produto à direita com uma base diagonal, consultar os metadados opcionais do renderizador dinamicamente e incluir a cena explícita no GLB sintético de ressincronização. Os probes preservam os asserts de importação, loops, colisão e sockets.

**Botas.** Dois testes falharam também no arquivo de referência restaurado do HEAD em sandbox, conforme `boothead`. Um loft simples era reconstruído indevidamente e uma sola com cavidade passava de 1.260 para 1.296 faces. O ajuste distingue o leque simples do anel interno, reserva o custo da parede dupla e leva a folga solicitada em conta no piso. Os quatro casos de geometria, colisão e UV passaram em `boots4`.


## Medições após as extrações

Em `single2` o preflight encontrou TRELLIS.2 local, torch 2.9.1+cu128 e 4.644 MiB de VRAM livre. A execução real sem worker produziu 2.376 triângulos. Em `singlewarm`, com processo residente, foram 2.364. Os dois runs saíram 0, com pós-processamento Blender e verificação independente. Não houve cache ou troca de provider. A tentativa de remoção de faces internas foi descartada pelo próprio conversor quando perfurou o bruto. Os relatórios do provider e os hashes dos GLBs ficaram preservados. O G11 completo foi igual entre run e verify nos dois casos e nos quatro lotes de duas entradas.

**Godot AA em 2K.** As duas tentativas ultra em 4K atingiram o limite de 900 s no Blender. O run terminou com código 5 em 1.802,398 s (ver `queen.log`). O artefato ultra desse perfil ficou sem validação. Para medir o custo de uma rota mais leve, usei a mesma fonte com qualidade hero (2K) e mantive o perfil godot4-aa. Em `godot4-aa-hero`, o run levou 351,586 s e o verify 7,155 s. O Blender importou 11.890 vértices, 15.760 faces trianguladas, 56 ossos e um material. Zero vértices sem peso positivo. UV entre 0,00150 e 0,99776. Os oito clipes moveram a malha. Nos renders a pose de repouso tem braços mais abertos que a variante R15. Costas e placas do tronco mantiveram continuidade nas vistas inspecionadas. Os dedos merecem revisão em close, sobretudo na conjuração.

| Frente | Costas | Corrida | Conjuração |
|---|---|---|---|
| ![Frente](../.scratch/audit18/godot4-aa-hero/frente.png) | ![Costas](../.scratch/audit18/godot4-aa-hero/costas.png) | ![Corrida](../.scratch/audit18/godot4-aa-hero/corrida.png) | ![Conjuração](../.scratch/audit18/godot4-aa-hero/magia.png) |

**Renderização medida.** No Godot 4.7.2 com OpenGL 3 e llvmpipe por software, a cena isolada registrou 15.760 triângulos visíveis, uma chamada e aumento de 54.530.044 bytes, cerca de 52,00 MiB, no contador de texturas. G11 previa 33,33 MiB [estimado] para sete entradas de quatro conteúdos distintos. A diferença de 18,67 MiB indica que a hipótese de compressão pode subestimar a alocação nesse backend. O contador de software não mede a VRAM física da RTX. Mantive os limites e recomendo calibrar por formato e driver antes de atribuir economia a hashes. O medidor agora reutiliza a leitura de G11, inclusive engine, bytes e imagens embutidas. A igualdade das métricas foi verificada em `render-final.json`, `run.json` e `verify.json`.

**Roblox em Play.** Com autorização para o stage de testes, consultei a câmera inicial do cliente em três amostras, espaçadas por 0,5 s, via SceneAnalysisService. Cada uma reportou 151.374 triângulos e 27 draw calls opacas na cena completa. Os centros das dez MeshParts da vitrine estavam no enquadramento. Esse dado inclui o resto da cena e não separa o custo do modelo. A sessão voltou ao modo Edit. Ver `studio-play.json`.

**Luvas.** Antes da correção, quatro falhas foram reproduzidas em `22db218` (`gloves-base` e `vam-base`). A subdivisão seguida por triangulação de polígonos com pontos colineares duplicava faces. Uma tentativa de fechar aberturas depois de posicionar a luva fechou também o punho e foi descartada. A solução bissecta cada triângulo pela mediana, reserva margem para a segunda subdivisão e refina localmente a folga com BVH, rejeitando deslocamentos que atravessem o corpo. O diagnóstico mede a malha final. Os 16 casos de luvas, botas e armadura passaram juntos em 43,20 s (`luvas4`). As medidas abaixo usam o mesmo driver com instrumentação entre as operações (`tra0`, `trh0` e `trh.log`).

| Indicador nas fixtures | Antes | Depois |
|---|---:|---:|
| Faces duplicadas após a primeira subdivisão no teste de constrição | 5 | 0 |
| Folga projetada mínima na mão de cinco dedos | 2,648 mm | 3,520 mm |
| Gênero máximo na fixture com furo | 3 | 0 |
| Aresta máxima na mão esquerda com braçadeira | 66,061 mm | 38,790 mm |

Os dois volumes da braçadeira são positivos. Nenhum triângulo colidiu com o corpo e nenhum vértice penetrou a malha. A maior aresta da mão direita mediu 48,023 mm. A bateria inclui UVs, fechamento e limites de triângulos. São medições nas fixtures, sem extrapolação a todas as peças do operador.

**Pesos geodésicos.** Uma execução intermediária sob carga mediu 2,034 s (`blender2`), acima do limite original de 1,2 s. O perfil mostrou avaliações repetidas de lado, parentesco e elegibilidade. O código reutiliza o lado por nome, o parentesco por chamada e a elegibilidade por vértice em cada passo. O teste isolado mediu 0,8334 s para 11.360 vértices e a seleção passou nos três casos (`geofinal`). Em nova execução integrada o mesmo caso mediu 0,7578 s (`geo341.json`). Na execução final foram 0,8275 s (`geo352.json`). O limite continua em 1,2 s. A carga de fundo variou entre ensaios. O ponto de substituição da tentativa voxel foi preservado na fachada após a extração e os quatro casos passaram (`wave`).

## Evidências dos testes

- A coleta original teve 1.449 casos e a inicial sem Blender nem GPU passou em 1.141. A coleta final tem 1.480, com 31 novos, sem perda de nomes ou marcadores antigos. A comparação dos multiconjuntos está em `compare1480.log`.
- O corte no meio de um caractere UTF-8 e a coincidência do identificador de transação com outro campo falharam em `redledger`. Os 17 testes de recuperação, publicação e compatibilidade passaram em `greenledger2`. Também reproduzi interferência entre duas sondagens de escrita do doctor no mesmo processo (`p0final`, `redpreflight`). Elas usavam o mesmo caminho por PID. Agora usam temporários independentes. Os 40 testes de publicação, operação, recuperação e sync passaram juntos em 16,24 s (`p0final2`), com três repetições adicionais de G11 concorrente aprovadas (`repetircorrida`).
- Publicação, operação e UI passaram nos ensaios de regressão (`green2`, `greencli`). A simulação de GC protege também subdiretórios com manifesto publicado e raízes redirecionadas por link (`redgc`, `greengc`). Há diagnóstico de contagens com `forge3d allowlist diagnostico --json` e resumo por tipo com `forge3d gc --dry-run --manter-dias 30 --json`. A conferência SHA-256 da allowlist real passou. O conteúdo e credenciais não integram o relatório.
- A suíte dirigida de MoCap e R15 passou em 28 casos (`mocap2`), com Motor6D, Bone, G12–G14, G16, clipes e cadeia cinemática. Os 25 casos de MPFB2, armaduras, cabelo e botas passaram em `armorfinal`. O HEAD também falhava em três ajustes da armadura (`smartbase`). Os oito casos de botas e ajustes, inclusive sola triangulada sem centro e com centro, passaram juntos em `smart2`.
- Os 39 casos de Godot 4.7.2, incluindo materiais, LOD, colisão, importação, animação e MoCap, passaram em `testgd4.7.2`. A suíte completa no 4.3 também passou em 39 casos em 117,30 s (`compat-final`). Os quatro probes que falhavam no 4.3 passaram nas duas versões (`probes4.3`, `probes4.7.2`). Os cinco testes do medidor passaram em `greenbench`.
- A seleção de `bash tools/ci.sh` passou em 1.170 casos em 274,09 s (`ci1480.log`). Ruff passou. Mypy verificou 126 arquivos sem erro. Contexto, contratos P0 e teto global passaram. A verificação do wheel fora do repositório em v0.9.18 passou com `CI_DIST_OK` (`dist1480`). O SHA-256 da allowlist original permaneceu igual (`allow1480`). As execuções são locais. Nenhum workflow remoto foi disparado.
- A primeira execução de Blender (`blender1`) teve 13 falhas, 290 aprovações e 6 casos ignorados por visibilidade do MPFB2. A segunda (`blender2`) teve apenas a falha de tempo do rig, com 308 aprovações e nenhum caso ignorado. `blender3` passou nos 309. Na árvore final, `bash tools/ci_verify.sh` aprovou os 309 testes Blender em 1.780,29 s, sem falhas nem casos ignorados. O verify aceitou o destino íntegro e recusou o arquivo adulterado com código 3. O Godot 4.7.2 confirmou importação, corpo, shape e eixos de rig. Resultado `CI_VERIFY_OK` em [verificacao](../.scratch/audit18/verificacao).
- As seleções disjuntas de CI e o teste de SD1.5 cobrem os 1.480 casos coletados (1.170 + 309 + 1). As inferências TRELLIS.2 foram medidas separadamente. `tools/conformidade.py`, `git diff --check`, `tools/check_linhas.py` e `tools/check-contexto.sh` passaram. [Conferência de fechamento](../.scratch/audit18/fecho.log).

## Limites operacionais e recomendações

O último preflight (`doctor-fecho.json`) às 22h49 locais retornou 0. TRELLIS.2 pronto, 4.440 MiB de VRAM livres, 14.359 MiB de RAM disponíveis e 968 MiB de swap livres. Restavam 767.458.140.160 bytes no ext4 e 7.890.952.192 bytes no volume físico do VHDX, cerca de 7,35 GiB. Valores momentâneos, com outros processos em execução. A pasta de evidências foi preservada.

1. Manter a configuração de memória e o agendamento serial atuais. Monitorar a folga física antes de novos lotes. Usar a simulação de retenção para planejar espaço.
2. Para a personagem medida, usar 2K como referência validada. Investigar o custo do bake 4K com telemetria por mapa antes de rever o tempo máximo. Não houve validação 4K nesse perfil.
3. Manter leitores de produção sob o protocolo de lock. Não depender de leitura simultânea de caminhos fixos durante as trocas.
4. Para medir o custo individual no Roblox, será necessária uma cena isolada com o artefato identificado. No Godot, repetir a medição no backend de produção. A integração remota Antigravity/Gemini permanece conforme relatada pelo operador.

As publicações dos testes ficaram em destinos temporários locais. Os jogos consumidores, os modelos e as configurações reais foram preservados. Sem envio de assets, push ou alterações no Windows ou WSL.


## Reprodução e evidências

A partir da raiz em ext4, os comandos abaixo usam o ambiente local descartável. Reexecuções de inferência precisam de diretórios novos. Os scripts de auditoria usam criação exclusiva de diretórios. Preserve a pasta de evidências para comparar com os resultados descritos aqui.

```bash
source .scratch/audit18/env
.venv/bin/forge3d doctor --json
.venv/bin/python tools/check_linhas.py
.venv/bin/python tools/conformidade.py
.venv/bin/python -m pytest -o addopts= -q tests/test_integridade_18.py tests/test_operacao_18.py tests/test_recuperacao_18.py
.venv/bin/python "$A/matriz.py" sd_repeticao single_repeticao
.venv/bin/python "$A/matriz.py" serialcold_r autowarm_r autocold_r serialwarm_r
FORGE3D_CYCLES_DEVICE=CPU SUFIX=-repeticao .venv/bin/python "$A/queen.py"
FORGE3D_CYCLES_DEVICE=CPU SUFIX=-repeticao .venv/bin/python "$A/heroi.py"
unset PYTHONPATH
bash tools/ci.sh
FORGE3D_CYCLES_DEVICE=CPU bash tools/ci_verify.sh
UV_OFFLINE=1 bash tools/ci_dist.sh
git diff --check
```

Os registros `bench.initial`, `bench.matriz` e `bench.final` contêm os tempos de parede e códigos de saída. [Métricas em JSON](../.scratch/audit18/medicoes.json) agrega tempos e memória. Cada subpasta guarda o preflight e amostras. Para lotes há ainda YAML, stdout, stderr e resultado de verificação quando aplicável. Já `state/staging/<run_id>/<id>/bruto/i23d_resultado.json` identifica provider, precisão, resolução, passos e tempos internos. Os arquivos `views.py`, `views.json` e `vista.json` registram procedimento, entrada e medidas visuais. O histórico curto está em [progresso.md](../.scratch/audit18/progresso.md).
