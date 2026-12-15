#!/usr/bin/env python3
"""Valida config.json, data/<cidade>/*.json, fontes*.json e os YAML de .github.

Roda em todo PR (GitHub Actions) e localmente:

    python scripts/validar.py

Os .yml de .github são lidos por um subconjunto de YAML da biblioteca padrão
(mapas, listas, escalares e âncoras). A checagem não depende de PyYAML.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import re
import sys
import unicodedata
import urllib.parse
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
FORMATS = {"presencial", "hibrido"}
COSTS = {"gratis", "pago", "desconhecido"}
REGS = {"livre", "inscricao", "aprovacao", "ingresso"}
STATUS = {"confirmado", "a-confirmar", "cancelado"}
IDIOMAS = {"pt", "en", "es", "multi"}
RESUMO_IDIOMAS = ("pt", "en", "es")
RESUMO_MAX = 240
VIAS = {"feed", "correio", "whatsapp", "sugestao", "manual", "desconhecida"}
CAMPOS_HISTORICO = {"start", "end", "venue", "status"}
# Id estável: «luma», «luma:maravalley», «correio:sympla», «whatsapp:riotech».
ID_FONTE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*(?::[a-z0-9]+(?:-[a-z0-9]+)*)?$")
# Domínio solto, quando a origem não é um calendário de fontes.json.
DOMINIOS = {
    "luma.com": "luma",
    "lu.ma": "luma",
    "sympla.com.br": "sympla",
    "meetup.com": "meetup",
    "even3.com.br": "even3",
    "doity.com.br": "doity",
    "eventbrite.com": "eventbrite",
    "eventbrite.com.br": "eventbrite",
    "gdg.community.dev": "gdg",
    "usergroups.databricks.com": "databricks",
    "rio.websummit.com": "websummit",
    "shotgun.live": "shotgun",
    "feverup.com": "fever",
    "ra.co": "ra",
    "bandsintown.com": "bandsintown",
    "songkick.com": "songkick",
    "eventim.com.br": "eventim",
    "eventim.com": "eventim",
    "nomads.com": "nomads",
    "ims.com.br": "ims",
    "ccbb.com.br": "ccbb",
    "mam.rio": "mam",
    "sescrio.org.br": "sesc",
    "mundolingo.org": "mundolingo",
    "internations.org": "internations",
}
# Grafias antigas de «source» que não são o nome de um calendário.
ALIASES = {
    "luma": "luma",
    "sympla": "sympla",
    "meetup": "meetup",
    "even3": "even3",
    "whatsapp-riotech": "whatsapp:riotech",
    "whatsapp": "whatsapp:riotech",
    "site-oficial": "manual",
    "manual": "manual",
    "databricks-usergroups": "databricks",
    "databricks": "databricks",
    "correio": "manual",
}
FONTES_TECH = ROOT / "fontes.json"
FONTES_ROLES = ROOT / "fontes_roles.json"
DIAS_RRULE = {"MO", "TU", "WE", "TH", "FR", "SA", "SU"}
ID_CIDADE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _fuso_valido(nome: str) -> bool:
    try:
        ZoneInfo(nome)
    except Exception:
        return False
    return True


def _normalizar_cidade(item: dict, *, legado: bool = False) -> tuple[dict | None, list[str]]:
    """Valida e normaliza uma entrada de cidade de config.json."""
    errs: list[str] = []
    if not isinstance(item, dict):
        return None, ["config.json: cidade precisa ser um objeto"]
    if legado:
        cid = str(item.get("id") or "rio").strip().lower()
        nome = str(item.get("nome") or "").strip()
        sigla = str(item.get("sigla") or ("Rio" if cid == "rio" else nome)).strip()
        pais = str(item.get("pais") or "BR").strip()
        moeda = str(item.get("moeda") or "BRL").strip()
        lang_default = str(item.get("lang_default") or "pt").strip()
        timezone = str(item.get("timezone") or item.get("fuso") or "").strip()
        aliases = item.get("aliases") if "aliases" in item else item.get("variantes")
        bairros = item.get("bairros") if "bairros" in item else []
        ativo = bool(item.get("ativo", True))
        onde = "config.json: cidade"
        if not nome:
            errs.append(f"{onde}.nome vazio")
        if not timezone:
            errs.append(f"{onde}.fuso vazio")
        elif not _fuso_valido(timezone):
            errs.append(f"{onde}.fuso inválido ({timezone})")
        if not isinstance(aliases, list) or not aliases:
            errs.append(f"{onde}.variantes precisa ser uma lista")
        if not isinstance(bairros, list):
            errs.append(f"{onde}.bairros precisa ser uma lista")
    else:
        cid = str(item.get("id") or "").strip().lower()
        nome = str(item.get("nome") or "").strip()
        sigla = str(item.get("sigla") or "").strip()
        pais = str(item.get("pais") or "").strip()
        moeda = str(item.get("moeda") or "").strip()
        lang_default = str(item.get("lang_default") or "").strip()
        timezone = str(item.get("timezone") or "").strip()
        aliases = item.get("aliases")
        bairros = item.get("bairros")
        ativo = item.get("ativo")
        onde = f"config.json: cidade {cid or '?'}"
        if not cid or not ID_CIDADE.fullmatch(cid):
            errs.append(f"{onde}: «id» inválido")
        if not nome:
            errs.append(f"{onde}: «nome» vazio")
        if not sigla:
            errs.append(f"{onde}: «sigla» vazio")
        if not pais:
            errs.append(f"{onde}: «pais» vazio")
        if not moeda:
            errs.append(f"{onde}: «moeda» vazio")
        if not lang_default:
            errs.append(f"{onde}: «lang_default» vazio")
        if not timezone:
            errs.append(f"{onde}: «timezone» vazio")
        elif not _fuso_valido(timezone):
            errs.append(f"{onde}: «timezone» inválido ({timezone})")
        if not isinstance(aliases, list) or not aliases or not all(isinstance(a, str) and a.strip() for a in aliases):
            errs.append(f"{onde}: «aliases» precisa ser uma lista não vazia de textos")
        if not isinstance(bairros, list) or not all(isinstance(b, str) and b.strip() for b in bairros):
            errs.append(f"{onde}: «bairros» precisa ser uma lista de textos")
        if not isinstance(ativo, bool):
            errs.append(f"{onde}: «ativo» precisa ser booleano")
    if errs:
        return None, errs
    aliases_limpos = [str(a).strip() for a in aliases]
    bairros_limpos = [str(b).strip() for b in bairros]
    norm = {
        "id": cid,
        "nome": nome,
        "sigla": sigla,
        "pais": pais,
        "moeda": moeda,
        "lang_default": lang_default,
        "timezone": timezone,
        "aliases": aliases_limpos,
        "bairros": bairros_limpos,
        "ativo": bool(ativo),
        # Compatibilidade com código/testes que liam o formato antigo.
        "fuso": timezone,
        "variantes": aliases_limpos,
    }
    recintos = item.get("recintos")
    if isinstance(recintos, dict):
        mapa: dict[str, int] = {}
        for chave, valor in recintos.items():
            if not isinstance(chave, str) or not chave.strip():
                errs.append(f"{onde}: «recintos» tem chave inválida")
                continue
            if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
                errs.append(f"{onde}: «recintos.{chave}» precisa ser inteiro positivo")
                continue
            mapa[chave.strip()] = valor
        if mapa:
            norm["recintos"] = mapa
    elif recintos is not None:
        errs.append(f"{onde}: «recintos» precisa ser um objeto")
    nota = item.get("nota_recintos")
    if isinstance(nota, str) and nota.strip():
        norm["nota_recintos"] = nota.strip()
    if errs:
        return None, errs
    return norm, []


def erros_config(dados: object) -> list[str]:
    """Valida config.json (lista «cidades» ou objeto legado «cidade»)."""
    if not isinstance(dados, dict):
        return ["config.json precisa ser um objeto"]
    errs: list[str] = []
    cidades: list[dict] = []
    if "cidades" in dados:
        lista = dados.get("cidades")
        if not isinstance(lista, list) or not lista:
            return ["config.json precisa de uma lista não vazia «cidades»"]
        vistos: set[str] = set()
        for item in lista:
            norm, item_errs = _normalizar_cidade(item, legado=False)
            errs.extend(item_errs)
            if norm:
                if norm["id"] in vistos:
                    errs.append(f"config.json: id de cidade repetido ({norm['id']})")
                vistos.add(norm["id"])
                cidades.append(norm)
    elif "cidade" in dados:
        norm, item_errs = _normalizar_cidade(dados.get("cidade"), legado=True)
        errs.extend(item_errs)
        if norm:
            cidades.append(norm)
    else:
        return ["config.json precisa de uma lista «cidades» ou objeto «cidade»"]
    if not errs and not any(c["ativo"] for c in cidades):
        errs.append("config.json precisa ter ao menos uma cidade ativa")
    return errs


def carregar_cidades(path: Path | None = None, *, apenas_ativas: bool = False) -> list[dict]:
    """Carrega cidades de config.json (aceita lista «cidades» e o legado «cidade»)."""
    arquivo = path or (ROOT / "config.json")
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    errs = erros_config(dados)
    if errs:
        raise SystemExit(errs[0])
    cidades: list[dict] = []
    if "cidades" in dados:
        for item in dados["cidades"]:
            norm, _ = _normalizar_cidade(item, legado=False)
            if norm:
                cidades.append(norm)
    else:
        norm, _ = _normalizar_cidade(dados["cidade"], legado=True)
        if norm:
            cidades.append(norm)
    if apenas_ativas:
        return [c for c in cidades if c["ativo"]]
    return cidades


def cidades_ativas(path: Path | None = None) -> list[dict]:
    """Cidades com ativo=true em config.json."""
    return carregar_cidades(path, apenas_ativas=True)


def cidade_por_id(cidade_id: str, path: Path | None = None) -> dict | None:
    alvo = (cidade_id or "").strip().lower()
    for cidade in carregar_cidades(path):
        if cidade["id"] == alvo:
            return cidade
    return None


def carregar_cidade(path: Path | None = None) -> dict:
    """Cidade padrão (rio se ativa, senão a primeira ativa em config.json)."""
    ativas = cidades_ativas(path)
    for cidade in ativas:
        if cidade["id"] == "rio":
            return cidade
    return ativas[0]


def dir_cidade(cidade_id: str | None = None, root: Path | None = None) -> Path:
    base = root or ROOT
    cid = (cidade_id or CIDADE["id"]).strip().lower()
    return base / "data" / cid


def caminhos_cidade(cidade_id: str | None = None, root: Path | None = None) -> dict[str, Path]:
    pasta = dir_cidade(cidade_id, root)
    return {
        "dir": pasta,
        "events": pasta / "events.json",
        "roles": pasta / "roles.json",
        "blocos": pasta / "blocos.json",
        "descartados": pasta / "descartados.json",
        "fixos": pasta / "roles_fixos.json",
    }


CIDADES = carregar_cidades()
CIDADES_ATIVAS = [c for c in CIDADES if c["ativo"]]
CIDADE = carregar_cidade()
FUSO = ZoneInfo(str(CIDADE["timezone"]))
RIO = FUSO
REQUIRED = ["id", "title", "start", "format", "cost", "registration", "url", "tags"]
DESCARTADOS = dir_cidade(CIDADE["id"]) / "descartados.json"
ROLES = dir_cidade(CIDADE["id"]) / "roles.json"
BLOCOS = dir_cidade(CIDADE["id"]) / "blocos.json"
FIXOS = dir_cidade(CIDADE["id"]) / "roles_fixos.json"
TAGS_ROLES = ROOT / "data" / "tags_roles.json"
TAGS_BLOCOS = ROOT / "data" / "tags_blocos.json"


_FRAGMENTO_SHOW = re.compile(r"show-[a-z0-9]+(?:-[a-z0-9]+)*")


def url_chave(url: str) -> str:
    """Chave de comparação: sem query, sem barra final, em minúsculas.

    Sem esquema, assume https://. Tira www. e trata lu.ma como luma.com.
    O fragmento só entra quando é «#show-…»: é o que separa os shows de um
    mesmo artigo (um artigo lista vários shows na mesma URL). Os outros
    fragmentos (#ingressos, #topo) continuam fora da chave.
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    partes = urllib.parse.urlsplit(raw)
    host = partes.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if host == "lu.ma":
        host = "luma.com"
    path = partes.path.rstrip("/").lower()
    fragmento = partes.fragment.lower()
    sufixo = f"#{fragmento}" if _FRAGMENTO_SHOW.fullmatch(fragmento) else ""
    return f"{host}{path}{sufixo}"


def ler_descartados(path: Path | None = None) -> dict | str:
    """Devolve o JSON ou uma mensagem de erro."""
    arquivo = path or DESCARTADOS
    if not arquivo.exists():
        return {"urls": []}
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return f"data/descartados.json não é JSON válido ({exc.msg})"
    if not isinstance(dados, dict):
        return "data/descartados.json precisa ser um objeto"
    return dados


def erros_descartados(dados: dict) -> list[str]:
    errs: list[str] = []
    urls = dados.get("urls")
    if not isinstance(urls, list):
        return ["data/descartados.json precisa de uma lista «urls»"]
    vistas: set[str] = set()
    for i, item in enumerate(urls, 1):
        onde = f"data/descartados.json item {i}"
        if not isinstance(item, dict):
            errs.append(f"{onde}: precisa ser um objeto")
            continue
        if not str(item.get("url") or "").strip():
            errs.append(f"{onde}: falta «url»")
        if not str(item.get("motivo") or "").strip():
            errs.append(f"{onde}: falta «motivo»")
        if not isinstance(item.get("fonte"), str) or not ID_FONTE.fullmatch(item["fonte"]):
            errs.append(f"{onde}: falta «fonte» (id estável)")
        if item.get("via") not in VIAS:
            errs.append(f"{onde}: «via» deve ser um de {sorted(VIAS)}")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(item.get("data") or "")):
            errs.append(f"{onde}: «data» precisa ser AAAA-MM-DD")
        chave = url_chave(item.get("url") or "")
        if chave and chave in vistas:
            errs.append(f"{onde}: url repetida")
        if chave:
            vistas.add(chave)
    return errs


