# O que roda em cada faixa de PC

Atualizado em 31/12/2026. Diz qual modelo indicar em cada tipo de computador com Windows e de onde vem cada número.

## Resumo

| Faixa | Conversa, visão e agente | Geração, em tokens por segundo | Base |
| --- | --- | --- | --- |
| Sem placa de vídeo, 8 GB de RAM | Gemma 4 E2B, se passar na medida de um minuto | 5 a 32 | publicado |
| Sem placa de vídeo, 16 GB de RAM ou mais | Gemma 4 E2B. O E4B, quando a medida dele passar | E2B: 6 a 27. E4B: 5 a 14 | publicado; medido só num processador forte |
| Placa de 4 GB | Gemma 4 E2B | 39 a 73 | publicado; memória imitada aqui |
| Placa de 6 GB | Gemma 4 E4B | 37 a 38 | publicado; memória imitada aqui |
| Placa de 8 GB | Gemma 4 E4B | 42 a 95 (uma placa mais antiga ficou em 10,5) | publicado |
| Placa de 12 GB | Gemma 4 12B | 38 a 57 (51 a 55 na RTX 4070, com o arquivo do Google). 90 a 126 com a cabeça MTP, que hoje só tem arquivo de terceiro | medido; publicado |
| Placa de 16 GB | Gemma 4 12B. O 26B, só depois de medir | 12B: 89, e 226 com a cabeça. 26B: 170, e 323 com a cabeça | publicado |
| Placa de 24 GB | Gemma 4 26B, depois de medir. Até lá, a regra indica o 12B | 26B: 160. 12B: 84 | publicado |

O corte para conversa e agente é de 10 tokens por segundo. Nas faixas com placa, a tabela indica o maior modelo que cabe inteiro nela, com espaço para a conversa.

**A tabela é só o ponto de partida: quem decide é a medida de um minuto, feita na máquina da pessoa.** Na mesma faixa de 8 GB de RAM, só no processador, um notebook gerou 26 e outro, 5.

## Como ler

- **Medido:** rodou neste laboratório (Ryzen 9 7900X, 64 GB de RAM, RTX 4070 de 12 GB) com o motor já aquecido: vale a segunda resposta. Os números são do llama.cpp b13604, instalado só para medir. O motor em uso no cofre é o b12138, que no processador lê o E2B de 2 a 3 vezes mais devagar. O que veio dele está marcado com b12138. O 107 do 12B e os números do 26B são da primeira resposta, sem o aquecimento.
- **Imitado:** rodou neste laboratório com menos fios, com instruções de processador antigo ou com a memória de vídeo limitada. A memória ocupada é real. A velocidade é um teto: o computador de verdade costuma ficar abaixo. Na geração de texto, onde os dois números existem para o mesmo jeito de rodar, ele fez de 16% a 84% do teto. Na transcrição, o único caso comparável fez 6%.
- **Publicado:** medida de outra pessoa, com o endereço da fonte. Os números foram lidos na página duas vezes, por leituras separadas. Todos estão em `catalogo\referencias.json`, com o motor, o arquivo e a ressalva de cada um, ou o aviso de que a fonte não diz.

Três autores têm um aplicativo do ramo: a GreenCube e a HoshimonoDesign vendem o delas; o da Atomic Chat é gratuito. Os números da GreenCube vêm de uma cópia do índice dela no wpnews.pro. A cópia diz que a origem é greencube.app/local-ai-index e que os números são livres pela licença CC BY 4.0. Em 23/12/2026 a origem mostrava outra versão, sem a tabela por computador.

Uma medida publicada não vira prova na regra de recomendação. Ela serve para escolher o que tentar primeiro e para avisar o que esperar.

**Memória.** Aqui, 1 GB são 1.024 MB, como o Windows mostra. O contexto é o tamanho máximo da conversa, em tokens. Nas medidas deste laboratório, as de contexto de 8 mil não contam a parte de imagem, que pede mais 1,1 GB no E2B (falta medir nos outros); as de 32 mil já contam.

## Faixa por faixa

### Sem placa de vídeo, 8 GB de RAM

**Gemma 4 E2B.** No processador, com contexto de 8 mil, ocupa 2,6 GB de RAM (medido); em processador sem AVX2, 1,6 GB (imitado). No vídeo integrado, com contexto de 32 mil, ocupou 5,3 GB (medido). Num dos notebooks de 8 GB da tabela o sistema só enxerga 5,5 GB, então falta medir a integrada com contexto menor.

