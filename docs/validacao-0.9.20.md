# Validação de desenvolvimento 0.9.20

Forge3D Studio — Eudes Patricio

16/12/2026. Esta página resume evidências locais. Os arquivos de referência, logs integrais, gravações, ZIPs, identificadores de conta, capturas e hashes de conteúdo privado ficam fora da árvore. Sem lançamento, concessão de direitos ou aprovação para venda.

## Escopo e rastreio

A base conjunta 0.9.18–0.9.19 foi consolidada até 27691bf, a partir da 0.9.17. Preservaram-se as diferenças recebidas em vez de atribuir datas de implementação às duas versões. A linha de desenvolvimento começa em f75ac97. Sem mudança de contrato em spec@7, manifest@8 ou motion_clip@1. Os leitores legados continuam necessários.

O diagnóstico inicial usou Python 3.12.14, Blender 5.2.5 LTS e RTX 3060 Laptop de 6.144 MiB. O WSL dispõe de 20.001 MiB de memória e 4.096 MiB de swap. As tabelas separam histórico, nova medição e interpretação. As estimativas do planejador não são usadas como medições de runtime.

## Reprodução pelo produto

A configuração é de processo. Invocar a CLI em diretório privado ext4. O lote precisa de entrada de uso permitido, orientação conferida, destino novo e orçamento explícito. Usar publicação transacional somente em staging descartável.

```bash
unset FORGE3D_BLENDER_SCRIPT
export CUDA_VISIBLE_DEVICES='' FORGE3D_CYCLES_DEVICE=CPU FORGE3D_BAKE_TELEMETRIA=1
export FORGE3D_ANATOMIA=livres
export FORGE3D_MPFB_DADOS="${DADOS_MPFB:?diretorio absoluto dos dados MPFB}"
forge3d validate "$SPEC" --json
forge3d plan "$SPEC" --scene-budget --json
forge3d run "$SPEC" --no-cache --no-overlap --no-warm-worker --json
forge3d verify "$DESTINO" --json
```

Executar cada etapa somente após êxito da anterior. Reservar a configuração acima ao grupo CPU. O caminho de GPU precisa de ambiente próprio, lock compartilhado e validação de memória, potência, disco e horário.

| FORGE3D_ANATOMIA | Domínio |
|---|---|
| Ausente | Caminho conservador. |
| apoio | Contatos da locomoção procedural sem enxerto. |
| livres | Importação humanoide orientada com auto-rig, textura e tag maos_livres após inspeção. Dados opcionais 3dobjs/base.obj e rigs/standard/weights.default.json. |
| protegida | Malha de luvas ou dedos unidos com tag luvas ou dedos_unidos. Mantém a mão e suaviza a transição escapular. |
| modular | Template humanoide em pose de referência. Trata o atlas compacto e mantém os materiais por face. |
| solida | Importação sem rig de um corpo contínuo com tag corpo_solido. Só para volume que deve ser fechado. Recusa luvas declaradas, acessórios, transparência, ilhas ou extensão incompatível. Inspecionar espaços entre membros. |
| premium | Orçamento de ao menos 30 mil e esqueleto Godot AA. Requer as mesmas condições de mãos livres. Usa densidade, flexão, suavização e distribuição de coluna próprias. |

A seleção avalia o item, a disponibilidade dos dados e a geometria. A tag não substitui a inspeção. Consultar medidas.gerada.anatomia no resultado de pós em staging. Falhas de adaptação mantêm a rota comum e continuam sujeitas a QC. FORGE3D_CENA_EDITAVEL=1 salva producao.blend da mesma cena processada, apenas no staging, com rig, ações e mapas incorporados. Não reconstrói a fonte pela leitura do GLB. A opção é destinada a personagens animados com os mapas locais esperados.

A partir de 455a634 o pós verifica a disponibilidade de NumPy do Blender antes de iniciar a adaptação. Na ausência, registra o motivo e segue o caminho comum. A revisão de pós inclui modo, variantes de mão, ombro e fonte, além dos hashes dos dois recursos MPFB quando usados. Import e mesh têm revisão própria, incluindo a mudança do atlas. Não há escolha por hash da personagem. Um hash de entrada continua obrigatório para identidade e integridade.

