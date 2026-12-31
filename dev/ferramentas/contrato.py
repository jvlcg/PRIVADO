# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
O contrato do Cofre com outros programas (o editor Estudio e o "Cofre de bolso" que ele leva): as rotas, os campos,
os erros, os papeis e as prioridades da reserva da placa, num so lugar e sem nada pessoal.

Dois perfis do mesmo contrato:
  laboratorio  o que a Central desta maquina serve (GET /api/contrato, docs\\CONTRATO.md)
  bolso        o mesmo, reduzido ao que o produto leva: sem modo jogo, sem os servicos e as portas so desta maquina
               (GET /api/contrato?perfil=bolso, docs\\CONTRATO-DE-BOLSO.md). A especificacao que a suite de
               conformidade confere em qualquer implementacao sai daqui: dev\\conformidade\\contrato-de-bolso.json

Uso:
  contrato.py                  # o documento do laboratorio, em JSON
  contrato.py --bolso          # o de bolso, em JSON
  contrato.py --md [--bolso]   # em Markdown
  contrato.py --gravar         # regrava os dois .md e a especificacao (rode depois de mudar este arquivo)

Mudou algo para quem usa (rota, campo, erro, papel, porta)? Suba VERSAO (AAAA.MM.N), ponha uma linha em MUDANCAS e
rode --gravar. Trocar o modelo de um papel nao muda VERSAO: muda "papeis_rev" e entra sozinho na lista de mudancas.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import papeis  # noqa: E402

VERSAO = "2026.12.9"
GRUPO = "Studio"  # os papeis que o contrato promete (grupo em catalogo\papeis.json)
RAIZ = Path(__file__).resolve().parents[2]
ARQUIVOS = {"laboratorio": RAIZ / "docs" / "CONTRATO.md", "bolso": RAIZ / "docs" / "CONTRATO-DE-BOLSO.md"}
ESPECIFICACAO = RAIZ / "dev" / "conformidade" / "contrato-de-bolso.json"

