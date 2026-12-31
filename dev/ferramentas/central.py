# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
Central do Cofre: painel no navegador (http://127.0.0.1:8070) que mostra o que esta ligado, liga
cada servico com um clique, mostra os modelos na memoria e o consumo da placa de video, fecha tudo
e responde perguntas do jeito mais barato que resolve: so buscar na biblioteca (sem IA), resposta
rapida (IA pequena) ou com fonte (o mesmo do sabio.py). Sugere a ferramenta certa para cada pedido
sem ligar IA (tarefas.py) e guarda as respostas: repetir uma pergunta custa 0 Wh.
So atende este PC (127.0.0.1) e recusa pedidos vindos de outros sites.

Uso (pelo wrapper A:\\scripts\\central.ps1: menu, opcao 1, ou dois cliques em A:\\Painel.cmd):
  central.py [--porta 8070]
"""
from __future__ import annotations

import argparse
import ctypes
import hmac
import json
import math
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sabio  # noqa: E402  (HTTP com a chave de acesso e a checagem de origem)
import tarefas  # noqa: E402  (que ferramenta usar e o historico de respostas)
import papeis  # noqa: E402  (quem faz o que: o modelo de cada papel)
import contrato  # noqa: E402  (o que os outros programas podem esperar da Central: rotas, erros e versao)
import medir  # noqa: E402  (medida rapida de um modelo e as medidas guardadas)
import lista as lista_unica  # noqa: E402  (a lista unica de modelos, no formato que o Cofre e o Estudio leem)

RAIZ = Path(__file__).resolve().parents[2]
SCRIPTS = RAIZ / "scripts"
PAINEL = RAIZ / "docs" / "painel.html"
CATALOGO = RAIZ / "catalogo" / "modelos.json"
MODO_JOGO = RAIZ / "catalogo" / "modo-jogo.txt"  # existe = modo jogo ligado (scripts\modo-jogo.ps1)
CHAVE_ESTUDIO = RAIZ / "catalogo" / "chave-estudio.txt"  # a chave so do Estudio (scripts\chave-estudio.ps1)

# Cada servico: endereco que responde quando esta ligado e o script que o liga (sem abrir o navegador).
SERVICOS = {
    "chat": {"nome": "o chat", "teste": f"{sabio.LLM}/health", "script": "iniciar-servidor.ps1", "args": ["-SemNavegador"]},
    "biblioteca": {"nome": "a biblioteca", "teste": f"{sabio.KIWIX}/", "script": "iniciar-biblioteca.ps1", "args": ["-SemNavegador"]},
    "conselho": {"nome": "o conselho", "teste": "http://127.0.0.1:8090/health", "script": "conselho.ps1", "args": ["-Servir", "-SemNavegador"]},
    "comfyui": {"nome": "o ComfyUI", "teste": "http://127.0.0.1:8188/", "script": "iniciar-comfyui.ps1", "args": ["-SemNavegador"]},
}
TRAVA_PERGUNTA = threading.Lock()  # uma pergunta por vez: a placa de video e uma so
AGORA = threading.Event()  # "Responder agora": a pergunta em andamento responde com o que ja achou
# Lembra que o botao foi apertado: o sabio.responder() apaga o AGORA quando refaz a resposta sem raciocinar,
# e uma resposta cortada nao pode ficar guardada como completa.
PEDIU_AGORA = threading.Event()
LIGANDO: dict[str, float] = {}  # servico -> quando foi pedido; evita abrir duas janelas do mesmo
LIGADO_POR: dict[str, str] = {}  # servico -> quem pediu para ligar; so esse desliga pelo /api/desligar (sem forcar)
ESPERA_LIGAR = 300  # depois disso o painel avisa que o servico nao ligou
_placa = {"quando": 0.0, "dados": None}
HISTORICO = tarefas.Historico()
# Nome de cada tarefa do registro de gasto, para o painel de energia.
NOMES_TAREFA = {
    "perguntar": "Perguntar com fonte", "rapida": "Resposta rápida", "buscar": "Só buscar", "conselho": "Conselho de IAs",
    "chat": "Chat", "comfyui": "ComfyUI", "gerar": "Gerar imagem ou vídeo", "transcrever": "Transcrever áudio",
    "falar": "Falar em voz alta", "medir": "Medir o consumo", "sincronizar": "Sincronizar o cofre",
    "integridade": "Conferir a integridade", "status": "Status do acervo", "verificar": "Verificar novidades",
    "testar": "Testar o projeto", "biblioteca": "Biblioteca", "gigante": "Modelo gigante do HD",
}


def placa() -> dict | None:
    """Consumo e memoria da placa (nvidia-smi), guardados por 10 s para nao abrir um processo a cada consulta."""
    if time.time() - _placa["quando"] < 10:
        return _placa["dados"]
    try:
        saida = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,power.draw", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        usada, total, watts = (float(x) for x in saida.splitlines()[0].split(","))
        dados = {"vram_usada_gb": round(usada / 1024, 1), "vram_total_gb": round(total / 1024, 1), "watts": round(watts)}
    except Exception:
        dados = None
    _placa.update(quando=time.time(), dados=dados)
    return dados


class _Memoria(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def memoria() -> dict | None:
    m = _Memoria()
    m.dwLength = ctypes.sizeof(m)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        return None
    return {"ram_livre_gb": round(m.ullAvailPhys / 2**30, 1), "ram_total_gb": round(m.ullTotalPhys / 2**30, 1)}


_energia = {"quando": 0.0, "dados": None}


def energia() -> dict:
    """Tarifa e estimativas da secao "energia" do catalogo (as mesmas do menu), relidas a cada minuto."""
    if time.time() - _energia["quando"] > 60 or _energia["dados"] is None:
        try:
            _energia["dados"] = json.loads(CATALOGO.read_text(encoding="utf-8-sig")).get("energia") or {}
        except Exception:
            _energia["dados"] = _energia["dados"] or {}
        _energia["quando"] = time.time()
    return _energia["dados"]


texto_custo = sabio.texto_custo  # "~1,4 Wh ≈ R$ 0,002" na tarifa do catalogo


def texto_gasto_mes() -> str:
    g = sabio.gasto_mes()
    return f"{g['tarefas']} tarefa(s), {texto_custo(g['wh'])}" if g["tarefas"] else "nenhuma tarefa registrada neste mês"


def estimativa(tarefa: str) -> str:
    t = (energia().get("tarefas") or {}).get(tarefa) or {}
    if t.get("texto"):
        return t["texto"]
    base = t.get("wh") or t.get("watts")
    return f"{texto_custo(base)} {t.get('unidade', '')}".strip() if base else ""


class _Tempo(ctypes.Structure):
    _fields_ = [("baixo", ctypes.c_ulong), ("alto", ctypes.c_ulong)]


_cpu = {"antes": None}


def carga_cpu() -> float | None:
    """Fracao do processador em uso desde a consulta anterior (GetSystemTimes, sem abrir processo)."""
    ocioso, nucleo, usuario = _Tempo(), _Tempo(), _Tempo()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(ocioso), ctypes.byref(nucleo), ctypes.byref(usuario)):
        return None
    valor = lambda t: (t.alto << 32) | t.baixo  # noqa: E731
    agora = (valor(ocioso), valor(nucleo) + valor(usuario))  # o tempo "nucleo" ja inclui o ocioso
    antes, _cpu["antes"] = _cpu["antes"], agora
    if not antes or agora[1] <= antes[1]:
        return None
    return max(0.0, min(1.0, 1 - (agora[0] - antes[0]) / (agora[1] - antes[1])))


def consumo_pc(gpu_w: float | None, cpu: float | None) -> int | None:
    """Mesmo modelo do medir-energia.ps1: placa medida + processador pela carga + placa-mae e discos, /0,88 da fonte."""
    if gpu_w is None or cpu is None:
        return None
    return round((gpu_w + 35 + 160 * cpu + 40) / 0.88)


def modelos_na_memoria(com_certeza: bool = False) -> list[dict]:
    """Os modelos que o servidor de modelos tem abertos, com o estado: "loading" (carregando), "loaded" (na placa)
    ou "sleeping" (parado ha mais de 15 min: o processo continua, mas a memoria de video ja foi devolvida; acorda
    no proximo pedido). Quem esta "unloaded" nao aparece. Sem resposta, a lista sai vazia; com_certeza levanta o erro,
    para "nao respondeu" nao ser lido como "nao ha modelo" (servidor fechado e lista vazia nos dois casos)."""
    if not com_certeza and not sabio.porta_aberta(sabio.LLM):
        return []
    try:
        dados = sabio.http_json(f"{sabio.LLM}/models", timeout=5).get("data", [])
    except Exception as erro:
        if com_certeza and not isinstance(getattr(erro, "reason", None), ConnectionRefusedError):
            raise
        return []
    saida = []
    for m in dados:
        valor = (m.get("status") or {}).get("value")
        if valor and valor != "unloaded":
            saida.append({"id": m["id"], "estado": valor})
    return saida


def na_placa(modelos: list[dict]) -> list[dict]:
    """So os que ocupam memoria de video agora: um modelo dormindo ja devolveu a dele."""
    return [m for m in modelos if m.get("estado") in ("loaded", "loading")]


def estado() -> dict:
    with ThreadPoolExecutor(len(SERVICOS)) as ex:
        ligados = dict(zip(SERVICOS, ex.map(lambda s: sabio.servidor_ok(s["teste"]), SERVICOS.values())))
    agora = time.time()
    for nome in [n for n in LIGANDO if ligados[n]]:
        del LIGANDO[nome]
    p = placa()
    pc_w = consumo_pc(p["watts"] if p else None, carga_cpu())
    e = energia()
    return {
        "contrato": contrato.VERSAO,
        "contrato_mudancas": contrato.mudancas(8),
        "papeis_rev": contrato.papeis_rev(),
        "servicos": ligados,
        "ligando": sorted(n for n, t in LIGANDO.items() if agora - t < ESPERA_LIGAR),
        "falhou": sorted(n for n, t in LIGANDO.items() if agora - t >= ESPERA_LIGAR),
        "placa": p,
        "memoria": memoria(),
        "motor": motor_em_uso(ligados["chat"]),
        "modelos": modelos_na_memoria() if ligados["chat"] else [],
        "modo_jogo": MODO_JOGO.exists(),
        "troca": troca_em_andamento(),
        "reservas_gpu": gpu_estado(fresco=False)["reservas"],
        "vigia": vigia_ligada(),
        "gasto_mes": texto_gasto_mes(),
        "gasto_mes_wh": round(sabio.gasto_mes()["wh"], 3),
        "pc_w": pc_w,
        "pc_custo_hora": texto_custo(pc_w) + " por hora" if pc_w else None,
        "energia": {"distribuidora": e.get("distribuidora", ""), "tarifa": f"R$ {float(e.get('tarifa_kwh') or 0):.2f}/kWh".replace(".", ","),
                    "tarifa_kwh": float(e.get("tarifa_kwh") or 0),
                    "estimativas": {t: estimativa(t) for t in ("chat", "biblioteca", "perguntar", "conselho", "comfyui", "pc-ligado",
                                                               "buscar", "rapida")},
                    # Gasto de cada modo de responder, em numero: a altura de cada degrau da "escada" do painel.
                    "wh_modos": {m: float(((e.get("tarefas") or {}).get(v["tarefa"]) or {}).get("wh") or 0)
                                 for m, v in tarefas.MODOS.items()}},
    }


def motor_em_uso(chat_ligado: bool) -> str | None:
    """O motor de IA do servidor de modelos, e a versao dele: e o que vai no campo motor do arquivo de uma prova. Com o chat
    ligado, quem diz e o proprio servidor: trocar o motor so vale na proxima partida, e ate la quem responde e o antigo."""
    if not chat_ligado:
        return medir.motor_em_uso()
    try:
        versao = re.match(r"b\d+", str(sabio.http_json(f"{sabio.LLM}/props", timeout=3).get("build_info")))
    except Exception:
        return None
    return f"llama.cpp {versao[0]}" if versao else None


def sugestoes(texto: str) -> dict:
    """O que usar para este pedido (sem IA), com o gasto de cada opcao, e se ja ha resposta guardada."""
    r = tarefas.sugerir(texto)
    gastos = energia().get("tarefas") or {}
    for s in r["sugestoes"]:
        s["gasto"] = estimativa(s["tarefa"])
        s["wh"] = float((gastos.get(s["tarefa"]) or {}).get("wh") or 0)
    guardada = HISTORICO.procurar(texto, "rapida") if texto.strip() else None
    r["guardada"] = tarefas.resumo(guardada) | {"quando_br": tarefas.quando_br(guardada["quando"])} if guardada else None
    r["parecidas"] = [p | {"quando_br": tarefas.quando_br(p["quando"])} for p in HISTORICO.parecidas(texto)] if texto.strip() else []
    return r


def pastas_conhecimento() -> list[Path]:
    pastas = [RAIZ / "conhecimento"]
    try:
        raiz_cofre = json.loads(CATALOGO.read_text(encoding="utf-8-sig")).get("cofre", {}).get("raiz")
        if raiz_cofre:
            pastas.append(Path(raiz_cofre) / "conhecimento")
    except Exception:
        pass
    return [p for p in pastas if p.is_dir()]


# ---------- Saude do cofre ----------
# Ideia do Project N.O.M.A.D. (painel de saude) e do kit da localaimaster (simulado mensal sem internet, 2026):
# o cofre so serve na hora do aperto se for conferido de tempos em tempos. As datas saem dos registros em logs\.
PASTA_LOGS = RAIZ / "logs"
ARQ_SIMULADOS = PASTA_LOGS / "simulados.csv"
ARQ_KIT = PASTA_LOGS / "kit-de-bolso.json"  # o ultimo kit de bolso montado (scripts\kit-de-bolso.ps1)
CUIDADOS = [
    {"id": "integridade", "nome": "Conferência dos arquivos", "padrao": "integridade-*.txt", "dias": 90,
     "como": "Menu, opção 16: confere pelo SHA256 se algum arquivo estragou com o tempo."},
    {"id": "novidades", "nome": "Novidades do catálogo", "padrao": "verificacao-*.txt", "dias": 30,
     "como": "Menu, opção 14 (com internet): vê se saíram versões novas dos modelos e das bibliotecas."},
    {"id": "sincronizar", "nome": "Sincronização", "padrao": "sincronizar-*.txt", "dias": 60,
     "como": "Menu, opção 15 (com internet): baixa o que mudou e confere cada arquivo."},
    {"id": "simulado", "nome": "Simulado sem internet", "padrao": None, "dias": 30,
     "como": "Desligue a internet e resolva a lista de tarefas: mostra se o cofre se vira sozinho."},
    {"id": "kit", "nome": "Kit de bolso", "padrao": "kit", "dias": 90,
     "como": "Menu, opção 20: atualiza o pen drive com as bibliotecas novas e confere cada arquivo. No iPhone, copie de novo a pasta Bibliotecas."},
]


def _ultima_data(padrao: str | None) -> date | None:
    if padrao == "kit":  # so conta kit num pen drive (ou cartao) que terminou sem erro; pasta de teste nao conta
        try:
            k = json.loads(ARQ_KIT.read_text(encoding="utf-8-sig"))
            return date.fromisoformat(str(k.get("montado_em") or "")[:10]) if k.get("ok") and k.get("removivel") else None
        except (OSError, ValueError, AttributeError):
            return None
    if padrao is None:  # o simulado fica no proprio registro, uma linha por simulado
        try:
            linhas = ARQ_SIMULADOS.read_text(encoding="utf-8").splitlines()[1:]
            return max(date.fromisoformat(l[:10]) for l in linhas if l.strip()) if linhas else None
        except (OSError, ValueError):
            return None
    datas = [date.fromisoformat(m.group(1)) for p in PASTA_LOGS.glob(padrao)
             if (m := re.search(r"(\d{4}-\d{2}-\d{2})", p.name))]
    return max(datas) if datas else None


def saude_do_cofre(hoje: date | None = None) -> dict:
    hoje = hoje or date.today()
    itens = []
    for c in CUIDADOS:
        ultima = _ultima_data(c["padrao"])
        dias = (hoje - ultima).days if ultima else None
        itens.append({"id": c["id"], "nome": c["nome"], "como": c["como"], "a_cada": c["dias"],
                      "ultima": ultima.isoformat() if ultima else None, "dias": dias,
                      "em_dia": dias is not None and dias <= c["dias"]})
    discos = []
    locais = [("SSD, o núcleo", RAIZ.anchor)]
    try:
        raiz_cofre = json.loads(CATALOGO.read_text(encoding="utf-8-sig")).get("cofre", {}).get("raiz")
        if raiz_cofre:
            locais.append(("HD, o cofre", raiz_cofre))
    except Exception:
        pass
    for nome, caminho in locais:
        try:
            u = shutil.disk_usage(caminho)
            discos.append({"nome": nome, "livre_gb": round(u.free / 1024 ** 3, 1), "total_gb": round(u.total / 1024 ** 3)})
        except OSError:
            pass
    return {"itens": itens, "discos": discos, "pendentes": [i["nome"] for i in itens if not i["em_dia"]]}


def registrar_simulado(feitos: list, total: int) -> dict:
    """Anota um simulado: quando, quantas tarefas deram certo e quais (so ids curtos, nada do que a pessoa digitou)."""
    ids = [re.sub(r"[^a-z0-9-]", "", str(x).lower())[:30] for x in feitos][:30]
    PASTA_LOGS.mkdir(parents=True, exist_ok=True)
    novo = not ARQ_SIMULADOS.exists()
    with ARQ_SIMULADOS.open("a", encoding="utf-8") as f:
        if novo:
            f.write("data;feitos;total;tarefas\n")
        f.write(f"{datetime.now().isoformat(timespec='seconds')};{len(ids)};{int(total)};{','.join(ids)}\n")
    return {"ok": True, "feitos": len(ids), "total": int(total)}


# ---------- Kit de bolso: montar pela Central ----------
def pen_drives() -> list[str]:
    """Letras dos discos removiveis prontos (pen drive, cartao SD)."""
    k = ctypes.windll.kernel32
    mascara = k.GetLogicalDrives()
    return [f"{chr(65 + i)}:" for i in range(26) if mascara >> i & 1 and k.GetDriveTypeW(f"{chr(65 + i)}:\\") == 2]


def kit_rodando() -> bool:
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "@(Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | Where-Object { $_.CommandLine -like '*kit-de-bolso.ps1*' }).Count"],
                       capture_output=True, text=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    return (r.stdout or "0").strip() not in ("", "0")


def montar_kit() -> dict:
    """Abre o kit-de-bolso.ps1 numa janela: ele mostra o plano e so copia depois do "s" (a ficha so pelo menu)."""
    drives = pen_drives()
    if not drives:
        return {"ok": False, "texto": "Ligue o pen drive (ou o cartão SD) e tente de novo."}
    if len(drives) > 1:
        return {"ok": False, "texto": f"Há {len(drives)} pen drives ligados ({', '.join(drives)}): deixe só o do kit, ou use o menu (opção 20)."}
    if kit_rodando():
        return {"ok": False, "texto": "Já há um kit sendo montado: espere ele terminar."}
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-NoExit", "-File", str(SCRIPTS / "kit-de-bolso.ps1")],
                     cwd=str(SCRIPTS), creationflags=subprocess.CREATE_NEW_CONSOLE)
    return {"ok": True, "texto": f"Abri uma janela com o plano para o pen drive {drives[0]}: confira o que cabe e responda s para copiar."}


# ---------- Modelos: quem faz o que (papeis) ----------
# Atualizar um modelo e trocar o modelo de um papel (catalogo\papeis.json). A troca baixa, confere e testa o modelo
# novo num processo a parte (trocar-modelo.ps1, janela minimizada) e grava o andamento, que a ilha mostra.
ARQ_TROCA = PASTA_LOGS / "troca-de-modelo.json"
ID_PAPEL = re.compile(r"^[a-z0-9-]{1,40}$")
ID_MODELO = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def onde_cabe(gb, motor: str, p: dict | None, m: dict | None) -> str:
    """placa (inteiro na placa de video, rapido), ram (placa e RAM, mais lento), grande (trava o PC) ou processador."""
    if motor not in ("llama.cpp", "comfyui") or not gb:
        return "processador"
    vram = float((p or {}).get("vram_total_gb") or 0)
    ram = float((m or {}).get("ram_total_gb") or 0)
    if vram and float(gb) <= vram - 1.5:
        return "placa"
    if float(gb) <= vram + ram - 8:
        return "ram"
    return "grande"


def troca_em_andamento() -> dict | None:
    """A troca que o trocar-modelo.ps1 esta fazendo, ou a ultima, ate 2 min depois de acabar (para a ilha)."""
    try:
        t = json.loads(ARQ_TROCA.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    t["rodando"] = not t.get("fim") and processo_vivo(int(t.get("pid") or 0), "powershell.exe")
    if not t["rodando"] and not t.get("fim"):
        t["fim"] = "interrompida"  # a janela fechou no meio: nada foi trocado
    try:
        idade = time.time() - datetime.fromisoformat(str(t.get("quando"))).timestamp()
    except ValueError:
        idade = 1e9
    return t if t["rodando"] or idade < 120 else None


def papeis_painel() -> dict:
    p, m = placa(), memoria()
    lista = papeis.listar()
    ordem = {"placa": 0, "processador": 0, "ram": 1, "grande": 2}
    for item in lista:
        for alvo in [item["modelo"], item["anterior"], *item["candidatos"]]:
            if alvo:
                alvo["cabe"] = onde_cabe(alvo.get("tamanho_gb"), item["motor"], p, m)
        # Os que fazem sentido primeiro: cabe na placa, depois os que usam a RAM; os grandes demais por ultimo.
        item["candidatos"].sort(key=lambda c: (ordem.get(c["cabe"], 1), not c["baixado"], str(c["nome"]).lower()))
    return {"papeis": lista, "troca": troca_em_andamento(), "modo_jogo": MODO_JOGO.exists(),
            "placa_gb": (p or {}).get("vram_total_gb"), "ram_gb": (m or {}).get("ram_total_gb")}


def trocar_modelo(papel: str, modelo: str, testar: bool = True) -> dict:
    """Comeca a troca numa janela minimizada: baixa se faltar, confere, testa e so entao troca."""
    t = troca_em_andamento()
    if t and t.get("rodando"):
        return {"ok": False, "texto": "Já há uma troca em andamento: espere ela terminar."}
    item = next((i for i in papeis.listar() if i["id"] == papel), None)
    if not item:
        return {"ok": False, "texto": "Papel desconhecido."}
    if item["troca"] == "manual":
        return {"ok": False, "texto": f"{item['nome']}: a troca é manual (veja o guia, seção Modelos)."}
    if modelo not in {c["id"] for c in item["candidatos"]}:
        return {"ok": False, "texto": "Esse modelo não serve para este papel."}
    if testar and MODO_JOGO.exists():
        return {"ok": False, "texto": "Modo jogo ligado: o teste usa a placa de vídeo. Saia do modo jogo ou troque sem testar."}
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 7  # SW_SHOWMINNOACTIVE: o andamento aparece na ilha; a janela fica para quem quiser ver
    args = ["-Papel", papel, "-Para", modelo, "-Sim"] + ([] if testar else ["-SemTeste"])
    proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPTS / "trocar-modelo.ps1"), *args],
                            cwd=str(SCRIPTS), creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=info)
    PASTA_LOGS.mkdir(parents=True, exist_ok=True)
    ARQ_TROCA.write_text(json.dumps({"papel": papel, "para": modelo, "etapa": "comecando", "texto": f"Preparando a troca de {item['nome']}",
                                     "passo": 0, "passos": 4, "fim": "", "pid": proc.pid,
                                     "quando": datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "texto": f"Trocando {item['nome']}: acompanhe na ilha, no topo."}


def _anotar_troca(papel: str, acao: str, texto: str) -> None:
    """Voltar e manter tambem vao para a ilha: assim ela nunca fica mostrando uma troca que ja foi desfeita."""
    try:
        PASTA_LOGS.mkdir(parents=True, exist_ok=True)
        ARQ_TROCA.write_text(json.dumps({"papel": papel, "para": "", "etapa": "pronto", "acao": acao, "texto": texto, "passo": 4,
                                         "passos": 4, "fim": "ok", "pid": 0, "quando": datetime.now().isoformat(timespec="seconds")},
                                        ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def voltar_modelo(papel: str) -> dict:
    try:
        p = papeis.voltar(papel)
    except (ValueError, RuntimeError) as erro:
        return {"ok": False, "texto": str(erro)}
    _anotar_troca(papel, "voltou", f"{p.get('nome') or papel} voltou para o {p['modelo']}")
    return {"ok": True, "texto": f"{p.get('nome') or papel} voltou para o {p['modelo']}. O outro ficou guardado."}


def manter_modelo(papel: str) -> dict:
    """Fica com o novo: o trocar-modelo.ps1 tira o anterior da volta e, sem uso, guarda os arquivos para apagar."""
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPTS / "trocar-modelo.ps1"),
                        "-Papel", papel, "-Manter"], capture_output=True, encoding="utf-8", errors="replace", timeout=600,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    linhas = [re.sub(r"^\[(ok|!)\]\s*", "", l.strip()) for l in (r.stdout or "").splitlines() if l.strip()]
    if r.returncode != 0:
        return {"ok": False, "texto": linhas[-1] if linhas else "Não deu para manter o modelo novo."}
    _anotar_troca(papel, "manteve", f"{next((p['nome'] for p in papeis.listar() if p['id'] == papel), papel)}: ficou o modelo novo")
    return {"ok": True, "texto": " ".join(linhas[-2:]) or "Pronto."}


def acervo() -> dict:
    """Bibliotecas do catalogo: o que cada uma tem, onde esta (SSD ou HD) e o link quando a biblioteca esta ligada."""
    try:
        itens = json.loads(CATALOGO.read_text(encoding="utf-8-sig")).get("conhecimento") or []
    except Exception:
        itens = []
    arquivos = sorted(z.name for pasta in pastas_conhecimento() for z in pasta.glob("*.zim"))
    ligada = sabio.servidor_ok(f"{sabio.KIWIX}/")
    saida = []
    for i in itens:
        padrao = re.compile(re.escape(i.get("prefixo", "")) + r"_\d{4}-\d{2}[a-z]?\.zim$")
        achados = [a for a in arquivos if padrao.match(a)]
        livro = achados[-1][:-4] if achados else None
        saida.append({"id": i.get("id"), "nome": i.get("nome"), "uso": i.get("uso", ""), "tamanho_gb": i.get("tamanho_gb"),
                      "local": i.get("local"), "observar": i.get("status") == "observar", "baixada": bool(livro),
                      "versao": livro.rsplit("_", 1)[-1] if livro else None,
                      "link": f"{sabio.KIWIX}/content/{livro}" if livro and ligada else None})
    return {"ligada": ligada, "bibliotecas": saida}


def painel_energia() -> dict:
    """Gasto do mes por tarefa e dos ultimos 6 meses, para o painel de energia."""
    por_tarefa = [t | {"nome": NOMES_TAREFA.get(t["tarefa"], t["tarefa"]), "custo": texto_custo(t["wh"])} for t in sabio.gasto_por_tarefa()]
    meses = [m | {"custo": texto_custo(m["wh"])} for m in sabio.gasto_meses()]
    e = energia()
    pc_parado = float(e.get("pc_parado_w") or 114)
    return {"por_tarefa": por_tarefa, "meses": meses, "tarifa_detalhe": e.get("tarifa_detalhe", ""),
            "distribuidora": e.get("distribuidora", ""), "tarifa_kwh": float(e.get("tarifa_kwh") or 0),
            "pc_parado_w": pc_parado, "pc_parado_dia": texto_custo(pc_parado * 24), "pc_parado_mes": texto_custo(pc_parado * 24 * 30)}


def ligar(nome: str, quem: str = "") -> dict:
    s = SERVICOS[nome]
    if MODO_JOGO.exists():
        return {"ok": False, "codigo": "MODO_JOGO", "texto": "modo jogo ligado: saia dele para ligar as IAs"}
    if sabio.servidor_ok(s["teste"]):
        return {"ok": True, "texto": "ja estava ligado"}
    if time.time() - LIGANDO.get(nome, 0) < ESPERA_LIGAR:
        return {"ok": True, "texto": "ja esta ligando"}
    # O ComfyUI parado nao pesa na placa: a reserva dele entra quando ha trabalho na fila (_vigiar_comfyui).
    LIGADO_POR[nome] = quem or "painel"
    # Janela propria e minimizada, como no menu: fechar a Central nao derruba o servico.
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 7  # SW_SHOWMINNOACTIVE
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPTS / s["script"]), *s["args"]],
                     cwd=str(SCRIPTS), creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=info)
    LIGANDO[nome] = time.time()
    return {"ok": True, "texto": "ligando"}


def desligar(nome: str, quem: str = "", forcar: bool = False) -> dict:
    """Fecha um servico so (parar-tudo.ps1 -Porta). Quem nao ligou nao desliga, a menos que force."""
    s = SERVICOS[nome]
    if not sabio.servidor_ok(s["teste"]):
        LIGANDO.pop(nome, None)
        LIGADO_POR.pop(nome, None)
        return {"ok": True, "texto": "ja estava desligado"}
    dono = LIGADO_POR.get(nome)
    if not forcar and dono != (quem or "painel"):
        return {"ok": False, "codigo": "NAO_E_SEU",
                "texto": f"{s['nome']} foi ligado por outro ({dono or 'fora da Central'}): só quem ligou desliga."}
    porta = urllib.parse.urlparse(s["teste"]).port
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPTS / "parar-tudo.ps1"),
                        "-Porta", str(porta)], capture_output=True, text=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
    LIGANDO.pop(nome, None)
    LIGADO_POR.pop(nome, None)
    _placa["quando"] = 0.0
    fechou = not sabio.servidor_ok(s["teste"])
    return {"ok": fechou, "texto": f"{s['nome']} desligado" if fechou else (r.stdout or r.stderr).strip()[-300:]}


def parar_tudo() -> dict:
    # A Central continua aberta (ela e o uv que a iniciou ficam de fora).
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPTS / "parar-tudo.ps1"),
                        "-Manter", f"{os.getpid()},{os.getppid()}"],
                       capture_output=True, text=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
    LIGANDO.clear()
    LIGADO_POR.clear()
    _placa["quando"] = 0.0
    return {"ok": r.returncode == 0, "texto": (r.stdout or r.stderr).strip()[-600:]}


def garantir_ligados(nomes: list[str], avisar) -> None:
    """Liga o que faltar e espera responder (os modelos do HD demoram mais)."""
    for n in nomes:
        if not sabio.servidor_ok(SERVICOS[n]["teste"]):
            avisar(f"Ligando {SERVICOS[n]['nome']}...")
            ligar(n)
    prazo = time.time() + 240
    while not all(sabio.servidor_ok(SERVICOS[n]["teste"]) for n in nomes):
        if time.time() > prazo:
            raise RuntimeError("O chat ou a biblioteca nao ligou em 4 minutos. Use o menu (opcoes 2 e 3) para ver o erro.")
        time.sleep(2)


def modo_jogo(ligar_modo: bool) -> dict:
    """Liga: fecha tudo pelo modo-jogo.ps1 (poupando a Central so ate responder; depois ela fecha tambem).
    Desliga: as IAs voltam a abrir."""
    args = ["-Ligar", "-Manter", f"{os.getpid()},{os.getppid()}"] if ligar_modo else ["-Sair"]
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPTS / "modo-jogo.ps1"), *args],
                       capture_output=True, text=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
    LIGANDO.clear()
    _placa["quando"] = 0.0
    return {"ok": r.returncode == 0, "ligado": MODO_JOGO.exists(), "texto": (r.stdout or r.stderr).strip()[-600:]}


PID_VIGIA = RAIZ / "logs" / "vigia-desligar.pid"  # escrito pelo desligar-ao-terminar.ps1 enquanto vigia


def processo_vivo(pid: int, programa: str | None = None) -> bool:
    """Pergunta ao Windows se o processo existe (os.kill no Windows mataria o processo em vez de testar) e,
    com `programa`, se ele e esse executavel: um PID velho pode ter sido reaproveitado por outro programa."""
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        codigo = ctypes.c_ulong()
        if not (k.GetExitCodeProcess(h, ctypes.byref(codigo)) and codigo.value == 259):  # STILL_ACTIVE
            return False
        if programa:
            nome = ctypes.create_unicode_buffer(1024)
            tamanho = ctypes.c_ulong(1024)
            if not k.QueryFullProcessImageNameW(h, 0, nome, ctypes.byref(tamanho)):
                return False
            return Path(nome.value).name.lower() == programa.lower()
        return True
    finally:
        k.CloseHandle(h)


def vigia_ligada() -> bool:
    try:
        return processo_vivo(int(PID_VIGIA.read_text(encoding="utf-8-sig").split()[0]), "powershell.exe")
    except (OSError, ValueError, IndexError):
        return False


def vigia(ligar_vigia: bool) -> dict:
    """Liga a vigia de desligar numa janela minimizada (como os servicos) ou para ela."""
    script = str(SCRIPTS / "desligar-ao-terminar.ps1")
    if ligar_vigia:
        if vigia_ligada():
            return {"ok": True, "texto": "a vigia já estava ligada"}
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 7  # SW_SHOWMINNOACTIVE
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
                         cwd=str(SCRIPTS), creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=info)
        prazo = time.time() + 15
        while not vigia_ligada() and time.time() < prazo:
            time.sleep(0.5)
        return {"ok": vigia_ligada(), "texto": "vigia ligada" if vigia_ligada() else "a vigia não abriu: use o menu, opção 19"}
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, "-Parar"],
                       capture_output=True, text=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
    return {"ok": not vigia_ligada(), "texto": "vigia parada" if not vigia_ligada() else (r.stdout or r.stderr).strip()[-300:]}


ESPERA_SAIR_S = 20  # o servidor de modelos da 10 s para o modelo fechar sozinho e depois o encerra


TENTE_DE_NOVO_S = 30  # o tente_em_s de todo OCUPADO: nao ha como saber quando um modelo termina de responder


def _ainda_na_placa(modelo: str) -> bool:
    """Sem conseguir ler o servidor de modelos, vale que ainda esta: dizer que saiu faria quem pediu comecar com a placa cheia."""
    try:
        return modelo in {m["id"] for m in na_placa(modelos_na_memoria(com_certeza=True))}
    except Exception:
        return True


def descarregar(modelo: str) -> dict:
    """Tira um modelo da memoria e so responde depois que ele saiu. Aceita o id do modelo ou o nome de um papel."""
    if modelo in {p["id"] for p in papeis.ler()}:
        modelo = papeis.modelo(modelo)
    if not _ainda_na_placa(modelo):
        return {"ok": True, "texto": f"{modelo} já estava fora da memória"}
    prazo = time.time() + ESPERA_SAIR_S
    try:
        sabio.http_json(f"{sabio.LLM}/models/unload", {"model": modelo}, timeout=15)
    except Exception:
        pass  # inclusive o 400 de quem saiu sozinho entre a conferencia e o pedido: quem diz se saiu e a volta abaixo
    while _ainda_na_placa(modelo):
        if time.time() >= prazo:
            return {"ok": False, "codigo": "OCUPADO", "tente_em_s": TENTE_DE_NOVO_S,
                    "texto": f"Não deu para confirmar que {modelo} saiu da memória. Tente de novo em instantes."}
        time.sleep(0.2)
    _placa["quando"] = 0.0
    return {"ok": True, "texto": f"{modelo} descarregado"}


# ---------- Modelos para outros programas (contrato) ----------
LICENCAS_LIVRES = {"apache-2.0": "sim, com o texto da licença e os avisos", "mit": "sim, com o aviso de copyright"}


def servidor_de_modelos() -> tuple[dict[str, str], dict[str, str]] | None:
    """O que o servidor de modelos serve agora: ({nome de papel: id do modelo}, {id do modelo: estado}).
    None com o chat desligado."""
    try:
        dados = sabio.http_json(f"{sabio.LLM}/models", timeout=5).get("data", [])
    except Exception:
        return None
    return ({a: m["id"] for m in dados for a in m.get("aliases") or []},
            {m["id"]: (m.get("status") or {}).get("value") or "unloaded" for m in dados})


def apelidos() -> dict[str, str] | None:
    """Nome de papel -> id do modelo que responde por ele no servidor de modelos agora. None com o chat desligado."""
    s = servidor_de_modelos()
    return None if s is None else s[0]


_quantizacao = lista_unica.quantizacao


def chaves_validas() -> set[str]:
    """As chaves que o servidor de modelos aceita: a principal e a do Estudio."""
    chaves = {sabio.chave_api()}
    try:
        chaves.add(CHAVE_ESTUDIO.read_text(encoding="utf-8-sig").splitlines()[0].strip())
    except (OSError, IndexError):
        pass
    return {c for c in chaves if c and not c.startswith("#")}


def _arquivos(ident: str, estado_modelos: dict) -> dict:
    return ((estado_modelos.get(ident) or {}).get("arquivos") or {}) if isinstance(estado_modelos.get(ident), dict) else {}


def _principal(arquivos: dict) -> str:
    nomes = [Path(a).name for a in arquivos]
    # A parte de imagem e a cabeca MTP nao sao o arquivo principal (o nome varia: "mmproj-F16", "...-it-mmproj").
    return next((n for n in nomes if "mmproj" not in n.lower() and not n.lower().startswith("mtp-")), nomes[0] if nomes else "")


def _medida_na_placa(md: dict) -> dict:
    """A medida na placa de um modelo: a feita pelo servidor de modelos ("placa") ou, num candidato que ainda nao
    ocupa papel, a feita num servidor proprio com os mesmos ajustes ("proprio.padrao")."""
    return (md or {}).get("placa") or ((md or {}).get("proprio") or {}).get("padrao") or {}


def _capacidades(ident: str, cat: dict, est: dict, med: dict, estados: dict[str, str]) -> dict:
    m, arqs, md = cat.get(ident) or {}, _arquivos(ident, est), med.get(ident) or {}
    na_placa_medida = _medida_na_placa(md)
    de_busca = m.get("tipo") in ("embeddings", "reranker")
    prova = (md.get("qualidade") or {}).get("ferramentas") or {}
    principal = _principal(arqs)
    return {
        "id": ident, "nome": m.get("nome") or ident, "parametros": m.get("parametros"), "quantizacao": _quantizacao(principal),
        "formato": principal.rsplit(".", 1)[-1] if "." in principal else None,
        "bytes": sum(int(a.get("tamanho") or 0) for a in arqs.values()) or None, "licenca": m.get("licenca"),
        "contexto": m.get("contexto"),
        # Ferramentas: o resultado da prova de medir.py (5 pedidos de edicao); None = ainda nao medido.
        "ferramentas": False if de_busca else (prova["acertos"] >= prova["total"] - 1 if prova else None),
        "ferramentas_em_paralelo": None if de_busca or not prova else bool(prova.get("paralelo")),
        "imagem": m.get("visao") is not False and any("mmproj" in Path(a).name.lower() for a in arqs),
        "dimensao": na_placa_medida.get("dimensao") or (md.get("busca") or {}).get("dimensao"),
        "vram_mb": na_placa_medida.get("vram_mb"), "medido_em": na_placa_medida.get("quando"),
        # estado no servidor de modelos: unloaded, loading, loaded ou sleeping; None se ele nao serve este modelo.
        "estado": estados.get(ident), "carregado": estados.get(ident) == "loaded",
    }


def modelos_do_contrato(todos: bool = False) -> dict:
    """O que ha por tras de cada papel, sem nada pessoal: GET /api/modelos."""
    cat, est = papeis.catalogo(), papeis._json(papeis.ESTADO).get("modelos") or {}
    med = medir.ler_medidas().get("modelos") or {}
    servidor = servidor_de_modelos()
    servindo, estados = servidor if servidor is not None else (None, {})
    saida = []
    for p in contrato.papeis_do_contrato(todos):
        ident = str(p.get("modelo") or papeis.PADRAO.get(p["id"], ""))
        if todos and p.get("motor") != "llama.cpp":
            continue
        atual = (servindo or {}).get(p["id"])
        saida.append({"papel": p["id"], "uso": p.get("uso") or "", "trocado_em": p.get("trocado_em") or "",
                      "rota": contrato.ROTA_DO_PAPEL.get((cat.get(ident) or {}).get("tipo"), "/v1/chat/completions"),
                      "modelo": _capacidades(ident, cat, est, med, estados),
                      "servindo": atual, "apelido_em_dia": None if servindo is None else atual == ident})
    # Modelos em teste: baixados, fora dos papeis do contrato, servidos pelo id para quem quiser medi-los ("teste": true no catalogo).
    feitos = papeis.baixados()
    em_teste = [_capacidades(i, cat, est, med, estados) for i, m in cat.items()
                if m.get("teste") is True and m.get("motor") == "llama.cpp" and i in feitos]
    # E os jeitos em teste: o mesmo modelo, de outro jeito, com id proprio ("jeitos_em_teste" no catalogo).
    em_teste += [_capacidades_do_jeito(i, j, cat, est, med, estados) for i, j in papeis.jeitos_em_teste().items() if j["de"] in feitos]
    return {"contrato": contrato.VERSAO, "papeis_rev": contrato.papeis_rev(), "chat_ligado": servindo is not None, "papeis": saida,
            "em_teste": em_teste}


def _capacidades_do_jeito(ident: str, j: dict, cat: dict, est: dict, med: dict, estados: dict[str, str]) -> dict:
    """Um jeito em teste: o que o modelo e, mais como ele roda neste id. vram_mb, medido_em e inteiro sao a medida do proprio jeito
    (medir.py ID), nunca a do modelo: em 31/12/2026 o E2B ocupava 3.005 MB inteiro e 2.662 como numa placa de 4 GB."""
    base = _capacidades(j["de"], cat, est, med, estados)
    medida = ((med.get(j["de"]) or {}).get("jeitos") or {}).get(ident) or {}
    limite, ocupado = j["limite_vram_mb"], j["ocupado_mb"]
    como = "só no processador" if j["jeito"] == "processador" else f"como numa placa de {limite // 1024} GB" if limite else "na placa"
    if ocupado:
        como += f" com {ocupado:,} MB ocupados por outro programa".replace(",", ".")
    return base | {"id": ident, "nome": f"{base['nome']}: {como}", "contexto": j["contexto"],
                   "vram_mb": medida.get("vram_mb"), "medido_em": medida.get("quando"), "inteiro": medida.get("inteiro"),
                   "estado": estados.get(ident), "carregado": estados.get(ident) == "loaded",
                   "variante_de": j["de"], "jeito": j["jeito"], "limite_vram_mb": limite, "ocupado_mb": ocupado}


def fichas() -> dict:
    """A ficha de cada modelo baixado: licenca, origem, SHA-256, tamanho e as medidas. GET /api/fichas."""
    cat, estado_cofre = papeis.catalogo(), papeis._json(papeis.ESTADO)
    est, med = estado_cofre.get("modelos") or {}, medir.ler_medidas()
    usados: dict[str, list[str]] = {}
    for p in papeis.ler():
        usados.setdefault(str(p.get("modelo")), []).append(p["id"])
    lista = []
    for ident in sorted(papeis.baixados()):
        m, arqs = cat.get(ident) or {}, _arquivos(ident, est)
        if not m:
            continue
        revisao = (est.get(ident) or {}).get("repo_sha") or "main"
        lista.append({
            "id": ident, "nome": m.get("nome"), "tipo": m.get("tipo"), "parametros": m.get("parametros"), "motor": m.get("motor"),
            "papeis": usados.get(ident, []), "contexto": m.get("contexto"), "licenca": m.get("licenca"),
            "redistribuir": LICENCAS_LIVRES.get(str(m.get("licenca")), "não assumir: termos próprios, leia a licença"),
            "origem": f"https://huggingface.co/{m.get('origem')}", "repositorio": f"https://huggingface.co/{m.get('repo')}",
            "revisao": revisao, "bytes": sum(int(a.get("tamanho") or 0) for a in arqs.values()),
            "arquivos": [{"caminho": n, "bytes": a.get("tamanho"), "sha256": a.get("sha256"), "quantizacao": _quantizacao(Path(n).name),
                          "url": f"https://huggingface.co/{m.get('repo')}/resolve/{revisao}/{n}"} for n, a in arqs.items()],
            "medidas": (med.get("modelos") or {}).get(ident),
        })
    return {"contrato": contrato.VERSAO, "maquina": med.get("maquina"), "motor": med.get("motor"),
            "aviso": "A leitura das licenças não é parecer jurídico. Medidas: uma rodada cada.", "modelos": lista}


def medir_papel(papel: str, modelo: str) -> tuple[int, dict]:
    """Medida de menos de um minuto pelo servidor de modelos ja ligado: POST /api/medir. Devolve (status, corpo)."""
    if papel:
        if papel not in {p["id"] for p in papeis.ler()}:
            return 404, {"erro": f"papel desconhecido: {papel}", "codigo": "NAO_ENCONTRADO"}
        modelo = papeis.modelo(papel)
    # Um jeito em teste e medido pelo id dele; o que ele e (de conversa ou de busca) vem do modelo de que ele e um jeito.
    jeito = papeis.jeitos_em_teste().get(modelo)
    de = jeito["de"] if jeito else modelo
    m = papeis.catalogo().get(de)
    if not m or de not in papeis.baixados():
        return 404, {"erro": f"modelo desconhecido ou não baixado: {modelo}", "codigo": "NAO_ENCONTRADO"}
    if m.get("motor") != "llama.cpp":
        return 400, {"erro": f"{modelo} não roda no servidor de modelos (motor {m.get('motor')})", "codigo": "CAMPO_INVALIDO"}
    if MODO_JOGO.exists():
        return 409, {"erro": "Modo jogo ligado: a placa está reservada para o jogo.", "codigo": "MODO_JOGO"}
    servidor = servidor_de_modelos()
    if servidor is None:
        return 409, {"erro": "O servidor de modelos está desligado: ligue com /api/ligar {servico: chat}.", "codigo": "SERVICO_DESLIGADO"}
    if modelo not in servidor[1]:
        porque = ("ele abriu com a placa em uso, e não deu para imitar uma menor. Desligue e ligue o chat com a placa livre" if jeito
                  else "ele está baixado, mas fora dos papéis e sem a marca de teste")
        return 409, {"erro": f"O servidor de modelos não serve {modelo}: {porque}.", "codigo": "NAO_SERVIDO"}
    if not TRAVA_PERGUNTA.acquire(blocking=False):
        return 409, {"erro": "Outra pergunta ou medida está em andamento.", "codigo": "OCUPADO", "tente_em_s": 30}
    try:
        r = medir.rapida(modelo, m.get("tipo"))
    finally:
        TRAVA_PERGUNTA.release()
        _placa["quando"] = 0.0
    if r.get("watts"):
        sabio.registrar_gasto("medir", r["segundos"], r["watts"])
    return 200, {"papel": papel or None} | r


# ---------- Reserva de GPU (Cofre e Studio) ----------
# Quem vai usar a placa pede antes: POST /api/gpu/reservar {quem, vram_mb, prioridade, descarregar?, motivo, segundos?}.
# Disponivel = total - folga - max(em uso, soma das reservas): quem reservou e ja carregou nao conta duas vezes.
# Prioridade (a escala esta no contrato.py): 0 a 2 so usa o que esta livre; 3 a 7 pode tirar da memoria os modelos
# parados do llama-server e o que o ComfyUI parado guarda (voltam sozinhos no proximo uso), mas espera se um modelo
# estiver respondendo; 8 a 10 tira mesmo assim. "descarregar": false vale como 0 a 2. Antes de tirar qualquer coisa a
# Central confere se tirar resolveria: pedido que nao vai caber e negado sem mexer em nada. Uma reserva nunca derruba
# outra. O modo jogo nega todas. Cada reserva vence sozinha (padrao 10 min, maximo 2 h).
RESERVAS: dict[str, dict] = {}
TRAVA_RESERVAS = threading.Lock()
RESERVA_PADRAO_S, RESERVA_MAX_S = 600, 7200
FOLGA_VRAM_MB = 512
PRIORIDADE_DESCARREGA = 3  # 0 a 10; abaixo disso a reserva so usa o que ja esta livre
PRIORIDADE_URGENTE = 8     # daqui para cima descarrega mesmo com um modelo respondendo
COMFYUI = "http://127.0.0.1:8188"
RESERVA_COMFYUI_MB = 8192
_comfyui = {"token": ""}   # a reserva que a Central mantem enquanto o ComfyUI tem trabalho na fila


def _reservas_vivas() -> list[dict]:
    agora = time.time()
    for t in [t for t, r in RESERVAS.items() if r["expira"] <= agora]:
        del RESERVAS[t]
    return list(RESERVAS.values())


def _publica(r: dict) -> dict:
    # Hora local com o fuso (ex.: 2026-12-23T01:10:00-03:00): quem le de outro programa nao precisa adivinhar.
    return {k: r[k] for k in ("quem", "vram_mb", "prioridade", "motivo")} | {
        "expira_em": datetime.fromtimestamp(r["expira"]).astimezone().isoformat(timespec="seconds")}


def gpu_estado(fresco: bool = True) -> dict:
    if fresco:
        _placa["quando"] = 0.0
    p = placa()
    with TRAVA_RESERVAS:
        vivas = _reservas_vivas()
    reservado = sum(r["vram_mb"] for r in vivas)
    if not p:
        return {"placa": False, "disponivel_mb": 0, "reservas": [_publica(r) for r in vivas], "reservado_mb": reservado,
                "modo_jogo": MODO_JOGO.exists()}
    total, usada = int(p["vram_total_gb"] * 1024), int(p["vram_usada_gb"] * 1024)
    return {"placa": True, "total_mb": total, "usada_mb": usada, "livre_mb": total - usada, "reservado_mb": reservado,
            "disponivel_mb": max(0, total - FOLGA_VRAM_MB - max(usada, reservado)), "modo_jogo": MODO_JOGO.exists(),
            "reservas": [_publica(r) for r in vivas]}


JANELA_DE_USO_S = 2.0  # quem atendeu um pedido nesse intervalo esta no meio de uma tarefa em passos


def _amostra_de_uso() -> dict[str, tuple[bool, tuple]]:
    """Por modelo carregado: (respondendo agora?, a ultima tarefa atendida por cada slot)."""
    amostra = {}
    for m in modelos_na_memoria():
        if m.get("estado") == "loading":  # ainda sem slots, mas alguem o chamou e espera a resposta
            amostra[m["id"]] = (True, ())
        if m.get("estado") != "loaded":  # perguntar pelos slots de um modelo dormindo (ou fora da memoria) o acordaria
            continue
        try:
            slots = [s for s in sabio.http_json(f"{sabio.LLM}/slots?model={urllib.parse.quote(m['id'])}", timeout=5)
                     if isinstance(s, dict)]
        except Exception:
            continue
        amostra[m["id"]] = (any(s.get("is_processing") for s in slots), tuple((s.get("id"), s.get("id_task")) for s in slots))
    return amostra


def _respondendo(modelo: str) -> bool:
    """Este modelo esta respondendo neste instante? Conferido logo antes de tira-lo da memoria: tirar um modelo no
    meio de um pedido derruba o pedido de quem o fez (erro 500 no servidor de modelos)."""
    return _amostra_de_uso().get(modelo, (False, ()))[0]


def _ocupado(so: set[str] | None = None, janela: float = JANELA_DE_USO_S) -> bool:
    """Algum modelo do chat (ou so destes) esta em uso? Vale a Central no meio de uma pergunta, um modelo respondendo agora e um
    modelo que atendeu outro pedido durante a janela de observacao: um agente fica um instante parado entre um passo
    e o seguinte, e tirar o modelo nessa hora quebraria a tarefa no meio."""
    if TRAVA_PERGUNTA.locked():
        return True
    amostra = lambda: {m: uso for m, uso in _amostra_de_uso().items() if so is None or m in so}  # noqa: E731
    antes = amostra()
    if any(respondendo for respondendo, _ in antes.values()):
        return True
    if not antes or janela <= 0:
        return False
    time.sleep(janela)
    depois = amostra()
    return any(respondendo or tarefas_vistas != antes.get(modelo, (False, tarefas_vistas))[1]
               for modelo, (respondendo, tarefas_vistas) in depois.items())


def _liberavel_mb(modelos: list[dict]) -> int:
    """Teto do que tirar estes modelos da memoria devolveria: o medido (catalogo\\medidas.json) com folga, ou o
    tamanho do arquivo com folga maior. De proposito generoso: so serve para nao descarregar a toa."""
    cat, med, em_teste = papeis.catalogo(), medir.ler_medidas().get("modelos") or {}, papeis.jeitos_em_teste()
    total = 0
    for m in modelos:
        j = em_teste.get(m["id"])
        if j and j["jeito"] == "processador":
            continue
        if j:  # a medida do proprio jeito; sem ela, o que a placa imitada deixa para o modelo
            medido = (((med.get(j["de"]) or {}).get("jeitos") or {}).get(m["id"]) or {}).get("vram_mb") \
                or (j["limite_vram_mb"] - medir.FOLGA_DE_PLACA_IMITADA_MB - (j["ocupado_mb"] or 0) if j["limite_vram_mb"]
                    else _medida_na_placa(med.get(j["de"])).get("vram_mb"))
        else:
            medido = _medida_na_placa(med.get(m["id"])).get("vram_mb")
        total += int(medido * 1.15) if medido else int(float((cat.get(m["id"]) or {}).get("tamanho_gb") or 4) * 1024 * 1.4)
    return total


def comfyui_fila() -> int | None:
    """Trabalhos rodando ou esperando no ComfyUI; None com ele desligado."""
    if not sabio.porta_aberta(COMFYUI):
        return None
    try:
        f = sabio.http_json(f"{COMFYUI}/queue", timeout=3)
        return len(f.get("queue_running") or []) + len(f.get("queue_pending") or [])
    except Exception:
        return None


def comfyui_guardado_mb() -> int:
    """Memoria de video que o ComfyUI segura (modelos que ficaram carregados depois de gerar)."""
    if not sabio.porta_aberta(COMFYUI):
        return 0
    try:
        d = (sabio.http_json(f"{COMFYUI}/system_stats", timeout=3).get("devices") or [{}])[0]
        return int((d.get("torch_vram_total") or 0) / 2**20)
    except Exception:
        return 0


def comfyui_liberar() -> bool:
    try:
        sabio.http_json(f"{COMFYUI}/free", {"unload_models": True, "free_memory": True}, timeout=30)
    except ValueError:
        pass  # o ComfyUI responde sem corpo JSON: o pedido foi aceito
    except Exception:
        return False
    _placa["quando"] = 0.0
    return True


def _tente_em_s(vram_mb: int, total_mb: int) -> int | None:
    """Segundos ate vencerem reservas bastantes para o pedido caber; None quando nao sao as reservas que seguram."""
    agora = time.time()
    with TRAVA_RESERVAS:
        vivas = sorted(_reservas_vivas(), key=lambda r: r["expira"])
    resto = sum(r["vram_mb"] for r in vivas)
    if total_mb - FOLGA_VRAM_MB - resto >= vram_mb:
        return None
    for r in vivas:
        resto -= r["vram_mb"]
        if total_mb - FOLGA_VRAM_MB - resto >= vram_mb:
            return max(1, math.ceil(r["expira"] - agora))
    return None


def _esperar_memoria(vram_mb: int) -> dict:
    e = gpu_estado()
    for _ in range(12):  # a placa demora um pouco para devolver a memoria
        if e["disponivel_mb"] >= vram_mb:
            break
        time.sleep(0.5)
        e = gpu_estado()
    return e


def gpu_reservar(quem: str, vram_mb: int, prioridade: int = 5, motivo: str = "", segundos: int = RESERVA_PADRAO_S,
                 pode_descarregar: bool = True) -> dict:
    if MODO_JOGO.exists():
        return {"ok": False, "codigo": "MODO_JOGO", "texto": "Modo jogo ligado: a placa está reservada para o jogo."}
    e = gpu_estado()

    def recusa(codigo: str, texto: str, feitos: list[str], tente: int | None) -> dict:
        return {"ok": False, "codigo": codigo, "texto": texto, "disponivel_mb": e["disponivel_mb"], "reservas": e["reservas"],
                "descarregados": feitos, "tente_em_s": tente}

    if not e["placa"]:
        return recusa("SEM_VRAM", "Não deu para ler a placa de vídeo (nvidia-smi).", [], None)
    total_mb = e["total_mb"]
    if vram_mb > total_mb - FOLGA_VRAM_MB:
        return recusa("SEM_VRAM", f"Pedido maior que a placa ({total_mb} MB).", [], None)
    descarregados: list[str] = []
    if e["disponivel_mb"] < vram_mb and pode_descarregar and prioridade >= PRIORIDADE_DESCARREGA:
        # Um modelo dormindo ja devolveu a memoria, e um jeito so no processador nunca a pegou: tira-los nao ajuda.
        em_teste = papeis.jeitos_em_teste()
        modelos = [m for m in na_placa(modelos_na_memoria()) if (em_teste.get(m["id"]) or {}).get("jeito") != "processador"]
        guardado = comfyui_guardado_mb() if comfyui_fila() == 0 else 0  # so o ComfyUI parado cede o que guarda
        teto = total_mb - FOLGA_VRAM_MB - max(e["usada_mb"] - _liberavel_mb(modelos) - guardado, e["reservado_mb"])
        if teto >= vram_mb:  # so mexe no que esta na memoria quando isso resolve
            if prioridade < PRIORIDADE_URGENTE and modelos and _ocupado({m["id"] for m in modelos}):
                return recusa("OCUPADO", "Um modelo está em uso agora: tente de novo em instantes.", [], TENTE_DE_NOVO_S)
            tamanho = lambda m: _liberavel_mb([m])  # noqa: E731
            falta = vram_mb - e["disponivel_mb"]
            crescente = sorted(modelos, key=tamanho)
            basta = next((m for m in crescente if tamanho(m) >= falta), None)
            # Sai o menor que sozinho resolve (o agente fica, se tirar a busca basta); se nenhum resolve sozinho,
            # do maior para o menor.
            ordem = [basta] + [m for m in reversed(crescente) if m is not basta] if basta else list(reversed(crescente))
            for m in ordem:
                if prioridade < PRIORIDADE_URGENTE and _respondendo(m["id"]):  # chegou um pedido enquanto a Central decidia
                    return recusa("OCUPADO", "Um modelo começou a responder agora: tente de novo em instantes.", descarregados, TENTE_DE_NOVO_S)
                saida = descarregar(m["id"])
                if not saida["ok"]:  # ele continua la (ou voltou): tirar o proximo seria a toa
                    e = gpu_estado()
                    return recusa(saida["codigo"], saida["texto"], descarregados, TENTE_DE_NOVO_S)
                descarregados.append(m["id"])
                e = _esperar_memoria(vram_mb)
                if e["disponivel_mb"] >= vram_mb:
                    break
            if e["disponivel_mb"] < vram_mb and guardado > 256 and comfyui_liberar():
                descarregados.append("comfyui")
                e = _esperar_memoria(vram_mb)
    if e["disponivel_mb"] >= vram_mb:
        token = secrets.token_urlsafe(18)
        r = {"quem": quem, "vram_mb": vram_mb, "prioridade": prioridade, "motivo": motivo,
             "expira": time.time() + max(30, min(int(segundos), RESERVA_MAX_S))}
        with TRAVA_RESERVAS:  # soma de novo: outro pedido pode ter sido aceito enquanto este decidia
            if total_mb - FOLGA_VRAM_MB - sum(v["vram_mb"] for v in _reservas_vivas()) >= vram_mb:
                RESERVAS[token] = r
                return {"ok": True, "token": token, "expira_em": _publica(r)["expira_em"], "descarregados": descarregados}
        e = gpu_estado()
    return recusa("SEM_VRAM", f"Sem VRAM: {e['disponivel_mb']} MB disponíveis, {vram_mb} MB pedidos.", descarregados,
                  _tente_em_s(vram_mb, total_mb))


def vigiar_comfyui_uma_vez() -> int | None:
    """Mantem a reserva do ComfyUI so enquanto ha trabalho na fila; parado, ela vence em um minuto."""
    fila = comfyui_fila()
    if fila:
        with TRAVA_RESERVAS:
            r = RESERVAS.get(_comfyui["token"])
            if r and r["expira"] > time.time():
                r["expira"] = time.time() + 60
                return fila
        nova = gpu_reservar("Cofre: ComfyUI", RESERVA_COMFYUI_MB, 5, "gerando imagem, vídeo, música ou 3D", 60)
        _comfyui["token"] = nova.get("token") or ""
    return fila


def _vigiar_comfyui() -> None:
    while True:
        try:
            fila = None if MODO_JOGO.exists() else vigiar_comfyui_uma_vez()
        except Exception:
            fila = None
        time.sleep(5 if fila is not None else 20)


def gpu_renovar(token: str, segundos: int = RESERVA_PADRAO_S) -> dict:
    with TRAVA_RESERVAS:
        r = RESERVAS.get(token) if token in {t for t in RESERVAS if RESERVAS[t]["expira"] > time.time()} else None
        if not r:
            return {"ok": False, "texto": "Reserva não encontrada (venceu ou foi liberada)."}
        r["expira"] = time.time() + max(30, min(int(segundos), RESERVA_MAX_S))
        return {"ok": True, "expira_em": _publica(r)["expira_em"]}


def gpu_liberar(token: str) -> dict:
    with TRAVA_RESERVAS:
        return {"ok": RESERVAS.pop(token, None) is not None}


# ---------- Conferencia dos campos de um pedido ----------
class PedidoInvalido(ValueError):
    """O pedido veio errado (campo faltando ou de tipo errado): vira 400 com a frase, nunca 500."""


def _inteiro(corpo: dict, campo: str, padrao: int | None = None, minimo: int | None = None, maximo: int | None = None) -> int:
    v = corpo.get(campo, padrao)
    if v is None:
        raise PedidoInvalido(f"falta o campo {campo}")
    if isinstance(v, bool) or not isinstance(v, int):
        raise PedidoInvalido(f"{campo} deve ser um número inteiro")
    if (minimo is not None and v < minimo) or (maximo is not None and v > maximo):
        limites = f"entre {minimo} e {maximo}" if maximo is not None else f"{minimo} ou mais"
        raise PedidoInvalido(f"{campo} deve ser {limites}")
    return v


def _texto(corpo: dict, campo: str, maximo: int, obrigatorio: bool = False) -> str:
    v = corpo.get(campo)
    if v is None or v == "":
        if obrigatorio:
            raise PedidoInvalido(f"falta o campo {campo}")
        return ""
    if not isinstance(v, str):
        raise PedidoInvalido(f"{campo} deve ser texto")
    v = v.strip()
    if not v and obrigatorio:
        raise PedidoInvalido(f"falta o campo {campo}")
    if len(v) > maximo:
        raise PedidoInvalido(f"{campo} deve ter até {maximo} caracteres")
    # quem e motivo aparecem na tela de outros programas e no registro: ali, quebra de linha ou codigo de terminal forjaria texto.
    if any(unicodedata.category(letra) in ("Cc", "Cs") for letra in v):
        raise PedidoInvalido(f"{campo} tem letra invisível: quebra de linha, código de terminal ou metade de um caractere")
    return v


def _logico(corpo: dict, campo: str, padrao: bool) -> bool:
    v = corpo.get(campo, padrao)
    if not isinstance(v, bool):
        raise PedidoInvalido(f"{campo} deve ser true ou false")
    return v


def _um_de(corpo: dict, campo: str, opcoes) -> str:
    v = corpo.get(campo)
    if not isinstance(v, str) or v not in opcoes:
        raise PedidoInvalido(f"{campo} deve ser um de: {', '.join(opcoes)}")
    return v


LIMITE_DO_CORPO = 1_000_000  # bytes; o maior pedido de verdade tem poucos KB

# Rotas POST que existem: pedido com campo errado numa delas e 400; rota fora da lista e 404.
ROTAS_POST = {"/api/ligar", "/api/desligar", "/api/parar-tudo", "/api/descarregar", "/api/medir", "/api/perguntar", "/api/vigia",
              "/api/esquecer", "/api/ficha", "/api/simulado", "/api/papeis/trocar", "/api/papeis/voltar", "/api/papeis/manter",
              "/api/kit", "/api/gpu/reservar", "/api/gpu/renovar", "/api/gpu/liberar", "/api/agora", "/api/modo-jogo"}


class Central(BaseHTTPRequestHandler):
    server_version = "CentralDoCofre/1"
    timeout = 30  # pedido que para no meio: a conexao cai, em vez de ficar presa para sempre

    def log_message(self, formato, *args):
        pass

    def _enviar(self, codigo: int, tipo: str, dados: bytes) -> None:
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        # Nenhum outro site pode abrir a Central dentro de uma moldura e induzir cliques nela.
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(dados)

    def _json(self, codigo: int, obj) -> None:
        self._enviar(codigo, "application/json; charset=utf-8", json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _erro(self, status: int, codigo: str, frase: str, **mais) -> None:
        """Todo erro sai igual: {"erro": frase, "codigo": CODIGO}. Quem chama decide pelo status e pelo codigo."""
        self._json(status, {"erro": frase, "codigo": codigo} | mais)

    def _local_ok(self) -> bool:
        return sabio.pedido_deste_pc(self.headers)

    def _chave_ok(self) -> bool:
        """A Central do laboratorio nao pede chave, mas confere a que vier: quem manda uma chave errada descobre
        aqui, e nao no dia em que trocar para o produto, que pede em toda rota."""
        cabecalho = self.headers.get("Authorization")
        if cabecalho is None:
            return True
        tipo, _, valor = cabecalho.partition(" ")
        if tipo.lower() != "bearer":
            return False
        valor = valor.strip().encode("utf-8")
        return any(hmac.compare_digest(valor, c.encode("utf-8")) for c in chaves_validas())

    def _foi_embora(self) -> bool:
        """Quem pediu ja fechou a conexao? Olha sem ler e sem esperar."""
        self.connection.settimeout(0)
        try:
            return self.connection.recv(1, socket.MSG_PEEK) == b""
        except BlockingIOError:  # nada chegou: ele continua esperando
            return False
        except OSError:
            return True
        finally:
            self.connection.settimeout(self.timeout)

    def _entregar_reserva(self, r: dict) -> None:
        """Abrir espaco leva segundos, e quem desistiu antes da resposta nunca tera o token: a placa ficaria presa em nome
        dele por ate 2 horas, e essa reserva barraria o pedido seguinte dele mesmo. Sem entrega, a reserva e desfeita."""
        try:
            if self._foi_embora():
                raise ConnectionAbortedError
            self._json(200, r)
        except OSError:
            gpu_liberar(r["token"])
            self.close_connection = True

    def _do_contrato(self, corpo: dict) -> bool:
        """As rotas POST que outros programas usam, com cada campo conferido. Devolve False se a rota nao e daqui."""
        rota = self.path
        if rota == "/api/ligar":
            self._json(200, ligar(_um_de(corpo, "servico", SERVICOS), _texto(corpo, "quem", 60)))
        elif rota == "/api/desligar":
            r = desligar(_um_de(corpo, "servico", SERVICOS), _texto(corpo, "quem", 60), _logico(corpo, "forcar", False))
            if r["ok"]:
                self._json(200, r)
            else:
                self._erro(409 if r.get("codigo") else 500, r.get("codigo") or "INTERNO", r["texto"], ok=False)
        elif rota == "/api/descarregar":
            r = descarregar(_texto(corpo, "modelo", 100, obrigatorio=True))
            if r["ok"]:
                self._json(200, r)
            else:
                self._erro(409, r["codigo"], r["texto"], ok=False, tente_em_s=r["tente_em_s"])
        elif rota == "/api/medir":
            papel, modelo = _texto(corpo, "papel", 40), _texto(corpo, "modelo", 100)
            if not papel and not modelo:
                raise PedidoInvalido("falta o campo papel (ou modelo)")
            self._json(*medir_papel(papel, modelo))
        elif rota == "/api/gpu/reservar":
            r = gpu_reservar(_texto(corpo, "quem", 60, obrigatorio=True), _inteiro(corpo, "vram_mb", minimo=1),
                             _inteiro(corpo, "prioridade", 5, 0, 10), _texto(corpo, "motivo", 200),
                             _inteiro(corpo, "segundos", RESERVA_PADRAO_S, 1), _logico(corpo, "descarregar", True))
            if r["ok"]:
                self._entregar_reserva(r)
            else:
                self._json(409, r | {"erro": r["texto"]})
        elif rota == "/api/gpu/renovar":
            r = gpu_renovar(_texto(corpo, "token", 100, obrigatorio=True), _inteiro(corpo, "segundos", RESERVA_PADRAO_S, 1))
            self._json(200, r) if r["ok"] else self._erro(404, "NAO_ENCONTRADO", r["texto"], ok=False)
        elif rota == "/api/gpu/liberar":
            r = gpu_liberar(_texto(corpo, "token", 100, obrigatorio=True))
            self._json(200, r) if r["ok"] else self._erro(404, "NAO_ENCONTRADO", "Reserva não encontrada (venceu ou foi liberada).", ok=False)
        else:
            return False
        return True

    def do_GET(self):
        if not self._local_ok():
            return self._erro(403, "ORIGEM", "pedido de outro site bloqueado")
        rota, _, consulta = self.path.partition("?")
        params = {k: v[-1] for k, v in urllib.parse.parse_qs(consulta).items()}
        if rota != "/health" and not self._chave_ok():
            return self._erro(401, "SEM_CHAVE", "a chave não vale")
        if rota in ("/", "/index.html"):
            self._enviar(200, "text/html; charset=utf-8", PAINEL.read_bytes())
        elif rota == "/api/estado":
            self._json(200, estado())
        elif rota == "/api/contrato":
            perfil = params.get("perfil", "laboratorio")
            if perfil not in ("laboratorio", "bolso"):
                return self._erro(400, "CAMPO_INVALIDO", "perfil deve ser laboratorio ou bolso")
            self._json(200, contrato.documento(perfil))
        elif rota == "/api/modelos":
            self._json(200, modelos_do_contrato(params.get("todos") == "1"))
        elif rota == "/api/lista":
            self._json(200, lista_unica.montar())
        elif rota == "/api/fichas":
            self._json(200, fichas())
        elif rota == "/api/sugerir":
            self._json(200, sugestoes(params.get("texto", "")[:2000]))
        elif rota == "/api/historico":
            if params.get("id"):
                item = HISTORICO.pegar(params["id"])
                if not item:
                    return self._erro(404, "NAO_ENCONTRADO", "nao encontrado")
                return self._json(200, item | {"quando_br": tarefas.quando_br(item["quando"])})
            lista = HISTORICO.listar(params.get("busca", ""), int(params.get("limite") or 100))
            self._json(200, {"itens": [i | {"quando_br": tarefas.quando_br(i["quando"])} for i in lista]})
        elif rota == "/api/acervo":
            self._json(200, acervo())
        elif rota == "/api/energia":
            self._json(200, painel_energia())
        elif rota == "/api/saude":
            self._json(200, saude_do_cofre())
        elif rota == "/api/papeis":
            self._json(200, papeis_painel())
        elif rota == "/api/gpu":
            self._json(200, gpu_estado())
        elif rota == "/api/ficha":
            # Dado de saude da familia: mesma barreira da chave (so esta pagina le, nunca outro site).
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self._erro(403, "ORIGEM", "pedido de outro site bloqueado")
            self._json(200, tarefas.ler_ficha() | {"tipos_sangue": list(tarefas.TIPOS_SANGUE)})
        elif rota == "/api/chave":
            # So esta pagina le a resposta: a Central nao libera CORS, barra nomes de dominio (DNS rebinding)
            # e recusa o que o navegador marca como vindo de outro site, mesmo sem Origin.
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self._erro(403, "ORIGEM", "pedido de outro site bloqueado")
            self._json(200, {"chave": sabio.chave_api()})
        elif rota == "/health":
            self._json(200, {"status": "ok", "contrato": contrato.VERSAO})
        else:
            self._erro(404, "ROTA", "rota nao encontrada")

    def _ler_corpo(self) -> bytes | None:
        """O corpo do pedido, lido antes de qualquer resposta: recusar sem ler fecha a conexao com dados por ler, e no
        Windows a resposta se perde no caminho (quem pediu ve a conexao cortada em vez do erro). None = passou do
        limite: ate 8 vezes o limite, o corpo e lido e jogado fora; alem disso a recusa sai na hora, sem esperar por ele."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= LIMITE_DO_CORPO:
            return self.rfile.read(n) if n > 0 else b""
        resto = n if n <= 8 * LIMITE_DO_CORPO else 0
        while resto > 0:
            pedaco = self.rfile.read(min(65536, resto))
            if not pedaco:
                break
            resto -= len(pedaco)
        return None

    def do_POST(self):
        bruto = self._ler_corpo()
        # Acoes so com JSON: um formulario de outro site nao consegue mandar isso sem o navegador perguntar antes.
        if not self._local_ok() or not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._erro(403, "ORIGEM", "pedido de outro site bloqueado (POST só com Content-Type: application/json)")
        if not self._chave_ok():
            return self._erro(401, "SEM_CHAVE", "a chave não vale")
        if bruto is None:
            return self._erro(400, "CAMPO_INVALIDO", "o corpo do pedido passou de 1 MB")
        try:
            corpo = json.loads((bruto or b"{}").decode("utf-8-sig"))  # so UTF-8: json.loads(bytes) tambem aceitaria UTF-16 e UTF-32
        except Exception:
            return self._erro(400, "JSON_INVALIDO", "JSON invalido")
        if not isinstance(corpo, dict):
            return self._erro(400, "JSON_INVALIDO", "o corpo deve ser um objeto JSON")
        try:
            if self._do_contrato(corpo):
                pass
            elif self.path == "/api/parar-tudo":
                self._json(200, parar_tudo())
            elif self.path == "/api/perguntar" and str(corpo.get("pergunta") or "").strip():
                modo = corpo.get("modo") if corpo.get("modo") in ("buscar", "rapida", "fonte") else "fonte"
                self._perguntar(str(corpo["pergunta"]).strip()[:4000], modo, bool(corpo.get("de_novo")))
            elif self.path == "/api/vigia":
                self._json(200, vigia(bool(corpo.get("ligar"))))
            elif self.path == "/api/esquecer" and corpo.get("id"):
                self._json(200, {"ok": HISTORICO.esquecer(str(corpo["id"]))})
            elif self.path == "/api/ficha" and isinstance(corpo.get("pessoas"), list):
                self._json(200, tarefas.salvar_ficha(corpo))
            elif self.path == "/api/simulado" and isinstance(corpo.get("feitos"), list):
                self._json(200, registrar_simulado(corpo["feitos"], int(corpo.get("total") or 0)))
            elif self.path == "/api/papeis/trocar" and ID_PAPEL.match(str(corpo.get("papel") or "")) and ID_MODELO.match(str(corpo.get("modelo") or "")):
                self._json(200, trocar_modelo(corpo["papel"], corpo["modelo"], corpo.get("testar", True) is not False))
            elif self.path == "/api/papeis/voltar" and ID_PAPEL.match(str(corpo.get("papel") or "")):
                self._json(200, voltar_modelo(corpo["papel"]))
            elif self.path == "/api/papeis/manter" and ID_PAPEL.match(str(corpo.get("papel") or "")):
                self._json(200, manter_modelo(corpo["papel"]))
            elif self.path == "/api/kit":
                self._json(200, montar_kit())
            elif self.path == "/api/agora":
                AGORA.set()
                PEDIU_AGORA.set()
                self._json(200, {"ok": True})
            elif self.path == "/api/modo-jogo":
                r = modo_jogo(bool(corpo.get("ligar")))
                self._json(200, r)
                if r["ligado"]:
                    # Tudo fechado: a Central sai tambem, depois de responder (shutdown precisa de outra thread).
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
            elif self.path in ROTAS_POST:
                self._erro(400, "CAMPO_INVALIDO", "falta um campo obrigatório ou o valor tem o tipo errado")
            else:
                self._erro(404, "ROTA", "rota nao encontrada")
        except PedidoInvalido as erro:
            self._erro(400, "CAMPO_INVALIDO", str(erro))
        except Exception as erro:
            self._erro(500, "INTERNO", str(erro))

    def _perguntar(self, pergunta: str, modo: str = "fonte", de_novo: bool = False) -> None:
        """Responde do jeito pedido, com o andamento em tempo real (SSE): "buscar" (so a biblioteca, sem IA),
        "rapida" (IA pequena, sem fontes) ou "fonte" (o mesmo do menu, opcao 4). Pergunta repetida mostra a
        resposta guardada, sem ligar nada, a menos que pecam de novo."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        vivo = [True]

        def evento(obj: dict) -> None:
            if not vivo[0]:
                return
            try:
                self.wfile.write(f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.flush()
            except OSError:
                vivo[0] = False  # o navegador fechou; a resposta termina mesmo assim

        def avisar(texto: str) -> None:
            evento({"tipo": "etapa", "texto": texto})

        # Pergunta que cita alguem da ficha medica responde sempre de novo: a ficha pode ter mudado (alergia nova).
        nota = tarefas.ficha_para(pergunta) if modo != "buscar" else ""
        # A resposta guardada vem antes do modo jogo: mostra-la nao liga nada.
        if modo != "buscar" and not de_novo and not nota:
            guardada = HISTORICO.procurar(pergunta, modo)
            if guardada:
                return evento({"tipo": "final", "modo": guardada["modo"], "resposta": guardada["resposta"], "fontes": guardada["fontes"],
                               "id": guardada["id"], "guardada": {"quando_br": tarefas.quando_br(guardada["quando"])},
                               "gasto": "0 Wh: resposta guardada, nada foi ligado"})
        if MODO_JOGO.exists():
            return evento({"tipo": "falha", "texto": "Modo jogo ligado: as IAs e a biblioteca estão desligadas. Saia do modo jogo para perguntar."})
        if modo == "buscar":
            # Sem placa de video: nao precisa esperar a vez de outra pergunta.
            try:
                garantir_ligados(["biblioteca"], avisar)
                avisar("Buscando nas bibliotecas, sem IA")
                evento({"tipo": "final", "modo": "buscar", **sabio.buscar_sem_ia(pergunta), "gasto": estimativa("buscar")})
            except Exception as erro:
                evento({"tipo": "falha", "texto": str(erro)})
            return
        if not TRAVA_PERGUNTA.acquire(blocking=False):
            avisar("Outra pergunta está sendo respondida; aguardando a vez...")
            TRAVA_PERGUNTA.acquire()
            # Esperou a vez: se era a mesma pergunta, a resposta dela acabou de ser guardada.
            guardada = None if de_novo or nota else HISTORICO.procurar(pergunta, modo)
            if guardada:
                TRAVA_PERGUNTA.release()
                return evento({"tipo": "final", "modo": guardada["modo"], "resposta": guardada["resposta"], "fontes": guardada["fontes"],
                               "id": guardada["id"], "guardada": {"quando_br": tarefas.quando_br(guardada["quando"])},
                               "gasto": "0 Wh: a mesma pergunta acabou de ser respondida"})
        try:
            AGORA.clear()
            PEDIU_AGORA.clear()
            tarefa = "rapida" if modo == "rapida" else "perguntar"
            watts = float(((energia().get("tarefas") or {}).get(tarefa) or {}).get("watts") or 170)
            if nota:
                nomes = [linha.split(";")[0] for linha in nota.splitlines()]
                avisar("Levando em conta a ficha médica de " + " e ".join(nomes) + " (alergias, remédios e condições)")
            if modo == "rapida":
                garantir_ligados(["chat"], avisar)
                # O botao "Responder agora" so aparece quando ja ha o que responder: o modelo esta ligado.
                evento({"tipo": "inicio", "watts": watts})
                inicio = time.time()
                avisar(f"Respondendo com {tarefas.MODELO_RAPIDO}, sem consultar a biblioteca")
                r = {"resposta": sabio.responder_direto(pergunta, tarefas.MODELO_RAPIDO, parar=AGORA, nota_pessoal=nota), "fontes": [],
                     "modelo": tarefas.MODELO_RAPIDO}
            else:
                evento({"tipo": "inicio", "watts": watts})
                garantir_ligados(["chat", "biblioteca"], avisar)
                inicio = time.time()
                r = sabio.perguntar_com_fonte(pergunta, avisar=avisar, parar=AGORA, nota_pessoal=nota) | {"modelo": sabio.MODELO_CHAT}
            segundos = time.time() - inicio
            wh = watts * segundos / 3600
            sabio.registrar_gasto(tarefa, segundos, watts)
            # Cortada a pedido ou por laco nao fica guardada como completa (a proxima vez pergunta de novo).
            interrompida = (PEDIU_AGORA.is_set() or "(resposta interrompida a pedido)" in r["resposta"]
                            or sabio.AVISO_LACO.strip() in r["resposta"])
            item = HISTORICO.guardar(pergunta, modo, r["resposta"], r.get("fontes"), wh, segundos, r["modelo"], interrompida)
            evento({"tipo": "final", "modo": modo, **r, "id": item["id"],
                    "gasto": f"{segundos:.0f} s com o PC em ~{watts:.0f} W: {texto_custo(wh)}"})
        except Exception as erro:
            evento({"tipo": "falha", "texto": str(erro)})
        finally:
            TRAVA_PERGUNTA.release()


class ServidorDaCentral(ThreadingHTTPServer):
    """So uma Central por porta. O padrao do Python pede SO_REUSEADDR, que no Windows deixa outro programa abrir a mesma
    porta ao mesmo tempo: duas Centrais atenderiam, cada uma com as suas reservas."""
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # so existe no Windows
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main() -> None:
    ap = argparse.ArgumentParser(description="Central do Cofre (painel no navegador)")
    ap.add_argument("--porta", type=int, default=8070)
    args = ap.parse_args()
    try:
        servidor = ServidorDaCentral(("127.0.0.1", args.porta), Central)
    except OSError as erro:
        sys.exit(f"A porta {args.porta} ja esta em uso, por outra Central ou por outro programa ({erro.strerror}).")
    threading.Thread(target=_vigiar_comfyui, daemon=True).start()
    print(f"Central do Cofre:  http://127.0.0.1:{args.porta}")
    print("Para parar: Ctrl+C nesta janela (os servicos ligados continuam).", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
