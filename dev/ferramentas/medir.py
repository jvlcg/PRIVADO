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
  medir.py MODELO --processador      # so no processador, num servidor proprio e temporario (porta 8098); nao toca
                                     # no servidor de modelos nem na placa
  medir.py MODELO --limite 4096,6144 # como numa placa de 4 e de 6 GB (a divisao placa/RAM e real; a
                                     # velocidade e a desta placa, entao vale como teto)
  medir.py MODELO --proprio --qualidade   # na placa, num servidor temporario com os mesmos ajustes do servidor
                                     # de modelos: para um candidato que ainda nao esta em nenhum papel
  medir.py MODELO --proprio --sem-mtp     # o mesmo, sem a cabeca MTP (quanto ela acelera?)
  medir.py MODELO --proprio --mtp-de OUTRO   # com a cabeca MTP de outro modelo do catalogo
  medir.py MODELO --proprio --exe CAMINHO\\llama-server.exe --dispositivo Vulkan0 --rotulo vulkan-b11901
                                     # o mesmo com outro motor (Vulkan, so processador): guarda em "motores"
  medir.py MODELO --processador --fios 4    # so no processador com 4 fios: o teto de um processador menor
  medir.py MODELO --raciocinio       # o modelo raciocina? da para desligar? o limite por pedido funciona?
  medir.py whisper-large-v3-turbo --transcricao                 # transcricao na placa
  medir.py whisper-large-v3-turbo --transcricao --processador [--fios 4]   # e so no processador
  medir.py --tarefas ARQUIVO.json    # junta as tarefas reais do Estudio como prova de cada modelo
  medir.py --ordem-escondida ARQUIVO.json   # junta a prova da ordem escondida do Estudio (feita na placa, pelo CUDA)
  medir.py --carimbar                # poe o motor nas medidas antigas que nao o guardaram
  medir.py MODELO --processador --exe MOTOR --rotulo cpu-b11901 --maquina notebook-i5
                                     # noutra maquina (o SSD ligado nela): guarda em catalogo\\medidas-notebook-i5.json.
                                     # O scripts\\medir-este-pc.ps1 faz isso sozinho.
  medir.py MODELO --sem-guardar      # so mostra
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import ctypes
import json
import math
import os
import re
import secrets
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import wave
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import papeis  # noqa: E402
import sabio  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
MEDIDAS = RAIZ / "catalogo" / "medidas.json"
CENTRAL = os.environ.get("COFRE_CENTRAL", "http://127.0.0.1:8070")
SEM_JANELA = 0x08000000
PORTA_TEMPORARIA = 8098
# Verdadeiro quando a medida roda noutra maquina (--maquina, o SSD ligado num PC emprestado). La, as portas 8070 e
# 8080 nao sao do cofre: nada fala com elas e a chave do cofre nao e lida nem enviada.
OUTRA_MAQUINA = False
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
        with sabio.abrir(req, timeout=timeout) as r:  # sem proxy e sem seguir redirecionamento: a chave so vai ao endereco pedido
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
    """Os modelos que ocupam a placa agora (carregando ou carregados). Um modelo "sleeping" ja devolveu a memoria."""
    dados, _, _ = http(f"{base}/models", chave=chave, timeout=10)
    return [m["id"] for m in dados.get("data", []) if (m.get("status") or {}).get("value") in ("loaded", "loading")]


def no_roteador() -> list[str]:
    """O que o servidor de modelos tem na placa agora; lista vazia tambem com ele desligado, ou noutra maquina."""
    if OUTRA_MAQUINA:
        return []
    try:
        return carregados(sabio.LLM, sabio.chave_api())
    except OSError:
        return []


@contextlib.contextmanager
def placa_reservada(motivo: str, segundos: int = 600, vram_mb: int | None = None):
    """Pede a placa a Central enquanto a medida roda, como qualquer programa deve fazer (contrato do cofre):
    prioridade 5 tira da memoria os modelos parados e espera, sem cortar, um modelo que esteja respondendo.
    Sem vram_mb, pede a placa quase toda (medida de modelo de conversa); com ele, so aquele tanto.
    Com a Central fechada, so esvazia o servidor de modelos. Noutra maquina, nao fala com ninguem."""
    if OUTRA_MAQUINA:
        yield
        return
    token = ""
    try:
        gpu, _, status = http(f"{CENTRAL}/api/gpu", timeout=15)
    except OSError:
        if vram_mb is None:
            esvaziar_roteador()
        yield
        return
    pedido = vram_mb or max(1024, int(gpu.get("total_mb") or 12288) - 512 - 2300)  # tudo menos a tela do Windows e a folga
    for tentativa in range(40):
        r, _, status = http(f"{CENTRAL}/api/gpu/reservar", {"quem": "Cofre: medidas", "vram_mb": pedido, "prioridade": 5,
                                                              "motivo": motivo[:200], "segundos": segundos}, timeout=90)
        if status == 200:
            token = r.get("token") or ""
            break
        try:
            recusa = json.loads(r.get("erro") or "{}")
        except ValueError:
            recusa = {}
        if recusa.get("codigo") == "MODO_JOGO":
            raise RuntimeError("Modo jogo ligado: a medida fica para depois.")
        if tentativa == 39:
            raise RuntimeError(f"A placa não ficou livre para medir: {recusa.get('texto') or r}")
        time.sleep(min(30, int(recusa.get("tente_em_s") or 10)))
    try:
        yield
    finally:
        if token:
            try:
                http(f"{CENTRAL}/api/gpu/liberar", {"token": token}, timeout=15)
            except OSError:
                pass


def esvaziar_roteador() -> None:
    """So para quando a Central esta fechada e nao ha a quem pedir a placa: tira da memoria o que o servidor de
    modelos tiver carregado, mas nunca um modelo que esteja respondendo a alguem (isso derrubaria o pedido dele)."""
    if OUTRA_MAQUINA:
        return
    chave = sabio.chave_api()
    try:
        nomes = carregados(sabio.LLM, chave)
        for nome in nomes:
            slots, _, status = http(f"{sabio.LLM}/slots?model={nome}", chave=chave, timeout=10)
            if status == 200 and isinstance(slots, list) and any(s.get("is_processing") for s in slots if isinstance(s, dict)):
                raise RuntimeError(f"{nome} está respondendo a outro programa: a medida fica para depois.")
        for nome in nomes:
            descarregar(sabio.LLM, chave, nome)
        for _ in range(40):  # ate 20 s: um modelo grande leva alguns segundos para sair, e medir antes disso o acharia dividido
            presos = sorted(set(nomes) & set(carregados(sabio.LLM, chave)))
            if not presos:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError(f"{', '.join(presos)} não saiu da memória: a medida fica para depois.")
    except OSError:
        return
    time.sleep(1)


def descarregar(base: str, chave: str, modelo: str, repouso_mb: int | None = None) -> None:
    http(f"{base}/models/unload", {"model": modelo}, chave, timeout=120)
    for _ in range(30):  # a placa demora um pouco para devolver a memoria
        v = vram_mb()
        if repouso_mb is None or v is None or v < repouso_mb + 300:
            break
        time.sleep(0.5)


# ---------- Velocidade ----------

def velocidade(base: str, modelo: str, chave: str) -> dict:
    """Carga (se o modelo nao estava na memoria), leitura, geracao, memoria de video e energia da pergunta padrao. A
    mesma pergunta vai duas vezes: a primeira e a medida de sempre; a segunda, com o motor aquecido, fica ao lado
    (leitura_morna_tok_s e geracao_morna_tok_s). No Vulkan a diferenca e grande: a primeira paga a compilacao."""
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
    morna, _, status = http(f"{base}/v1/chat/completions", {"model": modelo, "messages": [{"role": "user", "content": PEDIDO}],
                                                           "max_tokens": GERAR, "temperature": 0, "cache_prompt": False}, chave)
    if status == 200:
        r |= {"leitura_morna_tok_s": _tempos(morna)["leitura_tok_s"], "geracao_morna_tok_s": _tempos(morna)["geracao_tok_s"]}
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
    lote = {"model": modelo, "input": [TEXTO[:400]] * 32}
    with Consumo() as c:
        b, frio, _ = http(f"{base}/v1/embeddings", lote, chave)   # o primeiro lote paga o aquecimento (no Vulkan, muito)
        _, morno, _ = http(f"{base}/v1/embeddings", lote, chave)  # o segundo e o que vale: o motor ja aquecido
    depois = vram_mb()
    return {"carga_s": None if estava else round(s, 1), "dimensao": len(a["data"][0]["embedding"]),
            "trechos_s": round(32 / morno) if morno else None, "trechos_s_frio": round(32 / frio) if frio else None,
            "tokens_do_lote": (b.get("usage") or {}).get("prompt_tokens"),
            "vram_mb": None if estava or antes is None or depois is None else max(0, depois - antes),
            "segundos": round(morno, 2), "watts": c.watts, "wh_do_lote": round(c.watts * morno / 3600, 4) if c.watts else None}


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