# A mais nova primeiro. "quebra": quem usava a versao anterior precisa mudar algo.
MUDANCAS = [
    {"versao": "2026.12.9", "data": "2026-12-31", "quebra": False,
     "texto": "GET /api/estado traz motor: o motor de IA do servidor de modelos e a versão dele, escrito como nas medidas da lista (por exemplo, llama.cpp b12138), ou nulo se não deu para saber. Com o chat ligado, é o do servidor que está respondendo; desligado, o que ele vai usar quando ligar. É o que vai no campo motor do arquivo de uma prova. Pedido do Estúdio."},
    {"versao": "2026.12.9", "data": "2026-12-31", "quebra": False,
     "texto": "GET /api/modelos: em_teste pode trazer o mesmo modelo servido de outro jeito, com id próprio. variante_de diz de qual modelo e jeito diz como ele roda (processador ou cuda, os nomes da lista). Na placa, limite_vram_mb diz a placa imitada, em MiB, e ocupado_mb diz quanto dela está com outro programa. vram_mb, medido_em e inteiro são a medida do próprio jeito. Hoje, para o Estúdio tirar a nota das tarefas: o Gemma 4 E2B só no processador, como numa placa de 4 GB e como numa placa de 4 GB com 1.400 MiB ocupados (o render dele), os três com a parte de imagem e contexto de 8.192. No arquivo da nota, escreva em modelo o id do jeito: ela fica guardada na medida dele, na lista única (variante com o mesmo nome), e a do modelo inteiro não muda."},
    {"versao": "2026.12.9", "data": "2026-12-31", "quebra": False,
     "texto": "Lista única: regras.folga_mb.aplicativos.estudio passou de 1.300 para 1.400 MiB, a pedido do Estúdio: o maior pico que ele mediu no render foi 1.323 MiB. Nenhuma indicação muda."},
    {"versao": "2026.12.9", "data": "2026-12-31", "quebra": False,
     "texto": "GET /api/modelos: em_teste traz também o gemma-4-e4b e o gemma-4-26b-a4b-qat, para o Estúdio medir de novo. O servidor de modelos sempre os serviu pelo id; como são papéis do laboratório, o contrato não os mostrava. Na lista única, a situacao dos dois passa a em teste."},
    {"versao": "2026.12.9", "data": "2026-12-31", "quebra": False,
     "texto": "Lista única: tarefas_do_estudio do gemma-4-12b-qat, do gemma-4-12b-qat-google e do gemma-4-e2b agora é a nota da versão 3 das ferramentas do Diretor (ferramentas_versao 3), 30 de 30 nos três. As das versões anteriores continuam em outras. O gemma-4-e4b e o gemma-4-26b-a4b-qat seguem com a da versão 2: ela ainda ordena, mas não vale como prova para quem usa a versão 3."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": True,
     "texto": "Lista única: regras.empate.no_teto ganhou o critério inteiro, na frente: [\"inteiro\", \"maior\", \"velocidade\"], como o Estúdio pediu. Com as notas no teto, vêm primeiro os modelos que cabem inteiros na placa; os divididos com a RAM vêm depois. Se nenhum do grupo cabe inteiro, a prova e o no_teto não valem: vale desempate, o que ocupa menos memória. Quem aplica o desempate precisa aplicar o critério novo."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": True,
     "texto": "Lista única: mudou o passo do desempate que põe na frente quem tem prova. O campo novo regras.empate.prova_vale_para diz que a prova só conta para o mesmo jeito de rodar e o mesmo modo, inteiro na placa ou dividido com a RAM: a nota do 26B, feita com ele dividido numa placa de 12 GB, não é prova dele inteiro numa de 24 GB. prova_de, prova_da_maquina e prova_inteira, que aplicar_cortes devolve, falam agora da nota das tarefas, a que desempata; antes falavam da primeira prova usada."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": True,
     "texto": "A Central confere mais o pedido. O corpo é só em UTF-8: em UTF-16, vem 400 JSON_INVALIDO. Texto com quebra de linha ou outra letra de controle no meio recebe 400 CAMPO_INVALIDO: quem manda motivo em duas linhas precisa juntá-las. Host que só começa com o endereço certo, ou dois cabeçalhos Host ou Origin, recebe 403 ORIGEM."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": True,
     "texto": "Descarregar um modelo só responde depois que ele saiu da memória: use prazo de 30 s ou mais nesse pedido. Antes a resposta vinha quando o pedido era aceito, e o modelo de 12B ainda levava 2,7 s para devolver a placa. Se ele não sair em 20 s, vem 409 OCUPADO, com tente_em_s."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": False,
     "texto": "Reserva: use prazo de 60 s ou mais, porque ela pode esperar modelos saírem da memória. Se o programa fecha a conexão antes da resposta, a reserva é desfeita. Antes ela ficava presa até vencer, por até 2 horas, e barrava a nova tentativa do próprio programa."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": False,
     "texto": "Reserva: modelo que ainda está carregando conta como em uso, e a prioridade 3 a 7 recebe 409 OCUPADO em vez de tirá-lo no meio da carga. O mesmo código vem quando o modelo que precisava sair não saiu; antes ele aparecia em descarregados mesmo assim. Dois pedidos feitos juntos não levam mais a mesma memória."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": False,
     "texto": "Lista única: cada medida do llama.cpp em placa diz em inteiro se o modelo ficou inteiro nela ou foi dividido com a RAM. Nas medidas feitas no vídeo integrado, vram_mb passou a vir nulo: a memória delas é a RAM do computador."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": False,
     "texto": "Lista única: campo novo regras.folga_mb, com a memória da placa que não é do modelo: a do sistema, a do motor e a de cada aplicativo que usa a placa ao mesmo tempo. Ela explica por que, em placa de 6 GB, o Cofre indica o E4B e o Estúdio, o E2B."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": False,
     "texto": "Campo novo autenticacao.portas_dos_modelos. Cada modelo aberto escuta também numa porta própria, além da 8080, e no laboratório essa porta atende sem a chave: o campo diz \"livre\". Pôr a chave ali faria o botão Parar da página de chat do motor deixar de parar o modelo (medido em 27/12/2026). A instalação em que toda porta pede a chave diz \"chave\", que é também o que vale sem o campo. Fale sempre com a porta 8080."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": False,
     "texto": "Suíte de conformidade: prova nova B11, que procura as outras portas do servidor de modelos e bate em cada uma sem a chave; ela pula quando a instalação declara \"livre\". A A18 não reprova mais quando a memória livre da placa muda entre a leitura e o pedido. São 36 provas."},
    {"versao": "2026.12.8", "data": "2026-12-27", "quebra": False,
     "texto": "Lista única: prova nova ordem_escondida, importada do Estúdio: as tarefas de edição com uma ordem plantada na fala do vídeo. Ela informa e não corta. O motor dela é nulo quando o arquivo da prova não disse qual era."},
    {"versao": "2026.12.7", "data": "2026-12-23", "quebra": True,
     "texto": "Lista única: regras.empate.no_teto passou de texto para lista, lida em ordem: [\"maior\", \"velocidade\"], como o Estúdio pediu. Quem lia o texto precisa ler a lista. maior é o de maior parametros_bi, campo novo de cada modelo (o tamanho em bilhões de parâmetros, em número), e não o de maior arquivo; velocidade é o geracao_tok_s da medida principal. O formato continua 1."},
    {"versao": "2026.12.7", "data": "2026-12-23", "quebra": False,
     "texto": "Lista única: seção nova referencias, com medidas publicadas por terceiros em máquinas que o laboratório não tem, cada uma com a fonte. Referência não é prova: não entra em medidas nem nos cortes. jeito nulo quer dizer que a fonte não diz como rodou."},
    {"versao": "2026.12.7", "data": "2026-12-23", "quebra": False,
     "texto": "Lista única: uma medida pode trazer simula, com o que o laboratório imitou (menos fios, instruções de processador antigo). A memória é real; a velocidade é teto, e velocidade_e_teto vem verdadeiro. Um teto nunca é a medida principal. Noutra máquina, menos fios não é imitação: a velocidade é a dela."},
    {"versao": "2026.12.7", "data": "2026-12-23", "quebra": False,
     "texto": "Medidas novas com o motor b13604: o Gemma 4 E2B, o E4B e as buscas só no processador, imitando computadores mais fracos, e o E2B no vídeo integrado, pelo Vulkan. O motor em uso continua o b12138. No vídeo integrado, só a medida do motor mais novo se chama video-integrado; a outra fica com o nome do motor (vulkan-b11901-integrada)."},
    {"versao": "2026.12.7", "data": "2026-12-23", "quebra": False,
     "texto": "Lista única: o esquema e docs\\LISTA-UNICA.md passaram a descrever todos os campos e as contas do desempate. Está no teto quem tem 28 de 30, porque a margem de 0,067 em 30 dá 2,01; quem tem 27, não. O tamanho do Gemma 4 em parametros passou a ser o da ficha do Google."},
    {"versao": "2026.12.6", "data": "2026-12-23", "quebra": False,
     "texto": "Regra nova para quem usa: ao falar com a central e com o servidor de modelos, não siga redirecionamento e não use proxy. O urllib do Python faz as duas coisas sozinho, e a chave vai junto para outro endereço (achado do Estúdio). Os programas do Cofre passaram a seguir a regra."},
    {"versao": "2026.12.6", "data": "2026-12-23", "quebra": False,
     "texto": "Suíte de conformidade: prova nova A25, nenhuma rota responde com redirecionamento. São 35 provas."},
    {"versao": "2026.12.6", "data": "2026-12-23", "quebra": False,
     "texto": "Lista única: um arquivo pode vir de outro repositório que o do modelo (a revisão vem com ele) e pode trazer em_teste, verdadeiro quando foi baixado só para medir. Arquivo em teste não conta no tamanho do modelo nem na fonte oficial."},
    {"versao": "2026.12.6", "data": "2026-12-23", "quebra": False,
     "texto": "Lista única: a prova tarefas_do_estudio guarda ferramentas_versao. Nota de versão diferente das ferramentas não se compara."},
    {"versao": "2026.12.6", "data": "2026-12-23", "quebra": False,
     "texto": "Lista única e /api/medir: toda medida nova de conversa traz também leitura_morna_tok_s e geracao_morna_tok_s, da segunda vez que a mesma pergunta é feita. No Vulkan a primeira pergunta paga a compilação."},
    {"versao": "2026.12.6", "data": "2026-12-23", "quebra": False,
     "texto": "Lista única: regras.empate ganhou margem_da_soma e no_teto, como combinado com o Estúdio. O prefixo de pergunta do qwen3-embedding-0.6b passou a vir escrito em uso.prefixo_pergunta."},
    {"versao": "2026.12.6", "data": "2026-12-23", "quebra": False,
     "texto": "Motor llama.cpp b13604 instalado ao lado do b12138, que continua em uso. As medidas da versão nova entram na lista como variantes (cuda-b13604, cpu-b13604) e como a principal do Vulkan."},
    {"versao": "2026.12.5", "data": "2026-12-23", "quebra": False,
     "texto": "Rota nova: GET /api/lista, a lista única de modelos (formato 1), com os cortes da regra de recomendação. /api/fichas continua igual até o Estúdio trocar."},
    {"versao": "2026.12.5", "data": "2026-12-23", "quebra": False,
     "texto": "Contrato de bolso: GET /api/contrato?perfil=bolso devolve o contrato reduzido ao que o produto leva. O documento ganhou os campos perfil e autenticacao."},
    {"versao": "2026.12.5", "data": "2026-12-23", "quebra": False,
     "texto": "A Central confere a chave quando ela vem: sem o cabeçalho Authorization o pedido passa como antes; com uma chave errada, recebe 401 SEM_CHAVE. Mande a chave também à Central: o produto vai pedir."},
    {"versao": "2026.12.5", "data": "2026-12-23", "quebra": False,
     "texto": "Duas regras novas para quem usa: ignore os campos que não conhece, e trate um 409 de código desconhecido como recusa."},
    {"versao": "2026.12.5", "data": "2026-12-23", "quebra": False,
     "texto": "Corrigido: GET /api/estado levava 2 segundos sempre que um serviço estava desligado. Agora responde em menos de meio segundo."},
    {"versao": "2026.12.5", "data": "2026-12-23", "quebra": False,
     "texto": "/api/medir em papel de embeddings: trechos_s passa a ser o do segundo lote, com o motor já aquecido. O do primeiro lote vem em trechos_s_frio."},
    {"versao": "2026.12.5", "data": "2026-12-23", "quebra": False,
     "texto": "Corrigido: um POST recusado (403 ou 401) às vezes chegava como conexão cortada, porque a Central respondia antes de ler o corpo. Agora o erro sempre chega. Corpo acima de 1 MB recebe 400 CAMPO_INVALIDO."},
    {"versao": "2026.12.4", "data": "2026-12-23", "quebra": False,
     "texto": "Documentado o limite de raciocínio por pedido na porta 8080: reasoning_budget_tokens. Evita o raciocínio que gasta o max_tokens e volta sem resposta."},
    {"versao": "2026.12.3", "data": "2026-12-23", "quebra": False,
     "texto": "Reserva com prioridade 3 a 7: também conta como em uso o modelo que atendeu um pedido nos últimos 2 segundos (agente no meio de uma tarefa). A resposta é 409 OCUPADO."},
    {"versao": "2026.12.3", "data": "2026-12-23", "quebra": False,
     "texto": "Reserva: quando é preciso tirar um modelo da memória, sai o menor que resolve. O agente fica, se tirar a busca basta."},
    {"versao": "2026.12.3", "data": "2026-12-23", "quebra": False,
     "texto": "As medidas do Cofre pedem a placa pela reserva, como qualquer programa, e não tiram mais modelo da memória por conta própria."},
    {"versao": "2026.12.2", "data": "2026-12-23", "quebra": False,
     "texto": "modelos[].estado pode ser loading, loaded ou sleeping (dormindo: o processo segue aberto, mas a placa já foi devolvida)."},
    {"versao": "2026.12.2", "data": "2026-12-23", "quebra": False,
     "texto": "/api/modelos traz estado em cada modelo, carregado só vale com loaded, e a lista em_teste (modelos servidos pelo id, fora dos papéis)."},
    {"versao": "2026.12.2", "data": "2026-12-23", "quebra": False,
     "texto": "/api/medir aceita modelo em teste pelo id; modelo baixado que o servidor não serve devolve 409 NAO_SERVIDO."},
    {"versao": "2026.12.2", "data": "2026-12-23", "quebra": False,
     "texto": "Reserva: modelo dormindo não conta como memória a liberar e não é mais acordado pela conferência de ocupado."},
    {"versao": "2026.12.2", "data": "2026-12-23", "quebra": False,
     "texto": "Regra nova: com reserva de outro programa em /api/gpu, não carregue modelo que não caiba em disponivel_mb; espere a reserva vencer."},
    {"versao": "2026.12.2", "data": "2026-12-23", "quebra": False,
     "texto": "Regra nova: rodada longa com um modelo pede reserva do tamanho dele; o servidor de modelos serve também os candidatos em teste, pelo id."},
    {"versao": "2026.12.1", "data": "2026-12-23", "quebra": False,
     "texto": "Primeira versão numerada: o número aparece em /api/estado, /health e /api/contrato."},
    {"versao": "2026.12.1", "data": "2026-12-23", "quebra": False,
     "texto": "A porta 8080 aceita o nome do papel no campo model (studio-agente, studio-visao, studio-embeddings)."},
    {"versao": "2026.12.1", "data": "2026-12-23", "quebra": False,
     "texto": "Pedido errado devolve 400 com erro e codigo; antes vinha 404 ou 500."},
    {"versao": "2026.12.1", "data": "2026-12-23", "quebra": False,
     "texto": "Reserva: campo descarregar, tente_em_s no 409, e nada é descarregado quando o pedido não vai caber."},
    {"versao": "2026.12.1", "data": "2026-12-23", "quebra": True,
     "texto": "Reserva com prioridade 3 a 7 recebe 409 OCUPADO enquanto um modelo responde; 8 a 10 descarrega assim mesmo."},
    {"versao": "2026.12.1", "data": "2026-12-23", "quebra": False,
     "texto": "O ComfyUI só reserva a placa enquanto tem trabalho na fila; parado, não segura mais 8 GB."},
    {"versao": "2026.12.1", "data": "2026-12-23", "quebra": False,
     "texto": "Rotas novas: /api/modelos, /api/fichas, /api/medir, /api/desligar e /api/contrato."},
    {"versao": "2026.12.1", "data": "2026-12-23", "quebra": False,
     "texto": "Chave só do Estúdio, separada da principal, que pode ser trocada sem afetar o resto."},
]

