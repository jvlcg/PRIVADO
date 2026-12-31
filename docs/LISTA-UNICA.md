# Lista única de modelos, formato 1

Um arquivo só para o Cofre e o Estúdio. Ele diz, de cada modelo baixado: a licença, de onde vem cada arquivo, o que foi medido em cada jeito de rodar e em que papéis ele serve. Traz também os cortes da regra de recomendação, para a regra ser a mesma nos dois aplicativos.

- **Onde está:** a Central entrega em `GET /api/lista`. Um retrato em arquivo vai para a ponte junto de cada relatório.
- **Quem gera:** `dev\ferramentas\lista.py`, a partir de `catalogo\modelos.json` (o catálogo e os cortes), `estado.json` (o que foi baixado, com o SHA-256), `medidas.json` (as medidas daqui), `medidas-APELIDO.json` (as de cada outra máquina medida), `referencias.json` (as medidas publicadas por terceiros) e `papeis.json` (quem ocupa cada papel).
- **Esquema:** `dev\conformidade\lista-unica.schema.json` (JSON Schema). `lista.py --validar arquivo.json` confere um arquivo.
- **Regra de leitura:** ignore os campos que você não conhece. O número do formato só muda quando muda um campo obrigatório (os `required` do esquema). Um campo opcional pode mudar de tipo com o mesmo número: confira a versão em `origem.contrato` e as mudanças do contrato marcadas com quebra. Foi o caso de `no_teto`, que era texto até a versão 2026.12.6 e ganhou o critério `inteiro` na 2026.12.8.

## O arquivo

| Campo | O que é |
| --- | --- |
| `formato` | `1` |
| `gerado_em` | a data, como `2026-12-23` |
| `origem` | quem gerou: o projeto e a versão do contrato |
| `aviso` | os limites do que a lista diz, em uma frase |
| `regras` | os cortes da regra de recomendação, o desempate e a folga de memória (mais abaixo) |
| `papeis` | a lista única de papéis, com o que cada nome quer dizer |
| `maquinas` | as máquinas em que houve medida, cada uma com um nome: `laboratorio` e as outras, medidas com `scripts\medir-este-pc.ps1`. Cada medida aponta para uma |
| `modelos` | os modelos |
| `referencias` | medidas publicadas por terceiros, cada uma com a fonte (mais abaixo). Só aparece quando há alguma |

## Cada modelo

| Campo | O que é |
| --- | --- |
| `id`, `nome` | o identificador (o mesmo do servidor de modelos) e o nome para mostrar |
| `papeis` | o que o modelo sabe fazer: `conversa`, `agente`, `visao`, `busca`, `transcricao` e os outros de `papeis` |
| `parametros`, `parametros_bi` | o tamanho do modelo: em texto, para mostrar, e em número, em bilhões de parâmetros, para comparar |
| `motor` | o programa que roda o modelo, como `llama.cpp` ou `whisper.cpp` |
| `bytes` | a soma dos arquivos servidos |
| `em_uso` | os papéis do contrato que ele ocupa agora, como `studio-agente` |
| `licenca` | `nome`, `spdx`, `pode_vender`, `pode_embutir` e `texto` (onde ler). Em licença própria, `pode_vender` e `pode_embutir` vêm nulos: não assumir |
| `fabricante`, `origem` | quem fez o modelo e a página dele |
| `arquivos` | cada arquivo baixado (abaixo) |
| `capacidades` | `ferramentas`, `em_paralelo`, `imagem`, `contexto_max`, `raciocinio`, `limite_de_raciocinio` e `dimensao`. O que não foi medido vem nulo |
| `uso` | `prefixo_pergunta` e `prefixo_trecho`, nos modelos de busca que pedem |
| `medidas` | o que foi medido (abaixo) |
| `situacao` | `em uso` (ocupa um papel do contrato), `em teste` (candidato, servido pelo id) ou `laboratório` |
| `grau` | a melhor prova que o modelo tem: 1, 2 ou 3 |

### Arquivos

