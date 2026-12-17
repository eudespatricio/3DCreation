# Forge3D Studio — Eudes Patricio · desenvolvimento 0.9.21

D151 mantém spec@7, manifest@8 e motion_clip@1. Esta revisão separa a avaliação privada da produção.
A única autorização positiva da política é uma simulação com geometria procedural e atlas do teste
`tests/fixtures/licenca_bloco.yaml`. Nenhum personagem, entrada externa, lote genérico ou edição Premium
recebe aprovação por analogia. A execução de referência para promoção precisa corresponder ao SHA final.

## Auditoria

```bash
.venv/bin/forge3d audit-licenses
.venv/bin/forge3d audit-licenses --ci
.venv/bin/forge3d audit-licenses --completo --rastros "$RASTROS" --json > "$PRIVADO/inventario.json"
.venv/bin/forge3d audit-licenses --destino "$SAIDA" --json
FORGE3D_FINALIDADE=game-ready .venv/bin/forge3d plan "$SPEC"
FORGE3D_FINALIDADE=game-ready .venv/bin/forge3d run "$SPEC" --no-cache
FORGE3D_FINALIDADE=game-ready .venv/bin/forge3d verify "$SAIDA"
.venv/bin/forge3d audit-licenses --finalidade game-ready --pacote "$SAIDA" --json
.venv/bin/forge3d audit-licenses --finalidade game-ready --zip "$ZIP" --json
```

Use caminhos locais ext4. Omita a opção de rastros se ainda não coletou os registros por processo.
Com a opção, a auditoria reprova diretório vazio, nomes restritos nos módulos, bibliotecas ou eventos e
origem ou hash divergente na telemetria do raster. Um processo anterior sem esse campo fica registrado
com raster falso, sem atestado. Não confundir ausência de telemetria com ausência de execução. Crie a pasta privada com umask 077. Para reproduzir a prova controlada use
`tests/test_licencas021.py::test_entrega_controlada`, que aponta a saída para um estado temporário.
O verificador de ZIP funciona offline no núcleo instalado com a mesma política. Retorno 0 significa
que a operação solicitada passou, 5 indica recusa de licença, 2 indica argumentos inválidos.
Um inventário bem-sucedido não qualifica ativos. A finalidade do pipeline é `avaliacao` por padrão.
Use `jogo` para integração monetizada, `game-ready` para arquivos extraíveis ou `premium` para fonte editável.
Cada caso exige nova validação. O empacotador de prévias só atende à inspeção privada.

`src/forge3d/politica.json` fixa a receita sem destino, hashes dos arquivos publicados, transformações, binário e licenças
do Blender e distribuições de produção. A seção componentes inclui identificadores locais LicenseRef
e resumos SHA-256 de descritores canônicos de origem e texto. Os hashes dos arquivos efetivos estão em
nucleo, blender e transformacao. O recibo associa o manifesto canônico, a política, as entradas,
a transformação, o ambiente, os arquivos e o NOTICE. O manifesto não inclui o recibo.
A ativação usa o lote recuperável da publicação. A verificação lê versões antigas sem promoção automática.
A política local precisa ser uma cópia confiável. Os hashes detectam divergência em relação à referência,
sem assinatura de titular ou certificação do host. Para resolver uma recusa, revisar as fontes, revisões,
obrigações e usos com o titular, registrar os textos e hashes, ampliar a política e os testes e regerar.
Alterar o nome ou declarar autoria de um GLB não resolve a origem.

O SBOM distingue metadados parciais e payload registrado em RECORD. O modo completo lê conteúdo e referências
estáticas das raízes alcançáveis, incluindo seletores de venv, repositório, scripts, modelos e plugins.
A cobertura não é exaustiva para chamadas construídas em execução, arquivos sem RECORD, bibliotecas do sistema,
processos externos e licenças de serviços. O relatório por destino enumera hashes e conteúdo declarado dos GLBs.
BLEND requer abertura isolada e inspeção de dados ligados. Não distribuir o SBOM privado.

## Instalação técnica offline

O ambiente anterior serve apenas como fonte local. Use Python 3.12 em Linux e destino inexistente.
O preparador confere a revisão GGUF, MIT, RECORD e payload contra os dois locks versionados.
Reconstrói uma venv sem pip, recompõe RECORD e conserva separadamente os registros de arquivos homônimos.
Versão ou conteúdo divergente exige revisão. Não instale no Python do Blender.

```bash
.venv/bin/python tools/preparar_trellis_cpu.py "$ORIGEM" "$NOVO"
.venv/bin/python tools/conferir_trellis_cpu.py "$NOVO"
export FORGE3D_TRELLIS2_DIR="$NOVO" FORGE3D_TRELLIS2_MODELS="$ORIGEM/models"
export FORGE3D_VENV_TRELLIS2="$NOVO/venv" FORGE3D_TRELLIS2_REPO="$NOVO/repo"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
unset PYTHONPATH FORGE3D_TRELLIS2_SCRIPT FORGE3D_TRELLIS2_WORKER_SCRIPT
UV_OFFLINE=1 bash tools/ci_dist.sh
```

A venv e o checkout adaptado mantêm o código necessário à geração. O instalador exclui renderers, nodes,
treino e o caminho tardio EnvMap/EnvironmentLight. O exportador mantém projeção de alta, amostragem,
dilatação e materiais. Centro em meio pixel, linhas em V crescente, conversão de V na fronteira glTF.
O kernel normaliza winding, ignora área nula, usa a mesma ordem de cálculo nos dois lados de uma aresta
e dá precedência à primeira face em sobreposição. Produto orientado em float64, XYZ em float32.
Os testes fixam erro absoluto de posição até 2e-6 para geometria sintética unitária e UV até 1e-6
na retexturização. O atlas máximo é 4096. Sem importação de NumPy ou Torch pelo núcleo.