def chaves_descartadas(path: Path | None = None) -> set[str]:
    dados = ler_descartados(path)
    if isinstance(dados, str):
        return set()
    chaves = set()
    for item in dados.get("urls") or []:
        if isinstance(item, dict):
            chave = url_chave(item.get("url") or "")
            if chave:
                chaves.add(chave)
    return chaves


def _host_limpo(valor: str | None) -> str:
    """Host sem www. Nome com espaço não é host. lu.ma vira luma.com."""
    bruto = (valor or "").strip()
    if not bruto or any(c in bruto for c in " ()"):
        return ""
    if "://" not in bruto and "/" not in bruto:
        host = bruto.lower()
    else:
        if "://" not in bruto:
            bruto = "https://" + bruto
        host = urllib.parse.urlsplit(bruto).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if host == "lu.ma":
        host = "luma.com"
    return host


def _dominio_solto(host: str) -> str | None:
    if not host:
        return None
    if host in DOMINIOS:
        return DOMINIOS[host]
    if "eventbrite." in host:
        return "eventbrite"
    return None


class TabelaFontes:
    """Uma tabela: nome do calendário → id, mais os domínios soltos."""

    def __init__(self, por_nome: dict[str, str], ids: set[str]):
        self.por_nome = por_nome
        self.ids = ids


def _ler_fontes(path: Path) -> list:
    if not path.exists():
        return []
    dados = json.loads(path.read_text(encoding="utf-8"))
    fontes = dados.get("fontes") if isinstance(dados, dict) else None
    return fontes if isinstance(fontes, list) else []


