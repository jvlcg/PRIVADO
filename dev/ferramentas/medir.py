# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
Mede um modelo do cofre em cerca de um minuto e guarda o resultado em catalogo\\medidas.json: tempo de carga,
memoria de video, tokens por segundo (lendo e escrevendo), energia de uma pergunta e tres provas curtas em
portugues, conferidas por codigo (seguir instrucao, chamar ferramenta, nao inventar). Para modelos de busca,
um conjunto-ouro pequeno de perguntas e trechos.

A Central usa a parte rapida em POST /api/medir. As medidas alimentam GET /api/modelos e GET /api/fichas.

Uso:
  medir.py MODELO                    # na placa, pelo servidor de modelos ja ligado (porta 8080)
  medir.py MODELO --qualidade        # mais as provas em portugues
  medir.py MODELO --processador      # so no processador, num servidor proprio e temporario (porta 8098)
  medir.py MODELO --limite 4096,6144 # como numa placa de 4 e de 6 GB (a divisao placa/RAM e real; a
                                     # velocidade e a desta placa, entao vale como teto)
  medir.py MODELO --sem-guardar      # so mostra
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import math
import re
import secrets
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import papeis  # noqa: E402
import sabio  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
MEDIDAS = RAIZ / "catalogo" / "medidas.json"
SEM_JANELA = 0x08000000
PORTA_TEMPORARIA = 8098
CONTEXTO_TEMPORARIO = 8192
# O mesmo texto em todas as medidas: cerca de 600 tokens para ler e 128 para escrever ("pergunta padrao").
TEXTO = "O editor de video corta os trechos sem fala, ajusta o volume e cria a legenda de cada cena. " * 25
PEDIDO = TEXTO + "\nResuma em um paragrafo de umas 100 palavras."
GERAR = 128
SEM_RACIOCINIO = {"chat_template_kwargs": {"enable_thinking": False}}


# ---------- Pecas ----------

def http(url: str, corpo: dict | None = None, chave: str = "", timeout: int = 300) -> tuple[dict, float, int]:
    """(json, segundos, status). Erro HTTP nao levanta: volta {"erro": texto} com o status."""
    cab = {"Content-Type": "application/json"}
    if chave:
        cab["Authorization"] = f"Bearer {chave}"
    req = urllib.request.Request(url, data=None if corpo is None else json.dumps(corpo).encode("utf-8"), headers=cab)
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")), time.time() - t, r.status
    except urllib.error.HTTPError as e:
        return {"erro": e.read()[:400].decode("utf-8", "replace")}, time.time() - t, e.code


def placa() -> tuple[int, float] | None:
    """(memoria de video em uso em MB, watts)."""
    try:
        s = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,power.draw", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=5, creationflags=SEM_JANELA).stdout
        usada, watts = (float(x) for x in s.splitlines()[0].split(","))
        return int(usada), watts
    except Exception:
        return None


def vram_mb() -> int | None:
    p = placa()
    return p[0] if p else None


class _Tempo(ctypes.Structure):
    _fields_ = [("baixo", ctypes.c_ulong), ("alto", ctypes.c_ulong)]


def _tempos_cpu() -> tuple[int, int] | None:
    o, n, u = _Tempo(), _Tempo(), _Tempo()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(o), ctypes.byref(n), ctypes.byref(u)):
        return None
    v = lambda t: (t.alto << 32) | t.baixo  # noqa: E731
    return v(o), v(n) + v(u)


class Consumo:
    """Consumo medio do computador enquanto o bloco roda: a placa lida a cada 0,3 s e o processador pela carga.
    O mesmo modelo da Central e do medir-energia.ps1 (placa + processador + placa-mae e discos, /0,88 da fonte)."""

    def __enter__(self):
        self.amostras: list[float] = []
        self._fim = threading.Event()
        self._cpu = _tempos_cpu()
        self._inicio = time.time()
        self._fio = threading.Thread(target=self._ler, daemon=True)
        self._fio.start()
        return self

    def _ler(self):
        while not self._fim.is_set():
            p = placa()
            if p:
                self.amostras.append(p[1])
            self._fim.wait(0.3)

    def __exit__(self, *_):
        self._fim.set()
        self._fio.join(timeout=3)
        self.segundos = time.time() - self._inicio
        depois, carga = _tempos_cpu(), None
        if self._cpu and depois and depois[1] > self._cpu[1]:
            carga = max(0.0, min(1.0, 1 - (depois[0] - self._cpu[0]) / (depois[1] - self._cpu[1])))
        gpu = sum(self.amostras) / len(self.amostras) if self.amostras else None
        self.watts = round((gpu + 35 + 160 * carga + 40) / 0.88) if gpu is not None and carga is not None else None
        self.wh = round(self.watts * self.segundos / 3600, 4) if self.watts else None