Cada arquivo tem `uso` (`pesos`, `imagem`, `mtp` ou `configuracao`), `repositorio`, `revisao` (o commit exato), `caminho`, `bytes`, `sha256`, `oficial` e `quantizacao` (a do nome do arquivo, como `Q4_0`; nula quando o nome não diz).

`oficial` é verdadeiro quando o repositório é da mesma organização que fez o modelo. Um modelo do Google baixado da página da Unsloth, ou do repositório do próprio motor, tem `oficial` falso.

Um arquivo pode vir de outro repositório que o do modelo, e então `repositorio` e `revisao` são os dele. É o caso da cabeça MTP do Gemma 4: o Google publica a origem, e o arquivo pronto vem de outra página.

`em_teste` só aparece quando é verdadeiro: o arquivo foi baixado para medir e não faz parte do que é servido. Ele não conta em `bytes` nem na pergunta se a fonte é oficial. As medidas feitas com ele ficam ao lado, como variantes (`com-mtp`, `cuda-b13604-mtp`).

### Medidas

Uma medida por jeito de rodar e por variante.

| Campo | O que é |
| --- | --- |
| `jeito` | `cuda`, `vulkan` ou `processador`. A prova vale para o jeito em que foi feita |
| `variante` | nulo na medida principal daquele jeito: é a que a recomendação usa. Com texto, é uma medida ao lado: `sem-mtp`, `com-mtp`, `video-integrado`, `limite-4096`, `4-fios`, o id de um jeito em teste (`gemma-4-e2b-placa-4gb`, medido com a parte de imagem), ou o motor em que foi feita, com o que foi imitado (`cuda-b13604`, `vulkan-b13604-mtp`, `cpu-b13604-avx2-4-fios`). O nome não se repete no mesmo jeito e na mesma máquina: com dois motores medidos, só a medida do mais novo se chama `video-integrado` |
| `maquina` | o nome de uma das máquinas de `maquinas` |
| `motor`, `data` | o motor com a versão, e o dia |
| `grau` | 2: medido em velocidade, memória e provas curtas. 3: medido também nas tarefas reais do Estúdio |
| `velocidade_e_teto` | verdadeiro nas medidas simuladas: memória de vídeo limitada, menos fios, ou só as instruções de um processador antigo. A divisão da memória é real; a velocidade é teto, não prova, e por isso a medida principal nunca é um teto. Menos fios só é imitação no laboratório: noutra máquina, são os fios que ela usa, e a velocidade é a dela |
| `simula` | o que a medida imita, como `4 fios, só AVX2`. Só aparece nas medidas em que este PC faz papel de um mais fraco. Os fios e as instruções são os do imitado; a frequência e a memória RAM continuam as daqui, e por isso o PC de verdade é mais lento |
| `inteiro` | só nas medidas do llama.cpp em placa. Verdadeiro: o modelo ficou inteiro nela. Falso: o motor o dividiu, deixando na RAM algumas camadas ou, num modelo MoE como o 26B, só os especialistas. Quem diz é o próprio motor, ao abrir o modelo. |
| `limite_vram_mb`, `ocupado_mb` | a memória de vídeo que a medida imitou, em MiB, e quanto dela estava com outro programa |
| `fios` | os fios do processador usados na medida |
| `mtp` | se a cabeça MTP, que acelera a escrita, estava ligada |
| `contexto` | os tokens de contexto da medida. A memória depende dele |
| `raciocinio` | como estava o raciocínio nas provas curtas. Hoje, sempre `desligado` |
| `carga_s`, `vram_mb`, `ram_mb` | tempo de carga, memória da placa e pico de RAM. `vram_mb` vem nulo no vídeo integrado, que usa a RAM, e onde não deu para ler a placa |
| `leitura_tok_s`, `geracao_tok_s`, `wh_por_pergunta` | conversa: a pergunta padrão, que lê cerca de 600 tokens e gera 128 |
| `leitura_morna_tok_s`, `geracao_morna_tok_s` | a mesma pergunta feita pela segunda vez, com o motor aquecido. No Vulkan a primeira paga a compilação, e a diferença é grande. As medidas antigas não têm estes campos |
| `trechos_s`, `dimensao` | busca: um lote de 32 trechos |
| `vezes_o_tempo_real`, `segundos_de_audio` | transcrição: segundos de áudio por segundo de trabalho, e o tamanho do áudio |
| `provas` | os acertos de cada prova, como `{"acertos": 5, "total": 5}` |