def tabela_fontes(root: Path | None = None) -> TabelaFontes:
    """Lê o id de fontes.json e fontes_roles.json. O nome casa o calendário."""
    base = root or ROOT
    por_nome: dict[str, str] = {}
    ids: set[str] = set()
    for path in (base / "fontes.json", base / "fontes_roles.json"):
        for fonte in _ler_fontes(path):
            if not isinstance(fonte, dict):
                continue
            nome = str(fonte.get("nome") or "").strip()
            ident = fonte.get("id")
            if not nome or not isinstance(ident, str):
                continue
            por_nome[nome] = ident
            ids.add(ident)
    return TabelaFontes(por_nome, ids)


def resolver(source: str | None, url: str | None = None, tabela: TabelaFontes | None = None) -> tuple[str, bool]:
    """Devolve (id, conhecido).

    Conhecido é um calendário de fontes.json ou fontes_roles.json, casado pelo
    nome (ou pelo próprio id, se já vier com dois-pontos). Domínio solto
    («luma.com», «sympla») não é calendário: cai em «luma», «sympla», ….
    """
    tab = tabela or tabela_fontes()
    bruto = (source or "").strip()
    if bruto in tab.por_nome:
        return tab.por_nome[bruto], True
    if ":" in bruto and ID_FONTE.fullmatch(bruto) and bruto in tab.ids:
        return bruto, True
    host = _host_limpo(bruto) or _host_limpo(url)
    solto = _dominio_solto(host)
    if solto:
        return solto, False
    alias = ALIASES.get(bruto.lower()) or ALIASES.get(host)
    if alias:
        return alias, False
    if ":" in bruto and ID_FONTE.fullmatch(bruto):
        return bruto, False
    return "manual", False


def canalizar(fonte: str, via: str, conhecido: bool) -> str:
    """Correio de domínio solto vira «correio:sympla». Calendário conhecido fica."""
    if (
        via == "correio"
        and not conhecido
        and ":" not in fonte
        and fonte not in {"manual", "whatsapp:riotech"}
        and ID_FONTE.fullmatch(f"correio:{fonte}")
    ):
        return f"correio:{fonte}"
    return fonte


def via_migrada(fonte: str, conhecido: bool, added: str, datas_whatsapp: set[str]) -> str:
    """Via a partir do que «source» já dizia.

    luma.com (e qualquer domínio solto) sem calendário conhecido: «whatsapp»
    se «added» cai num dia de importação do WhatsApp; senão «desconhecida».
    """
    if fonte == "whatsapp:riotech":
        return "whatsapp"
    if fonte == "manual":
        return "manual"
    if conhecido:
        return "feed"
    if added in datas_whatsapp:
        return "whatsapp"
    return "desconhecida"


def anexar_visto(evento: dict, fonte: str, via: str, data: str) -> bool:
    """Acrescenta {fonte, via, data} sem repetir o par fonte+via."""
    if not fonte or not via:
        return False
    vistos = evento.get("vistos")
    if not isinstance(vistos, list):
        vistos = []
        evento["vistos"] = vistos
    for item in vistos:
        if isinstance(item, dict) and item.get("fonte") == fonte and item.get("via") == via:
            return False
    vistos.append({"fonte": fonte, "via": via, "data": data})
    return True


def preencher_origem(evento: dict, via: str | None, data: str, tabela: TabelaFontes | None = None) -> None:
    """Garante fonte, via e um visto. Não troca origem que já está preenchida."""
    via_final = evento.get("via") or via or "manual"
    if via_final not in VIAS:
        via_final = "manual"
    if not evento.get("fonte"):
        fonte, conhecido = resolver(evento.get("source"), evento.get("url"), tabela)
        evento["fonte"] = canalizar(fonte, via_final, conhecido)
    evento["via"] = via_final
    anexar_visto(evento, str(evento["fonte"]), str(evento["via"]), data)


def erros_origem(evento: dict, onde: str) -> list[str]:
    """fonte, via, vistos e, se houver, historico."""
    errs: list[str] = []
    fonte = evento.get("fonte")
    if not isinstance(fonte, str) or not ID_FONTE.fullmatch(fonte):
        errs.append(f"{onde}: «fonte» precisa ser um id estável (ex.: luma:maravalley)")
    if evento.get("via") not in VIAS:
        errs.append(f"{onde}: «via» deve ser um de {sorted(VIAS)}")
    vistos = evento.get("vistos")
    if not isinstance(vistos, list) or not vistos:
        errs.append(f"{onde}: «vistos» precisa listar quem viu o evento")
    else:
        pares: set[tuple] = set()
        for j, item in enumerate(vistos, 1):
            if not isinstance(item, dict):
                errs.append(f"{onde}: vistos {j} precisa ser um objeto")
                continue
            ident = item.get("fonte")
            if not isinstance(ident, str) or not ID_FONTE.fullmatch(ident):
                errs.append(f"{onde}: vistos {j} tem «fonte» inválido")
            if item.get("via") not in VIAS:
                errs.append(f"{onde}: vistos {j} tem «via» inválido")
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(item.get("data") or "")):
                errs.append(f"{onde}: vistos {j} «data» precisa ser AAAA-MM-DD")
            par = (item.get("fonte"), item.get("via"))
            if par in pares:
                errs.append(f"{onde}: vistos repete fonte+via")
            pares.add(par)
    hist = evento.get("historico")
    if hist is None:
        return errs
    if not isinstance(hist, list):
        errs.append(f"{onde}: «historico» precisa ser uma lista")
        return errs
    for j, item in enumerate(hist, 1):
        if not isinstance(item, dict):
            errs.append(f"{onde}: historico {j} precisa ser um objeto")
            continue
        if item.get("campo") not in CAMPOS_HISTORICO:
            errs.append(f"{onde}: historico {j} «campo» inválido")
        if not isinstance(item.get("antes"), str) or not isinstance(item.get("depois"), str):
            errs.append(f"{onde}: historico {j} precisa de «antes» e «depois»")
        ident = item.get("fonte")
        if not isinstance(ident, str) or not ID_FONTE.fullmatch(ident):
            errs.append(f"{onde}: historico {j} tem «fonte» inválido")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(item.get("data") or "")):
            errs.append(f"{onde}: historico {j} «data» precisa ser AAAA-MM-DD")
        if "aplicado" in item and not isinstance(item.get("aplicado"), bool):
            errs.append(f"{onde}: historico {j} «aplicado» precisa ser verdadeiro ou falso")
    return errs


def erros_arquivo_fontes(path: Path, cidades_validas: set[str] | None = None) -> list[str]:
    """Cada fonte tem um id único no formato estável e campo «cidade» válido."""
    nome = path.name
    if not path.exists():
        return [f"{nome}: arquivo ausente"]
    try:
        dados = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{nome} não é JSON válido ({exc.msg})"]
    if not isinstance(dados, dict) or not isinstance(dados.get("fontes"), list):
        return [f"{nome} precisa de uma lista «fontes»"]
    validas = cidades_validas if cidades_validas is not None else {c["id"] for c in carregar_cidades()}
    errs: list[str] = []
    vistos: set[str] = set()
    for i, fonte in enumerate(dados["fontes"], 1):
        onde = f"{nome} fonte {i}"
        if not isinstance(fonte, dict):
            errs.append(f"{onde}: precisa ser um objeto")
            continue
        ident = fonte.get("id")
        if not isinstance(ident, str) or not ID_FONTE.fullmatch(ident):
            errs.append(f"{onde}: «id» inválido ({fonte.get('nome') or '?'})")
        else:
            if ident in vistos:
                errs.append(f"{onde}: id repetido ({ident})")
            vistos.add(ident)
        cidade = fonte.get("cidade")
        if not isinstance(cidade, str) or not cidade.strip():
            errs.append(f"{onde}: falta «cidade» ({ident or fonte.get('nome') or '?'})")
        elif cidade.strip().lower() not in validas:
            errs.append(f"{onde}: «cidade» desconhecida ({cidade})")
    return errs


def _sem_acento(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in base if not unicodedata.combining(c))