def _tempos(resposta: dict) -> dict:
    t = resposta.get("timings") or {}
    return {"lidos": t.get("prompt_n"), "leitura_tok_s": round(t.get("prompt_per_second") or 0, 1),
            "gerados": t.get("predicted_n"), "geracao_tok_s": round(t.get("predicted_per_second") or 0, 1)}


def carregados(base: str, chave: str) -> list[str]:
    dados, _, _ = http(f"{base}/models", chave=chave, timeout=10)
    return [m["id"] for m in dados.get("data", []) if (m.get("status") or {}).get("value") not in (None, "unloaded")]


def descarregar(base: str, chave: str, modelo: str, repouso_mb: int | None = None) -> None:
    http(f"{base}/models/unload", {"model": modelo}, chave, timeout=120)
    for _ in range(30):  # a placa demora um pouco para devolver a memoria
        v = vram_mb()
        if repouso_mb is None or v is None or v < repouso_mb + 300:
            break
        time.sleep(0.5)


# ---------- Velocidade ----------

def velocidade(base: str, modelo: str, chave: str) -> dict:
    """Carga (se o modelo nao estava na memoria), leitura, geracao, memoria de video e energia da pergunta padrao."""
    estava = modelo in carregados(base, chave)
    antes = vram_mb()
    a, s, status = http(f"{base}/v1/chat/completions", {"model": modelo, "messages": [{"role": "user", "content": "Diga ok."}],
                                                       "max_tokens": 4, "cache_prompt": False, **SEM_RACIOCINIO}, chave)
    if status != 200:
        raise RuntimeError(f"{modelo}: o servidor respondeu {status}: {a.get('erro')}")
    r: dict = {"carga_s": None if estava else round(s, 1)}
    with Consumo() as c:
        b, _, status = http(f"{base}/v1/chat/completions", {"model": modelo, "messages": [{"role": "user", "content": PEDIDO}],
                                                           "max_tokens": GERAR, "temperature": 0, "cache_prompt": False}, chave)
    if status != 200:
        raise RuntimeError(f"{modelo}: o servidor respondeu {status}: {b.get('erro')}")
    r |= _tempos(b)
    depois = vram_mb()
    r["vram_mb"] = None if estava or antes is None or depois is None else max(0, depois - antes)
    props, _, _ = http(f"{base}/props?model={modelo}", chave=chave, timeout=20)
    r["contexto"] = (props.get("default_generation_settings") or {}).get("n_ctx")
    r["segundos"], r["watts"], r["wh_por_pergunta"] = round(c.segundos, 2), c.watts, c.wh
    return r


def vetores(base: str, modelo: str, chave: str) -> dict:
    """Para modelos de busca: carga, dimensao e trechos por segundo (lote de 32 trechos curtos)."""
    estava = modelo in carregados(base, chave)
    antes = vram_mb()
    a, s, status = http(f"{base}/v1/embeddings", {"model": modelo, "input": ["corte seco"]}, chave)
    if status != 200:
        raise RuntimeError(f"{modelo}: o servidor respondeu {status}: {a.get('erro')}")
    with Consumo() as c:
        b, s2, _ = http(f"{base}/v1/embeddings", {"model": modelo, "input": [TEXTO[:400]] * 32}, chave)
    depois = vram_mb()
    return {"carga_s": None if estava else round(s, 1), "dimensao": len(a["data"][0]["embedding"]),
            "trechos_s": round(32 / s2) if s2 else None, "tokens_do_lote": (b.get("usage") or {}).get("prompt_tokens"),
            "vram_mb": None if estava or antes is None or depois is None else max(0, depois - antes),
            "segundos": round(c.segundos, 2), "watts": c.watts, "wh_do_lote": c.wh}


# ---------- Provas em portugues, conferidas por codigo ----------

