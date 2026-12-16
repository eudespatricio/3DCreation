# 0.9.19 em desenvolvimento · estudo de qualidade e portabilidade

Sessão privada de 16/12/2026, D148. Base local 0.9.18 sobre HEAD 22db218,
incluindo alterações anteriores sem commit. A versão invalida cache por D6.
Sem mudança de schema, política de publicação ou limites de QC. Sem release.

[Procedimento reutilizável](qualidade-019.md). Evidência local fora da distribuição
em `.scratch/qualidade019/sp2358/relatorio.html`, com galeria, inventários e retomada.
Não versionar o ZIP, entradas privadas, manifests ou os laudos locais.

| Medição nos GLBs | Metros AA | R15 skinned |
|---|---:|---:|
| Triângulos / teto | 15.760 / 16.000 | 15.760 / 16.000 |
| Ossos / clipes / materiais | 56 / 8 / 1 | 16 / 8 / 1 |
| G16 corrida, controle → W1 | 5,9819 → 2,6916 | 5,9849 → 2,6891 |
| P99 na corrida | 1,5183 → 1,5252 | 1,5621 → 1,5648 |
| Arestas de corrida acima de 3× | 15 → 0 | 14 → 0 |
| Máximo global W1 | 4,4787 | 3,4680 |
| G3 cobertura | 46,21% | 55,65% |

W1 modifica exclusivamente pesos e índices de juntas sobre os arquivos já acabados.
A publicação privada recalculou QC e G11 e passou em verify. Reabertura dos GLBs
extraídos em Blender 5.2.5 LTS, teste métrico no Godot 4.7.2 headless, R15 offline.
A recomendação é testar a variante em jogo. Persistem interseções, mãos unidas e
olhos pintados. Direitos e mérito artístico precisam de revisão independente.
Não vender, não anunciar compatibilidade com Studio ou desempenho em engine.

No corte distal da mão a redução de cascas e o voxel precedem a perda de movimento
na poda. Nova avaliação deve preservar topologia antes de distribuir pesos às falanges.
Ajustes de material e UV validados em testes dirigidos ainda exigem bake integral de
piloto por perfil, mantendo os controles e vistas. O ensaio 2K parou pela guarda de
memória. Não foi executado 4K. A rodada diurna inclui confirmar o caminho em blocos,
custos por mapa e consumo, e avaliar separadamente a candidata de maior detalhe.

Os ensaios de CPU usaram recursos limitados e ambiente isolado. A suíte dirigida
foi repetida após corrigir a exposição do MPFB e os testes de importação.
A CI foi interrompida por pressão de RAM no host e exercitada por seleções.
Registro por caso em cobertura.json, sem aprovação por omissão. A medição gráfica
com driver real e a suíte ci_verify completa continuam pendentes de janela segura.

## Fecho privado de 16/12/2026 · D149

Este registro complementa a sessão anterior. A avaliação abaixo substitui as pendências de
reprodução 2K e portabilidade anteriores. Galeria, diário, receita, logs, hashes e artefatos
locais em `.scratch/qualidade019/fecho-20261216-080548/relatorio.html`. Esses arquivos não
fazem parte da distribuição. A árvore de entrada tinha 261 caminhos locais sobre 22db218.
O inventário inclui os hashes de entrada e de saída. Sem commit, tag ou sincronização.

### Engenharia e uso em jogo

Amostras medidas nesta sessão, salvo A e W1, controles históricos reabertos. W1 troca
apenas pesos e índices. Os controles integrais refazem a rota import com a mesma alta,
cinco imagens, semente, altura de 1,88 m, orçamento de 16.000 triângulos e oito ações.
Validate, plan com orçamento de cena, run sem cache, sem sobreposição e sem worker
residente, seguido de verify. Blender 5.2.5 LTS em Cycles CPU. Um material e atlas reais
2048² nos dois perfis, hero no Godot AA e ultra no Roblox AA 80. Sem exceções de QC.