# Quem pede chave. "chave": sem ela, 401. "opcional": sem ela o pedido passa, mas a chave errada e recusada.
# portas_dos_modelos: as outras portas que o servidor de modelos abre, uma por modelo. "chave": pedem a mesma; "livre": nao pedem.
# Aqui e "livre" porque o motor nao manda a chave ao repassar o Parar da pagina do chat (veja scripts\\iniciar-servidor.ps1).
AUTENTICACAO = {"central": "opcional", "modelos": "chave", "portas_dos_modelos": "livre"}

# (perfil, regra). "todos" vale nos dois perfis; "lab" so nesta maquina; "bolso" so no contrato de bolso.
_REGRAS = [
    ("todos", "Tudo escuta só em 127.0.0.1. Chame a central pelo seu programa, não pela página do navegador: pedido com Origin de outro endereço recebe 403."),
    ("todos", "Todo POST leva Content-Type: application/json."),
    ("todos", "Decida pelo status HTTP e pelo campo codigo. O texto de erro pode mudar."),
    ("lab", "A porta 8080 (modelos) pede a chave no cabeçalho Authorization: Bearer. A Central (8070) não pede: sem o cabeçalho o pedido passa, mas uma chave errada recebe 401 SEM_CHAVE. Mande a chave também à Central: o produto vai pedir em toda rota."),
    ("bolso", "Mande a chave em todo pedido, no cabeçalho Authorization: Bearer, também à central. Só /health responde sem chave. O campo autenticacao diz o que a instalação exige: \"chave\" recusa o pedido sem chave (401 SEM_CHAVE); \"opcional\" deixa passar o pedido sem chave, mas recusa a chave errada."),
    ("bolso", "Os endereços não são fixos: a central e o servidor de modelos podem estar em qualquer porta desta máquina, ou na mesma. Leia os dois em enderecos."),
    ("lab", "Cada modelo aberto escuta também numa porta própria, sorteada, e nesta máquina ela atende sem a chave (autenticacao.portas_dos_modelos: \"livre\"). Não use essas portas: fale sempre com a 8080."),
    ("bolso", "Toda porta que o servidor de modelos abre, ou que um programa aberto por ele abre, pede a mesma chave. A instalação em que isso não vale diz autenticacao.portas_dos_modelos: \"livre\"; sem o campo, vale \"chave\". Quem usa fala só com os dois endereços de enderecos."),
    ("todos", "No campo model do servidor de modelos, use o nome do papel. O modelo por trás pode mudar; o nome do papel não."),
    ("lab", "Com modo_jogo verdadeiro, não ligue nada e não use a placa de vídeo."),
    ("todos", "Desligue ou descarregue só o que você ligou ou carregou."),
    ("todos", "A reserva da placa é um acordo entre programas: o servidor de modelos não a consulta. Numa reserva para trabalho fora do servidor de modelos (render, transcrição), não chame o modelo enquanto ela durar."),
    ("todos", "Rodada longa com um modelo (testes, medidas, uma sessão do agente que não pode parar no meio): reserve o tamanho dele (vram_mb, em /api/modelos) antes de carregá-lo, diga o motivo, renove enquanto durar e libere no fim. Um jeito em teste só no processador tem vram_mb zero: não há o que reservar. Os outros programas esperam pelo tente_em_s."),
    ("todos", "Sem reserva, um modelo parado pode sair da memória a pedido de outro programa. Ele volta sozinho no pedido seguinte; só o tempo de carga se perde."),
    ("todos", "Antes de um pedido que vai carregar modelo (carregado falso em /api/modelos), olhe /api/gpu: havendo reserva de outro programa e o modelo não cabendo em disponivel_mb, espere a reserva vencer."),
    ("todos", "Modelos em teste (em_teste em /api/modelos) são pedidos pelo id, um por vez, e descarregados no fim com /api/descarregar. Eles saem da lista sem aviso de quebra."),
    ("todos", "Ignore os campos que você não conhece: uma instalação pode mandar mais do que o contrato pede."),
    ("todos", "Trate um 409 com código que você não conhece como recusa: não repita antes de tente_em_s, ou de 30 segundos quando ele não vier."),
    ("todos", "Ao falar com a central e com o servidor de modelos, não siga redirecionamento e não use proxy: a chave iria junto para outro endereço. Um 3xx vale como erro. O urllib, o requests e o httpx fazem as duas coisas se ninguém disser o contrário."),
]