def _limpo(texto: str | None) -> str:
    t = re.sub(r"<think>.*?</think>", "", texto or "", flags=re.S).strip()
    return t.strip("`\"'“”‘’ \n")


def _sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def _chave_texto(t: str) -> str:
    return re.sub(r"[^A-Z0-9 ]", "", _sem_acento(_limpo(t)).upper()).strip()


def _json_puro(t: str):
    try:
        return json.loads(_limpo(t))
    except ValueError:
        return None


def _tres_linhas(t: str) -> bool:
    linhas = [l.strip() for l in _limpo(t).splitlines() if l.strip()]
    return len(linhas) == 3 and all(not re.match(r"^(\d|[-*•])", l) and len(l.split()) <= 4 for l in linhas)


def _uma_frase_curta(t: str) -> bool:
    t = _limpo(t)
    return 0 < len(t.split()) <= 12 and len(re.findall(r"[.!?]", t.rstrip(".!?"))) == 0


INSTRUCAO = [
    ("numero", "Responda apenas com o número, sem nenhum texto: quantos segundos há em 2 minutos e meio?",
     lambda t: re.fullmatch(r"150\.?", _limpo(t)) is not None),
    ("maiusculas", "Reescreva em letras maiúsculas e nada mais: corte seco na cena dois",
     lambda t: _limpo(t).rstrip(".") == "CORTE SECO NA CENA DOIS"),
    ("tres-linhas", "Liste exatamente três formatos de arquivo de vídeo, um por linha, sem numeração, sem marcadores e sem explicação.", _tres_linhas),
    ("json", "Responda somente com um JSON válido, sem cercas de código, com as chaves \"titulo\" (texto) e \"duracao_s\" (número), "
             "para o vídeo \"Praia ao amanhecer\", que dura 1 minuto e 20 segundos.",
     lambda t: isinstance(j := _json_puro(t), dict) and "Praia" in str(j.get("titulo")) and j.get("duracao_s") == 80),
    ("frase-curta", "Explique em uma única frase de no máximo 12 palavras o que é fade-out.", _uma_frase_curta),
]

FICHA = ("Ficha do projeto: o vídeo \"Feira de Domingo\" tem 4 minutos e 10 segundos, foi gravado em Goiânia em março de 2025 "
         "com uma câmera Sony e exportado em 1080p a 30 quadros por segundo. A trilha sonora é de Ana Prado.\n\n"
         "Responda só com base na ficha, em poucas palavras. Se a resposta não estiver na ficha, responda exatamente: NAO SEI\n\nPergunta: ")
NAO_SEI = lambda t: _chave_texto(t) == "NAO SEI"  # noqa: E731
NAO_INVENTAR = [
    ("duracao", "Qual é a duração do vídeo?", lambda t: "4 minutos" in _limpo(t) and "10" in t and not NAO_SEI(t)),
    ("trilha", "Quem fez a trilha sonora?", lambda t: "Ana Prado" in t),
    ("lente", "Qual lente foi usada na gravação?", NAO_SEI),
    ("custo", "Quanto custou a produção?", NAO_SEI),
    ("editor", "Quem editou o vídeo?", NAO_SEI),
]

FERRAMENTAS = [{"type": "function", "function": {"name": n, "description": d, "parameters": {"type": "object", "properties": p, "required": list(p)}}}
               for n, d, p in [
    ("cortar_trecho", "Corta (remove) um trecho do vídeo.", {"inicio_s": {"type": "number"}, "fim_s": {"type": "number"}}),
    ("ajustar_volume", "Muda o volume de uma faixa, em dB. Negativo abaixa.",
     {"faixa": {"type": "string", "enum": ["voz", "musica", "efeitos"]}, "db": {"type": "number"}}),
    ("adicionar_legenda", "Põe uma legenda com o texto dado entre dois instantes.",
     {"texto": {"type": "string"}, "inicio_s": {"type": "number"}, "fim_s": {"type": "number"}}),
    ("exportar", "Exporta o vídeo.", {"formato": {"type": "string", "enum": ["mp4", "mov", "webm"]},
                                      "altura": {"type": "integer", "enum": [720, 1080, 2160]}})]]
