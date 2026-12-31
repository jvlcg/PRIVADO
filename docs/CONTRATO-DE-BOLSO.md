# Contrato de bolso do Cofre, versão 2026.12.9

Gerado por `dev\ferramentas\contrato.py --gravar`. Não edite à mão: mude o `contrato.py` e gere de novo.

O contrato do Cofre reduzido ao que o produto leva: uma central que divide a placa de vídeo e um servidor de modelos no formato OpenAI, sem nada que seja só de uma máquina.

É o mesmo contrato de `docs\CONTRATO.md`, sem o que só existe no laboratório (a lista está no fim). Uma implementação qualquer, seja o produto ou o Cofre de bolso que o Estúdio leva, prova que o segue passando na suíte de conformidade: `dev\conformidade\conformidade.py`.

## Endereços e chave

- Os dois endereços, o da central e o do servidor de modelos, vêm no campo `enderecos` de `GET /api/contrato`. Podem ser portas diferentes ou a mesma.
- O campo `autenticacao` diz quem pede chave: `chave` (sem ela, 401) ou `opcional` (sem ela o pedido passa, mas a chave errada é recusada). Quem usa manda a chave sempre. Nele, `portas_dos_modelos` diz se as outras portas que o servidor de modelos abre pedem a mesma chave: `chave` (o que vale sem o campo) ou `livre`.

## Regras

- Tudo escuta só em 127.0.0.1. Chame a central pelo seu programa, não pela página do navegador: pedido com Origin de outro endereço recebe 403.
- Todo POST leva Content-Type: application/json.
- Decida pelo status HTTP e pelo campo codigo. O texto de erro pode mudar.
- Mande a chave em todo pedido, no cabeçalho Authorization: Bearer, também à central. Só /health responde sem chave. O campo autenticacao diz o que a instalação exige: "chave" recusa o pedido sem chave (401 SEM_CHAVE); "opcional" deixa passar o pedido sem chave, mas recusa a chave errada.
- Os endereços não são fixos: a central e o servidor de modelos podem estar em qualquer porta desta máquina, ou na mesma. Leia os dois em enderecos.
- Toda porta que o servidor de modelos abre, ou que um programa aberto por ele abre, pede a mesma chave. A instalação em que isso não vale diz autenticacao.portas_dos_modelos: "livre"; sem o campo, vale "chave". Quem usa fala só com os dois endereços de enderecos.
- No campo model do servidor de modelos, use o nome do papel. O modelo por trás pode mudar; o nome do papel não.
- Desligue ou descarregue só o que você ligou ou carregou.
- A reserva da placa é um acordo entre programas: o servidor de modelos não a consulta. Numa reserva para trabalho fora do servidor de modelos (render, transcrição), não chame o modelo enquanto ela durar.
- Rodada longa com um modelo (testes, medidas, uma sessão do agente que não pode parar no meio): reserve o tamanho dele (vram_mb, em /api/modelos) antes de carregá-lo, diga o motivo, renove enquanto durar e libere no fim. Um jeito em teste só no processador tem vram_mb zero: não há o que reservar. Os outros programas esperam pelo tente_em_s.
- Sem reserva, um modelo parado pode sair da memória a pedido de outro programa. Ele volta sozinho no pedido seguinte; só o tempo de carga se perde.
- Antes de um pedido que vai carregar modelo (carregado falso em /api/modelos), olhe /api/gpu: havendo reserva de outro programa e o modelo não cabendo em disponivel_mb, espere a reserva vencer.
- Modelos em teste (em_teste em /api/modelos) são pedidos pelo id, um por vez, e descarregados no fim com /api/descarregar. Eles saem da lista sem aviso de quebra.
- Ignore os campos que você não conhece: uma instalação pode mandar mais do que o contrato pede.
- Trate um 409 com código que você não conhece como recusa: não repita antes de tente_em_s, ou de 30 segundos quando ele não vier.
- Ao falar com a central e com o servidor de modelos, não siga redirecionamento e não use proxy: a chave iria junto para outro endereço. Um 3xx vale como erro. O urllib, o requests e o httpx fazem as duas coisas se ninguém disser o contrário.

## Papéis

| Papel | Rota no servidor de modelos | Uso |
| --- | --- | --- |
| `studio-agente` | `/v1/chat/completions` | O modelo que o editor de vídeo Studio usa para conversar e chamar ferramentas (tool calling). |
| `studio-visao` | `/v1/chat/completions` | O modelo que o Studio usa para descrever quadros e imagens do vídeo (precisa entender imagem). |
| `studio-embeddings` | `/v1/embeddings` | Vetores para o Studio achar trechos, cenas e legendas parecidos. |

O modelo de cada papel, com contexto, ferramentas, imagem e memória, está em `GET /api/modelos`.

## Servidor de modelos

