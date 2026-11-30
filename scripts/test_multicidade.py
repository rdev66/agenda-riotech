"""Testes de suporte multi-cidade (sem rede e sem API ao vivo)."""
from __future__ import annotations

import contextlib
import datetime as dt
import email.message
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import importar  # noqa: E402
import importar_correio as correio  # noqa: E402
import validar  # noqa: E402

HOJE = dt.date(2026, 11, 29)

CIDADE_RIO = {
    "id": "rio",
    "nome": "Rio de Janeiro",
    "sigla": "Rio",
    "pais": "BR",
    "moeda": "BRL",
    "lang_default": "pt",
    "timezone": "America/Sao_Paulo",
    "aliases": ["rio de janeiro", "rj", "niteroi"],
    "bairros": ["Botafogo", "Ipanema", "Centro"],
    "ativo": True,
    "fuso": "America/Sao_Paulo",
    "variantes": ["rio de janeiro", "rj", "niteroi"],
}

CIDADE_TESTE = {
    "id": "teste",
    "nome": "Cidade Teste",
    "sigla": "Tst",
    "pais": "ES",
    "moeda": "EUR",
    "lang_default": "es",
    "timezone": "Europe/Madrid",
    "aliases": ["cidade teste", "tst"],
    "bairros": ["Bairro Alfa", "Vila Beta"],
    "ativo": True,
    "fuso": "Europe/Madrid",
    "variantes": ["cidade teste", "tst"],
}

CIDADE_INATIVA = {
    "id": "futura",
    "nome": "Cidade Futura",
    "sigla": "Fut",
    "pais": "PT",
    "moeda": "EUR",
    "lang_default": "pt",
    "timezone": "Europe/Lisbon",
    "aliases": ["cidade futura", "fut"],
    "bairros": ["Bairro Gama"],
    "ativo": False,
    "fuso": "Europe/Lisbon",
    "variantes": ["cidade futura", "fut"],
}


def _email(assunto: str, corpo: str, para: str = "agenda.rio.eventos@gmail.com") -> bytes:
    msg = email.message.EmailMessage()
    msg["From"] = "newsletter@exemplo.org"
    msg["To"] = para
    msg["Subject"] = assunto
    msg.set_content(corpo)
    return msg.as_bytes()


class TestConfigCompatibilidade(unittest.TestCase):
    def test_formato_legado_cidade_unica(self):
        legado = {
            "cidade": {
                "nome": "Rio de Janeiro",
                "variantes": ["rio de janeiro", "rj", "niteroi"],
                "fuso": "America/Sao_Paulo",
            }
        }
        self.assertEqual(validar.erros_config(legado), [])
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            cfg.write_text(json.dumps(legado), encoding="utf-8")
            cidades = validar.carregar_cidades(cfg)
            self.assertEqual(len(cidades), 1)
            rio = cidades[0]
            self.assertEqual(rio["id"], "rio")
            self.assertEqual(rio["nome"], "Rio de Janeiro")
            self.assertEqual(rio["sigla"], "Rio")
            self.assertEqual(rio["timezone"], "America/Sao_Paulo")
            self.assertEqual(rio["fuso"], "America/Sao_Paulo")
            self.assertEqual(rio["aliases"], ["rio de janeiro", "rj", "niteroi"])
            self.assertEqual(rio["variantes"], ["rio de janeiro", "rj", "niteroi"])
            self.assertTrue(rio["ativo"])
            self.assertEqual(validar.carregar_cidade(cfg)["id"], "rio")

    def test_formato_novo_multi_cidade_e_inativa(self):
        cfg_obj = {"cidades": [CIDADE_RIO, CIDADE_TESTE, CIDADE_INATIVA]}
        self.assertEqual(validar.erros_config(cfg_obj), [])
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            cfg.write_text(json.dumps(cfg_obj), encoding="utf-8")
            todas = validar.carregar_cidades(cfg)
            ativas = validar.cidades_ativas(cfg)
            self.assertEqual([c["id"] for c in todas], ["rio", "teste", "futura"])
            self.assertEqual([c["id"] for c in ativas], ["rio", "teste"])
            self.assertEqual(validar.cidade_por_id("teste", cfg)["moeda"], "EUR")
            self.assertEqual(validar.carregar_cidade(cfg)["id"], "rio")

    def test_config_do_repositorio_tem_rio_e_sp_ativos(self):
        todas = validar.carregar_cidades()
        ativas = validar.cidades_ativas()
        self.assertEqual([c["id"] for c in ativas], ["rio", "sp"])
        self.assertEqual([c["id"] for c in todas], ["rio", "sp"])
        rio, sp = ativas
        self.assertEqual(rio["sigla"], "Rio")
        self.assertEqual(rio["pais"], "BR")
        self.assertEqual(rio["moeda"], "BRL")
        self.assertEqual(rio["lang_default"], "pt")
        self.assertEqual(rio["timezone"], "America/Sao_Paulo")
        self.assertIn("niteroi", rio["aliases"])
        self.assertIn("Botafogo", rio["bairros"])

        self.assertEqual(sp["nome"], "São Paulo")
        self.assertEqual(sp["sigla"], "SP")
        self.assertEqual(sp["pais"], "BR")
        self.assertEqual(sp["moeda"], "BRL")
        self.assertEqual(sp["lang_default"], "pt")
        self.assertEqual(sp["timezone"], "America/Sao_Paulo")
        self.assertIn("São Paulo", sp["aliases"])
        self.assertIn("SP", sp["aliases"])
        self.assertIn("Interlagos", sp["bairros"])
        self.assertIn("Pinheiros", sp["bairros"])