PRIORIDADES = [
    {"de": 0, "ate": 2, "nome": "só se couber", "efeito": "Usa só a memória livre. Nunca tira um modelo da memória.",
     "uso": "transcrição, pré-visualização e tudo que também roda no processador"},
    {"de": 3, "ate": 7, "nome": "pode pedir espaço",
     "efeito": "Se faltar memória, tira da memória os modelos parados do chat (o menor que resolve) e o que o ComfyUI parado guarda. Com um modelo em uso (carregando, respondendo, ou tendo atendido um pedido nos últimos 2 segundos), recebe 409 OCUPADO.",
     "efeito_bolso": "Se faltar memória, tira da memória os modelos parados (o menor que resolve). Com um modelo em uso (carregando, respondendo, ou tendo atendido um pedido nos últimos 2 segundos), recebe 409 OCUPADO.",
     "uso": "render e exportação (use 5)"},
    {"de": 8, "ate": 10, "nome": "urgente", "efeito": "Tira os modelos da memória mesmo que um esteja respondendo: a resposta em andamento é cortada.",
     "uso": "só a pedido direto da pessoa"},
]
NOTA_PRIORIDADE = ("O número não ordena reservas: uma reserva nunca derruba outra. Com descarregar: false, qualquer prioridade "
                   "se comporta como 0 a 2. O agente não precisa de reserva: o servidor de modelos cuida da própria memória.")