- **endereco:** o de enderecos.modelos
- **formato:** OpenAI: /v1/chat/completions e /v1/embeddings
- **chave:** Authorization: Bearer <chave>. Sem ela: 401. /health responde sem chave.
- **model:** o nome do papel
- **raciocinio:** Vem ligado e gasta o max_tokens. Para resposta direta: chat_template_kwargs: {enable_thinking: false}. Com raciocínio, mande também reasoning_budget_tokens (por exemplo 600): passado esse tanto, o modelo é levado a responder. Sem o limite, um raciocínio que não termina volta com content vazio. O raciocínio vem em reasoning_content, não em content.
- **imagem:** image_url com data:image/png;base64,... dentro de content. file:// é recusado.
- **embeddings:** Vetores já normalizados. O parâmetro dimensions é ignorado. Guarde o id do modelo junto do índice.
- **descarga:** Modelo parado sai da memória em 15 minutos e volta no pedido seguinte: use tempo limite de 60 s ou mais.
- **ordem:** Para ter o agente e os embeddings juntos na memória, chame os embeddings primeiro.

## Rotas da central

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
- `servicos`: {chat}: verdadeiro quando o servidor de modelos responde
- `ligando`: serviços que ainda estão abrindo
- `falhou`: serviços que não abriram em 5 minutos
- `modelos`: [{id, estado}] dos modelos abertos; vazio é normal. estado: loading (carregando), loaded (na placa) ou sleeping (parado há mais de 15 min: a placa já foi devolvida e ele acorda no próximo pedido)
- `placa`: {vram_usada_gb, vram_total_gb, watts} ou nulo, com até 10 s de atraso
- `memoria`: {ram_livre_gb, ram_total_gb}
- `motor`: o motor de IA em uso e a versão dele, como nas medidas da lista (ex.: llama.cpp b12138); nulo se não deu para ler
- `reservas_gpu`: [{quem, vram_mb, prioridade, motivo, expira_em}]

Outros campos podem existir: ignore.

### GET /api/modelos

Resposta:

- `papeis`: [{papel, uso, rota, modelo, servindo, apelido_em_dia}]
- `modelo`: {id, nome, parametros, quantizacao, formato, bytes, licenca, contexto, ferramentas, imagem, dimensao, vram_mb, medido_em, estado, carregado}
- `estado`: unloaded, loading, loaded ou sleeping; nulo se o servidor de modelos não serve o modelo ou está desligado
- `carregado`: verdadeiro só com estado loaded
- `em_teste`: [modelo]: modelos baixados, fora dos papéis do contrato, que o servidor de modelos serve pelo id para quem quiser medi-los. Um deles pode ser o mesmo modelo servido de outro jeito: aí traz variante_de (o id do modelo), jeito (processador ou cuda), limite_vram_mb (a placa imitada, ou nulo), ocupado_mb (quanto dessa placa está com outro programa, ou nulo) e inteiro (se ele coube inteiro nela; nulo sem medida ou só no processador), e vram_mb e medido_em são a medida desse jeito. Peça o de placa imitada sem outro modelo na memória. Para mandar a nota de um jeito, escreva o id dele em modelo
- `servindo`: o id que responde pelo nome do papel agora; nulo com o chat desligado
- `apelido_em_dia`: falso depois de uma troca de modelo, até o chat reiniciar: nesse intervalo use modelo.id

### GET /api/lista

Resposta:

- `formato`: 1
- `gerado_em`: data
- `origem`: {projeto, contrato}: quem gerou a lista
- `aviso`: os limites do que a lista diz, em uma frase
- `regras`: {cortes: por papel, o mínimo para um modelo ser indicado; empate: como desempatar; folga_mb: a memória da placa que não é do modelo}
- `papeis`: a lista única de papéis, com o que cada um quer dizer
- `maquinas`: as máquinas em que houve medida
- `modelos`: [{id, nome, papeis, em_uso, licenca{nome, spdx, pode_vender, pode_embutir, texto}, fabricante, arquivos[{uso, repositorio, revisao, caminho, bytes, sha256, oficial}], capacidades, uso, medidas[{jeito, variante, maquina, motor, data, grau, velocidade_e_teto, inteiro, contexto, vram_mb, provas}], situacao, grau}]

A lista única de modelos, no mesmo formato para o Cofre e o Estúdio. Pode trazer também referencias: medidas publicadas por terceiros, cada uma com a fonte, que não são prova. O esquema acompanha a suíte de conformidade (lista-unica.schema.json).

### POST /api/ligar

Corpo:

- `servico`: chat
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

Recusa (409):

- `ok`
- `codigo`: OCUPADO
- `tente_em_s`: segundos até tentar de novo

Erros: `OCUPADO`.

Responde depois que o modelo saiu da memória, e não quando aceita o pedido: um modelo grande leva de 1 a 3 s. Se ele não sair em 20 s, vem 409 OCUPADO. Use prazo de 30 s ou mais.

### POST /api/medir