def descricao_luma_generica(texto: str | None) -> bool:
    """Texto padrão do ICS da Luma, não a descrição de quem organiza.

    «Obtenha informações atualizadas em…», «Get up-to-date information at…»
    ou só «Organizado por…» / «Organized by…». Um texto real que cita
    «organized by» no meio não entra aqui.
    """
    if not isinstance(texto, str) or not texto.strip():
        return False
    t = re.sub(r"\s+", " ", _sem_acento(texto)).strip().lower()
    if t.startswith("obtenha informacoes atualizadas em"):
        return True
    if t.startswith("get up-to-date information at"):
        return True
    sem = re.sub(r"https?://\S+", " ", t)
    sem = re.sub(r"\s+", " ", sem).strip(" .:-")
    if re.fullmatch(r"organizad[oa] por [^.]{1,180}", sem):
        return True
    if re.fullmatch(r"organized by [^.]{1,180}", sem):
        return True
    return False


def erros_resumo_e_descricao(evento: dict, onde: str) -> list[str]:
    """Aceita resumo e descricao_completa. Recusa o texto genérico da Luma."""
    errs: list[str] = []
    desc = evento.get("description") or {}
    if desc and not isinstance(desc, dict):
        errs.append(f"{onde}: «description» precisa ser um objeto")
    elif isinstance(desc, dict):
        for texto in desc.values():
            if isinstance(texto, str) and descricao_luma_generica(texto):
                errs.append(f"{onde}: descrição é o texto genérico da Luma")
                break
        pt = desc.get("pt") or ""
        if isinstance(pt, str) and len(pt) > 280:
            errs.append(f"{onde}: descrição com mais de 280 caracteres; resuma com suas palavras")
    if "resumo" in evento:
        resumo = evento.get("resumo")
        if not isinstance(resumo, dict):
            errs.append(f"{onde}: «resumo» precisa ser um objeto com pt, en e es")
        else:
            if set(resumo) - set(RESUMO_IDIOMAS):
                errs.append(f"{onde}: «resumo» só pode ter pt, en e es")
            for lingua in RESUMO_IDIOMAS:
                texto = resumo.get(lingua)
                if not isinstance(texto, str) or not texto.strip():
                    errs.append(f"{onde}: «resumo.{lingua}» precisa ser um texto")
                    continue
                if len(texto) > RESUMO_MAX:
                    errs.append(f"{onde}: «resumo.{lingua}» passa de {RESUMO_MAX} caracteres")
                if descricao_luma_generica(texto):
                    errs.append(f"{onde}: «resumo.{lingua}» é o texto genérico da Luma")
    if "descricao_completa" in evento:
        completa = evento.get("descricao_completa")
        if not isinstance(completa, str) or not completa.strip():
            errs.append(f"{onde}: «descricao_completa» precisa ser texto")
        elif descricao_luma_generica(completa):
            errs.append(f"{onde}: «descricao_completa» é o texto genérico da Luma")
    return errs


def check(data: dict, vocab: set[str], descartadas: set[str] | None = None) -> list[str]:
    errs: list[str] = []
    if descartadas is None:
        descartadas = chaves_descartadas()
    if not isinstance(data.get("events"), list):
        return ["o arquivo precisa de uma lista «events»"]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(data.get("updated", ""))):
        errs.append("«updated» precisa ser AAAA-MM-DD")
    ids, urls = set(), set()
    for i, e in enumerate(data["events"]):
        where = f"evento {i + 1} ({e.get('id') or e.get('title') or '?'})"
        for k in REQUIRED:
            if e.get(k) in (None, "", []):
                errs.append(f"{where}: falta «{k}»")
        if e.get("id") in ids:
            errs.append(f"{where}: id repetido")
        ids.add(e.get("id"))
        chave = url_chave(e.get("url") or "")
        if chave and chave in urls:
            errs.append(f"{where}: url repetida")
        if chave:
            urls.add(chave)
        if chave and chave in descartadas:
            errs.append(f"{where}: url também está em data/descartados.json")
        if e.get("url") and not str(e["url"]).startswith("https://"):
            errs.append(f"{where}: a url precisa começar com https://")
        for k in ("start", "end"):
            v = e.get(k)
            if v is None:
                continue
            try:
                if len(v) == 10:
                    dt.date.fromisoformat(v)
                else:
                    d = dt.datetime.fromisoformat(v)
                    if d.tzinfo is None:
                        errs.append(f"{where}: «{k}» sem fuso (use -03:00)")
            except (TypeError, ValueError):
                errs.append(f"{where}: «{k}» não é uma data ISO válida ({v})")
        if e.get("start") and e.get("end") and e["end"][:10] < e["start"][:10]:
            errs.append(f"{where}: termina antes de começar")
        if e.get("format") not in FORMATS:
            errs.append(f"{where}: format deve ser um de {sorted(FORMATS)}")
        if (e.get("cost") or {}).get("type") not in COSTS:
            errs.append(f"{where}: cost.type deve ser um de {sorted(COSTS)}")
        if e.get("registration") not in REGS:
            errs.append(f"{where}: registration deve ser um de {sorted(REGS)}")
        if e.get("status", "confirmado") not in STATUS:
            errs.append(f"{where}: status deve ser um de {sorted(STATUS)}")
        bad = [t for t in e.get("tags", []) if t not in vocab]
        if bad:
            errs.append(f"{where}: tags fora do vocabulário {bad} (veja data/tags.json)")
        if len(e.get("tags", [])) > 6:
            errs.append(f"{where}: no máximo 6 tags")
        errs.extend(erros_resumo_e_descricao(e, where))
        errs.extend(erros_origem(e, where))
    return errs


def instante(valor: str, fim_do_dia: bool = False, fuso: ZoneInfo | None = None) -> dt.datetime | None:
    """Data ISO. Dia sem hora vale o começo do dia, ou o fim se for o término."""
    tz = fuso or RIO
    if len(valor) == 10:
        hora = "23:59:59" if fim_do_dia else "00:00:00"
        return dt.datetime.fromisoformat(f"{valor}T{hora}").replace(tzinfo=tz)
    try:
        quando = dt.datetime.fromisoformat(valor)
    except ValueError:
        return None
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=tz)
    return quando


def termina_antes(evento: dict, fuso: ZoneInfo | None = None) -> bool:
    """True se o fim é anterior ou igual ao início.

    Um fim na madrugada do dia seguinte (cruza a meia-noite) não conta:
    o instante do fim ainda é depois do começo.
    """
    inicio, fim = evento.get("start"), evento.get("end")
    if not isinstance(inicio, str) or not isinstance(fim, str):
        return False
    a, b = instante(inicio, False, fuso), instante(fim, True, fuso)
    if a is None or b is None:
        return False
    return b <= a


def erro_rrule(rrule: str) -> str | None:
    """Aceita só FREQ=WEEKLY ou MONTHLY, com BYDAY. INTERVAL é opcional."""
    if not isinstance(rrule, str) or not rrule.strip():
        return "falta «rrule»"
    partes: dict[str, str] = {}
    for pedaco in rrule.split(";"):
        if "=" not in pedaco:
            return "rrule inválida"
        chave, valor = pedaco.split("=", 1)
        if chave in partes:
            return f"rrule com «{chave}» repetido"
        partes[chave] = valor
    sobra = set(partes) - {"FREQ", "BYDAY", "INTERVAL"}
    if sobra:
        return "rrule só pode ter FREQ, BYDAY e INTERVAL"
    if partes.get("FREQ") not in {"WEEKLY", "MONTHLY"}:
        return "FREQ precisa ser WEEKLY ou MONTHLY"
    if "BYDAY" not in partes or not partes["BYDAY"]:
        return "falta BYDAY"
    if "INTERVAL" in partes and not re.fullmatch(r"[1-9][0-9]*", partes["INTERVAL"]):
        return "INTERVAL inválido"
    for token in partes["BYDAY"].split(","):
        if partes["FREQ"] == "WEEKLY":
            if token not in DIAS_RRULE:
                return f"BYDAY inválido ({token})"
        elif not re.fullmatch(r"([+-]?[1-5])?(MO|TU|WE|TH|FR|SA|SU)", token):
            return f"BYDAY inválido ({token})"
    return None