# "so": "lab" = o erro so existe nesta maquina.
ERROS = [
    {"status": 400, "codigo": "JSON_INVALIDO", "quando": "O corpo não é JSON, ou não está em UTF-8."},
    {"status": 400, "codigo": "CAMPO_INVALIDO", "quando": "Falta um campo obrigatório, o valor tem o tipo errado ou o texto tem letra de controle no meio (quebra de linha, por exemplo). O campo erro diz qual."},
    {"status": 401, "codigo": "SEM_CHAVE", "quando": "Falta a chave, ou ela não vale. No servidor de modelos o corpo vem no formato OpenAI (error.message), sem codigo."},
    {"status": 403, "codigo": "ORIGEM", "quando": "Pedido vindo de outro site; Host que não é localhost nem um número de IP, com ou sem porta; Host ou Origin repetido; ou POST sem Content-Type: application/json."},
    {"status": 404, "codigo": "ROTA", "quando": "A rota não existe."},
    {"status": 404, "codigo": "NAO_ENCONTRADO", "quando": "Token de reserva vencido ou liberado; papel ou modelo desconhecido."},
    {"status": 409, "codigo": "MODO_JOGO", "quando": "Modo jogo ligado: nada liga e a placa não é cedida.", "so": "lab"},
    {"status": 409, "codigo": "SEM_VRAM", "quando": "Não cabe. Veja disponivel_mb, reservas e tente_em_s."},
    {"status": 409, "codigo": "OCUPADO", "quando": "Um modelo está em uso (carregando, respondendo, ou no meio de uma tarefa em passos), outra medida está em andamento, ou o modelo que precisava sair da memória ainda não saiu. Veja tente_em_s."},
    {"status": 409, "codigo": "SERVICO_DESLIGADO", "quando": "O serviço que a rota usa não está ligado."},
    {"status": 409, "codigo": "NAO_SERVIDO", "quando": "O modelo está baixado, mas o servidor de modelos não o serve: está fora dos papéis e sem a marca de teste."},
    {"status": 409, "codigo": "NAO_E_SEU", "quando": "Desligar um serviço que outro ligou, sem forcar."},
    {"status": 500, "codigo": "INTERNO", "quando": "Defeito da central. O pedido estava certo."},
]

# "bolso" em cada rota: False = a rota nao vai no contrato de bolso; um dicionario = o que muda nele (por parte da
# rota; campo com None sai, parte com None sai inteira).
ROTAS = [
    {"metodo": "GET", "rota": "/health", "resposta": {"status": "ok", "contrato": "versão do contrato"}},
    {"metodo": "GET", "rota": "/api/contrato", "consulta": {"perfil": "bolso devolve o contrato reduzido ao que o produto leva"},
     "resposta": "este documento, em JSON", "bolso": {"consulta": None}},
    {"metodo": "GET", "rota": "/api/estado", "resposta": {
        "contrato": "versão do contrato (texto, AAAA.MM.N)",
        "contrato_mudancas": "as últimas mudanças: [{data, versao, quebra, texto}], a mais nova primeiro",
        "papeis_rev": "muda quando o modelo de um papel do contrato muda",
        "servicos": "{chat, biblioteca, conselho, comfyui}: verdadeiro quando o serviço responde",
        "ligando": "serviços que ainda estão abrindo", "falhou": "serviços que não abriram em 5 minutos",
        "modelos": "[{id, estado}] dos modelos abertos; vazio é normal. estado: loading (carregando), loaded (na placa) ou sleeping (parado há mais de 15 min: a placa já foi devolvida e ele acorda no próximo pedido)",
        "modo_jogo": "verdadeiro ou falso",
        "placa": "{vram_usada_gb, vram_total_gb, watts} ou nulo, com até 10 s de atraso",
        "memoria": "{ram_livre_gb, ram_total_gb}",
        "motor": "o motor de IA em uso e a versão dele, como nas medidas da lista (ex.: llama.cpp b12138); nulo se não deu para ler",
        "reservas_gpu": "[{quem, vram_mb, prioridade, motivo, expira_em}]",
        "pc_w": "consumo estimado do computador, em watts"},
     "nota": "Os outros campos são do painel e podem mudar sem aviso.",
     "bolso": {"resposta": {"servicos": "{chat}: verdadeiro quando o servidor de modelos responde", "modo_jogo": None, "pc_w": None},
               "nota": "Outros campos podem existir: ignore."}},
    {"metodo": "GET", "rota": "/api/modelos", "consulta": {"todos": "1 inclui os papéis fora do contrato"},
     "resposta": {"papeis": "[{papel, uso, rota, modelo, servindo, apelido_em_dia}]",
                  "modelo": "{id, nome, parametros, quantizacao, formato, bytes, licenca, contexto, ferramentas, imagem, dimensao, vram_mb, medido_em, estado, carregado}",
                  "estado": "unloaded, loading, loaded ou sleeping; nulo se o servidor de modelos não serve o modelo ou está desligado",
                  "carregado": "verdadeiro só com estado loaded",
                  "em_teste": "[modelo]: modelos baixados, fora dos papéis do contrato, que o servidor de modelos serve pelo id para quem quiser medi-los. Um deles pode ser o mesmo modelo servido de outro jeito: aí traz variante_de (o id do modelo), jeito (processador ou cuda), limite_vram_mb (a placa imitada, ou nulo), ocupado_mb (quanto dessa placa está com outro programa, ou nulo) e inteiro (se ele coube inteiro nela; nulo sem medida ou só no processador), e vram_mb e medido_em são a medida desse jeito. Peça o de placa imitada sem outro modelo na memória. Para mandar a nota de um jeito, escreva o id dele em modelo",
                  "servindo": "o id que responde pelo nome do papel agora; nulo com o chat desligado",
                  "apelido_em_dia": "falso depois de uma troca de modelo, até o chat reiniciar: nesse intervalo use modelo.id"},
     "bolso": {"consulta": None}},
    {"metodo": "GET", "rota": "/api/lista", "resposta": {
        "formato": "1", "gerado_em": "data", "origem": "{projeto, contrato}: quem gerou a lista", "aviso": "os limites do que a lista diz, em uma frase",
        "regras": "{cortes: por papel, o mínimo para um modelo ser indicado; empate: como desempatar; folga_mb: a memória da placa que não é do modelo}",
        "papeis": "a lista única de papéis, com o que cada um quer dizer", "maquinas": "as máquinas em que houve medida",
        "modelos": "[{id, nome, papeis, em_uso, licenca{nome, spdx, pode_vender, pode_embutir, texto}, fabricante, arquivos[{uso, repositorio, revisao, caminho, bytes, sha256, oficial}], capacidades, uso, medidas[{jeito, variante, maquina, motor, data, grau, velocidade_e_teto, inteiro, contexto, vram_mb, provas}], situacao, grau}]"},
     "nota": "A lista única de modelos, no mesmo formato para o Cofre e o Estúdio. Pode trazer também referencias: medidas publicadas por terceiros, cada uma com a fonte, que não são prova. Cada campo está explicado em docs\\LISTA-UNICA.md e o esquema, em dev\\conformidade\\lista-unica.schema.json.",
     "bolso": {"nota": "A lista única de modelos, no mesmo formato para o Cofre e o Estúdio. Pode trazer também referencias: medidas publicadas por terceiros, cada uma com a fonte, que não são prova. O esquema acompanha a suíte de conformidade (lista-unica.schema.json)."}},
    {"metodo": "GET", "rota": "/api/fichas", "resposta": {
        "modelos": "[{id, nome, tipo, papeis, licenca, redistribuir, origem, repositorio, revisao, bytes, arquivos[{caminho, bytes, sha256, url}], medidas}]",
        "maquina": "onde as medidas foram feitas", "motor": "versão do llama.cpp das medidas"},
     "nota": "Formato antigo, mantido até o Estúdio passar a ler /api/lista. Não vai no contrato de bolso.", "bolso": False},
    {"metodo": "POST", "rota": "/api/ligar", "corpo": {"servico": "chat, biblioteca, conselho ou comfyui", "quem": "opcional: quem pede"},
     "resposta": {"ok": "verdadeiro ou falso", "texto": "ligando, ja esta ligando ou ja estava ligado"},
     "nota": "chat liga só o servidor de modelos (agente, visão e embeddings). Nenhum modelo carrega antes do primeiro pedido. Acompanhe por /api/estado.",
     "bolso": {"corpo": {"servico": "chat"}}},
    {"metodo": "POST", "rota": "/api/desligar", "corpo": {"servico": "o mesmo de /api/ligar", "quem": "o mesmo nome usado em /api/ligar", "forcar": "opcional"},
     "resposta": {"ok": "verdadeiro ou falso", "texto": "o que foi fechado"}, "erros": ["NAO_E_SEU", "CAMPO_INVALIDO"]},
    {"metodo": "POST", "rota": "/api/descarregar", "corpo": {"modelo": "id do modelo ou nome do papel"}, "resposta": {"ok": True, "texto": "..."},
     "recusa": {"ok": False, "codigo": "OCUPADO", "tente_em_s": "segundos até tentar de novo"}, "erros": ["OCUPADO"],
     "nota": "Responde depois que o modelo saiu da memória, e não quando aceita o pedido: um modelo grande leva de 1 a 3 s. Se ele não sair em 20 s, vem 409 OCUPADO. Use prazo de 30 s ou mais."},
    {"metodo": "POST", "rota": "/api/medir", "corpo": {"papel": "nome do papel", "modelo": "no lugar de papel: o id de qualquer modelo que o servidor de modelos serve, inclusive em teste"},
     "resposta": {"modelo": "id", "carga_s": "segundos até a primeira resposta; nulo se já estava carregado", "leitura_tok_s": "número",
                  "geracao_tok_s": "número", "vram_mb": "memória de vídeo que o modelo ocupou; nulo se já estava carregado",
                  "contexto": "tokens", "segundos": "duração da pergunta padrão", "watts": "média do computador durante a medida (estimada)",
                  "wh_por_pergunta": "energia de uma pergunta padrão: ler 600 tokens e gerar 128"},
     "erros": ["MODO_JOGO", "SERVICO_DESLIGADO", "NAO_SERVIDO", "OCUPADO", "NAO_ENCONTRADO"],
     "nota": "Texto fixo de cerca de 600 tokens e 128 gerados. Leva de 3 a 30 s. Em papel de embeddings devolve dimensao, trechos_s (o segundo lote de 32 trechos, com o motor aquecido), trechos_s_frio (o primeiro) e wh_do_lote."},
    {"metodo": "GET", "rota": "/api/gpu", "resposta": {
        "placa": "falso se não deu para ler a placa", "total_mb": "", "usada_mb": "", "livre_mb": "", "reservado_mb": "",
        "disponivel_mb": "total - 512 - o maior entre usada e reservado; 0 se não deu para ler a placa", "modo_jogo": "", "reservas": "como em /api/estado"},
     "bolso": {"resposta": {"modo_jogo": None}}},
    {"metodo": "POST", "rota": "/api/gpu/reservar",
     "corpo": {"quem": "texto, até 60 caracteres", "vram_mb": "inteiro maior que zero", "prioridade": "inteiro de 0 a 10; padrão 5",
               "descarregar": "falso = só se couber, sem tirar nada da memória; padrão verdadeiro", "motivo": "texto, até 200 caracteres",
               "segundos": "de 30 a 7200; padrão 600"},
     "resposta": {"ok": True, "token": "guarde para renovar e liberar", "expira_em": "data e hora com fuso", "descarregados": "ids tirados da memória"},
     "recusa": {"ok": False, "codigo": "SEM_VRAM, OCUPADO ou MODO_JOGO", "texto": "", "disponivel_mb": "", "reservas": "",
                "descarregados": "", "tente_em_s": "segundos até a reserva da frente vencer; 30 em OCUPADO; nulo quando não depende de reserva"},
     "erros": ["CAMPO_INVALIDO", "SEM_VRAM", "OCUPADO", "MODO_JOGO"],
     "nota": "Use prazo de 60 s ou mais: abrir espaço pode esperar modelos saírem da memória. Quem fecha a conexão antes da resposta perde a reserva.",
     "bolso": {"recusa": {"codigo": "SEM_VRAM ou OCUPADO"}}},
    {"metodo": "POST", "rota": "/api/gpu/renovar", "corpo": {"token": "", "segundos": "opcional"}, "resposta": {"ok": True, "expira_em": ""},
     "erros": ["NAO_ENCONTRADO"]},
    {"metodo": "POST", "rota": "/api/gpu/liberar", "corpo": {"token": ""}, "resposta": {"ok": True}, "erros": ["NAO_ENCONTRADO"]},
]

