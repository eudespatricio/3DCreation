# Avaliação privada de personagens · 0.9.19 em desenvolvimento

D1 autorizado para produção em jogos e distribuição independente. Manter spec@7, manifest@8 e motion_clip@1.
Congelar entrada, pose e câmera. Conferir GLB, pesos positivos e relevantes (≥ 0,05),
descendentes, deslocamentos e picos por clipe na grade de G16. Comparar com renders Cycles CPU.
Só localizar a simplificação de dedos quando houver evidência de separação anatômica.
Proteger a forma em punhos fechados e olhos pintados. Preservar alfa no salvamento sem dilatação.
Testar cortes de UV e transições de material sem relaxar cobertura, limites nem deformação.
D6 invalida artefatos anteriores ao mudar pesos ou pixels.

O pacote de avaliação fica em estado privado novo. Exigir verify sob o lock do destino,
malhas autocontidas, unidades explícitas e hashes. Reabrir em processo limpo e testar clipes.
Aprovação técnica, portabilidade, revisão visual e direitos são decisões independentes.
Sem licença de redistribuição definida, só cabe prévia interna identificada.

## Diagnóstico reutilizável

Em diretórios novos de trabalho privado, rode na raiz do repositório com o ambiente isolado.
Somente entradas locais autorizadas. Os diagnósticos não alteram o destino nem substituem verify.

~~~bash
.venv/bin/python tools/auditar_rig.py "$GLB" "$ANALISE"
.venv/bin/python tools/auditar_superficie.py "$GLB" --metros 1 > "$ANALISE/superficie.json"
.venv/bin/python tools/bancada_qualidade.py "$MATRIZ" > "$ANALISE/bancada.json"
~~~

O primeiro lê o rig simples com skin, registra influência direta acima da tolerância de G16
(10⁻⁶), descendência relevante, desvio angular desde a primeira chave, assimetria, deslocamentos
por dominante na grade G16, picos e mapas XY/ZY. O segundo requer uma primitiva skinned com
triângulos, mapa normal, baseColor e ORM embutidos e atlas não sobreposto. Use 0.28 para studs.
Mede distâncias de borda entre ilhas distintas por segmentos, densidade por região e médias de
centroides. A matriz JSON mapeia classe a caminho de manifesto ou null. Uma segunda anatomia
e um objeto vazado são controles mínimos. Revisão artística nunca deriva só de hashes e G16.

No Blender 5.2.5 LTS, com Cycles em CPU, use arquivo JSON com glb, out e render (lista de
frente, costas, tres_quartos, corrida, magia, mao_L, mao_R, rosto, argila, wire, rasante, pico).
Para B passe referencia igual ao dicionário cameras de inspecao.json de A. Cada pasta precisa
começar vazia. O índice imagens.json liga o conjunto efetivamente renderizado ao SHA-256 do GLB.
Para conferir sem render, forneça ficha da variante do pacote no mesmo JSON, sem render.

~~~bash
blender -b --factory-startup -t 4 --python-exit-code 1 -P tools/inspecionar_personagem.py -- "$JOB"
~~~

## Prévia em área privada

Use FORGE3D_HOME e FORGE3D_CONFIG novos, em ext4, e destinos de avaliação separados.
Os exemplos pressupõem publicação via staging, permissão de leitura e QC aprovado.

~~~bash
.venv/bin/forge3d verify "$METROS" --json
.venv/bin/forge3d verify "$STUDS" --json
.venv/bin/python tools/pacote_privado.py "$METROS" --r15 "$STUDS" --galeria "$GALERIA"
~~~

Somente uma publicação por variante, mesmo ID, um material, pivô base, skin contínua,
GLB autocontido e mapas incorporados iguais aos PNGs. A galeria usa subpastas Metros e R15
com os índices e renders de cada variante. R15 e galeria são opcionais. O ZIP contém apenas
a lista permitida. O fluxo confere cada publicação sob lock, monta staging privado, verifica
hash e conteúdo extraído antes de dar nome final, sem reutilizar a pasta do operador.

