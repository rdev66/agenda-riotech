"""Programação do Sesc RJ (sescrio.org.br) para a agenda Rolês.

O wp-json responde 403 e o RSS da programação não traz data, unidade nem preço.
A página usa admin-ajax.php (action=filtro_ajax_programacoes). Da ficha do evento
só entram fatos: unidade no município do Rio, data, horário e preço. O texto
do organizador não é copiado.

Unidade fora do município sai com o motivo «fora do município do Rio».
"""
from __future__ import annotations

import datetime as dt
import html
import re
import unicodedata
from zoneinfo import ZoneInfo

MOTIVO_FORA = "fora do município do Rio"
MAX_PAGINAS = 20
MAX_FICHAS = 80

# Conferido no endereço publicado pela unidade. O que não está aqui é fora.
_FORA = (
    "niteroi",
    "sao goncalo",
    "nova iguacu",
    "duque de caxias",
    "sao joao de meriti",
    "nova friburgo",
    "teresopolis",
    "petropolis",
    "quitandinha",
    "barra mansa",
    "grussai",
    "tres rios",
    "santa luzia",
    "rio das ostras",
    "vassouras",
    "miguel pereira",
    "baixada",
    "nogueira",
    "fazendinha",
    "valenca",
    "cabo frio",
    "paraty",
    "mesa brasil",
    "odonto",
    "campos",
    "mage",
)
# (trecho, bairro ou None). O primeiro que casar ganha; «tijuca» vem depois de Barra.
_DENTRO = (
    ("arte sesc", "Flamengo"),
    ("engenho de dentro", None),
    ("barra da tijuca", "Barra da Tijuca"),
    ("barra shopping", "Barra da Tijuca"),
    ("madureira", "Madureira"),
    ("copacabana", "Copacabana"),
    ("cocota", "Ilha do Governador"),
    ("ginastico", "Centro"),
    ("flamengo", "Flamengo"),
    ("botafogo", "Botafogo"),
    ("centro de ciencias", "Centro"),
    ("convento do carmo", "Centro"),
    ("serrador", "Cinelândia"),
    ("central do brasil", "Centro"),
    ("norte shopping", None),
    ("campo grande", "Campo Grande"),
    ("piedade", None),
    ("tijuca", "Tijuca"),
    ("ramos", "Ramos"),
)

_MESES = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6,
    "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
}


def _sem(texto: str | None) -> str:
    base = unicodedata.normalize("NFKD", texto or "")
    sem = "".join(c for c in base if not unicodedata.combining(c))
    return sem.lower()


def _norm(texto: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _sem(texto)).strip()


def _tem(frase: str, texto: str) -> bool:
    return f" {frase} " in f" {texto} "


def _slug(texto: str) -> str:
    cru = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", cru).strip("-")[:48] or "unidade"


def _limpo(fragmento: str) -> str:
    texto = re.sub(r"<br\s*/?>", " ", fragmento or "", flags=re.I)
    texto = re.sub(r"<[^>]+>", " ", texto)
    texto = html.unescape(html.unescape(texto))
    return re.sub(r"\s+", " ", texto).strip()


def classificar_unidade(nome: str | None) -> tuple[bool, str | None, str | None]:
    """(dentro do município, bairro, motivo).

    Motivo é «fora do município do Rio» quando a unidade não fica no município.
    """
    texto = _norm(nome)
    if not texto:
        return False, None, MOTIVO_FORA
    for frase in _FORA:
        if _tem(frase, texto):
            return False, None, MOTIVO_FORA
    for frase, bairro in _DENTRO:
        if _tem(frase, texto):
            return True, bairro, None
    return False, None, MOTIVO_FORA


def alguma_unidade_no_rio(nomes: list[str]) -> bool:
    return any(classificar_unidade(nome)[0] for nome in nomes)


def _tarifa(rotulo: str, texto: str) -> str | None:
    """Primeiro «Inteira – R$ 50,00» (o rótulo vem antes do valor).

    Aceita um trecho curto no meio, como «Credencial Plena e Convênio – R$ 15».
    Ignora «visão parcial», que é outra classe de lugar.
    """
    achou = re.search(
        r"(?<!parcial\s)" + rotulo + r"(?:[^–—:\n]{0,40}?)[–—:-]\s*R\$\s*"
        r"(\d{1,3}(?:\.\d{3})*(?:,\d{2})?)",
        texto,
        re.I,
    )
    return achou.group(1) if achou else None


