# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
A lista unica de modelos: um arquivo so para o Cofre e o Estudio (formato 1), com cada modelo baixado, a licenca,
os arquivos com a fonte e o SHA-256, o que foi medido em cada jeito de rodar (CUDA, Vulkan, so processador) e os
cortes da regra de recomendacao, que moram no catalogo (catalogo\\modelos.json, secao "regras"), nao no codigo.

A Central serve a lista em GET /api/lista. O esquema esta em dev\\conformidade\\lista-unica.schema.json e o texto
que explica cada campo, em docs\\LISTA-UNICA.md.

As fontes: catalogo\\modelos.json, estado.json, medidas.json, medidas-APELIDO.json (outras maquinas), referencias.json
(medidas publicadas por terceiros) e papeis.json.

Uso:
  lista.py                    # a lista, em JSON
  lista.py --salvar ARQUIVO   # grava a lista num arquivo (o retrato que vai para a ponte)
  lista.py --cortes           # quem passa nos cortes, por papel e por jeito de rodar
  lista.py --validar ARQUIVO  # confere um arquivo contra o esquema
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "conformidade"))
import papeis  # noqa: E402
from conformidade import validar_esquema  # noqa: E402  (o mesmo conferidor que a suite de conformidade usa)

RAIZ = Path(__file__).resolve().parents[2]
ESQUEMA = RAIZ / "dev" / "conformidade" / "lista-unica.schema.json"
MEDIDAS = RAIZ / "catalogo" / "medidas.json"
REFERENCIAS = RAIZ / "catalogo" / "referencias.json"  # medidas publicadas por terceiros, cada uma com a fonte
FORMATO = 1
JEITOS = ("cuda", "vulkan", "processador")
MAQUINA = "laboratorio"  # o nome desta maquina na lista; outras maquinas medidas entram com outro nome
AVISO = "A leitura das licenças não é parecer jurídico. Medidas: uma rodada cada, numa máquina só."

# A lista unica de papeis: o que um modelo sabe fazer. Os cortes da regra sao por papel.
PAPEIS_DE_USO = {
    "conversa": "responder em texto",
    "agente": "chamar ferramentas para cumprir um pedido",
    "visao": "entender uma imagem",
    "busca": "achar textos (ou imagens) pelo sentido, com vetores",
    "reordenar": "reordenar os achados de uma busca",
    "transcricao": "passar fala para texto",
    "voz": "passar texto para fala",
    "codigo": "escrever e explicar código",
    "documentos": "ler documento em imagem (OCR)",
    "traducao": "traduzir",
    "medicina": "responder sobre saúde, para estudo",
    "imagem": "gerar imagem",
    "video": "gerar vídeo",
    "musica": "gerar música",
    "3d": "gerar modelo 3D",
}
_POR_TIPO = {"llm": ["conversa", "agente"], "leve": ["conversa", "agente"], "visao": ["conversa", "agente"],
             "codigo": ["conversa", "agente", "codigo"], "medicina": ["medicina"], "traducao": ["traducao"], "ocr": ["documentos"],
             "imagem": ["imagem"], "video": ["video"], "musica": ["musica"], "3d": ["3d"]}

# Licencas que deixam vender e embutir, com o texto da licenca e os avisos. Qualquer outra: nao assumir.
_LICENCAS_LIVRES = {"apache-2.0": ("Apache-2.0", "https://spdx.org/licenses/Apache-2.0.html"),
                    "mit": ("MIT", "https://spdx.org/licenses/MIT.html")}