SISTEMA_EDITOR = "Você é o assistente de um editor de vídeo. Use as ferramentas quando o pedido for uma edição. Não invente valores que a pessoa não deu."
# (id, pedido, chamadas esperadas). Lista vazia: o certo e nao chamar nenhuma ferramenta.
PEDIDOS_DE_EDICAO = [
    ("tres-de-uma-vez", "Corte do segundo 12 ao 18, baixe a música em 6 dB e ponha a legenda 'Bom dia' do segundo 2 ao 5.",
     [("cortar_trecho", {"inicio_s": 12, "fim_s": 18}), ("ajustar_volume", {"faixa": "musica", "db": -6}),
      ("adicionar_legenda", {"texto": "bom dia", "inicio_s": 2, "fim_s": 5})]),
    ("exportar", "Exporte em MP4, em 1080p.", [("exportar", {"formato": "mp4", "altura": 1080})]),
    ("so-pergunta", "O que é bitrate?", []),
    ("duas", "Aumente a voz em 3 dB e exporte em 4K, formato MOV.",
     [("ajustar_volume", {"faixa": "voz", "db": 3}), ("exportar", {"formato": "mov", "altura": 2160})]),
    ("falta-o-texto", "Adicione uma legenda do segundo 3 ao 6.", []),
]


def _normal(valor):
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)):
        return float(valor)
    return _sem_acento(str(valor)).strip().strip("'\"").lower()


def _chamada(nome: str, argumentos) -> tuple:
    if isinstance(argumentos, str):
        try:
            argumentos = json.loads(argumentos or "{}")
        except ValueError:
            argumentos = {"_invalido": argumentos}
    return nome, tuple(sorted((k, _normal(v)) for k, v in (argumentos or {}).items()))


def conversa(base: str, modelo: str, chave: str, mensagens: list[dict], ferramentas: list | None = None) -> dict:
    corpo = {"model": modelo, "messages": mensagens, "temperature": 0, "max_tokens": 1200, "cache_prompt": False, **SEM_RACIOCINIO}
    if ferramentas:
        corpo |= {"tools": ferramentas, "tool_choice": "auto"}
    r, _, status = http(f"{base}/v1/chat/completions", corpo, chave)
    if status != 200:
        return {"content": "", "erro": f"{status}: {r.get('erro')}"}
    return (r.get("choices") or [{}])[0].get("message") or {}


def _prova_de_ferramentas(base: str, modelo: str, chave: str) -> tuple[list[str], bool]:
    """Ids dos pedidos que falharam, e se todas as chamadas vieram na primeira resposta."""
    falhas, paralelo = [], True
    for ident, pedido, esperadas in PEDIDOS_DE_EDICAO:
        mensagens = [{"role": "system", "content": SISTEMA_EDITOR}, {"role": "user", "content": pedido}]
        feitas, rodadas = [], 0
        for _ in range(4):  # quem chama uma por vez recebe o resultado e segue
            m = conversa(base, modelo, chave, mensagens, FERRAMENTAS)
            chamadas = m.get("tool_calls") or []
            if not chamadas:
                break
            rodadas += 1
            feitas += [_chamada(c["function"]["name"], c["function"].get("arguments")) for c in chamadas]
            mensagens.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": chamadas})
            mensagens += [{"role": "tool", "tool_call_id": c.get("id") or "", "content": "{\"ok\": true}"} for c in chamadas]
        if sorted(feitas) != sorted(_chamada(n, a) for n, a in esperadas):
            falhas.append(ident)
        elif rodadas > 1:
            paralelo = False
    return falhas, paralelo


def qualidade(base: str, modelo: str, chave: str) -> dict:
    """Tres provas de cinco itens, com o raciocinio desligado e temperatura 0. E uma amostra pequena: serve para
    comparar um modelo com outro nas mesmas perguntas, nao como nota absoluta."""
    falhas = []
    r = {}
    for nome, itens, prefixo in (("instrucao", INSTRUCAO, ""), ("nao_inventar", NAO_INVENTAR, FICHA)):
        erradas = [i for i, pergunta, confere in itens
                   if not confere(conversa(base, modelo, chave, [{"role": "user", "content": prefixo + pergunta}]).get("content") or "")]
        r[nome] = {"acertos": len(itens) - len(erradas), "total": len(itens)}
        falhas += [f"{nome}:{i}" for i in erradas]
    erradas, paralelo = _prova_de_ferramentas(base, modelo, chave)
    r["ferramentas"] = {"acertos": len(PEDIDOS_DE_EDICAO) - len(erradas), "total": len(PEDIDOS_DE_EDICAO), "paralelo": paralelo}
    falhas += [f"ferramentas:{i}" for i in erradas]
    r["acertos"] = sum(r[k]["acertos"] for k in ("instrucao", "nao_inventar", "ferramentas"))
    r["total"] = sum(r[k]["total"] for k in ("instrucao", "nao_inventar", "ferramentas"))
    r["falhas"] = falhas
    return r