def _fmt_real(valor: str) -> str:
    cru = valor.strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})*,00", cru):
        cru = cru[:-3]
    return f"R$ {cru}"


def preco_sesc(texto: str | None, selos: list[str] | None = None) -> dict:
    """«R$ X (inteira) · R$ Y (meia)» e, se houver, «· R$ Z (comerciário)».

    Credencial plena é a tarifa do comerciário. Conveniados não entra.
    Sem preço publicado, selo gratuito fica grátis.
    """
    inteira = meia = comerciario = None
    for achou in re.finditer(
        r"R\$\s*(\d{1,3}(?:\.\d{3})*(?:,\d{2})?)\s*\(([^)]*)\)",
        texto or "",
        re.I,
    ):
        rotulo = _norm(achou.group(2))
        valor = achou.group(1)
        if inteira is None and _tem("inteira", rotulo):
            inteira = valor
        elif meia is None and "meia" in rotulo.split():
            meia = valor
        elif comerciario is None and (
            "comerciario" in rotulo.split() or "credencial plena" in rotulo
        ):
            comerciario = valor
    if inteira is None:
        inteira = _tarifa(r"\binteira\b", texto or "")
    if meia is None:
        meia = _tarifa(r"\bmeia(?:-entrada)?\b", texto or "")
    if comerciario is None:
        comerciario = _tarifa(r"\b(?:credencial plena|comerci[aá]rio)\b", texto or "")
    if inteira or meia:
        partes = []
        if inteira:
            partes.append(f"{_fmt_real(inteira)} (inteira)")
        if meia:
            partes.append(f"{_fmt_real(meia)} (meia)")
        if comerciario:
            partes.append(f"{_fmt_real(comerciario)} (comerciário)")
        return {"type": "pago", "text": " · ".join(partes)}
    selos_norm = " ".join(_norm(s) for s in (selos or []))
    blob = _norm(texto)
    if "gratuito" in selos_norm.split() or _tem("gratuito", blob) or _tem("gratis", blob):
        return {"type": "gratis", "text": "Grátis"}
    if "pago" in selos_norm.split():
        return {"type": "pago", "text": None}
    return {"type": "desconhecido", "text": None}


def _infantil(titulo: str, cats: str) -> bool:
    blob = f"{titulo} {cats}"
    return bool(re.search(
        r"\b(infantil|infancias|para criancas|publico infantil|dia das criancas|contacao de historias)\b",
        blob,
    ))


def _curso(titulo: str, cats: str, blob: str) -> bool:
    if re.search(r"\bcursos?\b", titulo) or re.search(r"\bcursos?\b", cats):
        return True
    if re.search(r"\b(cursos oficinas|oficinas)\b", cats):
        return True
    if re.search(r"\boficinas?\b", titulo) and re.search(r"\b(inscri|matricul|turma|vagas|semanal)\w*", blob):
        return True
    return False


def _esporte(titulo: str, cats: str) -> bool:
    blob = f"{titulo} {cats}"
    return bool(re.search(
        r"\b(natacao|hidroginastica|ginastica|musculacao|futsal|modalidade esportiva|formacao esportiva)\b",
        blob,
    ))


def _exposicao(titulo: str, cats: str) -> bool:
    return bool(re.search(r"\b(exposicao|exposicoes|artes visuais)\b", f"{titulo} {cats}"))


def _abertura(titulo: str, blob: str) -> bool:
    return bool(re.search(r"\b(abertura|vernissage|inauguracao)\b", f"{titulo} {blob}"))


def _cinema_grade(titulo: str, cats: str, blob: str) -> bool:
    if not re.search(r"\b(filmes videos|audiovisual|cinema)\b", f"{titulo} {cats}"):
        return False
    return not _cinema_especial(titulo, cats, blob)


def _cinema_especial(titulo: str, cats: str, blob: str) -> bool:
    return bool(re.search(
        r"\b(mostra|cineclube|cineclub|pre estreia|avant premiere|festival|sessao especial|sessao comentada)\b",
        f"{titulo} {cats} {blob}",
    ))


def _tag_cinema(titulo: str, cats: str, blob: str) -> str:
    texto = f"{titulo} {cats} {blob}"
    if re.search(r"\b(cineclube|cineclub)\b", texto):
        return "cineclubes"
    if re.search(r"\b(pre estreia|avant premiere)\b", texto):
        return "pre-estreias"
    if re.search(r"\bfestival\b", texto):
        return "festivais"
    return "mostras"