## Inferência local e GAP-071

O ensaio frontal começou na árvore recebida. Os mesmos scripts de inferência foram conferidos por hash após a consolidação. A cascata usou 27691bf. Mesma entrada frontal, Q8_0, seed 202612153, 12/25/25 passos, máximo 20 mil tokens, atlas 2048 e alvo indicativo de 80 mil triângulos.

| Medido agora | Frontal 512 | Cascata 1024 em blocos |
|---|---:|---:|
| Parede, s | 155,54 | 278,89 |
| Pico do alocador, MiB | 1687,4 | 2845,4 |
| VRAM ocupada no sistema, máximo amostrado, MiB | 3634 | 4692 |
| Windows livre mínimo, MiB | 4791 | 5145 |
| Triângulos gerados | 79031 | 85654 |
| Bordas após solda de diagnóstico | 259 | 3029 |
| Gênero da low padrão nos dois perfis | 0 | 51 |

Os quatro subprocessos receberam Q8_0 e 2048. A cascata efetiva chegou a 1024 com 4.113 tokens. O último subprocesso recebe os parâmetros e usa os dados intermediários sem recarregar os pesos do pipeline. Foram preservados recibos de três tensores intermediários e do GLB, com reabertura no Blender. BF16 1024 não foi testado por falta dos pesos específicos.

A low padrão da cascata passou nos limites automáticos mas mostrou perfurações no rosto, nas costas e nos membros. Bordas abertas iguais a zero não bastaram. O reparo de volume opera na cópia para bake. O controle de 512 foi recusado pelo seletor de reparo por não ter dano suficiente. O primeiro reparo 1024 fechou o volume, mas no R15 a fração acima de 2 atingiu 0,010094 contra 0,01 permitido. A saída foi bloqueada. O perfil de correção passou a suavizar os pesos somente após reconstrução aceita.

Em aa7818f o segundo reparo preservou uma ilha, volume e 15.760 triângulos, sem bordas abertas ou túneis nos dois perfis. QC e verify passaram. O pico G16 no GLB ficou em 4,1532 no Godot e 4,0447 no R15, em attack. No R15 a fração do gate de produção caiu para 0,002685. A leitura independente após exportação mediu 0,003393. Os recortes de rosto e costas confirmaram a remoção das perfurações. A reconstrução arredonda a gola e mantém dedos unidos. Não substituir a versão de referência por essa malha.

A inspeção de todos os quadros revelou um defeito adicional após o segundo reparo. Mesmo com QC positivo, a queda chegava a 87,98 mm e 162,37 mm abaixo do solo. A revisão 17baffe passou a ativar o apoio no mesmo objeto que foi efetivamente reconstruído. A repetição completa nos dois perfis manteve os picos G16 e os 15.760 triângulos. O menor valor de piso em cada perfil ficou acima de −0,001 mm. Nenhum pico de interseções aumentou. A caminhada conservou apoio em todos os quadros e a corrida manteve fase aérea em 18 quadros no Godot e 21 no R15. Esse resultado não se aplica à rota comum sem a opção habilitada.

O controle funcional passou em Godot 4.3 e 4.7.2 com dez verificações por versão e reimportação idempotente. O GAP-071 fecha com o pós descrito, sem inferir superioridade da alta 1024, nem aprovação para distribuição.

### Outros ensaios com recursos locais

| Medido agora | Parede s | Windows livre mín. MiB | VRAM ocupada máx. MiB | Atlas na alta |
|---|---:|---:|---:|---:|
| Q8_0 512, duas vistas | 165,05 | 6100 | 3514 | 2048 |
| Híbrida 512, duas vistas | 193,01 | 5110 | 4589 | 2048 |
| Retexturização de alta anterior | 63,12 | 5386 | 4368 | 1024 |
| p5b 512 BF16, duas vistas | 230,63 | 5647 | 5349 | 4096 |

