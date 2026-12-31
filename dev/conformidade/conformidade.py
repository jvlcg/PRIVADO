# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
Suite de conformidade do contrato de bolso do Cofre: as provas que qualquer implementacao do contrato roda, seja o
laboratorio, o produto ou o "Cofre de bolso" que o Estudio leva. So usa a biblioteca padrao do Python e nao depende
de nenhum outro arquivo do laboratorio: leva junto a especificacao (contrato-de-bolso.json) e o esquema da lista
unica de modelos (lista-unica.schema.json).

Dois niveis:
  a   sem carregar modelo: rotas, campos, erros, origem, chave e reserva da placa. Leva segundos e nao usa a placa.
  b   o nivel a e mais as provas com modelo: vetores, conversa, raciocinio com limite, ferramenta, imagem e medida.
      Carrega os modelos dos papeis (cerca de um minuto de placa). Pede a placa pela reserva, descarrega so o que
      carregou e libera no fim.

Uso:
  conformidade.py                                   # nivel a, na central do laboratorio (http://127.0.0.1:8070)
  conformidade.py --central http://127.0.0.1:PORTA  # outra instalacao
  conformidade.py --nivel b --chave-arquivo ARQ     # com modelo; a chave vem de um arquivo (primeira linha)
  conformidade.py --chave-env NOME                  # ou de uma variavel de ambiente (padrao: COFRE_CHAVE)
  conformidade.py --json saida.json                 # grava o relatorio (nunca leva a chave)
  conformidade.py --provas                          # so lista as provas, sem rodar nada