A verificação de comprador é independente do empacotador. Reabra em Blender limpo os GLBs
de comprador/, confira imagens, transformações, unidades, animação e contatos. No Godot use
tools/godot_anim_check.gd em modo headless. Após testar é possível repetir com --provas
apontando a JSON por variante com sha256 hexadecimal, blender (versão) e godot (opcional,
só Metros). Isso transcreve uma declaração de teste vinculada aos bytes. Preserve os laudos
fora do pacote. O empacotador não valida direitos, não estabelece autoria e não oferece
uma opção de liberação para venda. Revisar termos de entradas, saídas, créditos e cada canal.

## Alterações de pipeline

D148 mantém os contratos e altera a chave de cache pela versão 0.9.19. O fallback das
falanges considera as famílias que participam de pontes em vez de simplificar todos os dedos.
A suavização dos pesos do joelho atua em vizinhos curtos do mesmo lado. O ajuste UV verifica
também as mãos sem exigir cota. Uma armadura prévia em import impede nova orientação só da
malha e criação duplicada de rig. O acabamento preserva pixels sem dilatação e transparência.
FORGE3D_BAKE_TELEMETRIA=1 registra por passe nome, dispositivo, segundos e pico cumulativo
de RSS em KiB no Linux. O dado não deve entrar na identidade do asset.

## Reprodução privada do ensaio anatômico

A partir de D149, o hash de um `FORGE3D_BLENDER_SCRIPT` explícito participa de D6. Mantenha
o script fixo durante a execução e registre com ele os hashes dos módulos e dados auxiliares.
Os módulos de estudo são opt-in. Nenhum arquivo do MPFB ou das imagens de entrada vai no wheel.

1. Congelar insumos e controlar o mesmo GLB com os dois perfis e destinos novos. Usar CLI
   local sem cache, overlap ou worker residente. Inspecionar o GLB reaberto com câmeras fixas.
2. Estudar a anatomia em várias seções. Não inferir cinco dedos pela contagem em um plano.
   Preservar o fluxo habitual para anatomia não inspecionada. Em cópia descartável já
   decimada, `maos_template.carregar` verifica a base e os pesos. O preparo da receita privada
   ajusta os marcos, solda anéis simples, transfere as influências antes da normalização e
   reserva triângulos para a nova topologia. Abortar se a geometria ficar incompatível.
3. Usar `fator_maos` somente na variante estudada. O ajuste isola triângulos de UV extremos
   antes do empacotamento. Em falha das guardas recupera as UVs anteriores. Validar também a
   área do rosto, a densidade efetiva por região e as imagens sob iluminação rasante.
4. `dedos_contato.flexao_maos_livres` atua em cópia das chaves procedurais para este uso.
   Não aplicar a objetos segurados ou MoCap. `apoio_malha.apoiar` altera somente a altura
   da raiz em oito ações conhecidas, preservando suspensão da corrida. Não trava a passada
   horizontalmente. Exigir G16, revisão de contatos e teste do ciclo de locomoção na engine.
5. Para `tools/varrer_movimento.py`, enviar ao Blender uma lista JSON de objetos com
   `glb`, `metros` (1 ou 0.28) e `saida`. Para `tools/provar_maos.py` usar `glb` e `out`
   novo por prova métrica AA. Este último mede os vértices em relação à palma e registra
   influências diretas, dominantes e por descendência. As varreduras não substituem G16.
6. Ao criar prévias do estudo, usar `tools/pacote_privado.py --maos-mpfb` somente se a
   procedência dos dados foi confirmada. A opção registra a origem, sem liberar venda.
   Antes de usar externamente exigir prova independente da declaração de importação.

A receita completa, arquivos de job, logs e referências ao material particular ficam no
diretório restrito de avaliação. A versão corrente segue com spec@7, manifest@8 e motion_clip@1.