Corpo:

- `papel`: nome do papel
- `modelo`: no lugar de papel: o id de qualquer modelo que o servidor de modelos serve, inclusive em teste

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

Erros: `SERVICO_DESLIGADO`, `NAO_SERVIDO`, `OCUPADO`, `NAO_ENCONTRADO`.

Texto fixo de cerca de 600 tokens e 128 gerados. Leva de 3 a 30 s. Em papel de embeddings devolve dimensao, trechos_s (o segundo lote de 32 trechos, com o motor aquecido), trechos_s_frio (o primeiro) e wh_do_lote.

### GET /api/gpu

Resposta:

- `placa`: falso se não deu para ler a placa
- `total_mb`
- `usada_mb`
- `livre_mb`
- `reservado_mb`
- `disponivel_mb`: total - 512 - o maior entre usada e reservado; 0 se não deu para ler a placa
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
- `codigo`: SEM_VRAM ou OCUPADO
- `texto`
- `disponivel_mb`
- `reservas`
- `descarregados`
- `tente_em_s`: segundos até a reserva da frente vencer; 30 em OCUPADO; nulo quando não depende de reserva

Erros: `CAMPO_INVALIDO`, `SEM_VRAM`, `OCUPADO`.

Use prazo de 60 s ou mais: abrir espaço pode esperar modelos saírem da memória. Quem fecha a conexão antes da resposta perde a reserva.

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
| 400 | `JSON_INVALIDO` | O corpo não é JSON, ou não está em UTF-8. |
| 400 | `CAMPO_INVALIDO` | Falta um campo obrigatório, o valor tem o tipo errado ou o texto tem letra de controle no meio (quebra de linha, por exemplo). O campo erro diz qual. |
| 401 | `SEM_CHAVE` | Falta a chave, ou ela não vale. No servidor de modelos o corpo vem no formato OpenAI (error.message), sem codigo. |
| 403 | `ORIGEM` | Pedido vindo de outro site; Host que não é localhost nem um número de IP, com ou sem porta; Host ou Origin repetido; ou POST sem Content-Type: application/json. |
| 404 | `ROTA` | A rota não existe. |
| 404 | `NAO_ENCONTRADO` | Token de reserva vencido ou liberado; papel ou modelo desconhecido. |
| 409 | `SEM_VRAM` | Não cabe. Veja disponivel_mb, reservas e tente_em_s. |
| 409 | `OCUPADO` | Um modelo está em uso (carregando, respondendo, ou no meio de uma tarefa em passos), outra medida está em andamento, ou o modelo que precisava sair da memória ainda não saiu. Veja tente_em_s. |
| 409 | `SERVICO_DESLIGADO` | O serviço que a rota usa não está ligado. |
| 409 | `NAO_SERVIDO` | O modelo está baixado, mas o servidor de modelos não o serve: está fora dos papéis e sem a marca de teste. |
| 409 | `NAO_E_SEU` | Desligar um serviço que outro ligou, sem forcar. |
| 500 | `INTERNO` | Defeito da central. O pedido estava certo. |

## Prioridade da reserva

| Prioridade | Nome | O que faz | Para quê |
| --- | --- | --- | --- |
| 0 a 2 | só se couber | Usa só a memória livre. Nunca tira um modelo da memória. | transcrição, pré-visualização e tudo que também roda no processador |
| 3 a 7 | pode pedir espaço | Se faltar memória, tira da memória os modelos parados (o menor que resolve). Com um modelo em uso (carregando, respondendo, ou tendo atendido um pedido nos últimos 2 segundos), recebe 409 OCUPADO. | render e exportação (use 5) |
| 8 a 10 | urgente | Tira os modelos da memória mesmo que um esteja respondendo: a resposta em andamento é cortada. | só a pedido direto da pessoa |

O número não ordena reservas: uma reserva nunca derruba outra. Com descarregar: false, qualquer prioridade se comporta como 0 a 2. O agente não precisa de reserva: o servidor de modelos cuida da própria memória.

## Versão

Confira contrato a cada uso. Se for mais novo que o último que você testou, leia contrato_mudancas: quebra verdadeiro pede ajuste.

A história das mudanças está em `docs\CONTRATO.md`.

## O que ficou de fora

Existe no laboratório e não vai no contrato de bolso:

- O modo jogo: o campo modo_jogo, o erro MODO_JOGO e a regra de não usar a placa com ele ligado.
- Os serviços biblioteca, conselho e comfyui em /api/ligar, /api/desligar e /api/estado. O contrato de bolso só tem chat.
- O consumo estimado do computador (pc_w) e os campos do painel em /api/estado.
- A rota /api/fichas, no formato antigo. O contrato de bolso usa /api/lista.
- As portas fixas 8070 e 8080. No contrato de bolso os endereços vêm de enderecos.
- A consulta todos=1 de /api/modelos, que mostra os papéis de fora do contrato.