| Computador | Gera | Lê | Fonte |
| --- | --- | --- | --- |
| Notebook com Ryzen 5 7530U, 8 GB | 26 no processador, 32 na Radeon integrada | 113 e 348 | [publicado](https://dev.to/gde/gemma-4-e2b-on-a-laptops-integrated-radeon-gpu-with-llamacpp-vulkan-and-a-speculative-drafter-nif) |
| Notebooks com i5-1335U e i5-1235U, 8 GB | 26 e 22 no processador | 98 e 69 | [publicado](https://dev.to/gde/gemma-4-e2b-on-an-intel-iris-xe-laptop-vulkan-sycl-openvino-or-the-cpu-437f) |
| Notebook com i5-1340P, 8 GB, com 8 fios e motor de dezembro | 20 no processador, 20 na Iris Xe | 370 e 1.166 | [publicado](https://dev.to/gde/one-llamacpp-commit-makes-gemma-4-e2b-read-prompts-259x-faster-on-an-intel-iris-xe-15g7) |
| Notebook de 8 GB com Iris Xe, em conversas de verdade | 5 a 7 no processador | não medido | [publicado](https://wpnews.pro/news/greencube-local-ai-index-llm-speeds-across-185-gpus-and-10-home-pcs) |
| Desktop com Athlon 3000G, de dois núcleos, com 5 GB de RAM para o teste | 5 a 7 no processador | não medido | [publicado](https://dev.to/hardyweb/benchmarking-gemma-4-e2b-on-cpu-with-llamacpp-a-practical-local-ai-experiment-56nb) |
| Este laboratório, só com AVX2 e 4 fios | até 32 | até 292 | imitado |
| Este laboratório, só com AVX2 e 6 fios | até 33 | até 382 | imitado |

Os dois últimos publicados ficam abaixo do corte. Nesses computadores a regra não indica modelo nenhum para conversa.

### Sem placa de vídeo, 16 GB de RAM ou mais

**Gemma 4 E2B; o E4B, quando a medida dele passar.** No processador, com contexto de 8 mil, o E4B ocupa 5,2 GB de RAM (medido).

| Computador | Modelo | Gera | Fonte |
| --- | --- | --- | --- |
| Notebook com Ryzen 7 250 e Radeon 780M, 16 GB | E4B | 14, pela integrada | [publicado](https://github.com/Chetan0246/gemma4-e4b--benchmark-results) |
| Notebook com Core Ultra 5 125U, 16 GB | E4B | 8 a 10 | [publicado](https://blog.greencube.app/blog/gemma-4-requirements) |
| Notebook com Core Ultra 5 125U, 16 GB | E2B | 14 a 18 | [publicado](https://wpnews.pro/news/greencube-local-ai-index-llm-speeds-across-185-gpus-and-10-home-pcs) |
| Notebook com i7-10750H, RAM não informada | E2B | 18 a 20 | [publicado](https://pt13762104.github.io/2026/06/06/taking-a-look-at-gemma-4-e2b-qat/) |
| Notebook com i7-1360P, RAM não informada | E2B | 22 a 27 | [publicado](https://dev.to/gde/gemma-4-e2b-on-an-intel-iris-xe-laptop-at-every-power-profile-1lo2) |
| Desktop com i5-6400, de 2015, 24 GB | E2B e E4B | 6 a 7, e 5 | [publicado](https://dev.to/gramli/old-pc-vs-new-ai-can-a-2015-desktop-actually-run-gemma-4-2b-vs-4b-benchmark-2eg6) |
| Este laboratório, 12 fios | E2B e E4B | 35 e 18 | medido |

O desktop de 2015 tem uma GTX 950 de 2 GB, que levou uma parte dos dois modelos. Num PC igual sem placa, o número pode ser menor.

### Placa de 4 GB

**Gemma 4 E2B, inteiro na placa.** Com contexto de 8 mil ocupa 1,7 GB de vídeo (imitado, b12138). Com 32 mil, de 2,8 a 3,0 GB (medido). O 1,7 é só do texto: a parte de imagem pede mais 1,1 GB. Com ela e contexto de 8 mil, a regra do cofre para uma placa de 4 GB deixa 29 das 36 camadas na placa: ele ocupou 2,6 GB e gerou 101 (imitado em 31/12/2026, b12138). A GTX 1650 Ti gerou [73](https://huggingface.co/xbill9/gemma-4-E2B-it-qat-q4_0-exact-gguf) com o arquivo do Google que o cofre usa (`google/gemma-4-E2B-it-qat-q4_0-gguf`), e a RTX 3050 de notebook, [39 pelo Ollama](https://dev.to/shogun444/the-brutal-reality-of-running-gemma-4-locally-29e7).

### Placa de 6 GB

**Gemma 4 E4B.** Com contexto de 8 mil ocupa 3,2 GB de vídeo (imitado, b12138). Com 32 mil, 4,5 GB (medido). A GTX 1660 Super gerou [37 a 38](https://wpnews.pro/news/greencube-local-ai-index-llm-speeds-across-185-gpus-and-10-home-pcs) em conversas de verdade.

### Placa de 8 GB

**Gemma 4 E4B, com folga para a busca.**

| Placa | Gera | Fonte |
| --- | --- | --- |
| RTX 3060 Ti | 95 | [publicado](https://gist.github.com/selfup/8954c1850d9103dce94e8d191f57a119) |
| RX 5700 XT | 63 a 72 | [publicado](https://wpnews.pro/news/greencube-local-ai-index-llm-speeds-across-185-gpus-and-10-home-pcs) |
| RTX 5060 | 56 | a mesma página |
| RX 6600 | 42 a 44 | a mesma página |
| RX 580 | 10,5 a 10,7 | a mesma página |

A RX 580 passa rente ao corte, e a fonte não explica por quê. No [placar público do Vulkan](https://github.com/ggml-org/llama.cpp/discussions/10879) ela gera 39 com um modelo de 7 bilhões. Falta medir o Gemma 4 nela com outro programa.

O 12B quase enche uma placa dessas. Na RX 5700 XT, inteiro na placa, ele gerou de 20 a 35 em conversas curtas e [parou de funcionar quando a conversa cresceu](https://blog.greencube.app/blog/gemma-4-requirements).

### Placa de 12 GB

**Gemma 4 12B.** Com contexto de 32 mil ocupa de 8,0 a 8,5 GB de vídeo (medido). O arquivo do Google com a cabeça ocupou 8,9 GB (medido, b12138).

| Placa | Arquivo | Sem a cabeça | Com a cabeça | Base |
| --- | --- | --- | --- | --- |
| RTX 4070, pelo CUDA | do Google | 55 | 107 (b12138) | medido |
| RTX 4070, pelo Vulkan | do Google | 51 | não medido | medido |
| RTX 4070, pelo CUDA | da Unsloth | 57 | 126 | medido |
| RTX 4070, pelo Vulkan | da Unsloth | não medido | 116 | medido |
| RTX 3060, pelo CUDA | com o mesmo nome do da Unsloth | [38](https://www.localmaxxing.com/en/runs/cmr3p0jrv06xipi01ecdv11ph/gemma-4-12b-it-q4-k-xl-rtx-3060-37-7-tps) | [90](https://www.localmaxxing.com/en/runs/cmr3ynprv0007nv0192k93bri/gemma-4-12b-it-q4-k-xl-rtx-3060-89-7-tps) | publicado |

O Google publica o 12B no formato deste motor (GGUF), mas não a cabeça. A que medi é a conversão da Unsloth, também na linha do arquivo do Google. As duas rodadas da RTX 3060 usaram motores e ajustes diferentes, então a diferença entre elas não é só da cabeça. O site marca as duas como não verificadas.

### Placa de 16 GB

**Gemma 4 12B, com folga.** Na RTX 5070 Ti ele gerou 89, e 226 com a cabeça MTP. O 26B gerou 170, e 323 com a cabeça, na mesma placa ([publicado](https://discuss.ai.google.dev/t/gemma-4-mtp-on-an-rtx-5070-ti-throughput-gains-frequent-greedy-output-divergence-and-paired-quality-evidence/177676)).

O 26B ainda não é a indicação: a fonte não diz o contexto nem a memória que ele usou. O arquivo do Google (`google/gemma-4-26B-A4B-it-qat-q4_0-gguf`, conferido em 23/12/2026) tem 13,4 GB, que a página escreve como 14,4 porque conta 1 GB como mil MB. A parte de imagem pede mais 1,1 GB. Sobra pouco para a conversa e para o Windows. Falta medir.

### Placa de 24 GB

**Gemma 4 26B.** Na RTX 3090 ele gerou 160 e leu 4.506, numa prova com 4 mil tokens lidos e 128 gerados ([publicado](https://atomic.chat/blog/guides/best-local-llms-for-rtx-3090)). Com contexto de 32 mil, ocupou 17,0 GB. O arquivo é da própria Atomic Chat, não o do Google. O 12B, na mesma placa, gerou 84.

A regra do catálogo indica o 12B até alguém medir o 26B inteiro numa placa assim: a nota dele nas tarefas do Estúdio foi feita com ele dividido com a RAM, e essa prova não vale para o outro modo.

## Modelo maior, dividido com a RAM

O motor sabe deixar uma parte do modelo na placa e o resto na RAM. Em quatro faixas, o modelo seguinte roda assim:

| Placa | Inteiro na placa | O seguinte, dividido | Base do dividido |
| --- | --- | --- | --- |
| 4 GB | E2B: 39 a 73 | E4B: 20 a 24 | publicado |
| 6 GB | E4B: 37 a 38 | 12B: até 12 ou 13 | imitado, b12138 |
| 8 GB | E4B: 42 a 95 | 12B: até 25 | imitado, b12138 |
| 12 GB | 12B: 38 a 126 | 26B, com a cabeça MTP: 65 | medido, b12138, neste PC de 64 GB de RAM |

- **O E4B em 4 GB** pede 2,6 GB de vídeo e 3,4 GB de RAM (imitado, b12138). A RTX 3050 de notebook gerou [24](https://dev.to/shogun444/the-brutal-reality-of-running-gemma-4-locally-29e7), com o PC em 13 GB de RAM em uso. A GTX 1650 gerou [cerca de 20](https://wpnews.pro/news/greencube-local-ai-index-llm-speeds-across-185-gpus-and-10-home-pcs), e uma GTX 1650 Ti chegou a [33 no pico](https://github.com/xbill9/gemma4-dev/blob/main/benchmarks/ROLLUP.md). Só serve em PC com 16 GB de RAM ou mais.
- **O 12B em 6 GB** passa rente ao corte já no teto. O computador de verdade deve ficar abaixo.
- **O 26B em 12 GB** é o modelo que o cofre usa para responder com fonte. Ele acertou 15 de 15 nas provas e 30 de 30 nas tarefas do Estúdio. Mas a velocidade varia: na primeira rodada leu 70 e gerou 38; na segunda, 358 e 65. O 12B lê cerca de 2.200.

**A regra de empate do catálogo põe primeiro quem cabe inteiro na placa.** Até a versão 2026.12.7 do contrato ela não olhava isso, e os divididos vinham antes. Agora, nas quatro faixas da tabela, o resumo e a regra dizem o mesmo: os da segunda coluna.

**O número de memória livre que o motor diz não é a memória livre.** No Windows, é quanto o sistema deixaria para ele. Com a placa vazia ou com outro programa segurando 2,8 GB, ele diz o mesmo: 11.106 MB nesta placa. Com o 12B carregado, ainda dizia uns 8.600, quando sobravam menos de 3.900 (conferido em 31/12/2026, no b12138). Quem abre o modelo é que precisa descontar o que os outros usam. A nossa conta para imitar uma placa menor misturava os dois números: com o PC ocupado, a placa imitada saía até 1,3 GB maior que o pedido. É o que explica o E4B em 4 GB e o 12B em 8 GB terem entrado divididos em 23/12/2026 e inteiros em 26/12/2026, com os mesmos ajustes. A conta foi corrigida, e as oito medidas com placa imitada foram refeitas.

**As medidas com placa imitada são só do texto.** Quem abre o modelo com a parte de imagem precisa de mais memória: 1,1 GB no E2B.

**Quem usa a placa junto com o modelo precisa de mais folga.** A tabela é a do Cofre, em que só o modelo ocupa a placa. O render do Estúdio usa até 1,4 GB dela ao mesmo tempo, e por isso ele indica o E2B em placa de 6 GB. Numa de 4 GB, com o render ao lado, nem o E2B cabe inteiro: a regra ainda o indica, por ser o que ocupa menos memória. Imitado em 31/12/2026, com a parte de imagem e 1,4 GB da placa ocupados (b12138): nenhuma das 36 camadas coube, porque a parte de imagem ficou com o espaço. Ele gerou 29, quase o mesmo que só no processador (30 a 34), e leu de 1.000 a 1.600, contra 240 a 270. A folga de cada um está em `regras.folga_mb`, na lista única.

## Vídeo integrado

Neste PC o vídeo integrado, que é dos menores, gera 7 com o E2B, contra 35 do processador. Em notebook, os números publicados mostram outra coisa: a integrada gera de 0,8 a 1,3 vez o que o processador gera e lê de 3 a 5 vezes mais rápido. Numa pergunta de 2 mil tokens, o notebook com i5-1340P esperou [2,6 segundos na integrada e 11,8 no processador](https://dev.to/gde/one-llamacpp-commit-makes-gemma-4-e2b-read-prompts-259x-faster-on-an-intel-iris-xe-15g7).

Para comparar os dois jeitos num computador, some o tempo de ler e o de gerar na mesma pergunta: olhar só a geração pode escolher o jeito errado. As medidas publicadas são em Linux; no Windows falta conferir.

## Quantos fios usar

Mais fios nem sempre ajudam. No notebook com i7-1360P, 4 fios geraram de 22 a 27 e [16 fios, no perfil equilibrado, só 9](https://dev.to/gde/gemma-4-e2b-on-an-intel-iris-xe-laptop-at-every-power-profile-1lo2). Aqui, com o E2B, 4 fios geram quase o mesmo que 12 (33 e 35), mas leem a metade (406 e 835).

## Transcrição

Com o Whisper large-v3-turbo; aqui, no whisper.cpp b5130. O corte é de 1 vez o tempo real.

| Computador | Vezes o tempo real | Base |
| --- | --- | --- |
| RTX 4070 | 48 | medido |
| Ryzen 9 7900X, 12 fios | 4,9 | medido |
| O mesmo, com 4 e com 2 fios | até 2,3 e até 1,3 | imitado |
| PC com 32 GB de RAM, sem usar placa | 2,5 a 3,5 | [publicado](https://note.com/hoshimonodesign/n/n8d6947f71792?hl=en), sem dizer o motor |
| Notebook antigo de quatro núcleos | 0,14 | [publicado](https://www.logeshwaran.org/2026/10/run-whisper-locally.html) |

**No computador fraco esse modelo não passa do corte.** No notebook antigo, um vídeo de 10 minutos levaria 71 minutos. A mesma página mediu modelos menores no mesmo notebook, em versões que só entendem inglês:

| Modelo | Com o whisper.cpp, o motor do cofre | Com o faster-whisper, outro motor |
| --- | --- | --- |
| small.en | 0,38 | 1,4 |
| base.en | 1,3 (1,7 na versão comprimida) | 4,1 |

Falta provar em português as duas coisas: o acerto e a velocidade.

## Busca

O corte é de 5 trechos por segundo.

| Modelo | 12 fios (medido) | 4 fios, só com AVX2 (imitado) | RTX 4070 (medido) |
| --- | --- | --- | --- |
| Qwen3-Embedding 0.6B, em uso | 7 | até 2 | 224 |
| EmbeddingGemma 2, em observação | 20 | até 7 | 395 |

Num processador fraco, o modelo em uso não passa do corte nem no teto. O EmbeddingGemma 2 passa no teto, mas o computador de verdade costuma ficar abaixo dele: espero que muitos reprovem. Não achei medida publicada de busca em processador fraco.

## Cabeça MTP

A cabeça adianta alguns tokens, e o modelo confere. Neste laboratório ela sempre ganhou: de 11% (imitado) a 122% no b13604, e 144% no 12B com o b12138. O ganho cai com o processador: no E4B, foi de 122% com 12 fios e de 14% com 4 fios e só AVX2 (imitado). Nos notebooks, rendeu [1,3 vez na Radeon integrada](https://dev.to/gde/gemma-4-e2b-on-a-laptops-integrated-radeon-gpu-with-llamacpp-vulkan-and-a-speculative-drafter-nif), e na Iris Xe ficou [mais lenta](https://dev.to/gde/gemma-4-e2b-on-an-intel-iris-xe-laptop-vulkan-sycl-openvino-or-the-cpu-437f). Vale medir com e sem, e ligar só quando ganhar.

A resposta também não é sempre a mesma. Num estudo com 200 perguntas, o 12B deu [112 respostas iguais, letra por letra](https://discuss.ai.google.dev/t/gemma-4-mtp-on-an-rtx-5070-ti-throughput-gains-frequent-greedy-output-divergence-and-paired-quality-evidence/177676), e a nota mudou 0,83 ponto para menos. Aqui, o 12B já fez as provas com a cabeça ligada: 13 de 15, a mesma nota do arquivo do Google sem ela, e 30 de 30 nas tarefas do Estúdio. Faltam o E2B e o E4B.

## O que ainda falta provar

- O 26B em placa de 16 GB: quanto contexto cabe.
- O vídeo integrado de um notebook no Windows, com contexto de 8 mil.
- O E2B e o E4B com a cabeça MTP nas provas: só a velocidade foi medida.
- A busca em processador fraco.
- Um Whisper menor em português: o acerto e a velocidade.
- Placa Intel Arc com o Gemma 4: só há número dela com outro modelo, no placar do Vulkan.