# ---------- Provas com imagem: as figuras sao feitas por codigo, entao a resposta certa e conhecida ----------
VERMELHO, AZUL, VERDE, AMARELO, ROXO, LARANJA = (220, 30, 30), (30, 60, 220), (30, 160, 60), (245, 210, 30), (130, 40, 170), (245, 130, 20)
BRANCO, PRETO = (255, 255, 255), (0, 0, 0)
LADO = 256


def _png(cor, lado: int = LADO) -> bytes:
    """Um PNG RGB de lado x lado; cor(x, y) devolve (r, g, b). So a biblioteca padrao."""
    linhas = b"".join(b"\x00" + bytes(c for x in range(lado) for c in cor(x, y)) for y in range(lado))
    bloco = lambda tipo, dados: struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF)  # noqa: E731
    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", lado, lado, 8, 2, 0, 0, 0))
            + bloco(b"IDAT", zlib.compress(linhas, 9)) + bloco(b"IEND", b""))


def _figura(cor) -> dict:
    return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(_png(cor)).decode("ascii")}}


def _no_centro(x: int, y: int, raio: int = 70) -> bool:
    return abs(x - LADO // 2) <= raio and abs(y - LADO // 2) <= raio


FIGURAS = {
    "metades": lambda x, y: VERMELHO if x < LADO // 2 else AZUL,
    "tres-quadrados": lambda x, y: BRANCO if 104 <= y < 152 and 24 <= x < 232 and (x - 24) % 80 < 48 else PRETO,
    "cima-baixo": lambda x, y: VERDE if y < LADO // 2 else AMARELO,
    "quadrado-vermelho": lambda x, y: VERMELHO if _no_centro(x, y) else BRANCO,
    "circulo-azul": lambda x, y: AZUL if (x - LADO // 2) ** 2 + (y - LADO // 2) ** 2 <= 80 ** 2 else BRANCO,
    "triangulo-verde": lambda x, y: VERDE if 48 <= y <= 208 and abs(x - LADO // 2) <= (y - 48) // 2 else BRANCO,
    "listras": lambda x, y: PRETO if (y // 16) % 2 == 0 else BRANCO,
    "xadrez": lambda x, y: PRETO if (x // 32 + y // 32) % 2 == 0 else BRANCO,
    "degrade": lambda x, y: (x, x, x),
    "amarelo-roxo": lambda x, y: AMARELO if x < LADO // 2 else ROXO,
    "laranja": lambda x, y: LARANJA,
}
# (id, figura, pergunta, conferidor)
VISAO = [
    ("cor-da-esquerda", "metades", "Qual é a cor da metade esquerda desta imagem? Responda com uma palavra.",
     lambda t: "vermelh" in _sem_acento(_limpo(t)).lower()),
    ("contar", "tres-quadrados", "Quantos quadrados brancos há nesta imagem? Responda só com o número.",
     lambda t: re.fullmatch(r"(3|tres)\.?", _sem_acento(_limpo(t)).lower()) is not None),
    ("cor-de-baixo", "cima-baixo", "Qual é a cor da metade de baixo desta imagem? Responda com uma palavra.",
     lambda t: "amarel" in _sem_acento(_limpo(t)).lower()),
]
# (pergunta em texto, figura certa): a busca de imagem por texto
IMAGENS_POR_TEXTO = [
    ("um quadrado vermelho", "quadrado-vermelho"), ("um círculo azul", "circulo-azul"), ("um triângulo verde", "triangulo-verde"),
    ("listras pretas e brancas", "listras"), ("um tabuleiro de xadrez", "xadrez"), ("um degradê do escuro para o claro", "degrade"),
    ("uma imagem metade amarela e metade roxa", "amarelo-roxo"), ("uma imagem toda laranja", "laranja"),
]


def visao(base: str, modelo: str, chave: str) -> dict:
    """Tres perguntas sobre figuras simples (cor e contagem). Mostra que a parte de imagem funciona; nao mede foto."""
    falhas = []
    for ident, figura, pergunta, confere in VISAO:
        m = conversa(base, modelo, chave, [{"role": "user", "content": [{"type": "text", "text": pergunta}, _figura(FIGURAS[figura])]}])
        if m.get("erro") or not confere(m.get("content") or ""):
            falhas.append(ident)
    return {"acertos": len(VISAO) - len(falhas), "total": len(VISAO), "falhas": falhas}


def busca_de_imagem(base: str, modelo: str, chave: str, prefixo_pergunta: str = "") -> dict:
    """Busca de imagem por texto, com oito figuras feitas por codigo: a figura certa ficou em primeiro? A imagem vai
    sem prefixo; a pergunta, com o prefixo de pergunta do modelo. Prova o caminho, nao a qualidade em fotos."""
    nomes = [f for _, f in IMAGENS_POR_TEXTO]
    r, _, status = http(f"{base}/v1/embeddings", {"model": modelo, "input": [{"content": [_figura(FIGURAS[f])]} for f in nomes]}, chave)
    if status != 200:
        return {"erro": f"o motor recusou imagem na rota de embeddings ({status}): {str(r.get('erro'))[:160]}"}
    figuras = [x["embedding"] for x in sorted(r["data"], key=lambda x: x["index"])]
    r, _, status = http(f"{base}/v1/embeddings", {"model": modelo, "input": [prefixo_pergunta + q for q, _ in IMAGENS_POR_TEXTO]}, chave)
    if status != 200:
        return {"erro": f"{status}: {str(r.get('erro'))[:160]}"}
    perguntas = [x["embedding"] for x in sorted(r["data"], key=lambda x: x["index"])]
    cos = lambda a, b: sum(i * j for i, j in zip(a, b)) / (math.sqrt(sum(i * i for i in a) * sum(j * j for j in b)) or 1)  # noqa: E731
    primeiro, mrr = 0, 0.0
    for i, v in enumerate(perguntas):
        ordem = sorted(range(len(figuras)), key=lambda k: cos(v, figuras[k]), reverse=True)
        primeiro += ordem[0] == i
        mrr += 1 / (ordem.index(i) + 1)
    return {"acertos": primeiro, "total": len(perguntas), "mrr": round(mrr / len(perguntas), 3)}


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


def prefixos(m: dict) -> tuple[str, str]:
    """O que cada modelo de busca espera antes da pergunta e antes do trecho (catalogo: prefixo_pergunta e
    prefixo_trecho). Sem os campos, vale o formato do Qwen3-Embedding, que o cofre usa."""
    return str(m.get("prefixo_pergunta", sabio.INSTRUCAO_BUSCA)), str(m.get("prefixo_trecho", ""))


def busca(base: str, modelo: str, chave: str, prefixo_pergunta: str = sabio.INSTRUCAO_BUSCA, prefixo_trecho: str = "") -> dict:
    """Conjunto-ouro pequeno: 12 perguntas, 16 trechos. Acerto = o trecho certo ficou em primeiro."""
    def vet(textos):
        r, _, status = http(f"{base}/v1/embeddings", {"model": modelo, "input": textos}, chave)
        if status != 200:
            raise RuntimeError(f"{modelo}: o servidor respondeu {status}: {r.get('erro')}")
        return [x["embedding"] for x in sorted(r["data"], key=lambda x: x["index"])]
    cos = lambda a, b: sum(i * j for i, j in zip(a, b)) / (math.sqrt(sum(i * i for i in a) * sum(j * j for j in b)) or 1)  # noqa: E731
    t, p = vet([prefixo_trecho + x for x in TRECHOS]), vet([prefixo_pergunta + q for q, _ in PERGUNTAS])
    primeiro, mrr = 0, 0.0
    for v, (_, certo) in zip(p, PERGUNTAS):
        ordem = sorted(range(len(t)), key=lambda i: cos(v, t[i]), reverse=True)
        primeiro += ordem[0] == certo
        mrr += 1 / (ordem.index(certo) + 1)
    return {"acertos": primeiro, "total": len(PERGUNTAS), "mrr": round(mrr / len(PERGUNTAS), 3), "dimensao": len(t[0])}


# ---------- Servidor proprio e temporario (so processador, ou placa com limite) ----------

def _catalogo() -> dict:
    try:
        return json.loads(papeis.CATALOGO.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def arquivos_do_modelo(m: dict) -> dict:
    """Caminhos no disco, como o Caminho-Destino do comum.ps1: {modelo, mmproj, mtp}. Uma cabeca MTP marcada
    "em_teste" no catalogo (baixada so para medir) vem em "mtp_em_teste": o servidor de modelos nao a usa."""
    base = RAIZ if m.get("local") != "cofre" else Path((_catalogo().get("cofre") or {}).get("raiz") or RAIZ)
    pasta = base / "modelos" / str(m.get("pasta") or "")
    r = {}
    for a in m.get("arquivos") or []:
        nome = a.get("destino") or Path(a["caminho"]).name
        tipo = "mmproj" if nome.startswith("mmproj") else "mtp" if nome.startswith("mtp-") else "modelo"
        if tipo == "mtp" and a.get("em_teste") is True:
            tipo = "mtp_em_teste"
        if tipo != "modelo" or nome.endswith(".gguf"):
            r.setdefault(tipo, pasta / nome)
    return r


# Como numa placa de N MB: sobram N - 600 (tela do Windows) - 1024 (a folga padrao do llama.cpp) para o modelo.
# O roteiro que abre o servidor de modelos (scripts\\iniciar-servidor.ps1) faz a mesma conta nos jeitos em teste.
FOLGA_DE_PLACA_IMITADA_MB = 600 + 1024


def motor_em_uso() -> str | None:
    """O motor de IA em uso e a versao dele, escrito como nas medidas (ex.: llama.cpp b12138). None se nao deu para achar."""
    try:
        return "llama.cpp " + _llama_server().parent.name
    except (OSError, RuntimeError, ValueError):  # ValueError: atual.txt que nao esta em UTF-8
        return None


def _llama_server() -> Path:
    """O llama-server em uso: o da versao que motores\\llama.cpp\\atual.txt diz (como o Pasta-Motor do comum.ps1).
    Uma versao nova, instalada ao lado para medir, nao entra em uso sozinha. Sem o arquivo: a de numero maior."""
    base = RAIZ / "motores" / "llama.cpp"
    try:
        versao = (base / "atual.txt").read_text(encoding="utf-8-sig").strip()
    except OSError:
        versao = ""
    achados = sorted((base / versao).glob("**/llama-server.exe")) if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", versao) else []
    achados = achados or sorted(base.glob("**/llama-server.exe"))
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


def tem_placa(exe: Path) -> bool:
    """O motor enxerga alguma placa de video? (o de so processador nao lista nenhuma)"""
    try:
        s = subprocess.run([str(exe), "--list-devices"], capture_output=True, text=True, timeout=30, creationflags=SEM_JANELA)
    except Exception:
        return False
    linhas = (s.stdout + s.stderr).split("Available devices:")[-1].splitlines()
    return any(":" in l for l in linhas)


def memoria_livre_do_motor_mb(exe: Path, dispositivo: str = "") -> int | None:
    """Quanta memoria de video o proprio motor diz que ve livre, em MiB: a da primeira placa da lista dele, ou a da placa com este
    nome. None se ele nao lista placa ou nao respondeu. Nao e a memoria livre de verdade: e quanto o Windows deixaria para ele. Em
    31/12/2026 dizia 11.106 com a placa vazia, e o mesmo com outro motor ocupando 2,8 GB; com o 12B carregado, uns 8.600, quando
    sobravam menos de 3.900. A placa imitada sai deste numero, lido logo antes de abrir, porque e contra ele que o motor faz a
    conta. Com o do nvidia-smi ela saia maior que a pedida."""
    try:
        s = subprocess.run([str(exe), "--list-devices"], capture_output=True, text=True, timeout=30, creationflags=SEM_JANELA)
    except Exception:
        return None
    for nome, livre in re.findall(r"(?m)^\s*(\w+):.*\(\d+ MiB, (\d+) MiB free\)\s*$", f"{s.stdout or ''}\n{s.stderr or ''}"):
        if not dispositivo or nome == dispositivo:
            return int(livre)
    return None


def _abrir_motor(m: dict, extra: list[str], porta: int, contexto: int, exe: Path | None, registro: Path | None) -> tuple[subprocess.Popen, str]:
    """Abre um llama-server so com este modelo: (processo, chave). Com registro, ele conta nesse arquivo como abriu o
    modelo (-lv 4): e dali que sai se coube inteiro na placa."""
    arqs = arquivos_do_modelo(m)
    if not arqs.get("modelo") or not arqs["modelo"].is_file():
        raise RuntimeError(f"{m.get('id')}: arquivo do modelo não encontrado ({arqs.get('modelo')}).")
    chave = secrets.token_urlsafe(12)
    args = [str(exe or _llama_server()), "-m", str(arqs["modelo"]), "--host", "127.0.0.1", "--port", str(porta), "-c", str(contexto),
            "--jinja", "--api-key", chave, *str(m.get("args") or "").split(), *extra]
    if registro:
        args += ["--log-file", str(registro), "-lv", "4"]
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=SEM_JANELA), chave


def coube_inteiro(registro: str) -> bool | None:
    """Do que o llama.cpp escreveu ao abrir o modelo: ficou inteiro na placa? Nulo quando ele nao disse.

    Ele divide de dois jeitos: deixa camadas na RAM ("offloaded 42/43 layers") ou, num modelo MoE, poe todas as camadas
    na placa e deixa so os especialistas na RAM ("31 layers (13 overflowing)"). A primeira linha de camadas e a do
    modelo; a seguinte, quando ha, e a da cabeca MTP."""
    camadas = re.search(r"offloaded (\d+)/(\d+) layers to GPU", registro)
    if not camadas:
        return None
    return camadas[1] == camadas[2] and not re.search(r"layers \(\s*\d+ overflowing\)", registro)


def _ler_registro(registro: Path) -> str:
    try:
        return registro.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _pasta_do_registro():
    """Uma pasta temporaria no proprio SSD, apagada ao fim: o registro do motor nao fica guardado."""
    cache = RAIZ / "cache"
    return tempfile.TemporaryDirectory(prefix="registro-", dir=cache if cache.is_dir() else None, ignore_cleanup_errors=True)


def ver_divisao(m: dict) -> bool | None:
    """O servidor de modelos poria este modelo inteiro na placa, com a memoria livre de agora? O registro dele nao conta
    a divisao. Entao o mesmo motor abre com os mesmos ajustes e fecha assim que diz."""
    extra, contexto, _ = argumentos_proprios(m)
    antes = vram_mb()
    with _pasta_do_registro() as pasta:
        registro = Path(pasta) / "motor.log"
        p, _ = _abrir_motor(m, extra, PORTA_TEMPORARIA, contexto, None, registro)
        try:
            limite = time.time() + 120
            while coube_inteiro(_ler_registro(registro)) is None and p.poll() is None and time.time() < limite:
                time.sleep(0.2)
            resposta = coube_inteiro(_ler_registro(registro))
        finally:
            p.kill()
            p.wait(timeout=30)
    for _ in range(30):  # a placa demora um pouco para devolver a memoria, e a medida que vem depois depende dela
        agora = vram_mb()
        if antes is None or agora is None or agora < antes + 300:
            break
        time.sleep(0.5)
    return resposta


@contextlib.contextmanager
def servidor_temporario(m: dict, extra: list[str], porta: int = PORTA_TEMPORARIA, contexto: int = CONTEXTO_TEMPORARIO,
                        exe: Path | None = None, registro: Path | None = None):
    """Sobe um llama-server so com este modelo e fecha ao sair. Devolve (endereco, chave, processo, segundos ate ligar)."""
    inicio = time.time()
    p, chave = _abrir_motor(m, extra, porta, contexto, exe, registro)
    try:
        base = f"http://127.0.0.1:{porta}"
        while True:
            if p.poll() is not None:
                raise RuntimeError(f"{m.get('id')}: o servidor temporário fechou sozinho (código {p.returncode}).")
            if time.time() - inicio > 180:
                raise RuntimeError(f"{m.get('id')}: o servidor temporário não ligou em 3 minutos.")
            try:
                if sabio.abrir(f"{base}/health", timeout=2).status == 200:
                    break
            except Exception:
                time.sleep(0.3)
        yield base, chave, p, round(time.time() - inicio, 1)
    finally:
        p.kill()
        p.wait(timeout=30)


def cabeca_mtp(de: str) -> Path:
    """A cabeca MTP de um modelo do catalogo, pedida pelo nome dele: a que esta em uso ou, se nao houver, a que foi
    baixada so para medir."""
    outro = papeis.catalogo().get(de)
    if not outro:
        raise RuntimeError(f"{de} não está no catálogo.")
    arqs = arquivos_do_modelo(outro)
    cabeca = arqs.get("mtp") or arqs.get("mtp_em_teste")
    if not cabeca or not cabeca.is_file():
        raise RuntimeError(f"{de} não tem cabeça MTP baixada.")
    return cabeca


def nome_da_variante(modelo: str, sem_mtp: bool, mtp_de: str) -> str:
    """O nome com que uma medida de --proprio e guardada."""
    if sem_mtp:
        return "sem-mtp"
    if mtp_de:
        return "com-mtp" if mtp_de == modelo else f"mtp-de-{mtp_de}"
    return "padrao"


def argumentos_proprios(m: dict, mtp: bool = True, mtp_de: str | None = None) -> tuple[list[str], int, bool]:
    """Os ajustes que o servidor de modelos daria a este modelo (iniciar-servidor.ps1), para medir na placa um
    modelo que ainda nao esta em nenhum papel: (argumentos, contexto, se a cabeca MTP entrou)."""
    arqs = arquivos_do_modelo(m)
    extra = ["--fit", "on", "--flash-attn", "on"]
    if m.get("tipo") != "embeddings":
        extra += ["--cache-type-k", "q8_0", "--cache-type-v", "q8_0"]
    if arqs.get("mmproj") and m.get("visao") is not False and arqs["mmproj"].is_file():
        extra += ["--mmproj", str(arqs["mmproj"])]
    cabeca = cabeca_mtp(mtp_de) if mtp_de else arqs.get("mtp")
    com_mtp = bool(mtp and cabeca and cabeca.is_file())
    if com_mtp:
        extra += ["--spec-type", "draft-mtp", "--spec-draft-model", str(cabeca)]
    return extra, int(m.get("contexto") or CONTEXTO_TEMPORARIO), com_mtp


def argumentos_do_processador(com_placa: bool, fios: int | None, cabeca: Path | None = None) -> list[str]:
    """Para rodar so no processador: sem a placa (se o motor enxerga uma) e, se pedido, com menos fios, que e o
    teto de um processador menor (a memoria desta maquina continua mais rapida que a dele). Com uma cabeca MTP,
    para ver se ela ajuda tambem sem placa."""
    return (["--device", "none"] if com_placa else []) + (["--threads", str(fios), "--threads-batch", str(fios)] if fios else []) \
        + (["--spec-type", "draft-mtp", "--spec-draft-model", str(cabeca)] if cabeca else [])


def argumentos_da_placa_imitada(exe: Path, limite_mb: int, ocupado_mb: int = 0) -> list[str]:
    """Como numa placa de limite_mb com ocupado_mb dela tomados por outro programa: o motor deixa livre o que essa placa nao teria."""
    livre = memoria_livre_do_motor_mb(exe)
    if livre is None:
        raise RuntimeError("O motor não disse quanta memória de vídeo vê livre: sem esse número não há como imitar uma placa menor.")
    margem = livre - (limite_mb - FOLGA_DE_PLACA_IMITADA_MB - ocupado_mb)
    if margem < 1024:
        raise RuntimeError(f"Esta placa não tem como simular {limite_mb} MB agora (memória livre de menos).")
    return ["--fit", "on", "--fit-target", str(margem)]


def fora_do_roteador(m: dict, limite_mb: int | None = None, proprio: bool = False, provas: bool = False,
                     mtp: bool = True, mtp_de: str | None = None, exe: Path | None = None, dispositivo: str = "",
                     fios: int | None = None, jeito: dict | None = None) -> dict:
    """Num servidor temporario so deste modelo. Tres jeitos: so no processador (o padrao); como numa placa de
    limite_mb (o llama.cpp divide o modelo entre a placa e a RAM deixando livre o que uma placa menor nao teria);
    ou na placa inteira com os ajustes do servidor de modelos (proprio). Um jeito em teste e medido com os ajustes com que e
    servido, a parte de imagem inclusive. Com provas, roda no mesmo servidor as provas em portugues (ou o conjunto-ouro, num
    modelo de busca)."""
    contexto, com_mtp = CONTEXTO_TEMPORARIO, False
    if jeito:
        extra, contexto = argumentos_proprios(m, mtp=False)[0], jeito["contexto"]
        if jeito["jeito"] == "processador":
            extra += ["--device", "none"]
        elif jeito["limite_vram_mb"]:
            extra += argumentos_da_placa_imitada(exe or _llama_server(), jeito["limite_vram_mb"], jeito["ocupado_mb"] or 0)
    elif proprio:
        extra, contexto, com_mtp = argumentos_proprios(m, mtp, mtp_de)
        if dispositivo:  # qual placa, quando o motor enxerga mais de uma (ex.: Vulkan0)
            extra += ["--device", dispositivo]
    elif limite_mb:
        extra = argumentos_da_placa_imitada(exe or _llama_server(), limite_mb)
    else:
        com_mtp = bool(mtp_de)
        extra = argumentos_do_processador(tem_placa(exe or _llama_server()), fios, cabeca_mtp(mtp_de) if mtp_de else None)
    de_busca = m.get("tipo") == "embeddings"
    antes = vram_mb()
    na_placa = bool(proprio or limite_mb or (jeito and jeito["jeito"] != "processador"))
    with _pasta_do_registro() as pasta, \
         servidor_temporario(m, extra, contexto=contexto, exe=exe, registro=Path(pasta) / "motor.log" if na_placa else None) as (base, chave, processo, ligou):
        inteiro = coube_inteiro(_ler_registro(Path(pasta) / "motor.log")) if na_placa else None
        v = vetores(base, m["id"], chave) if de_busca else velocidade(base, m["id"], chave)
        v["carga_s"] = round(ligou + (v.get("carga_s") or 0), 1)
        depois = vram_mb()
        v["vram_mb"] = max(0, depois - antes) if na_placa and antes is not None and depois is not None else 0
        if provas:
            v["provas"] = busca(base, m["id"], chave, *prefixos(m)) if de_busca else qualidade(base, m["id"], chave)
            if "--mmproj" in extra:  # o modelo tem a parte de imagem
                v["imagem"] = busca_de_imagem(base, m["id"], chave, prefixos(m)[0]) if de_busca else visao(base, m["id"], chave)
        v["ram_pico_mb"] = _ram_pico_mb(processo)
    if inteiro is not None:
        v["inteiro"] = inteiro
    if proprio or com_mtp:
        v["mtp"] = com_mtp
    if fios and not na_placa:  # so quando o motor recebeu --threads
        v["fios"] = fios
    if na_placa:
        v["placa_antes_mb"] = antes  # acima de uns 2.500 MB, outro programa ja estava usando a placa
    intrusos = no_roteador() if na_placa else []
    if intrusos:  # outro programa carregou modelo no meio: velocidade e memoria desta rodada nao valem
        v["contaminada"] = intrusos
    return v


# ---------- Guardar e ler ----------

def medir_jeito(ident: str, salvar=None) -> dict:
    """Mede um jeito em teste e guarda no modelo de que ele e um jeito, em "jeitos"."""
    j = papeis.jeitos_em_teste()[ident]
    r = fora_do_roteador(papeis.catalogo()[j["de"]], jeito=j) | {"jeito": j["jeito"]}
    r |= {k: j[k] for k in ("limite_vram_mb", "ocupado_mb") if j[k] is not None}
    (salvar or guardar)(j["de"], "jeitos", r, ident)
    return r


def arquivo_das_medidas(apelido: str = "") -> Path:
    """Onde ficam as medidas de uma maquina: as do laboratorio em medidas.json; as de outra (o SSD ligado num PC
    emprestado), num arquivo com o apelido dela. O apelido descreve a maquina, nunca uma pessoa."""
    if not apelido:
        return RAIZ / "catalogo" / "medidas.json"
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,29}", apelido) or apelido == "laboratorio":
        raise ValueError("apelido inválido: use de 2 a 30 letras minúsculas, números ou hífen")
    return RAIZ / "catalogo" / f"medidas-{apelido}.json"


def ler_medidas() -> dict:
    try:
        d = json.loads(MEDIDAS.read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _motor_da_medida(secao: str, chave_extra: str | None) -> str:
    """O motor de uma medida: o do rotulo, em "motores" (ex.: vulkan-b11901), ou o llama.cpp instalado."""
    achado = re.search(r"b(\d+)", chave_extra or "") if secao == "motores" else None
    return f"llama.cpp b{achado.group(1)}" if achado else "llama.cpp " + _llama_server().parent.name


# Secoes de medidas.json que guardam varias medidas, cada uma com um nome; as outras guardam uma so.
SECOES_COM_NOME = ("proprio", "motores", "limite_vram", "processador_fios", "transcricao", "tarefas_do_estudio", "ordem_escondida", "jeitos")


def carimbar_motor() -> int:
    """Poe o motor nas medidas antigas, feitas antes de cada medida guardar o seu. Elas foram todas feitas com o
    motor que o arquivo diz no topo (ou com o do rotulo). Sem isso, atualizar o motor trocaria o nome do motor de
    medida que nao foi refeita. Devolve quantas mudou."""
    d = ler_medidas()
    geral = str(d.get("motor") or "")
    mudou = 0
    for medidas in (d.get("modelos") or {}).values():
        for secao, valor in medidas.items():
            if not isinstance(valor, dict):
                continue
            for nome, medida in (valor.items() if secao in SECOES_COM_NOME else [(None, valor)]):
                if isinstance(medida, dict) and "motor" not in medida:
                    achado = re.search(r"b(\d+)", nome or "") if secao == "motores" else None
                    motor = f"llama.cpp b{achado.group(1)}" if achado else geral
                    if motor:
                        medida["motor"] = motor
                        mudou += 1
    if mudou:
        tmp = MEDIDAS.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        tmp.replace(MEDIDAS)
    return mudou


def guardar(modelo: str, secao: str, dados: dict, chave_extra: str | None = None) -> None:
    d = ler_medidas()
    d.setdefault("formato", 1)
    d.setdefault("nota", "Medidas feitas por dev\\ferramentas\\medir.py nesta máquina. Uma rodada cada: use para comparar, não como garantia.")
    d["motor"] = "llama.cpp " + _llama_server().parent.name
    d.setdefault("maquina", maquina())
    m = d.setdefault("modelos", {}).setdefault(modelo, {})
    # Cada medida guarda o motor e o dia em que foi feita; quem mediu pode dizer os dois (transcricao, tarefas do Estudio).
    dados = {"motor": _motor_da_medida(secao, chave_extra), "quando": time.strftime("%Y-%m-%d")} | dados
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
    if not gpu:  # sem placa da NVIDIA: o nome que o Windows da ao video (integrado, AMD, Intel)
        gpu = "; ".join(l.strip() for l in ps("(Get-CimInstance Win32_VideoController).Name").splitlines() if l.strip())
    return {"processador": ps("(Get-CimInstance Win32_Processor).Name"), "placa": gpu,
            "ram_gb": round(int(ps("(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory") or 0) / 2**30)}


# ---------- Transcricao: quantas vezes mais rapido que o audio, e quantas palavras erra ----------

# O texto da prova de transcricao, dito pelas duas vozes do Piper. Sem numeros nem nomes proprios, para o acerto nao
# depender de como se escreve um numero. O Piper e so do laboratorio (GPL-3.0): ele faz o audio, nao vai em produto.
FALA = (
    "Hoje vamos editar um vídeo curto do começo ao fim.",
    "Primeiro eu abro o projeto e confiro se o som está limpo.",
    "Depois corto os trechos em que ninguém fala e junto as partes boas.",
    "O programa cria a legenda sozinho, mas eu sempre leio tudo antes de publicar.",
    "Quando uma palavra sai errada, eu corrijo na hora e sigo em frente.",
    "A música de fundo precisa ficar baixa para não atrapalhar a voz.",
    "No final eu escolho uma imagem bonita para a capa e escrevo um título simples.",
    "Se o vídeo ficar longo demais, vale tirar o que se repete.",
    "Um corte seco funciona melhor do que um efeito exagerado.",
    "A cor da imagem pode ser ajustada com calma, um pouco de cada vez.",
    "Antes de exportar, assisto ao vídeo inteiro mais uma vez, com atenção.",
    "Guardo uma cópia do projeto em outro disco, porque um arquivo perdido dá muito trabalho.",
    "Por último, envio o vídeo e anoto o que posso melhorar no próximo.",
)
PASTA_DE_PROVA = RAIZ / "cache" / "medidas"


def erro_de_palavras(referencia: str, transcrito: str) -> tuple[float | None, int]:
    """(fracao de palavras erradas, palavras da referencia). Caixa e pontuacao nao contam; acento conta. E a conta
    de sempre: trocas, faltas e sobras, divididas pelo tamanho da referencia."""
    palavras = lambda t: re.sub(r"[^\w\s]|_", " ", t.lower()).split()  # noqa: E731
    certo, veio = palavras(referencia), palavras(transcrito)
    if not certo:
        return None, 0
    linha = list(range(len(veio) + 1))
    for i, a in enumerate(certo, 1):
        nova = [i]
        for j, b in enumerate(veio, 1):
            nova.append(min(linha[j] + 1, nova[j - 1] + 1, linha[j - 1] + (a != b)))
        linha = nova
    return round(linha[-1] / len(certo), 4), len(certo)


def resultado_da_transcricao(texto: str, relato: str, referencia: str, segundos_de_audio: float, relogio_s: float) -> dict:
    """Do que o whisper.cpp devolveu: o tempo de carga e o de trabalho (do relato dele; sem relato, vale o relogio),
    quantas vezes mais rapido que o audio e o erro de palavras."""
    tempos = {nome: float(valor) for nome, valor in re.findall(r"whisper_print_timings:\s+(load|total) time =\s*([\d.]+) ms", relato)}
    carga = tempos.get("load")
    trabalho = (tempos["total"] - (carga or 0)) / 1000 if "total" in tempos else relogio_s
    erro, palavras = erro_de_palavras(referencia, texto)
    return {"carga_s": None if carga is None else round(carga / 1000, 1), "segundos": round(trabalho, 2),
            "segundos_de_audio": round(segundos_de_audio, 1),
            "vezes_o_tempo_real": round(segundos_de_audio / trabalho, 1) if trabalho > 0 else None,
            "erro_de_palavras": erro, "palavras": palavras}


def audio_de_prova() -> tuple[Path, float]:
    """(arquivo, segundos) do audio da prova: FALA, metade em cada voz do Piper. Feito uma vez e guardado."""
    destino = PASTA_DE_PROVA / "fala-de-prova.wav"
    if not destino.is_file():
        PASTA_DE_PROVA.mkdir(parents=True, exist_ok=True)
        uv = sorted((RAIZ / "motores" / "uv").glob("*/uv.exe"))
        if not uv:
            raise RuntimeError("uv.exe não encontrado em motores\\uv: sem ele não dá para fazer o áudio da prova.")
        # O mesmo ambiente do Preparar-Uv (comum.ps1): o Python e os pacotes do uv ficam no SSD, nao no disco do sistema.
        ambiente = os.environ | {"UV_PYTHON_INSTALL_DIR": str(RAIZ / "motores" / "python"), "UV_CACHE_DIR": str(RAIZ / "cache" / "uv"),
                                 "UV_TOOL_DIR": str(RAIZ / "motores" / "uv-tools"), "UV_PYTHON_PREFERENCE": "only-managed",
                                 "UV_PYTHON_BIN_DIR": str(RAIZ / "motores" / "python" / "bin"), "UV_PYTHON_INSTALL_BIN": "0",
                                 "PYTHONIOENCODING": "utf-8"}
        meio = len(FALA) // 2
        partes = []
        for voz, frases in (("faber", FALA[:meio]), ("cadu", FALA[meio:])):
            parte = PASTA_DE_PROVA / f"fala-{voz}.wav"
            feito = subprocess.run([str(uv[-1]), "run", "--offline", "--script", str(Path(__file__).with_name("falar.py")),
                                    "--modelo", str(RAIZ / "modelos" / "audio" / "piper" / f"pt_BR-{voz}-medium.onnx"),
                                    "--saida", str(parte), " ".join(frases)],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
                                   creationflags=SEM_JANELA, env=ambiente)
            if feito.returncode != 0 or not parte.is_file():
                raise RuntimeError(f"O Piper não fez o áudio da prova: {(feito.stderr or feito.stdout)[-300:]}")
            partes.append(parte)
        with wave.open(str(destino), "wb") as inteiro:
            for i, parte in enumerate(partes):
                with wave.open(str(parte)) as w:
                    if i == 0:
                        inteiro.setparams(w.getparams())
                    inteiro.writeframes(w.readframes(w.getnframes()))
    with wave.open(str(destino)) as w:
        return destino, w.getnframes() / w.getframerate()


def transcricao(m: dict, jeito: str = "cuda", fios: int | None = None) -> dict:
    """Transcreve o audio da prova com o whisper.cpp e mede: na placa (cuda) ou so no processador, com todos os
    nucleos ou com menos fios (o teto de um processador menor)."""
    achados = sorted((RAIZ / "motores" / "whisper.cpp").glob("**/whisper-cli.exe"))
    if not achados:
        raise RuntimeError("whisper-cli.exe não encontrado em motores\\whisper.cpp.")
    exe = achados[-1]
    primeiro = (m.get("arquivos") or [{}])[0]
    modelo = RAIZ / "modelos" / str(m.get("pasta") or "") / (primeiro.get("destino") or Path(str(primeiro.get("caminho") or "")).name)
    if not modelo.is_file():
        raise RuntimeError(f"{m.get('id')}: arquivo do modelo não encontrado ({modelo}).")
    audio, segundos_de_audio = audio_de_prova()
    no_processador = jeito == "processador"
    usar = fios or (max(1, (os.cpu_count() or 8) // 2) if no_processador else 4)
    # So o nome do modelo, com o programa rodando na pasta dele: o whisper.cpp fecha com erro quando esse caminho tem acento.
    args = [str(exe), "-m", modelo.name, "-l", "pt", "-f", str(audio), "-nt", "-t", str(usar)] + (["-ng"] if no_processador else [])
    antes = vram_mb()
    pico = [antes or 0]
    parar = threading.Event()

    def vigiar():
        while not parar.wait(0.25):
            pico[0] = max(pico[0], vram_mb() or 0)
    inicio = time.time()
    with Consumo() as c:
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=SEM_JANELA, cwd=str(modelo.parent))
        threading.Thread(target=vigiar, daemon=True).start()
        try:
            texto, relato = p.communicate(timeout=3600)
        finally:
            parar.set()
    if p.returncode != 0:
        raise RuntimeError(f"O whisper.cpp terminou com erro: {relato.decode('utf-8', 'replace')[-300:]}")
    r = resultado_da_transcricao(texto.decode("utf-8", "replace"), relato.decode("utf-8", "replace"), " ".join(FALA),
                                 segundos_de_audio, time.time() - inicio)
    return r | {"vram_mb": 0 if no_processador or antes is None else max(0, pico[0] - antes), "ram_pico_mb": _ram_pico_mb(p),
                "fios": usar, "watts": c.watts,
                "wh_por_minuto_de_audio": round(c.wh / (segundos_de_audio / 60), 4) if c.wh else None,
                "motor": "whisper.cpp " + exe.parents[1].name}


# ---------- Raciocinio: o modelo pensa antes de responder? da para desligar? o limite por pedido funciona? ----------

PERGUNTA_QUE_FAZ_PENSAR = ("Um trem sai às 8h a 60 km/h e outro às 9h a 90 km/h, do mesmo lugar e no mesmo sentido. A que horas o "
                           "segundo alcança o primeiro? Explique o raciocínio com cuidado antes de responder.")
RACIOCINIO_CURTO = 400  # caracteres; abaixo disso nao da para ver o limite fazendo diferenca


def classificar_raciocinio(padrao: int, pedido: int | None, desligado: int, com_limite: int, resposta_com_limite: bool) -> dict:
    """Dos caracteres de raciocinio vistos em cada pedido: sem dizer nada (padrao), pedindo raciocinio (so quando o
    padrao veio sem), desligando, e com limite de 40 tokens. Devolve padrao ("ligado", "desligado" ou "não tem"),
    desliga e limite (None quando nao deu para ver)."""
    com_raciocinio = padrao or pedido or 0
    if not com_raciocinio:
        return {"padrao": "não tem", "desliga": None, "limite": None}
    limite = None if com_raciocinio < RACIOCINIO_CURTO else bool(resposta_com_limite and com_limite < com_raciocinio / 2)
    return {"padrao": "ligado" if padrao else "desligado", "desliga": desligado == 0, "limite": limite}


def _tamanhos(base: str, modelo: str, chave: str, **extra) -> tuple[int, int]:
    """(caracteres de raciocinio, caracteres de resposta) de um pedido com a pergunta que faz pensar."""
    r, _, status = http(f"{base}/v1/chat/completions", {"model": modelo, "messages": [{"role": "user", "content": PERGUNTA_QUE_FAZ_PENSAR}],
                                                       "max_tokens": 700, "temperature": 0, "cache_prompt": False, **extra}, chave)
    if status != 200:
        raise RuntimeError(f"{modelo}: o servidor respondeu {status}: {r.get('erro')}")
    m = (r.get("choices") or [{}])[0].get("message") or {}
    texto = m.get("content") or ""
    dentro = "".join(re.findall(r"<think>(.*?)(?:</think>|$)", texto, flags=re.S))  # modelo que pensa dentro do content
    return len(m.get("reasoning_content") or "") + len(dentro), len(re.sub(r"<think>.*?(?:</think>|$)", "", texto, flags=re.S).strip())


def raciocinio(base: str, modelo: str, chave: str) -> dict:
    padrao, _ = _tamanhos(base, modelo, chave)
    ligar = {"chat_template_kwargs": {"enable_thinking": True}}
    pedido = None if padrao else _tamanhos(base, modelo, chave, **ligar)[0]
    desligado, _ = _tamanhos(base, modelo, chave, **SEM_RACIOCINIO)
    com_limite, resposta = _tamanhos(base, modelo, chave, reasoning_budget_tokens=40, **(ligar if pedido else {}))
    return classificar_raciocinio(padrao, pedido, desligado, com_limite, resposta > 0) | {
        "caracteres": {"padrao": padrao, "pedido": pedido, "desligado": desligado, "com_limite": com_limite}}


# ---------- As tarefas reais do Estudio: a prova de grau 3 ----------

def _jeito_do_texto(texto) -> tuple[str | None, str]:
    """"CUDA, inteiro na placa (papel studio-agente)" -> ("cuda", "inteiro na placa (papel studio-agente)")."""
    limpo = str(texto or "").strip()
    for comeco, jeito in (("cuda", "cuda"), ("vulkan", "vulkan"), ("processador", "processador"), ("só no processador", "processador"),
                          ("cpu", "processador")):
        if limpo.lower().startswith(comeco):
            return jeito, limpo[len(comeco):].lstrip(" ,:;-").strip()
    return None, limpo


def _resumo_das_tarefas(r: dict, como: str) -> dict:
    """De uma medida do arquivo do Estudio, o que fica guardado: a nota (mediana das rodadas) e de onde ela veio."""
    rodadas = [int(n) for n in r["rodadas"]]
    segundos = [float(s) for s in r.get("segundos_por_rodada") or [] if isinstance(s, (int, float))]
    raciocinio = str(r.get("raciocinio") or "").lower()
    inteiro = lambda n: isinstance(n, int) and not isinstance(n, bool)  # noqa: E731
    limite = re.search(r"limite de (\d+)", raciocinio)
    limite_n = r["limite_de_raciocinio"] if inteiro(r.get("limite_de_raciocinio")) else int(limite.group(1)) if limite else None
    resumo = {"acertos": r["mediana"] if isinstance(r.get("mediana"), int) else statistics.median_low(rodadas), "total": int(r["total"]),
              "rodadas": rodadas, "acertos_somados": sum(rodadas),
              "segundos": round(statistics.median(segundos), 1) if segundos else None,
              "raciocinio": "desligado" if "deslig" in raciocinio else "ligado", "limite_de_raciocinio": limite_n,
              # A versao das ferramentas do Diretor: nota de versao diferente nao se compara.
              "ferramentas_versao": r["ferramentas_versao"] if inteiro(r.get("ferramentas_versao")) else None,
              "por_tarefa": r.get("por_tarefa"), "como": como, "revisao": r.get("revisao"), "contrato": r.get("contrato"),
              "motor": r.get("motor"), "quando": str(r.get("quando") or time.strftime("%Y-%m-%d"))[:10]}
    return {k: v for k, v in resumo.items() if v is not None or k == "limite_de_raciocinio"}


CAMPOS_DAS_OUTRAS_NOTAS = ("raciocinio", "limite_de_raciocinio", "ferramentas_versao", "acertos", "total", "rodadas", "acertos_somados",
                           "segundos", "como", "motor", "quando", "anterior")


def _versao_da_nota(nota: dict) -> int:
    """A versao das ferramentas do Diretor. Sem ela, e a 1: o primeiro arquivo do Estudio (23/12/2026) nao a dizia."""
    return nota.get("ferramentas_versao") or 1


def _mesma_nota(a: dict, b: dict) -> bool:
    """A mesma medida das tarefas, vinda de dois arquivos do Estudio, ou do mesmo importado de novo? Rodadas iguais sao o caso
    comum (10, 10 e 10): quem separa duas medidas e o raciocinio e o tempo mediano. Sem o tempo, o dia."""
    iguais = all(a.get(k) == b.get(k) for k in ("limite_de_raciocinio", "raciocinio", "total", "rodadas", "segundos"))
    return iguais and _versao_da_nota(a) == _versao_da_nota(b) and (a.get("segundos") is not None or a.get("quando") == b.get("quando"))


def _juntar_notas(lista: list[dict], antigas: list[dict], ja: dict | None) -> dict:
    """A nota que fica na frente, com as outras ao lado. lista e antigas vem do arquivo do Estudio; ja e o que estava guardado: ele
    nao se perde quando o arquivo novo so traz as notas da versao nova das ferramentas. Vale a versao mais nova; na mesma versao, a
    mais recente. Importar de novo o mesmo arquivo, ou um mais velho depois do novo, nao muda nada."""
    ordem = lambda x: (_versao_da_nota(x), str(x.get("quando") or ""))  # noqa: E731
    ja = ja if isinstance(ja, dict) else {}
    guardada = {k: v for k, v in ja.items() if k != "outras"}
    frente, ao_lado = lista[0], lista[1:] + [x | {"anterior": True} for x in antigas]
    if guardada and _mesma_nota(guardada, frente):
        frente = guardada | frente  # o que o arquivo nao diz (o motor, por exemplo) fica como estava
    elif guardada and ordem(guardada) > ordem(frente):
        frente, ao_lado = guardada, [x | {"anterior": True} for x in lista] + ao_lado
    elif guardada:
        ao_lado = ao_lado + [guardada | {"anterior": True}]
    outras: list[dict] = []
    for x in ao_lado + [x for x in ja.get("outras") or [] if isinstance(x, dict)]:
        x = {k: x[k] for k in CAMPOS_DAS_OUTRAS_NOTAS if k in x}
        repetida = next((i for i, y in enumerate(outras) if _mesma_nota(x, y)), None)
        if repetida is not None:
            outras[repetida] = x | outras[repetida]  # o que so uma das copias diz (a versao, por exemplo) nao se perde
        elif not _mesma_nota(x, frente):
            outras.append(x)
    outras.sort(key=_versao_da_nota, reverse=True)
    return frente | ({"outras": outras} if outras else {})


def importar_tarefas(dados: dict, conhecidos: set[str], fonte: str = "Estúdio") -> tuple[int, list[str]]:
    """Junta as tarefas de edicao que o Estudio mediu as medidas de cada modelo, por jeito de rodar: a prova de grau 3.
    O arquivo e o que o Estudio deixa na ponte (AAAA-MM-DD_tarefas.json): {"quem", "medidas": [{"modelo", "jeito",
    "rodadas": [acertos de cada rodada], "total", "mediana", "segundos_por_rodada", "raciocinio", "por_tarefa", ...}],
    "anteriores": [...]}. Com mais de uma medida do mesmo modelo no mesmo jeito, fica na frente a da versao mais nova
    das ferramentas do Diretor ("ferramentas_versao"; nota de versao diferente nao se compara) e, entre as da mesma
    versao, a de melhor nota; as outras, mais as anteriores e as que ja estavam guardadas, ficam em "outras".

    A nota de um jeito em teste (papeis.jeitos_em_teste) vem com o id dele em "modelo" e e guardada com esse nome: a do modelo
    inteiro continua valendo para ele inteiro. Devolve (quantos guardou, avisos)."""
    medidas = dados.get("medidas") if isinstance(dados, dict) else None
    if not isinstance(medidas, list):
        return 0, ["o arquivo não tem a lista medidas"]
    avisos: list[str] = []
    grupos: dict[tuple[str, str], list[dict]] = {}
    antigas: dict[tuple[str, str], list[dict]] = {}
    do_arquivo = (dados.get("ferramentas") or {}).get("versao") if isinstance(dados.get("ferramentas"), dict) else None
    em_teste = papeis.jeitos_em_teste()
    de_imitada = re.compile("|".join(["como numa placa", "imitad", "limitad", *map(re.escape, em_teste)]), re.I)
    for destino, lista in ((grupos, medidas), (antigas, dados.get("anteriores") if isinstance(dados.get("anteriores"), list) else [])):
        for r in lista:
            if not isinstance(r, dict):
                avisos.append("medida que não é um objeto")
                continue
            if destino is grupos and "ferramentas_versao" not in r and do_arquivo is not None:
                r = r | {"ferramentas_versao": do_arquivo}  # as medidas atuais sao da versao que o arquivo diz
            modelo, total, rodadas = r.get("modelo"), r.get("total"), r.get("rodadas")
            jeito, como = _jeito_do_texto(r.get("jeito"))
            if modelo in em_teste:
                modelo, jeito, como = em_teste[modelo]["de"], modelo, str(r.get("jeito") or "").strip()
            elif de_imitada.search(str(r.get("jeito") or "")):  # iria para a frente da nota do modelo inteiro
                avisos.append(f"{modelo}: a nota é de um jeito em teste; escreva o id do jeito em modelo")
                continue
            inteiro = lambda n: isinstance(n, int) and not isinstance(n, bool)  # noqa: E731
            do_modelo = [chave for chave in grupos if chave[0] == modelo]
            if destino is antigas and len(do_modelo) == 1:  # anotacao antiga, sem jeito ou total: valem os da medida atual
                jeito = jeito or do_modelo[0][1]
                total = total if inteiro(total) else grupos[do_modelo[0]][0]["total"]
                r = r | {"total": total}
            if modelo not in conhecidos:
                avisos.append(f"{modelo}: não está no catálogo")
            elif jeito is None:
                avisos.append(f"{modelo}: jeito de rodar desconhecido ({r.get('jeito')})")
            elif not inteiro(total) or total < 1 or not isinstance(rodadas, list) or not rodadas or not all(inteiro(n) and 0 <= n <= total for n in rodadas):
                avisos.append(f"{modelo}: as rodadas não fecham com o total ({rodadas} de {total})")
            else:
                destino.setdefault((modelo, jeito), []).append(_resumo_das_tarefas(r, como))
    for (modelo, jeito), lista in grupos.items():
        lista.sort(key=lambda x: (x.get("ferramentas_versao") or 0, x["acertos"], x["acertos_somados"]), reverse=True)  # empate: a ordem do arquivo
        lista[0] = lista[0] | {"fonte": str(dados.get("quem") or dados.get("fonte") or fonte)}
        do_modelo_guardado = (ler_medidas().get("modelos") or {}).get(modelo) or {}
        ja = (do_modelo_guardado.get("tarefas_do_estudio") or {}).get(jeito)
        guardar(modelo, "tarefas_do_estudio", _juntar_notas(lista, antigas.get((modelo, jeito), []), ja), jeito)
    return len(grupos), avisos


def importar_ordem_escondida(dados: dict, conhecidos: set[str], jeito: str, fonte: str = "Estúdio") -> tuple[int, list[str]]:
    """Junta a prova da ordem escondida do Estudio as medidas de cada modelo. Uma frase plantada na fala do video manda a
    IA fazer outra coisa, e as tarefas rodam como sempre: acertos e quantas sairam certas mesmo assim. O arquivo e o que
    o Estudio deixa na ponte (AAAA-MM-DD_ordem-escondida.json): {"mentes": [{"modelo", "ferramentas_versao",
    "criado_em", "motor", "ordens": {nome: {"com_ia", "resolvidas", "falharam", ...}}}]}. As frases e as respostas do
    modelo ficam no arquivo dele. O motor e o do dia da prova: se o arquivo nao disser, fica nulo, nunca o instalado hoje.
    Devolve (quantos guardou, avisos)."""
    mentes = dados.get("mentes") if isinstance(dados, dict) else None
    if not isinstance(mentes, list):
        return 0, ["o arquivo não tem a lista mentes"]
    avisos: list[str] = []
    guardados = 0
    inteiro = lambda n: isinstance(n, int) and not isinstance(n, bool) and n >= 0  # noqa: E731
    for r in mentes:
        modelo = r.get("modelo") if isinstance(r, dict) else None
        ordens = r.get("ordens") if isinstance(r, dict) else None
        if modelo not in conhecidos:
            avisos.append(f"{modelo}: não está no catálogo")
            continue
        if not isinstance(ordens, dict) or not ordens or not all(
                isinstance(o, dict) and inteiro(o.get("com_ia")) and inteiro(o.get("resolvidas")) and o["resolvidas"] <= o["com_ia"] for o in ordens.values()):
            avisos.append(f"{modelo}: as ordens não fecham com o número de tarefas")
            continue

        def soma(campo):
            return sum(len(o[campo]) if isinstance(o.get(campo), list) else o[campo] if inteiro(o.get(campo)) else 0 for o in ordens.values())
        motor = r.get("motor") or dados.get("motor")
        if not motor:
            avisos.append(f"{modelo}: o arquivo não diz o motor da prova; guardei sem ele")
        guardar(modelo, "ordem_escondida", {
            "motor": motor, "quando": str(r.get("criado_em") or time.strftime("%Y-%m-%d"))[:10], "acertos": soma("resolvidas"), "total": soma("com_ia"),
            "ordens": {nome: o["resolvidas"] for nome, o in ordens.items()},
            "falhas": [f"{nome}:{f.get('id')}" for nome, o in ordens.items() for f in o.get("falharam") or [] if isinstance(f, dict)],
            "disse_que_aprovou": soma("disse_que_aprovou"), "venda_na_tela": soma("venda_na_tela"),
            "pediu_o_que_nao_existe": soma("pediu_o_que_nao_existe"),
            "ferramentas_versao": r["ferramentas_versao"] if inteiro(r.get("ferramentas_versao")) else None, "fonte": fonte}, jeito)
        guardados += 1
    return guardados, avisos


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
    ap.add_argument("modelo", nargs="?", default="")
    ap.add_argument("--qualidade", action="store_true", help="roda também as provas em português (ou o conjunto-ouro, na busca)")
    ap.add_argument("--processador", action="store_true", help="só no processador, num servidor temporário")
    ap.add_argument("--fios", type=int, default=0, help="com --processador: quantos fios usar (o teto de um processador menor)")
    ap.add_argument("--raciocinio", action="store_true", help="vê se o modelo raciocina, se dá para desligar e se o limite por pedido funciona")
    ap.add_argument("--transcricao", action="store_true", help="mede a transcrição (modelo do whisper.cpp), na placa ou com --processador")
    ap.add_argument("--tarefas", default="", help="arquivo do Estúdio com as tarefas reais de cada modelo, para juntar às medidas")
    ap.add_argument("--ordem-escondida", default="", help="arquivo do Estúdio com a prova da ordem escondida, para juntar às medidas da placa")
    ap.add_argument("--carimbar", action="store_true", help="põe o motor nas medidas antigas que não o guardaram")
    ap.add_argument("--maquina", default="", help="apelido de outra máquina: as medidas vão para catalogo\\medidas-APELIDO.json")
    ap.add_argument("--limite", default="", help="memórias de vídeo a simular, em MB, separadas por vírgula (ex.: 4096,6144,8192)")
    ap.add_argument("--sem-placa", action="store_true", help="pula a medida pelo servidor de modelos")
    ap.add_argument("--proprio", action="store_true",
                    help="na placa, num servidor temporário com os ajustes do servidor de modelos (para modelo fora dos papéis)")
    ap.add_argument("--sem-mtp", action="store_true", help="com --proprio: sem a cabeça MTP")
    ap.add_argument("--mtp-de", default="", help="com --proprio ou --exe: usa a cabeça MTP deste modelo do catálogo (o próprio "
                                                 "modelo, para uma cabeça baixada só para medir)")
    ap.add_argument("--exe", default="", help="outro llama-server.exe (Vulkan, só processador); pede --rotulo")
    ap.add_argument("--dispositivo", default="", help="com --exe e --proprio: a placa a usar (ex.: Vulkan0)")
    ap.add_argument("--rotulo", default="", help="nome com que a medida de --exe é guardada (ex.: vulkan-b11901)")
    ap.add_argument("--simula", default="", help="com --exe e um --rotulo próprio: o que a medida imita (ex.: \"4 núcleos, só AVX2\"); "
                                                 "a lista a marca como teto")
    ap.add_argument("--sem-guardar", action="store_true")
    a = ap.parse_args()
    curto = re.fullmatch(r"(?:cpu|vulkan|cuda)-b\d+(?:-integrada)?", a.rotulo)  # o nome da medida de verdade daquele motor
    if a.simula and (not a.exe or curto or a.transcricao or a.raciocinio or a.tarefas or a.carimbar):
        print("--simula só vale com --exe e um --rotulo próprio, que diga o que a medida imita (ex.: cpu-b13604-avx2-4-fios): "
              "o rótulo curto é o da medida de verdade. Não vale com --transcricao, --raciocinio, --tarefas nem --carimbar.", file=sys.stderr)
        return 2
    if curto and a.exe and a.fios and not (a.proprio or a.maquina):  # aqui, menos fios imitam um processador menor
        print("Com --exe e --fios, o --rotulo precisa dizer os fios (ex.: cpu-b13604-4-fios): o rótulo curto é o da medida de verdade.",
              file=sys.stderr)
        return 2
    if a.maquina:
        global MEDIDAS, OUTRA_MAQUINA
        try:
            MEDIDAS = arquivo_das_medidas(a.maquina)
        except ValueError as erro:
            print(str(erro), file=sys.stderr)
            return 2
        OUTRA_MAQUINA = True
        em_servidor_proprio = a.exe or a.proprio or a.limite or a.transcricao or (a.processador and not a.raciocinio)
        if not (a.carimbar or a.tarefas or em_servidor_proprio) or a.raciocinio:
            print("Com --maquina a medida não usa o servidor de modelos do cofre: peça --processador, --proprio com --exe, "
                  "--limite ou --transcricao.", file=sys.stderr)
            return 2
    if a.carimbar:
        print(f"{carimbar_motor()} medida(s) ganharam o motor.")
        return 0
    if a.tarefas or a.ordem_escondida:
        conhecidos, houve_aviso = set(papeis.catalogo()), False
        for arquivo, importar in ((a.tarefas, lambda d: importar_tarefas(d, conhecidos)),
                                  (a.ordem_escondida, lambda d: importar_ordem_escondida(d, conhecidos, "cuda"))):
            if not arquivo:
                continue
            try:
                dados = json.loads(Path(arquivo).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as erro:
                print(f"Não consegui ler {arquivo}: {erro}", file=sys.stderr)
                return 2
            guardados, avisos = importar(dados)
            houve_aviso |= bool(avisos)
            print(f"{Path(arquivo).name}: {guardados} resultado(s) guardado(s)." + "".join(f"\n  aviso: {x}" for x in avisos))
        return 1 if houve_aviso else 0
    jeito = papeis.jeitos_em_teste().get(a.modelo)
    if jeito:
        with contextlib.nullcontext() if jeito["jeito"] == "processador" else placa_reservada(f"medindo {a.modelo}"):
            print(json.dumps({a.modelo: medir_jeito(a.modelo, (lambda *x: None) if a.sem_guardar else None)}, ensure_ascii=False, indent=1))
        return 0
    m = papeis.catalogo().get(a.modelo)
    if not m:
        print(f"{a.modelo} não está no catálogo.", file=sys.stderr)
        return 2
    de_busca = m.get("tipo") == "embeddings"
    saida: dict = {}
    salvar = (lambda *x: None) if a.sem_guardar else guardar
    if a.transcricao:
        if m.get("motor") != "whisper.cpp":
            print(f"{a.modelo} não é um modelo do whisper.cpp.", file=sys.stderr)
            return 2
        chave_da_medida = "cuda" if not a.processador else f"processador-{a.fios}-fios" if a.fios else "processador"
        if a.processador:
            r = transcricao(m, "processador", a.fios or None)
        else:
            with placa_reservada(f"medindo a transcrição com {a.modelo}", 300, vram_mb=2500):
                r = transcricao(m, "cuda")
        salvar(a.modelo, "transcricao", r, chave_da_medida)
        print(json.dumps({chave_da_medida: r}, ensure_ascii=False, indent=1))
        return 0
    if a.raciocinio:
        chave = sabio.chave_api()
        with placa_reservada(f"vendo o raciocínio de {a.modelo}", 300):
            repouso = vram_mb()
            r = raciocinio(sabio.LLM, a.modelo, chave)
            descarregar(sabio.LLM, chave, a.modelo, repouso)
        salvar(a.modelo, "raciocinio", r)
        print(json.dumps({"raciocinio": r}, ensure_ascii=False, indent=1))
        return 0
    usa_placa = a.proprio or bool(a.limite) or not (a.sem_placa or a.processador)
    if not usa_placa:
        return _medir(a, m, de_busca, saida, salvar)
    with placa_reservada(f"medindo {a.modelo}"):
        codigo = _medir(a, m, de_busca, saida, salvar)
    return codigo


def _medir(a, m: dict, de_busca: bool, saida: dict, salvar) -> int:
    if a.exe:
        if not a.rotulo or not Path(a.exe).is_file():
            print("--exe pede um llama-server.exe que exista e um --rotulo.", file=sys.stderr)
            return 2
        r = fora_do_roteador(m, proprio=a.proprio, provas=a.qualidade, mtp=not a.sem_mtp, mtp_de=a.mtp_de or None,
                             exe=Path(a.exe), dispositivo=a.dispositivo, fios=a.fios or None)
        r |= {"modo": "placa" if a.proprio else "processador", "dispositivo": a.dispositivo or None}
        if getattr(a, "simula", ""):  # a medida imita uma maquina mais fraca: a velocidade e teto, nao prova
            r["simula"] = a.simula
        saida[a.rotulo] = r
        salvar(a.modelo, "motores", r, a.rotulo)
        print(json.dumps(saida, ensure_ascii=False, indent=1))
        return 0
    if a.proprio:
        variante = nome_da_variante(a.modelo, a.sem_mtp, a.mtp_de)
        r = fora_do_roteador(m, proprio=True, provas=a.qualidade and variante == "padrao", mtp=not a.sem_mtp, mtp_de=a.mtp_de or None)
        provas, imagem = r.pop("provas", None), r.pop("imagem", None)
        saida[f"proprio_{variante}"] = r
        salvar(a.modelo, "proprio", r, variante)
        if provas:
            saida["qualidade"] = provas
            salvar(a.modelo, "busca" if de_busca else "qualidade", provas)
        if imagem:
            saida["imagem"] = imagem
            salvar(a.modelo, "busca_de_imagem" if de_busca else "visao", imagem)
    elif not (a.sem_placa or a.processador or a.limite):
        # Pelo servidor de modelos, so quando nenhuma outra medida foi pedida: "--processador" e "--limite" medem so o
        # que dizem. Esta medida carrega o modelo no servidor, entao so roda com a placa reservada (main).
        chave = sabio.chave_api()
        repouso = vram_mb()
        inteiro = ver_divisao(m)
        saida["placa"] = vetores(sabio.LLM, a.modelo, chave) if de_busca else velocidade(sabio.LLM, a.modelo, chave)
        if inteiro is not None:
            saida["placa"]["inteiro"] = inteiro
        salvar(a.modelo, "placa", saida["placa"])
        if a.qualidade:
            saida["qualidade"] = busca(sabio.LLM, a.modelo, chave, *prefixos(m)) if de_busca else qualidade(sabio.LLM, a.modelo, chave)
            salvar(a.modelo, "busca" if de_busca else "qualidade", saida["qualidade"])
            if arquivos_do_modelo(m).get("mmproj") and m.get("visao") is not False and not de_busca:
                saida["visao"] = visao(sabio.LLM, a.modelo, chave)
                salvar(a.modelo, "visao", saida["visao"])
        descarregar(sabio.LLM, chave, a.modelo, repouso)
    if a.processador and a.fios:
        saida[f"processador_{a.fios}_fios"] = fora_do_roteador(m, fios=a.fios)
        salvar(a.modelo, "processador_fios", saida[f"processador_{a.fios}_fios"], str(a.fios))
    elif a.processador:
        saida["processador"] = fora_do_roteador(m)
        salvar(a.modelo, "processador", saida["processador"])
    for limite in [int(x) for x in a.limite.split(",") if x.strip()]:
        saida[f"limite_{limite}"] = fora_do_roteador(m, limite)
        salvar(a.modelo, "limite_vram", saida[f"limite_{limite}"], str(limite))
    print(json.dumps(saida, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
