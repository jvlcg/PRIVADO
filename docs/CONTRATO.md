# Contrato do Cofre, versão 2026.12.1

Gerado por `dev\ferramentas\contrato.py --md`. Não edite à mão: mude o `contrato.py` e gere de novo. A Central serve o mesmo conteúdo em `GET /api/contrato`.

Ponte de IA local: uma central que liga os serviços e divide a placa de vídeo, e um servidor de modelos no formato OpenAI.

- Central: `http://127.0.0.1:8070`
- Modelos: `http://127.0.0.1:8080/v1`

## Regras

- Tudo escuta só em 127.0.0.1. Chame a Central pelo seu programa, não pela página do navegador: pedido com Origin de outro endereço recebe 403.
- Todo POST leva Content-Type: application/json.
- Decida pelo status HTTP e pelo campo codigo. O texto de erro pode mudar.
- A porta 8080 (modelos) pede a chave no cabeçalho Authorization: Bearer. A Central (8070) não pede chave.
- No campo model da porta 8080, use o nome do papel. O modelo por trás pode mudar; o nome do papel não.
- Com modo_jogo verdadeiro, não ligue nada e não use a placa de vídeo.
- Desligue ou descarregue só o que você ligou ou carregou.
- A reserva da placa é um acordo entre programas: o servidor de modelos não a consulta. Durante a sua reserva, não chame o modelo.

## Papéis

| Papel | Rota na porta 8080 | Uso |
| --- | --- | --- |
| `studio-agente` | `/v1/chat/completions` | O modelo que o editor de vídeo Studio usa para conversar e chamar ferramentas (tool calling). |
| `studio-visao` | `/v1/chat/completions` | O modelo que o Studio usa para descrever quadros e imagens do vídeo (precisa entender imagem). |
| `studio-embeddings` | `/v1/embeddings` | Vetores para o Studio achar trechos, cenas e legendas parecidos. |

O modelo de cada papel, com contexto, ferramentas, imagem e memória, está em `GET /api/modelos`.

## Servidor de modelos (porta 8080)

- **endereco:** http://127.0.0.1:8080/v1
- **formato:** OpenAI: /v1/chat/completions e /v1/embeddings
- **chave:** Authorization: Bearer <chave>. Sem ela: 401. /health responde sem chave.
- **model:** o nome do papel
- **raciocinio:** Vem ligado e gasta o max_tokens. Para resposta direta: chat_template_kwargs: {enable_thinking: false}. Com raciocínio, use 1500 tokens ou mais. O raciocínio vem em reasoning_content, não em content.
- **imagem:** image_url com data:image/png;base64,... dentro de content. file:// é recusado.
- **embeddings:** Vetores já normalizados. O parâmetro dimensions é ignorado. Guarde o id do modelo junto do índice.
- **descarga:** Modelo parado sai da memória em 15 minutos e volta no pedido seguinte: use tempo limite de 60 s ou mais.
- **ordem:** Para ter o agente e os embeddings juntos na memória, chame os embeddings primeiro.

## Rotas da Central (porta 8070)

### GET /health

Resposta:

- `status`: ok
- `contrato`: versão do contrato

### GET /api/contrato

Resposta: este documento, em JSON

### GET /api/estado

Resposta:

- `contrato`: versão do contrato (texto, AAAA.MM.N)
- `contrato_mudancas`: as últimas mudanças: [{data, versao, quebra, texto}], a mais nova primeiro
- `papeis_rev`: muda quando o modelo de um papel do contrato muda
- `servicos`: {chat, biblioteca, conselho, comfyui}: verdadeiro quando o serviço responde
- `ligando`: serviços que ainda estão abrindo
- `falhou`: serviços que não abriram em 5 minutos
- `modelos`: [{id, estado}] dos modelos na memória; vazio é normal
- `modo_jogo`: verdadeiro ou falso
- `placa`: {vram_usada_gb, vram_total_gb, watts} ou nulo, com até 10 s de atraso
- `memoria`: {ram_livre_gb, ram_total_gb}
- `reservas_gpu`: [{quem, vram_mb, prioridade, motivo, expira_em}]
- `pc_w`: consumo estimado do computador, em watts