Uma pasta privada absoluta em `FORGE3D_TRACE_DIR` habilita registros por PID do adaptador.
O hook observa módulos, subprocessos, cargas dinâmicas e aberturas de pesos. O mapa de bibliotecas
é uma amostra final do processo Linux. Filhos fora do adaptador, encerramento abrupto e cargas fugazes
podem escapar. A ausência de nome em um registro isolado não basta para aprovar.

## Portões e retomada

Use uma pasta nova de evidências. GODOT43 aponta para a pasta do executável godot 4.3.
A primeira execução de ci_verify usa 4.7.2 no PATH. Para a prova adicional da distribuição, defina
FORGE3D_TEST_ZIP com o caminho absoluto do ZIP comercial de controle antes de executar ci_dist. A execução local exige um grupo de cada vez, recursos verificados,
proteção de memória e janela do operador. A GPU exige lock compartilhado e modelo já instalado.
O orquestrador privado envolve estes comandos nas guardas. Mantenha TMPDIR curto em ext4, fora do
checkout, para que o perfil absoluto da fixture de texturas respeite os 128 caracteres do contrato.
O teste de recursos inclui três GLBs históricos e o grupo MPFB inclui roupas, cabelo e autorig.
O portão reprova execução incompleta, inclusive skip. A última chamada compara os nodeids.

```bash
bash tools/ci_locais.sh coleta "$REL"
FORGE3D_TEST_REPORT="$REL/portoes.json" bash tools/ci.sh
FORGE3D_TEST_REPORT="$REL/blender.json" PYTHON=.venv/bin/python bash tools/ci_verify.sh
PATH="$GODOT43:$PATH" FORGE3D_GODOT="$GODOT43/godot" FORGE3D_TEST_REPORT="$REL/blender43.json" PYTHON=.venv/bin/python bash tools/ci_verify.sh
bash tools/ci_locais.sh recursos "$REL"
bash tools/ci_locais.sh captura "$REL"
bash tools/ci_locais.sh mpfb "$REL"
bash tools/ci_locais.sh raster "$REL"
FORGE3D_CONCEPT_E2E=1 FORGE3D_PROVIDER_CONCEITO=sd15 bash tools/ci_locais.sh gpu "$REL"
bash tools/ci_locais.sh comparar "$REL"
```

Na [execução de referência](https://github.com/eudespatricio/3DCreation/actions/runs/49938360230),
portoes dependia de Blender e captura reais. Os dois jobs verificar falharam por falta do perfil MPFB
e pela folga do peitoral. A distribuição passou. O ajuste mede a superfície original com o mínimo de 8 mm
preservado. Medidas de vértice não garantem ausência de interseção entre faces. Os testes especializados
usam recursos do operador. A matriz 4.3 e 4.7.2 continua com checksums. O primeiro envio do workflow foi recusado
por escopo insuficiente. O envio com a credencial indicada pelo titular iniciou a
[matriz intermediária](https://github.com/eudespatricio/3DCreation/actions/runs/49960577882).
Compare a ponta remota, o SHA aprovado e o head_sha da execução final antes de promover.

## Evidências e limitações

A reconstrução foi repetida em duas árvores isoladas com 116 distribuições. Cada conferência local
contou 26.479 arquivos registrados, 587 entradas nativas e 77 arquivos do adaptador. A wheel importou
o raster fora do checkout e verificou o ZIP do controle positivo sem acessar o ambiente de geração.
Seis ensaios reais de avaliação cobriram 512, cascata em quatro estágios Q8_0, multivista, híbrido,
retexturização e BF16 p5b. Na retexturização o desvio máximo de UV reaberta foi zero.

No ensaio local de referência geométrica 2K e 4K, as duas máscaras CPU tiveram IoU 1 com o oráculo,
sem falso positivo ou negativo, e desvio máximo de posição abaixo de 3 × 10⁻⁸. Não há máscara histórica
do backend removido para comparação exata. A diferença líquida em 2K foi 740 texels. A quantização
de subpixel investigada não explicou esse delta. As medianas locais de três execuções aquecidas de
raster e interpolação foram 0,461 s e 1,688 s. O microteste simplificado deu 0,058 s e 0,214 s.
Não usar esses tempos como duração de bake completo.

A matriz intermediária mostrou duas falhas adicionais. O verificador de tipos remoto manteve a
possibilidade de valor nulo em uma segunda consulta ao dicionário de primitivas. O teste de peitoral
teve folga suficiente mas uma casca invertida nas duas versões do Godot, em etapa executada no Blender.
A geometria é triangulada e a orientação das cascas fechadas é verificada depois da projeção final.
As interseções de faces são medidas também por segmento contra triângulo. Zero penetrações de vértices
não certifica a ausência dessas interseções. Não considerar o ajuste de armadura pronto para venda.

A avaliação frontal em modo de apoio revelou falha do G16 junto à transição de pesos no braço.
O ajuste fica restrito ao modo de apoio AA, preserva a contribuição original de mão, as animações
e os limites de QC. Uma simulação sobre o GLB já exportado não substitui regerar o lote completo.
A aprovação artística, o teste em Studio e a autorização para distribuição permanecem separados.
