"""Testes da agenda Rolês, sem rede. Rodar com: python -m unittest discover -s scripts"""
import datetime as dt
import json
import unittest
from pathlib import Path

import importar
import validar

FIX = Path(__file__).parent / "fixtures"
RIO = validar.FUSO


class TestRoles(unittest.TestCase):
    def test_jsonld_aninhado_e_meia_noite(self):
        page = (FIX / "roles_lista.html").read_text(encoding="utf-8")
        eventos = importar.events_from_page(page, "https://exemplo.org/lista", "roles")
        self.assertEqual(len(eventos), 1)
        ev = eventos[0]
        self.assertEqual(ev["url"], "https://exemplo.org/samba")
        self.assertEqual(ev["start"], "2030-05-02T22:00:00-03:00")
        self.assertEqual(ev["end"], "2030-05-03T04:00:00-03:00")
        self.assertIn("samba-roda", ev["tags"])
        self.assertEqual(ev["categoria"], "festas")
        self.assertEqual(ev["bairro"], "Lapa")
        self.assertEqual(ev["cost"]["type"], "gratis")
        self.assertFalse(validar.termina_antes(ev))

    def test_ical_de_role(self):
        evs = importar.ics_events((FIX / "roles_calendario.ics").read_text(encoding="utf-8"), agenda="roles")
        self.assertEqual(len(evs), 1)
        # 19:00 UTC = 16:00 no Rio
        self.assertEqual(evs[0]["start"], "2030-05-06T16:00:00-03:00")
        self.assertEqual(evs[0]["end"], "2030-05-06T21:00:00-03:00")
        self.assertIn("idiomas", evs[0]["tags"])
        self.assertEqual(evs[0]["idioma"], "multi")
        self.assertEqual(evs[0]["bairro"], "Botafogo")
        self.assertEqual(evs[0]["cost"]["type"], "gratis")

    def test_dedup_prefere_pagina_oficial(self):
        lista = []
        hoje = dt.date(2030, 1, 1)
        base = {
            "title": "Mundo Lingo Rio - Botafogo",
            "start": "2030-05-06T19:00:00-03:00",
            "venue": "Bar Bukowski",
            "url": "https://www.meetup.com/mundo-lingo-rio/events/1/",
            "tags": ["idiomas"],
            "categoria": "comunidades",
            "format": "presencial",
            "city": "Rio de Janeiro",
        }
        self.assertEqual(importar.merge(lista, base, hoje, set(), agenda="roles"), "novo")
        oficial = dict(base)
        oficial["title"] = "Mundo Lingo Botafogo"
        oficial["url"] = "https://exemplo.org/oficial"
        oficial["description"] = {"pt": "Intercâmbio no Botafogo."}
        self.assertEqual(importar.merge(lista, oficial, hoje, set(), agenda="roles"), "completado")
        self.assertEqual(len(lista), 1)
        self.assertEqual(lista[0]["url"], "https://exemplo.org/oficial")
        self.assertIn("https://www.meetup.com/mundo-lingo-rio/events/1/", lista[0]["urls"])

    def test_lugar_diferente_nao_junta(self):
        a = {"title": "Roda de samba", "start": "2030-05-02T19:00:00-03:00", "venue": "Pedra do Sal"}
        b = {"title": "Roda de samba", "start": "2030-05-02T19:30:00-03:00", "venue": "Fundição Progresso"}
        self.assertFalse(importar.mesmo_role(a, b))

    def test_rrule_semanal_e_mensal(self):
        segunda = dt.date(2026, 11, 12)
        dias = importar.dias_da_regra("FREQ=WEEKLY;BYDAY=MO", segunda, segunda + dt.timedelta(days=28))
        self.assertEqual(dias, [dt.date(2026, 11, 16), dt.date(2026, 11, 23), dt.date(2026, 11, 30), dt.date(2026, 12, 7)])
        domingos = importar.dias_da_regra("FREQ=MONTHLY;BYDAY=2SU", dt.date(2026, 11, 1), dt.date(2026, 12, 1))
        self.assertEqual(domingos, [dt.date(2026, 11, 8)])
        self.assertIsNone(validar.erro_rrule("FREQ=WEEKLY;BYDAY=MO,TH"))
        self.assertIsNotNone(validar.erro_rrule("FREQ=DAILY;BYDAY=MO"))
        self.assertIsNotNone(validar.erro_rrule("FREQ=WEEKLY"))

    def test_fixo_cruza_meia_noite(self):
        fixo = {
            "id": "pedra",
            "title": "Roda",
            "rrule": "FREQ=WEEKLY;BYDAY=MO",
            "time": "19:00",
            "end_time": "00:00",
            "url": "https://exemplo.org/pedra",
            "tags": ["samba-roda"],
            "categoria": "festas",
            "format": "presencial",
            "cost": {"type": "gratis"},
            "registration": "livre",
        }
        hoje = dt.date(2026, 11, 12)
        agora = dt.datetime(2026, 11, 12, 8, 0, tzinfo=RIO)
        ocorrencias = importar.expandir_fixo(fixo, hoje, semanas=4, agora=agora)
        self.assertEqual(len(ocorrencias), 4)
        self.assertEqual(ocorrencias[0]["start"], "2026-11-16T19:00:00-03:00")
        self.assertEqual(ocorrencias[0]["end"], "2026-11-17T00:00:00-03:00")
        self.assertTrue(ocorrencias[0]["fixo"])
        self.assertFalse(validar.termina_antes(ocorrencias[0]))

    def test_fim_antes_do_inicio(self):
        self.assertTrue(validar.termina_antes({
            "start": "2030-05-02T22:00:00-03:00",
            "end": "2030-05-02T21:00:00-03:00",
        }))
        self.assertFalse(validar.termina_antes({
            "start": "2030-05-02T22:00:00-03:00",
            "end": "2030-05-03T04:00:00-03:00",
        }))

    def test_agenda_cultural_nao_grava_fim_as_20h(self):
        """Show que começa às 20:00 ou depois não pode terminar às 20:00 do mesmo dia."""
        def pagina(inicio, fim, slug):
            return (
                '<script type="application/ld+json">'
                '{"@type":"Event","name":"Show no Rio",'
                f'"startDate":"{inicio}","endDate":"{fim}",'
                '"location":{"@type":"Place","name":"Qualistage",'
                '"address":{"addressLocality":"Rio de Janeiro"}},'
                f'"url":"https://agendaculturalriodejaneiro.com/events/{slug}"}}'
                "</script>"
            )

        def ler(inicio, fim, slug):
            url = f"https://agendaculturalriodejaneiro.com/events/{slug}"
            return importar.events_from_page(pagina(inicio, fim, slug), url, "roles")[0]

        gandelman = ler(
            "2026-12-03T20:30:00-03:00", "2026-12-03T20:00:00-03:00",
            "leo-gandelman-lancamento-do-album-cosmos",
        )
        self.assertEqual(gandelman["start"], "2026-12-03T20:30:00-03:00")
        self.assertIsNone(gandelman["end"])
        igual = ler(
            "2026-12-05T20:00:00-03:00", "2026-12-05T20:00:00-03:00",
            "capital-inicial-turne-musica-urbana-no-rio-de-janeiro",
        )
        self.assertIsNone(igual["end"])
        madrugada = ler(
            "2026-12-04T22:00:00-03:00", "2026-12-05T02:00:00-03:00",
            "matue-e-brandao-no-espaco-hall",
        )
        self.assertEqual(madrugada["end"], "2026-12-05T02:00:00-03:00")
        for ev in (gandelman, igual, madrugada):
            self.assertFalse(validar.termina_antes(ev))
        hoje = dt.date(2026, 11, 29)
        lista = []
        bruto = {
            "title": "Geriatricus — A Caminho da Cura no Qualistage",
            "start": "2026-12-04T21:30:00-03:00",
            "end": "2026-12-04T20:00:00-03:00",
            "venue": "Qualistage",
            "city": "Rio de Janeiro",
            "format": "presencial",
            "url": "https://agendaculturalriodejaneiro.com/events/geriatricus-a-caminho-da-cura-no-qualistage",
            "fonte": "agendacultural:shows",
            "via": "feed",
            "tags": ["shows"],
            "categoria": "shows",
        }
        ja_gravado = dict(bruto)
        self.assertEqual(importar.merge(lista, bruto, hoje, set(), agenda="roles"), "novo")
        self.assertEqual(len(lista), 1)
        self.assertIsNone(lista[0]["end"])
        self.assertEqual(lista[0]["start"], "2026-12-04T21:30:00-03:00")
        gravados = [
            {"title": "Show válido", "start": "2026-12-04T21:00:00-03:00", "end": "2026-12-05T01:00:00-03:00", "url": "https://exemplo.org/ok"},
            ja_gravado,
            {"title": "RioTech Happy Hour", "start": "2026-12-02T18:00:00-03:00", "end": "2026-12-02T21:00:00-03:00", "url": "https://exemplo.org/happy"},
        ]
        self.assertTrue(importar.limpar_fins_invertidos(gravados))
        self.assertEqual(len(gravados), 3)
        self.assertEqual(gravados[0]["end"], "2026-12-05T01:00:00-03:00")
        self.assertIsNone(gravados[1]["end"])
        self.assertEqual(gravados[2]["title"], "RioTech Happy Hour")
        self.assertFalse(importar.limpar_fins_invertidos(gravados))

    def test_fonte_robots_tos_e_jsonld(self):
        robots = "User-agent: *\nDisallow: /privado\nAllow: /\n"
        pagina = (FIX / "roles_lista.html").read_text(encoding="utf-8")
        ok, motivo = importar.fonte_aceitavel(
            {"tipo": "jsonld", "url": "https://exemplo.org/rio"}, robots, pagina)
        self.assertTrue(ok, motivo)
        ok, motivo = importar.fonte_aceitavel(
            {"tipo": "jsonld", "url": "https://exemplo.org/privado/x"}, robots, pagina)
        self.assertFalse(ok)
        ok, motivo = importar.fonte_aceitavel(
            {"tipo": "jsonld", "url": "https://exemplo.org/rio"}, robots, "<html>sem dados</html>")
        self.assertFalse(ok)
        self.assertIn("JSON-LD", motivo)
        ok, motivo = importar.fonte_aceitavel(
            {"tipo": "url", "url": "https://exemplo.org/rio"},
            robots, pagina, termos="You may not use any robots, botnets, scrapers or spiders.")
        self.assertFalse(ok)
        self.assertIn("ToS", motivo)
        ics = (FIX / "roles_calendario.ics").read_text(encoding="utf-8")
        ok, motivo = importar.fonte_aceitavel(
            {"tipo": "ics", "url": "https://www.meetup.com/grupo/events/ical/"},
            "User-agent: *\nDisallow: /api/\n", ics,
            termos="screen scraping is forbidden")
        self.assertTrue(ok, motivo)
        ok, _motivo = importar.fonte_aceitavel(
            {"tipo": "manual", "url": "https://www.internations.org/rio", "nota": "só membros"},
            "", "")
        self.assertFalse(ok)

    def test_fixo_sem_fonte_falha(self):
        vocab, categorias = validar._vocab_roles()
        dados = {"updated": "2026-11-12", "events": [{
            "id": "x", "title": "X", "rrule": "FREQ=WEEKLY;BYDAY=MO", "time": "19:00",
            "format": "presencial", "cost": {"type": "gratis"}, "registration": "livre",
            "url": "https://exemplo.org/x", "verificado_em": "2026-11-12",
            "tags": ["samba-roda"], "categoria": "festas",
        }]}
        erros = validar.erros_fixos(dados, vocab, categorias)
        self.assertTrue(any("fonte" in e for e in erros), erros)

    def test_issue_escolhe_agenda(self):
        corpo = "### Agenda\n\nRolês\n\n### Categoria\n\nFestas\n\n### Link do evento\n\nhttps://exemplo.org/e\n"
        agenda, categoria = importar.agenda_e_categoria(corpo)
        self.assertEqual(agenda, "roles")
        self.assertEqual(categoria, "festas")
        agenda, categoria = importar.agenda_e_categoria("### Agenda\n\nTech\n")
        self.assertEqual(agenda, "tech")
        self.assertIsNone(categoria)

    def test_lista_nao_herda_a_meta_da_pagina(self):
        page = """<html><head>
        <meta property="og:description" content="Descubra os eventos mais badalados em Rio de Janeiro">
        <script type="application/ld+json">{"@context":"https://schema.org","@type":"ItemList",
         "itemListElement":[{"item":{"@type":"Event","name":"Roda de samba",
           "startDate":"2030-06-01T20:00:00-03:00","url":"https://exemplo.org/outra",
           "location":{"@type":"Place","name":"Lapa","address":"Rua da Lapa"}}}]}
        </script></head></html>"""
        ev = importar.events_from_page(page, "https://exemplo.org/lista", "roles")[0]
        self.assertEqual(ev.get("description"), {})
        self.assertIn("samba-roda", ev["tags"])

    def test_game_night_digital_nao_e_tabuleiro(self):
        tags, categoria = importar.classificar_roles(
            "Game Night: mostra de jogos e cultura digital"
        )
        self.assertIn("nerd-geek", tags)
        self.assertNotIn("jogos-tabuleiro", tags)
        self.assertEqual(categoria, "comunidades")
        tags, categoria = importar.classificar_roles("Game night de jogos de tabuleiro")
        self.assertEqual(tags, ["jogos-tabuleiro"])
        self.assertEqual(categoria, "comunidades")
        tags, categoria = importar.classificar_roles("Games, tecnologia e cultura digital. Game Night")
        self.assertEqual(tags, ["nerd-geek"])
        self.assertEqual(categoria, "comunidades")
        self.assertEqual(importar.classificar_roles("people show up to the happy hour")[0], [])

    def test_concerto_e_de_graca(self):
        tags, categoria = importar.classificar_roles("Rock concert at the beach, free entry")
        self.assertEqual(categoria, "shows")
        self.assertEqual(tags[0], "shows")
        self.assertIn("rock", tags)
        self.assertIn("de-graca", tags)
        tags, categoria = importar.classificar_roles("Roda de samba gratuita na praia")
        self.assertEqual(categoria, "festas")
        self.assertIn("samba-roda", tags)
        self.assertIn("de-graca", tags)
        tags, categoria = importar.classificar_roles("Show gratuito na rua")
        self.assertEqual(categoria, "shows")
        self.assertIn("de-graca", tags)
        tags, _categoria = importar.classificar_roles(
            "Exposicao gratuita na Rua Marques de Abrantes"
        )
        self.assertNotIn("de-graca", tags)
        self.assertFalse(importar.marca_de_graca("Rua do Riachuelo, entrada gratuita"))
        self.assertTrue(importar.marca_de_graca("na praia", gratis=True))
        raiz = Path(__file__).resolve().parents[1]
        dados = json.loads((raiz / "data" / "tags_roles.json").read_text(encoding="utf-8"))
        self.assertEqual(dados["tags"]["shows"]["pt"], "Música ao vivo")
        self.assertEqual(dados["tags"]["de-graca"]["pt"], "De graça")
        shows = next(c for c in dados["categories"] if c["id"] == "shows")
        self.assertEqual(shows["label"]["pt"], "Música ao vivo")