Ctrl+C para no meio: o que ja foi conferido e mostrado, a reserva e liberada e o que a suite carregou sai da memoria.
Termina com codigo 0 se nada falhou, 1 se algo falhou e 2 se o pedido veio errado.
"""
from __future__ import annotations

import argparse
import base64
import http.client
import json
import math
import os
import re
import secrets
import socket
import struct
import subprocess
import sys
import time
import urllib.parse
import zlib
from pathlib import Path

AQUI = Path(__file__).resolve().parent
VERSAO_DA_SUITE = "1"
ESTADOS_DE_MODELO = ("unloaded", "loading", "loaded", "sleeping")
MARCAS_DE_RACIOCINIO = ("<|channel", "<channel|>", "<think>", "</think>", "<|think")


class Falha(Exception):
    """A implementacao nao seguiu o contrato."""


class Pulo(Exception):
    """Nao deu para conferir agora (servico desligado, placa ocupada): nao e falha da implementacao."""


def versao_tupla(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(v)))


def limpar_chave(chave: str) -> str:
    """A chave, aparada nas pontas. Recusa a que tem espaco, acento ou caractere de controle: ela nao cabe num
    cabecalho, e o erro do proprio Python citaria o valor. A mensagem daqui nunca repete a chave."""
    chave = (chave or "").strip()
    if any(not 33 <= ord(c) <= 126 for c in chave):
        raise ValueError("a chave tem espaço, acento ou caractere de controle: confira o arquivo ou a variável de onde ela vem")
    return chave


# ---------- Conferir um JSON contra um esquema (so o que os esquemas daqui usam do JSON Schema) ----------

def _do_tipo(v, tipo: str) -> bool:
    if tipo == "null":
        return v is None
    if tipo == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if tipo == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, {"object": dict, "array": list, "string": str, "boolean": bool}[tipo])


def _conferir(v, s: dict, raiz: dict, caminho: str, erros: list[str]) -> None:
    while "$ref" in s:
        alvo = raiz
        for parte in s["$ref"].lstrip("#/").split("/"):
            alvo = alvo[parte]
        s = alvo
    onde = caminho or "(raiz)"
    if "enum" in s and v not in s["enum"]:
        erros.append(f"{onde}: {v!r} não é um de {s['enum']}")
        return
    tipos = [s["type"]] if isinstance(s.get("type"), str) else s.get("type") or []
    if tipos and not any(_do_tipo(v, t) for t in tipos):
        erros.append(f"{onde}: deveria ser {' ou '.join(tipos)}")
        return
    if isinstance(v, str) and "pattern" in s and not re.search(s["pattern"], v):
        erros.append(f"{onde}: {v[:40]!r} não segue o padrão {s['pattern']}")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and "minimum" in s and v < s["minimum"]:
        erros.append(f"{onde}: {v} é menor que {s['minimum']}")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and "maximum" in s and v > s["maximum"]:
        erros.append(f"{onde}: {v} é maior que {s['maximum']}")
    if isinstance(v, dict):
        erros += [f"{onde}: falta {campo}" for campo in s.get("required") or [] if campo not in v]
        propriedades, outros = s.get("properties") or {}, s.get("additionalProperties")
        for k, x in v.items():
            filho = f"{caminho}.{k}" if caminho else str(k)
            if k in propriedades:
                _conferir(x, propriedades[k], raiz, filho, erros)
            elif isinstance(outros, dict):
                _conferir(x, outros, raiz, filho, erros)
    if isinstance(v, list) and isinstance(s.get("items"), dict):
        for i, x in enumerate(v):
            _conferir(x, s["items"], raiz, f"{caminho}[{i}]", erros)


def validar_esquema(d, esquema: dict) -> list[str]:
    """Os erros de d contra o esquema; lista vazia = esta no formato."""
    erros: list[str] = []
    _conferir(d, esquema, esquema, "", erros)
    return erros


# ---------- Julgamentos das provas com modelo (devolvem None, ou a frase do que esta errado) ----------

def _mensagem(resposta: dict) -> dict:
    return ((resposta or {}).get("choices") or [{}])[0].get("message") or {}


def julgar_vetores(resposta: dict, quantos: int) -> str | None:
    dados = sorted((resposta or {}).get("data") or [], key=lambda x: x.get("index", 0))
    if len(dados) != quantos:
        return f"esperava {quantos} vetores, vieram {len(dados)}"
    vetores = [x.get("embedding") for x in dados]
    if not all(isinstance(v, list) and v and all(isinstance(n, (int, float)) for n in v) for v in vetores):
        return "embedding não é uma lista de números"
    if len({len(v) for v in vetores}) != 1:
        return "os vetores têm tamanhos diferentes"
    for v in vetores:
        norma = math.sqrt(sum(n * n for n in v))
        if abs(norma - 1) > 0.02:
            return f"vetor não normalizado: norma {norma:.2f}"
    return None


def julgar_resposta(resposta: dict) -> str | None:
    m = _mensagem(resposta)
    texto = (m.get("content") or "").strip()
    if not texto:
        return f"content vazio (raciocínio de {len(m.get('reasoning_content') or '')} caracteres)"
    if any(marca in texto for marca in MARCAS_DE_RACIOCINIO):
        return "content com marca de raciocínio"
    return None


RACIOCINIO_COM_LIMITE_MAX = 400  # letras, para 64 tokens: com o limite o modelo escreveu 167; sem limite nenhum, 1.834


def julgar_raciocinio_com_limite(resposta: dict) -> str | None:
    """O raciocinio de uma resposta pedida com reasoning_budget_tokens 64 parou no limite? Sem raciocinio, tambem vale."""
    letras = len(_mensagem(resposta).get("reasoning_content") or "")
    return f"o raciocínio passou muito do limite de 64 tokens: {letras} caracteres" if letras > RACIOCINIO_COM_LIMITE_MAX else None


def julgar_ferramenta(resposta: dict, nome: str, argumentos: dict) -> str | None:
    chamadas = _mensagem(resposta).get("tool_calls") or []
    achada = next((c.get("function") or {} for c in chamadas if (c.get("function") or {}).get("name") == nome), None)
    if achada is None:
        return f"não chamou {nome}"
    vindos = achada.get("arguments")
    if isinstance(vindos, str):
        try:
            vindos = json.loads(vindos or "{}")
        except ValueError:
            return f"{nome}: arguments não é JSON"
    for campo, esperado in argumentos.items():
        veio = (vindos or {}).get(campo)
        igual = math.isclose(float(veio), float(esperado)) if isinstance(veio, (int, float)) and isinstance(esperado, (int, float)) \
            else str(veio).strip().lower() == str(esperado).strip().lower()
        if not igual:
            return f"{nome}, {campo}: veio {veio!r}, esperado {esperado!r}"
    return None


def _png_vermelho(lado: int = 64) -> str:
    """Um quadrado vermelho em PNG, como data: URI. So a biblioteca padrao."""
    linhas = b"".join(b"\x00" + bytes((220, 30, 30)) * lado for _ in range(lado))
    bloco = lambda tipo, dados: struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF)  # noqa: E731
    png = (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", lado, lado, 8, 2, 0, 0, 0))
           + bloco(b"IDAT", zlib.compress(linhas, 9)) + bloco(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


# ---------- A suite ----------

class Resposta:
    def __init__(self, status: int, cabecalhos: dict, corpo: bytes, limpar=lambda texto: texto):
        self.status, self.cabecalhos = status, cabecalhos
        try:
            self.json = json.loads(corpo.decode("utf-8")) if corpo else None
        except ValueError:
            self.json = None
        # O comeco do corpo, para as frases de falha. A chave sai antes do corte: cortar primeiro deixaria um pedaco.
        self.texto = limpar(corpo.decode("utf-8", "replace"))[:300]

    @property
    def codigo(self) -> str | None:
        return self.json.get("codigo") if isinstance(self.json, dict) else None


_PROVAS: list[tuple[str, str, str, object]] = []


def prova(ident: str, titulo: str):
    def registrar(f):
        _PROVAS.append((ident, titulo, "b" if ident.startswith("B") else "a", f))
        return f
    return registrar


class Suite:
    def __init__(self, central: str = "http://127.0.0.1:8070", modelos: str | None = None, chave: str = "", nivel: str = "a",
                 avisar=None):
        self.central = central.rstrip("/")
        self.modelos = modelos.rstrip("/") if modelos else None   # sem isto, vale o enderecos.modelos do contrato
        self.chave = limpar_chave(chave)
        self.nivel = nivel
        self.avisar = avisar or (lambda item: None)
        self.espec = json.loads((AQUI / "contrato-de-bolso.json").read_text(encoding="utf-8"))
        self.esquema_da_lista = json.loads((AQUI / "lista-unica.schema.json").read_text(encoding="utf-8"))
        self.quem = "conformidade-" + secrets.token_hex(4)
        self.doc: dict = {}             # GET /api/contrato?perfil=bolso
        self.estado: dict = {}
        self.dos_papeis: dict = {}      # GET /api/modelos
        self.reservas: list[str] = []   # tokens que a suite ainda segura
        self.carregou: list[str] = []   # ids que a suite fez carregar
        self.antes: set[str] = set()    # ids que ja estavam na memoria antes das provas com modelo
        self.pulo_b = ""

    # ----- pedidos -----
    def pedir(self, metodo: str, rota: str, corpo=None, *, base: str | None = None, chave=None, cabecalhos: dict | None = None,
              bruto: bytes | None = None, host: str | None = None, tipo: str = "application/json", prazo: int = 30) -> Resposta:
        """Um pedido HTTP. chave: None = a da suite (se houver); False = sem chave; texto = essa chave."""
        u = urllib.parse.urlsplit(base or self.central)
        con = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=prazo)
        try:
            con.putrequest(metodo, (u.path.rstrip("/") + rota) or "/", skip_host=True)
            con.putheader("Host", host or u.netloc)
            usar = self.chave if chave is None else chave
            if usar:
                con.putheader("Authorization", f"Bearer {usar}")
            dados = bruto if bruto is not None else (None if corpo is None else json.dumps(corpo).encode("utf-8"))
            if dados is not None:
                con.putheader("Content-Type", tipo)
                con.putheader("Content-Length", str(len(dados)))
            for k, v in (cabecalhos or {}).items():
                con.putheader(k, v)
            con.endheaders(dados)
            r = con.getresponse()
            return Resposta(r.status, {k.lower(): v for k, v in r.getheaders()}, r.read(), self.sem_chave)
        finally:
            con.close()

    def base_modelos(self) -> str:
        return self.modelos or str((self.doc.get("enderecos") or {}).get("modelos") or "").rstrip("/")

    @staticmethod
    def exigir(condicao, frase: str) -> None:
        if not condicao:
            raise Falha(frase)

    def exigir_erro(self, r: Resposta, status: int, codigo: str, onde: str) -> None:
        self.exigir(r.status == status, f"{onde}: veio {r.status}, esperado {status} ({r.texto[:120]})")
        self.exigir(isinstance(r.json, dict) and isinstance(r.json.get("erro"), str) and r.json["erro"], f"{onde}: erro sem a frase em erro")
        self.exigir(r.codigo == codigo, f"{onde}: codigo {r.codigo!r}, esperado {codigo}")

    def exigir_campos(self, d, campos: dict, onde: str) -> None:
        """campos: nome -> tipo ou tupla de tipos; None na tupla aceita nulo."""
        self.exigir(isinstance(d, dict), f"{onde}: deveria ser um objeto")
        for nome, tipos in campos.items():
            tipos = tipos if isinstance(tipos, tuple) else (tipos,)
            self.exigir(nome in d, f"{onde}: falta {nome}")
            v = d[nome]
            ok = any((v is None) if t is None else (isinstance(v, t) and not (t in (int, float) and isinstance(v, bool))) for t in tipos)
            self.exigir(ok, f"{onde}.{nome}: tipo errado ({type(v).__name__})")

    def sem_chave(self, texto: str) -> str:
        """Tira a chave de um texto que vai para a tela ou para o relatorio (um erro inesperado pode cita-la)."""
        return texto.replace(self.chave, "***") if self.chave else texto

    # ----- rodar -----
    def rodar(self) -> list[dict]:
        itens: list[dict] = []
        parar = False
        try:
            for ident, titulo, nivel, f in _PROVAS:
                if nivel == "b" and self.nivel != "b":
                    continue
                item = {"id": ident, "titulo": titulo, "estado": "passou", "detalhe": ""}
                if parar:
                    item |= {"estado": "pulado", "detalhe": "a suíte parou antes"}
                else:
                    try:
                        dados = f(self)
                        if isinstance(dados, dict):
                            item["dados"] = dados
                    except Pulo as p:
                        item |= {"estado": "pulado", "detalhe": str(p)}
                    except Falha as e:
                        item |= {"estado": "falhou", "detalhe": str(e)}
                    except KeyboardInterrupt:
                        item |= {"estado": "pulado", "detalhe": "interrompida a pedido"}
                        parar = True
                    except Exception as e:  # resposta fora do formato, conexao recusada: tambem e falha, com o motivo
                        item |= {"estado": "falhou", "detalhe": self.sem_chave(f"{type(e).__name__}: {e}")[:300]}
                    item["detalhe"] = self.sem_chave(item["detalhe"])
                    if "dados" in item and self.chave and self.chave in json.dumps(item["dados"], ensure_ascii=False):
                        del item["dados"]
                    if ident == "A00" and item["estado"] == "falhou":
                        itens.append(item)
                        self.avisar(item)
                        return itens  # sem a central (ou sem a chave que ela exige) nao ha o que conferir
                itens.append(item)
                self.avisar(item)
        finally:
            self.arrumar()
        return itens

    def arrumar(self) -> None:
        """Devolve o que a suite pegou: tira da memoria o que ela carregou e libera as reservas."""
        for ident in list(self.carregou):
            try:
                self.pedir("POST", "/api/descarregar", {"modelo": ident}, prazo=120)
            except OSError:
                pass
            self.carregou.remove(ident)
        for token in list(self.reservas):
            try:
                self.pedir("POST", "/api/gpu/liberar", {"token": token})
            except OSError:
                pass
            self.reservas.remove(token)

    def reservar(self, **corpo) -> Resposta:
        r = self.pedir("POST", "/api/gpu/reservar", {"quem": self.quem} | corpo, prazo=120)
        if r.status == 200 and isinstance(r.json, dict) and r.json.get("token"):
            self.reservas.append(r.json["token"])
        return r

    def liberar(self, token: str) -> Resposta:
        r = self.pedir("POST", "/api/gpu/liberar", {"token": token})
        if token in self.reservas:
            self.reservas.remove(token)
        return r


# ---------- Nivel a: sem carregar modelo ----------

@prova("A00", "A central responde, e a suíte tem a chave que ela exige")
def _(s: Suite):
    try:
        r = s.pedir("GET", "/api/contrato?perfil=bolso")
    except OSError as e:
        raise Falha(f"a central não respondeu em {s.central}: {e}")
    if r.status == 401:
        raise Falha("esta instalação exige a chave e nenhuma foi dada (--chave-arquivo ou --chave-env)" if not s.chave
                    else "a chave dada não vale nesta instalação")
    s.exigir(r.status == 200 and isinstance(r.json, dict), f"GET /api/contrato?perfil=bolso: veio {r.status}")
    s.doc = r.json
    modo = (s.doc.get("autenticacao") or {}).get("central")
    if modo == "chave" and not s.chave:
        raise Falha("esta instalação exige a chave e nenhuma foi dada (--chave-arquivo ou --chave-env)")


@prova("A01", "Saúde responde sem chave, com a versão do contrato")
def _(s: Suite):
    r = s.pedir("GET", "/health", chave=False)
    s.exigir(r.status == 200, f"/health sem chave: veio {r.status}")
    s.exigir_campos(r.json, {"status": str, "contrato": str}, "/health")
    s.exigir(r.json["status"] == "ok", f"/health: status {r.json['status']!r}")
    s.exigir(re.fullmatch(r"\d{4}\.\d{1,2}\.\d+", r.json["contrato"]), f"/health: contrato {r.json['contrato']!r} fora do formato AAAA.MM.N")
    return {"contrato": r.json["contrato"]}


@prova("A02", "A versão é igual ou mais nova que a da especificação")
def _(s: Suite):
    v = s.pedir("GET", "/health", chave=False).json["contrato"]
    s.exigir(versao_tupla(v) >= versao_tupla(s.espec["minimo"]), f"contrato {v}, e a especificação pede {s.espec['minimo']} ou mais")
    s.exigir(s.doc.get("contrato") == v, f"/api/contrato diz {s.doc.get('contrato')!r} e /health diz {v!r}")


@prova("A03", "O documento do contrato tem as partes que quem usa precisa")
def _(s: Suite):
    d = s.doc
    s.exigir_campos(d, {"contrato": str, "perfil": str, "papeis_rev": str, "enderecos": dict, "autenticacao": dict, "regras": list,
                        "papeis": list, "modelos": dict, "rotas": list, "erros": list, "prioridades": list, "mudancas": list}, "contrato")
    s.exigir(d["perfil"] == "bolso", f"pedi perfil=bolso e veio perfil {d['perfil']!r}")
    s.exigir_campos(d["enderecos"], {"central": str, "modelos": str}, "contrato.enderecos")
    for nome in ("central", "modelos"):
        s.exigir(d["autenticacao"].get(nome) in s.espec["autenticacao_aceita"], f"autenticacao.{nome}: {d['autenticacao'].get(nome)!r}")
    portas = d["autenticacao"].get("portas_dos_modelos", "chave")
    s.exigir(portas in s.espec["portas_dos_modelos_aceitas"], f"autenticacao.portas_dos_modelos: {portas!r}")
    for m in d["mudancas"]:
        s.exigir_campos(m, {"versao": str, "data": str, "quebra": bool, "texto": str}, "contrato.mudancas[]")
    return {"autenticacao": d["autenticacao"]}


@prova("A04", "Todas as rotas, erros e papéis da especificação estão no documento")
def _(s: Suite):
    rotas = {(r.get("metodo"), r.get("rota")) for r in s.doc.get("rotas") or [] if isinstance(r, dict)}
    faltam = [f"{r['metodo']} {r['rota']}" for r in s.espec["rotas"] if (r["metodo"], r["rota"]) not in rotas]
    s.exigir(not faltam, "rotas que faltam: " + ", ".join(faltam))
    codigos = {e.get("codigo") for e in s.doc.get("erros") or [] if isinstance(e, dict)}
    faltam = [e["codigo"] for e in s.espec["erros"] if e["codigo"] not in codigos]
    s.exigir(not faltam, "erros que faltam: " + ", ".join(faltam))
    papeis = {p.get("papel"): p.get("rota") for p in s.doc.get("papeis") or [] if isinstance(p, dict)}
    for p in s.espec["papeis"]:
        s.exigir(papeis.get(p["papel"]) == p["rota"], f"papel {p['papel']}: rota {papeis.get(p['papel'])!r}, esperado {p['rota']}")
    faixas = sorted((p.get("de"), p.get("ate")) for p in s.doc.get("prioridades") or [])
    s.exigir(faixas == sorted((p["de"], p["ate"]) for p in s.espec["prioridades"]), f"faixas de prioridade diferentes: {faixas}")


@prova("A06", "Estado: os campos que o contrato promete, com o tipo certo")
def _(s: Suite):
    r = s.pedir("GET", "/api/estado")
    s.exigir(r.status == 200, f"GET /api/estado: veio {r.status}")
    e = s.estado = r.json
    s.exigir_campos(e, {"contrato": str, "contrato_mudancas": list, "papeis_rev": str, "servicos": dict, "ligando": list, "falhou": list,
                        "modelos": list, "placa": (dict, None), "memoria": (dict, None), "motor": (str, None), "reservas_gpu": list}, "estado")
    s.exigir(e["motor"] is None or e["motor"].strip(), "estado.motor: texto vazio; sem saber o motor, mande nulo")
    s.exigir(isinstance(e["servicos"].get("chat"), bool), "estado.servicos.chat deveria ser verdadeiro ou falso")
    for m in e["modelos"]:
        s.exigir_campos(m, {"id": str, "estado": str}, "estado.modelos[]")
        s.exigir(m["estado"] in ESTADOS_DE_MODELO, f"estado.modelos[].estado: {m['estado']!r}")
    if e["placa"]:
        s.exigir_campos(e["placa"], {"vram_usada_gb": (int, float), "vram_total_gb": (int, float)}, "estado.placa")
    if e["memoria"]:
        s.exigir_campos(e["memoria"], {"ram_livre_gb": (int, float), "ram_total_gb": (int, float)}, "estado.memoria")


@prova("A07", "Modelos: cada papel com o modelo por trás e o estado dele")
def _(s: Suite):
    r = s.pedir("GET", "/api/modelos")
    s.exigir(r.status == 200, f"GET /api/modelos: veio {r.status}")
    d = s.dos_papeis = r.json
    s.exigir_campos(d, {"papeis": list, "em_teste": list}, "modelos")
    nomes = [p.get("papel") for p in d["papeis"] if isinstance(p, dict)]
    for p in s.espec["papeis"]:
        s.exigir(p["papel"] in nomes, f"falta o papel {p['papel']}")
    for p in d["papeis"]:
        s.exigir_campos(p, {"papel": str, "uso": str, "rota": str, "modelo": dict, "servindo": (str, None), "apelido_em_dia": (bool, None)},
                        "modelos.papeis[]")
    for m in [p["modelo"] for p in d["papeis"]] + d["em_teste"]:
        s.exigir_campos(m, {"id": str, "nome": str, "bytes": (int, None), "licenca": (str, None), "contexto": (int, None),
                            "ferramentas": (bool, None), "imagem": bool, "vram_mb": (int, None), "estado": (str, None), "carregado": bool},
                        f"modelo {m.get('id') if isinstance(m, dict) else '?'}")
        s.exigir(m["estado"] is None or m["estado"] in ESTADOS_DE_MODELO, f"modelo {m['id']}: estado {m['estado']!r}")
        s.exigir(m["carregado"] == (m["estado"] == "loaded"), f"modelo {m['id']}: carregado {m['carregado']} com estado {m['estado']!r}")


@prova("A08", "Lista única de modelos: segue o esquema do formato 1")
def _(s: Suite):
    r = s.pedir("GET", "/api/lista")
    s.exigir(r.status == 200, f"GET /api/lista: veio {r.status}")
    erros = validar_esquema(r.json, s.esquema_da_lista)
    s.exigir(not erros, f"{len(erros)} erro(s) contra o esquema; o primeiro: {erros[0] if erros else ''}")
    ids = [m["id"] for m in r.json["modelos"]]
    s.exigir(len(ids) == len(set(ids)), "há id de modelo repetido na lista")
    for p in s.dos_papeis.get("papeis") or []:
        s.exigir(p["modelo"]["id"] in ids, f"o modelo do papel {p['papel']} ({p['modelo']['id']}) não está na lista")
    for m in r.json["modelos"]:
        for e in m["medidas"]:
            s.exigir(e["maquina"] in r.json["maquinas"], f"{m['id']}: medida aponta para a máquina {e['maquina']!r}, que não está em maquinas")
    return {"modelos": len(ids), "cortes": sorted(r.json["regras"]["cortes"])}


@prova("A09", "Placa: os números da memória de vídeo fecham")
def _(s: Suite):
    r = s.pedir("GET", "/api/gpu")
    s.exigir(r.status == 200, f"GET /api/gpu: veio {r.status}")
    g = r.json
    s.exigir_campos(g, {"placa": bool, "reservas": list, "reservado_mb": int}, "gpu")
    s.exigir(g["reservado_mb"] == sum(x.get("vram_mb", 0) for x in g["reservas"]), "reservado_mb não é a soma das reservas")
    for x in g["reservas"]:
        s.exigir_campos(x, {"quem": str, "vram_mb": int, "prioridade": int, "motivo": str, "expira_em": str}, "gpu.reservas[]")
    if not g["placa"]:
        raise Pulo("a instalação não leu nenhuma placa de vídeo: só a forma da resposta foi conferida")
    s.exigir_campos(g, {"total_mb": int, "usada_mb": int, "livre_mb": int, "disponivel_mb": int}, "gpu")
    s.exigir(g["livre_mb"] == g["total_mb"] - g["usada_mb"], "livre_mb não é total_mb menos usada_mb")
    s.exigir(0 <= g["disponivel_mb"] <= g["total_mb"], "disponivel_mb fora da placa")
    s.exigir(g["disponivel_mb"] <= g["total_mb"] - max(g["usada_mb"], g["reservado_mb"]),
             "disponivel_mb maior que o total menos o maior entre usada e reservado")


@prova("A10", "Rota que não existe devolve 404 com a frase e o código ROTA")
def _(s: Suite):
    s.exigir_erro(s.pedir("GET", "/api/rota-que-nao-existe"), 404, "ROTA", "GET de rota inexistente")
    s.exigir_erro(s.pedir("POST", "/api/rota-que-nao-existe", {}), 404, "ROTA", "POST de rota inexistente")


@prova("A11", "Corpo que não é um objeto JSON devolve 400 JSON_INVALIDO")
def _(s: Suite):
    s.exigir_erro(s.pedir("POST", "/api/gpu/reservar", bruto=b"{isso nao e json"), 400, "JSON_INVALIDO", "JSON quebrado")
    s.exigir_erro(s.pedir("POST", "/api/gpu/reservar", bruto=b"[1, 2]"), 400, "JSON_INVALIDO", "lista no lugar de objeto")
    s.exigir_erro(s.pedir("POST", "/api/gpu/liberar", bruto='{"token": "x"}'.encode("utf-16")), 400, "JSON_INVALIDO", "corpo em UTF-16")


@prova("A12", "Campo faltando ou de tipo errado devolve 400 CAMPO_INVALIDO, nunca 500")
def _(s: Suite):
    casos = [("/api/gpu/reservar", {"quem": s.quem}, "sem vram_mb"),
             ("/api/gpu/reservar", {"vram_mb": 64}, "sem quem"),
             ("/api/gpu/reservar", {"quem": s.quem, "vram_mb": "muito"}, "vram_mb em texto"),
             ("/api/gpu/reservar", {"quem": s.quem, "vram_mb": 0}, "vram_mb zero"),
             ("/api/gpu/reservar", {"quem": s.quem, "vram_mb": 64, "prioridade": 11}, "prioridade 11"),
             ("/api/gpu/reservar", {"quem": s.quem, "vram_mb": 64, "prioridade": "alta"}, "prioridade em texto"),
             ("/api/gpu/reservar", {"quem": s.quem, "vram_mb": 64, "descarregar": "nao"}, "descarregar em texto"),
             ("/api/gpu/renovar", {}, "renovar sem token"),
             ("/api/gpu/liberar", {}, "liberar sem token"),
             ("/api/ligar", {"servico": "servico-que-nao-existe"}, "ligar um serviço que não existe"),
             ("/api/desligar", {"servico": "servico-que-nao-existe"}, "desligar um serviço que não existe"),
             ("/api/descarregar", {}, "descarregar sem modelo"),
             ("/api/medir", {}, "medir sem papel nem modelo")]
    for rota, corpo, nome in casos:
        s.exigir_erro(s.pedir("POST", rota, corpo), 400, "CAMPO_INVALIDO", nome)
    # Por s.reservar: se a implementacao aceitar por engano, a suite devolve a reserva no fim.
    for texto, nome in (("duas\nlinhas", "quebra de linha"), ("apaga\x1b[2Jtela", "código de terminal")):
        r = s.reservar(vram_mb=64, prioridade=0, descarregar=False, motivo=texto, segundos=30)
        s.exigir_erro(r, 400, "CAMPO_INVALIDO", f"motivo com {nome} no meio")


@prova("A13", "Pedido de outro site é recusado com 403 ORIGEM")
def _(s: Suite):
    fora = {"Origin": "https://site-estranho.example"}
    s.exigir_erro(s.pedir("GET", "/api/estado", cabecalhos=fora), 403, "ORIGEM", "GET com Origin de outro site")
    s.exigir_erro(s.pedir("POST", "/api/gpu/liberar", {"token": "x"}, cabecalhos=fora), 403, "ORIGEM", "POST com Origin de outro site")
    s.exigir_erro(s.pedir("POST", "/api/gpu/liberar", bruto=b'{"token": "x"}', tipo="text/plain"), 403, "ORIGEM", "POST sem Content-Type de JSON")
    porta = urllib.parse.urlsplit(s.central).port or 80
    s.exigir_erro(s.pedir("GET", "/api/estado", host=f"ataque.example:{porta}"), 403, "ORIGEM", "Host com nome de domínio (DNS rebinding)")
    s.exigir_erro(s.pedir("GET", "/api/estado", host=f"127.0.0.1:{porta}.ataque.example"), 403, "ORIGEM", "Host que só começa com o endereço certo")


@prova("A14", "Nenhuma resposta libera a leitura por outros sites (CORS)")
def _(s: Suite):
    for rota in ("/health", "/api/estado"):
        r = s.pedir("GET", rota, cabecalhos={"Origin": s.central})
        s.exigir("access-control-allow-origin" not in r.cabecalhos or r.cabecalhos["access-control-allow-origin"] == s.central,
                 f"{rota}: Access-Control-Allow-Origin {r.cabecalhos.get('access-control-allow-origin')!r}")


@prova("A15", "A chave é conferida como a instalação declara")
def _(s: Suite):
    modo = (s.doc.get("autenticacao") or {}).get("central")
    errada = s.pedir("GET", "/api/gpu", chave="chave-errada-" + secrets.token_hex(8))
    s.exigir_erro(errada, 401, "SEM_CHAVE", "chave errada")
    sem = s.pedir("GET", "/api/gpu", chave=False)
    if modo == "chave":
        s.exigir_erro(sem, 401, "SEM_CHAVE", "sem chave, numa instalação que declara que a exige")
    else:
        s.exigir(sem.status == 200, f"sem chave, numa instalação que declara a chave opcional: veio {sem.status}")
    if not s.chave:
        raise Pulo("a chave errada foi recusada; a certa não foi conferida porque a suíte rodou sem chave")
    s.exigir(s.pedir("GET", "/api/gpu").status == 200, "a chave certa foi recusada")


def _placa_para_reservar(s: Suite) -> dict:
    g = s.pedir("GET", "/api/gpu").json
    if g.get("modo_jogo"):
        raise Pulo("modo jogo ligado: a instalação não cede a placa agora")
    if not g.get("placa"):
        raise Pulo("a instalação não leu nenhuma placa de vídeo")
    return g


@prova("A16", "Reserva: pedir, ver, renovar e liberar")
def _(s: Suite):
    g = _placa_para_reservar(s)
    if g["disponivel_mb"] < 64:
        raise Pulo("a placa está sem 64 MB disponíveis agora")
    r = s.reservar(vram_mb=64, prioridade=0, descarregar=False, motivo="prova de conformidade", segundos=30)
    s.exigir(r.status == 200, f"reservar 64 MB: veio {r.status} ({r.texto[:120]})")
    s.exigir_campos(r.json, {"ok": bool, "token": str, "expira_em": str, "descarregados": list}, "reserva")
    token = r.json["token"]
    s.exigir(r.json["ok"] is True and r.json["descarregados"] == [], "reserva só se couber não pode descarregar nada")
    s.exigir(re.search(r"T\d{2}:\d{2}:\d{2}([+-]\d{2}:\d{2}|Z)$", r.json["expira_em"]), f"expira_em sem fuso: {r.json['expira_em']!r}")
    minha = {"quem": s.quem, "vram_mb": 64, "prioridade": 0, "motivo": "prova de conformidade"}
    for rota, campo in (("/api/gpu", "reservas"), ("/api/estado", "reservas_gpu")):
        vistas = s.pedir("GET", rota).json[campo]
        s.exigir(any(all(x.get(k) == v for k, v in minha.items()) for x in vistas), f"a reserva não aparece em {rota}")
    depois = s.pedir("GET", "/api/gpu").json
    s.exigir(depois["reservado_mb"] == g["reservado_mb"] + 64, "reservado_mb não subiu 64 MB")
    renovada = s.pedir("POST", "/api/gpu/renovar", {"token": token, "segundos": 60})
    s.exigir(renovada.status == 200 and renovada.json.get("ok") is True, f"renovar: veio {renovada.status}")
    s.exigir(renovada.json.get("expira_em", "") >= r.json["expira_em"], "renovar encurtou a reserva")
    s.exigir(s.liberar(token).json == {"ok": True}, "liberar não devolveu {ok: true}")
    s.exigir_erro(s.pedir("POST", "/api/gpu/liberar", {"token": token}), 404, "NAO_ENCONTRADO", "liberar de novo")
    s.exigir_erro(s.pedir("POST", "/api/gpu/renovar", {"token": token}), 404, "NAO_ENCONTRADO", "renovar depois de liberar")


@prova("A17", "Reserva maior que a placa é recusada com 409 SEM_VRAM e explicação")
def _(s: Suite):
    g = _placa_para_reservar(s)
    r = s.reservar(vram_mb=g["total_mb"] + 1, prioridade=0, descarregar=False, motivo="prova de conformidade", segundos=30)
    s.exigir_erro(r, 409, "SEM_VRAM", "reserva maior que a placa")
    s.exigir_campos(r.json, {"ok": bool, "texto": str, "disponivel_mb": int, "reservas": list, "descarregados": list}, "recusa")
    s.exigir(r.json["ok"] is False and r.json["descarregados"] == [], "recusa com ok verdadeiro, ou com modelo descarregado à toa")
    s.exigir("tente_em_s" in r.json and r.json["tente_em_s"] is None, "pedido maior que a placa não depende de reserva: tente_em_s deveria ser nulo")


def _reservar_quase_tudo(s: Suite, livre: int) -> Resposta:
    """Reserva o que esta livre, menos 64 MB. A memoria muda sozinha quando outro programa abre no meio: depois de uma recusa, a
    prova le GET /api/gpu de novo e, se ja nao ha o que ela pediu, pede outra vez. Quem julga a recusa e o GET, nunca o numero que
    vem nela: recusar o que o GET diz que cabe e falha."""
    for _ in range(3):
        if livre < 1024:
            raise Pulo("a placa está sem 1 GB disponível agora")
        pedido = livre - 64
        r = s.reservar(vram_mb=pedido, prioridade=0, descarregar=False, motivo="prova de conformidade", segundos=30)
        if r.status == 200:
            return r
        s.exigir_erro(r, 409, "SEM_VRAM", "primeira reserva")
        livre = s.pedir("GET", "/api/gpu").json["disponivel_mb"]
        s.exigir(livre < pedido, f"GET /api/gpu diz que há {livre} MB disponíveis, mas uma reserva de {pedido} MB foi recusada")
    raise Pulo("a memória livre da placa mudou a cada pedido: outro programa está abrindo ou fechando")


@prova("A18", "Quem não cabe por causa de uma reserva recebe em quantos segundos tentar")
def _(s: Suite):
    g = _placa_para_reservar(s)
    if g["reservas"]:
        raise Pulo("há reserva de outro programa: a conta dependeria dela")
    a = _reservar_quase_tudo(s, g["disponivel_mb"])
    try:
        g = s.pedir("GET", "/api/gpu").json
        if g["usada_mb"] >= g["reservado_mb"]:
            raise Pulo("mais da metade da placa já está em uso: quem segura a memória não é a reserva")
        resto = g["disponivel_mb"]
        if resto + 1 > g["total_mb"] - 512:
            raise Pulo("a placa está vazia demais para montar a recusa")
        b = s.reservar(vram_mb=resto + 1, prioridade=0, descarregar=False, motivo="prova de conformidade", segundos=30)
        if b.status == 200:
            s.liberar(b.json["token"])  # nao devia ter vindo: devolve antes de acusar, para nao atrapalhar as provas seguintes
        s.exigir_erro(b, 409, "SEM_VRAM", "segunda reserva, que não cabe")
        t = b.json.get("tente_em_s")
        s.exigir(isinstance(t, int) and not isinstance(t, bool) and 1 <= t <= 30, f"tente_em_s deveria ir de 1 a 30, veio {t!r}")
        s.exigir(any(x.get("quem") == s.quem for x in b.json.get("reservas") or []), "a recusa não mostra a reserva que está na frente")
    finally:
        s.liberar(a.json["token"])


@prova("A19", "Descarregar um modelo que já está fora da memória responde ok")
def _(s: Suite):
    parado = next((p for p in s.dos_papeis.get("papeis") or [] if p["modelo"]["estado"] not in ("loaded", "loading")), None)
    if parado is None:
        raise Pulo("os modelos dos papéis estão em uso: descarregar tiraria de quem usa")
    r = s.pedir("POST", "/api/descarregar", {"modelo": parado["papel"]})
    s.exigir(r.status == 200 and isinstance(r.json, dict) and r.json.get("ok") is True, f"descarregar pelo nome do papel: veio {r.status}")
    s.exigir(isinstance(r.json.get("texto"), str), "descarregar: falta texto")


@prova("A20", "Medir um papel que não existe devolve 404 NAO_ENCONTRADO")
def _(s: Suite):
    s.exigir_erro(s.pedir("POST", "/api/medir", {"papel": "papel-que-nao-existe"}), 404, "NAO_ENCONTRADO", "medir papel inexistente")


@prova("A21", "Quem não ligou não desliga")
def _(s: Suite):
    r = s.pedir("POST", "/api/desligar", {"servico": "chat", "quem": s.quem}, prazo=120)
    if r.status == 200:
        s.exigir(r.json.get("ok") is True, "desligar com o serviço já desligado deveria dar ok")
        raise Pulo("o servidor de modelos já estava desligado: não havia o que recusar")
    s.exigir_erro(r, 409, "NAO_E_SEU", "desligar o que outro ligou")


def _com_servidor_de_modelos(s: Suite) -> str:
    if not (s.estado.get("servicos") or {}).get("chat"):
        raise Pulo("servidor de modelos desligado")
    base = s.base_modelos()
    if not base:
        raise Falha("o contrato não diz o endereço do servidor de modelos")
    return base


def _raiz(base: str) -> str:
    return base[:-3] if base.endswith("/v1") else base


@prova("A22", "Servidor de modelos: saúde responde sem chave")
def _(s: Suite):
    base = _com_servidor_de_modelos(s)
    r = s.pedir("GET", "/health", base=_raiz(base), chave=False)
    s.exigir(r.status == 200, f"/health do servidor de modelos sem chave: veio {r.status}")


@prova("A23", "Servidor de modelos: sem a chave, ou com a errada, 401")
def _(s: Suite):
    base = _com_servidor_de_modelos(s)
    s.exigir(s.pedir("GET", "/models", base=base, chave=False).status == 401, "listar modelos sem chave deveria dar 401")
    s.exigir(s.pedir("GET", "/models", base=base, chave="chave-errada-" + secrets.token_hex(8)).status == 401, "chave errada deveria dar 401")
    if not s.chave:
        raise Pulo("as recusas foram conferidas; a chave certa não, porque a suíte rodou sem chave")
    r = s.pedir("GET", "/models", base=base)
    s.exigir(r.status == 200 and isinstance((r.json or {}).get("data"), list), f"listar modelos com a chave: veio {r.status}")


@prova("A24", "Com o servidor de modelos ligado, todo papel tem quem responda por ele")
def _(s: Suite):
    _com_servidor_de_modelos(s)
    d = s.dos_papeis = s.pedir("GET", "/api/modelos").json
    for p in d["papeis"]:
        s.exigir(isinstance(p["servindo"], str) and p["servindo"], f"ninguém responde pelo papel {p['papel']}")
        s.exigir(isinstance(p["apelido_em_dia"], bool), f"papel {p['papel']}: apelido_em_dia deveria ser verdadeiro ou falso")


@prova("A25", "Nenhuma rota responde com redirecionamento")
def _(s: Suite):
    # Quem usa nao segue redirecionamento nem usa proxy ao falar com a central e com o servidor de modelos: o cabecalho
    # com a chave iria junto, para outro endereco. Um 3xx aqui seria um pedido perdido. (A suite pede com http.client,
    # que nao segue redirecionamento nem le o proxy do ambiente.)
    def conferir(rota: str, base: str | None = None, onde: str = "") -> None:
        r = s.pedir("GET", rota, base=base)
        s.exigir(not 300 <= r.status < 400,
                 f"{onde}GET {rota} respondeu {r.status}, um redirecionamento para {r.cabecalhos.get('location')!r}")
    rotas = ["/", "/api", "/api/rota-que-nao-existe"] + [r["rota"] for r in s.espec["rotas"] if r["metodo"] == "GET"]
    for rota in dict.fromkeys(rotas):
        conferir(rota)
    if (s.estado.get("servicos") or {}).get("chat") and s.base_modelos():
        conferir("/health", _raiz(s.base_modelos()), "servidor de modelos: ")
        conferir("/models", s.base_modelos(), "servidor de modelos: ")


# ---------- Nivel b: com modelo ----------

def _nivel_b(s: Suite) -> str:
    if s.pulo_b:
        raise Pulo(s.pulo_b)
    return s.base_modelos()


def _papel(s: Suite, tipo: str) -> dict:
    papeis = s.dos_papeis.get("papeis") or []
    if tipo == "vetores":
        achados = [p for p in papeis if p["rota"].endswith("/embeddings")]
    else:
        achados = [p for p in papeis if not p["rota"].endswith("/embeddings") and (tipo != "visao" or p["modelo"]["imagem"])]
        achados.sort(key=lambda p: tipo not in p["papel"])  # studio-visao antes de studio-agente quando se pede visao
    if not achados:
        raise Pulo(f"nenhum papel de {tipo} no contrato")
    return achados[0]


def _conversar(s: Suite, papel: dict, corpo: dict, chave=None) -> Resposta:
    modelo = papel["papel"] if papel.get("apelido_em_dia") is not False else papel["modelo"]["id"]
    if papel["modelo"]["id"] not in s.antes and papel["modelo"]["id"] not in s.carregou:
        s.carregou.append(papel["modelo"]["id"])
    return s.pedir("POST", "/chat/completions", {"model": modelo, "temperature": 0, "cache_prompt": False} | corpo,
                   base=s.base_modelos(), chave=chave, prazo=240)


def quanto_reservar(vram_por_modelo: dict, placa: dict) -> int | None:
    """Quantos MB a suite reserva para as provas com modelo: o tamanho dos modelos dos papeis ou, se a placa tem um
    pouco menos que isso livre (a area de trabalho tambem usa video), o que ela tem, menos 64 MB de folga, porque
    esse numero oscila. A reserva e um aviso aos outros programas, e um modelo que nao cabe inteiro se divide com a
    RAM. Nulo: menos da metade esta livre, e alguem que nao reservou esta usando a placa; as provas ficam para depois."""
    pedido = sum(int(v) for v in vram_por_modelo.values())
    if not placa.get("placa"):
        return pedido
    pedido = min(pedido, int(placa["total_mb"]) - 512)
    livre = placa.get("disponivel_mb")
    if isinstance(livre, int) and livre < pedido:
        return None if livre < pedido / 2 else livre - 64
    return pedido


@prova("B01", "A placa está livre e a suíte a reserva antes de carregar modelo")
def _(s: Suite):
    try:
        _com_servidor_de_modelos(s)
    except Pulo as p:
        s.pulo_b = str(p)
        raise
    if not s.chave:
        s.pulo_b = "as provas com modelo pedem a chave (--chave-arquivo ou --chave-env)"
        raise Pulo(s.pulo_b)
    g = s.pedir("GET", "/api/gpu").json
    if g.get("modo_jogo") or g.get("reservas"):
        s.pulo_b = "modo jogo ligado" if g.get("modo_jogo") else "há reserva de outro programa na placa: as provas com modelo ficam para depois"
        raise Pulo(s.pulo_b)
    d = s.dos_papeis = s.pedir("GET", "/api/modelos").json
    s.antes = {p["modelo"]["id"] for p in d["papeis"] if p["modelo"]["estado"] in ("loaded", "loading")}
    por_id = {p["modelo"]["id"]: p["modelo"].get("vram_mb") or 4096 for p in d["papeis"]}
    pedido = quanto_reservar(por_id, g)
    if pedido is None:
        s.pulo_b = (f"a placa está ocupada por quem não reservou: {g.get('disponivel_mb')} MB livres para "
                    f"{sum(por_id.values())} MB de modelos. As provas com modelo ficam para depois")
        raise Pulo(s.pulo_b)
    r = s.reservar(vram_mb=pedido, prioridade=5, motivo="provas de conformidade com modelo", segundos=600)
    if r.status != 200:
        s.pulo_b = f"a placa não foi cedida agora ({r.codigo}): {(r.json or {}).get('texto') or r.texto[:100]}"
        raise Pulo(s.pulo_b)
    return {"reservado_mb": pedido}


@prova("B02", "Vetores: normalizados, do mesmo tamanho, e dimensions é ignorado")
def _(s: Suite):
    base = _nivel_b(s)
    papel = _papel(s, "vetores")
    if papel["modelo"]["id"] not in s.antes:
        s.carregou.append(papel["modelo"]["id"])
    modelo = papel["papel"] if papel.get("apelido_em_dia") is not False else papel["modelo"]["id"]
    textos = ["corte seco entre dois planos", "o volume da música ficou alto demais"]
    r = s.pedir("POST", "/embeddings", {"model": modelo, "input": textos}, base=base, prazo=240)
    s.exigir(r.status == 200, f"vetores pelo nome do papel: veio {r.status} ({r.texto[:120]})")
    problema = julgar_vetores(r.json, 2)
    s.exigir(problema is None, problema or "")
    dimensao = len(r.json["data"][0]["embedding"])
    menor = s.pedir("POST", "/embeddings", {"model": modelo, "input": textos[:1], "dimensions": 8}, base=base, prazo=240)
    s.exigir(menor.status == 200 and len(menor.json["data"][0]["embedding"]) == dimensao, "dimensions deveria ser ignorado")
    return {"dimensao": dimensao}


@prova("B03", "Resposta direta: com o raciocínio desligado, vem texto em content")
def _(s: Suite):
    _nivel_b(s)
    r = _conversar(s, _papel(s, "agente"), {"messages": [{"role": "user", "content": "Responda só com a palavra: pronto"}], "max_tokens": 32,
                                             "chat_template_kwargs": {"enable_thinking": False}})
    s.exigir(r.status == 200, f"conversa pelo nome do papel: veio {r.status} ({r.texto[:120]})")
    problema = julgar_resposta(r.json)
    s.exigir(problema is None, problema or "")


@prova("B04", "Raciocínio com limite: passado o limite, o modelo responde")
def _(s: Suite):
    _nivel_b(s)
    r = _conversar(s, _papel(s, "agente"), {"messages": [{"role": "user", "content": "Quanto é 17 vezes 23? Responda em uma frase curta."}],
                                             "max_tokens": 500, "reasoning_budget_tokens": 64})
    s.exigir(r.status == 200, f"conversa com reasoning_budget_tokens: veio {r.status} ({r.texto[:120]})")
    problema = julgar_resposta(r.json) or julgar_raciocinio_com_limite(r.json)
    s.exigir(problema is None, problema or "")
    return {"raciocinio_caracteres": len(_mensagem(r.json).get("reasoning_content") or "")}


@prova("B05", "Ferramenta: o pedido de edição vira a chamada certa")
def _(s: Suite):
    _nivel_b(s)
    ferramenta = {"type": "function", "function": {"name": "cortar_trecho", "description": "Corta (remove) um trecho do vídeo.",
                                                   "parameters": {"type": "object", "properties": {"inicio_s": {"type": "number"},
                                                                                                    "fim_s": {"type": "number"}},
                                                                  "required": ["inicio_s", "fim_s"]}}}
    r = _conversar(s, _papel(s, "agente"), {"messages": [
        {"role": "system", "content": "Você é o assistente de um editor de vídeo. Use a ferramenta quando o pedido for uma edição."},
        {"role": "user", "content": "Corte do segundo 12 ao 18."}], "tools": [ferramenta], "tool_choice": "auto", "max_tokens": 300,
        "chat_template_kwargs": {"enable_thinking": False}})
    s.exigir(r.status == 200, f"conversa com ferramenta: veio {r.status} ({r.texto[:120]})")
    problema = julgar_ferramenta(r.json, "cortar_trecho", {"inicio_s": 12, "fim_s": 18})
    s.exigir(problema is None, problema or "")


@prova("B06", "Imagem: a figura vai dentro do pedido, e arquivo do disco é recusado")
def _(s: Suite):
    _nivel_b(s)
    papel = _papel(s, "visao")
    pergunta = {"type": "text", "text": "Qual é a cor desta imagem? Responda com uma palavra."}
    r = _conversar(s, papel, {"messages": [{"role": "user", "content": [pergunta, {"type": "image_url", "image_url": {"url": _png_vermelho()}}]}],
                              "max_tokens": 32, "chat_template_kwargs": {"enable_thinking": False}})
    s.exigir(r.status == 200, f"conversa com imagem: veio {r.status} ({r.texto[:120]})")
    texto = (_mensagem(r.json).get("content") or "").lower()
    s.exigir("vermelh" in texto, f"a figura era vermelha e a resposta foi {texto[:60]!r}")
    disco = _conversar(s, papel, {"messages": [{"role": "user", "content": [pergunta, {"type": "image_url",
                                                                                         "image_url": {"url": "file:///C:/Windows/win.ini"}}]}],
                                  "max_tokens": 16})
    s.exigir(400 <= disco.status < 500, f"image_url com file:// deveria ser recusado, veio {disco.status}")


@prova("B07", "Depois de responder, o modelo aparece como carregado")
def _(s: Suite):
    _nivel_b(s)
    agente = _papel(s, "agente")["modelo"]["id"]
    d = s.pedir("GET", "/api/modelos").json
    m = next(p["modelo"] for p in d["papeis"] if p["modelo"]["id"] == agente)
    s.exigir(m["estado"] == "loaded" and m["carregado"] is True, f"{agente}: estado {m['estado']!r}, carregado {m['carregado']}")
    abertos = {x["id"]: x["estado"] for x in s.pedir("GET", "/api/estado").json["modelos"]}
    s.exigir(abertos.get(agente) == "loaded", f"{agente} não aparece como loaded em /api/estado")


@prova("B08", "Medida de um minuto: velocidade do agente e dos vetores")
def _(s: Suite):
    _nivel_b(s)
    r = s.pedir("POST", "/api/medir", {"papel": _papel(s, "agente")["papel"]}, prazo=300)
    if r.status == 409 and r.codigo == "OCUPADO":
        raise Pulo("outra medida ou pergunta estava em andamento")
    s.exigir(r.status == 200, f"medir o agente: veio {r.status} ({r.texto[:120]})")
    s.exigir_campos(r.json, {"modelo": str, "leitura_tok_s": (int, float), "geracao_tok_s": (int, float), "contexto": (int, None),
                             "segundos": (int, float), "carga_s": (int, float, None), "vram_mb": (int, None)}, "medida do agente")
    s.exigir(r.json["geracao_tok_s"] > 0 and r.json["leitura_tok_s"] > 0, "velocidade zero")
    v = s.pedir("POST", "/api/medir", {"papel": _papel(s, "vetores")["papel"]}, prazo=300)
    s.exigir(v.status == 200, f"medir os vetores: veio {v.status} ({v.texto[:120]})")
    s.exigir_campos(v.json, {"modelo": str, "dimensao": int, "trechos_s": (int, float)}, "medida dos vetores")
    return {"geracao_tok_s": r.json["geracao_tok_s"], "trechos_s": v.json["trechos_s"]}


@prova("B09", "Conversa com a chave errada devolve 401")
def _(s: Suite):
    _nivel_b(s)
    r = _conversar(s, _papel(s, "agente"), {"messages": [{"role": "user", "content": "oi"}], "max_tokens": 4},
                   chave="chave-errada-" + secrets.token_hex(8))
    s.exigir(r.status == 401, f"conversa com a chave errada: veio {r.status}")


def _deste_computador(maquina: str) -> bool:
    """So da para abrir um soquete num endereco que e deste computador."""
    try:
        familia = socket.getaddrinfo(maquina, 0, type=socket.SOCK_STREAM)[0][0]
        with socket.socket(familia, socket.SOCK_STREAM) as s:
            s.bind((maquina, 0))
        return True
    except OSError:
        return False


def _portas_da_familia(porta: int, maquina: str = "127.0.0.1") -> list[tuple[str, int]] | None:
    """As outras escutas TCP (endereco, porta) do programa que atende em maquina:porta e dos programas que ele abriu. None quando
    nao da para ver: outro sistema, outro computador, ninguem escutando ali, ou a consulta aos processos nao respondeu."""
    if os.name != "nt" or not _deste_computador(maquina):
        return None
    def linhas(*comando):
        r = subprocess.run(comando, capture_output=True, text=True, errors="replace", timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
        return r.stdout.splitlines() if r.returncode == 0 else []
    escutas = []  # (endereco, porta, processo); quem escuta nao tem endereco do outro lado, e isso nao depende do idioma do Windows
    for tipo in ("TCP", "TCPv6"):
        for linha in linhas("netstat", "-ano", "-p", tipo):
            c = linha.split()
            if len(c) >= 5 and c[2] in ("0.0.0.0:0", "[::]:0") and c[-1].isdigit():
                endereco, _, numero = c[1].rpartition(":")
                escutas.append((endereco.strip("[]"), int(numero), int(c[-1])))
    # Dois programas podem ter a mesma porta em enderecos diferentes: vale o endereco pedido, e so na falta dele o "todos".
    exatos = ("127.0.0.1", "::1") if maquina == "localhost" else (maquina,)
    na_porta = [(e, p) for e, x, p in escutas if x == porta]
    dono = next((p for e, p in na_porta if e in exatos), None) or next((p for e, p in na_porta if e in ("0.0.0.0", "::")), None)
    processos = {}  # numero -> (pai, quando nasceu)
    for linha in linhas("powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | ForEach-Object "
                        "{ \"$($_.ProcessId) $($_.ParentProcessId) $($_.CreationDate.Ticks)\" }"):
        if m := re.fullmatch(r"(\d+) (\d+) (\d*)", linha):
            processos[int(m[1])] = (int(m[2]), int(m[3] or 0))
    if dono not in processos:
        return None
    # O Windows reaproveita numeros de processo: quem nasceu antes do "pai" nao e filho dele.
    familia, novos = {dono}, {dono}
    while novos:
        novos = {n for n, (pai, nasceu) in processos.items() if pai in novos and nasceu >= processos[pai][1]} - familia
        familia |= novos
    return sorted({(e, x) for e, x, p in escutas if p in familia and (x, p) != (porta, dono)})


def _serve_modelos_sem_chave(endereco: str, porta: int) -> bool:
    """Lista os modelos ou aceita um pedido de texto sem a chave? Um painel, um redirecionamento e quem recusa (401, 403, 404,
    405) nao contam. O pedido de texto vai vazio: quem pede chave recusa antes de olhar o corpo."""
    vazio = json.dumps({"max_tokens": 1, "n_predict": 1}).encode()
    for metodo, rota in (("GET", "/v1/models"), ("POST", "/v1/chat/completions"), ("POST", "/completion")):
        c = http.client.HTTPConnection(endereco, porta, timeout=10)
        try:
            c.request(metodo, rota, vazio if metodo == "POST" else None, {"Content-Type": "application/json"} if metodo == "POST" else {})
            r = c.getresponse()
            d = json.loads(r.read(1_000_000))
        except (ConnectionRefusedError, TimeoutError):
            return False  # fechou, ou aceita a conexao e nao responde: nao vale esperar mais duas vezes
        except (OSError, http.client.HTTPException, ValueError):
            continue  # nao fala HTTP, ou responde outra coisa: nao e por ali que se usa um modelo
        finally:
            c.close()
        if not isinstance(d, dict):
            continue
        if metodo == "GET" and r.status == 200 and isinstance(d.get("data"), list) or metodo == "POST" and r.status in (200, 400, 422, 500):
            return True
    return False


def portas_sem_chave(porta: int, maquina: str = "127.0.0.1") -> tuple[list[int], list[int]] | None:
    """(as outras portas do servidor e dos programas que ele abriu, as que servem modelo sem chave)."""
    try:
        outras = _portas_da_familia(porta, maquina)
    except (OSError, subprocess.SubprocessError):  # sem netstat ou PowerShell neste computador
        return None
    if outras is None:
        return None
    todos = {"0.0.0.0": "127.0.0.1", "::": "::1"}
    abertas = {x for e, x in outras if _serve_modelos_sem_chave(todos.get(e, e), x)}
    return sorted({x for _, x in outras}), sorted(abertas)


@prova("B11", "Nenhuma outra porta aberta pelo servidor de modelos atende sem a chave")
def _(s: Suite):
    _nivel_b(s)
    if (s.doc.get("autenticacao") or {}).get("portas_dos_modelos") == "livre":
        raise Pulo("a instalação declara que essas portas atendem sem a chave (autenticacao.portas_dos_modelos: livre)")
    base = urllib.parse.urlsplit(s.base_modelos())
    achado = portas_sem_chave(base.port or 80, base.hostname or "")
    if achado is None:
        raise Pulo("não deu para ver daqui as portas dos programas que o servidor de modelos abriu")
    outras, abertas = achado
    s.exigir(not abertas, f"atende sem chave na porta {', '.join(map(str, abertas))}: qualquer programa que a ache usa os modelos")
    return {"outras_portas": len(outras)}


@prova("B10", "A suíte tira da memória só o que carregou e libera a reserva")
def _(s: Suite):
    _nivel_b(s)
    carregados = list(s.carregou)
    for ident in carregados:
        r = s.pedir("POST", "/api/descarregar", {"modelo": ident}, prazo=120)
        s.exigir(r.status == 200 and r.json.get("ok") is True, f"descarregar {ident}: veio {r.status}")
        s.carregou.remove(ident)
    time.sleep(1)
    abertos = {x["id"]: x["estado"] for x in s.pedir("GET", "/api/estado").json["modelos"]}
    for ident in carregados:
        s.exigir(abertos.get(ident) not in ("loaded", "loading"), f"{ident} continua na memória depois de descarregar")
    for ident in s.antes:
        s.exigir(abertos.get(ident) in ("loaded", "loading"), f"{ident} estava carregado antes da suíte e saiu da memória")
    for token in list(s.reservas):
        s.exigir(s.liberar(token).status == 200, "liberar a reserva da suíte falhou")
    return {"descarregados": carregados, "ficaram": sorted(s.antes)}


# ---------- Relatorio ----------

def relatorio(central: str, itens: list[dict], nivel: str) -> dict:
    """O resultado em JSON, para guardar. Nunca leva a chave."""
    contagem = {estado: sum(i["estado"] == estado for i in itens) for estado in ("passou", "falhou", "pulado")}
    contrato = next((i["dados"]["contrato"] for i in itens if i["id"] == "A01" and i.get("dados")), None)
    especificacao = json.loads((AQUI / "contrato-de-bolso.json").read_text(encoding="utf-8"))["minimo"]
    return {"suite": VERSAO_DA_SUITE, "especificacao": especificacao, "central": central, "contrato": contrato, "nivel": nivel,
            "quando": time.strftime("%Y-%m-%dT%H:%M:%S"), "itens": itens,
            "resumo": {"passaram": contagem["passou"], "falharam": contagem["falhou"], "pulados": contagem["pulado"]}}


def linha(item: dict) -> str:
    return f"{item['id']}  {item['estado']:7} {item['titulo']}" + (f"\n     {item['detalhe']}" if item["detalhe"] else "")


def texto(r: dict) -> str:
    linhas = [f"Conformidade com o contrato de bolso {r['especificacao']} (suíte {r['suite']}, nível {r['nivel']})",
              f"central: {r['central']}, contrato {r['contrato'] or 'não lido'}", ""]
    linhas += [linha(i) for i in r["itens"]]
    resumo = r["resumo"]
    linhas += ["", f"Resultado: {resumo['passaram']} passaram, {resumo['falharam']} falharam, {resumo['pulados']} pulados."]
    return "\n".join(linhas)


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Suíte de conformidade do contrato de bolso do Cofre")
    ap.add_argument("--central", default="http://127.0.0.1:8070", help="endereço da central a conferir")
    ap.add_argument("--modelos", default="", help="endereço do servidor de modelos; sem isto, vale o que o contrato diz")
    ap.add_argument("--nivel", choices=["a", "b"], default="a", help="a: sem carregar modelo; b: com modelo (usa a placa)")
    ap.add_argument("--chave-arquivo", default="", help="arquivo com a chave na primeira linha")
    ap.add_argument("--chave-env", default="COFRE_CHAVE", help="variável de ambiente com a chave")
    ap.add_argument("--json", default="", help="grava o relatório neste arquivo")
    ap.add_argument("--provas", action="store_true", help="lista as provas e sai")
    a = ap.parse_args(argv)
    if a.provas:
        print("\n".join(f"{ident}  nível {nivel}  {titulo}" for ident, titulo, nivel, _ in _PROVAS))
        return 0
    chave = os.environ.get(a.chave_env, "")
    if a.chave_arquivo:
        try:
            chave = Path(a.chave_arquivo).read_text(encoding="utf-8-sig").splitlines()[0].strip()
        except (OSError, IndexError):
            print(f"Não consegui ler a chave em {a.chave_arquivo}.", file=sys.stderr)
            return 2
    try:
        suite = Suite(a.central, a.modelos or None, chave, a.nivel, avisar=lambda item: print(linha(item), flush=True))
    except ValueError as erro:
        print(f"Não dá para usar esta chave: {erro}.", file=sys.stderr)
        return 2
    print(f"Conferindo {a.central} (nível {a.nivel}). Ctrl+C para no meio e mostra o que já foi conferido.\n", flush=True)
    itens = suite.rodar()
    r = relatorio(a.central, itens, a.nivel)
    resumo = r["resumo"]
    print(f"\nResultado: {resumo['passaram']} passaram, {resumo['falharam']} falharam, {resumo['pulados']} pulados.")
    if a.json:
        Path(a.json).write_text(json.dumps(r, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"Relatório em {a.json}")
    return 1 if resumo["falharam"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
