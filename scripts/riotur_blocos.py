"""Parser da programação oficial de blocos de Carnaval de Rua (Riotur).

Fonte prevista: carnavalderua.rio (site/app Blocos do Rio) e, enquanto a
grade não sai em JSON, as listas oficiais publicadas em riotur.rio
(editoriais «SERVIÇO – PROGRAMAÇÃO»). Ensaios técnicos do Sambódromo e
desfiles de escola na Sapucaí/Intendente não são blocos e ficam de fora.

O site 2027 ainda estava «em construção» em dezembro de 2026; o parser
roda contra o formato da edição 2026 (texto/HTML de lista + JSON se a
API pública voltar). Ativar a fonte em fontes_roles.json em janeiro.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import unicodedata
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")
ANO_PADRAO = 2026  # fixture / edição de referência; a fonte ativa usa o ano da URL/texto

_DIA = re.compile(
    r"(?im)^\s*Dia\s+(\d{1,2})\s*/\s*(\d{1,2})(?:\s*/\s*(\d{2,4}))?\s*(?:\([^)]*\))?\s*:?\s*$"
)
_LINHA = re.compile(
    r"(?im)^\s*(.+?)\s+"
    r"((?:Rua|R\.|Av\.|Avenida|Praça|Pr\.|Blvd\.|Boulevard|Estr\.|Estrada|"
    r"Travessa|Calçadão|Largo|Praia|Portão|Portao)[^(\n]+?)"
    r"\(([^)]+)\)\s*"
    r"Hor[aá]rio:\s*(\d{1,2}):(\d{2})"
    r"(?:\s*(?:às|as|ate|até|-|–|—)\s*(\d{1,2}):(\d{2}))?"
    r"(.*)$"
)
_PUBLICO = re.compile(
    r"(?i)p[uú]blico\s+estimado\s*:?\s*([\d\.]+)\s*(mil(?:h[oõ]es?)?)?"
)
_NAO_BLOCO = re.compile(
    r"(?i)\b("
    r"ensaio\s+t[eé]cnico|samb[oó]dromo|marqu[eê]s\s+de\s+sapuca[ií]|"
    r"intendente\s+magalh[aã]es|grupo\s+especial|s[eé]rie\s+ouro|"
    r"escola\s+de\s+samba|desfile\s+oficial"
    r")\b"
)
_MEGA = re.compile(r"(?i)\bmegabloco\b|\bbloc[aã]o\b")
_INFANTIL = re.compile(r"(?i)\binfantil\b|\bbloquinho\b")


def _sem(texto: str | None) -> str:
    base = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in base if not unicodedata.combining(c)).lower()


def _slug(texto: str) -> str:
    limpo = re.sub(r"[^a-z0-9]+", "-", _sem(texto)).strip("-")
    return limpo or "bloco"


def html_para_texto(corpo: str) -> str:
    """Tira tags e recompõe linhas; útil nos editoriais da Riotur."""
    bruto = html.unescape(corpo or "")
    bruto = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", bruto)
    bruto = re.sub(r"(?i)<br\s*/?>", "\n", bruto)
    bruto = re.sub(r"(?i)</p\s*>", "\n", bruto)
    bruto = re.sub(r"(?i)</(div|li|h\d|tr)\s*>", "\n", bruto)
    bruto = re.sub(r"(?s)<[^>]+>", " ", bruto)
    linhas = []
    for linha in bruto.splitlines():
        limpa = re.sub(r"[ \t]+", " ", linha).strip()
        if limpa:
            linhas.append(limpa)
    return "\n".join(linhas)


def e_nao_bloco(titulo: str, endereco: str = "", extra: str = "") -> bool:
    """Ensaios técnicos e Sapucaí/Intendente não entram na agenda de blocos."""
    blob = f"{titulo} {endereco} {extra}"
    return bool(_NAO_BLOCO.search(blob))


def _ano_da_fonte(texto: str, url: str, hoje: dt.date | None) -> int:
    for fonte in (url or "", texto or ""):
        m = re.search(r"(20\d{2})", fonte)
        if m:
            return int(m.group(1))
    if hoje:
        # Jan–abr: carnaval do ano corrente; resto: próximo ano civil.
        return hoje.year if hoje.month <= 4 else hoje.year + 1
    return ANO_PADRAO


def _parse_publico(resto: str) -> int | None:
    m = _PUBLICO.search(resto or "")
    if not m:
        return None
    bruto = m.group(1).replace(".", "").replace(",", "")
    try:
        n = int(bruto)
    except ValueError:
        return None
    unidade = (m.group(2) or "").lower()
    if "milh" in unidade:
        return n * 1_000_000
    if unidade.startswith("mil"):
        return n * 1000
    return n


def _tamanho(tags: list[str], publico: int | None) -> str | None:
    if "megabloco" in tags:
        return "massivo"
    if publico is None:
        return None
    if publico >= 20000:
        return "massivo"
    if publico >= 5000:
        return "grande"
    if publico >= 1000:
        return "medio"
    return "intimo"


def _tags_de(titulo: str, resto: str, publico: int | None) -> list[str]:
    tags = ["bloco", "de-graca"]
    blob = f"{titulo} {resto}"
    if _MEGA.search(blob) or (publico is not None and publico >= 20000):
        tags.append("megabloco")
    if _INFANTIL.search(blob):
        tags.append("infantil")
    tam = _tamanho(tags, publico)
    if tam and tam not in tags:
        tags.append(tam)
    # ordem estável, sem duplicar
    vistos: list[str] = []
    for t in tags:
        if t not in vistos:
            vistos.append(t)
    return vistos


def _categoria(tags: list[str]) -> str:
    if "megabloco" in tags:
        return "megabloco"
    if "infantil" in tags:
        return "infantil"
    return "bloco"


def _evento(
    *,
    titulo: str,
    data: dt.date,
    hora: dt.time,
    fim: dt.time | None,
    endereco: str,
    bairro: str,
    url: str,
    tags: list[str],
    publico: int | None,
    zona: str | None = None,
) -> dict:
    start = dt.datetime.combine(data, hora, tzinfo=FUSO)
    ev: dict = {
        "title": titulo.strip(),
        "start": start.isoformat(timespec="seconds"),
        "time_known": True,
        "venue": endereco.strip(),
        "address": f"{endereco.strip()} - {bairro.strip()}, Rio de Janeiro",
        "bairro": bairro.strip(),
        "city": "Rio de Janeiro",
        "format": "presencial",
        "cost": {"type": "gratis", "text": "Grátis"},
        "registration": "livre",
        "url": url,
        "organizer": "",
        "description": {
            "pt": f"Concentração do bloco {titulo.strip()} em {bairro.strip()}."
        },
        "tags": tags,
        "status": "confirmado",
        "categoria": _categoria(tags),
        "fonte": "riotur:blocos",
        "source": "Riotur · Carnaval de Rua",
        "via": "feed",
    }
    if zona:
        ev["zona"] = zona
    if fim is not None:
        end_dt = dt.datetime.combine(data, fim, tzinfo=FUSO)
        if end_dt <= start:
            end_dt += dt.timedelta(days=1)
        ev["end"] = end_dt.isoformat(timespec="seconds")
    if publico is not None:
        ev["capacidade"] = publico
    # âncora estável por dia + nome; o importador grava id na merge.
    ev["id"] = f"{data.isoformat()}-{_slug(titulo)}"
    return ev


def eventos_do_texto(
    texto: str,
    url: str,
    *,
    hoje: dt.date | None = None,
    ano: int | None = None,
) -> list[dict]:
    """Lê listas no formato dos editoriais Riotur (Dia DD/MM + linha do bloco)."""
    ano_ref = ano or _ano_da_fonte(texto, url, hoje)
    dia_atual: dt.date | None = None
    saida: list[dict] = []
    for linha in (texto or "").splitlines():
        m_dia = _DIA.match(linha)
        if m_dia:
            d, m = int(m_dia.group(1)), int(m_dia.group(2))
            a = m_dia.group(3)
            ano_linha = int(a) if a else ano_ref
            if ano_linha < 100:
                ano_linha += 2000
            try:
                dia_atual = dt.date(ano_linha, m, d)
            except ValueError:
                dia_atual = None
            continue
        if not dia_atual:
            continue
        m = _LINHA.match(linha)
        if not m:
            continue
        titulo, endereco, bairro, hh, mm, hh2, mm2, resto = m.groups()
        if e_nao_bloco(titulo, endereco, resto or ""):
            continue
        hora = dt.time(int(hh), int(mm))
        fim = dt.time(int(hh2), int(mm2)) if hh2 is not None else None
        publico = _parse_publico(resto or "")
        tags = _tags_de(titulo, resto or "", publico)
        ancora = f"{url.rstrip('#')}#{_slug(titulo)}-{dia_atual.isoformat()}"
        saida.append(
            _evento(
                titulo=titulo,
                data=dia_atual,
                hora=hora,
                fim=fim,
                endereco=endereco.strip(" ,"),
                bairro=bairro,
                url=ancora,
                tags=tags,
                publico=publico,
            )
        )
    return saida


def eventos_do_json(dados, url: str, *, hoje: dt.date | None = None) -> list[dict]:
    """Aceita lista ou envelope {events|blocos|data: [...]} da API pública, se existir."""
    if isinstance(dados, str):
        dados = json.loads(dados)
    if isinstance(dados, dict):
        for chave in ("events", "blocos", "data", "items", "programacao"):
            if isinstance(dados.get(chave), list):
                dados = dados[chave]
                break
        else:
            return []
    if not isinstance(dados, list):
        return []

    saida: list[dict] = []
    for item in dados:
        if not isinstance(item, dict):
            continue
        titulo = str(
            item.get("title")
            or item.get("nome")
            or item.get("name")
            or item.get("bloco")
            or ""
        ).strip()
        if not titulo:
            continue
        endereco = str(
            item.get("address")
            or item.get("endereco")
            or item.get("concentration_point")
            or item.get("ponto")
            or item.get("venue")
            or ""
        ).strip()
        bairro = str(
            item.get("bairro")
            or item.get("neighborhood")
            or item.get("district")
            or ""
        ).strip()
        zona = str(item.get("zona") or item.get("zone") or "").strip() or None
        extra = " ".join(
            str(item.get(k) or "")
            for k in ("tipo", "type", "tags", "categoria", "notes", "nota")
        )
        if e_nao_bloco(titulo, endereco, extra):
            continue

        data = _data_json(item, hoje)
        if data is None:
            continue
        hora = _hora_json(item, "start_time", "hora", "horario", "concentration_time") or dt.time(0, 0)
        fim = _hora_json(item, "end_time", "hora_fim", "fim")
        time_known = hora != dt.time(0, 0) or bool(
            item.get("start_time") or item.get("hora") or item.get("horario")
        )
        publico = item.get("capacidade") or item.get("publico") or item.get("estimated_public")
        try:
            publico_i = int(publico) if publico is not None else None
        except (TypeError, ValueError):
            publico_i = _parse_publico(str(publico or ""))
        if item.get("megabloco") or item.get("is_mega") or item.get("mega"):
            extra += " megabloco"
        if item.get("infantil") or item.get("kids"):
            extra += " infantil"
        tags = _tags_de(titulo, extra, publico_i)
        link = str(item.get("url") or item.get("link") or url).strip() or url
        if link == url:
            link = f"{url.rstrip('#')}#{_slug(titulo)}-{data.isoformat()}"
        ev = _evento(
            titulo=titulo,
            data=data,
            hora=hora,
            fim=fim,
            endereco=endereco or bairro or "Rio de Janeiro",
            bairro=bairro or "Centro",
            url=link,
            tags=tags,
            publico=publico_i,
            zona=zona,
        )
        if not time_known:
            ev["time_known"] = False
            ev["start"] = data.isoformat()
            ev.pop("end", None)
        saida.append(ev)
    return saida


def _data_json(item: dict, hoje: dt.date | None) -> dt.date | None:
    for chave in ("date", "data", "start_date", "day", "start"):
        bruto = item.get(chave)
        if not bruto:
            continue
        if isinstance(bruto, (int, float)):
            continue
        texto = str(bruto).strip()
        if "T" in texto:
            texto = texto.split("T", 1)[0]
        try:
            return dt.date.fromisoformat(texto[:10])
        except ValueError:
            m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", texto)
            if m:
                d, mth, a = int(m.group(1)), int(m.group(2)), int(m.group(3))
                if a < 100:
                    a += 2000
                try:
                    return dt.date(a, mth, d)
                except ValueError:
                    return None
    return None


def _hora_json(item: dict, *chaves: str) -> dt.time | None:
    for chave in chaves:
        bruto = item.get(chave)
        if bruto is None or bruto == "":
            continue
        texto = str(bruto).strip()
        m = re.match(r"(\d{1,2}):(\d{2})", texto)
        if m:
            return dt.time(int(m.group(1)), int(m.group(2)))
    return None


def eventos_da_pagina(corpo: str, url: str, *, hoje: dt.date | None = None) -> list[dict]:
    """JSON público, se houver; senão texto/HTML no formato da lista oficial."""
    bruto = (corpo or "").strip()
    if not bruto:
        return []
    if bruto.startswith("{") or bruto.startswith("["):
        try:
            return eventos_do_json(bruto, url, hoje=hoje)
        except json.JSONDecodeError:
            pass
    # Alguns SPA embutem JSON em <script type="application/json">
    for m in re.finditer(
        r'(?is)<script[^>]+type=["\']application/json["\'][^>]*>(.*?)</script>',
        bruto,
    ):
        try:
            achados = eventos_do_json(m.group(1).strip(), url, hoje=hoje)
        except json.JSONDecodeError:
            continue
        if achados:
            return achados
    texto = html_para_texto(bruto) if "<" in bruto else bruto
    return eventos_do_texto(texto, url, hoje=hoje)