if __name__ == "__main__":
    unittest.main()


class TestShows(__import__("unittest").TestCase):
    def test_shows_e_festivais(self):
        import importar
        self.assertEqual(importar.classificar_roles("Show do Seal no Qualistage"), (["shows"], "shows"))
        self.assertEqual(importar.classificar_roles("Rio Blues Festival")[1], "shows")
        self.assertIn("festival-musica", importar.classificar_roles("Rio Blues Festival")[0])
        self.assertEqual(importar.classificar_roles("Festival de cinema do Rio")[1], "cinema")
        self.assertNotIn("shows", importar.classificar_roles("city tour pelo centro")[0])

    def test_titulos_sem_show_e_natal_fica_de_fora(self):
        import importar
        self.assertEqual(importar.classificar_roles("Ponto de Equilíbrio no Circo Voador")[1], "shows")
        self.assertEqual(importar.classificar_roles("Zé Renato — 50 anos no Teatro Rival")[1], "shows")
        self.assertEqual(importar.classificar_roles("Festa Derretida")[1], "festas")
        self.assertIn("festa-popular", importar.classificar_roles("Festa Derretida")[0])
        self.assertEqual(importar.classificar_roles("Baile do Porto")[1], "festas")
        fonte_shows = {"categoria_padrao": "shows"}
        for titulo in (
            "Eek-A-Mouse no Rio de Janeiro",
            "Arpak & Vici e Caio Ocean no Acervo",
            "Revoada no Macuna",
            "SVRVRV leva Bridge BR Tour à Praça XV",
        ):
            tags, cat = importar.classificar_roles(titulo)
            ev = {"title": titulo, "tags": tags, "categoria": cat}
            self.assertTrue(importar.aplicar_padrao(ev, fonte_shows), titulo)
            self.assertEqual(ev["categoria"], "shows", titulo)
            self.assertIn("shows", ev["tags"], titulo)
        natal = {
            "title": "Natal Toy Story no Via Parque Shopping",
            "tags": [],
            "categoria": None,
        }
        self.assertEqual(importar.classificar_roles(natal["title"]), ([], None))
        self.assertFalse(importar.aplicar_padrao(natal, fonte_shows))
        self.assertFalse(natal.get("tags"))
        self.assertTrue(importar.fora_do_tema_roles("Mega bazar de artesanato no centro"))
        self.assertTrue(importar.fora_do_tema_roles("Passeio de helicóptero na Lagoa"))
        self.assertTrue(importar.fora_do_tema_roles("Cantata de Natal na igreja"))

    def test_jsonld_com_trp_quebrado_ainda_le_evento(self):
        """TranslatePress cola aspas no atributo e quebra o JSON-LD bruto."""
        import importar
        page = """
        <script type="application/ld+json">
        {
          "@context": "http://schema.org",
          "@type": "Event",
          "startDate": "2030-12-20T19:00:00-03:00",
          "endDate": "2030-12-20T21:00:00-03:00",
          "name": "<trp-post-container data-trp-post-id="52045">Rodrigo Teaser no Qualistage</trp-post-container>",
          "url": "https://agendaculturalriodejaneiro.com/events/rodrigo-teaser-no-qualistage/",
          "location": {"@type": "Place", "name": "Qualistage",
            "address": {"addressLocality": "Rio de Janeiro"}}
        }
        </script>
        """
        evs = importar.events_from_page(
            page, "https://agendaculturalriodejaneiro.com/agenda-qualistage-2/", "roles"
        )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["title"], "Rodrigo Teaser no Qualistage")
        self.assertEqual(evs[0]["categoria"], "shows")


