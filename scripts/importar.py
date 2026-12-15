#!/usr/bin/env python3
"""Importa eventos para data/events.json, data/roles.json ou data/blocos.json.

Fontes:
  --agenda tech|roles|blocos  tech → events.json; roles → roles.json; blocos → blocos.json
  --url URL            uma página de evento (Luma, Meetup, Sympla, Even3, Eventbrite…)
  --whatsapp ARQUIVO   exportação do chat do WhatsApp (_chat.txt): só os links de eventos são lidos
  --fontes fontes.json calendários iCal e páginas listadas no repositório

Na agenda Rolês cada fonte precisa passar em robots.txt e, se for página, no ToS.
Entra iCal ou schema.org/Event em JSON-LD. Exceções de HTML, só para fatos:
«artigo_agenda» (turnês internacionais, uma vez por semana, segunda-feira,
«frequencia»: «semanal»), «sesc» (programação do Sesc RJ pelo ajax que o
próprio site usa, todo dia) e «riotur_blocos» (Carnaval de Rua / carnavalderua.rio,
grava em blocos.json). Sem Instagram, Facebook ou WhatsApp de terceiros.

Regras:
  - Nunca sobrescreve um campo já preenchido à mão: só completa campos vazios.
  - Só entra evento presencial ou híbrido. Formato online fica de fora nas duas
    agendas e em todo caminho (--url, --fontes, --whatsapp), inclusive com
    --historico.
  - Eventos passados e de outra cidade ficam de fora, salvo com --historico:
    aí o passado e a outra cidade entram. Online continua de fora.
  - A cidade (nome, variantes e fuso) está só em config.json.
  - URLs em data/descartados.json não entram de novo.
  - URL que só muda o idioma (/en, /pt-br, /es, /pt ou ?lang=) é o mesmo evento.
    No mesmo dia e no mesmo lugar, um título normalizado que contém o outro também junta.
  - Na mesma fonte, com o mesmo título normalizado e o mesmo lugar, dias
    seguidos viram um evento só. O começo é o do primeiro dia e o fim é o
    do último. A URL do primeiro dia fica em «url»; as outras entram em
    «urls». Se essa URL já está em «urls», o evento não é criado de novo.
    Lugar vazio não junta.
  - Fim que não é depois do começo (a Agenda Cultural manda 20:00 num show
    que começa às 20:00 ou mais tarde) não é gravado. O começo fica.
    Um fim já gravado assim também é apagado na próxima importação.
  - Na fonte agendacultural:* o preço sai do texto («Ingressos: A partir de R$ …»,
    «R$ …», «Gratuito», «Entrada franca»). O mesmo dia, o mesmo lugar (ou lugar
    vazio) e 3 palavras significativas no título viram um evento só. Texto com
    exposição, galeria ou museu não fica em cinema por causa de «mostra».
  - Se a URL normalizada já está na outra agenda, o evento não entra.
  - Do WhatsApp só se guardam links: nada de nomes, telefones ou mensagens.
  - O texto genérico do ICS da Luma («Obtenha informações atualizadas em»,
    «Get up-to-date information at», «Organizado por») não é gravado. A página
    do evento entra em descricao_completa, inteira, sem o corte de 220.
    A página só abre para quem já passou nos filtros (futuro, cidade
    configurada, presencial ou híbrido, tema) e cuja URL canônica ainda
    não está na agenda com descrição real. No máximo 25 páginas por
    rodada, com 1 segundo entre cada pedido. O resto fica para a próxima.
    Se a Luma responder 429, a rodada para de baixar. O relatório conta
    quantas páginas foram abertas.

Só usa a biblioteca padrão do Python (3.10+).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

import riotur_blocos
import sesc
import validar

ROOT = Path(__file__).resolve().parents[1]
EVENTS = ROOT / "data" / validar.CIDADE["id"] / "events.json"
TAGS = ROOT / "data" / "tags.json"
RIO = validar.FUSO
NOME_CIDADE = validar.CIDADE["nome"]
UA = "Mozilla/5.0 (compatible; AgendaRioTech/1.0; +https://github.com)"


def _arquivo_agenda(agenda: str, cidade_id: str, root: Path | None = None) -> Path:
    """Caminho do JSON da agenda nesta cidade."""
    pasta = (root or ROOT) / "data" / cidade_id
    if agenda == "roles":
        return pasta / "roles.json"
    if agenda == "blocos":
        return pasta / "blocos.json"
    return pasta / "events.json"


def _outras_listas(pasta: Path, agenda: str) -> list[dict]:
    """Eventos das outras agendas da mesma cidade (dedup cruzado)."""
    nomes = {
        "tech": ("roles.json", "blocos.json"),
        "roles": ("events.json", "blocos.json"),
        "blocos": ("events.json", "roles.json"),
    }
    outra: list[dict] = []
    for nome in nomes.get(agenda, ()):
        caminho = pasta / nome
        if not caminho.exists():
            continue
        bruto = json.loads(caminho.read_text(encoding="utf-8"))
        if isinstance(bruto, dict) and isinstance(bruto.get("events"), list):
            outra.extend(ev for ev in bruto["events"] if isinstance(ev, dict))
    return outra

EVENT_HOSTS = re.compile(
    r"(luma\.com|lu\.ma|meetup\.com|sympla\.com\.br|even3\.com\.br|doity\.com\.br|eventbrite\.[a-z.]+|"
    r"gdg\.community\.dev|usergroups\.databricks\.com)",
    re.I,
)
TRACKING = {"tk", "fbclid", "gclid", "ref", "src"}

# Palavras-chave → tags do vocabulário (data/tags.json)
KEYWORDS = [
    (r"\b(ia|ai|intelig[eê]ncia artificial|llm|gpt|claude|agentes?|machine learning|genai)\b", "ia"),
    (r"\bpython|pyladies|django|fastapi\b", "python"),
    (r"\b(react|javascript|typescript|frontend|front-end|wordpress|web)\b", "web"),
    (r"\b(android|ios|flutter|mobile)\b", "mobile"),
    (r"\b(dados|data|analytics|databricks|sql)\b", "dados"),
    (r"\b(aws|azure|gcp|cloud|kubernetes|docker)\b", "cloud"),
    (r"\b(devops|sre|ci/cd)\b", "devops"),
    (r"\b(seguran[cç]a|security|cyber|ciberseguran[cç]a)\b", "seguranca"),
    (r"\b(web3|blockchain|cripto|crypto|solana|ethereum|defi)\b", "web3"),
    (r"\b(game|games|jogos)\b", "games"),
    (r"\b(design|ux|ui)\b", "design"),
    (r"\b(produto|product)\b", "produto"),
    (r"\bstartups?\b", "startups"),
    (r"\b(investidor(es)?|investimento|venture|vc|anjo|angel)\b", "investimento"),
    (r"\b(founders?|fundador(es|as)?)\b", "founders"),
    (r"\bempreend", "empreendedorismo"),
    (r"\b(inova[cç][aã]o|innovation)\b", "inovacao"),
    (r"\b(networking|happy hour|meet & greet)\b", "networking"),
    (r"\b(confer[eê]ncia|summit|congresso|festival|devfest)\b", "conferencia"),
    (r"\bmeetup\b", "meetup"),
    (r"\b(workshop|oficina|imers[aã]o|bootcamp|hands-on)\b", "workshop"),
    (r"\b(hackathon|hackaton|game jam)\b", "hackathon"),
    (r"\b(palestra|talk|keynote|painel)\b", "palestra"),
    (r"\b(carreira|vagas|career|mentoria)\b", "carreira"),
    (r"\b(comunidade|community)\b", "comunidade"),
    (r"\b(impacto social|favela|periferia)\b", "impacto-social"),
    (r"\b(mulheres|women|diversidade|lgbt|pretos?|negras?)\b", "diversidade"),
    (r"\b(open source|c[oó]digo aberto)\b", "open-source"),
    # Domínios além de software/startups (toda a tecnologia no Rio).
    (r"\b(biotec|biotech|healthtech|sa[uú]de digital|medtech|gen[oô]mica|bioinform)", "saude-biotech"),
    (r"\b(energia|solar|climate ?tech|clima|carbono|sustentabilidade|hidrog[eê]nio|cleantech)\b", "energia-clima"),
    (r"\b(fintech|open finance|pix|banking|pagamentos|insurtech)\b", "fintech"),
    (r"\b(hardware|rob[oó]tica|robotics|iot|arduino|raspberry|drones?|eletr[oô]nica|semicondutor)", "hardware-robotica"),
    (r"\b(maker|fab ?lab|impress[aã]o 3d|3d printing)\b", "maker"),
    (r"\b(espa[cç]o|space|sat[eé]lite|aeroespacial|astronomia)\b", "espaco"),
    # Sem «pesquisa»/«research» soltos (viram data science / UX research).
    # IMPA/CBPF/Fiocruz/laboratório bastam; UFRJ/PUC como venue não marcam sozinhos.
    (r"\b(ci[eê]ncia|science|f[ií]sica|matem[aá]tica|qu[aâ]ntic|astronomia|laborat[oó]rio|"
     r"impa|cbpf|fiocruz)\b", "ciencia"),
    (r"\b(govtech|governo digital|smart city|cidade inteligente|setor p[uú]blico)\b", "govtech"),
    (r"\b(edtech|educa[cç][aã]o\s+(?:digital|tecnol))", "edtech"),
    (r"\b(audiovisual|economia criativa|creative tech|anima[cç][aã]o|realidade virtual|xr)\b", "economia-criativa"),
]

# «clima» e «espaço»/«space» são ambíguos: exigem contexto forte ou caem na exclusão.
TAG_CONTEXT_REQUIRED = {
    "energia-clima": re.compile(
        r"\b(energia|solar|climate ?tech|cleantech|carbono|sustentabilidade|hidrog[eê]nio|clima\s*tech|"
        r"mudan[cç]a\s+clim|crise\s+clim)\b",
        re.I,
    ),
    "espaco": re.compile(
        r"\b(sat[eé]lite|aeroespacial|astronomia|space\s*tech|espa[cç]o\s+(?:sideral|exterior|orbital)|"
        r"orbital|foguete|nasa|inpe)\b",
        re.I,
    ),
}
TAG_EXCLUSIONS = {
    "energia-clima": re.compile(r"\bclima\s+de\b|\bbom\s+clima\b|\bclima\s+organiz", re.I),
    "espaco": re.compile(
        r"\bespa[cç]o\s+(?:colmeia|cowork|cultural|gourmet)|\bcoworking\b|\bspace\s+(?:bar|hotel|lounge)\b",
        re.I,
    ),
    "ciencia": re.compile(
        r"\bci[eê]ncia\s+de\s+dados\b|\bcientista\s+de\s+dados\b|\bdata\s+science\b|\bdata\s+scientist\b|"
        r"\bux\s+research\b|\bpesquisa\s+de\s+usu[aá]rio\b|\buser\s+research\b",
        re.I,
    ),
}

# Palavras (pt/en, sem acento no texto) → tag e categoria de data/tags_roles.json.
# O texto é comparado já sem acento, então o padrão também fica sem acento.
ROLES_KEYWORDS = [
    (r"\bstand[\s-]?up\b|\bcomedia\b|\bhumor\b", "stand-up", "cultura"),
    (r"\broda de samba\b|\bsamba\b", "samba-roda", "festas"),
    (r"\bpagode\b", "pagode", "festas"),
    (r"\bfunk\b|\bbaile funk\b", "funk", "festas"),
    (r"\bforro\b", "forro", "festas"),
    (r"\bhip[\s-]?hop\b|\brap\b|\btrap\b", "hiphop", "festas"),
    (r"\btechno\b|\bhouse\b|\beletron", "eletronica", "festas"),
    (r"\brave\b|\bdj set\b|\bpool party\b|\bboat party\b", "eletronica", "festas"),
    (r"\brock\b|\bmetal\b|\bpunk\b", "rock", "festas"),
    (r"\blgbtq?\b|\blgbtqia\b|\bqueer\b|\bdrag\b", "lgbtqia", "festas"),
    (r"\bfesta junina\b|\bcarnaval\b|\bbloco\b|\breveillon\b|\bfesta popular\b", "festa-popular", "festas"),
    (r"\bfesta\b|\bbaile\b", "festa-popular", "festas"),
    (r"\bcineclube\b|\bcineclub\b", "cineclubes", "cinema"),
    (r"\bpre-estreia\b|\bpre estreia\b|\bavant-premiere\b", "pre-estreias", "cinema"),
    (r"\bmostra de cinema\b|\bfestival de cinema\b|\bfilm festival\b", "festivais", "cinema"),
    (r"\bfestival\b|\bfest\b", "festival-musica", "shows"),
    (r"\bshow\b(?! up)|\bshows\b|\bconcerto\b|\bconcert\b|\bao vivo\b|\blive music\b|\bturne\b|\btributo\b|\bsinfonica\b|\borquestra\b", "shows", "shows"),
    (r"\bvideo ?games?\b|\bvideogames?\b|\bcultura digital\b|\bmostra de jogos\b|(?<!board )\bgames\b", "nerd-geek", "comunidades"),
    (r"\bmostra\b(?! de jogos)", "mostras", "cinema"),
    (r"\blanguage exchange\b|\bintercambio de idiomas\b|\bmundo lingo\b", "idiomas", "comunidades"),
    (r"\bspeaks english\b|\bpolyglot\b|\bpoliglota\b", "idiomas", "comunidades"),
    (r"\bboard ?games?\b|\bjogos? de tabuleiro\b|\bgame night\b", "jogos-tabuleiro", "comunidades"),
    (r"\banime\b|\bquadrinhos\b|\bcomics?\b|\bcosplay\b|\botaku\b|\bmanga\b", "nerd-geek", "comunidades"),
    (r"\bnomads?\b|\bnomades?\b", "nomades", "comunidades"),
    (r"\bexpats?\b|\bexpatri", "expats", "comunidades"),
    (r"\bclube do livro\b|\bbook club\b|\bsarau\b", "leitura", "comunidades"),
    (r"\bexposicao\b|\bexhibition\b", "exposicoes", "cultura"),
    (r"\bpalestra\b|\blancamento\b|\blecture\b", "palestras", "cultura"),
    (r"\bcorrida\b|\brun club\b|\brunning\b", "corrida", "ao-ar-livre"),
    (r"\btrilha\b|\bhiking\b|\btrekking\b", "trilha", "ao-ar-livre"),
    (r"\bvolei\b|\bvolleyball\b", "volei", "ao-ar-livre"),
    (r"\bshows?\b(?! up)|\bconcert\b|\bao vivo\b|\bsinfon|\borchestra\b|\borquestra\b", "shows", "shows"),
]

# Continua de fora mesmo com categoria_padrao da fonte (Natal em shopping, bazar, tour turístico…).
_RE_FORA_TEMA_ROLES = re.compile(
    r"\bbazar|"
    r"\bhelicoptero\b|\bpasseio de helicoptero\b|"
    r"\bcantatas?\b|"
    r"\bcity tour\b|\btour pelo\b|\btour pela\b|\btour turistic"
)
# Casas conhecidas no título (não na descrição: um passeio pode citar o Allianz como ponto turístico).
_RE_CASAS_SHOWS = re.compile(
    r"\bcirco voador\b|\bqualistage\b|\bvivo rio\b|\bfarmasi arena\b|\bfundicao progresso\b|"
    r"\bteatro rival\b|\bsacadura 154\b|\ballianz parque\b|\bespaco unimed\b|\bvibra sao paulo\b|"
    r"\btokio marine hall\b|\bsuhai music hall\b|\baudio club\b|\bmorumbis\b|\bnubank parque\b|"
    r"\bmemorial da america latina\b"
)
# Teatro só quando não é show: «musical» e «espetáculo» também aparecem em descrição de concerto.
# «no Teatro Rival» é endereço do show, não gênero; vale só no título.
# «Musical» sozinho é adjetivo («Manifesto Musical»): só conta como «O Musical»,
# «Musical X» ou «X: Musical».
_RE_TEATRO = re.compile(
    r"(?<!\bno )(?<!\bem )(?<!\bao )(?<!\bpelo )(?<!\bnum )\bteatro\b|\bespetaculo\b|\bpeca\b|"
    r"(?:^|\bo |\bum )musical\b|\bmusical\s*[:\-–—]"
)
# Concerto e show vão para a categoria Música ao vivo, mesmo se outra palavra casou antes.
_MUSICA_AO_VIVO = re.compile(
    r"\b(?:concertos?|concerts?|gigs?|live music|musica ao vivo|shows?)(?!\s+up)\b"
)
_GRATIS_TEXTO = re.compile(
    r"\b(?:gratis|gratuit[oa]|free|entrada franca|de graca|entrada livre)\b"
)
# Praia, ou «na rua» no fim da frase. «na Rua Marques» é endereço, não rolê na rua.
_RUA_OU_PRAIA = re.compile(
    r"\b(?:praias?|beaches?|beach|orla|beira-mar|beira mar|calcadao|"
    r"on the street|street party|festa de rua|bloco de rua|"
    r"na rua(?!\s+[a-z0-9]))\b"
)

# Páginas que agregam. Na deduplicação, a URL que não está aqui ganha.
AGREGADORES = {
    "songkick.com", "ra.co", "shotgun.live", "sympla.com.br", "feverup.com",
    "eventbrite.com", "eventbrite.com.br", "bandsintown.com", "meetup.com",
}
HOSTS_BLOQUEADOS = ("instagram.com", "facebook.com", "fb.com", "whatsapp.com", "internations.org")
CATEGORIA_TAG = {
    "festas": "festa-popular",
    "shows": "shows",
    "cinema": "mostras",
    "comunidades": "idiomas",
    "cultura": "palestras",
    "ao-ar-livre": "trilha",
}
CAPACIDADE_MASSIVO = 20000
CAPACIDADE_GRANDE = 5000
CAPACIDADE_MEDIO = 1000
TAGS_TAMANHO = ("massivo", "grande", "medio", "intimo")


# ---------------------------------------------------------------- utilidades
def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:48]


def _descolar_luma(path: str) -> str:
    """Separa «/4cy8s78qBora»: no WhatsApp a palavra seguinte gruda no código."""
    m = re.fullmatch(r"/([a-z0-9]{6,12})([A-ZÁÉÍÓÚÂÊÔÃÕÇ][A-Za-zÁÉÍÓÚÂÊÔÃÕÇáéíóúâêôãõç]{2,})", path)
    return "/" + m.group(1) if m else path


_RE_IDIOMA_AGENDACULTURAL = re.compile(r"^/(?:en|es)(?=/|$)", re.I)
_HOSTS_AGENDACULTURAL_URL_PT = frozenset({
    "agendaculturalriodejaneiro.com",
    "agendaculturalsaopaulo.com",
})


def _host_agendacultural_url_pt(host: str) -> bool:
    nome = (host or "").lower()
    if nome.startswith("www."):
        nome = nome[4:]
    return nome in _HOSTS_AGENDACULTURAL_URL_PT


def normalizar_url_agendacultural(url: str) -> str:
    """Usa a URL em português na Agenda Cultural do Rio e de São Paulo (sem /en/ nem /es/)."""
    if not isinstance(url, str) or not url.strip():
        return url
    bruta = url.strip()
    p = urllib.parse.urlsplit(bruta)
    if not _host_agendacultural_url_pt(p.netloc):
        return url
    path = _RE_IDIOMA_AGENDACULTURAL.sub("", p.path)
    if path == p.path:
        return url
    return urllib.parse.urlunsplit((p.scheme or "https", p.netloc, path or "/", p.query, p.fragment))


def clean_url(url: str) -> str:
    url = url.strip().rstrip(".,;:!?)*]>")
    p = urllib.parse.urlsplit(url)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query) if k.lower() not in TRACKING and not k.lower().startswith("utm_")]
    path = p.path.rstrip("/") or "/"
    path = re.sub(r"/checkout.*$", "", path)
    host = p.netloc.lower().replace("lu.ma", "luma.com")
    if host == "luma.com":
        path = _descolar_luma(path)
    elif _host_agendacultural_url_pt(host):
        path = _RE_IDIOMA_AGENDACULTURAL.sub("", path) or "/"
    return urllib.parse.urlunsplit(("https", host, path, urllib.parse.urlencode(q), ""))


def fetch(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (URLs públicas de eventos)
        charset = r.headers.get_content_charset() or "utf-8"
        return r.read().decode(charset, errors="replace")


def fetch_form(url: str, campos: dict, timeout: int = 25, referer: str | None = None) -> str:
    """POST de formulário, o mesmo tipo que a página do Sesc manda ao ajax."""
    headers = {"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
               "Content-Type": "application/x-www-form-urlencoded"}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, data=urllib.parse.urlencode(campos).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
        charset = r.headers.get_content_charset() or "utf-8"
        return r.read().decode(charset, errors="replace")


def to_iso(value: str | None, fuso: ZoneInfo | None = None) -> str | None:
    """Normaliza datas para ISO no fuso da cidade. Datas sem hora ficam AAAA-MM-DD."""
    if not value:
        return None
    v = value.strip().replace("Z", "+00:00")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return v
    # Sympla manda «2026-11-26 08:30:00» (espaço). O fromisoformat do 3.10 exige «T».
    if re.match(r"\d{4}-\d{2}-\d{2} ", v):
        v = v.replace(" ", "T", 1)
    # Doity cola o fuso na hora: «2026-09-15-0300:00» é 15/09 00:00 em -03,
    # e «2026-12-04-0323:59» é 04/12 23:59 em -03.
    colada = re.fullmatch(r"(\d{4}-\d{2}-\d{2})-(\d{2})(\d{2}:\d{2})", v)
    if colada:
        v = f"{colada.group(1)}T{colada.group(3)}:00-{colada.group(2)}:00"
    try:
        d = dt.datetime.fromisoformat(v)
    except ValueError:
        return None
    tz = fuso or RIO
    if d.tzinfo is None:
        d = d.replace(tzinfo=tz)
    return d.astimezone(tz).replace(microsecond=0).isoformat()


def _sem_fim_invertido(ev: dict) -> bool:
    """Tira o fim que não é depois do começo. O validador recusa esse intervalo.

    A Agenda Cultural manda 20:00 como fim de show que começa às 20:00 ou
    mais tarde. Sem hora de término de verdade, o campo fica vazio.
    """
    if ev.get("start") and ev.get("end") and validar.termina_antes(ev):
        ev["end"] = None
        return True
    return False


def limpar_fins_invertidos(eventos: list) -> bool:
    """Tira o fim inválido dos eventos já gravados. O resto da lista fica."""
    mudou = False
    for ev in eventos:
        if isinstance(ev, dict) and _sem_fim_invertido(ev):
            mudou = True
    return mudou


def auto_tags(text: str, limit: int = 5, agenda: str = "tech") -> list[str]:
    if agenda == "roles":
        tags, _categoria = classificar_roles(text, limit)
        return tags
    vocab = set(json.loads(TAGS.read_text(encoding="utf-8"))["tags"])
    low = text.lower()
    found: list[str] = []
    for pat, tag in KEYWORDS:
        if tag not in vocab or tag in found:
            continue
        if not re.search(pat, low):
            continue
        excl = TAG_EXCLUSIONS.get(tag)
        if excl and excl.search(low):
            continue
        ctx = TAG_CONTEXT_REQUIRED.get(tag)
        if ctx and not ctx.search(low):
            continue
        found.append(tag)
    return found[:limit] or ["comunidade"]


def marca_de_graca(texto: str, gratis: bool = False) -> bool:
    """Evento gratuito na rua ou na praia."""
    low = _sem_acento(texto or "")
    if not _RUA_OU_PRAIA.search(low):
        return False
    return bool(gratis or _GRATIS_TEXTO.search(low))


def fora_do_tema_roles(texto: str) -> bool:
    """Natal em shopping, bazar, tour turístico, helicóptero ou cantata religiosa."""
    low = _sem_acento(texto or "")
    if not low:
        return False
    if re.search(r"\bnatal\b", low) and re.search(r"\bshopping\b", low):
        return True
    return bool(_RE_FORA_TEMA_ROLES.search(low))


def classificar_roles(text: str, limit: int = 6, titulo: str | None = None) -> tuple[list[str], str | None]:
    """Devolve tags e a categoria da primeira palavra que casar.

    Concerto e show ficam em Música ao vivo. Casas conhecidas só no título.
    Grátis na rua ou na praia também leva a tag De graça. Natal em shopping,
    bazar, tour turístico, helicóptero e cantata ficam de fora.
    """
    low = _sem_acento(text or "")
    if fora_do_tema_roles(low):
        return [], None
    title_low = _sem_acento(titulo if titulo is not None else text or "")
    tags: list[str] = []
    categoria = None
    digital = re.search(
        r"\bvideo ?games?\b|\bvideogames?\b|\bcultura digital\b|\bmostra de jogos\b|(?<!board )\bgames\b",
        low,
    )
    if re.search(r"\bboard ?games?\b|\bjogos? de tabuleiro\b", low):
        digital = None
    for pat, tag, cat in ROLES_KEYWORDS:
        if tag == "jogos-tabuleiro" and digital:
            continue
        alvo = title_low if tag == "stand-up" else low
        if tag not in tags and re.search(pat, alvo):
            tags.append(tag)
            if categoria is None:
                categoria = cat
        if len(tags) >= limit:
            break
    show = bool(_RE_CASAS_SHOWS.search(title_low) or _MUSICA_AO_VIVO.search(low))
    if "stand-up" in tags:
        # Comédia manda: «novo show de comédia» é stand-up, não música ao vivo.
        tags = ["stand-up"] + [t for t in tags if t not in ("stand-up", "shows")]
        categoria = "cultura"
    elif show:
        tags = ["shows"] + [t for t in tags if t != "shows"]
        categoria = "shows"
    elif _RE_TEATRO.search(title_low):
        tags = ["teatro"] + tags
        categoria = "cultura"
    if marca_de_graca(low):
        if "de-graca" not in tags:
            tags.append("de-graca")
    return tags[:limit], categoria


def norm_titulo(texto: str | None) -> str:
    """Título para deduplicar: sem acento, sem «rio»/«de»/«do»."""
    tokens = re.findall(r"[a-z0-9]+", _sem_acento(texto or ""))
    return " ".join(t for t in tokens if t not in {"rio", "de", "do", "da", "janeiro", "rj", "the", "a", "o"})


# Segmento de caminho que só escolhe o idioma da página.
_IDIOMAS_URL = {"en", "pt", "pt-br", "es"}


def chave_url(url: str) -> str:
    """Chave do evento. /en, /pt-br, /es, /pt e ?lang= não criam outro evento.

    A query inteira já sai em url_chave, então ?lang= não distingue.
    """
    chave = validar.url_chave(url)
    if not chave:
        return ""
    corte = chave.find("/")
    if corte == -1:
        return chave
    host, path = chave[:corte], chave[corte:]
    partes = [p for p in path.split("/") if p and p not in _IDIOMAS_URL]
    return host + ("/" + "/".join(partes) if partes else "")


def _frase_contem(a: str, b: str) -> bool:
    """True se o texto normalizado de um contém o outro, em palavras inteiras."""
    if not a or not b:
        return False
    if a == b:
        return True
    curto, longo = (a, b) if len(a) <= len(b) else (b, a)
    return longo.startswith(curto + " ") or longo.endswith(" " + curto) or f" {curto} " in f" {longo} "


def _host(url: str) -> str:
    host = urllib.parse.urlsplit(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def rank_url(url: str) -> int:
    """0 é a página do evento. 1 é agregador."""
    return 1 if _host(url) in AGREGADORES else 0


def inferir_bairro(texto: str | None, cidade: dict | None = None) -> str | None:
    """Acha um bairro da cidade (config.json ou tags_roles.json) no texto. O nome mais longo ganha."""
    hay = _sem_acento(texto or "")
    if not hay:
        return None
    nomes: list[tuple[str, str]] = []
    bairros_cfg = (cidade or {}).get("bairros") if isinstance(cidade, dict) else None
    if isinstance(bairros_cfg, list) and bairros_cfg:
        for bairro in bairros_cfg:
            nomes.append((_sem_acento(str(bairro)), str(bairro)))
    elif cidade is None or cidade.get("id") == "rio":
        caminho = ROOT / "data" / "tags_roles.json"
        if not caminho.exists():
            return None
        zonas = json.loads(caminho.read_text(encoding="utf-8")).get("zones") or []
        for zona in zonas:
            for bairro in zona.get("bairros") or []:
                nomes.append((_sem_acento(str(bairro)), str(bairro)))
    nomes.sort(key=lambda item: len(item[0]), reverse=True)
    for normal, original in nomes:
        if normal and re.search(r"(?<!\w)" + re.escape(normal) + r"(?!\w)", hay):
            return original
    return None


def custo_pelo_texto(texto: str, cost: dict) -> dict:
    if (cost or {}).get("type") not in (None, "", "desconhecido"):
        return cost
    if re.search(r"\b(gratis|gratuit[oa]|free|entrada gratuita)\b", _sem_acento(texto or "")):
        return {"type": "gratis", "text": "Grátis"}
    return cost or {"type": "desconhecido", "text": None}


# «A partir de R$ 297,50» ou «R$ 80» / «R$ 1.234,56». R$ 0 não é preço.
_RE_A_PARTIR = re.compile(
    r"A partir de\s+R\$\s*\d{1,3}(?:\.\d{3})*(?:,\d{2})?",
    re.IGNORECASE,
)
_RE_RS = re.compile(r"R\$\s*\d{1,3}(?:\.\d{3})*(?:,\d{2})?")
_RE_GRATIS_AGENDA = re.compile(r"\b(?:gratis|gratuit[oa]|entrada franca)\b")
_RE_EXPOSICAO = re.compile(r"\b(?:exposicao|galeria|museu)\b")
_RE_CINEMA_DE_VERDADE = re.compile(
    r"\b(?:cineclube|cineclub|pre-estreia|pre estreia|avant-premiere|"
    r"mostra de cinema|festival de cinema|film festival)\b"
)
# Palavras que não distinguem dois rolês. «2a» fica: tem dígito.
_PALAVRAS_FRACAS = frozenset({
    "a", "o", "os", "as", "um", "uma", "uns", "umas",
    "de", "do", "da", "dos", "das", "e", "em", "no", "na", "nos", "nas",
    "ao", "aos", "ou", "que", "se", "por", "para", "pra", "com", "sem",
    "the", "of", "and", "in", "on", "at", "to", "for",
    "rio", "janeiro", "rj", "brasil", "dia", "noite",
})


def _fonte_agendacultural(ev: dict | None) -> bool:
    return str((ev or {}).get("fonte") or "").startswith("agendacultural:")


def _valor_reais(trecho: str) -> float | None:
    achou = _RE_RS.search(trecho or "")
    if not achou:
        return None
    num = achou.group(0).split("$", 1)[1].strip().replace(".", "").replace(",", ".")
    try:
        return float(num)
    except ValueError:
        return None


def _normalizar_reais(trecho: str) -> str:
    achou = _RE_RS.search(trecho or "")
    if not achou:
        return re.sub(r"\s+", " ", trecho or "").strip()
    return re.sub(r"\s+", " ", achou.group(0)).strip()


def preco_no_texto(texto: str | None) -> str | None:
    """«A partir de R$ X» ou, na falta, a linha de ingressos / o primeiro «R$ X»."""
    if not texto:
        return None
    a_partir = _RE_A_PARTIR.search(texto)
    if a_partir and (_valor_reais(a_partir.group(0)) or 0) > 0:
        return "A partir de " + _normalizar_reais(a_partir.group(0))
    faixa = re.search(
        r"Ingressos:\s*(.+?)(?=\s*(?:--|https?://|Compra\b|Comprar\b|Bilheteria\b)|$)",
        texto,
        re.IGNORECASE | re.DOTALL,
    )
    if faixa:
        trecho = re.sub(r"\s+", " ", faixa.group(1)).strip(" .;–-—")
        if (_valor_reais(trecho) or 0) > 0 and len(trecho) <= 140:
            return trecho
    for achou in _RE_RS.finditer(texto):
        if (_valor_reais(achou.group(0)) or 0) > 0:
            return _normalizar_reais(achou.group(0))
    return None


def custo_agendacultural(texto: str, cost: dict | None = None) -> dict:
    """Preço só da Agenda Cultural. «free» em inglês não deixa o rolê grátis."""
    preco = preco_no_texto(texto)
    if preco:
        return {"type": "pago", "text": preco}
    if _RE_GRATIS_AGENDA.search(_sem_acento(texto or "")):
        return {"type": "gratis", "text": "Grátis"}
    atual = dict(cost or {"type": "desconhecido", "text": None})
    if atual.get("type") == "gratis":
        return {"type": "desconhecido", "text": None}
    if atual.get("type") in (None, "", "desconhecido"):
        return {"type": "desconhecido", "text": None}
    return atual


def ajustar_categoria_exposicao(texto: str, tags: list, categoria: str | None) -> tuple[list, str | None]:
    """Mostra/exposição em galeria ou museu é cultura, não cinema.

    Mostra de cinema, festival, cineclube e pré-estreia continuam cinema.
    """
    if categoria != "cinema":
        return list(tags or []), categoria
    low = _sem_acento(texto or "")
    if not _RE_EXPOSICAO.search(low) or _RE_CINEMA_DE_VERDADE.search(low):
        return list(tags or []), categoria
    novas = [t for t in (tags or []) if t != "mostras"]
    if "exposicoes" not in novas:
        novas.append("exposicoes")
    return novas[:6], "cultura"


def _texto_do_evento(ev: dict) -> str:
    partes = [str(ev.get("title") or "")]
    desc = ev.get("description")
    if isinstance(desc, dict):
        partes.extend(str(v) for v in desc.values() if isinstance(v, str))
    elif isinstance(desc, str):
        partes.append(desc)
    completa = ev.get("descricao_completa")
    if isinstance(completa, str):
        partes.append(completa)
    venue = ev.get("venue")
    if isinstance(venue, str):
        partes.append(venue)
    return "\n".join(partes)


def _alinhar_inscricao(ev: dict) -> None:
    tipo = (ev.get("cost") or {}).get("type")
    if tipo == "pago" and ev.get("registration") in ("inscricao", "livre"):
        ev["registration"] = "ingresso"
    elif tipo == "gratis" and ev.get("registration") == "inscricao":
        ev["registration"] = "livre"


def aplicar_agendacultural(ev: dict) -> bool:
    """Preço e categoria. Não mexe em evento de outra fonte."""
    if not _fonte_agendacultural(ev):
        return False
    mudou = False
    texto = _texto_do_evento(ev)
    custo = custo_agendacultural(texto, ev.get("cost"))
    if custo != ev.get("cost"):
        ev["cost"] = custo
        mudou = True
    antes = ev.get("registration")
    _alinhar_inscricao(ev)
    if ev.get("registration") != antes:
        mudou = True
    tags, categoria = ajustar_categoria_exposicao(texto, list(ev.get("tags") or []), ev.get("categoria"))
    if tags != ev.get("tags") or (categoria and categoria != ev.get("categoria")):
        ev["tags"] = tags
        if categoria:
            ev["categoria"] = categoria
        mudou = True
    return mudou


def idioma_de(texto: str, tags: list[str]) -> str | None:
    if "idiomas" in tags or "expats" in tags:
        return "multi"
    low = _sem_acento(texto or "")
    if re.search(r"\b(in english|em ingles)\b", low):
        return "en"
    if re.search(r"\b(em espanhol|in spanish)\b", low):
        return "es"
    return None


def _grupos_robots(texto: str) -> list[tuple[list[str], list[tuple[str, str]]]]:
    grupos: list[tuple[list[str], list[tuple[str, str]]]] = []
    agentes: list[str] = []
    regras: list[tuple[str, str]] = []

    def fecha() -> None:
        nonlocal agentes, regras
        if agentes:
            grupos.append((agentes, regras))
        agentes, regras = [], []

    for bruto in texto.splitlines():
        linha = bruto.split("#", 1)[0].strip()
        if not linha or ":" not in linha:
            continue
        chave, valor = linha.split(":", 1)
        chave, valor = chave.strip().lower(), valor.strip()
        if chave == "user-agent":
            if regras:
                fecha()
            agentes.append(valor.lower())
        elif chave in {"allow", "disallow"} and agentes:
            regras.append((chave, valor))
    fecha()
    return grupos


def robots_permite(texto: str, path: str, agente: str = "*") -> tuple[bool, str]:
    """True se o caminho pode ser lido. Empata no tamanho: Allow ganha."""
    path = path or "/"
    if not path.startswith("/"):
        path = "/" + path
    grupos = _grupos_robots(texto or "")
    agente = agente.lower()
    especificos = [(ags, regras) for ags, regras in grupos if any(a != "*" and a in agente for a in ags)]
    if especificos:
        escolhidos = especificos
    else:
        escolhidos = [(ags, regras) for ags, regras in grupos if "*" in ags]
    regras: list[tuple[str, str]] = []
    for _ags, items in escolhidos:
        regras.extend(items)
    melhor: tuple[int, str] | None = None
    for tipo, prefixo in regras:
        if prefixo == "":
            continue
        if path.startswith(prefixo):
            if melhor is None or len(prefixo) > melhor[0] or (len(prefixo) == melhor[0] and tipo == "allow"):
                melhor = (len(prefixo), tipo)
    if melhor is None:
        return True, "robots.txt não bloqueia"
    if melhor[1] == "disallow":
        return False, "robots.txt não permite a leitura"
    return True, "robots.txt permite"


FRASES_TOS = (
    "scrapers or spiders",
    "data scraping",
    "screen scraping",
    "web scraping",
    "data harvesting",
    "data extracting",
    "use any robots",
    "automated devices, scripts, bots",
)


def termos_bloqueiam(texto: str | None) -> str | None:
    """Devolve o motivo se o ToS proíbe leitura automática. None se não proíbe."""
    if not texto:
        return None
    low = _sem_acento(texto)
    for frase in FRASES_TOS:
        if _sem_acento(frase) in low:
            return "ToS não permite leitura automática"
    return None


def fonte_aceitavel(fonte: dict, robots: str, corpo: str, termos: str | None = None) -> tuple[bool, str]:
    """(a) robots/ToS e (b) iCal ou JSON-LD. Fonte manual nunca entra."""
    tipo = str(fonte.get("tipo") or "")
    url = str(fonte.get("url") or "")
    host = _host(url)
    if tipo == "manual" or any(host == h or host.endswith("." + h) for h in HOSTS_BLOQUEADOS):
        return False, str(fonte.get("nota") or "manual: não importar")
    path = urllib.parse.urlsplit(url).path or "/"
    ok, motivo = robots_permite(robots or "", path)
    if not ok:
        return False, motivo
    if tipo != "ics":
        bloqueio = termos_bloqueiam(termos)
        if bloqueio:
            return False, bloqueio
    if tipo == "ics":
        if "BEGIN:VCALENDAR" in (corpo or ""):
            return True, "iCal"
        return False, "a resposta não é um iCal"
    if tipo == "sesc":
        return True, "programação do Sesc"
    if tipo == "riotur_blocos":
        return True, "lista oficial de blocos"
    if jsonld_events(corpo or ""):
        return True, "JSON-LD"
    if re.search(r"text/calendar|\.ics\b|api\.lu\.ma/ics", corpo or "", re.I):
        return True, "iCal"
    return False, "sem iCal nem schema.org/Event em JSON-LD"


def _quando(evento: dict) -> dt.datetime | None:
    inicio = evento.get("start")
    if not isinstance(inicio, str) or not inicio:
        return None
    if len(inicio) == 10:
        return dt.datetime.fromisoformat(inicio + "T12:00:00").replace(tzinfo=RIO)
    try:
        quando = dt.datetime.fromisoformat(inicio)
    except ValueError:
        return None
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=RIO)
    return quando.astimezone(RIO)


def mesmo_role(a: dict, b: dict) -> bool:
    """Mesmo título normalizado, começo a ±1h e o mesmo lugar.

    Se um dos lados não tem lugar, o título e a hora bastam para juntar a URL.
    """
    if norm_titulo(a.get("title")) != norm_titulo(b.get("title")) or not norm_titulo(a.get("title")):
        return False
    da, db = _quando(a), _quando(b)
    if da is None or db is None or abs((da - db).total_seconds()) > 3600:
        return False
    la, lb = norm_titulo(a.get("venue")), norm_titulo(b.get("venue"))
    if la and lb:
        return la == lb or la in lb or lb in la
    return True


def palavras_significativas(titulo: str | None) -> set[str]:
    """Palavras do título que distinguem o rolê. «2a» entra; «de» e «rio» não."""
    achadas = set()
    for token in re.findall(r"[a-z0-9]+", _sem_acento(titulo or "")):
        if token in _PALAVRAS_FRACAS:
            continue
        if len(token) < 3 and not any(c.isdigit() for c in token):
            continue
        achadas.add(token)
    return achadas


def _lugar_compativel(a: dict, b: dict) -> bool:
    """Mesmo lugar, ou lugar vazio de um dos lados."""
    la, lb = norm_titulo(a.get("venue")), norm_titulo(b.get("venue"))
    if not la or not lb:
        return True
    return _frase_contem(la, lb)


def mesmo_agendacultural(a: dict, b: dict) -> bool:
    """Duplicata da Agenda Cultural: mesmo dia, mesmo lugar e 3 palavras no título.

    As duas fichas precisam ter fonte agendacultural:*. Outra fonte não entra.
    """
    if not _fonte_agendacultural(a) or not _fonte_agendacultural(b):
        return False
    dia_a = str(a.get("start") or "")[:10]
    dia_b = str(b.get("start") or "")[:10]
    if len(dia_a) != 10 or dia_a != dia_b:
        return False
    if not _lugar_compativel(a, b):
        return False
    comuns = palavras_significativas(a.get("title")) & palavras_significativas(b.get("title"))
    return len(comuns) >= 3


def normalizar_urls_evento(ev: dict) -> bool:
    """Remove /en/ e /es/ da Agenda Cultural do Rio e de São Paulo em url e urls, sem duplicar."""
    mudou = False
    url = ev.get("url")
    if isinstance(url, str) and url:
        nova = normalizar_url_agendacultural(url)
        if nova != url:
            ev["url"] = nova
            mudou = True
    urls = ev.get("urls")
    if isinstance(urls, list):
        normalizadas = [
            normalizar_url_agendacultural(item) if isinstance(item, str) else item
            for item in urls
        ]
        if mudou or normalizadas != urls:
            atual = str(ev.get("url") or "")
            chave_atual = chave_url(atual)
            vistos: set[str] = {chave_atual} if chave_atual else set()
            novas: list[str] = []
            for item in normalizadas:
                if not isinstance(item, str) or not item:
                    continue
                chave = chave_url(item)
                if item == atual or (chave and chave in vistos):
                    continue
                if chave:
                    vistos.add(chave)
                novas.append(item)
            if novas != urls:
                if novas:
                    ev["urls"] = novas
                else:
                    ev.pop("urls", None)
                mudou = True
    return mudou


def _juntar_urls(base: dict, novo: dict) -> bool:
    """Fica com a página oficial em «url» e guarda as outras em «urls»."""
    url_antes = base.get("url")
    urls_antes = list(base.get("urls") or []) if "urls" in base else None
    atual = normalizar_url_agendacultural(str(base.get("url") or ""))
    if atual:
        base["url"] = atual
    extra = normalizar_url_agendacultural(str(novo.get("url") or ""))
    candidatas: list[str] = []
    for u in base.get("urls") or []:
        if isinstance(u, str) and u:
            candidatas.append(normalizar_url_agendacultural(u))
    if extra and rank_url(extra) < rank_url(atual) and chave_url(extra) != chave_url(atual):
        if atual:
            candidatas.append(atual)
        base["url"] = extra
        atual = extra
    elif extra:
        candidatas.append(extra)
    for url in novo.get("urls") or []:
        if isinstance(url, str) and url:
            candidatas.append(normalizar_url_agendacultural(url))
    chave_atual = chave_url(atual)
    vistos: set[str] = {chave_atual} if chave_atual else set()
    lista: list[str] = []
    for u in candidatas:
        chave = chave_url(u)
        if not u or u == atual or (chave and chave in vistos):
            continue
        if chave:
            vistos.add(chave)
        lista.append(u)
    if lista:
        base["urls"] = lista
    else:
        base.pop("urls", None)
    return base.get("url") != url_antes or (base.get("urls") if "urls" in base else None) != urls_antes


_DIAS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def parse_rrule(rrule: str) -> dict:
    """Partes de uma rrule já validada. Erro se o formato não for o aceito."""
    problema = validar.erro_rrule(rrule)
    if problema:
        raise ValueError(problema)
    partes = dict(pedaco.split("=", 1) for pedaco in rrule.split(";"))
    partes["BYDAY"] = partes["BYDAY"].split(",")
    return partes


def _casa_dia(regra: dict, dia: dt.date) -> bool:
    semana = dia.weekday()
    intervalo = int(regra.get("INTERVAL") or 1)
    if regra["FREQ"] == "WEEKLY":
        if intervalo > 1 and (dia.toordinal() // 7) % intervalo:
            return False
        return any(_DIAS.get(token) == semana for token in regra["BYDAY"])
    if intervalo > 1 and (dia.month - 1) % intervalo:
        return False
    ultimo = (dia.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    for token in regra["BYDAY"]:
        m = re.fullmatch(r"([+-]?\d)?(MO|TU|WE|TH|FR|SA|SU)", token)
        if not m or _DIAS[m.group(2)] != semana:
            continue
        if not m.group(1):
            return True
        n = int(m.group(1))
        if n > 0 and (dia.day - 1) // 7 + 1 == n:
            return True
        if n < 0:
            falta = (-n - 1) * 7
            if dia.day + 7 * (-n) > ultimo.day and dia.day + falta <= ultimo.day:
                return True
    return False


def dias_da_regra(rrule: str, inicio: dt.date, fim: dt.date) -> list[dt.date]:
    """Dias em [inicio, fim) que a regra marca."""
    regra = parse_rrule(rrule)
    dias = []
    dia = inicio
    while dia < fim:
        if _casa_dia(regra, dia):
            dias.append(dia)
        dia += dt.timedelta(days=1)
    return dias


def expandir_fixo(fixo: dict, hoje: dt.date, semanas: int = 4, agora: dt.datetime | None = None) -> list[dict]:
    """Próximas ocorrências. end_time <= time cai na madrugada seguinte."""
    fim = hoje + dt.timedelta(days=7 * semanas)
    saida = []
    hora, minuto = (fixo.get("time") or "19:00").split(":")
    for dia in dias_da_regra(fixo["rrule"], hoje, fim):
        comeco = dt.datetime(dia.year, dia.month, dia.day, int(hora), int(minuto), tzinfo=RIO)
        termino = None
        if fixo.get("end_time"):
            eh, em = str(fixo["end_time"]).split(":")
            dia_fim = dia + dt.timedelta(days=1) if (int(eh), int(em)) <= (int(hora), int(minuto)) else dia
            termino = dt.datetime(dia_fim.year, dia_fim.month, dia_fim.day, int(eh), int(em), tzinfo=RIO)
        if agora is not None and (termino or comeco) <= agora:
            continue
        evento = {k: v for k, v in fixo.items() if k not in {"rrule", "time", "end_time", "verificado_em", "fonte"}}
        evento["id"] = f"{fixo.get('id')}-{dia.isoformat()}"
        evento["start"] = comeco.replace(microsecond=0).isoformat()
        evento["end"] = termino.replace(microsecond=0).isoformat() if termino else None
        evento["time_known"] = True
        evento["fixo"] = True
        evento["url"] = fixo.get("url") or fixo.get("fonte")
        saida.append(evento)
    return saida


def _como_texto(valor) -> str | None:
    if isinstance(valor, str):
        return valor
    if isinstance(valor, dict):
        return _como_texto(valor.get("text") or valor.get("@value"))
    if isinstance(valor, list):
        for parte in valor:
            texto = _como_texto(parte)
            if texto and texto.strip():
                return texto
    return None


def plain(text: str | None, *, manter_quebras: bool = False) -> str | None:
    """Tira HTML. manter_quebras conserva parágrafos; o padrão junta tudo numa linha."""
    if not text:
        return None
    t = html.unescape(re.sub(r"<[^>]+>", " ", text))
    if manter_quebras:
        t = t.replace("\r\n", "\n").replace("\r", "\n")
        t = re.sub(r"[ \t\f\v]+", " ", t)
        t = re.sub(r" *\n *", "\n", t)
        t = re.sub(r"\n{3,}", "\n\n", t).strip()
    else:
        t = re.sub(r"\s+", " ", t).strip()
    return t or None


def short(text: str | None, n: int = 220) -> str | None:
    t = plain(text)
    if not t:
        return None
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "…"


def preparar_descricao(bruto) -> tuple[str | None, str | None, str | None]:
    """(integral, curta, colapsada). O texto genérico da Luma vira vazio."""
    cheia = plain(_como_texto(bruto), manter_quebras=True)
    if not cheia or validar.descricao_luma_generica(cheia):
        return None, None, None
    colapsada = plain(cheia)
    return cheia, short(colapsada), colapsada


def _aplicar_descricao(evento: dict, bruto) -> str | None:
    """Grava descricao_completa sem corte e a versão curta em description.pt."""
    cheia, curta, colapsada = preparar_descricao(bruto)
    evento["description"] = {"pt": curta} if curta else {}
    if cheia:
        evento["descricao_completa"] = cheia
    else:
        evento.pop("descricao_completa", None)
    return colapsada


# ------------------------------------------------------------ páginas web
def _e_evento(item: dict) -> bool:
    tipos = item.get("@type")
    tipos = tipos if isinstance(tipos, list) else [tipos]
    return any(isinstance(tipo, str) and tipo.endswith("Event") for tipo in tipos)


def _sanitizar_jsonld(texto: str) -> str:
    """Tira wrappers do TranslatePress que quebram o JSON com aspas no atributo."""
    return re.sub(r"</?trp-post-container[^>]*>", "", texto or "", flags=re.I)


def jsonld_events(page: str) -> list[dict]:
    """Eventos schema.org, inclusive os aninhados num ItemList."""
    out: list[dict] = []
    vistos: set[str] = set()

    def walk(item) -> None:
        if isinstance(item, list):
            for parte in item:
                walk(parte)
            return
        if not isinstance(item, dict):
            return
        if _e_evento(item):
            chave = str(item.get("@id") or item.get("url") or "") + "|" + str(item.get("startDate") or "") + "|" + str(item.get("name") or "")
            if chave not in vistos:
                vistos.add(chave)
                out.append(item)
            return
        for valor in item.values():
            if isinstance(valor, (dict, list)):
                walk(valor)

    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(_sanitizar_jsonld(html.unescape(m.group(1).strip())))
        except json.JSONDecodeError:
            continue
        walk(data)
    return out


def meta_tags(page: str) -> dict:
    meta = {}
    for m in re.finditer(r"<meta\s+([^>]+)>", page, re.I):
        attrs = dict(re.findall(r'([\w:-]+)\s*=\s*["\']([^"\']*)["\']', m.group(1)))
        key = attrs.get("property") or attrs.get("name")
        if key and "content" in attrs:
            meta[key.lower()] = html.unescape(attrs["content"])
    return meta


def first(x):
    if isinstance(x, list):
        return x[0] if x else None
    return x


# Hosts que publicam offers.price = 0 em evento pago. Preço 0 ali não quer dizer grátis;
# o texto da descrição ainda pode marcar «grátis» ou «a partir de R$».
PRECO_ZERO_SEM_VALOR = {"agendaculturalriodejaneiro.com", "agendaculturalsaopaulo.com"}


def _texto_limpo(valor) -> str:
    """Tira tags HTML (antes do unescape) e entidades, inclusive %26."""
    texto = re.sub(r"<br\s*/?>", " ", str(valor or ""), flags=re.I)
    texto = re.sub(r"<[^>]+>", "", texto)
    texto = texto.replace("%26", "&")
    texto = html.unescape(html.unescape(texto))
    return re.sub(r"\s+", " ", texto).strip()


def from_jsonld(ld: dict, url: str, meta: dict, agenda: str = "tech", cidade: dict | None = None) -> dict:
    fuso = ZoneInfo(str(cidade["timezone"])) if cidade else RIO
    loc = first(ld.get("location")) or {}
    venue = address = city = None
    fmt = "presencial"
    mode = str(ld.get("eventAttendanceMode", ""))
    if "Online" in mode:
        fmt = "online"
    elif "Mixed" in mode:
        fmt = "hibrido"
    if isinstance(loc, dict):
        if loc.get("@type") == "VirtualLocation":
            fmt = "online" if fmt == "presencial" else fmt
        venue = loc.get("name")
        a = loc.get("address")
        if isinstance(a, dict):
            address = a.get("streetAddress")
            city = a.get("addressLocality")
        elif isinstance(a, str):
            address = a
    elif isinstance(loc, str):
        venue = loc
    if venue is not None:
        venue = _texto_limpo(venue) or None
    if isinstance(address, str) and address:
        address = _texto_limpo(address) or None
    if isinstance(city, str) and city:
        city = _texto_limpo(city) or None

    offers = first(ld.get("offers")) or {}
    price = None
    if isinstance(offers, dict):
        price = offers.get("price", offers.get("lowPrice"))
    try:
        price_f = float(price) if price not in (None, "") else None
    except (TypeError, ValueError):
        price_f = None
    if price_f == 0 and _host(url) in PRECO_ZERO_SEM_VALOR:
        price_f = None
    if price_f == 0:
        cost = {"type": "gratis", "text": "Grátis"}
        reg = "inscricao"
    elif price_f:
        cost = {"type": "pago", "text": f"R$ {price_f:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")}
        reg = "ingresso"
    else:
        cost = {"type": "desconhecido", "text": None}
        reg = "inscricao"

    image = first(ld.get("image"))
    if isinstance(image, dict):
        image = image.get("url")
    org = first(ld.get("organizer"))
    if isinstance(org, dict):
        org = org.get("name")

    proprio_ld = ld.get("url") or ""
    if isinstance(proprio_ld, list):
        proprio_ld = proprio_ld[0] if proprio_ld else ""
    # A meta da listagem não descreve cada evento. Só vale na página do próprio rolê.
    mesmo_pagina = not proprio_ld or clean_url(str(proprio_ld)) == clean_url(url)
    title = _texto_limpo(ld.get("name")) or (_texto_limpo(meta.get("og:title")) if mesmo_pagina else "")
    desc_bruta = ld.get("description") or (meta.get("og:description") if mesmo_pagina else None)
    cheia, curta, desc = preparar_descricao(desc_bruta)
    start = to_iso(ld.get("startDate"), fuso=fuso)
    proprio = ld.get("url") or url
    if isinstance(proprio, list):
        proprio = proprio[0] if proprio else url
    if isinstance(proprio, str) and proprio.startswith("http"):
        url = clean_url(proprio)
    blob = " ".join(filter(None, [title, desc or "", venue or "", address or ""]))
    evento = {
        "title": title,
        "start": start,
        "end": to_iso(ld.get("endDate"), fuso=fuso),
        "time_known": bool(start and len(start) > 10),
        "venue": venue,
        "address": address,
        "city": city,
        "format": fmt,
        "cost": cost,
        "registration": reg,
        "url": url,
        "image": image or (meta.get("og:image") if mesmo_pagina else None),
        "organizer": org,
        "description": {"pt": curta} if curta else {},
        "tags": auto_tags(blob, agenda=agenda),
        "status": _status_publicado(ld.get("eventStatus"), start),
    }
    if cheia:
        evento["descricao_completa"] = cheia
    if agenda == "roles":
        tags, categoria = classificar_roles(blob, titulo=title)
        evento["tags"] = tags
        if categoria:
            evento["categoria"] = categoria
        if _host(url) in PRECO_ZERO_SEM_VALOR:
            evento["cost"] = custo_agendacultural(blob, evento["cost"])
            tags, categoria = ajustar_categoria_exposicao(blob, tags, evento.get("categoria"))
            evento["tags"] = tags
            if categoria:
                evento["categoria"] = categoria
        else:
            evento["cost"] = custo_pelo_texto(blob, evento["cost"])
        if evento["cost"]["type"] == "gratis":
            evento["registration"] = "livre" if reg == "inscricao" else reg
        elif (
            evento["cost"]["type"] == "pago"
            and evento.get("registration") == "inscricao"
            and _host(url) in PRECO_ZERO_SEM_VALOR
        ):
            evento["registration"] = "ingresso"
        idioma = idioma_de(blob, tags)
        if idioma:
            evento["idioma"] = idioma
        bairro = inferir_bairro(" ".join(filter(None, [venue, address, title, city, desc])), cidade=cidade)
        if bairro:
            evento["bairro"] = bairro
        idade = ld.get("typicalAgeRange")
        if isinstance(idade, str):
            achou = re.search(r"(\d+)", idade)
            if achou and int(achou.group(1)) >= 18:
                evento["idade_minima"] = int(achou.group(1))
        if evento.get("venue") and evento.get("address") and _sem_acento(str(evento["venue"])) == _sem_acento(str(evento["address"])):
            evento["address"] = None
    _sem_fim_invertido(evento)
    return evento


def _vazio(v) -> bool:
    return v in (None, "", [], {})


def fill_empty(base: dict, extra: dict) -> dict:
    """Copia de extra só o que base ainda não tem. Não apaga campo preenchido."""
    out = dict(base)
    for k, v in extra.items():
        if _vazio(v) or not _vazio(out.get(k)):
            continue
        out[k] = v
    if out.get("start") and _vazio(base.get("start")):
        out["time_known"] = len(str(out["start"])) > 10
        if _vazio(base.get("status")) or base.get("status") == "a-confirmar":
            out["status"] = "confirmado"
    return out


def next_data(page: str) -> dict | None:
    m = re.search(r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', page, re.S | re.I)
    if not m:
        return None
    try:
        data = json.loads(html.unescape(m.group(1).strip()))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _sympla_quando(ev: dict, chave: str) -> str | None:
    multi = ev.get(chave + "MultiFormat")
    if isinstance(multi, dict):
        iso = to_iso(multi.get("ISO8601") if isinstance(multi.get("ISO8601"), str) else None)
        if iso:
            return iso
    bruto = ev.get(chave)
    return to_iso(bruto if isinstance(bruto, str) else None)


def from_sympla_next(page: str, url: str, meta: dict) -> dict | None:
    """Sympla (Next.js) não manda JSON-LD. A data está em __NEXT_DATA__."""
    data = next_data(page)
    if not data:
        return None
    try:
        ev = data["props"]["pageProps"]["hydrationData"]["eventHydration"]["event"]
    except (KeyError, TypeError):
        return None
    if not isinstance(ev, dict) or not (ev.get("name") or ev.get("startDate") or ev.get("startDateMultiFormat")):
        return None

    addr = ev.get("eventsAddress") if isinstance(ev.get("eventsAddress"), dict) else {}
    online = isinstance(ev.get("onlineInfo"), dict) and bool(ev.get("onlineInfo"))
    has_place = bool(addr.get("name") or addr.get("city"))
    if online and has_place:
        fmt = "hibrido"
    elif online:
        fmt = "online"
    else:
        fmt = "presencial"
    num = str(addr.get("addressNum") or "").strip()
    street = str(addr.get("address") or "").strip()
    if street and num:
        address = f"{street}, {num}"
    else:
        address = street or None
    images = ev.get("images") if isinstance(ev.get("images"), dict) else {}
    image = images.get("logoLarge") or images.get("logoUrl") or ev.get("logoUrl") or meta.get("og:image")
    host = ev.get("eventsHost") if isinstance(ev.get("eventsHost"), dict) else {}
    title = html.unescape(str(ev.get("name") or meta.get("og:title") or "")).strip()
    cheia, curta, colapsada = preparar_descricao(
        ev.get("detail") or ev.get("strippedDetail") or meta.get("og:description")
    )
    start = _sympla_quando(ev, "startDate")
    kind = str(ev.get("paymentEventType") or "").lower()
    if kind in {"free", "gratis", "gratuit"}:
        cost = {"type": "gratis", "text": "Grátis"}
        reg = "inscricao"
    elif kind == "paid":
        cost = {"type": "pago", "text": None}
        reg = "ingresso"
    else:
        cost = {"type": "desconhecido", "text": None}
        reg = "inscricao"
    saida = {
        "title": title,
        "start": start,
        "end": _sympla_quando(ev, "endDate"),
        "time_known": bool(start and len(start) > 10),
        "venue": addr.get("name") or None,
        "address": address,
        "city": addr.get("city") or None,
        "format": fmt,
        "cost": cost,
        "registration": reg,
        "url": url,
        "image": image,
        "organizer": host.get("name") or None,
        "description": {"pt": curta} if curta else {},
        "tags": auto_tags(" ".join(filter(None, [title, colapsada or ""]))),
        "status": "confirmado" if start else "a-confirmar",
    }
    if cheia:
        saida["descricao_completa"] = cheia
    return saida


def from_luma_next(page: str, url: str, meta: dict) -> dict | None:
    """Luma às vezes não manda JSON-LD. A data fica em initialData.data.event.start_at."""
    data = next_data(page)
    if not data:
        return None
    try:
        bloco = data["props"]["pageProps"]["initialData"]["data"]
        ev = bloco["event"]
    except (KeyError, TypeError):
        return None
    if not isinstance(ev, dict) or not (ev.get("name") or ev.get("start_at")):
        return None
    geo = ev.get("geo_address_info") if isinstance(ev.get("geo_address_info"), dict) else {}
    loc = str(ev.get("location_type") or "").lower()
    tem_lugar = bool(geo.get("city") or geo.get("address"))
    if loc in {"", "offline"}:
        fmt = "presencial"
    elif tem_lugar:
        fmt = "hibrido"
    else:
        fmt = "online"
    tickets = bloco.get("ticket_types") if isinstance(bloco.get("ticket_types"), list) else []
    tipos = [str(t.get("type") or "").lower() for t in tickets if isinstance(t, dict)]
    cents = [t.get("cents") for t in tickets if isinstance(t, dict) and isinstance(t.get("cents"), (int, float))]
    approval = any(isinstance(t, dict) and t.get("require_approval") for t in tickets)
    if any(c > 0 for c in cents) or "paid" in tipos:
        cost = {"type": "pago", "text": None}
        reg = "ingresso"
    elif "free" in tipos:
        cost = {"type": "gratis", "text": "Grátis"}
        reg = "aprovacao" if approval else "inscricao"
    else:
        cost = {"type": "desconhecido", "text": None}
        reg = "inscricao"
    hosts = bloco.get("hosts") if isinstance(bloco.get("hosts"), list) else []
    org = next((h.get("name") for h in hosts if isinstance(h, dict) and h.get("name")), None)
    title = html.unescape(str(ev.get("name") or meta.get("og:title") or "")).strip()
    bruto_desc = ev.get("description") if isinstance(ev.get("description"), str) else None
    cheia, curta, colapsada = preparar_descricao(bruto_desc or meta.get("og:description"))
    start = to_iso(ev.get("start_at") if isinstance(ev.get("start_at"), str) else None)
    venue = geo.get("address") or None
    rua = geo.get("short_address") or None
    if rua and venue and rua == venue:
        rua = None
    saida = {
        "title": title,
        "start": start,
        "end": to_iso(ev.get("end_at") if isinstance(ev.get("end_at"), str) else None),
        "time_known": bool(start and len(start) > 10),
        "venue": venue,
        "address": rua,
        "city": geo.get("city") or None,
        "format": fmt,
        "cost": cost,
        "registration": reg,
        "url": url,
        "image": ev.get("cover_url") or meta.get("og:image"),
        "organizer": org,
        "description": {"pt": curta} if curta else {},
        "tags": auto_tags(" ".join(filter(None, [title, colapsada or ""]))),
        "status": "confirmado" if start else "a-confirmar",
    }
    if cheia:
        saida["descricao_completa"] = cheia
    return saida


def _completar(base: dict | None, extra: dict | None) -> dict | None:
    if base and extra:
        return fill_empty(base, extra)
    return base or extra


def event_from_page(page: str, url: str, agenda: str = "tech", cidade: dict | None = None) -> dict | None:
    url = clean_url(url)
    meta = meta_tags(page)
    evs = jsonld_events(page)
    base = from_jsonld(evs[0], url, meta, agenda, cidade=cidade) if evs else None
    if agenda == "roles":
        return base
    extra = _completar(from_sympla_next(page, url, meta), from_luma_next(page, url, meta))
    pronto = _completar(base, extra)
    if pronto:
        return pronto
    if meta.get("og:title"):
        # Sem dados estruturados: entra como «a confirmar» e sem data, para revisão no PR.
        cheia, curta, colapsada = preparar_descricao(meta.get("og:description"))
        saida = {
            "title": meta["og:title"], "start": None, "end": None, "time_known": False,
            "venue": None, "address": None, "city": (cidade["nome"] if cidade else NOME_CIDADE), "format": "presencial",
            "cost": {"type": "desconhecido", "text": None}, "registration": "inscricao", "url": url,
            "image": meta.get("og:image"), "organizer": None,
            "description": {"pt": curta} if curta else {},
            "tags": auto_tags(meta["og:title"] + " " + (colapsada or "")),
            "status": "a-confirmar",
        }
        if cheia:
            saida["descricao_completa"] = cheia
        return saida
    return None


def events_from_page(page: str, url: str, agenda: str = "tech", cidade: dict | None = None) -> list[dict]:
    """Uma página pode ter vários Event no JSON-LD (a lista do Luma, por exemplo)."""
    if agenda != "roles":
        lds = jsonld_events(page)
        if len(lds) > 1:
            meta = meta_tags(page)
            return [from_jsonld(ld, url, meta, agenda, cidade=cidade) for ld in lds]
        ev = event_from_page(page, url, agenda, cidade=cidade)
        return [ev] if ev else []
    meta = meta_tags(page)
    saida = []
    for ld in jsonld_events(page):
        saida.append(from_jsonld(ld, url, meta, "roles", cidade=cidade))
    return saida


def refinar_pagina(ev: dict, pagina_url: str, cidade: dict | None = None) -> dict:
    """A lista só aponta o rolê. A página do evento tem o JSON-LD completo."""
    destino = ev.get("url") or ""
    if not str(destino).startswith("https://"):
        return ev
    if chave_url(destino) == chave_url(pagina_url):
        return ev
    try:
        corpo, motivo = ler_permitido(destino)
    except LumaLimite:
        raise
    except Exception:  # noqa: BLE001
        return ev
    if motivo or not corpo:
        return ev
    melhor = event_from_page(corpo, destino, "roles", cidade=cidade)
    if not melhor or not melhor.get("title"):
        return ev
    if ev.get("source"):
        melhor["source"] = ev["source"]
    return fill_empty(melhor, ev)


def event_from_url(url: str, agenda: str = "tech", cidade: dict | None = None) -> dict | None:
    url = clean_url(url)
    return event_from_page(fetch(url), url, agenda, cidade=cidade)


def _e_luma(url: str | None) -> bool:
    return _host(url or "") in {"luma.com", "lu.ma"}


def descricao_jsonld(page: str, url: str = "") -> str | None:
    """Descrição do Event em JSON-LD. Prefere o bloco da própria URL."""
    lista = jsonld_events(page)
    if not lista:
        return None
    chave = chave_url(url)
    escolhido = None
    for ld in lista:
        proprio = ld.get("url") or ""
        if isinstance(proprio, list):
            proprio = proprio[0] if proprio else ""
        if chave and isinstance(proprio, str) and proprio.startswith("http") and chave_url(proprio) == chave:
            escolhido = ld
            break
    if escolhido is None:
        escolhido = lista[0]
    return _como_texto(escolhido.get("description"))


def _tem_descricao_real(ev: dict) -> bool:
    completa = ev.get("descricao_completa")
    if isinstance(completa, str) and completa.strip() and not validar.descricao_luma_generica(completa):
        return True
    desc = ev.get("description") or {}
    if isinstance(desc, dict):
        return any(
            isinstance(valor, str) and valor.strip() and not validar.descricao_luma_generica(valor)
            for valor in desc.values()
        )
    return False


# Páginas de evento da Luma abertas numa rodada. O resto espera a próxima.
MAX_PAGINAS_LUMA = 25
PAUSA_PAGINAS_LUMA = 1


class LumaLimite(Exception):
    """A Luma respondeu 429. Esta rodada para de abrir páginas."""


def _baixar_evento(url: str, agenda: str) -> str | None:
    try:
        if agenda == "roles":
            corpo, motivo = ler_permitido(url)
            return None if motivo else corpo
        return fetch(url)
    except LumaLimite:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code == 429 and _e_luma(url):
            raise LumaLimite() from None
        return None
    except Exception:  # noqa: BLE001
        return None


def enriquecer_descricao_luma(ev: dict, agenda: str = "tech", baixar=None) -> dict:
    """ICS da Luma sem descrição real: abre a página e fica com o JSON-LD.

    Quem chama em lote é `enriquecer_paginas_luma`: só depois dos filtros,
    no máximo 25 páginas, com pausa e parada no 429.
    """
    if not isinstance(ev, dict) or not _e_luma(ev.get("url")):
        return ev
    if _tem_descricao_real(ev):
        return ev
    _aplicar_descricao(ev, None)
    baixar = baixar or (lambda destino: _baixar_evento(destino, agenda))
    try:
        pagina = baixar(ev["url"])
    except LumaLimite:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise LumaLimite() from None
        return ev
    except Exception:  # noqa: BLE001
        return ev
    if not pagina:
        return ev
    _aplicar_descricao(ev, descricao_jsonld(pagina, ev["url"]))
    return ev


def _na_agenda_com_descricao(ev: dict, lista: list[dict]) -> bool:
    for item in lista:
        if _chave_bate(ev, item) and _tem_descricao_real(item):
            return True
    return False


def merece_pagina_luma(
    ev: dict,
    *,
    today: dt.date,
    agenda: str,
    agenda_atual: list[dict],
    outra: list[dict] | None = None,
    bloqueadas: set[str] | None = None,
    cidade: dict | None = None,
) -> bool:
    """True se este VEVENT já passou nos filtros e ainda precisa da página.

    Futuro, cidade configurada, presencial ou híbrido, tema. URL canônica
    que já está na agenda com descrição real não abre de novo.
    """
    if not isinstance(ev, dict) or not _e_luma(ev.get("url")):
        return False
    if ev.get("format") not in {"presencial", "hibrido"}:
        return False
    if not ev.get("title") or not ev.get("start"):
        return False
    if _tem_descricao_real(ev):
        return False
    if chave_url(ev.get("url") or "") in (bloqueadas or set()):
        return False
    end = (ev.get("end") or ev.get("start") or "")[:10]
    try:
        fim = dt.date.fromisoformat(end)
    except ValueError:
        return False
    if fim < today:
        return False
    city = ev.get("city") or ""
    if city and not casa_cidade(city, cidade):
        return False
    if any(_chave_bate(ev, item) for item in (outra or [])):
        return False
    if agenda == "roles":
        if not ev.get("tags"):
            return False
    elif not parece_tech(ev):
        return False
    if _na_agenda_com_descricao(ev, agenda_atual):
        return False
    return True


def enriquecer_paginas_luma(
    eventos: list[dict],
    *,
    today: dt.date,
    agenda: str,
    agenda_atual: list[dict],
    outra: list[dict] | None = None,
    bloqueadas: set[str] | None = None,
    baixar=None,
    pausar=None,
    limite: int = MAX_PAGINAS_LUMA,
    cidade: dict | None = None,
    pausar_primeira: bool = False,
) -> dict:
    """Abre até `limite` páginas. O restante espera a próxima rodada.

    `abertas` conta páginas que voltaram. Um 429 não conta e encerra a
    rodada. A pausa vale entre um pedido e o seguinte.
    """
    grupos: dict[str, list[dict]] = {}
    ordem: list[str] = []
    for ev in eventos:
        if not merece_pagina_luma(
            ev,
            today=today,
            agenda=agenda,
            agenda_atual=agenda_atual,
            outra=outra,
            bloqueadas=bloqueadas,
            cidade=cidade,
        ):
            continue
        chave = chave_url(ev.get("url") or "")
        if not chave:
            continue
        if chave not in grupos:
            grupos[chave] = []
            ordem.append(chave)
        grupos[chave].append(ev)

    if pausar is None:
        pausar = time.sleep
    if baixar is None:
        def baixar(destino, _agenda=agenda):
            return _baixar_evento(destino, _agenda)
    abertas = 0
    parou = False
    for chave in ordem:
        if abertas >= limite:
            break
        if abertas or pausar_primeira:
            pausar(PAUSA_PAGINAS_LUMA)
        primeiro = grupos[chave][0]
        try:
            enriquecer_descricao_luma(primeiro, agenda, baixar)
        except LumaLimite:
            parou = True
            break
        abertas += 1
        texto = primeiro.get("descricao_completa")
        if isinstance(texto, str) and texto.strip():
            for outro in grupos[chave][1:]:
                _aplicar_descricao(outro, texto)
    return {
        "abertas": abertas,
        "adiadas": max(0, len(ordem) - abertas),
        "parou_429": parou,
    }


def linha_paginas_luma(conta: dict) -> str | None:
    """Linha do relatório. None se nenhuma página da Luma entrou na conta."""
    if not conta or (not conta.get("abertas") and not conta.get("adiadas") and not conta.get("parou_429")):
        return None
    linha = f"Páginas da Luma abertas: {conta.get('abertas', 0)}"
    if conta.get("parou_429"):
        linha += " · a Luma respondeu 429; o resto fica para a próxima rodada"
    elif conta.get("adiadas"):
        linha += f" · {conta['adiadas']} ficam para a próxima rodada"
    return linha


# ------------------------------------------------------------------ iCal
def ics_events(text: str, agenda: str = "tech", cidade: dict | None = None) -> list[dict]:
    cid_obj = cidade or validar.CIDADE
    fuso = ZoneInfo(str(cid_obj["timezone"]))
    text = re.sub(r"\r?\n[ \t]", "", text)  # desdobra linhas
    out = []
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        f: dict[str, tuple[dict, str]] = {}
        for line in block.strip().splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            name, *params = k.split(";")
            f[name.upper()] = (dict(p.split("=", 1) for p in params if "=" in p), v)

        def val(k):
            return f.get(k, ({}, None))[1]

        def ics_date(k):
            params, v = f.get(k, ({}, None))
            if not v:
                return None
            if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", v):
                return f"{v[:4]}-{v[4:6]}-{v[6:8]}"
            d = dt.datetime.strptime(v.rstrip("Z"), "%Y%m%dT%H%M%S")
            d = d.replace(tzinfo=dt.timezone.utc) if v.endswith("Z") else d.replace(tzinfo=fuso)
            return d.astimezone(fuso).isoformat()

        def unesc(s):
            return s.replace("\\n", " ").replace("\\,", ",").replace("\\;", ";") if s else s

        summary = unesc(val("SUMMARY")) or ""
        desc = unesc(val("DESCRIPTION"))
        url = val("URL") or (re.search(r"https?://\S+", desc or "") or [None])[0]
        start = ics_date("DTSTART")
        loc = unesc(val("LOCATION"))
        online = bool(loc and re.search(r"https?://|zoom|meet\.google|online|telegram", loc, re.I))
        blob = summary + " " + (desc or "") + " " + (loc or "")
        title_low = _sem_acento(summary)
        blob_low = _sem_acento(blob)
        # Título: sinal forte (Meetup Rolês publica «Telegram» / «Online» / «virtual» no nome).
        if not online and re.search(
            r"\b(webinar|online|telegram|zoom|meet\.google|virtua\w*)\b", title_low
        ):
            online = True
        # Sem LOCATION: só frases de modo virtual na descrição — evita falso positivo
        # quando o texto cita Zoom/WhatsApp de outro país e o encontro é na praia.
        if not online and not (loc and loc.strip()):
            if re.search(
                r"\b(virtual event|evento virtual|encontro virtual|webinar|"
                r"evento online|online event|pr[aá]ticas? virtua\w*)\b",
                blob_low,
            ):
                online = True
        evento = {
            "title": summary, "start": start, "end": ics_date("DTEND"),
            "time_known": bool(start and len(start) > 10),
            "venue": None if online else loc, "address": None, "city": cid_obj["nome"],
            "format": "online" if online else "presencial",
            "cost": {"type": "desconhecido", "text": None}, "registration": "inscricao",
            "url": clean_url(url) if url else None, "image": None, "organizer": None,
            "description": {},
            "tags": auto_tags(blob, agenda=agenda),
            "status": _status_publicado(val("STATUS"), start),
        }
        if agenda == "roles":
            tags, categoria = classificar_roles(blob, titulo=summary)
            evento["tags"] = tags
            if categoria:
                evento["categoria"] = categoria
            evento["cost"] = custo_pelo_texto(blob, evento["cost"])
            if evento["cost"]["type"] == "gratis":
                evento["registration"] = "livre"
            idioma = idioma_de(blob, tags)
            if idioma:
                evento["idioma"] = idioma
            bairro = inferir_bairro(blob, cidade=cid_obj)
            if bairro:
                evento["bairro"] = bairro
        bruto = val("DESCRIPTION")
        if bruto:
            bruto = bruto.replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";")
        _aplicar_descricao(evento, bruto)
        _sem_fim_invertido(evento)
        out.append(evento)
    return out


# -------------------------------------------------------------- WhatsApp
def whatsapp_links(path: Path, since: dt.date | None = None) -> list[str]:
    """Só devolve links de plataformas de eventos. Não guarda autor nem texto."""
    links: list[str] = []
    seen = set()
    current: dt.date | None = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"‎?\[(\d{2})[./](\d{2})[./](\d{2,4}),", line)
        if m:
            d, mo, y = m.groups()
            y = int(y) + (2000 if len(y) == 2 else 0)
            try:
                current = dt.date(y, int(mo), int(d))
            except ValueError:
                current = None
        if since and current and current < since:
            continue
        for u in re.findall(r"https?://\S+", line):
            if EVENT_HOSTS.search(u):
                cu = clean_url(u)
                if cu not in seen:
                    seen.add(cu)
                    links.append(cu)
    return links


# ------------------------------------------------------------------ mescla
RODAPE = (
    "Para descartar um evento, acrescente a URL dele em data/<cidade>/descartados.json "
    "neste mesmo PR, com «fonte», «via», «motivo» e «data»."
)

def key_of(e: dict) -> tuple:
    return (e.get("url") or "").lower(), slug(e.get("title") or ""), (e.get("start") or "")[:10]


def _cidades_config() -> list[dict]:
    cfg = ROOT / "config.json"
    if cfg.exists():
        return validar.cidades_ativas(cfg)
    return list(validar.CIDADES_ATIVAS)


def _variantes_cidade(cidade: dict | None = None, *, incluir_bairros: bool = True) -> tuple[list[str], list[str]]:
    """Devolve (aliases_norm, bairros_norm) da cidade em config.json, sem acento."""
    alvo = cidade or validar.CIDADE
    aliases: list[str] = []
    itens = [alvo.get("nome"), alvo.get("sigla"), *(alvo.get("aliases") or alvo.get("variantes") or [])]
    for item in itens:
        texto = _sem_acento(str(item or "")).strip()
        if texto and texto not in aliases:
            aliases.append(texto)
    bairros: list[str] = []
    if incluir_bairros:
        for item in alvo.get("bairros") or []:
            texto = _sem_acento(str(item or "")).strip()
            if texto and texto not in bairros:
                bairros.append(texto)
    return aliases, bairros


def _termo_casa(termo: str, norm: str, *, borda_estrita: bool = False) -> bool:
    if not termo:
        return False
    if borda_estrita or (" " not in termo and len(termo) <= 3):
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(termo) + r"(?![a-z0-9])", norm))
    return termo in norm


def casa_cidade(city: str | None, cidade: dict | None = None, *, incluir_bairros: bool = True) -> bool:
    """True se o texto casa nome, sigla, aliases (ou bairros) da cidade em config.json."""
    if not city:
        return False
    norm = _sem_acento(city)
    aliases, bairros = _variantes_cidade(cidade, incluir_bairros=incluir_bairros)
    for variante in aliases:
        if _termo_casa(variante, norm, borda_estrita=False):
            return True
    for bairro in bairros:
        if _termo_casa(bairro, norm, borda_estrita=True):
            return True
    return False


def cidade_rio(city: str | None, cidade: dict | None = None) -> bool:
    """True se a cidade casa nome, aliases ou bairros da cidade configurada."""
    return casa_cidade(city, cidade or validar.CIDADE, incluir_bairros=True)


def _palavras_tech() -> list[str]:
    tags = json.loads(TAGS.read_text(encoding="utf-8"))["tags"]
    words: set[str] = set()
    for tid, labels in tags.items():
        words.add(str(tid).lower())
        words.add(str(tid).lower().replace("-", " "))
        if isinstance(labels, dict):
            for lab in labels.values():
                texto = str(lab).strip().lower()
                if texto:
                    words.add(texto)
    return [w for w in words if w]


def _sem_acento(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def parece_tech(ev: dict) -> bool:
    """Há alguma palavra do vocabulário de tags no título ou na descrição.

    «Empreendedor» conta como «empreendedorismo»: um termo de 6+ letras
    vale se for prefixo do outro. Palavras curtas («ia», «web») continuam
    exigindo a palavra inteira, para não casar no meio de outra.
    """
    partes = [ev.get("title") or ""]
    desc = ev.get("description") or {}
    if isinstance(desc, dict):
        partes.extend(str(v) for v in desc.values() if v)
    elif isinstance(desc, str):
        partes.append(desc)
    texto = _sem_acento(" ".join(partes))
    tokens = re.findall(r"[a-z0-9]+", texto)
    for palavra in _palavras_tech():
        w = _sem_acento(palavra)
        if not w:
            continue
        if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", texto):
            return True
        if len(w) >= 6:
            for tok in tokens:
                if len(tok) >= 6 and (tok.startswith(w) or w.startswith(tok)):
                    return True
    return False


def bloco_novo(ev: dict, url: str, agenda: str = "tech", cidade: dict | None = None) -> str:
    cid_obj = cidade or validar.CIDADE
    lugar = " · ".join(p for p in (ev.get("venue"), ev.get("address"), ev.get("city")) if p) or "—"
    fonte = ev.get("source") or urllib.parse.urlsplit(ev.get("url") or url or "").netloc.replace("www.", "") or "—"
    tags = ", ".join(ev.get("tags") or []) or "—"
    linhas = [
        f"### {ev.get('title') or 'Sem título'}",
        "",
        f"- Data: {(ev.get('start') or 'sem data')[:16]}",
        f"- Lugar: {lugar}",
        f"- Fonte: {fonte}",
        f"- Link: {ev.get('url') or url}",
        f"- Tags: {tags}",
    ]
    avisos = []
    if agenda == "roles":
        if not ev.get("categoria"):
            avisos.append("sem categoria")
    elif not parece_tech(ev):
        avisos.append("não parece tech")
    if not casa_cidade(ev.get("city"), cid_obj):
        avisos.append(f"cidade não é {cid_obj['nome']}")
    if avisos:
        linhas.append("- ⚠️ revisar: " + "; ".join(avisos))
    return "\n".join(linhas)


def _urls_do(ev: dict) -> list[str]:
    urls = [str(ev.get("url") or "")]
    for extra in ev.get("urls") or []:
        if isinstance(extra, str):
            urls.append(extra)
    return urls


def _chave_bate(a: dict, b: dict) -> bool:
    chaves_a = {chave_url(u) for u in _urls_do(a)} - {""}
    chaves_b = {chave_url(u) for u in _urls_do(b)} - {""}
    return bool(chaves_a & chaves_b)


def _mesmo_dia_lugar_titulo(a: dict, b: dict) -> bool:
    """Mesmo dia e lugar, e um título normalizado contém o outro."""
    dia_a = (a.get("start") or "")[:10]
    dia_b = (b.get("start") or "")[:10]
    if len(dia_a) != 10 or dia_a != dia_b:
        return False
    if not _frase_contem(norm_titulo(a.get("venue")), norm_titulo(b.get("venue"))):
        return False
    return _frase_contem(norm_titulo(a.get("title")), norm_titulo(b.get("title")))


def _mesmo_evento(new: dict, e: dict, historico: bool) -> bool:
    if _chave_bate(new, e):
        return True
    if historico:
        return False
    _, title, day = key_of(new)
    _, et, ed = key_of(e)
    if et == title and ed == day and day:
        return True
    return _mesmo_dia_lugar_titulo(new, e)


def _dia_iso(valor) -> dt.date | None:
    if not isinstance(valor, str) or len(valor) < 10:
        return None
    try:
        return dt.date.fromisoformat(valor[:10])
    except ValueError:
        return None


def _dia_inicio(ev: dict) -> dt.date | None:
    return _dia_iso(ev.get("start"))


def _dia_fim(ev: dict) -> dt.date | None:
    """Dia em que o evento acaba. Sem fim, vale o dia do começo."""
    inicio = _dia_inicio(ev)
    fim = _dia_iso(ev.get("end"))
    if inicio is None:
        return fim
    if fim is None or fim < inicio:
        return inicio
    return fim


def _mesmo_feed_titulo_lugar(a: dict, b: dict) -> bool:
    """Mesma fonte, título normalizado igual e o mesmo lugar, os dois preenchidos."""
    fonte = a.get("fonte")
    if not isinstance(fonte, str) or not fonte or fonte != b.get("fonte"):
        return False
    titulo_a, titulo_b = norm_titulo(a.get("title")), norm_titulo(b.get("title"))
    if not titulo_a or titulo_a != titulo_b:
        return False
    lugar_a, lugar_b = norm_titulo(a.get("venue")), norm_titulo(b.get("venue"))
    return bool(lugar_a) and lugar_a == lugar_b


def dias_consecutivos(a: dict, b: dict) -> bool:
    """True se um começa no dia seguinte ao fim do outro.

    O mesmo título normalizado, o mesmo lugar e a mesma fonte. Lugar vazio
    não conta: sem isso, rolê sem venue em dias seguidos viraria um só.
    """
    if not _mesmo_feed_titulo_lugar(a, b):
        return False
    a0, a1 = _dia_inicio(a), _dia_fim(a)
    b0, b1 = _dia_inicio(b), _dia_fim(b)
    if None in (a0, a1, b0, b1):
        return False
    if a1 < b0:
        return (b0 - a1).days == 1
    if b1 < a0:
        return (a0 - b1).days == 1
    return False


def _fim_texto(ev: dict) -> str:
    fim = ev.get("end")
    if isinstance(fim, str) and fim:
        return fim
    inicio = ev.get("start")
    return inicio if isinstance(inicio, str) else ""


def _acrescentar_urls(base: dict, extra: dict) -> None:
    """Guarda as URLs de extra sem trocar a URL principal de base."""
    atual = normalizar_url_agendacultural(str(base.get("url") or ""))
    if atual and atual != base.get("url"):
        base["url"] = atual
    chave_atual = chave_url(atual)
    vistos: set[str] = {chave_atual} if chave_atual else set()
    lista: list[str] = []
    for url in [*(base.get("urls") or []), *_urls_do(extra)]:
        if not isinstance(url, str) or not url:
            continue
        limpa = normalizar_url_agendacultural(url)
        chave = chave_url(limpa)
        if not limpa or limpa == atual or (chave and chave in vistos):
            continue
        if chave:
            vistos.add(chave)
        lista.append(limpa)
    if lista:
        base["urls"] = lista
    else:
        base.pop("urls", None)


def _id_no_primeiro_dia(guardado: dict, lista: list) -> str:
    prefixo = str(guardado.get("start") or "")[:10]
    atual = str(guardado.get("id") or "")
    if len(prefixo) == 10 and atual.startswith(prefixo + "-"):
        return atual
    return _id_livre(
        [e for e in lista if e is not guardado],
        str(guardado.get("start") or ""),
        str(guardado.get("title") or ""),
        str(guardado.get("url") or ""),
    )


def _fundir_dias(guardado: dict, outro: dict, lista: list | None = None) -> bool:
    """Junta outro em guardado. Começo e URL ficam no primeiro dia; o fim, no último."""
    ini_g, ini_o = _dia_inicio(guardado), _dia_inicio(outro)
    if ini_g is None or ini_o is None:
        return False
    primeiro, segundo = (outro, guardado) if ini_o < ini_g else (guardado, outro)
    mudou = False
    url_primeiro = normalizar_url_agendacultural(str(primeiro.get("url") or ""))
    if url_primeiro and str(guardado.get("url") or "") != url_primeiro:
        antiga = normalizar_url_agendacultural(str(guardado.get("url") or ""))
        guardado["url"] = url_primeiro
        if antiga and chave_url(antiga) != chave_url(url_primeiro):
            extras = [u for u in (guardado.get("urls") or []) if isinstance(u, str) and u != url_primeiro]
            if antiga not in extras:
                extras.append(antiga)
            guardado["urls"] = extras
        mudou = True
    if primeiro.get("start") and guardado.get("start") != primeiro.get("start"):
        guardado["start"] = primeiro["start"]
        if "time_known" in primeiro:
            guardado["time_known"] = primeiro["time_known"]
        mudou = True
    fim = max(_fim_texto(primeiro), _fim_texto(segundo))
    if fim and guardado.get("end") != fim:
        guardado["end"] = fim
        mudou = True
    if guardado.get("end") and validar.termina_antes(guardado):
        guardado["end"] = None
        mudou = True
    antes = list(guardado.get("urls") or [])
    _acrescentar_urls(guardado, primeiro)
    _acrescentar_urls(guardado, segundo)
    if list(guardado.get("urls") or []) != antes:
        mudou = True
    if lista is not None:
        novo_id = _id_no_primeiro_dia(guardado, lista)
        if novo_id and guardado.get("id") != novo_id:
            guardado["id"] = novo_id
            mudou = True
    if outro is not guardado:
        if _completar_campos(guardado, outro):
            mudou = True
        vistos_antes = list(guardado.get("vistos") or [])
        _unir_vistos(guardado, outro)
        if (guardado.get("vistos") or []) != vistos_antes:
            mudou = True
        hist_antes = list(guardado.get("historico") or [])
        _unir_historico(guardado, outro)
        if (guardado.get("historico") or []) != hist_antes:
            mudou = True
    return mudou


def _sem_encolher_intervalo(existente: dict, novo: dict) -> tuple[dict, bool]:
    """Não deixa um dia avulso desfazer o intervalo já juntado.

    O começo só muda se for o primeiro dia. O fim só muda se for o último
    dia e continuar nesse dia. Devolve o payload e se o fim já foi alongado.
    """
    if not _mesmo_feed_titulo_lugar(existente, novo):
        return novo, False
    e0, e1 = _dia_inicio(existente), _dia_fim(existente)
    n0 = _dia_inicio(novo)
    if None in (e0, e1, n0) or e1 <= e0 or not (e0 <= n0 <= e1):
        return novo, False
    payload = dict(novo)
    mudou = False
    if n0 != e0:
        payload.pop("start", None)
    fim_novo = payload.get("end")
    if n0 == e1 and isinstance(fim_novo, str) and _dia_iso(fim_novo) == e1 and fim_novo != existente.get("end"):
        existente["end"] = fim_novo
        mudou = True
    payload.pop("end", None)
    return payload, mudou


def colapsar_dias_seguidos(eventos: list) -> list:
    """Junta dias seguidos já gravados. Evento que não entra na regra fica."""
    grupos: dict[tuple, list[int]] = {}
    for i, ev in enumerate(eventos):
        if not isinstance(ev, dict) or not _mesmo_feed_titulo_lugar(ev, ev):
            continue
        fonte = ev.get("fonte")
        grupos.setdefault((fonte, norm_titulo(ev.get("title")), norm_titulo(ev.get("venue"))), []).append(i)
    remover: set[int] = set()
    substituir: dict[int, dict] = {}
    for indices in grupos.values():
        if len(indices) < 2:
            continue
        ordenados = sorted(
            indices,
            key=lambda i: (_dia_inicio(eventos[i]) or dt.date.max, str(eventos[i].get("start") or ""), i),
        )
        runs: list[list[int]] = [[ordenados[0]]]
        for i in ordenados[1:]:
            if dias_consecutivos(eventos[runs[-1][-1]], eventos[i]):
                runs[-1].append(i)
            else:
                runs.append([i])
        for run in runs:
            if len(run) < 2:
                continue
            base = json.loads(json.dumps(eventos[run[0]]))
            for i in run[1:]:
                _fundir_dias(base, json.loads(json.dumps(eventos[i])))
            pos = min(run)
            substituir[pos] = base
            remover.update(i for i in run if i != pos)
    saida = []
    for i, ev in enumerate(eventos):
        if i in remover:
            continue
        saida.append(substituir.get(i, ev))
    return saida


def _id_livre(existing: list[dict], start: str, title: str, url: str) -> str:
    base = f"{start[:10]}-{slug(title or 'evento')}"
    usados = {e.get("id") for e in existing}
    if base not in usados:
        return base
    extra = slug(urllib.parse.urlsplit(url or "").path)[:20] or "2"
    cand = f"{base}-{extra}"
    n = 2
    while cand in usados:
        cand = f"{base}-{extra}-{n}"
        n += 1
    return cand


def unicos_por_chave(urls: list[str]) -> list[str]:
    """Uma entrada por URL canônica. Query, ?lang= e /en|/pt-br|/es|/pt não criam outro."""
    out: list[str] = []
    vistos: set[str] = set()
    for url in urls:
        limpa = normalizar_url_agendacultural(url)
        chave = chave_url(limpa)
        if chave in vistos:
            continue
        vistos.add(chave)
        out.append(limpa)
    return out


_NAO_COPIA = {"url", "urls", "fonte", "via", "vistos", "historico", "id", "added"}
_CAMPOS_HISTORICO = ("start", "end", "venue", "status")


def _status_publicado(valor, start: str | None) -> str:
    """STATUS/eventStatus com «cancel» vira cancelado. O resto segue a data."""
    if re.search(r"cancel", str(valor or ""), re.I):
        return "cancelado"
    return "confirmado" if start else "a-confirmar"


def _tirar_descricao_generica(ev: dict) -> bool:
    """Tira o texto padrão do ICS da Luma. Descrição real fica."""
    mudou = False
    desc = ev.get("description")
    if isinstance(desc, dict):
        limpo = {
            k: v for k, v in desc.items()
            if not (isinstance(v, str) and validar.descricao_luma_generica(v))
        }
        if limpo != desc:
            ev["description"] = limpo
            mudou = True
    elif isinstance(desc, str) and validar.descricao_luma_generica(desc):
        ev["description"] = {}
        mudou = True
    completa = ev.get("descricao_completa")
    if isinstance(completa, str) and validar.descricao_luma_generica(completa):
        ev.pop("descricao_completa", None)
        mudou = True
    return mudou


def _completar_campos(base: dict, extra: dict) -> bool:
    """Copia só campo vazio. Não mexe em origem, id nem added.

    Descrição genérica da Luma conta como vazia e pode ser substituída.
    """
    mudou = _tirar_descricao_generica(base)
    _tirar_descricao_generica(extra)
    for k, v in extra.items():
        if k in _NAO_COPIA or v in (None, "", [], {}):
            continue
        if base.get(k) in (None, "", [], {}):
            if k == "end" and base.get("start") and str(v) <= str(base["start"]):
                continue
            base[k] = v
            mudou = True
    return mudou


def _riqueza(ev: dict) -> tuple:
    texto = ev.get("descricao_completa")
    resumo = ev.get("resumo")
    return (
        1 if ev.get("time_known") else 0,
        1 if isinstance(resumo, dict) and any(resumo.values()) else 0,
        len(texto) if isinstance(texto, str) else 0,
    )


def _unir_vistos(base: dict, extra: dict) -> None:
    for item in extra.get("vistos") or []:
        if isinstance(item, dict):
            validar.anexar_visto(
                base,
                str(item.get("fonte") or ""),
                str(item.get("via") or ""),
                str(item.get("data") or ""),
            )


def _unir_historico(base: dict, extra: dict) -> None:
    novos = [h for h in (extra.get("historico") or []) if isinstance(h, dict)]
    if not novos:
        return
    hist = [h for h in (base.get("historico") or []) if isinstance(h, dict)]
    marcas = {
        (h.get("campo"), h.get("antes"), h.get("depois"), h.get("fonte"), h.get("data"))
        for h in hist
    }
    for item in novos:
        marca = (item.get("campo"), item.get("antes"), item.get("depois"), item.get("fonte"), item.get("data"))
        if marca in marcas:
            continue
        marcas.add(marca)
        hist.append(dict(item))
    base["historico"] = hist


def colapsar_agendacultural(eventos: list) -> list:
    """Junta duplicatas já gravadas da Agenda Cultural.

    Presencial, passado e evento de outra fonte ficam na lista.
    """
    saida: list = []
    for ev in eventos:
        if not isinstance(ev, dict):
            saida.append(ev)
            continue
        normalizar_urls_evento(ev)
        par = None
        for i, base in enumerate(saida):
            if isinstance(base, dict) and (
                mesmo_agendacultural(base, ev)
                or (_fonte_agendacultural(base) and _fonte_agendacultural(ev) and _chave_bate(base, ev))
            ):
                par = i
                break
        if par is None:
            saida.append(ev)
            continue
        base = saida[par]
        if _riqueza(ev) > _riqueza(base):
            principal, outro = ev, base
        else:
            principal, outro = base, ev
        _juntar_urls(principal, outro)
        _completar_campos(principal, outro)
        _unir_vistos(principal, outro)
        _unir_historico(principal, outro)
        saida[par] = principal
    return saida


def _herdar_custo_agendacultural(base: dict, novo: dict) -> bool:
    """Completa preço desconhecido quando a ficha nova da mesma fonte já leu o texto."""
    if not _fonte_agendacultural(base):
        return False
    atual = (base.get("cost") or {}).get("type")
    vindo = novo.get("cost") or {}
    if vindo.get("type") == "pago" and atual in (None, "", "desconhecido", "gratis"):
        if base.get("cost") != vindo:
            base["cost"] = {"type": "pago", "text": vindo.get("text")}
            _alinhar_inscricao(base)
            return True
    if vindo.get("type") == "gratis" and atual in (None, "", "desconhecido"):
        if base.get("cost") != vindo:
            base["cost"] = {"type": "gratis", "text": vindo.get("text") or "Grátis"}
            _alinhar_inscricao(base)
            return True
    return False


def _plataforma_oficial(url: str) -> bool:
    """Luma, Meetup, Sympla e os outros hosts que o importador já lê como a página do evento."""
    host = _host(url)
    if host == "lu.ma":
        host = "luma.com"
    return bool(host and EVENT_HOSTS.search(host))


def _vem_da_pagina(evento: dict, novo: dict) -> bool:
    """A mudança veio da mesma URL canônica da plataforma que organiza.

    Correio, WhatsApp e outra plataforma só registram.
    """
    via = novo.get("via") or "manual"
    if via in {"correio", "whatsapp"}:
        return False
    url = str(novo.get("url") or "")
    if not _plataforma_oficial(url):
        return False
    chave = chave_url(url)
    return bool(chave and chave == chave_url(str(evento.get("url") or "")))


def _aplicar_campo(evento: dict, campo: str, depois: str) -> None:
    evento[campo] = depois
    if campo == "start":
        evento["time_known"] = len(depois) > 10


def _anotar_historico(evento: dict, novo: dict, fonte: str, data: str, aplicar: bool) -> bool:
    """Registra diferença de start, end, venue ou status.

    A página oficial grava o valor novo. Correio, WhatsApp e outra plataforma
    ficam no histórico com aplicado=false, para a lista «a revisar».
    """
    if not fonte:
        return False
    hist = evento.get("historico")
    if not isinstance(hist, list):
        hist = []
    mudou = False
    novos = []
    for campo in _CAMPOS_HISTORICO:
        depois = novo.get(campo)
        antes = evento.get(campo)
        if not isinstance(depois, str) or depois == "":
            continue
        if not isinstance(antes, str) or antes == "":
            continue
        if antes == depois:
            continue
        achou = next(
            (
                h for h in hist
                if isinstance(h, dict)
                and h.get("campo") == campo
                and h.get("antes") == antes
                and h.get("depois") == depois
                and h.get("fonte") == fonte
            ),
            None,
        )
        if achou is not None:
            if aplicar and achou.get("aplicado") is not True:
                achou["aplicado"] = True
                _aplicar_campo(evento, campo, depois)
                mudou = True
            continue
        novos.append({
            "campo": campo, "antes": antes, "depois": depois,
            "fonte": fonte, "data": data, "aplicado": aplicar,
        })
        if aplicar:
            _aplicar_campo(evento, campo, depois)
    if novos:
        evento["historico"] = hist + novos
        return True
    return mudou


def _aplicar_origem(evento: dict, novo: dict, data: str) -> bool:
    """Preenche fonte/via se faltarem, anexa vistos e registra historico."""
    mudou = False
    via = novo.get("via") or "manual"
    if via not in validar.VIAS:
        via = "manual"
    fonte = novo.get("fonte")
    if not fonte:
        resolvida, conhecido = validar.resolver(novo.get("source"), novo.get("url"))
        fonte = validar.canalizar(resolvida, via, conhecido)
    if not evento.get("fonte"):
        evento["fonte"] = fonte
        mudou = True
    if not evento.get("via"):
        evento["via"] = via
        mudou = True
    if validar.anexar_visto(evento, str(fonte), str(via), data):
        mudou = True
    if _anotar_historico(evento, novo, str(fonte), data, _vem_da_pagina(evento, novo)):
        mudou = True
    return mudou


def _id_da_entrada(fonte: dict) -> str:
    """Id do calendário. Sem id no JSON, não usa o domínio solto da URL."""
    ident = fonte.get("id")
    if isinstance(ident, str) and validar.ID_FONTE.fullmatch(ident):
        return ident
    resolvida, conhecido = validar.resolver(fonte.get("nome"), fonte.get("url"))
    if conhecido:
        return resolvida
    base = slug(str(fonte.get("nome") or ""))
    if base and validar.ID_FONTE.fullmatch(base):
        return base
    return resolvida


def _marcar_fonte(ev: dict, fonte: dict) -> dict:
    """Feed: source continua o nome (compatível) e fonte/via apontam o calendário."""
    ev["source"] = fonte.get("nome") or ev.get("source")
    ev["fonte"] = _id_da_entrada(fonte)
    ev["via"] = "feed"
    return ev


def chaves_bloqueadas(descartadas: set[str] | None) -> set[str]:
    """Descartados também batem se a URL só muda o idioma."""
    return {chave_url(item) for item in (descartadas or set()) if chave_url(item)}


def merge(existing: list[dict], new: dict, today: dt.date, descartadas: set[str] | None = None, historico: bool = False, agenda: str = "tech", outra: list[dict] | None = None, cidade: dict | None = None) -> str:
    """Devolve 'novo', 'completado', 'igual', 'online' ou o motivo de ter ficado de fora.

    Com historico=True, evento passado e evento de outra cidade entram.
    Formato online nunca entra. Não há corte por idade (nem de 3 meses).
    Campo preenchido só muda se a mesma URL da plataforma (Luma, Meetup,
    Sympla e os outros hosts oficiais) trouxer start, end, venue ou status
    novo: o valor entra e o «historico» guarda o anterior. Correio, WhatsApp
    e outra plataforma só registram, com aplicado=false. «vistos» ganha a
    fonte+via desta rodada, sem repetir o par. `outra` é a lista da outra
    agenda: a mesma URL normalizada não entra de novo. Evento cancelado
    continua na lista. Dias seguidos da mesma fonte, com o mesmo título
    normalizado e o mesmo lugar, entram no evento do primeiro dia: o fim
    vai até o último dia e a URL nova fica em «urls». URL que já está em
    «urls» não cria outro evento, nem encolhe o intervalo.
    """
    cid_obj = cidade or validar.CIDADE
    if descartadas is None:
        descartadas = validar.chaves_descartadas(ROOT / "data" / cid_obj["id"] / "descartados.json")
    bloqueadas = chaves_bloqueadas(descartadas)
    new = dict(new)
    normalizar_urls_evento(new)
    if not new.get("title"):
        return "sem título"
    if chave_url(new.get("url") or "") in bloqueadas:
        return "descartado"
    if new.get("format") == "online":
        return "online"
    start = new.get("start")
    if not start:
        return "sem data na página (adicione à mão)"
    _sem_fim_invertido(new)
    end = (new.get("end") or start)[:10]
    try:
        fim = dt.date.fromisoformat(end)
    except ValueError:
        fim = dt.date.fromisoformat(start[:10])
    if not historico and fim < today:
        return "passado"
    for e in existing:
        if agenda in ("roles", "blocos") and mesmo_role(new, e):
            mudou = _juntar_urls(e, new)
            mudou = _completar_campos(e, new) or mudou
            if agenda == "roles":
                mudou = aplicar_agendacultural(e) or mudou
                mudou = _herdar_custo_agendacultural(e, new) or mudou
            mudou = _aplicar_origem(e, new, today.isoformat()) or mudou
            if agenda == "roles":
                mudou = aplicar_tamanho_recinto(e, cid_obj) or mudou
            return "completado" if mudou else "igual"
        if agenda == "roles" and mesmo_agendacultural(new, e):
            mudou = _juntar_urls(e, new)
            mudou = _completar_campos(e, new) or mudou
            mudou = aplicar_agendacultural(e) or mudou
            mudou = _herdar_custo_agendacultural(e, new) or mudou
            mudou = _aplicar_origem(e, new, today.isoformat()) or mudou
            mudou = aplicar_tamanho_recinto(e, cid_obj) or mudou
            return "completado" if mudou else "igual"
        if agenda == "roles" and mesmo_show_internacional(new, e):
            mudou = _juntar_urls(e, new)
            mudou = _completar_campos(e, new) or mudou
            mudou = _aplicar_origem(e, new, today.isoformat()) or mudou
            mudou = aplicar_tamanho_recinto(e, cid_obj) or mudou
            return "completado" if mudou else "igual"
        if _mesmo_evento(new, e, historico):
            payload, alongou = _sem_encolher_intervalo(e, new)
            mudou = normalizar_urls_evento(e) or alongou
            if payload.get("urls"):
                mudou = _juntar_urls(e, {"url": e.get("url"), "urls": payload.get("urls")}) or mudou
            mudou = _completar_campos(e, payload) or mudou
            mudou = aplicar_agendacultural(e) or mudou
            mudou = _herdar_custo_agendacultural(e, payload) or mudou
            mudou = _aplicar_origem(e, payload, today.isoformat()) or mudou
            if agenda == "roles":
                mudou = aplicar_tamanho_recinto(e, cid_obj) or mudou
            return "completado" if mudou else "igual"
        if dias_consecutivos(new, e):
            mudou = _fundir_dias(e, new, existing)
            payload = dict(new)
            payload.pop("start", None)
            payload.pop("end", None)
            mudou = _aplicar_origem(e, payload, today.isoformat()) or mudou
            if agenda == "roles":
                mudou = aplicar_tamanho_recinto(e, cid_obj) or mudou
            return "completado" if mudou else "igual"

    if any(_chave_bate(new, item) for item in (outra or [])):
        return "já na outra agenda"
    # Blocos: mesmo título+hora+lugar na Tech/Rolês (ensaios etc.) não entram de novo.
    if agenda == "blocos" and any(mesmo_role(new, item) for item in (outra or [])):
        return "já na outra agenda"
    if agenda == "blocos" and riotur_blocos.e_nao_bloco(
        str(new.get("title") or ""),
        str(new.get("venue") or new.get("address") or ""),
    ):
        return "não é bloco (ensaio/Sapucaí)"
    if not historico and (new.get("city") or "") and not casa_cidade(new.get("city"), cid_obj):
        return "fora do Rio" if cid_obj["id"] == "rio" else f"fora de {cid_obj['sigla']}"
    new = dict(new)
    _tirar_descricao_generica(new)
    if isinstance(new.get("vistos"), list):
        new["vistos"] = [dict(v) if isinstance(v, dict) else v for v in new["vistos"]]
    new["city"] = new.get("city") or cid_obj["nome"]
    if new.get("end") and str(new["end"])[:10] < start[:10]:
        new["end"] = None

    new["id"] = _id_livre(existing, start, new["title"], new.get("url") or "")
    new["source"] = new.get("source") or urllib.parse.urlsplit(new.get("url") or "").netloc.replace("www.", "")
    new["added"] = today.isoformat()
    _aplicar_origem(new, new, new["added"])
    if agenda == "roles":
        aplicar_tamanho_recinto(new, cid_obj)
    existing.append(new)
    return "novo"


def agenda_e_categoria(corpo: str) -> tuple[str, str | None]:
    """Lê a issue «Sugerir um evento»: Agenda e Categoria."""
    campos: dict[str, str] = {}
    for achou in re.finditer(r"###\s*([^\n]+)\n+([^\n]+)", corpo or ""):
        campos[_sem_acento(achou.group(1)).strip()] = achou.group(2).strip()
    agenda_txt = _sem_acento(campos.get("agenda", ""))
    if re.search(r"\bbloc", agenda_txt):
        agenda = "blocos"
    elif re.search(r"\brol", agenda_txt) or "social" in agenda_txt:
        agenda = "roles"
    else:
        agenda = "tech"
    cat_txt = _sem_acento(campos.get("categoria", ""))
    mapa = {
        "festas": "festas",
        "musica ao vivo": "shows",
        "cinema especial": "cinema",
        "comunidades": "comunidades",
        "cultura": "cultura",
        "ao ar livre": "ao-ar-livre",
    }
    categoria = None
    for chave, valor in mapa.items():
        if chave in cat_txt and cat_txt not in {"nenhuma", "-", "—"}:
            categoria = valor
            break
    return agenda, categoria


def _hay_recinto(texto: str | None) -> str:
    """Texto sem acento, só letras/números, com espaços nas bordas."""
    limpo = re.sub(r"[^a-z0-9]+", " ", _sem_acento(texto or "")).strip()
    return f" {limpo} " if limpo else ""


CATEGORIAS_TAMANHO = ("shows", "festas")
_RE_PRAIA_COPACABANA = re.compile(r"reveillon|palco rio|natal em copacabana|show")
_RE_EMBARCADO = re.compile(r"\b(boat|barco|a bordo)\b")


def _texto_sem_acento(*partes: object) -> str:
    return " ".join(_sem_acento(str(p)) for p in partes if isinstance(p, str) and p.strip())


def _casa_recinto(recintos: dict, texto: str) -> tuple[int, str] | None:
    hay = _hay_recinto(texto)
    if not hay:
        return None
    melhor: tuple[int, str] | None = None
    melhor_len = 0
    for nome, cap in recintos.items():
        if not isinstance(cap, int) or isinstance(cap, bool) or cap <= 0:
            continue
        chave = re.sub(r"[^a-z0-9]+", " ", _sem_acento(str(nome))).strip()
        if chave and f" {chave} " in hay and len(chave) > melhor_len:
            melhor = (cap, chave)
            melhor_len = len(chave)
    return melhor


def capacidade_do_recinto(ev: dict, cidade: dict | None = None) -> int | None:
    """Capacidade aproximada do recinto, ou None se o rolê não se aplica.

    Só shows e festas, e não os de Meetup. Procura em venue + address; o título
    só vale se os dois estão vazios. Praia de Copacabana exige réveillon, Palco
    Rio, Natal em Copacabana ou show. Boat/barco/a bordo nunca contam.
    """
    cid = cidade if isinstance(cidade, dict) else validar.CIDADE
    recintos = cid.get("recintos") if isinstance(cid, dict) else None
    if not isinstance(recintos, dict) or not recintos:
        return None
    if ev.get("categoria") not in CATEGORIAS_TAMANHO:
        return None
    if str(ev.get("fonte") or "").startswith("meetup:"):
        return None
    local = _texto_sem_acento(ev.get("venue"), ev.get("address"))
    if not local.strip():
        local = _texto_sem_acento(ev.get("title"))
    achou = _casa_recinto(recintos, local)
    if achou is None:
        return None
    cap, chave = achou
    completo = _texto_sem_acento(ev.get("title"), ev.get("venue"), ev.get("address"))
    if _RE_EMBARCADO.search(completo):
        return None
    if chave == "praia de copacabana" and not _RE_PRAIA_COPACABANA.search(completo):
        return None
    return cap


def tag_tamanho(capacidade: int | None) -> str | None:
    """massivo (≥20000), grande (≥5000), medio (≥1000), intimo (<1000) ou None."""
    if not isinstance(capacidade, int) or isinstance(capacidade, bool) or capacidade <= 0:
        return None
    if capacidade >= CAPACIDADE_MASSIVO:
        return "massivo"
    if capacidade >= CAPACIDADE_GRANDE:
        return "grande"
    if capacidade >= CAPACIDADE_MEDIO:
        return "medio"
    return "intimo"


def aplicar_tamanho_recinto(ev: dict, cidade: dict | None = None) -> bool:
    """Grava capacidade e a tag de tamanho (4 níveis), ou tira as duas se não se aplica. Idempotente."""
    if not isinstance(ev, dict):
        return False
    cap = capacidade_do_recinto(ev, cidade)
    mudou = False
    tags = [t for t in (ev.get("tags") or []) if isinstance(t, str)]
    sem_tamanho = [t for t in tags if t not in TAGS_TAMANHO]
    if cap is None:
        if "capacidade" in ev:
            del ev["capacidade"]
            mudou = True
        if sem_tamanho != tags:
            ev["tags"] = sem_tamanho
            mudou = True
        return mudou
    if ev.get("capacidade") != cap:
        ev["capacidade"] = cap
        mudou = True
    desejada = tag_tamanho(cap)
    novas = sem_tamanho[:5] + [desejada] if desejada and len(sem_tamanho) >= 6 else sem_tamanho + ([desejada] if desejada else [])
    if novas != tags:
        ev["tags"] = novas
        mudou = True
    return mudou


def aplicar_tipo_evento(ev: dict) -> bool:
    """Põe stand-up ou teatro num rolê já gravado quando o título pede. Idempotente.

    Mesma regra de classificar_roles, só pelo título. Stand-up tira «shows»
    (não é música ao vivo) e a categoria vira cultura.
    """
    if not isinstance(ev, dict):
        return False
    tags = [t for t in (ev.get("tags") or []) if isinstance(t, str)]
    if "stand-up" in tags or "teatro" in tags:
        return False
    titulo = ev.get("title")
    if not isinstance(titulo, str) or not titulo.strip():
        return False
    achadas, _cat = classificar_roles(titulo, titulo=titulo)
    alvo = next((t for t in ("stand-up", "teatro") if t in achadas), None)
    if alvo is None:
        return False
    if alvo == "teatro" and ev.get("categoria") in CATEGORIAS_TAMANHO:
        return False
    resto = [t for t in tags if not (alvo == "stand-up" and t == "shows")]
    ev["tags"] = ([alvo] + resto)[:6]
    ev["categoria"] = "cultura"
    return True


# Tipo visível no card. Mesma regra de tipoDoEvento() em index.html.
TIPOS_EVENTO = ("show", "festa", "festival", "stand-up", "teatro", "esporte", "feira", "exposicao", "encontro")


def tipo_evento(ev: dict) -> str | None:
    """Subtipo principal do rolê, derivado de tags e categoria. None se não houver."""
    tags = {t for t in (ev.get("tags") or []) if isinstance(t, str)}
    categoria = ev.get("categoria")
    if "stand-up" in tags:
        return "stand-up"
    if "teatro" in tags:
        return "teatro"
    if tags & {"festival-musica", "festivais"}:
        return "festival"
    if tags & {"exposicoes", "arte"}:
        return "exposicao"
    if "gastronomia" in tags:
        return "feira"
    if categoria == "shows":
        return "show"
    if categoria == "festas":
        return "festa"
    if categoria == "ao-ar-livre":
        return "esporte"
    if categoria in ("comunidades", "cultura"):
        return "encontro"
    return None


def _aplicar_regras_titulo(ev: dict, fonte: dict) -> bool:
    """«regras_titulo» da fonte: palavra no título manda a categoria (e a tag).

    Vale também quando a classificação geral não achou nada. Stand-up e teatro
    ficam como estão: «show de comédia» não é música ao vivo.
    """
    titulo = _sem_acento(str(ev.get("title") or ""))
    tags = [t for t in (ev.get("tags") or []) if isinstance(t, str)]
    if not titulo or "stand-up" in tags or "teatro" in tags:
        return False
    for regra in fonte.get("regras_titulo") or []:
        if not isinstance(regra, dict) or not regra.get("categoria") or not regra.get("padrao"):
            continue
        if not re.search(_sem_acento(str(regra["padrao"])), titulo):
            continue
        mudou = ev.get("categoria") != regra["categoria"]
        ev["categoria"] = regra["categoria"]
        tag = regra.get("tag")
        if tag and tag not in tags:
            ev["tags"] = ([tag] + tags)[:6]
            mudou = True
        return mudou
    return False


# Só as fontes Grátis. Concerto no título não cai na exclusão de Natal.
_FONTES_GRATIS_POR_TITULO = frozenset({
    "agendacultural:gratuitos",
    "agendacultural:sp-gratuitos",
})
_RE_CONCERTO_NO_TITULO = re.compile(r"\b(?:concertos?|orquestras?|oratorio)\b")


def _titulo_e_concerto_fora_de_shopping(ev: dict) -> bool:
    """Concerto, oratório ou orquestra no título, e o rolê não é em shopping."""
    titulo = _sem_acento(str(ev.get("title") or ""))
    if not _RE_CONCERTO_NO_TITULO.search(titulo):
        return False
    return "shopping" not in _sem_acento(_texto_do_evento(ev))


def aplicar_padrao(ev: dict, fonte: dict | None, categoria_hint: str | None = None) -> bool:
    """Completa categoria/tags da fonte ou da issue. False se o rolê não tem tag.

    «categoria_padrao» da fonte só entra se nenhuma regra casou. Natal em
    shopping, bazar, tour turístico, helicóptero e cantata continuam de fora.
    Nas fontes Grátis (Rio e SP), concerto, oratório ou orquestra no título
    entra mesmo com Natal ou cantata no texto, salvo quando é em shopping.
    """
    fonte = fonte or {}
    if fora_do_tema_roles(_texto_do_evento(ev)) and not (
        fonte.get("id") in _FONTES_GRATIS_POR_TITULO and _titulo_e_concerto_fora_de_shopping(ev)
    ):
        return False
    _aplicar_regras_titulo(ev, fonte)
    if not ev.get("tags") and fonte.get("tags"):
        ev["tags"] = list(fonte["tags"])[:6]
    if not ev.get("categoria"):
        ev["categoria"] = fonte.get("categoria") or fonte.get("categoria_padrao") or categoria_hint
    if ev.get("categoria") and not ev.get("tags"):
        tag = CATEGORIA_TAG.get(ev["categoria"])
        if tag:
            ev["tags"] = [tag]
    if fonte.get("idioma") and not ev.get("idioma"):
        ev["idioma"] = fonte["idioma"]
    return bool(ev.get("tags"))


def ler_permitido(url: str) -> tuple[str | None, str | None]:
    """Baixa a URL se o robots.txt deixar. Devolve (corpo, motivo)."""
    if any(_host(url) == h or _host(url).endswith("." + h) for h in HOSTS_BLOQUEADOS):
        return None, "fonte bloqueada (manual ou rede fechada)"
    partes = urllib.parse.urlsplit(url)
    robots_url = urllib.parse.urlunsplit((partes.scheme or "https", partes.netloc, "/robots.txt", "", ""))
    try:
        robots = fetch(robots_url)
    except LumaLimite:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code == 429 and _e_luma(url):
            raise LumaLimite() from None
        if exc.code != 404:
            return None, f"robots.txt respondeu {exc.code}"
        robots = ""
    except Exception as exc:  # noqa: BLE001
        return None, f"robots.txt falhou: {exc.__class__.__name__}"
    ok, motivo = robots_permite(robots, partes.path or "/")
    if not ok:
        return None, motivo
    try:
        return fetch(url), None
    except LumaLimite:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code == 429 and _e_luma(url):
            raise LumaLimite() from None
        return None, f"erro ao abrir: {exc.__class__.__name__}"
    except Exception as exc:  # noqa: BLE001
        return None, f"erro ao abrir: {exc.__class__.__name__}"


# ------------------------------------------------------------ artigo_agenda
# Lista editorial de turnês: «artista: datas» (ou «datas: artista») e um
# parágrafo com cidade e recinto. Só entra fonte com tipo «artigo_agenda»,
# depois de conferir robots.txt e termos ao cadastrar. Só se guardam fatos
# (artista, datas, recinto, cidade, link de ingresso); o texto do artigo não.

FREQUENCIA_SEMANAL_DIA = 0  # segunda-feira (date.weekday())

_MESES_PT = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6,
    "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
}
_RE_MESES = "|".join(_MESES_PT)
_RE_LISTA_DATAS = re.compile(r"\d{1,2}(?:/\d{1,2})?(?:\s*(?:,|\be\b|\ba\b)\s*\d{1,2}(?:/\d{1,2})?)*")
_RE_CIDADE_RIO = re.compile(
    r"(?<![a-z])(?<!in )rio(?: de janeiro)?(?![a-z])"
    r"(?! (?:grande|branco|preto|claro|das ostras|verde|negro|bonito))"
)
_RE_CIDADE_SP = re.compile(r"(?<![a-z])(?<!de )(?<!sala )sao paulo(?![a-z])")
_CIDADES_FORA = (
    "curitiba", "belo horizonte", "brasilia", "porto alegre", "florianopolis", "salvador",
    "recife", "fortaleza", "goiania", "campinas", "ribeirao preto", "manaus", "belem",
    "limeira", "valinhos", "itu", "vila velha", "balneario camboriu", "cariacica",
    "niteroi", "barueri", "jundiai", "sorocaba", "maceio", "joao pessoa",
    "campo grande", "cuiaba", "uberlandia", "londrina", "joinville", "teresina",
    "sao luis", "aracaju", "olinda", "foz do iguacu",
)
_RE_CIDADES_FORA = re.compile(r"(?<![a-z])(" + "|".join(sorted(_CIDADES_FORA, key=len, reverse=True)) + r")(?![a-z])")
_RE_NOME_PROPRIO = re.compile(
    r"[A-ZÀ-Ú0-9][^\s,;:().]*(?:\s+(?:(?:de|da|do|dos|das|e|n’|n')\s+)?[A-ZÀ-Ú0-9][^\s,;:().]*)*"
)
_ARTIGOS_INICIAIS = {"O", "A", "Os", "As", "No", "Na", "Em", "Para", "Pelo", "Pela", "Ao", "Um", "Uma"}
_NAO_E_RECINTO = (
    "ticketmaster", "eventim", "ingresse", "sympla", "ticket", "livepass", "uhuu", "fever",
    "brasil", "billboard", "turne", "tour", "abertura", "rio de janeiro", "sao paulo",
    "portoes", "ingressos", "vendas", "realizacao", "fastix", "bilheteria", "blueticket",
    "ticketsforfun", "ticket360", "plataforma", "site", "producao", "organizacao",
)
_HOSTS_INGRESSO = (
    "ticketmaster.com.br", "eventim.com.br", "ingresse.com", "sympla.com.br", "ticketsforfun.com.br",
    "ticket360.com.br", "uhuu.com", "bilheteriadigital.com", "ingressorapido.com.br",
    "fastix.com.br", "blueticket.com.br", "clubedoingresso.com", "livepass.com.br",
    "ingressomais.com.br", "ingressos.ticketbolt.com.br", "passline.com",
)
_RE_FESTIVAL_ARTIGO = re.compile(
    r"\b(?:festival|lollapalooza|the town|primavera sound|tomorrowland|rock in rio|"
    r"best of blues|laroc|knotfest|so track boa)\b"
)


def _norm_alinhado(texto: str) -> str:
    """Minúsculas e sem acento, com o mesmo tamanho do texto (posições batem)."""
    saida = []
    for c in texto:
        n = _sem_acento(c)
        saida.append(n if len(n) == 1 else " ")
    return "".join(saida)


def _texto_e_links(fragmento: str) -> tuple[str, list[dict]]:
    """HTML de um bloco em texto plano e os links com a posição no texto."""
    partes: list[str] = []
    links: list[dict] = []
    pos = 0
    aberto: tuple[str, int] | None = None
    for tok in re.split(r"(<[^>]+>)", fragmento):
        if not tok:
            continue
        if tok.startswith("<"):
            achou = re.match(r"<a\b[^>]*?\bhref\s*=\s*[\"']([^\"']+)[\"']", tok, re.I)
            if achou:
                aberto = (html.unescape(achou.group(1)), pos)
            elif re.match(r"</a\s*>", tok, re.I) and aberto:
                links.append({"href": aberto[0], "ini": aberto[1], "fim": pos})
                aberto = None
            elif re.match(r"<br\b", tok, re.I):
                partes.append(" ")
                pos += 1
            continue
        texto = re.sub(r"\s+", " ", html.unescape(tok).replace("\xa0", " "))
        partes.append(texto)
        pos += len(texto)
    return "".join(partes), links


def _mes_da_secao(texto: str) -> int | None:
    chave = re.sub(r"[^a-z]+", " ", _sem_acento(texto)).strip()
    return _MESES_PT.get(chave)


def _data_em(ano: int, mes: int, dia: int, depois_de: dt.date | None) -> dt.date | None:
    """Data válida. Se cairia antes da anterior da lista, é do ano seguinte (dez → jan)."""
    base = depois_de.year if depois_de else ano
    try:
        d = dt.date(base, mes, dia)
        if depois_de and d < depois_de:
            d = dt.date(base + 1, mes, dia)
    except ValueError:
        return None
    return d


def _datas_do_titulo(texto: str, mes_padrao: int | None, ano: int) -> list[dt.date]:
    """«3, 6 e 9/1», «1 a 8/11», «30/4, 1 e 2/5». Mês sem barra vem do próximo com barra."""
    itens: list[dict] = []
    for tok in re.findall(r"\d{1,2}(?:/\d{1,2})?|,|\be\b|\ba\b", texto):
        if tok[0].isdigit():
            dia, _, mes = tok.partition("/")
            itens.append({"dia": int(dia), "mes": int(mes) if mes else None, "ate": False})
        elif tok == "a" and itens:
            itens[-1]["ate"] = True
    seguinte = None
    for item in reversed(itens):
        item["mes"] = item["mes"] or seguinte or mes_padrao
        seguinte = item["mes"]
    if not itens or any(not i["mes"] or not 1 <= i["mes"] <= 12 for i in itens):
        return []
    datas: list[dt.date] = []
    i = 0
    while i < len(itens):
        atual = itens[i]
        ini = _data_em(ano, atual["mes"], atual["dia"], datas[-1] if datas else None)
        if ini is None:
            return []
        if atual["ate"] and i + 1 < len(itens):
            fim = _data_em(ano, itens[i + 1]["mes"], itens[i + 1]["dia"], ini)
            if fim is None or (fim - ini).days > 60:
                return []
            datas.extend(ini + dt.timedelta(days=n) for n in range((fim - ini).days + 1))
            i += 2
        else:
            datas.append(ini)
            i += 1
    return sorted(set(datas))


def _separar_titulo(texto: str, mes_padrao: int | None, ano: int) -> tuple[str, list[dt.date]] | None:
    """«Artista: datas» ou «datas: Artista». None se o h3 não é um item da lista."""
    texto = " ".join(texto.split())
    if ": " not in texto:
        return None
    esq, dir_ = texto.split(": ", 1)
    ini, fim = texto.rsplit(": ", 1)
    for artista, datas_txt in ((dir_, esq), (ini, fim)):
        datas_txt = datas_txt.strip()
        if artista.strip() and _RE_LISTA_DATAS.fullmatch(datas_txt):
            datas = _datas_do_titulo(datas_txt, mes_padrao, ano)
            if datas:
                return artista.strip(), datas
    return None


def _ano_do_artigo(corpo: str, url: str, hoje: dt.date) -> int:
    achou = re.search(r"(20\d{2})/?(?:[?#].*)?$", urllib.parse.urlsplit(url).path)
    if achou:
        return int(achou.group(1))
    h1 = re.search(r"<h1\b[^>]*>(.*?)</h1>", corpo, re.S | re.I)
    achou = re.search(r"\b(20\d{2})\b", _texto_e_links(h1.group(1))[0]) if h1 else None
    return int(achou.group(1)) if achou else hoje.year


def _itens_do_artigo(corpo: str, ano: int) -> list[dict]:
    """Cada h3 «artista: datas» e os parágrafos até o próximo título."""
    itens: list[dict] = []
    atual: dict | None = None
    mes: int | None = None
    for m in re.finditer(r"<(h[1-6]|p)\b([^>]*)>(.*?)</\1>", corpo, re.S | re.I):
        tag = m.group(1).lower()
        texto, links = _texto_e_links(m.group(3))
        texto_norm = _sem_acento(texto)
        if tag == "p":
            limpo = texto.strip()
            if atual is None or "caption" in m.group(2).lower() or not limpo or limpo[0] in "+[":
                continue
            atual["pars"].append((limpo, links))
            continue
        if (tag == "h6" and texto_norm.startswith("compartilhar")) or (
            tag == "h2" and "ultimas noticias" in texto_norm
        ):
            break
        atual = None
        if tag == "h2":
            mes = _mes_da_secao(texto) or mes
        elif tag == "h3":
            achou = _separar_titulo(texto, mes, ano)
            if achou:
                atual = {"artista": achou[0], "datas": achou[1], "pars": []}
                itens.append(atual)
    return itens


def _juntar_paragrafos(pars: list[tuple[str, list[dict]]]) -> tuple[str, list[dict]]:
    """Junta os parágrafos com « ; » (que também separa as frases na atribuição)."""
    partes: list[str] = []
    links: list[dict] = []
    deslocamento = 0
    for texto, ls in pars:
        for link in ls:
            links.append({**link, "ini": link["ini"] + deslocamento, "fim": link["fim"] + deslocamento})
        partes.append(texto)
        deslocamento += len(texto) + 3
    return " ; ".join(partes), links


def _achar_recintos(recintos: dict, norm: str) -> list[tuple[int, int, str]]:
    """Recintos de config.json citados no texto: (ini, fim, chave). O mais longo ganha."""
    achados: list[tuple[int, int, str]] = []
    for nome in recintos:
        chave = re.sub(r"[^a-z0-9]+", " ", _sem_acento(str(nome))).strip()
        if not chave:
            continue
        padrao = r"(?<![a-z0-9])" + r"[^a-z0-9]+".join(re.escape(p) for p in chave.split()) + r"(?![a-z0-9])"
        achados.extend((m.start(), m.end(), chave) for m in re.finditer(padrao, norm))
    achados.sort(key=lambda a: (a[0], -(a[1] - a[0])))
    saida: list[tuple[int, int, str]] = []
    for a in achados:
        if saida and a[0] < saida[-1][1]:
            continue
        saida.append(a)
    return saida


def _mencoes_cidades(norm: str, cidades: dict[str, dict]) -> list[tuple[int, int, str]]:
    """Cidades citadas, em ordem: «rio», «sp» ou «x:nome» (outra cidade).

    Sem nenhuma cidade no texto, o recinto de config.json decide Rio ou SP.
    """
    achadas = [(m.start(), m.end(), "rio") for m in _RE_CIDADE_RIO.finditer(norm)]
    achadas += [(m.start(), m.end(), "sp") for m in _RE_CIDADE_SP.finditer(norm)]
    achadas += [(m.start(), m.end(), "x:" + m.group(1)) for m in _RE_CIDADES_FORA.finditer(norm)]
    if not achadas:
        for cid in ("rio", "sp"):
            recintos = (cidades.get(cid) or {}).get("recintos") or {}
            achadas += [(i, j, cid) for i, j, _ in _achar_recintos(recintos, norm)]
    achadas.sort()
    return achadas


def _mencoes_datas(norm: str) -> list[tuple[int, int, int, int | None]]:
    """Datas citadas no parágrafo: (ini, fim, dia, mês ou None)."""
    achadas: list[tuple[int, int, int, int | None]] = []
    for m in re.finditer(
        rf"(?<![\d/])(\d{{1,2}}(?:\s*(?:,|\be\b)\s*\d{{1,2}})*)\s+de\s+({_RE_MESES})\b", norm
    ):
        mes = _MESES_PT[m.group(2)]
        for n in re.finditer(r"\d{1,2}", m.group(1)):
            achadas.append((m.start(1) + n.start(), m.start(1) + n.end(), int(n.group()), mes))
    for m in re.finditer(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", norm):
        achadas.append((m.start(), m.end(), int(m.group(1)), int(m.group(2))))
    for m in re.finditer(r"\bdia\s+(\d{1,2})\b(?!\s*(?:de\b|/))", norm):
        achadas.append((m.start(1), m.end(1), int(m.group(1)), None))
    return achadas


def _atribuir_cidades(
    texto: str, norm: str, datas: list[dt.date], mencoes: list[tuple[int, int, str]]
) -> dict[str, list[dt.date]]:
    """Datas por cidade (só «rio» e «sp»). Vazio quando o texto não deixa claro."""
    ordem: list[str] = []
    for _, _, chave in mencoes:
        if chave not in ordem:
            ordem.append(chave)
    if not ordem:
        return {}
    if len(ordem) == 1:
        return {ordem[0]: list(datas)} if ordem[0] in ("rio", "sp") else {}
    barreiras = [
        m.start()
        for m in re.finditer(r";|(?<=[a-zà-ú0-9)]{3})\.\s+(?=[A-ZÀ-Ú“\"])", texto)
    ]
    citadas = _mencoes_datas(norm)
    por_data: dict[dt.date, str] = {}
    for d in datas:
        melhor: tuple[int, str] | None = None
        for di, dj, dia, mes in citadas:
            if dia != d.day or (mes is not None and mes != d.month):
                continue
            for ci, cj, chave in mencoes:
                if ci >= dj:
                    ini, fim = dj, ci
                elif cj <= di:
                    ini, fim = cj, di
                else:
                    continue
                if fim - ini > 45 or any(ini <= b < fim for b in barreiras):
                    continue
                if melhor is None or fim - ini < melhor[0]:
                    melhor = (fim - ini, chave)
        if melhor:
            por_data[d] = melhor[1]
    if por_data:
        saida: dict[str, list[dt.date]] = {}
        for d, chave in por_data.items():
            if chave in ("rio", "sp"):
                saida.setdefault(chave, []).append(d)
        return saida
    # Sem datas no texto, a ordem das cidades é a das datas. Só vale para turnê curta
    # (cada cidade uma vez); em turnê longa uma cidade pode ter várias noites.
    curta = len(datas) <= 4 and (max(datas) - min(datas)).days <= 7
    if not citadas and curta and len(ordem) == len(datas):
        return {c: [d] for c, d in zip(ordem, sorted(datas)) if c in ("rio", "sp")}
    return {}


def _expandir_nome(texto: str, ini: int, fim: int) -> str:
    """Nome do recinto como está no texto («Estádio do MorumBIS», «Nubank Parque»)."""
    for m in _RE_NOME_PROPRIO.finditer(texto):
        if m.start() <= ini and fim <= m.end():
            palavras = m.group().split()
            while len(palavras) > 1 and palavras[0] in _ARTIGOS_INICIAIS:
                palavras.pop(0)
            return " ".join(palavras).strip(" .")
    return texto[ini:fim].strip(" .")


def _recinto_do_artigo(
    texto: str, norm: str, mencoes: list[tuple[int, int, str]], chave: str, cidade: dict
) -> str | None:
    """Recinto perto da cidade: um de config.json ou «no/na Nome Próprio»."""
    barreiras = [m.start() for m in re.finditer(r";|(?<=[a-zà-ú0-9)]{3})\.\s+(?=[A-ZÀ-Ú“\"])", texto)]
    so_uma_cidade = len({k for _, _, k in mencoes}) == 1
    janelas: list[tuple[int, int, int, int]] = []
    for idx, (ci, cj, k) in enumerate(mencoes):
        if k != chave:
            continue
        if so_uma_cidade:
            janelas.append((0, len(norm), ci, cj))
            continue
        ant = max([m[1] for m in mencoes[:idx]] + [b + 1 for b in barreiras if b < ci] + [0])
        prox = min([m[0] for m in mencoes[idx + 1:]] + [b for b in barreiras if b >= cj] + [len(norm)])
        janelas.append((ant, prox, ci, cj))
    achados = _achar_recintos(cidade.get("recintos") or {}, norm)
    candidatos = []
    for ant, prox, ci, cj in janelas:
        for i, j, _ in achados:
            if ant <= i and j <= prox:
                candidatos.append((min(abs(i - cj), abs(ci - j)), i, j))
    if candidatos:
        _, i, j = min(candidatos)
        return _expandir_nome(texto, i, j) or None
    for ant, prox, ci, cj in janelas:
        entre_parenteses = re.match(r"\s*\(\s*(?:no|na)?\s*(" + _RE_NOME_PROPRIO.pattern + ")", texto[cj:prox])
        if entre_parenteses:
            nome = _expandir_nome(texto, cj + entre_parenteses.start(1), cj + entre_parenteses.end(1))
            if (
                len(nome) > 3
                and not nome[0].isdigit()
                and "/" not in nome
                and not any(p in _sem_acento(nome) for p in _NAO_E_RECINTO)
            ):
                return nome
    candidatos = []
    for ant, prox, ci, cj in janelas:
        for m in re.finditer(r"(?<![\wÀ-ú])(?:no|na|nos|nas|do|da)\s+(" + _RE_NOME_PROPRIO.pattern + ")", texto):
            i, j = m.start(1), m.end(1)
            if not (ant <= i and j <= prox):
                continue
            nome = _expandir_nome(texto, i, j)
            chave_nome = _sem_acento(nome)
            if (
                not nome
                or any(p in chave_nome for p in _NAO_E_RECINTO)
                or _RE_CIDADES_FORA.fullmatch(chave_nome)
            ):
                continue
            candidatos.append((min(abs(i - cj), abs(ci - j)), nome))
    return min(candidatos)[1] if candidatos else None


def _horario_do_artigo(norm: str, artista: str) -> tuple[int, int] | None:
    """Hora do show quando o texto dá uma só. Portões e abertura não contam."""
    def _hm(m) -> tuple[int, int] | None:
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        return (h, mi) if h < 24 and mi < 60 else None

    for padrao in (
        r"\bshow\s+(?:comeca\s+)?as\s+(\d{1,2})h(\d{2})?\b",
        re.escape(_sem_acento(artista)) + r"\s+as\s+(\d{1,2})h(\d{2})?\b",
    ):
        achou = re.search(padrao, norm)
        if achou:
            return _hm(achou)
    todas = list(re.finditer(r"\bas\s+(\d{1,2})h(\d{2})?\b", norm))
    if len(todas) == 1 and "portoes" not in norm and "abertura" not in norm:
        return _hm(todas[0])
    return None


def _link_de_ingresso(
    links: list[dict], mencoes: list[tuple[int, int, str]], chave: str, varias_cidades: bool
) -> str | None:
    """Página de ingresso do texto (não a home do site). Com várias cidades, o link mais perto."""
    validos = []
    for link in links:
        href = str(link.get("href") or "")
        partes = urllib.parse.urlsplit(href)
        host = _host(href)
        if partes.scheme not in ("http", "https") or not any(host == h or host.endswith("." + h) for h in _HOSTS_INGRESSO):
            continue
        if (partes.path or "/").strip("/") == "":
            continue
        validos.append((link, urllib.parse.urlunsplit(("https", partes.netloc.lower(), partes.path.rstrip("/"), "", ""))))
    if not validos:
        return None
    if not varias_cidades:
        return validos[0][1]
    melhor: tuple[int, str] | None = None
    for link, limpo in validos:
        perto = None
        for ci, cj, k in mencoes:
            gap = max(ci - link["fim"], link["ini"] - cj, 0)
            if perto is None or gap < perto[0]:
                perto = (gap, k)
        if perto and perto[1] == chave and perto[0] <= 60 and (melhor is None or perto[0] < melhor[0]):
            melhor = (perto[0], limpo)
    return melhor[1] if melhor else None


def _datas_para_titulo(datas: list[dt.date]) -> str:
    """«10, 12, 14 e 16/3». Mês só no último dia de cada mês, como a lista do artigo."""
    itens = []
    for i, d in enumerate(datas):
        ultimo_do_mes = i + 1 == len(datas) or datas[i + 1].month != d.month
        itens.append(f"{d.day}/{d.month}" if ultimo_do_mes else str(d.day))
    return itens[0] if len(itens) == 1 else ", ".join(itens[:-1]) + " e " + itens[-1]


def _dias_seguidos(datas: list[dt.date]) -> bool:
    return all((b - a).days == 1 for a, b in zip(datas, datas[1:]))


def eventos_de_artigo(
    corpo: str, url: str, cidade: dict, hoje: dt.date | None = None, *, fonte_nome: str = ""
) -> list[dict]:
    """Um rolê por artista e cidade (Rio ou São Paulo) que o artigo lista.

    Datas seguidas viram começo e fim. Datas soltas ficam num rolê só, com as
    datas no título: «U2 (10, 12, 14 e 16/3)». Hora só quando o texto dá uma.
    «url» é a página de ingresso do texto; sem ela, é o artigo com
    «#show-artista-cidade», que o validador trata como outra URL. O mesmo
    link do artigo entra em «urls».
    """
    alvo = cidade.get("id")
    if alvo not in ("rio", "sp"):
        return []
    fuso = ZoneInfo(str(cidade["timezone"]))
    hoje = hoje or dt.datetime.now(fuso).date()
    cidades = {c["id"]: c for c in _cidades_config()}
    base = urllib.parse.urldefrag(url)[0]
    eventos: list[dict] = []
    chaves_usadas: set[str] = set()
    for item in _itens_do_artigo(corpo, _ano_do_artigo(corpo, url, hoje)):
        if not item["pars"]:
            continue
        texto, links = _juntar_paragrafos(item["pars"])
        norm = _norm_alinhado(texto)
        mencoes = _mencoes_cidades(norm, cidades)
        datas = _atribuir_cidades(texto, norm, item["datas"], mencoes).get(alvo)
        if not datas:
            continue
        datas = sorted(datas)
        artista = item["artista"]
        titulo = artista if _dias_seguidos(datas) else f"{artista} ({_datas_para_titulo(datas)})"
        distintas = {k for _, _, k in mencoes}
        hora = _horario_do_artigo(norm, artista) if len(distintas) == 1 else None
        venue = _recinto_do_artigo(texto, norm, mencoes, alvo, cidade)
        inicio = dt.datetime(datas[0].year, datas[0].month, datas[0].day, *(hora or (20, 0)), tzinfo=fuso)
        fim = None
        if len(datas) > 1:
            fim = dt.datetime(datas[-1].year, datas[-1].month, datas[-1].day, 23, 59, tzinfo=fuso)
        ancora = f"{base}#show-{slug(artista)}-{alvo}"
        n = 2
        while chave_url(ancora) in chaves_usadas:
            ancora = f"{base}#show-{slug(artista)}-{alvo}-{n}"
            n += 1
        chaves_usadas.add(chave_url(ancora))
        ingresso = _link_de_ingresso(links, mencoes, alvo, len(distintas) > 1)
        if ingresso and chave_url(ingresso) in chaves_usadas:
            ingresso = None
        if ingresso:
            chaves_usadas.add(chave_url(ingresso))
        descricao = f"Show internacional anunciado: {artista}" + (f", {venue}" if venue else "") + f", {cidade['nome']}."
        if not hora:
            descricao += " Horário e preço a confirmar."
        ev = {
            "title": titulo,
            "start": inicio.isoformat(),
            "end": fim.isoformat() if fim else None,
            "time_known": bool(hora),
            "venue": venue,
            "address": None,
            "city": cidade["nome"],
            "format": "presencial",
            "cost": {"type": "desconhecido", "text": None},
            "registration": "ingresso",
            "url": ingresso or ancora,
            "image": None,
            "organizer": None,
            "description": {"pt": descricao},
            "tags": ["festival-musica", "shows"] if _RE_FESTIVAL_ARTIGO.search(_sem_acento(artista)) else ["shows"],
            "status": "confirmado",
            "categoria": "shows",
        }
        if ingresso:
            ev["urls"] = [ancora]
        if not ev["end"]:
            ev.pop("end")
        bairro = inferir_bairro(venue, cidade) if venue else None
        if bairro:
            ev["bairro"] = bairro
        aplicar_tamanho_recinto(ev, cidade)
        eventos.append(ev)
    return eventos


_CACHE_ARTIGOS: dict[str, tuple[str | None, str | None]] = {}


def ler_artigo(url: str) -> tuple[str | None, str | None]:
    """Como ler_permitido, mas baixa o artigo uma vez por rodada (Rio e São Paulo leem o mesmo)."""
    if url not in _CACHE_ARTIGOS:
        _CACHE_ARTIGOS[url] = ler_permitido(url)
    return _CACHE_ARTIGOS[url]


def _artista_do_titulo(titulo: str | None) -> str:
    sem_datas = re.sub(r"\s*\([^)]*\d[^)]*\)\s*$", "", titulo or "")
    palavras = [p for p in norm_titulo(sem_datas).split() if p not in {"ms", "mr", "mrs", "dr"}]
    return " ".join(palavras)


def mesmo_show_internacional(new: dict, e: dict) -> bool:
    """Show de artigo (fonte «artigo:…») que já está na agenda: mesmo artista e datas que se cruzam.

    A cidade é a do arquivo. O artista do artigo tem de estar no título que já existe
    («Lauryn Hill e Wyclef Jean» dentro de «Lauryn Hill e Wyclef Jean — 30 Years of The Score»).
    """
    if not str(new.get("fonte") or "").startswith("artigo:"):
        return False
    if new.get("categoria") != "shows" or e.get("categoria") != "shows":
        return False
    artista = _artista_do_titulo(new.get("title"))
    if not artista or not _frase_contem(artista, norm_titulo(e.get("title"))):
        return False
    ini_a, fim_a, ini_b, fim_b = _dia_inicio(new), _dia_fim(new), _dia_inicio(e), _dia_fim(e)
    if None in (ini_a, fim_a, ini_b, fim_b):
        return False
    return ini_a <= fim_b and ini_b <= fim_a


def coletar_riotur_blocos(fonte: dict, cidade: dict, hoje: dt.date) -> tuple[list[dict], list[str]]:
    """Lê a lista oficial de blocos (carnavalderua.rio ou editorial Riotur)."""
    nome = fonte.get("nome") or fonte.get("id") or "Riotur blocos"
    url = str(fonte.get("url") or "")
    host = _host(url)
    if not (
        host.endswith("carnavalderua.rio")
        or host.endswith("riotur.rio")
        or host.endswith("carnaval.rio")
    ):
        return [], [f"⚠️ Fonte «{nome}»: URL fora de carnavalderua.rio / riotur.rio"]
    corpo, motivo = ler_permitido(url)
    if motivo:
        return [], [f"⚠️ Fonte «{nome}»: {motivo}"]
    texto = corpo or ""
    if "em construção" in _sem_acento(texto) and "programacao" not in _sem_acento(texto):
        return [], [
            f"⚠️ Fonte «{nome}»: site ainda em construção (sem programação publicada)"
        ]
    lidos = riotur_blocos.eventos_da_pagina(texto, url, hoje=hoje)
    if not lidos:
        return [], [f"⚠️ Fonte «{nome}»: nenhum bloco encontrado na página"]
    for ev in lidos:
        ev["city"] = cidade.get("nome") or ev.get("city") or "Rio de Janeiro"
    return lidos, [f"Riotur blocos: {len(lidos)} desfiles lidos."]


def coletar_sesc(fonte: dict, cidade: dict, hoje: dt.date) -> tuple[list[dict], list[str]]:
    """Lê a programação do Sesc se o robots.txt deixar o ajax que a página usa."""
    nome = fonte.get("nome") or fonte.get("id") or "Sesc"
    url = str(fonte.get("url") or "")
    if not _host(url).endswith("sescrio.org.br"):
        return [], [f"⚠️ Fonte «{nome}»: a URL não é do sescrio.org.br"]
    corpo, motivo = ler_permitido(url)
    if motivo:
        return [], [f"⚠️ Fonte «{nome}»: {motivo}"]
    partes = urllib.parse.urlsplit(url)
    robots_url = urllib.parse.urlunsplit((partes.scheme or "https", partes.netloc, "/robots.txt", "", ""))
    try:
        robots = fetch(robots_url)
    except Exception as exc:  # noqa: BLE001
        return [], [f"⚠️ Fonte «{nome}»: robots.txt falhou: {exc.__class__.__name__}"]
    ok, motivo_ajax = robots_permite(robots, "/wp-admin/admin-ajax.php")
    if not ok:
        return [], [f"⚠️ Fonte «{nome}»: {motivo_ajax}"]
    ajax = urllib.parse.urlunsplit((partes.scheme or "https", partes.netloc, "/wp-admin/admin-ajax.php", "", ""))
    nonce = sesc.nonce(corpo or "")
    cartoes: list[dict] = []
    vistos: set[str] = set()
    avisos_ajax: list[str] = []
    for pagina in range(1, sesc.MAX_PAGINAS + 1):
        if pagina > 1:
            time.sleep(0.25)
        try:
            html_lista = fetch_form(
                ajax,
                {"action": "filtro_ajax_programacoes", "paged": str(pagina), "wpnonce": nonce},
                referer=url,
            )
        except Exception as exc:  # noqa: BLE001
            avisos_ajax = [f"⚠️ Fonte «{nome}»: o ajax da programação parou na página {pagina} ({exc.__class__.__name__})"]
            break
        lote = sesc.cartoes(html_lista)
        if not lote:
            break
        novos = 0
        for cartao in lote:
            if cartao["url"] in vistos:
                continue
            vistos.add(cartao["url"])
            cartoes.append(cartao)
            novos += 1
        if novos == 0:
            break
    eventos: list[dict] = []
    n_fora = n_cat = n_online = 0
    abertas = 0
    for cartao in cartoes:
        if not sesc.alguma_unidade_no_rio(cartao.get("unidades") or []):
            n_fora += 1
            continue
        if abertas >= sesc.MAX_FICHAS:
            break
        if abertas:
            time.sleep(0.4)
        abertas += 1
        try:
            ficha = fetch(cartao["url"])
        except Exception:  # noqa: BLE001
            continue
        lidos, motivos = sesc.eventos_da_pagina(ficha, cartao["url"], hoje, cidade)
        for item in motivos:
            if "fora do município" in item:
                n_fora += 1
            elif item.endswith("online"):
                n_online += 1
            else:
                n_cat += 1
        eventos.extend(lidos)
    return eventos, avisos_ajax + [
        f"Sesc RJ: {len(eventos)} rolês; {n_fora} fora do município do Rio; "
        f"{n_cat} fora da categoria; {n_online} online."
    ]


def fonte_na_vez(fonte: dict, hoje: dt.date, todas: bool = False) -> bool:
    """«frequencia»: «semanal» roda só na segunda-feira, salvo com --todas-frequencias."""
    if todas or str(fonte.get("frequencia") or "").lower() != "semanal":
        return True
    return hoje.weekday() == FREQUENCIA_SEMANAL_DIA


# -------------------------------------------------------------------- main
def _importar_para_cidade(
    cidade: dict,
    *,
    agenda: str,
    urls: list[str],
    via_por_chave: dict[str, str],
    fontes: list[dict],
    hint: str | None,
    historico: bool,
    dry_run: bool,
    report_prefix: list[str],
) -> tuple[list[str], dict[str, int], dict[str, int], dict[str, dict[str, int]], dict]:
    cid = cidade["id"]
    fuso = ZoneInfo(str(cidade["timezone"]))
    today = dt.datetime.now(fuso).date()
    pasta = ROOT / "data" / cid
    destino = _arquivo_agenda(agenda, cid)
    if destino.exists():
        data = json.loads(destino.read_text(encoding="utf-8"))
    else:
        data = {"updated": today.isoformat(), "events": []}
    events = data["events"]
    mudou_agenda = False
    if limpar_fins_invertidos(events):
        mudou_agenda = True
    for ev in events:
        if isinstance(ev, dict) and normalizar_urls_evento(ev):
            mudou_agenda = True
    n_dias = len(events)
    events = colapsar_dias_seguidos(events)
    data["events"] = events
    if len(events) != n_dias:
        mudou_agenda = True
    if agenda == "roles":
        n_antes = len(events)
        events = colapsar_agendacultural(events)
        data["events"] = events
        if len(events) != n_antes:
            mudou_agenda = True
        for ev in events:
            if isinstance(ev, dict) and aplicar_agendacultural(ev):
                mudou_agenda = True

    report: list[str] = list(report_prefix)
    descartadas = validar.chaves_descartadas(pasta / "descartados.json")
    bloqueadas = chaves_bloqueadas(descartadas)
    outra = _outras_listas(pasta, agenda)
    por_fonte: dict[str, int] = {}

    candidates: list[tuple[str, dict | None, str | None]] = []
    pendentes_luma: list[dict] = []
    parar_luma = False
    for i, u in enumerate(urls, 1):
        print(f"… {i}/{len(urls)} {u}", file=sys.stderr)
        if chave_url(u) in bloqueadas:
            candidates.append((u, None, "descartado"))
            continue
        try:
            if agenda == "blocos":
                corpo_pagina, motivo = ler_permitido(u)
                if motivo:
                    candidates.append((u, None, motivo))
                    continue
                lista = riotur_blocos.eventos_da_pagina(corpo_pagina or "", u, hoje=today)
                if not lista:
                    candidates.append((u, None, "sem blocos na página"))
                    continue
                for ev in lista:
                    candidates.append((ev.get("url") or u, ev, None))
            elif agenda == "roles":
                corpo_pagina, motivo = ler_permitido(u)
                if motivo:
                    candidates.append((u, None, motivo))
                    continue
                lista = events_from_page(corpo_pagina or "", u, "roles", cidade=cidade)
                if not lista:
                    candidates.append((u, None, "sem iCal nem schema.org/Event em JSON-LD"))
                    continue
                for ev in lista:
                    if hint:
                        aplicar_padrao(ev, None, hint)
                    candidates.append((ev.get("url") or u, ev, None))
            else:
                candidates.append((u, event_from_url(u, cidade=cidade), None))
        except Exception as exc:  # noqa: BLE001
            candidates.append((u, None, f"erro ao abrir: {exc.__class__.__name__}"))

    luma_abertas = 0
    luma_adiadas = 0
    for f in fontes:
        try:
            if parar_luma and _e_luma(f.get("url")):
                continue
            if agenda == "blocos":
                if f.get("tipo") != "riotur_blocos":
                    continue
                lidos, avisos = coletar_riotur_blocos(f, cidade, today)
                report.extend(avisos)
                for ev in lidos:
                    _marcar_fonte(ev, f)
                    candidates.append((ev.get("url") or f["url"], ev, None))
                continue
            if agenda == "roles":
                if f.get("tipo") == "riotur_blocos":
                    continue
                if f.get("tipo") == "sesc":
                    lidos, avisos = coletar_sesc(f, cidade, today)
                    report.extend(avisos)
                    for ev in lidos:
                        _marcar_fonte(ev, f)
                        aplicar_padrao(ev, f, hint)
                        candidates.append((ev.get("url") or f["url"], ev, None))
                    continue
                if f.get("tipo") == "artigo_agenda":
                    corpo_fonte, motivo = ler_artigo(f["url"])
                    if motivo:
                        report.append(f"⚠️ Fonte «{f.get('nome')}»: {motivo}")
                        continue
                    lidos = eventos_de_artigo(corpo_fonte or "", f["url"], cidade, today)
                    if not lidos:
                        report.append(f"⚠️ Fonte «{f.get('nome')}»: nenhum show do Rio ou de São Paulo no artigo")
                        continue
                    for ev in lidos:
                        _marcar_fonte(ev, f)
                        aplicar_padrao(ev, f, hint)
                        candidates.append((ev.get("url") or f["url"], ev, None))
                    continue
                corpo_fonte, motivo = ler_permitido(f["url"])
                if motivo:
                    report.append(f"⚠️ Fonte «{f.get('nome')}»: {motivo}")
                    continue
                if f.get("tipo") == "ics":
                    if "BEGIN:VCALENDAR" not in (corpo_fonte or ""):
                        report.append(f"⚠️ Fonte «{f.get('nome')}»: a resposta não é um iCal")
                        continue
                    lidos = list(ics_events(corpo_fonte or "", agenda="roles", cidade=cidade))
                else:
                    lidos = events_from_page(corpo_fonte or "", f["url"], "roles", cidade=cidade)
                    if not lidos:
                        report.append(f"⚠️ Fonte «{f.get('nome')}»: sem schema.org/Event em JSON-LD")
                        continue
                    refinados = []
                    for ev in lidos:
                        ev_url = ev.get("url") or ""
                        eh_pagina_luma = (
                            _e_luma(ev_url)
                            and str(ev_url).startswith("https://")
                            and validar.url_chave(ev_url) != validar.url_chave(f["url"])
                        )
                        if eh_pagina_luma:
                            if parar_luma or luma_abertas >= MAX_PAGINAS_LUMA:
                                luma_adiadas += 1
                                refinados.append(ev)
                                continue
                            if luma_abertas:
                                time.sleep(PAUSA_PAGINAS_LUMA)
                            try:
                                ev = refinar_pagina(ev, f["url"], cidade=cidade)
                            except LumaLimite:
                                parar_luma = True
                                luma_adiadas += 1
                                report.append(
                                    f"⚠️ Fonte «{f.get('nome')}»: a Luma respondeu 429; a rodada para de abrir páginas"
                                )
                                refinados.append(ev)
                                continue
                            luma_abertas += 1
                            refinados.append(ev)
                        else:
                            refinados.append(refinar_pagina(ev, f["url"], cidade=cidade))
                    lidos = refinados
                for ev in lidos:
                    _marcar_fonte(ev, f)
                    aplicar_agendacultural(ev)
                    aplicar_padrao(ev, f, hint)
                    if f.get("tipo") == "ics":
                        pendentes_luma.append(ev)
                    candidates.append((ev.get("url") or f["url"], ev, None))
            elif f["tipo"] == "ics":
                try:
                    corpo_ics = fetch(f["url"])
                except urllib.error.HTTPError as exc:
                    if exc.code == 429 and _e_luma(f.get("url")):
                        raise LumaLimite() from None
                    raise
                for ev in ics_events(corpo_ics, cidade=cidade):
                    _marcar_fonte(ev, f)
                    pendentes_luma.append(ev)
                    candidates.append((ev.get("url") or f["url"], ev, None))
            elif f["tipo"] == "jsonld":
                if chave_url(f["url"]) in bloqueadas:
                    candidates.append((f["url"], None, "descartado"))
                else:
                    corpo_fonte, motivo = ler_permitido(f["url"])
                    if motivo:
                        report.append(f"⚠️ Fonte «{f.get('nome')}»: {motivo}")
                        continue
                    lidos = events_from_page(corpo_fonte or "", f["url"], "tech", cidade=cidade)
                    if not lidos:
                        report.append(f"⚠️ Fonte «{f.get('nome')}»: sem schema.org/Event em JSON-LD")
                        continue
                    filtrar_tech = len(lidos) > 1 and _e_luma(f["url"])
                    for ev in lidos:
                        _marcar_fonte(ev, f)
                        if filtrar_tech and not parece_tech(ev):
                            continue
                        if _e_luma(ev.get("url")):
                            pendentes_luma.append(ev)
                        candidates.append((ev.get("url") or f["url"], ev, None))
            elif f["tipo"] == "url":
                if chave_url(f["url"]) in bloqueadas:
                    candidates.append((f["url"], None, "descartado"))
                else:
                    pagina = event_from_url(f["url"], cidade=cidade)
                    if pagina:
                        _marcar_fonte(pagina, f)
                    candidates.append((f["url"], pagina, None))
        except LumaLimite:
            parar_luma = True
            report.append(
                f"⚠️ Fonte «{f.get('nome')}»: a Luma respondeu 429; a rodada para de abrir páginas"
            )
            break
        except Exception as exc:  # noqa: BLE001
            report.append(f"⚠️ Fonte «{f.get('nome')}» falhou: {exc.__class__.__name__}")

    if pendentes_luma and not parar_luma:
        conta_luma = enriquecer_paginas_luma(
            pendentes_luma,
            today=today,
            agenda=agenda,
            agenda_atual=events,
            outra=outra,
            bloqueadas=bloqueadas,
            limite=max(0, MAX_PAGINAS_LUMA - luma_abertas),
            cidade=cidade,
            pausar_primeira=luma_abertas > 0,
        )
        conta_luma["abertas"] += luma_abertas
        conta_luma["adiadas"] += luma_adiadas
    else:
        conta_luma = {
            "abertas": luma_abertas,
            "adiadas": luma_adiadas,
            "parou_429": parar_luma,
        }

    counts: dict[str, int] = {}
    tabela: dict[str, dict[str, int]] = {}

    def registrar(url: str, ev: dict | None, result: str) -> None:
        if ev is None:
            return
        nome = ev.get("source") or _host(ev.get("url") or url) or "—"
        linha = tabela.setdefault(nome, {"encontrados": 0, "novos": 0, "online": 0})
        linha["encontrados"] += 1
        if result == "novo":
            linha["novos"] += 1
        elif result == "online":
            linha["online"] += 1

    for url, ev, err in candidates:
        if err:
            result = err
        elif ev is not None and chave_url(ev.get("url") or "") in bloqueadas:
            result = "descartado"
        elif ev is None:
            result = "sem dados de evento"
        else:
            if agenda == "roles":
                if not ev.get("tags") and hint:
                    aplicar_padrao(ev, None, hint)
                if not ev.get("tags"):
                    result = "fora das categorias"
                    counts[result] = counts.get(result, 0) + 1
                    registrar(url, ev, result)
                    report.append(f"- fora das categorias: {ev.get('title') or url}")
                    continue
                if not str(ev.get("url") or "").startswith("https://"):
                    result = "sem página https"
                    counts[result] = counts.get(result, 0) + 1
                    registrar(url, ev, result)
                    report.append(f"- sem página https: {ev.get('title') or url}")
                    continue
            if ev is not None and not ev.get("via"):
                via = via_por_chave.get(chave_url(url)) or via_por_chave.get(chave_url(ev.get("url") or ""))
                if via:
                    ev["via"] = via
            result = merge(
                events,
                ev,
                today,
                descartadas,
                historico=historico,
                agenda=agenda,
                outra=outra,
                cidade=cidade,
            )
        counts[result] = counts.get(result, 0) + 1
        registrar(url, ev, result)
        if result == "novo":
            origem = (ev or {}).get("source") or _host(url)
            por_fonte[origem] = por_fonte.get(origem, 0) + 1
            report.append(bloco_novo(ev, url, agenda, cidade=cidade))
            report.append("")
        elif result == "completado":
            report.append(f"- **completado**: [{ev['title']}]({ev.get('url') or url}) · {(ev.get('start') or 'sem data')[:16]}")
        elif result not in ("igual", "passado"):
            report.append(f"- {result}: {url}")

    n_dias = len(events)
    events = colapsar_dias_seguidos(events)
    data["events"] = events
    if len(events) != n_dias:
        mudou_agenda = True
    events.sort(key=lambda e: e.get("start") or "9999")
    data["updated"] = today.isoformat()

    if not dry_run and (counts.get("novo") or counts.get("completado") or mudou_agenda):
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return report, counts, por_fonte, tabela, conta_luma


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--agenda", choices=["tech", "roles", "blocos"], help="tech (padrão), roles ou blocos")
    ap.add_argument("--cidade", help="id da cidade (ex.: rio). Sem isso, processa as cidades ativas das fontes.")
    ap.add_argument("--url", action="append", default=[])
    ap.add_argument("--whatsapp", type=Path)
    ap.add_argument("--desde", help="AAAA-MM-DD: só links do WhatsApp a partir desta data")
    ap.add_argument("--historico", action="store_true",
                    help="guarda passados e qualquer cidade; online continua de fora; não corta eventos com mais de 3 meses")
    ap.add_argument("--fontes", type=Path)
    ap.add_argument("--corpo", help="corpo da issue, para achar Agenda e Categoria")
    ap.add_argument("--dry-run", action="store_true", help="não grava o JSON")
    ap.add_argument("--todas-frequencias", action="store_true",
                    help="roda também as fontes «frequencia»: «semanal» fora do dia da semana")
    ap.add_argument("--relatorio", type=Path, help="grava um resumo em Markdown (corpo do PR)")
    args = ap.parse_args(argv)

    corpo = args.corpo if args.corpo is not None else os.environ.get("AGENDA_CORPO", "")
    hint = None
    agenda = args.agenda
    if corpo:
        da_issue, hint = agenda_e_categoria(corpo)
        if agenda is None:
            agenda = da_issue
    if agenda is None:
        agenda = "tech"

    ativas = _cidades_config()
    cidades_por_id = {c["id"]: c for c in ativas}
    if args.cidade:
        cid_arg = args.cidade.strip().lower()
        if cid_arg not in cidades_por_id:
            print(f"❌ cidade desconhecida ou inativa: {args.cidade}", file=sys.stderr)
            return 1
        cidade_padrao = cidades_por_id[cid_arg]
    else:
        cidade_padrao = cidades_por_id.get("rio") or ativas[0]

    report_prefix: list[str] = []
    via_por_chave: dict[str, str] = {}
    via_link = "sugestao" if corpo else "manual"
    for u in args.url:
        via_por_chave[chave_url(u)] = via_link
    urls = list(args.url)
    if args.whatsapp:
        since = dt.date.fromisoformat(args.desde) if args.desde else None
        found = whatsapp_links(args.whatsapp, since)
        report_prefix.append(f"WhatsApp: {len(found)} links de eventos encontrados.")
        for u in found:
            via_por_chave[chave_url(u)] = "whatsapp"
        urls += found
    urls = unicos_por_chave(urls)

    fontes_por_cidade: dict[str, list[dict]] = {}
    ordem_cidades: list[str] = []
    hoje_fontes = dt.datetime.now(RIO).date()
    if args.fontes:
        for f in json.loads(args.fontes.read_text(encoding="utf-8")).get("fontes", []):
            if f.get("ativo") is False or f.get("tipo") == "manual":
                continue
            tipo_fonte = str(f.get("tipo") or "")
            if agenda == "blocos" and tipo_fonte != "riotur_blocos":
                continue
            if agenda != "blocos" and tipo_fonte == "riotur_blocos":
                continue
            if not fonte_na_vez(f, hoje_fontes, args.todas_frequencias):
                continue
            cid = str(f.get("cidade") or cidade_padrao["id"]).strip().lower()
            if args.cidade and cid != cidade_padrao["id"]:
                continue
            if cid not in cidades_por_id:
                continue
            if cid not in fontes_por_cidade:
                fontes_por_cidade[cid] = []
                ordem_cidades.append(cid)
            fontes_por_cidade[cid].append(f)

    if urls or not ordem_cidades:
        if cidade_padrao["id"] not in ordem_cidades:
            ordem_cidades.insert(0, cidade_padrao["id"])

    report: list[str] = []
    counts: dict[str, int] = {}
    por_fonte: dict[str, int] = {}
    tabela: dict[str, dict[str, int]] = {}
    conta_luma = {"abertas": 0, "adiadas": 0, "parou_429": False}

    for cid in ordem_cidades:
        cidade = cidades_por_id[cid]
        urls_cid = urls if cid == cidade_padrao["id"] else []
        pref_cid = report_prefix if cid == cidade_padrao["id"] else []
        r_cid, c_cid, pf_cid, tab_cid, luma_cid = _importar_para_cidade(
            cidade,
            agenda=agenda,
            urls=urls_cid,
            via_por_chave=via_por_chave,
            fontes=fontes_por_cidade.get(cid, []),
            hint=hint,
            historico=args.historico,
            dry_run=args.dry_run,
            report_prefix=pref_cid,
        )
        report.extend(r_cid)
        for k, v in c_cid.items():
            counts[k] = counts.get(k, 0) + v
        for k, v in pf_cid.items():
            por_fonte[k] = por_fonte.get(k, 0) + v
        for nome, linha in tab_cid.items():
            dest = tabela.setdefault(nome, {"encontrados": 0, "novos": 0, "online": 0})
            for campo in ("encontrados", "novos", "online"):
                dest[campo] += linha[campo]
        conta_luma["abertas"] += luma_cid.get("abertas", 0)
        conta_luma["adiadas"] += luma_cid.get("adiadas", 0)
        conta_luma["parou_429"] = conta_luma["parou_429"] or bool(luma_cid.get("parou_429"))

    summary = " · ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "nada a importar"
    report.insert(0, f"Resumo ({agenda}): {summary}")
    offset = 1
    linha_luma = linha_paginas_luma(conta_luma)
    if linha_luma:
        report.insert(offset, linha_luma)
        offset += 1
    if por_fonte:
        report.insert(offset, "Por fonte: " + " · ".join(f"{k}: {v}" for k, v in sorted(por_fonte.items())))
        report.insert(offset + 1, "")
    if tabela:
        report.append("")
        report.append("| Fonte | Encontrados | Novos | Online (descartados) |")
        report.append("| --- | ---: | ---: | ---: |")
        for nome in sorted(tabela):
            linha = tabela[nome]
            celula = str(nome).replace("|", "\\|")
            report.append(
                f"| {celula} | {linha['encontrados']} | {linha['novos']} | {linha['online']} |"
            )

    if args.relatorio:
        args.relatorio.write_text(
            "\n".join(report).rstrip() + "\n\nRevise datas, preço e tags antes de aprovar.\n" + RODAPE + "\n",
            encoding="utf-8",
        )
    print("\n".join(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