Os outros campos são do painel e podem mudar sem aviso.

### GET /api/modelos

Consulta:

- `todos`: 1 inclui os papéis fora do contrato

Resposta:

- `papeis`: [{papel, uso, rota, modelo, servindo, apelido_em_dia}]
- `modelo`: {id, nome, parametros, quantizacao, formato, bytes, licenca, contexto, ferramentas, imagem, dimensao, vram_mb, carregado, medido_em}
- `servindo`: o id que responde pelo nome do papel agora; nulo com o chat desligado
- `apelido_em_dia`: falso depois de uma troca de modelo, até o chat reiniciar: nesse intervalo use modelo.id

### GET /api/fichas

Resposta:

- `modelos`: [{id, nome, tipo, papeis, licenca, redistribuir, origem, repositorio, revisao, bytes, arquivos[{caminho, bytes, sha256, url}], medidas}]
- `maquina`: onde as medidas foram feitas
- `motor`: versão do llama.cpp das medidas

### POST /api/ligar

Corpo:

- `servico`: chat, biblioteca, conselho ou comfyui
- `quem`: opcional: quem pede

Resposta:

- `ok`: verdadeiro ou falso
- `texto`: ligando, ja esta ligando ou ja estava ligado

chat liga só o servidor de modelos (agente, visão e embeddings). Nenhum modelo carrega antes do primeiro pedido. Acompanhe por /api/estado.

### POST /api/desligar

Corpo:

- `servico`: o mesmo de /api/ligar
- `quem`: o mesmo nome usado em /api/ligar
- `forcar`: opcional

Resposta:

- `ok`: verdadeiro ou falso
- `texto`: o que foi fechado

Erros: `NAO_E_SEU`, `CAMPO_INVALIDO`.

### POST /api/descarregar

Corpo:

- `modelo`: id do modelo ou nome do papel

Resposta:

- `ok`
- `texto`: ...

### POST /api/medir

Corpo:

- `papel`: nome do papel (ou modelo: id)

Resposta:

- `modelo`: id
- `carga_s`: segundos até a primeira resposta; nulo se já estava carregado
- `leitura_tok_s`: número
- `geracao_tok_s`: número
- `vram_mb`: memória de vídeo que o modelo ocupou; nulo se já estava carregado
- `contexto`: tokens
- `segundos`: duração da pergunta padrão
- `watts`: média do computador durante a medida (estimada)
- `wh_por_pergunta`: energia de uma pergunta padrão: ler 600 tokens e gerar 128

Erros: `MODO_JOGO`, `SERVICO_DESLIGADO`, `OCUPADO`, `NAO_ENCONTRADO`.

Texto fixo de cerca de 600 tokens e 128 gerados. Leva de 3 a 30 s. Em papel de embeddings devolve dimensao, trechos_s e wh_do_lote (32 trechos).

### GET /api/gpu

Resposta:

- `placa`: falso se não deu para ler a placa
- `total_mb`
- `usada_mb`
- `livre_mb`
- `reservado_mb`
- `disponivel_mb`: total - 512 - o maior entre usada e reservado
- `modo_jogo`
- `reservas`: como em /api/estado

### POST /api/gpu/reservar

Corpo:

- `quem`: texto, até 60 caracteres
- `vram_mb`: inteiro maior que zero
- `prioridade`: inteiro de 0 a 10; padrão 5
- `descarregar`: falso = só se couber, sem tirar nada da memória; padrão verdadeiro
- `motivo`: texto, até 200 caracteres
- `segundos`: de 30 a 7200; padrão 600

Resposta:

- `ok`
- `token`: guarde para renovar e liberar
- `expira_em`: data e hora com fuso
- `descarregados`: ids tirados da memória

Recusa (409):

- `ok`
- `codigo`: SEM_VRAM, OCUPADO ou MODO_JOGO
- `texto`
- `disponivel_mb`
- `reservas`
- `descarregados`
- `tente_em_s`: segundos até a reserva da frente vencer; nulo quando não depende de reserva