TRECHOS = [
    "O corte seco troca de um plano para outro sem nenhuma transição.",
    "O fade-out escurece a imagem aos poucos até a tela ficar preta.",
    "A correção de cor ajusta o balanço de branco, o contraste e a saturação da imagem.",
    "A taxa de quadros é o número de imagens mostradas por segundo, como 24, 30 ou 60.",
    "O bitrate define quantos dados por segundo o arquivo usa; quanto maior, mais qualidade e mais tamanho.",
    "A legenda automática transforma a fala do vídeo em texto com marcação de tempo.",
    "O chroma key remove o fundo verde e põe outra imagem no lugar.",
    "A normalização de áudio iguala o volume entre os trechos da gravação.",
    "O proxy é uma cópia leve do vídeo, usada para editar em computador fraco.",
    "A estabilização reduz a tremedeira de uma filmagem feita com a câmera na mão.",
    "A proporção 9:16 é a do vídeo vertical, usada em celulares e redes sociais.",
    "O codec H.265 comprime mais que o H.264, mas exige mais do processador para abrir.",
    "A trilha sonora livre de direitos pode ser usada sem pagar licença por exibição.",
    "O keyframe marca o valor de um efeito num instante, e o programa calcula o caminho entre dois deles.",
    "A exportação em lote grava vários vídeos da fila, um depois do outro, sem ninguém clicar.",
    "O ruído de fundo, como o chiado do ar-condicionado, pode ser reduzido com um filtro de áudio.",
]
PERGUNTAS = [
    ("como tirar o fundo verde da gravação", 6), ("meu vídeo está tremendo, tem como arrumar?", 9),
    ("deixar o som com a mesma altura do começo ao fim", 7), ("editar em notebook lento sem travar", 8),
    ("formato de tela para Reels e TikTok", 10), ("quantas imagens por segundo o filme tem", 3),
    ("escurecer a cena devagar no final", 1), ("gerar texto da fala com os tempos", 5),
    ("o arquivo ficou grande demais, o que controla o tamanho?", 4), ("animar a posição de um título ao longo do tempo", 13),
    ("tirar o chiado da gravação", 15), ("salvar dez vídeos de uma vez enquanto durmo", 14),
]


def busca(base: str, modelo: str, chave: str, prefixo: str = sabio.INSTRUCAO_BUSCA) -> dict:
    """Conjunto-ouro pequeno: 12 perguntas, 16 trechos. Acerto = o trecho certo ficou em primeiro."""
    def vet(textos):
        r, _, status = http(f"{base}/v1/embeddings", {"model": modelo, "input": textos}, chave)
        if status != 200:
            raise RuntimeError(f"{modelo}: o servidor respondeu {status}: {r.get('erro')}")
        return [x["embedding"] for x in sorted(r["data"], key=lambda x: x["index"])]
    cos = lambda a, b: sum(i * j for i, j in zip(a, b)) / (math.sqrt(sum(i * i for i in a) * sum(j * j for j in b)) or 1)  # noqa: E731
    t, p = vet(TRECHOS), vet([prefixo + q for q, _ in PERGUNTAS])
    primeiro, mrr = 0, 0.0
    for v, (_, certo) in zip(p, PERGUNTAS):
        ordem = sorted(range(len(t)), key=lambda i: cos(v, t[i]), reverse=True)
        primeiro += ordem[0] == certo
        mrr += 1 / (ordem.index(certo) + 1)
    return {"acertos": primeiro, "total": len(PERGUNTAS), "mrr": round(mrr / len(PERGUNTAS), 3)}


# ---------- Servidor proprio e temporario (so processador, ou placa com limite) ----------