def _vocab_tags_arquivo(caminho: Path) -> tuple[set[str], set[str]]:
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    tags = set(dados.get("tags") or {})
    categorias = {c.get("id") for c in dados.get("categories") or [] if isinstance(c, dict)}
    return tags, categorias


def _vocab_roles(root: Path | None = None) -> tuple[set[str], set[str]]:
    caminho = (root / "data" / "tags_roles.json") if root else TAGS_ROLES
    return _vocab_tags_arquivo(caminho)


def _vocab_blocos(root: Path | None = None) -> tuple[set[str], set[str]]:
    caminho = (root / "data" / "tags_blocos.json") if root else TAGS_BLOCOS
    if not caminho.exists():
        return set(), set()
    return _vocab_tags_arquivo(caminho)


def erros_extras_roles(eventos: list, categorias: set[str], fuso: ZoneInfo | None = None) -> list[str]:
    """Campos opcionais da Rolês e fim que cruza a meia-noite."""
    errs: list[str] = []
    for i, evento in enumerate(eventos):
        if not isinstance(evento, dict):
            continue
        onde = f"evento {i + 1} ({evento.get('id') or evento.get('title') or '?'})"
        if termina_antes(evento, fuso):
            errs.append(f"{onde}: termina antes de começar")
        categoria = evento.get("categoria")
        if categoria is not None and categoria not in categorias:
            errs.append(f"{onde}: categoria fora da lista ({categoria})")
        idioma = evento.get("idioma")
        if idioma is not None and idioma not in IDIOMAS:
            errs.append(f"{onde}: idioma deve ser um de {sorted(IDIOMAS)}")
        idade = evento.get("idade_minima")
        if idade is not None and (not isinstance(idade, int) or isinstance(idade, bool) or idade < 0):
            errs.append(f"{onde}: idade_minima precisa ser um número")
        bairro = evento.get("bairro")
        if bairro is not None and not str(bairro).strip():
            errs.append(f"{onde}: bairro vazio")
        urls = evento.get("urls")
        if urls is not None:
            if not isinstance(urls, list):
                errs.append(f"{onde}: urls precisa ser uma lista")
            else:
                for url in urls:
                    if not str(url).startswith("https://"):
                        errs.append(f"{onde}: url extra precisa começar com https://")
    return errs


def erros_fixos(dados: dict, vocab: set[str], categorias: set[str]) -> list[str]:
    errs: list[str] = []
    if not isinstance(dados, dict):
        return ["data/roles_fixos.json precisa ser um objeto"]
    if not isinstance(dados.get("events"), list):
        return ["data/roles_fixos.json precisa de uma lista «events»"]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(dados.get("updated", ""))):
        errs.append("data/roles_fixos.json: «updated» precisa ser AAAA-MM-DD")
    ids: set[str] = set()
    for i, evento in enumerate(dados["events"]):
        onde = f"fixo {i + 1} ({evento.get('id') or evento.get('title') or '?'})"
        if not isinstance(evento, dict):
            errs.append(f"{onde}: precisa ser um objeto")
            continue
        for campo in ("id", "title", "rrule", "time", "format", "cost", "registration", "url", "fonte", "verificado_em", "tags"):
            if evento.get(campo) in (None, "", []):
                errs.append(f"{onde}: falta «{campo}»")
        if evento.get("id") in ids:
            errs.append(f"{onde}: id repetido")
        if evento.get("id"):
            ids.add(evento["id"])
        problema = erro_rrule(str(evento.get("rrule") or ""))
        if problema and evento.get("rrule"):
            errs.append(f"{onde}: {problema}")
        elif not evento.get("rrule"):
            pass
        if not re.fullmatch(r"\d{2}:\d{2}", str(evento.get("time") or "")):
            if evento.get("time"):
                errs.append(f"{onde}: «time» precisa ser HH:MM")
        fim = evento.get("end_time")
        if fim is not None and not re.fullmatch(r"\d{2}:\d{2}", str(fim)):
            errs.append(f"{onde}: «end_time» precisa ser HH:MM")
        if not str(evento.get("fonte") or "").startswith("https://"):
            if evento.get("fonte"):
                errs.append(f"{onde}: «fonte» precisa ser uma URL https://")
        if not str(evento.get("url") or "").startswith("https://"):
            if evento.get("url"):
                errs.append(f"{onde}: a url precisa começar com https://")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(evento.get("verificado_em") or "")):
            if evento.get("verificado_em"):
                errs.append(f"{onde}: «verificado_em» precisa ser AAAA-MM-DD")
        if evento.get("format") not in FORMATS:
            errs.append(f"{onde}: format deve ser um de {sorted(FORMATS)}")
        if (evento.get("cost") or {}).get("type") not in COSTS:
            errs.append(f"{onde}: cost.type deve ser um de {sorted(COSTS)}")
        if evento.get("registration") not in REGS:
            errs.append(f"{onde}: registration deve ser um de {sorted(REGS)}")
        ruins = [t for t in evento.get("tags", []) if t not in vocab]
        if ruins:
            errs.append(f"{onde}: tags fora do vocabulário {ruins}")
        categoria = evento.get("categoria")
        if categoria not in categorias:
            errs.append(f"{onde}: categoria fora da lista ({categoria})")
        # end_time anterior ao time é a madrugada seguinte, não um erro.
        if fim and evento.get("time") and str(fim) <= str(evento.get("time")):
            pass
    return errs


def check_issue_form(doc: object, nome: str) -> list[str]:
    """Plantilha de issue: name, description e body; cada campo com id único."""
    errs: list[str] = []
    if not isinstance(doc, dict):
        return [f"{nome}: a plantilha precisa ser um mapa YAML"]
    if not isinstance(doc.get("name"), str) or not str(doc.get("name")).strip():
        errs.append(f"{nome}: falta «name»")
    desc = doc.get("description")
    if not isinstance(desc, str) or not desc.strip():
        errs.append(f"{nome}: «description» precisa ser texto (use aspas se tiver «: »)")
    body = doc.get("body")
    if not isinstance(body, list) or not body:
        errs.append(f"{nome}: falta «body»")
        return errs
    ids: list[str] = []
    for i, campo in enumerate(body, 1):
        if not isinstance(campo, dict):
            errs.append(f"{nome}: campo {i} inválido")
            continue
        if campo.get("type") == "markdown":
            continue
        fid = campo.get("id")
        if not isinstance(fid, str) or not fid.strip():
            errs.append(f"{nome}: campo {i} ({campo.get('type') or '?'}) sem id")
        elif fid in ids:
            errs.append(f"{nome}: id repetido «{fid}»")
        else:
            ids.append(fid)
    return errs


class YamlError(Exception):
    """YAML fora do subconjunto aceito, ou sintaxe inválida."""

    def __init__(self, message: str, line: int | None = None):
        self.line = line
        if line:
            super().__init__(f"linha {line}: {message}")
        else:
            super().__init__(message)


_BOOL_TRUE = {"true", "True", "TRUE", "yes", "Yes", "YES", "on", "On", "ON"}
_BOOL_FALSE = {"false", "False", "FALSE", "no", "No", "NO", "off", "Off", "OFF"}
_NULL = {"null", "Null", "NULL", "~"}


def _coerce_scalar(text: str):
    """Escalares simples no mesmo sentido do YAML 1.1 que o PyYAML lia."""
    if text in _BOOL_TRUE:
        return True
    if text in _BOOL_FALSE:
        return False
    if text in _NULL:
        return None
    if re.fullmatch(r"-?(0|[1-9][0-9]*)", text):
        return int(text)
    if re.fullmatch(r"-?(0|[1-9][0-9]*)\.[0-9]+", text):
        return float(text)
    return text


def _strip_plain_comment(text: str) -> str:
    for i, ch in enumerate(text):
        if ch == "#" and (i == 0 or text[i - 1].isspace()):
            return text[:i]
    return text