Erros: `CAMPO_INVALIDO`, `SEM_VRAM`, `OCUPADO`, `MODO_JOGO`.

### POST /api/gpu/renovar

Corpo:

- `token`
- `segundos`: opcional

Resposta:

- `ok`
- `expira_em`

Erros: `NAO_ENCONTRADO`.

### POST /api/gpu/liberar

Corpo:

- `token`

Resposta:

- `ok`

Erros: `NAO_ENCONTRADO`.

## Erros

Todo erro vem como `{"erro": "frase", "codigo": "CODIGO"}`.

| Status | Código | Quando |
| --- | --- | --- |
| 400 | `JSON_INVALIDO` | O corpo não é JSON. |
| 400 | `CAMPO_INVALIDO` | Falta um campo obrigatório ou o valor tem o tipo errado. O campo erro diz qual. |
| 403 | `ORIGEM` | Pedido vindo de outro site, ou POST sem Content-Type: application/json. |
| 404 | `ROTA` | A rota não existe. |
| 404 | `NAO_ENCONTRADO` | Token de reserva vencido ou liberado; papel ou modelo desconhecido. |
| 409 | `MODO_JOGO` | Modo jogo ligado: nada liga e a placa não é cedida. |
| 409 | `SEM_VRAM` | Não cabe. Veja disponivel_mb, reservas e tente_em_s. |
| 409 | `OCUPADO` | Um modelo está respondendo, ou outra medida está em andamento. Veja tente_em_s. |
| 409 | `SERVICO_DESLIGADO` | O serviço que a rota usa não está ligado. |
| 409 | `NAO_E_SEU` | Desligar um serviço que outro ligou, sem forcar. |
| 500 | `INTERNO` | Defeito da Central. O pedido estava certo. |

## Prioridade da reserva

| Prioridade | Nome | O que faz | Para quê |
| --- | --- | --- | --- |
| 0 a 2 | só se couber | Usa só a memória livre. Nunca tira um modelo da memória. | transcrição, pré-visualização e tudo que também roda no processador |
| 3 a 7 | pode pedir espaço | Se faltar memória, tira da memória os modelos parados do chat e o que o ComfyUI parado guarda. Se um modelo estiver respondendo, recebe 409 OCUPADO. | render e exportação (use 5) |
| 8 a 10 | urgente | Tira os modelos da memória mesmo que um esteja respondendo: a resposta em andamento é cortada. | só a pedido direto da pessoa |

O número não ordena reservas: uma reserva nunca derruba outra. Com descarregar: false, qualquer prioridade se comporta como 0 a 2. O agente não precisa de reserva: o servidor de modelos cuida da própria memória.

## Versão

Confira contrato a cada uso. Se for mais novo que o último que você testou, leia contrato_mudancas: quebra verdadeiro pede ajuste.

| Data | Versão | Quebra | Mudança |
| --- | --- | --- | --- |
| 2026-12-23 | 2026.12.1 | não | Primeira versão numerada: o número aparece em /api/estado, /health e /api/contrato. |
| 2026-12-23 | 2026.12.1 | não | A porta 8080 aceita o nome do papel no campo model (studio-agente, studio-visao, studio-embeddings). |
| 2026-12-23 | 2026.12.1 | não | Pedido errado devolve 400 com erro e codigo; antes vinha 404 ou 500. |
| 2026-12-23 | 2026.12.1 | não | Reserva: campo descarregar, tente_em_s no 409, e nada é descarregado quando o pedido não vai caber. |
| 2026-12-23 | 2026.12.1 | sim | Reserva com prioridade 3 a 7 recebe 409 OCUPADO enquanto um modelo responde; 8 a 10 descarrega assim mesmo. |
| 2026-12-23 | 2026.12.1 | não | O ComfyUI só reserva a placa enquanto tem trabalho na fila; parado, não segura mais 8 GB. |
| 2026-12-23 | 2026.12.1 | não | Rotas novas: /api/modelos, /api/fichas, /api/medir, /api/desligar e /api/contrato. |
| 2026-12-23 | 2026.12.1 | não | Chave só do Estúdio, separada da principal, que pode ser trocada sem afetar o resto. |