| Lote | Triângulos | Ossos | CLI em s | Pico G16 do GLB | Corrida | P99 corrida |
|---|---:|---:|---:|---:|---:|---:|
| Godot integral g4 | 15760 | 56 | 206,61 | 4,4787 | 2,6916 | 1,5252 |
| R15 integral r4 | 15760 | 16 | 229,01 | 3,4680 | 2,6891 | 1,5648 |
| Game Ready g11 | 15928 | 56 | 291,84 | 3,4414 | 2,6916 | 1,4882 |
| Game Ready r11 | 15928 | 16 | 286,49 | 3,1736 | 2,6891 | 1,5085 |
| Premium p13 | 29642 | 56 | 333,06 | 3,6216 | 2,4648 | 1,4638 |

O tempo cobre os quatro comandos e não é um benchmark de inferência. Controle integral
repete a W1 em G16. A corrida de A atingia 5,9819× e 5,9849×. Nenhuma aresta acima de
3× na corrida G16 das candidatas. A varredura adicional de todas as arestas em 284
quadros a 24 fps por variante encontrou picos globais de 3,468×, 3,358× e 4,985×,
respectivamente em g11, r11 e p13. As amostragens têm filtros diferentes. As séries de
contatos mostram interseções em cabeça, ombros e articulações. A correção de raiz reduz
o afastamento na caminhada a menos de 1 mm e preserva fase aérea na corrida. A deriva
horizontal em ciclos sem deslocamento continua relevante. Mesmo o melhor avanço constante
em mínimos quadrados deixa resíduos. Validar o controlador de locomoção e IK antes de
aceitar closes em movimento.

### Anatomia e aparência

A limpeza de cascas já une ou elimina informação antes da remalha voxel. Provas de
preservação e refinamento local não recuperaram cinco dedos funcionais. A solução C11
usa somente mãos e pesos da base MPFB local CC0, ajustados na origem aprovada por hash.
O script privado participa da chave e não ativa enxertos em outras anatomias. Recusa
contornos múltiplos, ponte não manifold e hashes divergentes. A variante Godot tem
30 falanges com vértices dominantes (mínimo 6 por osso), antes 20 sem efeito.
Em conjuração, picos de 53,2 a 69,0 mm nas falanges distais em relação às palmas.
Sem pares de triângulos atribuídos às falanges na varredura de g11 e p13. A mão R15
acompanha o punho. Não há falanges R15 independentes ou piscadas nos olhos pintados.

A área UV frontal da cabeça Godot sobe de 2,18% para 7,05%. A densidade nas mãos
passa de 913 para 1339 px/m e na cabeça de 869 para 1035 px/m. Closes de rosto e mãos,
luz rasante, silhueta e armação no relatório. A primeira solda, uma correção que
invadiu a gola e o primeiro close Premium foram rejeitados visualmente apesar de QC.
Ainda há aparência uniforme no cabelo, perda de detalhe na braçadeira e limitações no
alinhamento da boca em p13. A hipótese de 30–60 mil triângulos não é uma meta rígida.
P13 preserva mais geometria da alta, sem subdivisão, e tem mínimo de 21 vértices
dominantes por falange. É estudo de detalhe privado. A revisão C16 para jogo está documentada abaixo.

Os primeiros bakes foram interrompidos por RAM física, sem elevar timeouts. Amostragem
bilinear em faixas e descarte de temporários reduziram a pressão. A prova de manchas sem
preencher fundo usa fixture com alfa e reabertura. No piloto opaco houve dilatação real.
BaseColor sRGB, normal e ORM lineares. Os três PNGs externos de cada candidata conferem
byte a byte com o GLB. O teste do segundo cálculo de piso teve erro máximo zero em
852 quadros. A bancada releu e renderizou montaria quadrúpede e bule de alça vazada.
Faltam fixtures verificadas de armadura pesada humana e de metal com vidro.

### Engines, produto e autorização

Godot 4.7.2 e 4.3 em projetos descartáveis com addon. Malhas métricas com 56 ossos,
sete sockets, loops de idle, walk e run, escala e orientação, caixa UCX separada,
cápsula do CharacterBody3D e somente LOD 0. Teste gráfico explícito e janela OpenGL 3
com llvmpipe, sem sombras, uma chamada visível por personagem isolado. Sem extrapolar
para RTX ou jogo. Studio em Edit, Play temporário e Edit restaurado. O corpo de referência
R2 existente no place mediu uma chamada e 15.760 triângulos isolado, sem tracks em
reprodução. Sem vínculo com as candidatas. O novo GLB R15 em studs só foi testado offline.
Nenhuma gravação do place ou criação de IDs.