def classificar_sesc(
    titulo: str,
    categorias: list[str],
    texto: str = "",
    n_dias: int = 1,
) -> tuple[str | None, list[str], str | None, str]:
    """(categoria, tags, motivo, frase). Motivo preenchido fica de fora."""
    titulo_n = _norm(titulo)
    cats = _norm(" ".join(categorias))
    blob = _norm(texto)
    if _infantil(titulo_n, cats):
        return None, [], "atividade infantil", ""
    if _curso(titulo_n, cats, blob):
        return None, [], "curso ou oficina", ""
    if _esporte(titulo_n, cats):
        return None, [], "esporte regular", ""
    if _exposicao(titulo_n, cats):
        if _abertura(titulo_n, blob) or n_dias <= 1:
            frase = "Abertura de exposição" if _abertura(titulo_n, blob) else "Exposição"
            return "cultura", ["exposicoes"], None, frase
        return None, [], "exposição de longa duração", ""
    if _cinema_grade(titulo_n, cats, blob):
        return None, [], "grade de cinema", ""
    if re.search(r"\bstand up\b", titulo_n) or re.search(r"\bcomedia\b", titulo_n):
        return "cultura", ["stand-up"], None, "Stand-up"
    if _tem("danca", cats) or _tem("danca", titulo_n):
        return "cultura", ["arte"], None, "Espetáculo de dança"
    if _tem("musica", cats) or re.search(r"\b(shows?|concerto|ao vivo)\b", titulo_n):
        if _tem("artes cenicas", cats) and not re.search(r"\b(shows?|concerto|ao vivo)\b", titulo_n):
            return "cultura", ["teatro"], None, "Teatro"
        return "shows", ["shows"], None, "Show"
    if _tem("artes cenicas", cats) or re.search(r"\b(teatro|espetaculo|peca)\b", titulo_n):
        return "cultura", ["teatro"], None, "Teatro"
    if _tem("feiras", cats) or _tem("feira", titulo_n):
        return "cultura", ["arte"], None, "Feira"
    if re.search(r"\b(festa|baile|arraia)\b", titulo_n) or _tem("festas", cats) or _tem("arraia", cats):
        return "festas", ["festa-popular"], None, "Festa"
    if _cinema_especial(titulo_n, cats, blob):
        return "cinema", [_tag_cinema(titulo_n, cats, blob)], None, "Sessão especial de cinema"
    return None, [], "fora das categorias", ""


def formato_sesc(texto: str | None) -> str | None:
    """«hibrido», «presencial» ou None quando é só online."""
    low = _norm(texto)
    if re.search(r"\b(hibrido|presencial e online|tambem online|online e presencial)\b", low):
        return "hibrido"
    if re.search(r"\b(somente online|apenas online|evento online)\b", low):
        return None
    return "presencial"


def _hora(token: str | None) -> tuple[int, int] | None:
    if not token:
        return None
    achou = re.fullmatch(r"(\d{1,2})(?::(\d{2})|h(\d{2}))?h?", token.strip(), re.I)
    if not achou:
        return None
    hora = int(achou.group(1))
    minuto = int(achou.group(2) or achou.group(3) or 0)
    if hora > 23 or minuto > 59:
        return None
    return hora, minuto


def _ano(dia: int, mes: int, hoje: dt.date) -> dt.date | None:
    try:
        este = dt.date(hoje.year, mes, dia)
    except ValueError:
        return None
    if este >= hoje - dt.timedelta(days=1):
        return este
    if hoje.month >= 11 and mes <= 2:
        try:
            return dt.date(hoje.year + 1, mes, dia)
        except ValueError:
            return None
    return este


def _sessoes(bloco: str, hoje: dt.date) -> list[tuple[dt.date, tuple[int, int] | None, tuple[int, int] | None]]:
    achadas: list[tuple[dt.date, tuple[int, int] | None, tuple[int, int] | None]] = []
    for item in re.finditer(r'class="events-calendar__item-td([^"]*)"[^>]*>(.*?)</div>', bloco, re.S | re.I):
        if "is-off" in item.group(1):
            continue
        texto = _limpo(item.group(2))
        if _norm(texto).startswith("sem programacao"):
            continue
        achou = re.search(
            r"(\d{1,2})/(\d{1,2})\s*[-–—]\s*"
            r"(\d{1,2}(?::\d{2}|h\d{2})?h?)"
            r"(?:\s*às\s*(\d{1,2}(?::\d{2}|h\d{2})?h?))?",
            texto,
            re.I,
        )
        if not achou:
            continue
        quando = _ano(int(achou.group(1)), int(achou.group(2)), hoje)
        if quando is None:
            continue
        achadas.append((quando, _hora(achou.group(3)), _hora(achou.group(4))))
    return achadas


