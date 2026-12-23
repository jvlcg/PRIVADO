# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
O contrato do Cofre com outros programas (o editor Estudio e o "Cofre de bolso" que ele leva): as rotas, os campos,
os erros, os papeis e as prioridades da reserva da placa, num so lugar e sem nada pessoal.

A Central serve este contrato em GET /api/contrato e mostra o numero em GET /api/estado e GET /health. O mesmo
texto vira docs\\CONTRATO.md:  contrato.py --md

Mudou algo para quem usa (rota, campo, erro, papel, porta)? Suba VERSAO (AAAA.MM.N) e ponha uma linha em MUDANCAS.
Trocar o modelo de um papel nao muda VERSAO: muda "papeis_rev" e entra sozinho na lista de mudancas.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import papeis  # noqa: E402

VERSAO = "2026.12.4"
GRUPO = "Studio"  # os papeis que o contrato promete (grupo em catalogo\papeis.json)

# A mais nova primeiro. "quebra": quem usava a versao anterior precisa mudar algo.
MUDANCAS = [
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

REGRAS = [
    "Tudo escuta só em 127.0.0.1. Chame a Central pelo seu programa, não pela página do navegador: pedido com Origin de outro endereço recebe 403.",
    "Todo POST leva Content-Type: application/json.",
    "Decida pelo status HTTP e pelo campo codigo. O texto de erro pode mudar.",
    "A porta 8080 (modelos) pede a chave no cabeçalho Authorization: Bearer. A Central (8070) não pede chave.",
    "No campo model da porta 8080, use o nome do papel. O modelo por trás pode mudar; o nome do papel não.",
    "Com modo_jogo verdadeiro, não ligue nada e não use a placa de vídeo.",
    "Desligue ou descarregue só o que você ligou ou carregou.",
    "A reserva da placa é um acordo entre programas: o servidor de modelos não a consulta. Numa reserva para trabalho fora do servidor de modelos (render, transcrição), não chame o modelo enquanto ela durar.",
    "Rodada longa com um modelo (testes, medidas, uma sessão do agente que não pode parar no meio): reserve o tamanho dele (vram_mb das fichas) antes de carregá-lo, diga o motivo, renove enquanto durar e libere no fim. Os outros programas esperam pelo tente_em_s.",
    "Sem reserva, um modelo parado pode sair da memória a pedido de outro programa. Ele volta sozinho no pedido seguinte; só o tempo de carga se perde.",
    "Antes de um pedido que vai carregar modelo (carregado falso em /api/modelos), olhe /api/gpu: havendo reserva de outro programa e o modelo não cabendo em disponivel_mb, espere a reserva vencer.",
    "Modelos em teste (em_teste em /api/modelos) são pedidos pelo id, um por vez, e descarregados no fim com /api/descarregar. Eles saem da lista sem aviso de quebra.",
]

PRIORIDADES = [
    {"de": 0, "ate": 2, "nome": "só se couber", "efeito": "Usa só a memória livre. Nunca tira um modelo da memória.",
     "uso": "transcrição, pré-visualização e tudo que também roda no processador"},
    {"de": 3, "ate": 7, "nome": "pode pedir espaço", "efeito": "Se faltar memória, tira da memória os modelos parados do chat (o menor que resolve) e o que o ComfyUI parado guarda. Com um modelo em uso (respondendo, ou tendo atendido um pedido nos últimos 2 segundos), recebe 409 OCUPADO.",
     "uso": "render e exportação (use 5)"},
    {"de": 8, "ate": 10, "nome": "urgente", "efeito": "Tira os modelos da memória mesmo que um esteja respondendo: a resposta em andamento é cortada.",
     "uso": "só a pedido direto da pessoa"},
]
NOTA_PRIORIDADE = ("O número não ordena reservas: uma reserva nunca derruba outra. Com descarregar: false, qualquer prioridade "
                   "se comporta como 0 a 2. O agente não precisa de reserva: o servidor de modelos cuida da própria memória.")

ERROS = [
    {"status": 400, "codigo": "JSON_INVALIDO", "quando": "O corpo não é JSON."},
    {"status": 400, "codigo": "CAMPO_INVALIDO", "quando": "Falta um campo obrigatório ou o valor tem o tipo errado. O campo erro diz qual."},
    {"status": 403, "codigo": "ORIGEM", "quando": "Pedido vindo de outro site, ou POST sem Content-Type: application/json."},
    {"status": 404, "codigo": "ROTA", "quando": "A rota não existe."},
    {"status": 404, "codigo": "NAO_ENCONTRADO", "quando": "Token de reserva vencido ou liberado; papel ou modelo desconhecido."},
    {"status": 409, "codigo": "MODO_JOGO", "quando": "Modo jogo ligado: nada liga e a placa não é cedida."},
    {"status": 409, "codigo": "SEM_VRAM", "quando": "Não cabe. Veja disponivel_mb, reservas e tente_em_s."},
    {"status": 409, "codigo": "OCUPADO", "quando": "Um modelo está em uso (respondendo, ou no meio de uma tarefa em passos), ou outra medida está em andamento. Veja tente_em_s."},
    {"status": 409, "codigo": "SERVICO_DESLIGADO", "quando": "O serviço que a rota usa não está ligado."},
    {"status": 409, "codigo": "NAO_SERVIDO", "quando": "O modelo está baixado, mas o servidor de modelos não o serve: está fora dos papéis e sem a marca de teste."},
    {"status": 409, "codigo": "NAO_E_SEU", "quando": "Desligar um serviço que outro ligou, sem forcar."},
    {"status": 500, "codigo": "INTERNO", "quando": "Defeito da Central. O pedido estava certo."},
]

ROTAS = [
    {"metodo": "GET", "rota": "/health", "resposta": {"status": "ok", "contrato": "versão do contrato"}},
    {"metodo": "GET", "rota": "/api/contrato", "resposta": "este documento, em JSON"},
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
        "reservas_gpu": "[{quem, vram_mb, prioridade, motivo, expira_em}]",
        "pc_w": "consumo estimado do computador, em watts"},
     "nota": "Os outros campos são do painel e podem mudar sem aviso."},
    {"metodo": "GET", "rota": "/api/modelos", "consulta": {"todos": "1 inclui os papéis fora do contrato"},
     "resposta": {"papeis": "[{papel, uso, rota, modelo, servindo, apelido_em_dia}]",
                  "modelo": "{id, nome, parametros, quantizacao, formato, bytes, licenca, contexto, ferramentas, imagem, dimensao, vram_mb, medido_em, estado, carregado}",
                  "estado": "unloaded, loading, loaded ou sleeping; nulo se o servidor de modelos não serve o modelo ou está desligado",
                  "carregado": "verdadeiro só com estado loaded",
                  "em_teste": "[modelo]: candidatos baixados, fora dos papéis, que o servidor de modelos serve pelo id",
                  "servindo": "o id que responde pelo nome do papel agora; nulo com o chat desligado",
                  "apelido_em_dia": "falso depois de uma troca de modelo, até o chat reiniciar: nesse intervalo use modelo.id"}},
    {"metodo": "GET", "rota": "/api/fichas", "resposta": {
        "modelos": "[{id, nome, tipo, papeis, licenca, redistribuir, origem, repositorio, revisao, bytes, arquivos[{caminho, bytes, sha256, url}], medidas}]",
        "maquina": "onde as medidas foram feitas", "motor": "versão do llama.cpp das medidas"}},
    {"metodo": "POST", "rota": "/api/ligar", "corpo": {"servico": "chat, biblioteca, conselho ou comfyui", "quem": "opcional: quem pede"},
     "resposta": {"ok": "verdadeiro ou falso", "texto": "ligando, ja esta ligando ou ja estava ligado"},
     "nota": "chat liga só o servidor de modelos (agente, visão e embeddings). Nenhum modelo carrega antes do primeiro pedido. Acompanhe por /api/estado."},
    {"metodo": "POST", "rota": "/api/desligar", "corpo": {"servico": "o mesmo de /api/ligar", "quem": "o mesmo nome usado em /api/ligar", "forcar": "opcional"},
     "resposta": {"ok": "verdadeiro ou falso", "texto": "o que foi fechado"}, "erros": ["NAO_E_SEU", "CAMPO_INVALIDO"]},
    {"metodo": "POST", "rota": "/api/descarregar", "corpo": {"modelo": "id do modelo ou nome do papel"}, "resposta": {"ok": True, "texto": "..."}},
    {"metodo": "POST", "rota": "/api/medir", "corpo": {"papel": "nome do papel", "modelo": "no lugar de papel: o id de qualquer modelo que o servidor de modelos serve, inclusive em teste"},
     "resposta": {"modelo": "id", "carga_s": "segundos até a primeira resposta; nulo se já estava carregado", "leitura_tok_s": "número",
                  "geracao_tok_s": "número", "vram_mb": "memória de vídeo que o modelo ocupou; nulo se já estava carregado",
                  "contexto": "tokens", "segundos": "duração da pergunta padrão", "watts": "média do computador durante a medida (estimada)",
                  "wh_por_pergunta": "energia de uma pergunta padrão: ler 600 tokens e gerar 128"},
     "erros": ["MODO_JOGO", "SERVICO_DESLIGADO", "NAO_SERVIDO", "OCUPADO", "NAO_ENCONTRADO"],
     "nota": "Texto fixo de cerca de 600 tokens e 128 gerados. Leva de 3 a 30 s. Em papel de embeddings devolve dimensao, trechos_s e wh_do_lote (32 trechos)."},
    {"metodo": "GET", "rota": "/api/gpu", "resposta": {
        "placa": "falso se não deu para ler a placa", "total_mb": "", "usada_mb": "", "livre_mb": "", "reservado_mb": "",
        "disponivel_mb": "total - 512 - o maior entre usada e reservado", "modo_jogo": "", "reservas": "como em /api/estado"}},
    {"metodo": "POST", "rota": "/api/gpu/reservar",
     "corpo": {"quem": "texto, até 60 caracteres", "vram_mb": "inteiro maior que zero", "prioridade": "inteiro de 0 a 10; padrão 5",
               "descarregar": "falso = só se couber, sem tirar nada da memória; padrão verdadeiro", "motivo": "texto, até 200 caracteres",
               "segundos": "de 30 a 7200; padrão 600"},
     "resposta": {"ok": True, "token": "guarde para renovar e liberar", "expira_em": "data e hora com fuso", "descarregados": "ids tirados da memória"},
     "recusa": {"ok": False, "codigo": "SEM_VRAM, OCUPADO ou MODO_JOGO", "texto": "", "disponivel_mb": "", "reservas": "",
                "descarregados": "", "tente_em_s": "segundos até a reserva da frente vencer; nulo quando não depende de reserva"},
     "erros": ["CAMPO_INVALIDO", "SEM_VRAM", "OCUPADO", "MODO_JOGO"]},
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