class TestAgendaCultural(__import__("unittest").TestCase):
    def test_preco_zero_e_titulo(self):
        import importar
        ld = {"@type": "Event", "name": "Tom Ribeira lança o EP %26#8220;Vovóvovô’’", "startDate": "2026-12-11T18:00:00-03:00",
              "url": "https://agendaculturalriodejaneiro.com/events/tom-ribeira/", "offers": {"price": "0"},
              "location": {"name": "Galpão Ladeira das Artes"}}
        ev = importar.from_jsonld(ld, "https://agendaculturalriodejaneiro.com/shows-rio-de-janeiro-musica-concertos/", {}, agenda="roles")
        self.assertEqual(ev["title"], "Tom Ribeira lança o EP “Vovóvovô’’")
        self.assertNotEqual(ev["cost"]["type"], "gratis")
        ld["description"] = "Entrada gratuita, sem reserva."
        ev = importar.from_jsonld(ld, "https://agendaculturalriodejaneiro.com/x/", {}, agenda="roles")
        self.assertEqual(ev["cost"]["type"], "gratis")

    def test_completar_nao_poe_fim_antes_do_inicio(self):
        import importar
        base = {"start": "2026-11-29T17:00:00-03:00"}
        importar._completar_campos(base, {"end": "2026-11-29T17:00:00-03:00"})
        self.assertNotIn("end", base)
        importar._completar_campos(base, {"end": "2026-11-29T23:00:00-03:00"})
        self.assertEqual(base["end"], "2026-11-29T23:00:00-03:00")