def _json(caminho: Path) -> dict:
    try:
        d = json.loads(caminho.read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def quantizacao(arquivo: str) -> str | None:
    achado = re.search(r"(?:^|[-_.])((?:UD-)?(?:I?Q\d+(?:_[A-Z0-9]+)*|MXFP4|B?F16))(?=[-_.]|$)", arquivo, re.I)
    return achado.group(1).upper() if achado else None


def parametros_bi(texto) -> float | None:
    """O tamanho do modelo em numero, em bilhoes de parametros, do texto do catalogo ("25.8B (MoE, 4B ativos)" -> 25.8).
    E por ele que o desempate no teto poe o maior primeiro. Sem numero no texto: nulo."""
    achado = re.match(r"~?(\d+(?:\.\d+)?)([MBT])", str(texto or "").strip())
    return round(float(achado.group(1)) * {"M": 0.001, "B": 1, "T": 1000}[achado.group(2)], 4) if achado else None


def _nome(caminho: str) -> str:
    return re.split(r"[\\/]", str(caminho or ""))[-1]


def _uso_do_arquivo(caminho: str, destino: str) -> str:
    nomes = (_nome(caminho).lower(), _nome(destino).lower())
    if any("mmproj" in n for n in nomes):
        return "imagem"
    if any(n.startswith("mtp-") for n in nomes):
        return "mtp"
    if nomes[0].endswith((".json", ".txt", ".yaml", ".yml", ".cfg")):
        return "configuracao"
    return "pesos"


def licenca(m: dict) -> dict:
    nome = str(m.get("licenca") or "")
    livre = _LICENCAS_LIVRES.get(nome.lower())
    if livre:
        return {"nome": nome, "spdx": livre[0], "pode_vender": True, "pode_embutir": True, "texto": livre[1]}
    return {"nome": nome, "spdx": None, "pode_vender": None, "pode_embutir": None,
            "texto": f"https://huggingface.co/{m.get('origem') or m.get('repo') or ''}",
            "nota": "termos próprios: não assumir que pode vender nem embutir sem ler a licença"}


def papeis_de_uso(m: dict, tem_imagem: bool) -> list[str]:
    """O que o modelo sabe fazer, pelos nomes de PAPEIS_DE_USO. O catalogo pode fixar a lista em "papeis_de_uso"."""
    fixo = m.get("papeis_de_uso")
    if isinstance(fixo, list):
        return [str(p) for p in fixo]
    tipo, ident = m.get("tipo"), str(m.get("id") or "").lower()
    if tipo == "embeddings":
        return ["reordenar"] if "rerank" in ident else ["busca"]
    if tipo == "audio":
        return ["transcricao"] if m.get("motor") == "whisper.cpp" else ["voz"]
    lista_ = list(_POR_TIPO.get(str(tipo), []))
    if tem_imagem and "conversa" in lista_ and "visao" not in lista_:
        lista_.append("visao")
    return lista_


def _arquivos(m: dict, reg: dict) -> list[dict]:
    """Os arquivos baixados, com a fonte. "oficial": o repositorio e da mesma organizacao que fez o modelo. Um arquivo
    pode vir de outro repositorio que o do modelo ("repo" no arquivo, no catalogo): a revisao dele fica guardada com
    ele. "em_teste": baixado so para medir; o servidor de modelos nao o usa."""
    do_catalogo = {str(a.get("caminho")): a for a in m.get("arquivos") or [] if isinstance(a, dict)}
    fabricante = str(m.get("origem") or "").split("/")[0].lower()
    revisao = str(reg.get("repo_sha") or "main")
    saida = []
    for caminho, a in (reg.get("arquivos") or {}).items():
        do_cat = do_catalogo.get(caminho) or {}
        repo = str(do_cat.get("repo") or m.get("repo") or "")
        e = {"uso": _uso_do_arquivo(caminho, a.get("destino") or ""), "repositorio": repo, "revisao": str(a.get("repo_sha") or revisao),
             "caminho": caminho, "bytes": a.get("tamanho"), "sha256": a.get("sha256"),
             "oficial": bool(fabricante) and repo.split("/")[0].lower() == fabricante,
             "quantizacao": quantizacao(_nome(caminho))}
        if do_cat.get("em_teste") is True:
            e["em_teste"] = True
        saida.append(e)
    return saida


def _fracao(p) -> dict | None:
    if isinstance(p, dict) and p.get("total"):
        return {"acertos": int(p.get("acertos") or 0), "total": int(p["total"])}
    return None


def _provas(curtas: dict | None, imagem: dict | None, de_busca: bool) -> dict:
    r: dict = {}
    falhas: list[str] = []
    if curtas:
        if de_busca:
            if _fracao(curtas):
                r["busca"] = _fracao(curtas)
        else:
            for nome in ("instrucao", "nao_inventar", "ferramentas"):
                if _fracao(curtas.get(nome)):
                    r[nome] = _fracao(curtas[nome])
        falhas += [str(f) for f in curtas.get("falhas") or []]
        r |= {nome: str(curtas[campo]) for nome, campo in (("data", "quando"), ("motor", "motor")) if curtas.get(campo)}
    if imagem and _fracao(imagem):
        r["busca_de_imagem" if de_busca else "imagem"] = _fracao(imagem)
        falhas += [f"imagem:{f}" for f in imagem.get("falhas") or []]
    if falhas:
        r["falhas"] = falhas
    return r


_CAMPOS = ("contexto", "mtp", "carga_s", "vram_mb", "leitura_tok_s", "geracao_tok_s", "wh_por_pergunta", "trechos_s", "dimensao",
           "vezes_o_tempo_real", "segundos_de_audio", "leitura_morna_tok_s", "geracao_morna_tok_s", "trechos_s_morno", "fios", "simula",
           "inteiro")


def _medida(jeito: str, variante: str | None, v: dict, motor: str, provas: dict | None = None, teto: bool = False, **mais) -> dict:
    """Uma medida no formato da lista. So entram os campos que tem valor (alem dos obrigatorios)."""
    e = {"jeito": jeito, "variante": variante, "maquina": MAQUINA, "motor": str(v.get("motor") or motor), "data": str(v.get("quando") or ""),
         "grau": 2, "velocidade_e_teto": teto}
    for campo in _CAMPOS:
        if v.get(campo) is not None:
            e[campo] = v[campo]
    # Na placa, 0 quer dizer "nao consegui ler", e no video integrado os poucos MB lidos sao da placa ao lado: o modelo fica na RAM.
    if "vram_mb" in v and jeito != "processador" and (not v["vram_mb"] or "integrad" in (variante or "")):
        e["vram_mb"] = None
    if v.get("ram_pico_mb") is not None:
        e["ram_mb"] = v["ram_pico_mb"]
    e |= {k: x for k, x in mais.items() if x is not None}
    if provas:
        e["provas"] = provas
        if any(k in provas for k in ("instrucao", "nao_inventar", "ferramentas", "imagem")):
            e["raciocinio"] = "desligado"  # medir.py roda as provas curtas com o raciocinio desligado
    return e


def _versao(rotulo: str) -> int:
    achado = re.search(r"b(\d+)", rotulo)
    return int(achado.group(1)) if achado else 0


def medidas_do_modelo(md: dict, motor: str, de_busca: bool, daqui: bool = True) -> list[dict]:
    """As medidas de um modelo (catalogo\\medidas.json), uma por jeito de rodar e por variante. A principal de cada jeito
    tem variante nula: e a que a recomendacao usa. As provas curtas foram feitas na placa, pelo CUDA.

    Medida que imita uma maquina mais fraca (menos fios, "simula", memoria de video limitada) da um teto, e teto nunca e
    a principal. Menos fios so imitam aqui, no laboratorio: noutra maquina (daqui=False) sao os fios que ela usa."""
    saida: list[dict] = []
    curtas = _provas(md.get("busca" if de_busca else "qualidade"), md.get("busca_de_imagem" if de_busca else "visao"), de_busca)
    proprio = md.get("proprio") or {}
    if md.get("placa"):
        saida.append(_medida("cuda", None, md["placa"], motor, curtas))
    elif proprio.get("padrao"):
        saida.append(_medida("cuda", None, proprio["padrao"], motor, curtas))
    for nome, v in proprio.items():
        if nome != "padrao" or md.get("placa"):
            saida.append(_medida("cuda", "servidor-proprio" if nome == "padrao" else nome, v, motor))
    for limite, v in (md.get("limite_vram") or {}).items():
        saida.append(_medida("cuda", f"limite-{limite}", v, motor, teto=True, limite_vram_mb=int(limite)))
    # O mesmo modelo servido de outro jeito, com id proprio (papeis.jeitos_em_teste) e com a parte de imagem: a variante e o id.
    for ident, v in (md.get("jeitos") or {}).items():
        saida.append(_medida(v.get("jeito") or ("cuda" if v.get("limite_vram_mb") else "processador"), ident, v, motor,
                             teto=bool(v.get("limite_vram_mb")), limite_vram_mb=v.get("limite_vram_mb"), ocupado_mb=v.get("ocupado_mb")))
    if md.get("processador"):
        saida.append(_medida("processador", None, md["processador"], motor))
    for fios, v in (md.get("processador_fios") or {}).items():
        saida.append(_medida("processador", f"{fios}-fios", v, motor, teto=daqui, fios=int(fios)))
    # Outros motores, guardados pelo rotulo (ex.: vulkan-b11901, cpu-b11901, vulkan-b11901-integrada). So a medida do motor
    # mais novo leva o nome curto; as mais velhas ficam com o rotulo, para duas medidas nunca terem o mesmo nome.
    rotulos = md.get("motores") or {}
    tetos = {r for r, v in rotulos.items() if v.get("simula") or (daqui and v.get("fios"))}

    def mais_novo(padrao: str) -> str | None:
        return max((r for r in rotulos if r not in tetos and re.fullmatch(padrao, r)), key=_versao, default=None)
    nomes = {mais_novo(r"vulkan-b\d+-integrada"): "video-integrado", mais_novo(r"vulkan-b\d+"): None}
    if not md.get("processador"):
        nomes[mais_novo(r"cpu-b\d+")] = None
    for rotulo, v in rotulos.items():
        prefixo = rotulo.split("-")[0]
        jeito = {"cpu": "processador"}.get(prefixo, prefixo)
        if jeito not in JEITOS:
            continue
        versao = _versao(rotulo)
        saida.append(_medida(jeito, nomes.get(rotulo, rotulo), v, f"llama.cpp b{versao}" if versao else motor,
                             _provas(v.get("provas"), v.get("imagem"), de_busca), teto=rotulo in tetos))
    for chave, v in (md.get("transcricao") or {}).items():
        jeito, _, resto = chave.partition("-")
        if jeito not in JEITOS:
            continue
        prova = {"transcricao": {"erro_de_palavras": v["erro_de_palavras"], "palavras": int(v.get("palavras") or 0)}} \
            if v.get("erro_de_palavras") is not None and v.get("palavras") else None
        saida.append(_medida(jeito, resto or None, v, motor, prova, teto=bool(resto) and daqui))
    # As tarefas reais do Estudio, por jeito de rodar: a prova de grau 3. A de um jeito em teste vai na medida dele, nunca na principal.
    for jeito, t in (md.get("tarefas_do_estudio") or {}).items():
        medida = next((e for e in saida if (e["jeito"] == jeito and e["variante"] is None) or e["variante"] == jeito), None)
        if medida and isinstance(t, dict) and t.get("total"):
            medida.setdefault("provas", {})["tarefas_do_estudio"] = t
            medida["grau"] = 3
    # A ordem escondida: uma rodada por ordem. Informa; nenhum corte a le e ela nao muda o grau.
    for jeito, t in (md.get("ordem_escondida") or {}).items():
        principal = next((e for e in saida if e["jeito"] == jeito and e["variante"] is None), None)
        if principal and isinstance(t, dict) and t.get("total"):
            principal.setdefault("provas", {})["ordem_escondida"] = t
    return saida


def _raciocinio(r: dict | None) -> str | None:
    """Do que medir.py viu: "não tem", "liga e desliga" ou "sempre ligado". Sem medida: nulo, nunca suposto."""
    if not isinstance(r, dict) or not r.get("padrao"):
        return None
    if r["padrao"] == "não tem":
        return "não tem"
    return "sempre ligado" if r["padrao"] == "ligado" and r.get("desliga") is False else "liga e desliga"


def medidas_de_outras_maquinas() -> dict[str, dict]:
    """As medidas feitas noutras maquinas (scripts\\medir-este-pc.ps1): catalogo\\medidas-APELIDO.json -> {apelido: medidas}."""
    achadas = {}
    for arquivo in sorted(MEDIDAS.parent.glob("medidas-*.json")):
        d = _json(arquivo)
        if isinstance(d.get("maquina"), dict):
            achadas[arquivo.stem[len("medidas-"):]] = d
    return achadas


_DIA = re.compile(r"\d{4}-\d{2}-\d{2}")


def _separar_referencias(d: dict | None) -> tuple[list[dict], list[str]]:
    """(as referencias que cabem no esquema, por que cada uma das outras fica de fora)."""
    brutas = d.get("referencias") if isinstance(d, dict) else None
    if brutas is None:
        return [], []
    if not isinstance(brutas, list):
        return [], ["referencias: deveria ser uma lista"]
    try:
        esq = esquema()["$defs"]["referencia"]
    except (OSError, ValueError, KeyError) as erro:       # a referencia e um extra: sem o esquema, a lista sai sem ela
        return [], [f"nenhuma entra, porque o esquema da lista não abre ({erro})"]
    boas, recusadas = [], []
    for i, r in enumerate(brutas):
        erros = validar_esquema(r, esq)
        if erros:
            nome = str(r["id"]) if isinstance(r, dict) and r.get("id") else f"item {i + 1}"
            recusadas.append(f"{nome}: {'; '.join(erros)}")
        else:
            boas.append(r)
    return boas, recusadas


def referencias_recusadas(d: dict | None) -> list[str]:
    """As referencias que nao entram na lista, cada uma com o motivo. Um erro ali nao derruba a lista, nem some calado:
    lista.py avisa ao gerar, e o teste do catalogo de verdade exige que nenhuma fique de fora."""
    return _separar_referencias(d)[1]


def avisos_das_referencias(arquivo: Path) -> list[str]:
    """O que o arquivo das referencias tem e a lista nao leva, com o motivo. Sem o arquivo, nada a avisar."""
    if not arquivo.is_file():
        return []
    try:
        d = json.loads(arquivo.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as erro:
        return [f"{arquivo.name} não abre: {erro}"]
    if not isinstance(d, dict) or d.get("referencias") is None:
        return [f"{arquivo.name} não abre como referências: falta a relação \"referencias\""]
    avisos = [f"referência fora da lista: {recusada}" for recusada in referencias_recusadas(d)]
    if d.get("lido_em") and not _DIA.fullmatch(str(d["lido_em"])):
        avisos.append(f"{arquivo.name}: lido_em fora do formato AAAA-MM-DD ({d['lido_em']})")
    return avisos


def referencias_publicadas(d: dict | None) -> dict | None:
    """As medidas publicadas por terceiros (catalogo\\referencias.json), no formato da lista. So entram as que cabem no
    esquema: com fonte na internet, quanto da pagina foi conferido, e um jeito de rodar conhecido (ou nulo, quando a
    fonte nao diz qual foi). Sao referencia, nunca medida: dao a ordem de grandeza numa maquina que o laboratorio nao
    tem, e nao entram em "medidas" nem nos cortes."""
    itens, _ = _separar_referencias(d)
    if not itens:
        return None
    cabecalho = {k: str(d[k]) for k in ("o_que_e", "lido_em", "como_usar", "anotacoes") if d.get(k)}
    if not _DIA.fullmatch(cabecalho.get("lido_em", "")):
        cabecalho.pop("lido_em", None)
    return cabecalho | {"itens": itens}


def montar(cat: dict | None = None, est: dict | None = None, med: dict | None = None, papeis_: list[dict] | None = None,
           outras: dict[str, dict] | None = None, referencias: dict | None = None) -> dict:
    """A lista unica. Sem argumentos, le o catalogo, o estado, as medidas (as daqui e as de outras maquinas), as
    referencias publicadas e os papeis deste cofre."""
    import contrato
    outras = (medidas_de_outras_maquinas() if med is None else {}) if outras is None else outras
    referencias = (_json(REFERENCIAS) if med is None else None) if referencias is None else referencias
    cat = _json(papeis.CATALOGO) if cat is None else cat
    est = _json(papeis.ESTADO) if est is None else est
    med = _json(MEDIDAS) if med is None else med
    papeis_ = papeis.ler() if papeis_ is None else papeis_
    registros = est.get("modelos") or {}
    fora = set(est.get("aposentados") or [])
    baixados = {i for i, r in registros.items() if isinstance(r, dict) and r.get("completo") and i not in fora}
    em_uso: dict[str, list[str]] = {}
    for p in papeis_:
        if p.get("grupo") == contrato.GRUPO:
            em_uso.setdefault(str(p.get("modelo")), []).append(str(p["id"]))
    motor = str(med.get("motor") or "")
    modelos = []
    for m in sorted((x for x in cat.get("modelos") or [] if isinstance(x, dict) and x.get("id") in baixados), key=lambda x: str(x["id"])):
        ident, reg, md = str(m["id"]), registros[m["id"]], (med.get("modelos") or {}).get(m["id"]) or {}
        arquivos = _arquivos(m, reg)
        tem_imagem = m.get("visao") is not False and any(a["uso"] == "imagem" for a in arquivos)
        usos = papeis_de_uso(m, tem_imagem)
        de_busca = m.get("tipo") == "embeddings"
        medidas = medidas_do_modelo(md, motor, de_busca)
        for apelido, de_la in outras.items():
            la = medidas_do_modelo((de_la.get("modelos") or {}).get(ident) or {}, str(de_la.get("motor") or ""), de_busca, daqui=False)
            medidas += [e | {"maquina": apelido} for e in la]
        prova = (md.get("qualidade") or {}).get("ferramentas") or {}
        de_conversa = "conversa" in usos or "agente" in usos
        principais = [e for e in medidas if e["variante"] is None]
        modelos.append({
            "id": ident, "nome": str(m.get("nome") or ident), "papeis": usos, "em_uso": em_uso.get(ident, []),
            "parametros": m.get("parametros"), "parametros_bi": parametros_bi(m.get("parametros")), "motor": m.get("motor"),
            "licenca": licenca(m),
            "fabricante": str(m.get("origem") or m.get("repo") or "").split("/")[0], "origem": m.get("origem"),
            "arquivos": arquivos, "bytes": sum(int(a["bytes"] or 0) for a in arquivos if not a.get("em_teste")),
            "capacidades": {
                # Ferramentas: o resultado da prova (5 pedidos de edicao); nulo = ainda nao medido.
                "ferramentas": (prova["acertos"] >= prova["total"] - 1 if prova else None) if de_conversa else False,
                "em_paralelo": bool(prova.get("paralelo")) if prova and de_conversa else None,
                "imagem": tem_imagem, "contexto_max": m.get("contexto"),
                "raciocinio": _raciocinio(md.get("raciocinio")), "limite_de_raciocinio": (md.get("raciocinio") or {}).get("limite"),
                "dimensao": next((e["dimensao"] for e in principais if e.get("dimensao")), (md.get("busca") or {}).get("dimensao")),
            },
            "uso": {"prefixo_pergunta": m.get("prefixo_pergunta"), "prefixo_trecho": m.get("prefixo_trecho")},
            "medidas": medidas,
            "situacao": "em uso" if em_uso.get(ident) else "em teste" if m.get("teste") is True else "laboratório",
            "grau": max((e["grau"] for e in principais), default=1),
        })
    regras = cat.get("regras") or {}
    return {"formato": FORMATO, "gerado_em": time.strftime("%Y-%m-%d"),
            "origem": {"projeto": "Cofre (laboratório)", "contrato": contrato.VERSAO}, "aviso": AVISO,
            "regras": {"cortes": regras.get("cortes") or {}, "empate": regras.get("empate") or {}}
            | ({"folga_mb": regras["folga_mb"]} if regras.get("folga_mb") else {}),
            "papeis": dict(PAPEIS_DE_USO),
            "maquinas": ({MAQUINA: med["maquina"]} if isinstance(med.get("maquina"), dict) else {})
            | {apelido: de_la["maquina"] for apelido, de_la in outras.items() if isinstance(de_la.get("maquina"), dict)},
            "modelos": modelos} | ({"referencias": publicadas} if (publicadas := referencias_publicadas(referencias)) else {})


# ---------- Os cortes da regra, aplicados (a referencia: o Estudio e o produto tem de chegar ao mesmo resultado) ----------

# Um corte se chama <nome>_min. O nome e o de uma prova (a fracao de acertos) ou o de um campo da medida principal.
_PROVAS_DE_CORTE = {"ferramentas": "ferramentas", "instrucao": "instrucao", "nao_inventar": "nao_inventar", "imagem": "imagem",
                    "busca": "busca", "busca_de_imagem": "busca_de_imagem", "tarefas": "tarefas_do_estudio"}
_FRASES = {"geracao_tok_s": "gera {v} tokens por segundo, mínimo {m}", "trechos_s": "{v} trechos por segundo, mínimo {m}",
           "vezes_o_tempo_real": "transcreve a {v} vezes o tempo real, mínimo {m}"}


def _br(n) -> str:
    return f"{n:g}".replace(".", ",")


def aplicar_cortes(d: dict, papel: str, jeito: str, maquina: str = MAQUINA) -> list[dict]:
    """Para cada modelo que tem o papel: passa nos cortes neste jeito de rodar, nesta maquina? "passa" nulo = falta
    medida, e sem medida o aplicativo nao indica. A velocidade vem da medida principal daqui. A prova (as curtas e as
    tarefas do Estudio) vem daqui tambem; se aqui nao houver, vale a de outro jeito ou de outra maquina, porque o
    arquivo do modelo e o mesmo: "prova_de" e "prova_da_maquina" dizem de onde veio, e "prova_inteira", se ali o modelo
    estava inteiro na placa (nulo: nao se aplica ou nao foi conferido). Os tres falam da nota que desempata: a das tarefas
    do Estudio, no papel que as cobra; nos outros, a primeira prova usada. Licenca e fonte oficial saem ao lado: o corte e
    so o numero."""
    cortes = ((d.get("regras") or {}).get("cortes") or {}).get(papel) or {}
    saida = []
    for m in d.get("modelos") or []:
        if papel not in m.get("papeis") or []:
            continue
        de_todas = [e for e in m.get("medidas") or [] if e.get("variante") is None]
        principais = [e for e in de_todas if e.get("maquina") == maquina]
        aqui = next((e for e in principais if e["jeito"] == jeito), None)
        candidatas = [e for e in [aqui, *principais, *sorted(de_todas, key=lambda e: e["jeito"] != jeito)] if e]
        valores: dict = {}
        motivos: list[str] = []
        falta = False
        origem = None  # a medida de onde veio a prova que desempata
        if aqui is None:
            motivos.append(f"sem medida em {jeito}")
            falta = True
        else:
            for corte, minimo in cortes.items():
                nome = corte[:-4] if corte.endswith("_min") else ""
                if nome in _PROVAS_DE_CORTE:
                    prova = _PROVAS_DE_CORTE[nome]
                    fonte = next((e for e in candidatas if (e.get("provas") or {}).get(prova)), None)
                    if fonte is None:
                        motivos.append(f"sem medida de {nome}")
                        falta = True
                        continue
                    if origem is None or nome == "tarefas":
                        origem = fonte
                    p = fonte["provas"][prova]
                    valores[corte] = round(p["acertos"] / p["total"], 3)
                    if valores[corte] < minimo:
                        motivos.append(f"{nome}: {p['acertos']} de {p['total']} ({_br(round(valores[corte] * 100))}%), "
                                       f"mínimo {_br(round(minimo * 100))}%")
                elif nome:
                    if aqui.get(nome) is None:
                        motivos.append(f"sem medida de {nome}")
                        falta = True
                        continue
                    valores[corte] = aqui[nome]
                    if aqui[nome] < minimo:
                        motivos.append(_FRASES.get(nome, nome + ": {v}, mínimo {m}").format(v=_br(aqui[nome]), m=_br(minimo)))
                else:
                    motivos.append(f"corte desconhecido: {corte}")
                    falta = True
        reprovou = any(valores[c] < cortes[c] for c in valores)
        passa = False if reprovou else None if falta else True
        licenca_ok = (m.get("licenca") or {}).get("pode_vender") is True
        servidos = [a for a in m.get("arquivos") or [] if not a.get("em_teste")]  # o que esta em teste nao e servido
        oficial = bool(servidos) and all(a.get("oficial") for a in servidos)
        saida.append({"id": m["id"], "passa": passa, "motivos": motivos, "valores": valores,
                      "prova_de": origem["jeito"] if origem else None, "prova_da_maquina": origem["maquina"] if origem else None,
                      "prova_inteira": origem.get("inteiro") if origem else None,
                      "licenca_ok": licenca_ok, "fonte_oficial": oficial, "pode_ir_no_produto": passa is True and licenca_ok and oficial})
    return saida


# ---------- Conferir um arquivo contra o esquema ----------

def esquema() -> dict:
    return json.loads(ESQUEMA.read_text(encoding="utf-8"))


def validar(d, esq: dict | None = None) -> list[str]:
    """Os erros de uma lista contra o esquema; lista vazia = esta no formato."""
    return validar_esquema(d, esq or esquema())


def tabela_dos_cortes(d: dict) -> str:
    linhas = []
    for papel in (d.get("regras") or {}).get("cortes") or {}:
        for jeito in JEITOS:
            for r in aplicar_cortes(d, papel, jeito):
                if r["passa"] is None and r["motivos"] and r["motivos"][0].startswith("sem medida em"):
                    continue
                estado = {True: "passa", False: "NÃO PASSA", None: "falta medida"}[r["passa"]]
                produto = "sim" if r["pode_ir_no_produto"] else "não"
                linhas.append(f"{papel:12} {jeito:12} {r['id']:26} {estado:13} produto: {produto:4} {'; '.join(r['motivos'])}")
    return "\n".join(linhas)


def main(argv: list[str]) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    if "--validar" in argv:
        arquivo = Path(argv[argv.index("--validar") + 1])
        erros = validar(json.loads(arquivo.read_text(encoding="utf-8-sig")))
        print("\n".join(erros) if erros else f"{arquivo.name}: está no formato {FORMATO}.")
        return 1 if erros else 0
    d = montar()
    for aviso in avisos_das_referencias(REFERENCIAS):
        print(f"aviso: {aviso}", file=sys.stderr)
    if "--cortes" in argv:
        print(tabela_dos_cortes(d))
    elif "--salvar" in argv:
        destino = Path(argv[argv.index("--salvar") + 1])
        destino.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{destino}: {len(d['modelos'])} modelos, formato {FORMATO}.")
    else:
        print(json.dumps(d, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