def _faixa_dias(bloco: str, hoje: dt.date) -> list[dt.date]:
    texto = _sem(_limpo(bloco))
    achou = re.search(
        r"(\d{1,2})(?:\s*[-–—]\s*(\d{1,2}))?\s+(?:de\s+)?([a-z]+)",
        texto,
    )
    if not achou or achou.group(3) not in _MESES:
        return []
    mes = _MESES[achou.group(3)]
    inicio = _ano(int(achou.group(1)), mes, hoje)
    if inicio is None:
        return []
    if not achou.group(2):
        return [inicio]
    fim = _ano(int(achou.group(2)), mes, hoje)
    if fim is None or fim < inicio:
        return [inicio]
    return [inicio, fim]


def _runs(sessoes: list[tuple[dt.date, tuple[int, int] | None, tuple[int, int] | None]], hoje: dt.date):
    por_dia: dict[dt.date, list] = {}
    for dia, ini, fim in sessoes:
        if dia < hoje:
            continue
        por_dia.setdefault(dia, []).append((ini, fim))
    if not por_dia:
        return []
    dias = sorted(por_dia)
    grupos: list[list[dt.date]] = [[dias[0]]]
    for dia in dias[1:]:
        if (dia - grupos[-1][-1]).days > 1:
            grupos.append([dia])
        else:
            grupos[-1].append(dia)
    saida = []
    for grupo in grupos:
        primeiro, ultimo = grupo[0], grupo[-1]
        inicios = [h for h, _f in por_dia[primeiro] if h]
        fins = [h for _i, h in por_dia[ultimo] if h]
        saida.append((primeiro, min(inicios) if inicios else None, ultimo, max(fins) if fins else None))
    return saida


def _iso(dia: dt.date, hora: tuple[int, int] | None, fuso: ZoneInfo) -> str:
    if hora is None:
        return dia.isoformat()
    quando = dt.datetime(dia.year, dia.month, dia.day, hora[0], hora[1], tzinfo=fuso)
    return quando.replace(microsecond=0).isoformat()


def _fuso(cidade: dict | None) -> ZoneInfo:
    nome = "America/Sao_Paulo"
    if isinstance(cidade, dict) and cidade.get("timezone"):
        nome = str(cidade["timezone"])
    return ZoneInfo(nome)


def nonce(pagina: str) -> str:
    achou = re.search(r'name="wpnonce"[^>]*value="([^"]+)"', pagina or "")
    if not achou:
        achou = re.search(r'value="([^"]+)"[^>]*name="wpnonce"', pagina or "")
    return achou.group(1) if achou else ""


def cartoes(html_lista: str) -> list[dict]:
    """Cartões do ajax: url, título e unidades."""
    saida = []
    for link, corpo in re.findall(
        r'<a href="(https://www\.sescrio\.org\.br/programacao/[^"]+)">([\s\S]*?)</a>',
        html_lista or "",
    ):
        titulo = ""
        achou = re.search(r'card-event__title">([\s\S]*?)</h3>', corpo)
        if achou:
            titulo = _limpo(achou.group(1))
        meta = ""
        achou = re.search(r'card-event__meta-info">([\s\S]*?)</span>', corpo)
        if achou:
            meta = _limpo(achou.group(1))
        unidades = [u.strip() for u in re.split(r"\s+\|\s+", meta) if u.strip()] if meta else []
        saida.append({"url": link, "title": titulo, "unidades": unidades})
    return saida


def _categorias(cabeca: str) -> list[str]:
    slugs = re.findall(r"/programacao/([a-z0-9-]+)/", cabeca)
    rotulos = [_limpo(t) for t in re.findall(r'class="card-tag[^"]*"[^>]*>(.*?)</(?:a|span)>', cabeca, re.S)]
    return [s for s in slugs if s not in {"page"}] + [r for r in rotulos if r and r not in {"L", "Livre"}]


def _idade(cabeca: str) -> int | None:
    if re.search(r"\b18\s*\+", _limpo(cabeca)):
        return 18
    return None


def _imagem(pagina: str) -> str | None:
    achou = re.search(
        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
        pagina or "",
        re.I,
    )
    if not achou:
        achou = re.search(
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            pagina or "",
            re.I,
        )
    url = achou.group(1) if achou else ""
    if url.startswith("https://"):
        return html.unescape(url)
    return None