Prévia Game Ready com 31 arquivos e Premium com 16. Leitura sob lock, checksums externos
e internos, extração separada, verificação independente e reimportação em Blender.
O editável privado é uma cena reconstruída do GLB Premium, com três imagens empacotadas
e oito ações, sem arquivos da alta ou histórico da modelagem. Proveniência detalhada no
relatório de acesso restrito. A declaração de origem do lote não basta como cadeia de
titularidade. Confirmar imagens, malha, movimentos e termos das dependências usadas na
produção, especialmente nvdiffrast e nvdiffrec. Integração em jogos e distribuição
independente exigem análise separada. Prévia privada, sem escolha de licença comercial.

### GAP-071 e GPU

A simulação de parâmetros comprova encaminhamento a cada subprocesso e o estágio final
deixa explícito que recebe quantização, mas não recarrega o pipeline. BF16 1024 ausente.
Preflight Q8_0/512 aprovado com pesos locais. Frente única, seed 202612153, 12/25/25,
20.000 tokens e atlas 2048. Na RTX 3060 Laptop, o monitor interrompeu a carga de
Sparse Structure após 15,43 s por 3892 MiB de RAM livres no Windows. Não foi um erro de
QC ou comprovação de falta de VRAM. Sem malha nova ou comparação válida com a cascata.
Não avançar com a cascata, multivista, híbrido, p5b, retexturização, multipartes ou 4K
enquanto faltar margem para as cargas. GAP-071 continua aberto.

### Revisão da animação após inspeção dos filmes · 16/12/2026

**A dupla C16 substitui C11 como candidata Game Ready para testes locais.** A identificação
dos lotes é g16 e r16. G16 em maiúsculas continua designando a grade de avaliação.
A reprodução de C11 mostrou um problema no quadro final de death. A cabeça já tocava
o piso, mas o peito continuava suspenso. A revisão distribui o apoio entre diferentes
regiões e ajusta as rotações durante a queda. É opt-in no mesmo piloto privado por hash.
A chamada de produção usa o script completo v16post.py, incluído na chave de cache.
Nenhuma troca de clipe por edição do GLB entregue.

A primeira implementação foi rejeitada antes da publicação. A reabertura de GLB tinha
chaves em todos os quadros. A curva original com interpolação Bézier tinha 25 chaves.
A troca de interpolação afetava canais não ajustados. O teste curto reproduziu a
divergência. A correção amostra antes de escrever e só lineariza os canais tratados.
Conferência de alturas em cada quadro com tolerância de 0,1 mm. Novos validate, plan,
run sem cache e verify nos dois perfis. Mesmas câmeras, 15.928 triângulos, 56 e 16
ossos, um material, mapas PBR 2K e oito ações. O tempo dos quatro comandos foi de
268,23 s para g16 e 285,10 s para r16. Reabertura em Blender 5.2.5 LTS.

| Medida na malha reaberta | g11 | g16 | r11 | r16 |
|---|---:|---:|---:|---:|
| Peito acima do plano no fim da queda em mm | 91,24 | 7,02 | 132,06 | 2,12 |
| P99 denso da queda | 1,4611 | 1,4575 | 1,4801 | 1,4699 |
| Maior número de pares simultâneos na queda | 0 | 0 | 14 | 1 |
| Pico global na grade G16 | 3,4414 | 3,4414 | 3,1736 | 3,1736 |
| Máximo da corrida na grade G16 | 2,6916 | 2,6916 | 2,6891 | 2,6891 |

As alturas medem a menor coordenada de vértices dominados por Chest ou UpperTorso.
Ainda há rigidez no apoio dos braços. As limitações de ombro, pescoço e deslizamento
descritas acima continuam. Na Premium, o mesmo ensaio aumentou o pico de interseções
na queda de 19 para 26 pares. Rejeitado. P13 permanece uma prévia de detalhe com
apoio insatisfatório na queda. Consultar os filmes completos no relatório local.

Teste GPU de concept separado de GAP-071 e da CI Blender. Pré-voo local SD 1.5 passou.
A guarda encerrou o grupo após 18,86 s a 4.240 MiB de memória física disponível no
Windows. Sem PNG. Não registrar esse caso como aprovado. Reservar uma janela com
mais memória disponível antes de reavaliar qualquer inferência.
