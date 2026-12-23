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
| `maquinas` | as máquinas em que houve medida, cada uma com um nome. Cada medida aponta para uma |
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

### Medidas

Uma medida por jeito de rodar e por variante.

| Campo | O que é |
| --- | --- |
| `jeito` | `cuda`, `vulkan` ou `processador`. A prova vale para o jeito em que foi feita |
| `variante` | nulo na medida principal daquele jeito: é a que a recomendação usa. Com texto, é uma medida ao lado: `sem-mtp`, `video-integrado`, `limite-4096`, `4-fios` |
| `maquina` | o nome de uma das máquinas de `maquinas` |
| `motor`, `data` | o motor com a versão, e o dia |
| `grau` | 2: medido em velocidade, memória e provas curtas. 3: medido também nas tarefas reais do Estúdio |
| `velocidade_e_teto` | verdadeiro nas medidas simuladas (memória de vídeo limitada, menos fios do processador). A divisão da memória é real; a velocidade é teto, não prova |
| `contexto` | os tokens de contexto da medida. A memória depende dele |
| `raciocinio` | como estava o raciocínio nas provas curtas. Hoje, sempre `desligado` |
| `carga_s`, `vram_mb`, `ram_mb` | tempo de carga, memória de vídeo e pico de RAM |
| `leitura_tok_s`, `geracao_tok_s`, `wh_por_pergunta` | conversa: a pergunta padrão, que lê cerca de 600 tokens e gera 128 |
| `trechos_s`, `dimensao` | busca: um lote de 32 trechos |
| `vezes_o_tempo_real` | transcrição: segundos de áudio por segundo de trabalho |
| `provas` | os acertos de cada prova, como `{"acertos": 5, "total": 5}` |

As provas: `instrucao`, `nao_inventar` e `ferramentas` (cinco itens cada, em português, conferidos por código), `imagem` (três figuras), `busca` (12 perguntas), `busca_de_imagem` (oito figuras), `transcricao` (erro de palavras) e `tarefas_do_estudio` (as tarefas reais de edição, medidas pelo Estúdio). `falhas` lista os itens errados.

## Os graus de prova

1. Só a ficha do fabricante: o modelo não tem medida.
2. Medido em velocidade, memória e provas curtas.
3. Medido também nas tarefas reais do Estúdio.

O aplicativo vendido só indica o que tem prova no jeito de rodar daquela máquina.

## Os cortes

`regras.cortes` diz, por papel, o mínimo para um modelo ser indicado. Os números moram em `catalogo\modelos.json`, seção `regras`, e não no código.

| Corte | De onde vem o valor |
| --- | --- |
| `ferramentas_min`, `instrucao_min` | a fração de acertos da prova (0,6 é 60%) |
| `geracao_min_tok_s` | `geracao_tok_s` da medida principal daquele jeito |
| `acerto_min` | a fração de acertos da prova de busca |
| `trechos_min_por_s` | `trechos_s` |
| `vezes_o_tempo_real_min` | `vezes_o_tempo_real` |

Como aplicar, para um papel e um jeito de rodar:

1. Entram os modelos que têm o papel.
2. Pega-se a medida principal daquele jeito (`variante` nula). Sem ela, o modelo não passa: falta medida.
3. A velocidade vem dessa medida. A prova curta vem dela também; se ela não tiver prova, vale a de outro jeito, porque o modelo é o mesmo.
4. Um valor abaixo do mínimo reprova. Uma medida que falta não reprova nem aprova: o modelo fica sem indicação.
5. Licença e fonte oficial são conferidas à parte: `licenca.pode_vender` verdadeiro e todos os arquivos com `oficial` verdadeiro.

`lista.py --cortes` mostra o resultado de hoje. A função é `aplicar_cortes`, em `lista.py`: é a referência para o Estúdio e para o produto chegarem ao mesmo resultado.

`regras.empate` diz como desempatar: com diferença de até `margem_de_acertos` acertos, ganha o que pede menos memória e, depois, o mais rápido.

## O que mudou em relação à proposta do plano

- As provas vêm em números (`{"acertos": 5, "total": 5}`), e não em texto (`"5/5"`): ninguém precisa separar o texto para fazer conta.
- A máquina de cada medida vem pelo nome, com os dados em `maquinas`: assim cabem medidas de outras máquinas.
- Entraram `variante` e `velocidade_e_teto`, para separar a medida principal das simuladas.
- Entraram `grau` no modelo, `em_uso`, `papeis` no topo e `limite_de_raciocinio`.