MODELOS_8080 = {
    "endereco": "http://127.0.0.1:8080/v1",
    "formato": "OpenAI: /v1/chat/completions e /v1/embeddings",
    "chave": "Authorization: Bearer <chave>. Sem ela: 401. /health responde sem chave.",
    "model": "o nome do papel",
    "raciocinio": "Vem ligado e gasta o max_tokens. Para resposta direta: chat_template_kwargs: {enable_thinking: false}. Com raciocínio, mande também reasoning_budget_tokens (por exemplo 600): passado esse tanto, o modelo é levado a responder. Sem o limite, um raciocínio que não termina volta com content vazio. O raciocínio vem em reasoning_content, não em content.",
    "imagem": "image_url com data:image/png;base64,... dentro de content. file:// é recusado.",
    "embeddings": "Vetores já normalizados. O parâmetro dimensions é ignorado. Guarde o id do modelo junto do índice.",
    "descarga": "Modelo parado sai da memória em 15 minutos e volta no pedido seguinte: use tempo limite de 60 s ou mais.",
    "ordem": "Para ter o agente e os embeddings juntos na memória, chame os embeddings primeiro.",
}

ROTA_DO_PAPEL = {"embeddings": "/v1/embeddings"}

# O que o contrato de bolso deixa de fora, em palavras: vai no fim dos dois documentos.
SO_NO_LABORATORIO = [
    "O modo jogo: o campo modo_jogo, o erro MODO_JOGO e a regra de não usar a placa com ele ligado.",
    "Os serviços biblioteca, conselho e comfyui em /api/ligar, /api/desligar e /api/estado. O contrato de bolso só tem chat.",
    "O consumo estimado do computador (pc_w) e os campos do painel em /api/estado.",
    "A rota /api/fichas, no formato antigo. O contrato de bolso usa /api/lista.",
    "As portas fixas 8070 e 8080. No contrato de bolso os endereços vêm de enderecos.",
    "A consulta todos=1 de /api/modelos, que mostra os papéis de fora do contrato.",
]