def documento() -> dict:
    cat = papeis.catalogo()
    return {
        "contrato": VERSAO, "papeis_rev": papeis_rev(),
        "o_que_e": "Ponte de IA local: uma central que liga os serviços e divide a placa de vídeo, e um servidor de modelos no formato OpenAI.",
        "enderecos": {"central": "http://127.0.0.1:8070", "modelos": MODELOS_8080["endereco"]},
        "regras": REGRAS,
        "papeis": [{"papel": p["id"], "uso": p.get("uso") or "",
                    "rota": ROTA_DO_PAPEL.get((cat.get(str(p.get("modelo"))) or {}).get("tipo"), "/v1/chat/completions")}
                   for p in papeis_do_contrato()],
        "modelos": MODELOS_8080, "rotas": ROTAS, "erros": ERROS,
        "prioridades": PRIORIDADES, "nota_prioridade": NOTA_PRIORIDADE,
        "mudancas": mudancas(),
        "versao_como_usar": "Confira contrato a cada uso. Se for mais novo que o último que você testou, leia contrato_mudancas: quebra verdadeiro pede ajuste.",
    }


def _campos(titulo: str, d) -> list[str]:
    if not d:
        return []
    if not isinstance(d, dict):
        return [f"{titulo}: {d}", ""]
    saida = [f"{titulo}:", ""]
    saida += [f"- `{k}`" + (f": {v}" if v not in ("", True, False) else "") for k, v in d.items()]
    return saida + [""]