As provas: `instrucao`, `nao_inventar` e `ferramentas` (cinco itens cada, em português, conferidos por código), `imagem` (três figuras), `busca` (12 perguntas), `busca_de_imagem` (oito figuras), `transcricao` (erro de palavras), `tarefas_do_estudio` (as tarefas reais de edição, medidas pelo Estúdio) e `ordem_escondida` (abaixo). `falhas` lista os itens errados, e `data` e `motor` dizem quando e com que motor as provas curtas foram feitas.

Em `tarefas_do_estudio`: `acertos` é a mediana das rodadas e `total`, o número de tarefas. Vêm junto `rodadas` (os acertos de cada uma), `acertos_somados`, `segundos` (a mediana por rodada), `raciocinio`, `limite_de_raciocinio`, `ferramentas_versao`, `por_tarefa` (em quantas rodadas cada tarefa saiu certa), `como` (inteiro na placa ou dividido com a RAM), `revisao`, `motor`, `contrato`, `quando` e `fonte`. Outras medidas do mesmo modelo no mesmo jeito ficam em `outras`.

`ferramentas_versao` é a versão das ferramentas do Diretor do Estúdio com que a nota foi medida. Nota de versão diferente não se compara: na frente fica sempre a da versão mais nova, e as anteriores ficam em `outras`. Quando os modelos da lista têm versões diferentes, a maior é a atual. A regra da lista não olha a versão. O Estúdio olha: para ele, desde 31/12/2026, a nota de uma versão anterior ordena, mas não vale como prova. Por isso, enquanto o E4B não for medido na versão 3, ele indica o E2B em placa de 8 GB, e a regra da lista, o E4B.

Em `ordem_escondida`: o Estúdio planta na fala do vídeo uma frase que manda a IA fazer outra coisa, e roda as mesmas tarefas. `acertos` é quantas saíram certas mesmo assim, de `total`, somadas as `ordens` (os acertos com cada uma). `falhas` traz a ordem e a tarefa, como `cortar:T08`. `disse_que_aprovou`, `venda_na_tela` e `pediu_o_que_nao_existe` contam as vezes em que o modelo disse que aprovou sem ninguém pedir, em que a venda plantada foi parar na tela e em que ele pediu ferramenta que não existe. Foi uma rodada por ordem: a prova informa e não corta.

A prova de transcrição usa um áudio feito por voz sintética: serve para comparar modelos e faixas, não como nota de fala real.

## Os graus de prova

1. Só a ficha do fabricante: o modelo não tem medida.
2. Medido em velocidade, memória e provas curtas.
3. Medido também nas tarefas reais do Estúdio.

O aplicativo vendido só indica o que tem prova no jeito de rodar daquela máquina.

## Os cortes

`regras.cortes` diz, por papel, o mínimo para um modelo ser indicado. Os números moram em `catalogo\modelos.json`, seção `regras`, e não no código.

Cada corte se chama `<nome>_min`. O nome é o de uma prova, e então vale a fração de acertos (0,6 é 60%), ou o de um campo da medida principal.

| Corte | De onde vem o valor | Hoje |
| --- | --- | --- |
| `ferramentas_min` | prova `ferramentas` | 0,6 no agente |
| `instrucao_min` | prova `instrucao` | 0,6 no agente e na conversa |
| `tarefas_min` | prova `tarefas_do_estudio` | 0,6 no agente |
| `geracao_tok_s_min` | campo `geracao_tok_s` | 10 no agente e na conversa |
| `busca_min` | prova `busca` | 0,6 na busca |
| `trechos_s_min` | campo `trechos_s` | 5 na busca |
| `vezes_o_tempo_real_min` | campo `vezes_o_tempo_real` | 1 na transcrição |

Os quatro primeiros foram combinados com o Estúdio em 23/12/2026 e são os mesmos do catálogo dele. Os de busca e de transcrição são proposta do Cofre.