class TestAgendaCulturalRegras(unittest.TestCase):
    """Preço, duplicata e exposição só na fonte agendacultural:*."""

    @classmethod
    def setUpClass(cls):
        page = (FIX / "agendacultural_lista.html").read_text(encoding="utf-8")
        cls.por_nome = {
            ev["title"]: ev
            for ev in importar.events_from_page(
                page, "https://agendaculturalriodejaneiro.com/shows-rio-de-janeiro-musica-concertos/", "roles"
            )
        }

    def test_preco_no_fixture(self):
        pago = self.por_nome["Seal no Qualistage"]
        self.assertEqual(pago["cost"], {"type": "pago", "text": "A partir de R$ 297,50"})
        self.assertEqual(pago["registration"], "ingresso")
        porta = self.por_nome["Noite na porta"]
        self.assertEqual(porta["cost"], {"type": "pago", "text": "R$ 80"})
        self.assertEqual(porta["registration"], "ingresso")
        faixa = self.por_nome["Turnê com meia-entrada"]
        self.assertEqual(faixa["cost"]["type"], "pago")
        self.assertEqual(
            faixa["cost"]["text"],
            "Meia-entrada entre R$ 100 e R$ 180; inteira entre R$ 200 e R$ 360",
        )
        self.assertEqual(self.por_nome["Roda na praça"]["cost"], {"type": "gratis", "text": "Grátis"})
        self.assertEqual(self.por_nome["Roda na praça"]["registration"], "livre")
        franca = self.por_nome["Abolicionistas no museu"]
        self.assertEqual(franca["cost"]["type"], "gratis")
        queen = self.por_nome["Queen e Beatles"]
        self.assertEqual(queen["cost"], {"type": "pago", "text": "A partir de R$ 51,50"})
        self.assertNotEqual(queen["cost"]["type"], "gratis")
        sem = self.por_nome["Break Free sem preço"]
        self.assertEqual(sem["cost"], {"type": "desconhecido", "text": None})

    def test_exposicao_sai_de_cinema_mostra_de_cinema_fica(self):
        franca = self.por_nome["Abolicionistas no museu"]
        self.assertEqual(franca["categoria"], "cultura")
        self.assertIn("exposicoes", franca["tags"])
        self.assertNotIn("mostras", franca["tags"])
        galeria = self.por_nome["Mostra na galeria"]
        self.assertEqual(galeria["categoria"], "cultura")
        self.assertEqual(galeria["tags"], ["exposicoes"])
        cinema = self.por_nome["Mostra de cinema no museu"]
        self.assertEqual(cinema["categoria"], "cinema")
        self.assertIn("festivais", cinema["tags"])

    def test_outra_fonte_nao_pega_preco_nem_categoria(self):
        page = """<script type="application/ld+json">{"@type":"Event","name":"Mostra no museu",
            "startDate":"2030-06-01T18:00:00-03:00","url":"https://exemplo.org/mostra",
            "description":"Mostra no museu. Ingressos: A partir de R$ 40. Entrada franca não, é pago."}
            </script>"""
        ev = importar.events_from_page(page, "https://exemplo.org/mostra", "roles")[0]
        self.assertEqual(ev["categoria"], "cinema")
        self.assertNotEqual(ev["cost"]["type"], "pago")
        ev["fonte"] = "meetup:rio"
        self.assertFalse(importar.aplicar_agendacultural(ev))
        self.assertEqual(ev["categoria"], "cinema")
        self.assertNotEqual(ev["cost"]["type"], "pago")
        ev["fonte"] = "agendacultural:gratuitos"
        self.assertTrue(importar.aplicar_agendacultural(ev))
        self.assertEqual(ev["categoria"], "cultura")
        self.assertEqual(ev["cost"], {"type": "pago", "text": "A partir de R$ 40"})
        self.assertIn("exposicoes", ev["tags"])
        self.assertNotIn("mostras", ev["tags"])

    def test_jazz_room_e_baile_viram_um(self):
        jazz_a = {
            "title": "The Jazz Room celebra Frank Sinatra e Louis Armstrong em noite intimista no Teatro Rival",
            "start": "2026-12-04",
            "venue": "Teatro Rival Petrobras",
            "url": "https://agendaculturalriodejaneiro.com/events/jazz-a",
            "format": "presencial", "fonte": "agendacultural:shows",
            "cost": {"type": "desconhecido", "text": None}, "registration": "inscricao",
            "tags": ["shows"], "categoria": "shows",
        }
        jazz_b = {
            "title": "The Jazz Room: Um Tributo a Frank Sinatra e Louis Armstrong no TEATRO RIVAL PETROBRAS",
            "start": "2026-12-04T19:30:00-03:00", "time_known": True,
            "venue": "Teatro Rival Petrobras",
            "url": "https://agendaculturalriodejaneiro.com/events/jazz-b",
            "format": "presencial", "fonte": "agendacultural:shows",
            "resumo": {"pt": "Tributo."},
            "cost": {"type": "desconhecido", "text": None}, "registration": "inscricao",
            "tags": ["shows"], "categoria": "shows",
        }
        baile_a = {
            "title": "Baile do 2A aposta em funk e pagode em locação secreta no Rio",
            "start": "2026-12-05T22:00:00-03:00", "time_known": True,
            "venue": "Locação secreta em Rio de Janeiro",
            "url": "https://agendaculturalriodejaneiro.com/events/baile-a",
            "format": "presencial", "fonte": "agendacultural:shows",
            "cost": {"type": "desconhecido", "text": None}, "registration": "inscricao",
            "tags": ["funk"], "categoria": "festas",
        }
        baile_b = {
            "title": "Baile do 2A mistura funk e pagode em festa secreta no Rio",
            "start": "2026-12-05T22:00:00-03:00", "time_known": True,
            "venue": "Locação secreta em Rio de Janeiro - RJ, Brasil",
            "url": "https://agendaculturalriodejaneiro.com/events/baile-b",
            "format": "presencial", "fonte": "agendacultural:fim-de-semana",
            "resumo": {"pt": "Festa secreta."},
            "cost": {"type": "desconhecido", "text": None}, "registration": "inscricao",
            "tags": ["funk"], "categoria": "festas",
        }
        self.assertTrue(importar.mesmo_agendacultural(jazz_a, jazz_b))
        self.assertTrue(importar.mesmo_agendacultural(baile_a, baile_b))
        juntos = importar.colapsar_agendacultural([jazz_a, jazz_b, baile_a, baile_b])
        self.assertEqual(len(juntos), 2)
        self.assertEqual(juntos[0]["url"], jazz_b["url"])
        self.assertIn(jazz_a["url"], juntos[0]["urls"])
        self.assertEqual(juntos[1]["url"], baile_b["url"])
        self.assertIn(baile_a["url"], juntos[1]["urls"])
        hoje = dt.date(2026, 11, 1)
        lista = []
        self.assertEqual(importar.merge(lista, dict(jazz_a), hoje, set(), agenda="roles"), "novo")
        self.assertEqual(importar.merge(lista, dict(jazz_b), hoje, set(), agenda="roles"), "completado")
        self.assertEqual(len(lista), 1)
        self.assertIn(jazz_b["url"], lista[0].get("urls") or [])

    def test_duplicata_exige_dia_lugar_e_tres_palavras(self):
        base = {
            "title": "Jazz Room Sinatra no Rival",
            "start": "2030-12-04T19:00:00-03:00",
            "venue": "Teatro Rival",
            "url": "https://agendaculturalriodejaneiro.com/events/um",
            "fonte": "agendacultural:shows", "format": "presencial",
        }
        pouco = dict(base, title="Jazz Room especial", url="https://agendaculturalriodejaneiro.com/events/dois")
        self.assertFalse(importar.mesmo_agendacultural(base, pouco))
        outro_dia = dict(base, start="2030-12-05T19:00:00-03:00", url="https://agendaculturalriodejaneiro.com/events/tres")
        self.assertFalse(importar.mesmo_agendacultural(base, outro_dia))
        outro_lugar = dict(base, venue="Circo Voador", url="https://agendaculturalriodejaneiro.com/events/quatro")
        self.assertFalse(importar.mesmo_agendacultural(base, outro_lugar))
        sem_lugar = dict(base, venue="", url="https://agendaculturalriodejaneiro.com/events/cinco")
        self.assertTrue(importar.mesmo_agendacultural(base, sem_lugar))
        meetup = dict(base, fonte="meetup:rio", url="https://www.meetup.com/events/1")
        copia = dict(base, url="https://www.meetup.com/events/2")
        self.assertFalse(importar.mesmo_agendacultural(meetup, copia))
        self.assertEqual(len(importar.colapsar_agendacultural([meetup, copia])), 2)

    def test_nao_descarta_presencial_nem_passado(self):
        passado = {
            "title": "Exposição antiga no museu da cidade",
            "start": "2024-12-19T10:00:00-03:00",
            "venue": "Cidade das Artes",
            "url": "https://agendaculturalriodejaneiro.com/events/antiga",
            "format": "presencial", "fonte": "agendacultural:gratuitos",
            "cost": {"type": "desconhecido", "text": None}, "registration": "inscricao",
            "tags": ["exposicoes"], "categoria": "cultura", "city": "Rio de Janeiro",
        }
        futuro = {
            "title": "Outro rolê bem diferente na lapa",
            "start": "2030-12-01T20:00:00-03:00",
            "venue": "Lapa 40 Graus",
            "url": "https://agendaculturalriodejaneiro.com/events/outro",
            "format": "presencial", "fonte": "agendacultural:shows",
            "cost": {"type": "desconhecido", "text": None}, "registration": "inscricao",
            "tags": ["shows"], "categoria": "shows", "city": "Rio de Janeiro",
        }
        self.assertEqual(len(importar.colapsar_agendacultural([dict(passado), dict(futuro)])), 2)
        hoje = dt.date(2026, 11, 25)
        self.assertEqual(importar.merge([], dict(passado), hoje, set(), agenda="roles"), "passado")
        guardados = []
        self.assertEqual(
            importar.merge(guardados, dict(passado), hoje, set(), historico=True, agenda="roles"),
            "novo",
        )
        self.assertEqual(len(guardados), 1)
        self.assertEqual(guardados[0]["format"], "presencial")
        online = dict(futuro, format="online", url="https://agendaculturalriodejaneiro.com/events/online")
        self.assertEqual(importar.merge([], online, hoje, set(), agenda="roles"), "online")