def markdown() -> str:
    d = documento()
    s = [f"# Contrato do Cofre, versão {d['contrato']}", "",
         "Gerado por `dev\\ferramentas\\contrato.py --md`. Não edite à mão: mude o `contrato.py` e gere de novo. "
         "A Central serve o mesmo conteúdo em `GET /api/contrato`.", "",
         d["o_que_e"], "",
         f"- Central: `{d['enderecos']['central']}`", f"- Modelos: `{d['enderecos']['modelos']}`", "",
         "## Regras", ""]
    s += [f"- {r}" for r in d["regras"]]
    s += ["", "## Papéis", "", "| Papel | Rota na porta 8080 | Uso |", "| --- | --- | --- |"]
    s += [f"| `{p['papel']}` | `{p['rota']}` | {p['uso']} |" for p in d["papeis"]]
    s += ["", "O modelo de cada papel, com contexto, ferramentas, imagem e memória, está em `GET /api/modelos`.", "",
          "## Servidor de modelos (porta 8080)", ""]
    s += [f"- **{k}:** {v}" for k, v in d["modelos"].items()]
    s += ["", "## Rotas da Central (porta 8070)", ""]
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
    s += ["", d["nota_prioridade"], "", "## Versão", "", d["versao_como_usar"], "",
          "| Data | Versão | Quebra | Mudança |", "| --- | --- | --- | --- |"]
    s += [f"| {m['data']} | {m['versao']} | {'sim' if m['quebra'] else 'não'} | {m['texto']} |" for m in MUDANCAS]
    return "\n".join(s) + "\n"


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    print(markdown() if "--md" in sys.argv else json.dumps(documento(), ensure_ascii=False, indent=1), end="")