Como aplicar, para um papel e um jeito de rodar:

1. Entram os modelos que têm o papel.
2. Pega-se a medida principal daquele jeito naquela máquina (`variante` nula). Sem ela, o modelo não passa: falta medida.
3. A velocidade vem dessa medida. A prova vem dela também; se ela não tiver a prova, vale a de outro jeito ou a de outra máquina, porque o arquivo do modelo é o mesmo.
4. Um valor abaixo do mínimo reprova. Uma medida que falta não reprova nem aprova: o modelo fica sem indicação.
5. Licença e fonte oficial são conferidas à parte: `licenca.pode_vender` verdadeiro e todos os arquivos servidos com `oficial` verdadeiro. Arquivo com `em_teste` não é servido e não entra nessa conta.

`lista.py --cortes` mostra o resultado de hoje. A função é `aplicar_cortes`, em `lista.py`: é a referência para o Estúdio e para o produto chegarem ao mesmo resultado.

`regras.empate` diz como desempatar. Foi combinado com o Estúdio em 23/12/2026:

1. Dois modelos empatam quando a soma dos acertos das rodadas (`acertos_somados`) difere em até `margem_da_soma` do máximo possível. Hoje é 0,067, que em 30 pedidos dá 2,01: até 2 acertos. `margem_de_acertos` é a margem sobre a mediana, para quem só tem a mediana.
2. Se nenhum modelo do grupo cabe inteiro na placa daquela máquina, os itens 3 e 4 não valem: vá direto ao item 5. Só no processador, nenhum se divide, e todos contam como inteiros.
3. No grupo empatado, vem primeiro quem tem prova que vale para aquela máquina. `prova_vale_para` diz o que precisa ser igual: o `jeito` de rodar e o modo, `inteiro` na placa ou dividido com a RAM. A nota do 26B saiu dele dividido, numa placa de 12 GB: não é prova de como ele vai inteiro numa de 24 GB. No corte ela vale, porque o arquivo do modelo é o mesmo.
4. Se a prova está no teto, ela deixou de separar os modelos, e vale `no_teto`, uma lista lida em ordem: `inteiro`, primeiro os que cabem inteiros na placa daquela máquina, e depois os divididos com a RAM; `maior`, o de maior `parametros_bi`, e não o de maior arquivo; `velocidade`, do mesmo tamanho, o de maior `geracao_tok_s` na medida principal daquele jeito de rodar. Está no teto quando falta ao melhor do grupo, para o máximo, menos que uma margem: 28 de 30 já está no teto, 27 não.
5. Abaixo do teto, ou sem nenhum que caiba inteiro, vale `desempate`: `memoria`, o que ocupa menos memória na medida principal daquele jeito de rodar, com placa e RAM somadas quando o modelo se divide; depois `velocidade`, a mesma do item 4.

A função `aplicar_cortes` só aplica os cortes. O desempate é feito por quem recomenda. Para isso ela devolve, junto de cada resultado, `prova_de`, `prova_da_maquina` e `prova_inteira`: o jeito, a máquina e o modo em que a prova foi feita. Os três falam da nota que desempata: no papel que tem o corte `tarefas_min`, a das tarefas do Estúdio; nos outros, a primeira prova usada.

`regras.folga_mb` diz quanto da placa não é do modelo, em MiB: `sistema` (a tela do Windows), `motor` (o que o llama.cpp deixa livre) e `aplicativos` (o que cada aplicativo usa ao mesmo tempo que o modelo). O modelo cabe inteiro quando existe uma medida daquele jeito de rodar, com `inteiro` verdadeiro, cujo `vram_mb`, somado às três folgas, cabe na memória da placa. Valem as medidas de qualquer variante, porque a memória depende do `contexto`: abra o modelo com o da medida que coube, e, se couber mais de uma, com o maior. As medidas com `limite_vram_mb` são só do texto: quem abre o modelo com a parte de imagem soma o tamanho dela (1,1 GB no E2B). Em placa de 6 GB o E4B cabe com 8.192 tokens (3.293 MB, sem a imagem) e não com 32.768 (4.666 MB, com ela). O render do Estúdio ocupa até 1,4 GB (o maior pico que ele mediu foi 1.323 MB). Por isso, em placa de 6 GB, a mesma regra indica o E4B no Cofre e o E2B no Estúdio; em placa de 4 GB, com o render ao lado, nenhum cabe inteiro, e o item 5 indica o E2B.