class TestTranslatePressEUrlAgendaCultural(unittest.TestCase):
    """Tira tags HTML antes do unescape e normaliza /en/ e /es/ na Agenda Cultural."""

    SLUG_ARENA = "arena-samba-pretinho-da-serrinha-e-convidados-na-brava-arena-jockey"
    URL_PT = f"https://agendaculturalriodejaneiro.com/events/{SLUG_ARENA}"
    URL_EN = f"https://agendaculturalriodejaneiro.com/en/events/{SLUG_ARENA}"
    URL_ES = f"https://agendaculturalriodejaneiro.com/es/events/{SLUG_ARENA}"
    TITULO_LIMPO = "Arena Samba: Pretinho da Serrinha e convidados na Brava Arena Jockey"
    TITULO_TRP = (
        "<trp-post-container data-trp-post-id='53844'>"
        "Arena Samba: Pretinho da Serrinha e convidados na Brava Arena Jockey"
        "</trp-post-container>"
    )
    VENUE_LIMPO = "Brava Arena Jockey, Praça Santos Dumont, 31, Lagoa, Rio de Janeiro - RJ, 22470-060"
    VENUE_TRP = (
        "<trp-post-container data-trp-post-id='53844'>"
        "Brava Arena Jockey, Praça Santos Dumont, 31, Lagoa, Rio de Janeiro - RJ, 22470-060"
        "</trp-post-container>"
    )

    def test_arena_samba_53844_titulo_venue_url_e_id_limpos(self):
        ld = {
            "@type": "Event",
            "name": self.TITULO_TRP,
            "startDate": "2026-12-03T19:00:00-03:00",
            "endDate": "2026-12-03T20:00:00-03:00",
            "url": self.URL_EN,
            "location": {
                "@type": "Place",
                "name": self.VENUE_TRP,
                "address": {"addressLocality": "Rio de Janeiro"},
            },
        }
        ev = importar.from_jsonld(
            ld,
            "https://agendaculturalriodejaneiro.com/shows-rio-de-janeiro-musica-concertos/",
            {},
            agenda="roles",
        )
        self.assertEqual(ev["title"], self.TITULO_LIMPO)
        self.assertEqual(ev["venue"], self.VENUE_LIMPO)
        self.assertEqual(ev["url"], self.URL_PT)
        self.assertNotIn("trp-post-container", ev["title"])
        self.assertNotIn("trp-post-container", ev["venue"])

        hoje = dt.date(2026, 11, 29)
        lista = []
        ev["fonte"] = "agendacultural:shows"
        ev["via"] = "feed"
        self.assertEqual(importar.merge(lista, ev, hoje, set(), agenda="roles"), "novo")
        self.assertEqual(len(lista), 1)
        self.assertEqual(
            lista[0]["id"],
            "2026-12-03-arena-samba-pretinho-da-serrinha-e-convidados-na",
        )
        self.assertNotIn("trp-post-container", lista[0]["id"])
        self.assertEqual(lista[0]["url"], self.URL_PT)

    def test_tira_tags_html_antes_do_unescape_no_titulo_e_venue(self):
        bruto = (
            "<trp-post-container data-trp-post-id='53844'>"
            "Arena Samba &lt;Ao Vivo&gt; &amp; Convidados %26#8220;Rio%26#8221;"
            "</trp-post-container>"
        )
        self.assertEqual(
            importar._texto_limpo(bruto),
            "Arena Samba <Ao Vivo> & Convidados “Rio”",
        )
        ld = {
            "@type": "Event",
            "name": bruto,
            "startDate": "2026-12-03T19:00:00-03:00",
            "url": self.URL_ES,
            "location": {
                "@type": "Place",
                "name": "<span>Brava &lt;Arena&gt; &amp; Jockey</span>",
                "address": {"addressLocality": "Rio de Janeiro"},
            },
        }
        ev = importar.from_jsonld(ld, self.URL_ES, {}, agenda="roles")
        self.assertEqual(ev["title"], "Arena Samba <Ao Vivo> & Convidados “Rio”")
        self.assertEqual(ev["venue"], "Brava <Arena> & Jockey")
        self.assertEqual(ev["url"], self.URL_PT)

    def test_normaliza_en_e_es_na_url_em_urls_e_na_deduplicacao(self):
        self.assertEqual(importar.clean_url(self.URL_EN + "/"), self.URL_PT)
        self.assertEqual(importar.clean_url(self.URL_ES + "/?utm_source=x"), self.URL_PT)
        self.assertEqual(
            importar.clean_url(f"https://agendaculturalriodejaneiro.com/EN/events/{self.SLUG_ARENA}"),
            self.URL_PT,
        )
        self.assertEqual(
            importar.clean_url("https://agendaculturalriodejaneiro.com/ensaios/samba"),
            "https://agendaculturalriodejaneiro.com/ensaios/samba",
        )
        self.assertEqual(
            importar.clean_url("https://agendaculturalriodejaneiro.com/especial/samba"),
            "https://agendaculturalriodejaneiro.com/especial/samba",
        )
        self.assertEqual(importar.clean_url("https://rio.websummit.com/en"), "https://rio.websummit.com/en")
        self.assertEqual(importar.chave_url(self.URL_PT), importar.chave_url(self.URL_EN))
        self.assertEqual(importar.chave_url(self.URL_PT), importar.chave_url(self.URL_ES))

        hoje = dt.date(2026, 11, 29)
        base = {
            "title": self.TITULO_LIMPO,
            "start": "2026-12-03T19:00:00-03:00",
            "end": "2026-12-03T20:00:00-03:00",
            "venue": self.VENUE_LIMPO,
            "city": "Rio de Janeiro",
            "format": "presencial",
            "cost": {"type": "desconhecido", "text": None},
            "registration": "inscricao",
            "url": self.URL_EN,
            "fonte": "agendacultural:shows",
            "via": "feed",
            "tags": ["samba-roda"],
            "categoria": "festas",
        }
        lista = []
        self.assertEqual(importar.merge(lista, dict(base), hoje, set(), agenda="roles"), "novo")
        self.assertEqual(lista[0]["url"], self.URL_PT)
        self.assertNotIn("urls", lista[0])

        # Mesmo evento chegando em /es/ e em /en/ não duplica nem polui «urls».
        self.assertEqual(
            importar.merge(lista, dict(base, url=self.URL_ES), hoje, set(), agenda="roles"),
            "igual",
        )
        self.assertEqual(
            importar.merge(lista, dict(base, url=self.URL_EN), hoje, set(), agenda="roles"),
            "igual",
        )
        self.assertEqual(len(lista), 1)
        self.assertEqual(lista[0]["url"], self.URL_PT)
        self.assertNotIn("urls", lista[0])

        # Outro slug da mesma apresentação em /es/ e /en/ entra normalizado em «urls».
        outra_pagina = dict(
            base,
            url="https://agendaculturalriodejaneiro.com/es/events/arena-samba-pretinho-extra",
            urls=[
                self.URL_EN,
                "https://agendaculturalriodejaneiro.com/en/events/arena-samba-pretinho-outro",
                "https://agendaculturalriodejaneiro.com/es/events/arena-samba-pretinho-outro",
            ],
        )
        self.assertEqual(importar.merge(lista, outra_pagina, hoje, set(), agenda="roles"), "completado")
        self.assertEqual(len(lista), 1)
        self.assertEqual(lista[0]["url"], self.URL_PT)
        self.assertEqual(
            lista[0]["urls"],
            [
                "https://agendaculturalriodejaneiro.com/events/arena-samba-pretinho-extra",
                "https://agendaculturalriodejaneiro.com/events/arena-samba-pretinho-outro",
            ],
        )

        # colapsar_agendacultural junta duplicatas que diferem só por /en/ e /es/.
        dup_en = dict(base, url=self.URL_EN)
        dup_es = dict(base, url=self.URL_ES, title="Arena Samba Pretinho da Serrinha")
        colapsados = importar.colapsar_agendacultural([dup_en, dup_es])
        self.assertEqual(len(colapsados), 1)
        self.assertEqual(colapsados[0]["url"], self.URL_PT)
        self.assertNotIn("urls", colapsados[0])

    def test_events_from_page_arena_samba_53844_e_dedup_por_url_normalizada(self):
        page = (
            '<html><head><script type="application/ld+json">'
            + json.dumps({
                "@context": "https://schema.org",
                "@type": "Event",
                "name": self.TITULO_TRP,
                "startDate": "2026-12-03T19:00:00-03:00",
                "endDate": "2026-12-03T20:00:00-03:00",
                "url": self.URL_EN,
                "location": {
                    "@type": "Place",
                    "name": self.VENUE_TRP,
                    "address": {"addressLocality": "Rio de Janeiro"},
                },
            }, ensure_ascii=False)
            + "</script></head></html>"
        )
        evs = importar.events_from_page(
            page,
            "https://agendaculturalriodejaneiro.com/shows-rio-de-janeiro-musica-concertos/",
            "roles",
        )
        self.assertEqual(len(evs), 1)
        ev = evs[0]
        self.assertEqual(ev["title"], self.TITULO_LIMPO)
        self.assertEqual(ev["venue"], self.VENUE_LIMPO)
        self.assertEqual(ev["url"], self.URL_PT)

        # Evento já gravado com /en/ em url e /es/ em urls é normalizado e deduplicado no merge.
        hoje = dt.date(2026, 11, 29)
        existentes = [{
            "id": "2026-12-03-arena-samba-pretinho-da-serrinha-e-convidados-na",
            "title": "Arena Samba",
            "start": "2026-12-03T19:00:00-03:00",
            "venue": "Brava Arena Jockey",
            "city": "Rio de Janeiro",
            "format": "presencial",
            "url": self.URL_EN,
            "urls": [
                self.URL_ES,
                "https://agendaculturalriodejaneiro.com/es/events/arena-samba-extra",
            ],
            "fonte": "agendacultural:shows",
            "via": "feed",
            "tags": ["samba-roda"],
            "categoria": "festas",
            "vistos": [{"fonte": "agendacultural:shows", "via": "feed", "data": "2026-11-28"}],
        }]
        chegando = dict(ev, fonte="agendacultural:shows", via="feed", url=self.URL_ES)
        self.assertEqual(importar.merge(existentes, chegando, hoje, set(), agenda="roles"), "completado")
        self.assertEqual(len(existentes), 1)
        self.assertEqual(existentes[0]["url"], self.URL_PT)
        self.assertEqual(
            existentes[0]["urls"],
            ["https://agendaculturalriodejaneiro.com/events/arena-samba-extra"],
        )

    def test_normaliza_en_ou_es_em_agendaculturalsaopaulo_url_urls_e_dedup(self):
        slug = "jazz-na-casa-de-francisca"
        url_pt = f"https://agendaculturalsaopaulo.com/events/{slug}"
        url_en = f"https://agendaculturalsaopaulo.com/en/events/{slug}"
        url_es = f"https://agendaculturalsaopaulo.com/es/events/{slug}"
        self.assertEqual(importar.normalizar_url_agendacultural(url_en), url_pt)
        self.assertEqual(importar.normalizar_url_agendacultural(url_es), url_pt)
        self.assertEqual(
            importar.normalizar_url_agendacultural(
                f"https://www.agendaculturalsaopaulo.com/EN/events/{slug}"
            ),
            f"https://www.agendaculturalsaopaulo.com/events/{slug}",
        )
        self.assertEqual(importar.clean_url(url_en + "/"), url_pt)
        self.assertEqual(importar.clean_url(url_es + "/?utm_source=x"), url_pt)
        self.assertEqual(
            importar.clean_url("https://agendaculturalsaopaulo.com/ensaios/samba"),
            "https://agendaculturalsaopaulo.com/ensaios/samba",
        )
        self.assertEqual(
            importar.clean_url("https://agendaculturalsaopaulo.com/especial/samba"),
            "https://agendaculturalsaopaulo.com/especial/samba",
        )
        self.assertEqual(importar.chave_url(url_pt), importar.chave_url(url_en))
        self.assertEqual(importar.chave_url(url_pt), importar.chave_url(url_es))

        sp = next(c for c in validar.cidades_ativas() if c["id"] == "sp")
        hoje = dt.date(2026, 11, 29)
        base = {
            "title": "Jazz na Casa de Francisca",
            "start": "2026-12-10T21:00:00-03:00",
            "end": "2026-12-10T23:00:00-03:00",
            "venue": "Casa de Francisca",
            "city": "São Paulo",
            "format": "presencial",
            "cost": {"type": "desconhecido", "text": None},
            "registration": "inscricao",
            "url": url_en,
            "fonte": "agendacultural:sp-shows",
            "via": "feed",
            "tags": ["shows"],
            "categoria": "shows",
        }
        lista = []
        self.assertEqual(
            importar.merge(lista, dict(base), hoje, set(), agenda="roles", cidade=sp),
            "novo",
        )
        self.assertEqual(lista[0]["url"], url_pt)
        self.assertNotIn("urls", lista[0])

        self.assertEqual(
            importar.merge(lista, dict(base, url=url_es), hoje, set(), agenda="roles", cidade=sp),
            "igual",
        )
        self.assertEqual(
            importar.merge(lista, dict(base, url=url_en), hoje, set(), agenda="roles", cidade=sp),
            "igual",
        )
        self.assertEqual(len(lista), 1)
        self.assertEqual(lista[0]["url"], url_pt)
        self.assertNotIn("urls", lista[0])

        outra_pagina = dict(
            base,
            url="https://agendaculturalsaopaulo.com/es/events/jazz-casa-francisca-extra",
            urls=[
                url_en,
                "https://agendaculturalsaopaulo.com/en/events/jazz-casa-francisca-outro",
                "https://agendaculturalsaopaulo.com/es/events/jazz-casa-francisca-outro",
            ],
        )
        self.assertEqual(
            importar.merge(lista, outra_pagina, hoje, set(), agenda="roles", cidade=sp),
            "completado",
        )
        self.assertEqual(len(lista), 1)
        self.assertEqual(lista[0]["url"], url_pt)
        self.assertEqual(
            lista[0]["urls"],
            [
                "https://agendaculturalsaopaulo.com/events/jazz-casa-francisca-extra",
                "https://agendaculturalsaopaulo.com/events/jazz-casa-francisca-outro",
            ],
        )

        dup_en = dict(base, url=url_en)
        dup_es = dict(base, url=url_es, title="Jazz na Casa Francisca")
        colapsados = importar.colapsar_agendacultural([dup_en, dup_es])
        self.assertEqual(len(colapsados), 1)
        self.assertEqual(colapsados[0]["url"], url_pt)
        self.assertNotIn("urls", colapsados[0])