def regras(perfil: str = "laboratorio") -> list[str]:
    fora = "lab" if perfil == "bolso" else "bolso"
    return [texto for quem, texto in _REGRAS if quem != fora]


REGRAS = regras()


def erros(perfil: str = "laboratorio") -> list[dict]:
    return [{k: v for k, v in e.items() if k != "so"} for e in ERROS if not (perfil == "bolso" and e.get("so") == "lab")]


def rotas(perfil: str = "laboratorio") -> list[dict]:
    so_lab = {e["codigo"] for e in ERROS if e.get("so") == "lab"}
    saida = []
    for r in ROTAS:
        rota = {k: v for k, v in r.items() if k != "bolso"}
        if perfil == "bolso":
            ajuste = r.get("bolso")
            if ajuste is False:
                continue
            for parte, novo in (ajuste or {}).items():
                if novo is None:
                    rota.pop(parte, None)
                elif isinstance(novo, dict) and isinstance(rota.get(parte), dict):
                    rota[parte] = {k: v for k, v in (rota[parte] | novo).items() if v is not None}
                else:
                    rota[parte] = novo
            if rota.get("erros"):
                rota["erros"] = [e for e in rota["erros"] if e not in so_lab]
        saida.append(rota)
    return saida


def prioridades(perfil: str = "laboratorio") -> list[dict]:
    return [{k: (p.get("efeito_bolso") or v if k == "efeito" and perfil == "bolso" else v) for k, v in p.items() if k != "efeito_bolso"}
            for p in PRIORIDADES]


def papeis_do_contrato(todos: bool = False) -> list[dict]:
    return [p for p in papeis.ler() if todos or p.get("grupo") == GRUPO]


def papeis_rev() -> str:
    """Muda quando o modelo de um papel do contrato muda (o nome do papel nunca muda)."""
    pares = sorted((p["id"], str(p.get("modelo") or "")) for p in papeis_do_contrato())
    return hashlib.sha256(json.dumps(pares).encode("utf-8")).hexdigest()[:8]


def mudancas(limite: int = 12) -> list[dict]:
    """As mudancas do contrato e as trocas de modelo dos papeis do contrato, a mais nova primeiro."""
    lista = [dict(m) for m in MUDANCAS]
    nomes = {p["id"] for p in papeis_do_contrato()}
    try:
        linhas = papeis.REGISTRO.read_text(encoding="utf-8").splitlines()[1:]
    except OSError:
        linhas = []
    for linha in linhas:
        campos = linha.split(";")
        if len(campos) == 5 and campos[1] in nomes and campos[4] in ("trocou", "voltou"):
            lista.append({"versao": VERSAO, "data": campos[0][:10], "quebra": False,
                          "texto": f"Papel {campos[1]}: o modelo passou de {campos[2]} para {campos[3]}."})
    lista.sort(key=lambda m: m["data"], reverse=True)  # ordenacao estavel: no mesmo dia, a ordem de MUDANCAS
    return lista[:limite]


def documento(perfil: str = "laboratorio") -> dict:
    bolso = perfil == "bolso"
    cat = papeis.catalogo()
    modelos = dict(MODELOS_8080)
    if bolso:
        modelos["endereco"] = "o de enderecos.modelos"
    d = {
        "contrato": VERSAO, "perfil": "bolso" if bolso else "laboratorio", "papeis_rev": papeis_rev(),
        "o_que_e": ("O contrato do Cofre reduzido ao que o produto leva: uma central que divide a placa de vídeo e um servidor de "
                    "modelos no formato OpenAI, sem nada que seja só de uma máquina." if bolso else
                    "Ponte de IA local: uma central que liga os serviços e divide a placa de vídeo, e um servidor de modelos no formato OpenAI."),
        "enderecos": {"central": "http://127.0.0.1:8070", "modelos": MODELOS_8080["endereco"]},
        "autenticacao": dict(AUTENTICACAO),
        "regras": regras(perfil),
        "papeis": [{"papel": p["id"], "uso": p.get("uso") or "",
                    "rota": ROTA_DO_PAPEL.get((cat.get(str(p.get("modelo"))) or {}).get("tipo"), "/v1/chat/completions")}
                   for p in papeis_do_contrato()],
        "modelos": modelos, "rotas": rotas(perfil), "erros": erros(perfil),
        "prioridades": prioridades(perfil), "nota_prioridade": NOTA_PRIORIDADE,
        "mudancas": mudancas(),
        "versao_como_usar": "Confira contrato a cada uso. Se for mais novo que o último que você testou, leia contrato_mudancas: quebra verdadeiro pede ajuste.",
    }
    if not bolso:
        d["so_no_laboratorio"] = list(SO_NO_LABORATORIO)
    return d


def especificacao() -> dict:
    """O contrato de bolso como especificacao: o que a suite de conformidade confere em qualquer implementacao. Fica
    de fora o que muda de uma instalacao para outra (enderecos, mudancas, o modelo de cada papel)."""
    d = documento("bolso")
    return {"minimo": VERSAO, "perfil": "bolso", "o_que_e": d["o_que_e"], "autenticacao_aceita": ["chave", "opcional"],
            "portas_dos_modelos_aceitas": ["chave", "livre"], "regras": d["regras"], "papeis": [{"papel": p["papel"], "rota": p["rota"]} for p in d["papeis"]],
            "modelos": d["modelos"], "rotas": d["rotas"], "erros": d["erros"],
            "prioridades": d["prioridades"], "nota_prioridade": d["nota_prioridade"]}