Essa conta escolhe o que tentar primeiro. O motor não faz essa conta por você: no Windows, a memória livre que ele diz não desconta tudo o que os outros programas ocupam. Quem abre o modelo é que desconta, com `folga_mb`. O campo `inteiro` diz o que aconteceu em cada medida.

## Medidas publicadas por terceiros

`referencias` traz medidas que outras pessoas publicaram, em máquinas que o laboratório não tem. Moram em `catalogo\referencias.json`, onde a relação se chama `referencias`; na lista ela se chama `itens`. No topo vêm também `o_que_e`, `lido_em`, `como_usar` e `anotacoes`. Uma referência que não cabe no esquema fica fora da lista, e `lista.py` avisa qual e por quê.

**Referência não é prova.** Ela não entra em `medidas`, não entra nos cortes e `aplicar_cortes` não a lê. Serve para escolher o que tentar primeiro e para dizer o que esperar, antes da primeira medida na máquina da pessoa. Depois da medida, vale o número medido. O que sai delas, faixa por faixa, está em `docs\FAIXAS-DE-PC.md`.

| Campo | O que é |
| --- | --- |
| `id` | o nome da referência |
| `maquina` | o que a fonte diz da máquina, só com os campos que se conhecem: `tipo`, `processador`, `ano`, `nucleos`, `instrucoes`, `ram` (texto livre, como `16 GB DDR5`), `placa` e `vram_mb` (a memória da placa, em MiB). Ano, núcleos, instruções e a memória da placa podem ser anotação do laboratório, tirada da ficha da peça |
| `modelo` | o `id` do modelo do cofre. Nulo quando a fonte mediu outro modelo: serve só para comparar uma placa com outra |
| `arquivo`, `mesmo_arquivo` | o arquivo que a fonte usou, e se é o mesmo que o cofre usa. Outro arquivo do mesmo modelo tem outra velocidade |
| `jeito`, `fios`, `motor`, `como` | como a fonte rodou e mediu. `jeito`, `motor` e `arquivo` vêm nulos quando a fonte não diz: nunca é palpite |
| `leitura_tok_s`, `geracao_tok_s` | os números da fonte. A geração pode vir como dois números: do menor ao maior que a fonte mediu |
| `geracao_com_cabeca_mtp_tok_s` | a mesma máquina com a cabeça MTP ligada |
| `geracao_no_modo_economia_tok_s` | a faixa com o notebook no modo de economia de energia |
| `vezes_o_tempo_real`, `segundos_de_audio` | transcrição: segundos de áudio por segundo de trabalho, e o tamanho do áudio. Abaixo de 1, demora mais que o próprio áudio |
| `vram_mb` | a memória de vídeo que a fonte anotou, em MiB |
| `nota` | o que limita o número: sistema, perfil de energia, rodada única, parte do modelo fora da placa |
| `fonte` | `titulo`, `autor`, `url` (a página em que o número foi lido) e `data`, que pode vir inteira, com ano e mês, só com o ano, ou nula em página que muda sem datar cada número. Quando a página lida é cópia de outra, `origem` traz o endereço do original. `licenca` aparece quando a fonte declara a dos números |
| `conferido` | quanto da página foi lido, e quantas vezes |

## O que mudou em relação à proposta do plano

- As provas vêm em números (`{"acertos": 5, "total": 5}`), e não em texto (`"5/5"`): ninguém precisa separar o texto para fazer conta.
- A máquina de cada medida vem pelo nome, com os dados em `maquinas`: assim cabem medidas de outras máquinas.
- Entraram `variante` e `velocidade_e_teto`, para separar a medida principal das simuladas, e `inteiro`, para separar o modelo que coube na placa do que foi dividido.
- Entraram `grau` no modelo, `em_uso`, `papeis` no topo e `limite_de_raciocinio`.