class TestTamanhoRecinto(unittest.TestCase):
    def setUp(self):
        self.rio = validar.cidade_por_id("rio")
        self.assertIsNotNone(self.rio)
        self.assertIn("recintos", self.rio)

    def _aplicar(self, **campos):
        ev = {"tags": ["shows"], "categoria": "shows", "fonte": "agendacultural:shows"}
        ev.update(campos)
        importar.aplicar_tamanho_recinto(ev, self.rio)
        return ev

    def _sem_tamanho(self, ev):
        self.assertNotIn("capacidade", ev)
        for nivel in importar.TAGS_TAMANHO:
            self.assertNotIn(nivel, ev["tags"])

    def _nivel(self, ev):
        achados = [n for n in importar.TAGS_TAMANHO if n in ev["tags"]]
        self.assertLessEqual(len(achados), 1)
        return achados[0] if achados else None

    def test_maracana_massivo(self):
        ev = self._aplicar(
            title="Henrique & Juliano — Manifesto Musical no Maracanã",
            venue="Estádio do Maracanã, Rio de Janeiro - RJ",
        )
        self.assertEqual(ev["capacidade"], 78000)
        self.assertIn("massivo", ev["tags"])
        self.assertNotIn("grande", ev["tags"])

    def test_farmasi_grande(self):
        ev = self._aplicar(title="A Culpa é dos Amigos na Farmasi Arena", venue="Farmasi Arena")
        self.assertEqual(ev["capacidade"], 15000)
        self.assertIn("grande", ev["tags"])
        self.assertNotIn("massivo", ev["tags"])

    def test_circo_voador_medio(self):
        ev = self._aplicar(title="Noite no Circo Voador", venue="Circo Voador")
        self.assertEqual(ev["capacidade"], 2500)
        self.assertEqual(self._nivel(ev), "medio")

    def test_teatro_rival_intimo(self):
        ev = self._aplicar(title="Zé Renato — 50 anos", venue="Teatro Rival Petrobras")
        self.assertEqual(ev["capacidade"], 400)
        self.assertEqual(self._nivel(ev), "intimo")

    def test_quatro_niveis_pelos_limites(self):
        self.assertEqual(importar.tag_tamanho(20000), "massivo")
        self.assertEqual(importar.tag_tamanho(19999), "grande")
        self.assertEqual(importar.tag_tamanho(5000), "grande")
        self.assertEqual(importar.tag_tamanho(4999), "medio")
        self.assertEqual(importar.tag_tamanho(1000), "medio")
        self.assertEqual(importar.tag_tamanho(999), "intimo")
        self.assertIsNone(importar.tag_tamanho(None))

    def test_recintos_novos_rio_e_sp(self):
        esperado_rio = {
            "Circo Voador": 2500, "Vivo Rio": 4000, "Fundição Progresso": 5000, "Teatro Rival": 400,
            "Sacadura 154": 1500, "Blue Note Rio": 300, "Brava Arena Jockey": 7000,
            "Teatro Municipal": 2200, "Cidade das Artes": 1200, "Audio Rio": 3000, "D-Edge Rio": 1500,
        }
        for nome, cap in esperado_rio.items():
            ev = self._aplicar(title="Show", venue=nome)
            self.assertEqual(ev.get("capacidade"), cap, nome)
        sp = validar.cidade_por_id("sp")
        esperado_sp = {
            "Cine Joia": 1000, "Audio": 3000, "Tokio Marine Hall": 4000,
            "Bourbon Street": 400, "Casa de Francisca": 200, "D-Edge SP": 1500,
        }
        for nome, cap in esperado_sp.items():
            ev = {"tags": ["shows"], "categoria": "shows", "fonte": "x", "title": "Show", "venue": nome}
            importar.aplicar_tamanho_recinto(ev, sp)
            self.assertEqual(ev.get("capacidade"), cap, nome)
            self.assertEqual(self._nivel(ev), importar.tag_tamanho(cap), nome)

    def test_troca_de_nivel_quando_a_capacidade_muda(self):
        ev = self._aplicar(title="Show", venue="Circo Voador", tags=["shows", "grande"])
        self.assertEqual(ev["tags"], ["shows", "medio"])

    def test_natal_em_copacabana_palco_rio_massivo(self):
        ev = self._aplicar(
            title="Encontro de Natal em Copacabana: Zeca Pagodinho, Alcione e Jorge Aragão",
            venue="Palco Rio - Praia de Copacabana, Rio de Janeiro, RJ",
        )
        self.assertEqual(ev["capacidade"], 1000000)
        self.assertIn("massivo", ev["tags"])

    def test_corrida_no_maracana_nao_marca(self):
        ev = self._aplicar(
            title=" corrida no Maracanã ", venue=None,
            tags=["corrida", "massivo"], capacidade=78000,
            categoria="ao-ar-livre", fonte="meetup:corrida-rio",
        )
        self._sem_tamanho(ev)
        self.assertEqual(ev["tags"], ["corrida"])

    def test_rei_e_rainha_do_mar_nao_marca(self):
        ev = self._aplicar(
            title="Rei e Rainha do Mar — Copacabana 2026",
            venue="Praia de Copacabana, Posto 5, Rio de Janeiro - RJ",
            tags=["festa-popular", "massivo"], capacidade=1000000, categoria="ao-ar-livre",
        )
        self._sem_tamanho(ev)

    def test_cocada_boat_nao_marca(self):
        for titulo, venue in (
            ("Cocada Boat convida Cuscuz", "Marina da Glória"),
            ("Cocada Boat — abertura da temporada de verão", "Axia Marina da Glória, Avenida Infante Dom Henrique, s/n"),
        ):
            ev = self._aplicar(
                title=titulo, venue=venue, categoria="festas",
                tags=["eletronica", "grande"], capacidade=10000,
            )
            self._sem_tamanho(ev)

    def test_mam_rio_cultura_nao_marca(self):
        ev = self._aplicar(
            title="Andréa Hygino — Projeto parquinho no MAM Rio",
            venue="MAM Rio, Avenida Infante Dom Henrique, 85, Parque do Flamengo, Rio de Janeiro - RJ",
            categoria="cultura", tags=["exposicoes", "grande"], capacidade=10000,
        )
        self._sem_tamanho(ev)

    def test_titulo_so_vale_sem_venue_e_address(self):
        ev = self._aplicar(title="Show no Maracanã", venue="Casa X", address="")
        self._sem_tamanho(ev)
        ev = self._aplicar(title="Show no Maracanã", venue=None, address=None)
        self.assertIn("massivo", ev["tags"])

    def test_praia_de_copacabana_exige_palavra_chave(self):
        ev = self._aplicar(title="Yoga na areia", venue="Praia de Copacabana", categoria="festas")
        self._sem_tamanho(ev)
        ev = self._aplicar(title="Réveillon de Copacabana 2027", venue="Praia de Copacabana", categoria="festas")
        self.assertIn("massivo", ev["tags"])

    def test_sem_match_nao_mexe(self):
        ev = self._aplicar(title="Roda na Pedra do Sal", venue="Pedra do Sal", tags=["samba-roda"])
        self.assertNotIn("capacidade", ev)
        self.assertEqual(ev["tags"], ["samba-roda"])

    def test_idempotente(self):
        ev = self._aplicar(title="Show", venue="Qualistage")
        copia = json.loads(json.dumps(ev))
        self.assertFalse(importar.aplicar_tamanho_recinto(ev, self.rio))
        self.assertEqual(ev, copia)
        sem = self._aplicar(title="Corrida", venue="Maracanã", categoria="ao-ar-livre")
        self.assertFalse(importar.aplicar_tamanho_recinto(sem, self.rio))

    def test_vocabulario_tem_quatro_niveis(self):
        dados = json.loads((Path(__file__).resolve().parents[1] / "data" / "tags_roles.json").read_text(encoding="utf-8"))
        self.assertEqual(dados["tags"]["massivo"]["pt"], "Massivo")
        self.assertEqual(dados["tags"]["grande"]["pt"], "Grande")
        self.assertEqual(dados["tags"]["medio"]["pt"], "Médio")
        self.assertEqual(dados["tags"]["intimo"]["pt"], "Íntimo")
        for tag in ("stand-up", "teatro"):
            self.assertIn(tag, dados["tags"])




