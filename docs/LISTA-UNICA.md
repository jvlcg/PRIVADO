# Lista única de modelos, formato 1

Um arquivo só para o Cofre e o Estúdio. Ele diz, de cada modelo baixado: a licença, de onde vem cada arquivo, o que foi medido em cada jeito de rodar e em que papéis ele serve. Traz também os cortes da regra de recomendação, para a regra ser a mesma nos dois aplicativos.

- **Onde está:** a Central entrega em `GET /api/lista`. Um retrato em arquivo vai para a ponte junto de cada relatório.
- **Quem gera:** `dev\ferramentas\lista.py`, a partir de `catalogo\modelos.json` (o catálogo e os cortes), `estado.json` (o que foi baixado, com o SHA-256), `medidas.json` (as medidas) e `papeis.json` (quem ocupa cada papel).
- **Esquema:** `dev\conformidade\lista-unica.schema.json` (JSON Schema). `lista.py --validar arquivo.json` confere um arquivo.
- **Regra de leitura:** ignore os campos que você não conhece. O número do formato só muda quando um campo obrigatório muda de sentido.

## O arquivo

| Campo | O que é |
| --- | --- |
| `formato` | `1` |
| `gerado_em` | a data, como `2026-12-23` |
| `origem` | quem gerou: o projeto e a versão do contrato |
| `regras` | os cortes da regra de recomendação e o desempate (mais abaixo) |
| `papeis` | a lista única de papéis, com o que cada nome quer dizer |
| `maquinas` | as máquinas em que houve medida, cada uma com um nome: `laboratorio` e as outras, medidas com `scripts\medir-este-pc.ps1`. Cada medida aponta para uma |
| `modelos` | os modelos |

## Cada modelo

| Campo | O que é |
| --- | --- |
| `id`, `nome` | o identificador (o mesmo do servidor de modelos) e o nome para mostrar |
| `papeis` | o que o modelo sabe fazer: `conversa`, `agente`, `visao`, `busca`, `transcricao` e os outros de `papeis` |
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

Cada arquivo tem `uso` (`pesos`, `imagem`, `mtp` ou `configuracao`), `repositorio`, `revisao` (o commit exato), `caminho`, `bytes`, `sha256` e `oficial`.

`oficial` é verdadeiro quando o repositório é da mesma organização que fez o modelo. Um modelo do Google baixado da página da Unsloth, ou do repositório do próprio motor, tem `oficial` falso.

Um arquivo pode vir de outro repositório que o do modelo, e então `repositorio` e `revisao` são os dele. É o caso da cabeça MTP do Gemma 4: o Google publica a origem, e o arquivo pronto vem de outra página.

`em_teste` só aparece quando é verdadeiro: o arquivo foi baixado para medir e não faz parte do que é servido. Ele não conta em `bytes` nem na pergunta se a fonte é oficial. As medidas feitas com ele ficam ao lado, como variantes (`com-mtp`, `cuda-b13604-mtp`).

### Medidas

Uma medida por jeito de rodar e por variante.

| Campo | O que é |
| --- | --- |
| `jeito` | `cuda`, `vulkan` ou `processador`. A prova vale para o jeito em que foi feita |
| `variante` | nulo na medida principal daquele jeito: é a que a recomendação usa. Com texto, é uma medida ao lado: `sem-mtp`, `com-mtp`, `video-integrado`, `limite-4096`, `4-fios`, ou o motor em que foi feita (`cuda-b13604`, `cpu-b13604`, `vulkan-b13604-mtp`) |
| `maquina` | o nome de uma das máquinas de `maquinas` |
| `motor`, `data` | o motor com a versão, e o dia |
| `grau` | 2: medido em velocidade, memória e provas curtas. 3: medido também nas tarefas reais do Estúdio |
| `velocidade_e_teto` | verdadeiro nas medidas simuladas (memória de vídeo limitada, menos fios do processador). A divisão da memória é real; a velocidade é teto, não prova |
| `contexto` | os tokens de contexto da medida. A memória depende dele |
| `raciocinio` | como estava o raciocínio nas provas curtas. Hoje, sempre `desligado` |
| `carga_s`, `vram_mb`, `ram_mb` | tempo de carga, memória de vídeo e pico de RAM |
| `leitura_tok_s`, `geracao_tok_s`, `wh_por_pergunta` | conversa: a pergunta padrão, que lê cerca de 600 tokens e gera 128 |
| `leitura_morna_tok_s`, `geracao_morna_tok_s` | a mesma pergunta feita pela segunda vez, com o motor aquecido. No Vulkan a primeira paga a compilação, e a diferença é grande. As medidas antigas não têm estes campos |
| `trechos_s`, `dimensao` | busca: um lote de 32 trechos |
| `vezes_o_tempo_real` | transcrição: segundos de áudio por segundo de trabalho |
| `provas` | os acertos de cada prova, como `{"acertos": 5, "total": 5}` |

As provas: `instrucao`, `nao_inventar` e `ferramentas` (cinco itens cada, em português, conferidos por código), `imagem` (três figuras), `busca` (12 perguntas), `busca_de_imagem` (oito figuras), `transcricao` (erro de palavras) e `tarefas_do_estudio` (as tarefas reais de edição, medidas pelo Estúdio). `falhas` lista os itens errados, e `data` e `motor` dizem quando e com que motor as provas curtas foram feitas.

Em `tarefas_do_estudio`: `acertos` é a mediana das rodadas e `total`, o número de tarefas. Vêm junto `rodadas` (os acertos de cada uma), `acertos_somados`, `segundos` (a mediana por rodada), `raciocinio`, `limite_de_raciocinio`, `ferramentas_versao`, `por_tarefa` (em quantas rodadas cada tarefa saiu certa), `como` (inteiro na placa ou dividido com a RAM), `revisao`, `motor`, `contrato`, `quando` e `fonte`. Outras medidas do mesmo modelo no mesmo jeito ficam em `outras`.

`ferramentas_versao` é a versão das ferramentas do Diretor do Estúdio com que a nota foi medida. Nota de versão diferente não se compara: na frente fica sempre a da versão mais nova.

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

1. Dois modelos empatam quando a soma dos acertos das rodadas (`acertos_somados`) difere em até `margem_da_soma` do máximo possível. Hoje é 0,067: 2 acertos em 30. `margem_de_acertos` é a margem sobre a mediana, para quem só tem a mediana.
2. No grupo empatado, vem primeiro quem tem prova no jeito de rodar daquela máquina.
3. Se a prova está no teto, ela deixou de separar os modelos, e vale `no_teto`: `maior`, o modelo maior primeiro. Está no teto quando o melhor do grupo fica a menos de uma margem do máximo.
4. Abaixo do teto vale `desempate`: ganha o que pede menos memória e, depois, o mais rápido.

A função `aplicar_cortes` só aplica os cortes. O desempate é feito por quem recomenda.

## O que mudou em relação à proposta do plano

- As provas vêm em números (`{"acertos": 5, "total": 5}`), e não em texto (`"5/5"`): ninguém precisa separar o texto para fazer conta.
- A máquina de cada medida vem pelo nome, com os dados em `maquinas`: assim cabem medidas de outras máquinas.
- Entraram `variante` e `velocidade_e_teto`, para separar a medida principal das simuladas.
- Entraram `grau` no modelo, `em_uso`, `papeis` no topo e `limite_de_raciocinio`.