A primeira dupla Q8 foi interrompida pela proteção do Windows em 4.038 MiB. Na repetição com a máquina ociosa a memória permaneceu acima do limite inicial de execução durante toda a inferência. A alta de 76.158 triângulos foi processada em ambos os perfis. Os dois GLBs de 15.760 triângulos passaram nos gates. A híbrida usou estrutura BF16 e SDNQ para forma e textura. A retexturização preservou as UVs com desvio máximo medido de 0,0. Os dois testes também passaram pelo pós e verify nos dois perfis. As mãos das variações sem enxerto continuaram unidas.

p5b produziu 152.836 triângulos e duas imagens de 4096 por 4096 reabertas no Blender. O preenchimento de regiões do atlas passou para CPU. Não confundir a resolução da alta com os mapas das prévias. Multipartes não foi exercitada por falta de adorno de origem aprovada.

Os controles sem apoio explícito também penetravam o piso. Os cinco pares adicionais, frontal, dupla Q8, híbrida, retexturização e p5b, foram processados novamente em 17baffe com o modo apoio nos dois perfis. Os dez mínimos globais ficaram acima de −0,001 mm. Não houve aumento do G16 ou do pico de pares em nenhum clipe frente aos controles correspondentes. Todas as variações mantiveram voo na corrida e apoio em cada quadro da caminhada. As seis versões Godot ajustadas, contando a cascata, passaram por dez verificações em cada motor. A correção de posição não elimina o deslizamento residual nem garante que a região anatômica desejada seja o ponto de contato.

## Personagens e movimento

A referência congelada C16 vinha de uma adaptação externa. A primeira reprodução pelo produto em f75ac97 conservou 15.928 triângulos, 1,88 m, um material, PBR 2048, oito clipes, 56 ossos no Godot e 16 no R15. As 30 falanges têm domínio no primeiro perfil. No segundo os dedos acompanham a mão. Os arquivos diferem em bytes dos históricos. Não reaproveitar uma importação anterior para provar identidade.

| Medida no GLB | C16 Godot histórica | Godot nova | C16 R15 histórica | R15 nova |
|---|---:|---:|---:|---:|
| G16 na corrida | 2,6916 | 2,6916 | 2,6891 | 2,6891 |
| G16 global | 3,4414 | 3,4414 | 3,1736 | 3,1736 |
| Peito ao final da queda, mm | 7,02 | 7,00 | 2,12 | 2,12 |
| Máximo residual na caminhada, mm por intervalo | 173,24 | 136,12 | 205,15 | 167,15 |
| Máximo residual na corrida, mm por intervalo | 123,70 | 39,44 | 71,54 | 17,89 |

Amostras em 24 fps, mesmos vértices a até 10 mm em dois quadros seguidos, mediana vetorial e compensação de velocidade longitudinal constante. A mediana, o RMS e o máximo caíram por pé nas duas ações sem redução de amostras. O ajuste cíclico da raiz é planar. A IK integral experimental atravessou o piso e não entrou no produto. Os máximos densos por quadro são independentes do G16 amostrado. Na nova exportação Godot a varredura densa encontrou 3,46786 em cast e 3,36374 em run. Permanecem interseções nas poses extremas.

A geração SD 1.5 local produziu inicialmente um recorte inadequado. Uma imagem nova em pose guiada entrou em U²-Net, TRELLIS.2 512, pós, rig, PBR, animações, QC, publicação local e verificação. O GLB verificado e o carregado pelo Godot tiveram o mesmo SHA-256. Essa cadeia corresponde ao humanoide de luvas. A fonte histórica e o corpo modular são avaliações independentes.

A primeira versão com luvas falhou em G16 nos dois perfis. A revisão a0facbe protegeu as mãos e suavizou os pesos. No corpo modular o primeiro R15 reprovou área UV e silhueta. Houve ainda uma falha visual no atlas mesmo com QC positivo. O ajuste em 07869a3 preservou os índices de material, e 603c432 adicionou o teste de pixels de bake. O modular usa sete superfícies com albedo no Godot e atlas no R15. A roupa ainda cruza a geometria subjacente. Três anatomias exercitadas não estabelecem generalização do enxerto.

### Linha detalhada