class TestTipoEvento(__import__("unittest").TestCase):
    def test_comedia_e_stand_up_nao_show(self):
        import importar
        titulo = "Renato Albani apresenta novo show de comédia na Farmasi Arena, no Rio"
        tags, categoria = importar.classificar_roles(titulo, titulo=titulo)
        self.assertEqual(tags[0], "stand-up")
        self.assertNotIn("shows", tags)
        self.assertEqual(categoria, "cultura")
        self.assertEqual(importar.tipo_evento({"tags": tags, "categoria": categoria}), "stand-up")
        for texto in ("Noite de Stand-up no Leblon", "Stand up comedy em inglês", "Festival de humor"):
            self.assertEqual(importar.classificar_roles(texto)[0][0], "stand-up", texto)

    def test_show_continua_show(self):
        import importar
        tags, categoria = importar.classificar_roles("Show do Seal no Qualistage")
        self.assertEqual(importar.tipo_evento({"tags": tags, "categoria": categoria}), "show")

    def test_teatro_quando_nao_e_show(self):
        import importar
        tags, categoria = importar.classificar_roles("Mamma Mia! O Musical")
        self.assertEqual((tags, categoria), (["teatro"], "cultura"))
        self.assertEqual(importar.classificar_roles("A peça Hamlet em cartaz")[0][0], "teatro")
        self.assertEqual(importar.classificar_roles("Espetáculo de dança contemporânea")[0][0], "teatro")
        self.assertNotIn("teatro", importar.classificar_roles("Show de samba no Teatro Rival")[0])
        self.assertNotIn("teatro", importar.classificar_roles("Banda X no Teatro Rival")[0])
        self.assertNotIn("teatro", importar.classificar_roles("Manifesto Musical no Maracanã", titulo="Manifesto Musical no Maracanã")[0])

    def test_tipo_a_partir_de_tags_e_categoria(self):
        import importar
        casos = [
            ({"tags": ["festival-musica", "shows"], "categoria": "shows"}, "festival"),
            ({"tags": ["eletronica"], "categoria": "festas"}, "festa"),
            ({"tags": ["teatro"], "categoria": "cultura"}, "teatro"),
            ({"tags": ["corrida"], "categoria": "ao-ar-livre"}, "esporte"),
            ({"tags": ["gastronomia"], "categoria": "cultura"}, "feira"),
            ({"tags": ["exposicoes"], "categoria": "cultura"}, "exposicao"),
            ({"tags": ["idiomas"], "categoria": "comunidades"}, "encontro"),
            ({"tags": ["mostras"], "categoria": "cinema"}, None),
        ]
        for ev, esperado in casos:
            self.assertEqual(importar.tipo_evento(ev), esperado, ev)
            if esperado:
                self.assertIn(esperado, importar.TIPOS_EVENTO)

    def test_index_html_tem_seletor_de_tamanho_e_tipos(self):
        html = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")
        self.assertIn('NIVEIS_TAMANHO = ["massivo", "grande", "medio", "intimo"]', html)
        self.assertNotIn('id: "t-massivo"', html)
        for tipo in importar_tipos():
            self.assertIn(tipo if "-" not in tipo else f'"{tipo}"', html)


def importar_tipos():
    import importar
    return importar.TIPOS_EVENTO