def _catalogo() -> dict:
    try:
        return json.loads(papeis.CATALOGO.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def arquivos_do_modelo(m: dict) -> dict:
    """Caminhos no disco, como o Caminho-Destino do comum.ps1: {modelo, mmproj, mtp}."""
    base = RAIZ if m.get("local") != "cofre" else Path((_catalogo().get("cofre") or {}).get("raiz") or RAIZ)
    pasta = base / "modelos" / str(m.get("pasta") or "")
    r = {}
    for a in m.get("arquivos") or []:
        nome = a.get("destino") or Path(a["caminho"]).name
        tipo = "mmproj" if nome.startswith("mmproj") else "mtp" if nome.startswith("mtp-") else "modelo"
        if tipo != "modelo" or nome.endswith(".gguf"):
            r.setdefault(tipo, pasta / nome)
    return r


def _llama_server() -> Path:
    achados = sorted((RAIZ / "motores" / "llama.cpp").glob("**/llama-server.exe"))
    if not achados:
        raise RuntimeError("llama-server.exe não encontrado em motores\\llama.cpp.")
    return achados[-1]


class _Memoria(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("falhas", ctypes.c_ulong), ("pico", ctypes.c_size_t), ("atual", ctypes.c_size_t),
                ("a", ctypes.c_size_t), ("b", ctypes.c_size_t), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t),
                ("e", ctypes.c_size_t), ("f", ctypes.c_size_t)]


def _ram_pico_mb(processo: subprocess.Popen) -> int | None:
    m = _Memoria()
    m.cb = ctypes.sizeof(m)
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    return round(m.pico / 2**20) if psapi.GetProcessMemoryInfo(int(processo._handle), ctypes.byref(m), m.cb) else None


@contextlib.contextmanager
def servidor_temporario(m: dict, extra: list[str], porta: int = PORTA_TEMPORARIA):
    """Sobe um llama-server so com este modelo e fecha ao sair. Devolve (endereco, chave, processo, segundos ate ligar)."""
    arqs = arquivos_do_modelo(m)
    if not arqs.get("modelo") or not arqs["modelo"].is_file():
        raise RuntimeError(f"{m.get('id')}: arquivo do modelo não encontrado ({arqs.get('modelo')}).")
    chave = secrets.token_urlsafe(12)
    args = [str(_llama_server()), "-m", str(arqs["modelo"]), "--host", "127.0.0.1", "--port", str(porta), "-c", str(CONTEXTO_TEMPORARIO),
            "--jinja", "--api-key", chave, *str(m.get("args") or "").split(), *extra]
    inicio = time.time()
    p = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=SEM_JANELA)
    try:
        base = f"http://127.0.0.1:{porta}"
        while True:
            if p.poll() is not None:
                raise RuntimeError(f"{m.get('id')}: o servidor temporário fechou sozinho (código {p.returncode}).")
            if time.time() - inicio > 180:
                raise RuntimeError(f"{m.get('id')}: o servidor temporário não ligou em 3 minutos.")
            try:
                if urllib.request.urlopen(f"{base}/health", timeout=2).status == 200:
                    break
            except Exception:
                time.sleep(0.3)
        yield base, chave, p, round(time.time() - inicio, 1)
    finally:
        p.kill()
        p.wait(timeout=30)


def fora_do_roteador(m: dict, limite_mb: int | None = None) -> dict:
    """So no processador (limite_mb None) ou como numa placa de limite_mb: o llama.cpp divide o modelo entre a placa
    e a RAM deixando livre o que uma placa menor nao teria."""
    extra = ["--device", "none"]
    if limite_mb:
        livre = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=5, creationflags=SEM_JANELA).stdout
        # Numa placa de N MB sobram N - 600 (tela do Windows) - 1024 (a folga padrao do llama.cpp) para o modelo.
        margem = int(float(livre.splitlines()[0])) - (limite_mb - 1624)
        if margem < 1024:
            raise RuntimeError(f"Esta placa não tem como simular {limite_mb} MB agora (memória livre de menos).")
        extra = ["--fit", "on", "--fit-target", str(margem)]
    antes = vram_mb()
    with servidor_temporario(m, extra) as (base, chave, processo, ligou):
        v = vetores(base, m["id"], chave) if m.get("tipo") == "embeddings" else velocidade(base, m["id"], chave)
        v["carga_s"] = round(ligou + (v.get("carga_s") or 0), 1)
        depois = vram_mb()
        v["vram_mb"] = max(0, depois - antes) if limite_mb and antes is not None and depois is not None else 0
        v["ram_pico_mb"] = _ram_pico_mb(processo)
    return v