class TestValidarMultiCidade(unittest.TestCase):
    def test_erros_config_invalido(self):
        self.assertTrue(validar.erros_config({}))
        self.assertTrue(validar.erros_config({"cidades": []}))
        # Todas inativas
        self.assertTrue(validar.erros_config({"cidades": [CIDADE_INATIVA]}))
        # Fuso inválido
        fuso_ruim = dict(CIDADE_TESTE, timezone="Terra/Inexistente")
        self.assertTrue(any("timezone" in e for e in validar.erros_config({"cidades": [fuso_ruim]})))
        # Id duplicado
        self.assertTrue(any("repetido" in e for e in validar.erros_config({"cidades": [CIDADE_RIO, CIDADE_RIO]})))
        # Falta sigla e moeda
        incompleta = {k: v for k, v in CIDADE_TESTE.items() if k not in {"sigla", "moeda"}}
        errs = validar.erros_config({"cidades": [incompleta]})
        self.assertTrue(any("sigla" in e for e in errs))
        self.assertTrue(any("moeda" in e for e in errs))

    def test_fontes_exigem_campo_cidade_valido(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / "fontes.json"
            arq.write_text(json.dumps({"fontes": [
                {"id": "meetup:sem-cidade", "nome": "Sem Cidade", "tipo": "ics", "url": "https://exemplo.org/1"},
                {"id": "meetup:outra", "nome": "Outra", "cidade": "atlantida", "tipo": "ics", "url": "https://exemplo.org/2"},
                {"id": "meetup:ok", "nome": "Ok", "cidade": "rio", "tipo": "ics", "url": "https://exemplo.org/3"},
            ]}), encoding="utf-8")
            errs = validar.erros_arquivo_fontes(arq, {"rio", "teste"})
            self.assertEqual(len(errs), 2)
            self.assertTrue(any("falta «cidade»" in e for e in errs))
            self.assertTrue(any("desconhecida" in e for e in errs))

    def test_fontes_do_repositorio_tem_cidades_validas_rio_e_sp(self):
        validas = {c["id"] for c in validar.carregar_cidades()}
        for nome in ("fontes.json", "fontes_roles.json"):
            dados = json.loads((ROOT / nome).read_text(encoding="utf-8"))
            self.assertTrue(dados["fontes"])
            por_cidade: dict[str, list[dict]] = {}
            for fonte in dados["fontes"]:
                cid = fonte.get("cidade")
                self.assertIn(cid, validas, f"{nome}: {fonte.get('id')}")
                por_cidade.setdefault(cid, []).append(fonte)
            self.assertTrue(por_cidade.get("rio"), f"{nome} sem fontes rio")
            self.assertTrue(por_cidade.get("sp"), f"{nome} sem fontes sp")
            for fonte in por_cidade["sp"]:
                nota = str(fonte.get("nota") or "").lower()
                self.assertIn("robots.txt", nota, f"{nome}: {fonte.get('id')} sem nota de robots.txt")


class TestImportarCidadeTeste(unittest.TestCase):
    def test_filtro_usa_aliases_e_bairros_da_cidade_da_fonte(self):
        self.assertTrue(importar.casa_cidade("Cidade Teste", CIDADE_TESTE))
        self.assertTrue(importar.casa_cidade("tst", CIDADE_TESTE))
        self.assertTrue(importar.casa_cidade("Bairro Alfa", CIDADE_TESTE))
        self.assertFalse(importar.casa_cidade("Botafogo", CIDADE_TESTE))
        self.assertTrue(importar.casa_cidade("Botafogo", CIDADE_RIO))

        lista: list[dict] = []
        ev_ok = {
            "title": "PyTestes Meetup",
            "start": "2030-06-01T19:00:00+02:00",
            "venue": "Hub Alfa",
            "city": "Bairro Alfa",
            "format": "presencial",
            "cost": {"type": "gratis", "text": "Grátis"},
            "registration": "livre",
            "url": "https://exemplo.org/py-teste",
            "tags": ["python"],
        }
        ev_fora = dict(ev_ok, title="Evento no Rio", city="Rio de Janeiro", url="https://exemplo.org/py-rio")
        self.assertEqual(importar.merge(lista, ev_ok, HOJE, set(), cidade=CIDADE_TESTE), "novo")
        self.assertEqual(importar.merge(lista, ev_fora, HOJE, set(), cidade=CIDADE_TESTE), "fora de Tst")
        self.assertEqual(len(lista), 1)

    def test_fonte_ficticia_produz_data_teste_sem_tocar_data_rio(self):
        ics_teste = (
            "BEGIN:VCALENDAR\r\n"
            "VERSION:2.0\r\n"
            "BEGIN:VEVENT\r\n"
            "SUMMARY:Meetup de Python em Bairro Alfa\r\n"
            "DTSTART:20300615T180000Z\r\n"
            "DTEND:20300615T200000Z\r\n"
            "LOCATION:Hub Inovação, Bairro Alfa\r\n"
            "URL:https://exemplo.org/teste-py\r\n"
            "DESCRIPTION:Encontro mensal de Python na Cidade Teste.\r\n"
            "END:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        )
        html_fora = """
        <html><head><script type="application/ld+json">{
          "@context": "https://schema.org",
          "@type": "Event",
          "name": "Conferência de IA em Curitiba",
          "startDate": "2030-06-20T19:00:00-03:00",
          "url": "https://exemplo.org/curitiba-ia",
          "location": {"@type": "Place", "name": "Centro", "address": {"@type": "PostalAddress", "addressLocality": "Curitiba"}}
        }</script></head><body></body></html>
        """
        html_ok = """
        <html><head><script type="application/ld+json">{
          "@context": "https://schema.org",
          "@type": "Event",
          "name": "AI Builders Vila Beta",
          "startDate": "2030-06-22T18:00:00",
          "url": "https://exemplo.org/vila-beta-ai",
          "location": {"@type": "Place", "name": "Espaço Beta", "address": {"@type": "PostalAddress", "addressLocality": "Vila Beta"}}
        }</script></head><body></body></html>
        """
        urls = {
            "https://feed.teste.example/cal.ics": ics_teste,
            "https://site.teste.example/curitiba": html_fora,
            "https://site.teste.example/vilabeta": html_ok,
            "https://feed.inativa.example/cal.ics": ics_teste,
        }
        chamadas: list[str] = []

        def fake_fetch(url: str, timeout: int = 20) -> str:
            chamadas.append(url)
            return urls[url]

        original_root = importar.ROOT
        original_fetch = importar.fetch
        try:
            with tempfile.TemporaryDirectory() as tmp:
                raiz = Path(tmp)
                (raiz / "config.json").write_text(
                    json.dumps({"cidades": [CIDADE_RIO, CIDADE_TESTE, CIDADE_INATIVA]}),
                    encoding="utf-8",
                )
                (raiz / "data" / "rio").mkdir(parents=True)
                (raiz / "data" / "tags.json").write_text(
                    (ROOT / "data" / "tags.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
                (raiz / "data" / "tags_roles.json").write_text(
                    (ROOT / "data" / "tags_roles.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
                rio_events_path = raiz / "data" / "rio" / "events.json"
                rio_original = json.dumps({
                    "updated": "2026-11-20",
                    "events": [{
                        "id": "2030-05-01-evento-rio-intocado",
                        "title": "Evento Rio Intocado",
                        "start": "2030-05-01T19:00:00-03:00",
                        "format": "presencial",
                        "cost": {"type": "gratis", "text": "Grátis"},
                        "registration": "livre",
                        "url": "https://exemplo.org/rio-intocado",
                        "tags": ["ia"],
                        "fonte": "manual",
                        "via": "manual",
                        "vistos": [{"fonte": "manual", "via": "manual", "data": "2026-11-20"}],
                    }],
                }, ensure_ascii=False, indent=2) + "\n"
                rio_events_path.write_text(rio_original, encoding="utf-8")
                rio_mtime = rio_events_path.stat().st_mtime_ns

                fontes_path = raiz / "fontes.json"
                fontes_path.write_text(json.dumps({"fontes": [
                    {"id": "ics:teste", "nome": "Meetup Teste", "cidade": "teste", "tipo": "ics", "url": "https://feed.teste.example/cal.ics"},
                    {"id": "site:teste-fora", "nome": "Fora Teste", "cidade": "teste", "tipo": "url", "url": "https://site.teste.example/curitiba"},
                    {"id": "site:teste-ok", "nome": "Vila Beta", "cidade": "teste", "tipo": "url", "url": "https://site.teste.example/vilabeta"},
                    {"id": "ics:inativa", "nome": "Fonte Inativa", "cidade": "futura", "tipo": "ics", "url": "https://feed.inativa.example/cal.ics"},
                ]}), encoding="utf-8")

                importar.ROOT = raiz
                importar.fetch = fake_fetch
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = importar.main(["--agenda", "tech", "--fontes", str(fontes_path)])

                self.assertEqual(code, 0, buf.getvalue())
                # Fonte de cidade inativa não deve ser lida nem gravada.
                self.assertNotIn("https://feed.inativa.example/cal.ics", chamadas)
                self.assertFalse((raiz / "data" / "futura").exists())

                # data/rio/events.json permanece intocado.
                self.assertEqual(rio_events_path.read_text(encoding="utf-8"), rio_original)
                self.assertEqual(rio_events_path.stat().st_mtime_ns, rio_mtime)

                # data/teste/events.json criado com os 2 eventos válidos de «teste» e sem Curitiba.
                teste_events_path = raiz / "data" / "teste" / "events.json"
                self.assertTrue(teste_events_path.is_file())
                dados_teste = json.loads(teste_events_path.read_text(encoding="utf-8"))
                titulos = [e["title"] for e in dados_teste["events"]]
                self.assertEqual(len(titulos), 2)
                self.assertIn("Meetup de Python em Bairro Alfa", titulos)
                self.assertIn("AI Builders Vila Beta", titulos)
                self.assertNotIn("Conferência de IA em Curitiba", titulos)
                # Horários convertidos para o fuso Europe/Madrid (+02:00 no verão europeu).
                for ev in dados_teste["events"]:
                    self.assertTrue(ev["start"].endswith("+02:00"), ev["start"])

                # validar_cidade aprova data/teste/
                vocab = set(json.loads((raiz / "data" / "tags.json").read_text(encoding="utf-8"))["tags"])
                vocab_roles, cats = validar._vocab_roles(raiz)
                errs, cont = validar.validar_cidade(CIDADE_TESTE, vocab, vocab_roles, cats, raiz)
                self.assertEqual(errs, [])
                self.assertEqual(cont["tech"], 2)
        finally:
            importar.ROOT = original_root
            importar.fetch = original_fetch


class TestCorreioRoteamentoMultiCidade(unittest.TestCase):
    def test_correio_roteia_evento_para_outra_cidade_ativa(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            destinos = {
                "rio": {
                    "tech": raiz / "data" / "rio" / "events.json",
                    "roles": raiz / "data" / "rio" / "roles.json",
                },
                "teste": {
                    "tech": raiz / "data" / "teste" / "events.json",
                    "roles": raiz / "data" / "teste" / "roles.json",
                },
            }
            for cid in ("rio", "teste"):
                (raiz / "data" / cid).mkdir(parents=True)
                for arq in ("events.json", "roles.json"):
                    (raiz / "data" / cid / arq).write_text(
                        json.dumps({"updated": "2026-11-28", "events": []}),
                        encoding="utf-8",
                    )

            def modelo_fake(texto: str):
                return ([
                    {
                        "title": "Meetup IA no Rio",
                        "start": "2030-06-10T19:00:00-03:00",
                        "end": None,
                        "venue": "Hub Botafogo",
                        "address": "Rua da Matriz, 10",
                        "city": "Rio de Janeiro",
                        "format": "presencial",
                        "cost": "Grátis",
                        "url": "https://exemplo.org/ia-rio",
                        "description_pt": "Encontro de IA no Rio.",
                        "language": "pt",
                    },
                    {
                        "title": "Encuentro Python en Cidade Teste",
                        "start": "2030-06-12T19:00:00",
                        "end": None,
                        "venue": "Espaço Alfa",
                        "address": "Calle 1",
                        "city": "Bairro Alfa",
                        "format": "presencial",
                        "cost": "Grátis",
                        "url": "https://exemplo.org/py-teste",
                        "description_pt": "Encontro de Python na Cidade Teste.",
                        "language": "es",
                    },
                    {
                        "title": "Dev Meetup Curitiba",
                        "start": "2030-06-14T19:00:00-03:00",
                        "end": None,
                        "venue": "Centro CWB",
                        "address": "Rua X",
                        "city": "Curitiba",
                        "format": "presencial",
                        "cost": "Grátis",
                        "url": "https://exemplo.org/dev-cwb",
                        "description_pt": "Encontro em Curitiba.",
                        "language": "pt",
                    },
                ], 120, 40)

            caixa = correio.CaixaTrabalho(
                nome="Tech",
                user="agenda.rio.eventos@gmail.com",
                agenda="tech",
                mensagens=[("101", _email("Agenda da semana", "Tres eventos de tecnologia na semana"))],
            )
            relatorio, codigo = correio.rodar(
                [caixa],
                hoje=HOJE,
                destinos=destinos,
                abrir_redirect=lambda u: u,
                eventos_da_url=lambda u, a: ([], "sem json-ld"),
                modelo=modelo_fake,
                cidades=[CIDADE_RIO, CIDADE_TESTE],
            )
            self.assertEqual(codigo, 0, relatorio)
            rio_evs = json.loads(destinos["rio"]["tech"].read_text(encoding="utf-8"))["events"]
            teste_evs = json.loads(destinos["teste"]["tech"].read_text(encoding="utf-8"))["events"]
            self.assertEqual([e["title"] for e in rio_evs], ["Meetup IA no Rio"])
            self.assertEqual([e["title"] for e in teste_evs], ["Encuentro Python en Cidade Teste"])
            self.assertTrue(teste_evs[0]["start"].endswith("+02:00"), teste_evs[0]["start"])
            self.assertIn("fora do Rio: Dev Meetup Curitiba", relatorio)

    def test_bloco_lista_aceita_outra_cidade_ativa(self):
        bloco = "Banda Exemplo\nEspaço Alfa, Cidade Teste\nSaturday 15 June 2030\nhttps://www.songkick.com/concerts/999"
        cidade, descartar = correio._cidade_do_bloco(bloco, "https://www.songkick.com/concerts/999", bloco, cidades=[CIDADE_RIO, CIDADE_TESTE])
        self.assertFalse(descartar)
        self.assertEqual(cidade, "Cidade Teste")

    def test_interlagos_roteia_para_sp_e_circo_voador_fica_no_rio(self):
        cidades = validar.cidades_ativas()
        rio = next(c for c in cidades if c["id"] == "rio")
        sp = next(c for c in cidades if c["id"] == "sp")

        # Filtro direto do importador: Interlagos entra em SP e sai do Rio; Circo Voador/Lapa entra no Rio e sai de SP.
        ev_interlagos = {
            "title": "Festival em Interlagos",
            "start": "2030-07-10T16:00:00-03:00",
            "venue": "Autódromo de Interlagos",
            "city": "Interlagos",
            "format": "presencial",
            "cost": {"type": "pago", "text": "R$ 300"},
            "registration": "ingresso",
            "url": "https://exemplo.org/festival-interlagos",
            "tags": ["show"],
        }
        ev_circo = {
            "title": "Show no Circo Voador",
            "start": "2030-07-12T22:00:00-03:00",
            "venue": "Circo Voador",
            "address": "Rua dos Arcos, s/n - Lapa",
            "city": "Rio de Janeiro",
            "format": "presencial",
            "cost": {"type": "pago", "text": "R$ 90"},
            "registration": "ingresso",
            "url": "https://exemplo.org/show-circo-voador",
            "tags": ["show"],
        }
        lista_sp: list[dict] = []
        lista_rio: list[dict] = []
        self.assertEqual(importar.merge(lista_sp, dict(ev_interlagos), HOJE, set(), agenda="roles", cidade=sp), "novo")
        self.assertEqual(importar.merge(lista_rio, dict(ev_interlagos), HOJE, set(), agenda="roles", cidade=rio), "fora do Rio")
        self.assertEqual(importar.merge(lista_rio, dict(ev_circo), HOJE, set(), agenda="roles", cidade=rio), "novo")
        self.assertEqual(importar.merge(lista_sp, dict(ev_circo), HOJE, set(), agenda="roles", cidade=sp), "fora de SP")
        self.assertEqual([e["title"] for e in lista_sp], ["Festival em Interlagos"])
        self.assertEqual([e["title"] for e in lista_rio], ["Show no Circo Voador"])

        # Roteamento por bloco (newsletters)
        bloco_sp = "Festival de Música\nAutódromo de Interlagos\nSaturday 10 July 2030\nhttps://www.songkick.com/concerts/1001"
        cid_sp, desc_sp = correio._cidade_do_bloco(bloco_sp, "https://www.songkick.com/concerts/1001", bloco_sp, cidades=cidades)
        self.assertFalse(desc_sp)
        self.assertEqual(cid_sp, "São Paulo")

        bloco_rio = "Banda ao Vivo\nCirco Voador\nFriday 12 July 2030\nhttps://www.songkick.com/concerts/1002"
        cid_rio, desc_rio = correio._cidade_do_bloco(bloco_rio, "https://www.songkick.com/concerts/1002", bloco_rio, cidades=cidades)
        self.assertFalse(desc_rio)
        self.assertEqual(cid_rio, "Rio de Janeiro")

        # Roteamento fim-a-fim pelo correio: mesmo sem campo «city», Interlagos cai em data/sp/ e Circo Voador fica em data/rio/.
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            destinos = {
                "rio": {
                    "tech": raiz / "data" / "rio" / "events.json",
                    "roles": raiz / "data" / "rio" / "roles.json",
                },
                "sp": {
                    "tech": raiz / "data" / "sp" / "events.json",
                    "roles": raiz / "data" / "sp" / "roles.json",
                },
            }
            for cid in ("rio", "sp"):
                (raiz / "data" / cid).mkdir(parents=True)
                for arq in ("events.json", "roles.json"):
                    (raiz / "data" / cid / arq).write_text(
                        json.dumps({"updated": "2026-11-30", "events": []}),
                        encoding="utf-8",
                    )

            def modelo_fake(texto: str):
                return ([
                    {
                        "title": "Festival em Interlagos",
                        "start": "2030-07-10T16:00:00-03:00",
                        "end": None,
                        "venue": "Autódromo de Interlagos",
                        "address": "Av. Sen. Teotônio Vilela, 261",
                        "city": None,
                        "format": "presencial",
                        "cost": "R$ 300",
                        "url": "https://exemplo.org/festival-interlagos",
                        "description_pt": "Grande show e festival no Autódromo de Interlagos.",
                        "language": "pt",
                    },
                    {
                        "title": "Show no Circo Voador",
                        "start": "2030-07-12T22:00:00-03:00",
                        "end": None,
                        "venue": "Circo Voador",
                        "address": "Rua dos Arcos, s/n - Lapa",
                        "city": None,
                        "format": "presencial",
                        "cost": "R$ 90",
                        "url": "https://exemplo.org/show-circo-voador",
                        "description_pt": "Show ao vivo no Circo Voador.",
                        "language": "pt",
                    },
                ], 100, 30)

            caixa = correio.CaixaTrabalho(
                nome="Rolês",
                user="agenda.rio.roles@gmail.com",
                agenda="roles",
                mensagens=[("201", _email("Agenda de shows", "Festival em Interlagos e show no Circo Voador", para="agenda.rio.roles@gmail.com"))],
            )
            relatorio, codigo = correio.rodar(
                [caixa],
                hoje=HOJE,
                destinos=destinos,
                abrir_redirect=lambda u: u,
                eventos_da_url=lambda u, a: ([], "sem json-ld"),
                modelo=modelo_fake,
                cidades=cidades,
            )
            self.assertEqual(codigo, 0, relatorio)
            rio_roles = json.loads(destinos["rio"]["roles"].read_text(encoding="utf-8"))["events"]
            sp_roles = json.loads(destinos["sp"]["roles"].read_text(encoding="utf-8"))["events"]
            self.assertEqual([e["title"] for e in sp_roles], ["Festival em Interlagos"])
            self.assertEqual([e["title"] for e in rio_roles], ["Show no Circo Voador"])


class TestLimitesLumaPorCidade(unittest.TestCase):
    def _ics_luma(self, prefixo: str, n: int, cidade_txt: str) -> str:
        linhas = ["BEGIN:VCALENDAR", "VERSION:2.0"]
        for i in range(1, n + 1):
            linhas.extend([
                "BEGIN:VEVENT",
                f"SUMMARY:AI Meetup {prefixo} {i}",
                f"DTSTART:203008{i:02d}T190000Z",
                f"LOCATION:Hub {cidade_txt}",
                f"URL:https://luma.com/{prefixo}-{i}",
                f"DESCRIPTION:Get up-to-date information at: https://luma.com/{prefixo}-{i}",
                "END:VEVENT",
            ])
        linhas.append("END:VCALENDAR")
        return "\r\n".join(linhas) + "\r\n"

    def _pagina_luma(self, titulo: str, url: str, cidade_txt: str) -> str:
        doc = {
            "@context": "https://schema.org",
            "@type": "Event",
            "name": titulo,
            "startDate": "2030-08-05T19:00:00-03:00",
            "url": url,
            "description": f"Descrição completa da página Luma para {titulo} em {cidade_txt}.",
            "location": {
                "@type": "Place",
                "name": f"Hub {cidade_txt}",
                "address": {"@type": "PostalAddress", "addressLocality": cidade_txt},
            },
        }
        return f'<html><head><script type="application/ld+json">{json.dumps(doc)}</script></head><body></body></html>'

    def test_orcamento_luma_25_por_cidade_com_pausa_1s(self):
        cidades = validar.cidades_ativas()
        ics_rio = self._ics_luma("rio", 27, "Rio de Janeiro")
        ics_sp = self._ics_luma("sp", 27, "São Paulo")
        abertas_por_prefixo = {"rio": [], "sp": []}
        pausas: list[float] = []

        def fake_fetch(url: str, timeout: int = 20) -> str:
            if url == "https://api.lu.ma/ics/get?entity=calendar&id=cal-rio":
                return ics_rio
            if url == "https://api.lu.ma/ics/get?entity=calendar&id=cal-sp":
                return ics_sp
            if url.startswith("https://luma.com/rio-"):
                abertas_por_prefixo["rio"].append(url)
                return self._pagina_luma("AI Meetup rio", url, "Rio de Janeiro")
            if url.startswith("https://luma.com/sp-"):
                abertas_por_prefixo["sp"].append(url)
                return self._pagina_luma("AI Meetup sp", url, "São Paulo")
            raise AssertionError(f"URL inesperada: {url}")

        original_root = importar.ROOT
        original_fetch = importar.fetch
        original_sleep = importar.time.sleep
        try:
            with tempfile.TemporaryDirectory() as tmp:
                raiz = Path(tmp)
                (raiz / "config.json").write_text(json.dumps({"cidades": cidades}), encoding="utf-8")
                (raiz / "data").mkdir()
                (raiz / "data" / "tags.json").write_text((ROOT / "data" / "tags.json").read_text(encoding="utf-8"), encoding="utf-8")
                (raiz / "data" / "tags_roles.json").write_text((ROOT / "data" / "tags_roles.json").read_text(encoding="utf-8"), encoding="utf-8")
                for cid in ("rio", "sp"):
                    (raiz / "data" / cid).mkdir()
                    (raiz / "data" / cid / "events.json").write_text(json.dumps({"updated": "2026-11-30", "events": []}), encoding="utf-8")

                fontes = raiz / "fontes.json"
                fontes.write_text(json.dumps({"fontes": [
                    {"id": "luma:rio-teste", "nome": "Luma Rio", "cidade": "rio", "tipo": "ics", "url": "https://api.lu.ma/ics/get?entity=calendar&id=cal-rio"},
                    {"id": "luma:sp-teste", "nome": "Luma SP", "cidade": "sp", "tipo": "ics", "url": "https://api.lu.ma/ics/get?entity=calendar&id=cal-sp"},
                ]}), encoding="utf-8")

                importar.ROOT = raiz
                importar.fetch = fake_fetch
                importar.time.sleep = lambda seg: pausas.append(seg)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = importar.main(["--agenda", "tech", "--fontes", str(fontes)])

                self.assertEqual(code, 0, buf.getvalue())
                # Cada cidade recebe seu próprio teto de 25 páginas (não um teto global de 25).
                self.assertEqual(len(abertas_por_prefixo["rio"]), importar.MAX_PAGINAS_LUMA)
                self.assertEqual(len(abertas_por_prefixo["sp"]), importar.MAX_PAGINAS_LUMA)
                # Pausa de 1s entre pedidos consecutivos dentro de cada cidade (24 pausas por cidade).
                self.assertEqual(pausas, [importar.PAUSA_PAGINAS_LUMA] * (2 * (importar.MAX_PAGINAS_LUMA - 1)))
        finally:
            importar.ROOT = original_root
            importar.fetch = original_fetch
            importar.time.sleep = original_sleep

    def test_luma_jsonld_roles_respeita_429_e_limite_por_cidade(self):
        import urllib.error

        cidades = validar.cidades_ativas()

        def lista_html(prefixo: str, n: int, cidade_txt: str) -> str:
            itens = []
            for i in range(1, n + 1):
                itens.append({
                    "@type": "Event",
                    "name": f"Show de Jazz {prefixo} {i}",
                    "startDate": f"2030-08-{i:02d}T20:00:00-03:00",
                    "url": f"https://luma.com/{prefixo}-role-{i}",
                    "location": {
                        "@type": "Place",
                        "name": f"Bar {cidade_txt}",
                        "address": {"@type": "PostalAddress", "addressLocality": cidade_txt},
                    },
                })
            doc = {"@context": "https://schema.org", "@type": "ItemList", "itemListElement": itens}
            return f'<html><head><script type="application/ld+json">{json.dumps(doc)}</script></head><body></body></html>'

        abertas_rio: list[str] = []
        abertas_sp: list[str] = []
        pausas: list[float] = []

        def fake_fetch(url: str, timeout: int = 20) -> str:
            if url == "https://luma.com/robots.txt":
                return "User-agent: *\nAllow: /\n"
            if url == "https://luma.com/rio":
                return lista_html("rio", 5, "Rio de Janeiro")
            if url == "https://luma.com/saopaulo":
                return lista_html("sp", 27, "São Paulo")
            if url.startswith("https://luma.com/rio-role-"):
                abertas_rio.append(url)
                if len(abertas_rio) == 2:
                    raise urllib.error.HTTPError(url, 429, "Too Many Requests", email.message.EmailMessage(), None)
                return self._pagina_luma("Show de Jazz rio", url, "Rio de Janeiro")
            if url.startswith("https://luma.com/sp-role-"):
                abertas_sp.append(url)
                return self._pagina_luma("Show de Jazz sp", url, "São Paulo")
            raise AssertionError(f"URL inesperada: {url}")

        original_root = importar.ROOT
        original_fetch = importar.fetch
        original_sleep = importar.time.sleep
        try:
            with tempfile.TemporaryDirectory() as tmp:
                raiz = Path(tmp)
                (raiz / "config.json").write_text(json.dumps({"cidades": cidades}), encoding="utf-8")
                (raiz / "data").mkdir()
                (raiz / "data" / "tags.json").write_text((ROOT / "data" / "tags.json").read_text(encoding="utf-8"), encoding="utf-8")
                (raiz / "data" / "tags_roles.json").write_text((ROOT / "data" / "tags_roles.json").read_text(encoding="utf-8"), encoding="utf-8")
                for cid in ("rio", "sp"):
                    (raiz / "data" / cid).mkdir()
                    (raiz / "data" / cid / "roles.json").write_text(json.dumps({"updated": "2026-11-30", "events": []}), encoding="utf-8")

                fontes = raiz / "fontes_roles.json"
                fontes.write_text(json.dumps({"fontes": [
                    {"id": "luma:rio", "nome": "Luma (Rio)", "cidade": "rio", "tipo": "jsonld", "url": "https://luma.com/rio", "ativo": True},
                    {"id": "luma:sp", "nome": "Luma (SP)", "cidade": "sp", "tipo": "jsonld", "url": "https://luma.com/saopaulo", "ativo": True},
                ]}), encoding="utf-8")

                importar.ROOT = raiz
                importar.fetch = fake_fetch
                importar.time.sleep = lambda seg: pausas.append(seg)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = importar.main(["--agenda", "roles", "--fontes", str(fontes)])

                self.assertEqual(code, 0, buf.getvalue())
                # Rio parou no 429 na 2a página (não tentou 3, 4, 5).
                self.assertEqual(len(abertas_rio), 2)
                # SP ainda teve seu orçamento próprio de 25 páginas.
                self.assertEqual(len(abertas_sp), importar.MAX_PAGINAS_LUMA)
                # Pausas: 1 pausa no Rio (antes da 2a) + 24 pausas em SP.
                self.assertEqual(len(pausas), 1 + (importar.MAX_PAGINAS_LUMA - 1))
                self.assertTrue(all(p == importar.PAUSA_PAGINAS_LUMA for p in pausas))
        finally:
            importar.ROOT = original_root
            importar.fetch = original_fetch
            importar.time.sleep = original_sleep

    def test_luma_sp_jsonld_tech_filtra_so_eventos_tech(self):
        cidades = validar.cidades_ativas()
        doc = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "itemListElement": [
                {
                    "@type": "Event",
                    "name": "AI & Cloud Builders SP",
                    "startDate": "2030-08-10T19:00:00-03:00",
                    "url": "https://luma.com/ai-builders-sp",
                    "location": {
                        "@type": "Place",
                        "name": "Cubo Itaú",
                        "address": {"@type": "PostalAddress", "addressLocality": "São Paulo"},
                    },
                },
                {
                    "@type": "Event",
                    "name": "Happy Hour de Sexta na Vila Madalena",
                    "startDate": "2030-08-11T20:00:00-03:00",
                    "url": "https://luma.com/happy-hour-sp",
                    "location": {
                        "@type": "Place",
                        "name": "Bar Vila Madalena",
                        "address": {"@type": "PostalAddress", "addressLocality": "São Paulo"},
                    },
                },
            ],
        }
        pagina_lista = f'<html><head><script type="application/ld+json">{json.dumps(doc)}</script></head><body></body></html>'
        abertas: list[str] = []

        def fake_fetch(url: str, timeout: int = 20) -> str:
            if url == "https://luma.com/robots.txt":
                return "User-agent: *\nAllow: /\n"
            if url == "https://luma.com/saopaulo":
                return pagina_lista
            if url == "https://luma.com/ai-builders-sp":
                abertas.append(url)
                return self._pagina_luma("AI & Cloud Builders SP", url, "São Paulo")
            raise AssertionError(f"URL inesperada: {url}")

        original_root = importar.ROOT
        original_fetch = importar.fetch
        try:
            with tempfile.TemporaryDirectory() as tmp:
                raiz = Path(tmp)
                (raiz / "config.json").write_text(json.dumps({"cidades": cidades}), encoding="utf-8")
                (raiz / "data").mkdir()
                (raiz / "data" / "tags.json").write_text((ROOT / "data" / "tags.json").read_text(encoding="utf-8"), encoding="utf-8")
                (raiz / "data" / "tags_roles.json").write_text((ROOT / "data" / "tags_roles.json").read_text(encoding="utf-8"), encoding="utf-8")
                for cid in ("rio", "sp"):
                    (raiz / "data" / cid).mkdir()
                    (raiz / "data" / cid / "events.json").write_text(json.dumps({"updated": "2026-11-30", "events": []}), encoding="utf-8")

                fontes = raiz / "fontes.json"
                fontes.write_text(json.dumps({"fontes": [
                    {"id": "luma:sp", "nome": "Luma São Paulo (Luma)", "cidade": "sp", "tipo": "jsonld", "url": "https://luma.com/saopaulo"},
                ]}), encoding="utf-8")

                importar.ROOT = raiz
                importar.fetch = fake_fetch
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = importar.main(["--agenda", "tech", "--fontes", str(fontes)])

                self.assertEqual(code, 0, buf.getvalue())
                sp_evs = json.loads((raiz / "data" / "sp" / "events.json").read_text(encoding="utf-8"))["events"]
                self.assertEqual([e["title"] for e in sp_evs], ["AI & Cloud Builders SP"])
                self.assertEqual(abertas, ["https://luma.com/ai-builders-sp"])
        finally:
            importar.ROOT = original_root
            importar.fetch = original_fetch


class TestMigracaoESite(unittest.TestCase):
    def test_migracao_supabase_cidade_existe(self):
        mig = ROOT / "supabase" / "migrations" / "20261129_feedback_cidade.sql"
        self.assertTrue(mig.is_file())
        sql = mig.read_text(encoding="utf-8").lower()
        self.assertIn("alter table", sql)
        self.assertIn("feedback", sql)
        self.assertIn("cidade", sql)
        self.assertIn("default 'rio'", sql)

    def test_index_sem_riotech_hardcoded_e_envia_cidade_no_feedback(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("<title>Agenda RioTech</title>", html)
        self.assertNotIn("og:title\" content=\"Agenda RioTech\"", html)
        self.assertIn("cidade: CIDADE.id", html)
        self.assertIn('id="city-switcher"', html)
        self.assertIn('id="title-sigla"', html)


if __name__ == "__main__":
    unittest.main()