def eventos_da_pagina(
    pagina: str,
    url: str,
    hoje: dt.date,
    cidade: dict | None = None,
) -> tuple[list[dict], list[str]]:
    """Eventos no município e motivos de descarte (unidade ou categoria)."""
    html_pag = pagina or ""
    titulo_m = re.search(r"<h1[^>]*>(.*?)</h1>", html_pag, re.S | re.I)
    titulo = _limpo(titulo_m.group(1)) if titulo_m else ""
    artigo_m = re.search(r"<article[\s\S]*?>([\s\S]*?)</article>", html_pag, re.I)
    artigo = _limpo(artigo_m.group(1)) if artigo_m else ""
    partes = re.split(r'<div class="accordion-item">', html_pag, flags=re.I)
    cabeca = partes[0]
    categorias = _categorias(cabeca)
    idade = _idade(cabeca)
    if not titulo:
        return [], []
    base = url.split("#", 1)[0]
    if not base.endswith("/"):
        base += "/"
    fuso = _fuso(cidade)
    nome_cidade = (cidade or {}).get("nome") or "Rio de Janeiro"
    eventos: list[dict] = []
    motivos: list[str] = []
    if len(partes) == 1:
        return [], []
    for bruto in partes[1:]:
        bloco = re.split(r"<footer|Conheça o projeto", bruto, maxsplit=1, flags=re.I)[0]
        unidade_m = re.search(r'class="accordion-title"[^>]*>(.*?)</span>', bloco, re.S | re.I)
        unidade = _limpo(unidade_m.group(1)) if unidade_m else ""
        dentro, bairro, motivo_unidade = classificar_unidade(unidade)
        if not dentro:
            if unidade:
                motivos.append(f"{unidade}: {motivo_unidade}")
            continue
        miolo = bloco.split("events-calendar", 1)[0]
        selos = [_limpo(s) for s in re.findall(r'class="card-tag[^"]*"[^>]*>(.*?)</span>', miolo, re.S)]
        extras = _limpo(bloco)
        formato = formato_sesc(f"{artigo} {extras}")
        if formato is None:
            motivos.append(f"{unidade}: online")
            continue
        sessoes = _sessoes(bloco, hoje)
        if not sessoes:
            faixa = _faixa_dias(bloco, hoje)
            sessoes = [(dia, None, None) for dia in faixa if dia >= hoje - dt.timedelta(days=1)]
        futuras = [s for s in sessoes if s[0] >= hoje]
        dias = {s[0] for s in futuras}
        _cat, tags, motivo, frase = classificar_sesc(titulo, categorias, extras, n_dias=max(1, len(dias)))
        if motivo:
            motivos.append(f"{titulo}: {motivo}")
            continue
        if not futuras:
            motivos.append(f"{titulo}: sem data futura")
            continue
        if _exposicao( _norm(titulo), _norm(" ".join(categorias))) and _abertura(_norm(titulo), _norm(extras)):
            primeiro = min(dias)
            futuras = [s for s in futuras if s[0] == primeiro]
        custo = preco_sesc(extras, selos)
        inscricao = "ingresso" if custo["type"] == "pago" else "livre"
        if custo["type"] == "desconhecido":
            inscricao = "inscricao"
        for inicio, hora_ini, fim_dia, hora_fim in _runs(futuras, hoje):
            começo = _iso(inicio, hora_ini, fuso)
            fim = None
            if hora_fim and (fim_dia > inicio or (hora_ini and hora_fim > hora_ini)):
                fim = _iso(fim_dia, hora_fim, fuso)
            elif fim_dia > inicio:
                fim = fim_dia.isoformat()
            fragmento = f"show-{_slug(unidade)}-{inicio.isoformat()}"
            evento = {
                "title": titulo,
                "start": começo,
                "end": fim,
                "time_known": bool(hora_ini),
                "venue": unidade,
                "address": None,
                "city": nome_cidade,
                "format": formato,
                "cost": custo,
                "registration": inscricao,
                "url": f"{base}#{fragmento}",
                "image": _imagem(html_pag),
                "organizer": "Sesc RJ",
                "description": {"pt": f"{frase} no {unidade}."},
                "tags": tags,
                "categoria": _cat,
                "status": "confirmado",
            }
            if not evento["end"]:
                evento.pop("end")
            if bairro:
                evento["bairro"] = bairro
            if idade:
                evento["idade_minima"] = idade
            eventos.append(evento)
    return eventos, motivos