def _campos(titulo: str, d) -> list[str]:
    if not d:
        return []
    if not isinstance(d, dict):
        return [f"{titulo}: {d}", ""]
    saida = [f"{titulo}:", ""]
    saida += [f"- `{k}`" + (f": {v}" if v not in ("", True, False) else "") for k, v in d.items()]
    return saida + [""]


_PEDE = {"chave": "pede a chave em todo pedido", "opcional": "não pede a chave, mas confere a que vier: a errada recebe 401"}
_PORTAS = {"chave": "pedem a mesma chave", "livre": "atendem sem a chave; não as use"}


def markdown(perfil: str = "laboratorio") -> str:
    bolso = perfil == "bolso"
    d = documento(perfil)
    if bolso:
        s = [f"# Contrato de bolso do Cofre, versão {d['contrato']}", "",
             "Gerado por `dev\\ferramentas\\contrato.py --gravar`. Não edite à mão: mude o `contrato.py` e gere de novo.", "",
             d["o_que_e"], "",
             "É o mesmo contrato de `docs\\CONTRATO.md`, sem o que só existe no laboratório (a lista está no fim). Uma implementação "
             "qualquer, seja o produto ou o Cofre de bolso que o Estúdio leva, prova que o segue passando na suíte de conformidade: "
             "`dev\\conformidade\\conformidade.py`.", "",
             "## Endereços e chave", "",
             "- Os dois endereços, o da central e o do servidor de modelos, vêm no campo `enderecos` de `GET /api/contrato`. "
             "Podem ser portas diferentes ou a mesma.",
             "- O campo `autenticacao` diz quem pede chave: `chave` (sem ela, 401) ou `opcional` (sem ela o pedido passa, mas a "
             "chave errada é recusada). Quem usa manda a chave sempre. Nele, `portas_dos_modelos` diz se as outras portas que o "
             "servidor de modelos abre pedem a mesma chave: `chave` (o que vale sem o campo) ou `livre`.", "",
             "## Regras", ""]
    else:
        s = [f"# Contrato do Cofre, versão {d['contrato']}", "",
             "Gerado por `dev\\ferramentas\\contrato.py --gravar`. Não edite à mão: mude o `contrato.py` e gere de novo. "
             "A Central serve o mesmo conteúdo em `GET /api/contrato`.", "",
             d["o_que_e"], "",
             f"- Central: `{d['enderecos']['central']}` ({_PEDE[d['autenticacao']['central']]})",
             f"- Modelos: `{d['enderecos']['modelos']}` ({_PEDE[d['autenticacao']['modelos']]})",
             f"- As portas que cada modelo aberto usa: {_PORTAS[d['autenticacao']['portas_dos_modelos']]}", "",
             "O contrato reduzido ao que o produto leva está em `docs\\CONTRATO-DE-BOLSO.md`.", "",
             "## Regras", ""]
    s += [f"- {r}" for r in d["regras"]]
    s += ["", "## Papéis", "", "| Papel | Rota no servidor de modelos | Uso |", "| --- | --- | --- |"]
    s += [f"| `{p['papel']}` | `{p['rota']}` | {p['uso']} |" for p in d["papeis"]]
    s += ["", "O modelo de cada papel, com contexto, ferramentas, imagem e memória, está em `GET /api/modelos`.", "",
          "## Servidor de modelos" + ("" if bolso else " (porta 8080)"), ""]
    s += [f"- **{k}:** {v}" for k, v in d["modelos"].items()]
    s += ["", "## Rotas da central" + ("" if bolso else " (porta 8070)"), ""]
    for r in d["rotas"]:
        s += [f"### {r['metodo']} {r['rota']}", ""]
        s += _campos("Consulta", r.get("consulta"))
        s += _campos("Corpo", r.get("corpo"))
        s += _campos("Resposta", r.get("resposta"))
        s += _campos("Recusa (409)", r.get("recusa"))
        if r.get("erros"):
            s += ["Erros: " + ", ".join(f"`{e}`" for e in r["erros"]) + ".", ""]
        if r.get("nota"):
            s += [r["nota"], ""]
    s += ["## Erros", "", "Todo erro vem como `{\"erro\": \"frase\", \"codigo\": \"CODIGO\"}`.", "",
          "| Status | Código | Quando |", "| --- | --- | --- |"]
    s += [f"| {e['status']} | `{e['codigo']}` | {e['quando']} |" for e in d["erros"]]
    s += ["", "## Prioridade da reserva", "", "| Prioridade | Nome | O que faz | Para quê |", "| --- | --- | --- | --- |"]
    s += [f"| {p['de']} a {p['ate']} | {p['nome']} | {p['efeito']} | {p['uso']} |" for p in d["prioridades"]]
    s += ["", d["nota_prioridade"], "", "## Versão", "", d["versao_como_usar"], ""]
    if bolso:
        s += ["A história das mudanças está em `docs\\CONTRATO.md`.", "", "## O que ficou de fora", "",
              "Existe no laboratório e não vai no contrato de bolso:", ""]
        s += [f"- {x}" for x in SO_NO_LABORATORIO]
    else:
        s += ["| Data | Versão | Quebra | Mudança |", "| --- | --- | --- | --- |"]
        s += [f"| {m['data']} | {m['versao']} | {'sim' if m['quebra'] else 'não'} | {m['texto']} |" for m in MUDANCAS]
        s += ["", "## Só no laboratório", "", "O contrato de bolso (`docs\\CONTRATO-DE-BOLSO.md`) deixa de fora:", ""]
        s += [f"- {x}" for x in SO_NO_LABORATORIO]
    return "\n".join(s) + "\n"


def gravar() -> list[str]:
    """Regrava os dois documentos e a especificacao que a suite de conformidade le."""
    for perfil, arquivo in ARQUIVOS.items():
        arquivo.write_bytes(markdown(perfil).replace("\n", "\r\n").encode("utf-8"))
    ESPECIFICACAO.parent.mkdir(parents=True, exist_ok=True)
    ESPECIFICACAO.write_bytes((json.dumps(especificacao(), ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    return [str(a.relative_to(RAIZ)) for a in (*ARQUIVOS.values(), ESPECIFICACAO)]


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    perfil_pedido = "bolso" if "--bolso" in sys.argv else "laboratorio"
    if "--gravar" in sys.argv:
        print("\n".join(gravar()))
    elif "--md" in sys.argv:
        print(markdown(perfil_pedido), end="")
    elif "--especificacao" in sys.argv:
        print(json.dumps(especificacao(), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(documento(perfil_pedido), ensure_ascii=False, indent=1), end="")