class _YamlParser:
    """Lê o subconjunto de YAML usado nos workflows e nas plantilhas.

    Mapas e listas em bloco, sequências e mapas flow, escalares entre aspas,
    blocos `|` e `>`, âncoras (`&`/`*`) e merge (`<<`). O que ficar de fora
    é erro: a checagem não segue em silêncio.
    """

    def __init__(self, text: str):
        self.lines = text.splitlines()
        self.n = len(self.lines)
        self.i = 0
        self.anchors: dict[str, object] = {}
        self.ended = False

    def parse(self):
        self._skip_blanks(allow_doc_start=True)
        if self.i >= self.n or self.ended:
            return None
        node = self._parse_block_node(self._indent_of(self.i))
        self._skip_blanks(allow_doc_start=False)
        if self.i < self.n and not self.ended:
            raise self._err("conteúdo extra depois do documento")
        return node

    def _err(self, message: str) -> YamlError:
        line = self.i + 1 if self.i < self.n else self.n
        return YamlError(message, line)

    def _indent_of(self, idx: int) -> int:
        line = self.lines[idx]
        n = 0
        for ch in line:
            if ch == " ":
                n += 1
            elif ch == "\t":
                raise YamlError("tabulação na indentação", idx + 1)
            else:
                break
        return n

    def _skip_blanks(self, allow_doc_start: bool) -> None:
        while self.i < self.n:
            stripped = self.lines[self.i].strip()
            if stripped == "" or stripped.startswith("#"):
                self.i += 1
                continue
            if stripped == "---":
                if not allow_doc_start:
                    raise self._err("documento YAML extra")
                self.i += 1
                allow_doc_start = False
                continue
            if stripped == "...":
                self.i += 1
                self.ended = True
                return
            if stripped.startswith("%"):
                raise self._err("diretiva YAML não é aceita")
            return

    def _parse_block_node(self, indent: int):
        if self.i >= self.n:
            raise self._err("valor ausente")
        ind = self._indent_of(self.i)
        if ind < indent:
            raise self._err("indentação menor que o esperado")
        content = self.lines[self.i][ind:]
        if content.startswith("- ") or content == "-":
            return self._parse_sequence(ind)
        if content.startswith("!"):
            raise self._err("tags YAML não são aceitas")
        if content.startswith("*"):
            if not self._is_alias(content):
                raise self._err("alias inválido")
            node = self._resolve_alias(content)
            self.i += 1
            return node
        if self._is_key_line(content):
            return self._parse_mapping(ind)
        if content.startswith('"') or content.startswith("'"):
            node, end = self._parse_quoted(content, 0)
            if _strip_plain_comment(content[end:]).strip():
                raise self._err("sobra depois do escalar")
            self.i += 1
            return node
        if content.startswith("[") or content.startswith("{"):
            return self._parse_flow_value(content)
        node = self._parse_plain(content)
        self.i += 1
        return node

    def _parse_mapping(self, indent: int, first: str | None = None) -> dict:
        result: dict = {}
        merges: list = []
        pending = first
        while True:
            if pending is None:
                self._skip_blanks(allow_doc_start=False)
                if self.i >= self.n or self.ended:
                    break
                ind = self._indent_of(self.i)
                if ind < indent:
                    break
                if ind > indent:
                    raise self._err("indentação inesperada num mapa")
                content = self.lines[self.i][ind:]
                if content.startswith("- ") or content == "-":
                    if first is not None:
                        break
                    raise self._err("lista no meio de um mapa")
                pending = content
            key, rest = self._split_key(pending)
            pending = None
            value = self._parse_value_after_key(rest, indent)
            if key == "<<":
                merges.append(value)
            else:
                result[key] = value
        if merges:
            return self._apply_merge(merges, result)
        return result

    def _parse_sequence(self, indent: int) -> list:
        items: list = []
        while self.i < self.n and not self.ended:
            self._skip_blanks(allow_doc_start=False)
            if self.i >= self.n or self.ended:
                break
            ind = self._indent_of(self.i)
            if ind < indent:
                break
            if ind > indent:
                raise self._err("indentação inesperada numa lista")
            content = self.lines[self.i][ind:]
            if content == "-":
                rest = ""
            elif content.startswith("- "):
                rest = content[2:]
            else:
                break
            items.append(self._parse_seq_item(rest, indent))
        return items

    def _parse_seq_item(self, rest: str, dash_indent: int):
        col = dash_indent + 2
        idx = 0
        while idx < len(rest) and rest[idx] == " ":
            idx += 1
            col += 1
        anchor = None
        if idx < len(rest) and rest.startswith("&", idx):
            anchor, after = self._take_anchor(rest[idx:])
            idx = len(rest) - len(after)
            col = dash_indent + 2 + idx
            while idx < len(rest) and rest[idx] == " ":
                idx += 1
                col += 1
        node = self._parse_node_from_text(rest[idx:], col, dash_indent)
        if anchor is not None:
            self.anchors[anchor] = node
        return node

    def _parse_node_from_text(self, s: str, value_col: int, dash_indent: int):
        if s.startswith("*"):
            if not self._is_alias(s):
                raise self._err("alias inválido")
            node = self._resolve_alias(s)
            self.i += 1
            return node
        if s.startswith("!"):
            raise self._err("tags YAML não são aceitas")
        if s == "" or s.startswith("#"):
            self.i += 1
            self._skip_blanks(allow_doc_start=False)
            if not self.ended and self.i < self.n and self._indent_of(self.i) > dash_indent:
                return self._parse_block_node(self._indent_of(self.i))
            return None
        if self._starts_block_header(s):
            return self._parse_block_scalar(s, dash_indent)
        if s.startswith("[") or s.startswith("{"):
            return self._parse_flow_value(s)
        if self._is_key_line(s):
            return self._parse_mapping(value_col, first=s)
        if s.startswith('"') or s.startswith("'"):
            node, end = self._parse_quoted(s, 0)
            if _strip_plain_comment(s[end:]).strip():
                raise self._err("sobra depois do escalar")
            self.i += 1
            return node
        node = self._parse_plain(s)
        self.i += 1
        return node

    def _parse_value_after_key(self, rest: str, parent_indent: int):
        s = rest.lstrip(" ")
        anchor = None
        if s.startswith("&"):
            anchor, after = self._take_anchor(s)
            s = after.lstrip(" ")
        if s.startswith("!"):
            raise self._err("tags YAML não são aceitas")
        if s.startswith("*"):
            if not self._is_alias(s):
                raise self._err("alias inválido")
            node = self._resolve_alias(s)
            self.i += 1
        elif self._starts_block_header(s):
            node = self._parse_block_scalar(s, parent_indent)
        elif s.startswith("[") or s.startswith("{"):
            node = self._parse_flow_value(s)
        elif s.startswith('"') or s.startswith("'"):
            node, end = self._parse_quoted(s, 0)
            if _strip_plain_comment(s[end:]).strip():
                raise self._err("sobra depois do escalar")
            self.i += 1
        elif s == "" or s.startswith("#"):
            self.i += 1
            self._skip_blanks(allow_doc_start=False)
            if not self.ended and self.i < self.n and self._indent_of(self.i) > parent_indent:
                node = self._parse_block_node(self._indent_of(self.i))
            else:
                node = None
        else:
            node = self._parse_plain(s)
            self.i += 1
        if anchor is not None:
            self.anchors[anchor] = node
        return node

    def _parse_block_scalar(self, header: str, parent_indent: int) -> str:
        hdr = _strip_plain_comment(header).strip()
        m = re.fullmatch(r"([|>])([-+]?)([1-9])?", hdr)
        if not m:
            raise self._err(f"cabeçalho de bloco inválido: {header!r}")
        style, chomp, explicit = m.group(1), m.group(2) or "", m.group(3)
        self.i += 1
        lines: list[str] = []
        content_indent = parent_indent + int(explicit) if explicit else None
        while self.i < self.n:
            line = self.lines[self.i]
            if line.strip() == "":
                lines.append("")
                self.i += 1
                continue
            ind = self._indent_of(self.i)
            if ind <= parent_indent:
                break
            if content_indent is None:
                content_indent = ind
            if ind < content_indent:
                raise self._err("linha do bloco menos indentada que o conteúdo")
            lines.append(line[content_indent:])
            self.i += 1
        if content_indent is None:
            return ""
        if style == "|":
            text = "\n".join(lines) + "\n"
        else:
            text = self._fold(lines)
        if chomp == "-":
            return text.rstrip("\n")
        if chomp == "+":
            return text if text.endswith("\n") or text == "" else text + "\n"
        return text.rstrip("\n") + "\n"

    def _fold(self, lines: list[str]) -> str:
        """Dobra quebras simples em espaço; linha em branco vira quebra de parágrafo."""
        pieces: list[str] = []
        buf: list[str] = []
        blanks = 0
        prev_literal = False

        def emit(chunk: str, literal: bool) -> None:
            nonlocal blanks, prev_literal
            if pieces:
                if prev_literal:
                    n = blanks
                else:
                    n = blanks if blanks else 1
                if n:
                    pieces.append("\n" * n)
            elif blanks:
                pieces.append("\n" * blanks)
            blanks = 0
            pieces.append(chunk)
            if literal:
                pieces.append("\n")
            prev_literal = literal

        def flush_folded() -> None:
            if buf:
                emit(" ".join(buf), False)
                buf.clear()

        for line in lines:
            if line == "":
                flush_folded()
                blanks += 1
            elif line[0].isspace():
                flush_folded()
                emit(line, True)
            else:
                if blanks and buf:
                    flush_folded()
                buf.append(line)
        flush_folded()
        if blanks:
            pieces.append("\n" * blanks)
        text = "".join(pieces)
        if text and not text.endswith("\n"):
            text += "\n"
        return text

    def _parse_flow_value(self, first: str):
        text = first
        while not self._flow_balanced(text):
            self.i += 1
            if self.i >= self.n:
                raise self._err("coleção não fechada")
            text += "\n" + self.lines[self.i]
        node, end = self._parse_flow_at(text, 0)
        if _strip_plain_comment(text[end:]).strip():
            raise self._err("sobra depois da coleção")
        self.i += 1
        return node

    def _flow_balanced(self, text: str) -> bool:
        depth_sq = depth_cu = 0
        in_s = in_d = False
        i = 0
        while i < len(text):
            ch = text[i]
            if in_d:
                if ch == "\\":
                    i += 2
                    continue
                if ch == '"':
                    in_d = False
                i += 1
                continue
            if in_s:
                if ch == "'":
                    if i + 1 < len(text) and text[i + 1] == "'":
                        i += 2
                        continue
                    in_s = False
                i += 1
                continue
            if ch == '"':
                in_d = True
            elif ch == "'":
                in_s = True
            elif ch == "#":
                nl = text.find("\n", i)
                if nl == -1:
                    break
                i = nl
                continue
            elif ch == "[":
                depth_sq += 1
            elif ch == "]":
                depth_sq -= 1
                if depth_sq < 0:
                    raise self._err("] sem [")
            elif ch == "{":
                depth_cu += 1
            elif ch == "}":
                depth_cu -= 1
                if depth_cu < 0:
                    raise self._err("} sem {")
            i += 1
        return depth_sq == 0 and depth_cu == 0 and not in_s and not in_d

    def _parse_flow_at(self, text: str, i: int):
        i = self._skip_flow_ws(text, i)
        if i >= len(text):
            raise self._err("coleção flow incompleta")
        ch = text[i]
        if ch == "[":
            return self._parse_flow_seq(text, i)
        if ch == "{":
            return self._parse_flow_map(text, i)
        if ch in "\"'":
            return self._parse_quoted(text, i)
        if ch == "*":
            m = re.match(r"\*([A-Za-z0-9_]+)", text[i:])
            if not m or m.group(1) not in self.anchors:
                raise self._err("âncora indefinida" if m else "alias inválido")
            return copy.deepcopy(self.anchors[m.group(1)]), i + m.end()
        if ch in "!&":
            raise self._err("tag ou âncora flow não aceita nesse ponto")
        return self._parse_flow_plain(text, i)

    def _parse_flow_seq(self, text: str, i: int):
        i += 1
        items: list = []
        while True:
            i = self._skip_flow_ws(text, i)
            if i < len(text) and text[i] == "]":
                return items, i + 1
            if i >= len(text):
                raise self._err("lista flow não fechada")
            node, i = self._parse_flow_at(text, i)
            items.append(node)
            i = self._skip_flow_ws(text, i)
            if i < len(text) and text[i] == ",":
                i += 1
                continue
            if i < len(text) and text[i] == "]":
                return items, i + 1
            raise self._err("faltou vírgula ou ] na lista")

    def _parse_flow_map(self, text: str, i: int):
        i += 1
        result: dict = {}
        while True:
            i = self._skip_flow_ws(text, i)
            if i < len(text) and text[i] == "}":
                return result, i + 1
            if i >= len(text):
                raise self._err("mapa flow não fechado")
            if text[i] in "\"'":
                key, i = self._parse_quoted(text, i)
            else:
                key, i = self._parse_flow_plain(text, i)
            i = self._skip_flow_ws(text, i)
            if i >= len(text) or text[i] != ":":
                raise self._err("faltou : no mapa flow")
            i += 1
            val, i = self._parse_flow_at(text, i)
            result[key] = val
            i = self._skip_flow_ws(text, i)
            if i < len(text) and text[i] == ",":
                i += 1
                continue
            if i < len(text) and text[i] == "}":
                return result, i + 1
            raise self._err("faltou vírgula ou } no mapa")

    def _parse_flow_plain(self, text: str, i: int):
        start = i
        while i < len(text):
            ch = text[i]
            if ch in ",[]{}":
                break
            if ch == "#" and (i == start or text[i - 1].isspace()):
                break
            if ch == ":" and i + 1 < len(text) and text[i + 1].isspace():
                break
            i += 1
        raw = text[start:i].strip()
        if raw == "":
            raise self._err("escalar vazio")
        return _coerce_scalar(raw), i

    def _skip_flow_ws(self, text: str, i: int) -> int:
        while i < len(text):
            if text[i] in " \t\n\r":
                i += 1
                continue
            if text[i] == "#":
                while i < len(text) and text[i] != "\n":
                    i += 1
                continue
            break
        return i

    def _parse_quoted(self, text: str, i: int) -> tuple[str, int]:
        quote = text[i]
        i += 1
        out: list[str] = []
        if quote == '"':
            while i < len(text):
                ch = text[i]
                if ch == "\\":
                    if i + 1 >= len(text):
                        raise self._err("escape incompleto")
                    nxt = text[i + 1]
                    mapping = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "/": "/"}
                    if nxt not in mapping:
                        raise self._err(f"escape desconhecido: \\{nxt}")
                    out.append(mapping[nxt])
                    i += 2
                    continue
                if ch == '"':
                    return "".join(out), i + 1
                out.append(ch)
                i += 1
            raise self._err("aspas duplas não fechadas")
        while i < len(text):
            ch = text[i]
            if ch == "'":
                if i + 1 < len(text) and text[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                return "".join(out), i + 1
            out.append(ch)
            i += 1
        raise self._err("aspas simples não fechadas")

    def _parse_plain(self, text: str):
        raw = _strip_plain_comment(text).strip()
        if raw == "":
            return None
        if re.search(r":[ \t]", raw):
            raise self._err("escalar sem aspas não pode conter «: »")
        if "\t" in raw:
            raise self._err("tabulação em escalar sem aspas")
        if raw.startswith(("!", "&", "*")):
            raise self._err("indicador YAML no escalar")
        return _coerce_scalar(raw)

    def _is_alias(self, text: str) -> bool:
        return re.fullmatch(r"\*[A-Za-z0-9_]+", _strip_plain_comment(text).strip()) is not None

    def _resolve_alias(self, text: str):
        name = _strip_plain_comment(text).strip()[1:]
        if name not in self.anchors:
            raise self._err(f"âncora indefinida «{name}»")
        return copy.deepcopy(self.anchors[name])

    def _take_anchor(self, text: str) -> tuple[str, str]:
        m = re.match(r"&([A-Za-z0-9_]+)(\s.*)?$", text)
        if not m:
            raise self._err(f"âncora inválida: {text!r}")
        return m.group(1), m.group(2) or ""

    def _starts_block_header(self, s: str) -> bool:
        hdr = _strip_plain_comment(s).strip()
        return re.fullmatch(r"[|>][-+]?[1-9]?", hdr) is not None

    def _is_key_line(self, content: str) -> bool:
        s = content.lstrip()
        if not s or s[0] in "[{|>*!%#&":
            return False
        if s[0] in "\"'":
            try:
                _, end = self._parse_quoted(s, 0)
            except YamlError:
                return False
            rest = s[end:]
            return rest.startswith(":") and (len(rest) == 1 or rest[1].isspace())
        for i, ch in enumerate(s):
            if ch == ":" and (i + 1 == len(s) or s[i + 1].isspace()):
                return i > 0
        return False

    def _split_key(self, content: str):
        if content.startswith(("\"", "'")):
            key, end = self._parse_quoted(content, 0)
            if end >= len(content) or content[end] != ":":
                raise self._err("falta ':' depois da chave")
            nxt = content[end + 1:end + 2]
            if nxt not in ("", " ", "\t"):
                raise self._err("falta espaço depois de ':'")
            return key, content[end + 1:]
        for i, ch in enumerate(content):
            if ch == ":" and (i + 1 == len(content) or content[i + 1].isspace()):
                raw = content[:i].rstrip()
                if not raw:
                    raise self._err("chave vazia")
                return _coerce_scalar(raw), content[i + 1:]
        raise self._err("não é uma entrada de mapa")

    def _apply_merge(self, merges: list, explicit: dict) -> dict:
        merged: dict = {}
        for val in merges:
            dicts = val if isinstance(val, list) else [val]
            for item in dicts:
                if not isinstance(item, dict):
                    raise self._err("«<<» precisa ser um mapa")
                for k, v in item.items():
                    if k not in merged and k not in explicit:
                        merged[k] = copy.deepcopy(v)
        merged.update(explicit)
        return merged


def load_yaml(text: str):
    """Interpreta um documento YAML (subconjunto) e devolve a estrutura Python."""
    return _YamlParser(text).parse()


def check_github_yaml(root: Path | None = None) -> list[str]:
    """Valida os .yml de .github. Sempre roda; não depende de PyYAML."""
    base_root = root or ROOT
    base = base_root / ".github"
    errs: list[str] = []
    arquivos = sorted(base.rglob("*.yml")) + sorted(base.rglob("*.yaml"))
    if not arquivos:
        errs.append(f"{base}: nenhum .yml encontrado")
    for path in arquivos:
        rel = path.relative_to(base_root).as_posix()
        try:
            doc = load_yaml(path.read_text(encoding="utf-8"))
        except YamlError as exc:
            errs.append(f"{rel}: YAML inválido ({exc})")
            continue
        except UnicodeDecodeError as exc:
            errs.append(f"{rel}: YAML inválido ({exc})")
            continue
        if doc is None:
            errs.append(f"{rel}: YAML vazio")
            continue
        if "ISSUE_TEMPLATE" in path.parts and path.name != "config.yml":
            errs.extend(check_issue_form(doc, rel))
    return errs


def validar_cidade(
    cidade: dict,
    vocab: set[str],
    vocab_roles: set[str],
    categorias: set[str],
    root: Path | None = None,
) -> tuple[list[str], dict[str, int]]:
    """Valida todos os arquivos de dados de uma cidade ativa em data/<id>/."""
    cid = cidade["id"]
    fuso = ZoneInfo(str(cidade["timezone"]))
    caminhos = caminhos_cidade(cid, root)
    errs: list[str] = []
    prefixo = f"data/{cid}"
    contagem = {"tech": 0, "roles": 0, "blocos": 0, "fixos": 0}

    bruto_desc = ler_descartados(caminhos["descartados"])
    if isinstance(bruto_desc, str):
        errs.append(f"{prefixo}/descartados.json: {bruto_desc}")
        descartadas: set[str] = set()
    else:
        errs.extend(f"{prefixo}: {e}" for e in erros_descartados(bruto_desc))
        descartadas = chaves_descartadas(caminhos["descartados"])

    if not caminhos["events"].exists():
        errs.append(f"{prefixo}/events.json: arquivo ausente")
    else:
        data = json.loads(caminhos["events"].read_text(encoding="utf-8"))
        contagem["tech"] = len(data.get("events") or []) if isinstance(data, dict) else 0
        errs.extend(f"{prefixo}/events.json: {e}" for e in check(data, vocab, descartadas))

    if caminhos["roles"].exists():
        roles = json.loads(caminhos["roles"].read_text(encoding="utf-8"))
        contagem["roles"] = len(roles.get("events") or []) if isinstance(roles, dict) else 0
        errs.extend(f"{prefixo}/roles.json: {e}" for e in check(roles, vocab_roles, descartadas))
        if isinstance(roles.get("events"), list):
            errs.extend(f"{prefixo}/roles.json: {e}" for e in erros_extras_roles(roles["events"], categorias, fuso))
    elif cid == "rio":
        errs.append(f"{prefixo}/roles.json: arquivo ausente")

    if caminhos["blocos"].exists():
        # caminhos["dir"] = data/<cid> → parents[1] = raiz do repo
        vocab_blocos, cats_blocos = _vocab_blocos(caminhos["dir"].parents[1])
        blocos = json.loads(caminhos["blocos"].read_text(encoding="utf-8"))
        contagem["blocos"] = len(blocos.get("events") or []) if isinstance(blocos, dict) else 0
        errs.extend(f"{prefixo}/blocos.json: {e}" for e in check(blocos, vocab_blocos, descartadas))
        if isinstance(blocos.get("events"), list) and cats_blocos:
            errs.extend(
                f"{prefixo}/blocos.json: {e}"
                for e in erros_extras_roles(blocos["events"], cats_blocos, fuso)
            )

    if caminhos["fixos"].exists():
        fixos = json.loads(caminhos["fixos"].read_text(encoding="utf-8"))
        contagem["fixos"] = len(fixos.get("events") or []) if isinstance(fixos, dict) else 0
        errs.extend(f"{prefixo}/roles_fixos.json: {e}" for e in erros_fixos(fixos, vocab_roles, categorias))
    elif cid == "rio":
        errs.append(f"{prefixo}/roles_fixos.json: arquivo ausente")

    return errs, contagem


def main(root: Path | None = None) -> int:
    base = root or ROOT
    errs: list[str] = []
    config_path = base / "config.json"
    if not config_path.exists():
        print("❌ a agenda tem problemas:\n  - config.json: arquivo ausente")
        return 1
    try:
        config_raw = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"❌ a agenda tem problemas:\n  - config.json não é JSON válido ({exc.msg})")
        return 1
    errs.extend(erros_config(config_raw))
    cidades_todas: list[dict] = []
    ativas: list[dict] = []
    if not errs:
        cidades_todas = carregar_cidades(config_path)
        ativas = [c for c in cidades_todas if c["ativo"]]
    vocab = set(json.loads((base / "data" / "tags.json").read_text(encoding="utf-8"))["tags"])
    vocab_roles, categorias = _vocab_roles(base)
    totais = {"tech": 0, "roles": 0, "blocos": 0, "fixos": 0}
    for cidade in ativas:
        c_errs, c_totais = validar_cidade(cidade, vocab, vocab_roles, categorias, base)
        errs.extend(c_errs)
        for k in totais:
            totais[k] += c_totais.get(k, 0)
    cidades_validas = {c["id"] for c in cidades_todas}
    if cidades_validas:
        errs.extend(erros_arquivo_fontes(base / "fontes.json", cidades_validas))
        errs.extend(erros_arquivo_fontes(base / "fontes_roles.json", cidades_validas))
    errs.extend(check_github_yaml(base))
    if errs:
        print("❌ a agenda tem problemas:")
        print("\n".join(f"  - {e}" for e in errs))
        return 1
    print(
        f"✅ {totais['tech']} eventos de tech, {totais['roles']} rolês, "
        f"{totais['blocos']} blocos e {totais['fixos']} fixos válidos."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