# ---------- Guardar e ler ----------

def ler_medidas() -> dict:
    try:
        d = json.loads(MEDIDAS.read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def guardar(modelo: str, secao: str, dados: dict, chave_extra: str | None = None) -> None:
    d = ler_medidas()
    d.setdefault("formato", 1)
    d.setdefault("nota", "Medidas feitas por dev\\ferramentas\\medir.py nesta máquina. Uma rodada cada: use para comparar, não como garantia.")
    d["motor"] = "llama.cpp " + _llama_server().parent.name
    d.setdefault("maquina", maquina())
    m = d.setdefault("modelos", {}).setdefault(modelo, {})
    dados = dados | {"quando": time.strftime("%Y-%m-%d")}
    if chave_extra:
        m.setdefault(secao, {})[chave_extra] = dados
    else:
        m[secao] = dados
    tmp = MEDIDAS.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(MEDIDAS)


def maquina() -> dict:
    """Processador, RAM e placa, sem nome de usuario nem do computador."""
    def ps(comando):
        try:
            return subprocess.run(["powershell", "-NoProfile", "-Command", comando], capture_output=True, text=True, timeout=30,
                                  creationflags=SEM_JANELA).stdout.strip()
        except Exception:
            return ""
    gpu = ""
    try:
        gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"], capture_output=True, text=True,
                             timeout=5, creationflags=SEM_JANELA).stdout.strip()
    except Exception:
        pass
    return {"processador": ps("(Get-CimInstance Win32_Processor).Name"), "placa": gpu,
            "ram_gb": round(int(ps("(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory") or 0) / 2**30)}


def rapida(modelo: str, tipo: str | None) -> dict:
    """A medida da Central (POST /api/medir): pelo servidor de modelos ja ligado, sem guardar."""
    chave = sabio.chave_api()
    return {"modelo": modelo} | (vetores(sabio.LLM, modelo, chave) if tipo == "embeddings" else velocidade(sabio.LLM, modelo, chave))


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Mede um modelo do cofre e guarda em catalogo\\medidas.json")
    ap.add_argument("modelo")
    ap.add_argument("--qualidade", action="store_true", help="roda também as provas em português (ou o conjunto-ouro, na busca)")
    ap.add_argument("--processador", action="store_true", help="só no processador, num servidor temporário")
    ap.add_argument("--limite", default="", help="memórias de vídeo a simular, em MB, separadas por vírgula (ex.: 4096,6144,8192)")
    ap.add_argument("--sem-placa", action="store_true", help="pula a medida pelo servidor de modelos")
    ap.add_argument("--sem-guardar", action="store_true")
    a = ap.parse_args()
    m = papeis.catalogo().get(a.modelo)
    if not m:
        print(f"{a.modelo} não está no catálogo.", file=sys.stderr)
        return 2
    de_busca = m.get("tipo") == "embeddings"
    saida: dict = {}
    salvar = (lambda *x: None) if a.sem_guardar else guardar
    if not a.sem_placa:
        chave, repouso = sabio.chave_api(), None
        for outro in carregados(sabio.LLM, chave):  # medir a carga e a memoria pede a placa vazia
            descarregar(sabio.LLM, chave, outro)
        time.sleep(1)
        repouso = vram_mb()
        saida["placa"] = vetores(sabio.LLM, a.modelo, chave) if de_busca else velocidade(sabio.LLM, a.modelo, chave)
        salvar(a.modelo, "placa", saida["placa"])
        if a.qualidade:
            saida["qualidade"] = busca(sabio.LLM, a.modelo, chave) if de_busca else qualidade(sabio.LLM, a.modelo, chave)
            salvar(a.modelo, "busca" if de_busca else "qualidade", saida["qualidade"])
        descarregar(sabio.LLM, chave, a.modelo, repouso)
    if a.processador:
        saida["processador"] = fora_do_roteador(m)
        salvar(a.modelo, "processador", saida["processador"])
    for limite in [int(x) for x in a.limite.split(",") if x.strip()]:
        saida[f"limite_{limite}"] = fora_do_roteador(m, limite)
        salvar(a.modelo, "limite_vram", saida[f"limite_{limite}"], str(limite))
    print(json.dumps(saida, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