P13 histórica e P23 nova têm 29.642 triângulos. P20 e P22 reduziram o erro da queda, mas agravaram os cruzamentos nos ataques e foram descartadas. P21 foi interrompida por 4.032 MiB livres no Windows, sem esgotamento da VRAM. Em aa7818f o processamento da mão detalhada recuperou a flexão e os 32 passes de suavização escapular do controle. O pico da queda foi de 19 para 14 pares de triângulos e a distância final do peito ao piso caiu de 92,28 para 3,58 mm. Os picos dos outros sete clipes não aumentaram. Ainda há até 35 pares em slash_combo. Sem controle independente de piscada ou expressão. O G16 global de 3,6216 não inclui os mesmos instantes da máxima densa de 4,98517.

## Motores e limites

Godot 4.3 e 4.7.2, projetos descartáveis com addon, importação via GLTFDocument, reaplicação, leitura de materiais, ossos, ações, loops, encaixes, cápsula e caixa. O benchmark gráfico 4.7.2 mediu uma chamada e 15.928 primitivas para a reprodução Godot, em OpenGL por llvmpipe sem sombras. Sem conclusão de FPS em GPU dedicada.

Roblox Studio no estágio de teste confirmou somente a C16 histórica em Play, com 16 ossos e oito sequências locais. Apesar da opção de envio desmarcada, o importador criou seis recursos remotos. O teste foi interrompido para novas importações. A consulta não indicou venda ou domínio público, mas as permissões devem ser revistas pelo titular. Objetos de teste removidos, retorno a Edit e sem publicação do jogo. Colisão estática inadequada à queda. A candidata R15 nova segue sem validação no Studio. Não repetir a operação sem resolver o controle das dependências.

As minutas de uso privado não conferem direitos comerciais. Conferir a cadeia das fontes, derivados, componentes de geração e permissões de distribuição separadamente. A validação técnica não substitui essa decisão.

## Instalação e critérios de liberação

A wheel de aa7818f foi instalada em ambiente isolado, com HOME, diretório de trabalho e temporários em ext4 fora do checkout. As fontes foram copiadas para entradas explícitas. A execução sem dados de mãos preservou o caminho comum. A luva recusada para enxerto falhou no gate de deformação e não foi publicada. A primeira construção da wheel preservou as medidas principais no caso compatível, com hashes de GLBs e mapas diferentes dos primeiros ensaios de desenvolvimento.

A repetição em 455a634, antes da mudança específica do modo solida, manteve as contagens e os picos G16 nas duas exportações Game Ready e na linha detalhada. Os arquivos não são reproduzíveis byte a byte. Houve diferenças nas coordenadas UV e mapas. Os maiores desvios angulares por canal da Game Ready foram 0,0253° e 0,0137°, por comparação de quaternions unitários com sinais equivalentes. Usar sempre o hash da exportação efetivamente examinada.

As prévias privadas passaram por extração independente, CRC, SHA-256, reabertura dos GLBs e edição de um vértice na fonte. Na cena de produção a biblioteca foi preparada para abertura em layout de edição, mantendo mapas incorporados e oito ações. A redução Game Ready tem 10.352 triângulos e as duas reduções da linha detalhada têm 19.266 e 11.856. Para evitar penetrações de até 0,8 mm, aplicar um deslocamento vertical relativo ao nível principal, exclusivamente no pai visual. Game Ready requer 0,2 mm em metros e 0,8 mm no R15, convertendo para as unidades de destino. A linha detalhada requer 0,4 e 0,5 mm. Esses deslocamentos não estão embutidos nas curvas.

A comparação definiu antecipadamente tolerância de 1% em G16 para variação de amostragem sem relaxar QC, limite de 10 mm de contato e penetração de até 0,1 mm para erro numérico. Exigiu também redução de mediana, RMS e pico sem encurtar a amostra. Os critérios locais não garantem o resultado visual em jogo.

A consolidação é adequada como referência técnica. O desenvolvimento permanece em avaliação. Movimento, generalização, o novo R15 no cliente e direitos de uso impedem a aprovação comercial de Game Ready e Premium. Manter as prévias em ambiente privado.
