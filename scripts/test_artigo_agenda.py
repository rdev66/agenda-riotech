"""Testes das fontes «artigo_agenda» e da categoria por título, sem rede."""
import copy
import datetime as dt
import json
import unittest
from pathlib import Path

import importar
import validar

FIX = Path(__file__).parent / "fixtures"
RAIZ = Path(__file__).parent.parent
HOJE = dt.date(2026, 12, 1)
URL_2027 = "https://billboard.com.br/agenda-shows-internacionais-brasil-2027/"
URL_2026 = "https://billboard.com.br/agenda-shows-internacionais-brasil-2026/"
CIDADES = {c["id"]: c for c in importar._cidades_config()}


def eventos(arquivo: str, url: str, cidade: str) -> list[dict]:
    corpo = (FIX / arquivo).read_text(encoding="utf-8")
    return importar.eventos_de_artigo(corpo, url, CIDADES[cidade], HOJE)


def por_artista(evs: list[dict], nome: str) -> dict:
    return next(e for e in evs if e["title"].startswith(nome))


class TestArtigoAgenda2027(unittest.TestCase):
    def setUp(self):
        self.sp = eventos("artigo_agenda_2027.html", URL_2027, "sp")
        self.rio = eventos("artigo_agenda_2027.html", URL_2027, "rio")

    def test_um_evento_por_artista_e_cidade(self):
        self.assertEqual(
            [e["title"] for e in self.sp],
            [
                "Ms. Lauryn Hill e Wyclef Jean",
                "U2 (10, 12, 14 e 16/3)",
                "Lollapalooza Brasil",
                "Slash e Myles Kennedy & The Conspirators",
                "Pixies",
            ],
        )
        self.assertEqual([e["title"] for e in self.rio], ["Slash e Myles Kennedy & The Conspirators"])

    def test_cidade_pela_data_citada_no_texto(self):
        self.assertTrue(por_artista(self.sp, "Slash")["start"].startswith("2027-04-14"))
        self.assertTrue(por_artista(self.rio, "Slash")["start"].startswith("2027-04-13"))

    def test_turne_ambigua_e_outra_cidade_ficam_de_fora(self):
        titulos = [e["title"] for e in self.sp + self.rio]
        self.assertNotIn("Rush", titulos)
        self.assertNotIn("Foo Fighters", titulos)
        self.assertFalse(any(t.startswith("Zeca") for t in titulos))

    def test_datas_seguidas_viram_inicio_e_fim(self):
        lolla = por_artista(self.sp, "Lollapalooza")
        self.assertEqual(lolla["title"], "Lollapalooza Brasil")
        self.assertTrue(lolla["start"].startswith("2027-03-19"))
        self.assertTrue(lolla["end"].startswith("2027-03-21"))

    def test_datas_soltas_ficam_no_titulo(self):
        u2 = por_artista(self.sp, "U2")
        self.assertEqual(u2["title"], "U2 (10, 12, 14 e 16/3)")
        self.assertTrue(u2["start"].startswith("2027-03-10"))
        self.assertTrue(u2["end"].startswith("2027-03-16"))
        self.assertFalse(u2["time_known"])

    def test_hora_so_quando_o_texto_da(self):
        pixies = por_artista(self.sp, "Pixies")
        self.assertTrue(pixies["time_known"])
        self.assertEqual(pixies["start"], "2027-04-09T20:30:00-03:00")
        self.assertFalse(por_artista(self.sp, "Ms. Lauryn")["time_known"])

    def test_custo_desconhecido_e_categoria_shows(self):
        for e in self.sp + self.rio:
            self.assertEqual(e["cost"]["type"], "desconhecido")
            self.assertEqual(e["categoria"], "shows")
            self.assertIn("shows", e["tags"])
            self.assertEqual(e["format"], "presencial")

    def test_tamanho_do_recinto(self):
        self.assertIn("massivo", por_artista(self.sp, "U2")["tags"])
        self.assertIn("massivo", por_artista(self.sp, "Ms. Lauryn")["tags"])
        self.assertIn("massivo", por_artista(self.sp, "Lollapalooza")["tags"])
        self.assertIn("grande", por_artista(self.sp, "Pixies")["tags"])
        self.assertEqual(por_artista(self.sp, "U2")["capacidade"], 66000)
        self.assertNotIn("capacidade", por_artista(self.sp, "Slash"))

    def test_url_do_artigo_com_sufixo_distinto_por_evento(self):
        urls = [e["url"] for e in self.sp + self.rio]
        self.assertEqual(len(urls), len({importar.chave_url(u) for u in urls}))
        u2 = por_artista(self.sp, "U2")
        self.assertEqual(u2["url"], URL_2027 + "#show-u2-sp")
        self.assertNotIn("urls", u2)
        self.assertTrue(validar.url_chave(u2["url"]).endswith("#show-u2-sp"))
        self.assertNotEqual(validar.url_chave(u2["url"]), validar.url_chave(URL_2027))

    def test_link_raiz_da_bilheteria_nao_vira_url(self):
        lauryn = por_artista(self.sp, "Ms. Lauryn")
        self.assertTrue(lauryn["url"].startswith(URL_2027 + "#show-"))


class TestArtigoAgenda2026(unittest.TestCase):
    def setUp(self):
        self.sp = eventos("artigo_agenda_2026.html", URL_2026, "sp")
        self.rio = eventos("artigo_agenda_2026.html", URL_2026, "rio")

    def test_datas_antes_do_artista(self):
        self.assertEqual([e["title"] for e in self.sp], ["Demi Lovato", "Mariah Carey", "Ed Sheeran"])
        self.assertEqual([e["title"] for e in self.rio], ["Mariah Carey"])

    def test_sem_data_no_texto_a_ordem_das_cidades_e_a_das_datas(self):
        self.assertTrue(por_artista(self.sp, "Mariah")["start"].startswith("2026-11-17"))
        rio = self.rio[0]
        self.assertTrue(rio["start"].startswith("2026-11-21"))
        self.assertEqual(rio["venue"], "Farmasi Arena")
        self.assertIn("grande", rio["tags"])

    def test_pagina_de_ingresso_vira_url_e_o_artigo_vai_para_urls(self):
        demi = por_artista(self.sp, "Demi")
        self.assertEqual(demi["url"], "https://www.ticketmaster.com.br/event/demi-lovato")
        self.assertEqual(demi["urls"], [URL_2026 + "#show-demi-lovato-sp"])
        sheeran = por_artista(self.sp, "Ed Sheeran")
        self.assertEqual(sheeran["url"], "https://www.eventim.com.br/campaign/edsheeran")
        self.assertEqual(sheeran["start"], "2026-12-05T21:00:00-03:00")
        self.assertTrue(sheeran["time_known"])
        self.assertTrue(sheeran["end"].startswith("2026-12-06"))


class TestDedupDeShowManual(unittest.TestCase):
    FONTE = {"id": "artigo:billboard-2027-sp", "nome": "Billboard Brasil — shows internacionais 2027 (São Paulo)"}

    def manual_u2(self) -> dict:
        return {
            "id": "2027-03-10-u2",
            "title": "U2 — The Greatest Show On Earth (10, 12, 14 e 16/3)",
            "start": "2027-03-10T20:00:00-03:00",
            "end": "2027-03-16T23:59:00-03:00",
            "time_known": False,
            "venue": "Estádio MorumBIS",
            "city": "São Paulo",
            "format": "presencial",
            "cost": {"type": "desconhecido", "text": None},
            "registration": "ingresso",
            "url": "https://portalpopline.com.br/agenda-shows-internacionais-brasil/",
            "urls": ["https://portalpopline.com.br/agenda-shows-internacionais-brasil/"],
            "source": "manual",
            "fonte": "manual",
            "via": "manual",
            "tags": ["shows", "massivo"],
            "categoria": "shows",
            "status": "confirmado",
            "added": "2026-12-01",
        }

    def novo(self, artista: str) -> dict:
        ev = por_artista(eventos("artigo_agenda_2027.html", URL_2027, "sp"), artista)
        return importar._marcar_fonte(copy.deepcopy(ev), self.FONTE)

    def test_nao_duplica_o_manual_e_acrescenta_a_url_nova(self):
        existentes = [self.manual_u2()]
        resultado = importar.merge(
            existentes, self.novo("U2"), HOJE, set(), agenda="roles", cidade=CIDADES["sp"]
        )
        self.assertEqual(resultado, "completado")
        self.assertEqual(len(existentes), 1)
        manual = existentes[0]
        self.assertEqual(manual["url"], "https://portalpopline.com.br/agenda-shows-internacionais-brasil/")
        self.assertIn(URL_2027 + "#show-u2-sp", manual["urls"])
        self.assertEqual(manual["title"], "U2 — The Greatest Show On Earth (10, 12, 14 e 16/3)")
        self.assertEqual(manual["venue"], "Estádio MorumBIS")
        self.assertIn({"fonte": "artigo:billboard-2027-sp", "via": "feed", "data": HOJE.isoformat()}, manual["vistos"])

    def test_segunda_rodada_e_idempotente(self):
        existentes = [self.manual_u2()]
        importar.merge(existentes, self.novo("U2"), HOJE, set(), agenda="roles", cidade=CIDADES["sp"])
        antes = copy.deepcopy(existentes)
        resultado = importar.merge(existentes, self.novo("U2"), HOJE, set(), agenda="roles", cidade=CIDADES["sp"])
        self.assertEqual(resultado, "igual")
        self.assertEqual(existentes, antes)

    def test_show_novo_entra_uma_vez_so(self):
        existentes = [self.manual_u2()]
        self.assertEqual(
            importar.merge(existentes, self.novo("Pixies"), HOJE, set(), agenda="roles", cidade=CIDADES["sp"]),
            "novo",
        )
        self.assertEqual(
            importar.merge(existentes, self.novo("Pixies"), HOJE, set(), agenda="roles", cidade=CIDADES["sp"]),
            "igual",
        )
        self.assertEqual(len(existentes), 2)

    def test_mesmo_artista_em_outra_data_nao_junta(self):
        outro = self.manual_u2()
        outro["start"] = "2027-06-10T20:00:00-03:00"
        outro["end"] = "2027-06-16T23:59:00-03:00"
        existentes = [outro]
        resultado = importar.merge(existentes, self.novo("U2"), HOJE, set(), agenda="roles", cidade=CIDADES["sp"])
        self.assertEqual(resultado, "novo")
        self.assertEqual(len(existentes), 2)

    def test_validador_aceita_a_url_com_sufixo(self):
        existentes: list[dict] = []
        for artista in ("U2", "Pixies", "Lollapalooza"):
            importar.merge(existentes, self.novo(artista), HOJE, set(), agenda="roles", cidade=CIDADES["sp"])
        chaves = [validar.url_chave(e["url"]) for e in existentes]
        self.assertEqual(len(chaves), len(set(chaves)))


class TestFonteSemanal(unittest.TestCase):
    def test_semanal_roda_so_na_segunda(self):
        fonte = {"id": "artigo:x", "frequencia": "semanal"}
        segunda = dt.date(2026, 11, 30)
        self.assertEqual(segunda.weekday(), 0)
        self.assertTrue(importar.fonte_na_vez(fonte, segunda))
        self.assertFalse(importar.fonte_na_vez(fonte, dt.date(2026, 12, 1)))
        self.assertTrue(importar.fonte_na_vez(fonte, dt.date(2026, 12, 1), todas=True))
        self.assertTrue(importar.fonte_na_vez({"id": "y"}, dt.date(2026, 12, 1)))

    def test_fontes_de_artigo_do_repositorio(self):
        fontes = json.loads((RAIZ / "fontes_roles.json").read_text(encoding="utf-8"))["fontes"]
        artigos = [f for f in fontes if f["tipo"] == "artigo_agenda"]
        ativas = {f["url"] for f in artigos if f.get("ativo")}
        self.assertEqual(ativas, {URL_2027, URL_2026})
        for f in artigos:
            self.assertEqual(f["frequencia"], "semanal")
            self.assertEqual(f["categoria_padrao"], "shows")
            self.assertTrue(validar.ID_FONTE.fullmatch(f["id"]))
        popline = [f for f in artigos if "portalpopline" in f["url"]]
        self.assertTrue(popline and all(f["ativo"] is False and f["nota"] for f in popline))
        self.assertEqual({f["cidade"] for f in artigos if f.get("ativo")}, {"rio", "sp"})


class TestUrlChaveComFragmento(unittest.TestCase):
    def test_fragmento_show_distingue_e_outro_some(self):
        base = "https://billboard.com.br/agenda/"
        self.assertEqual(validar.url_chave(base + "#show-u2-sp"), "billboard.com.br/agenda#show-u2-sp")
        self.assertNotEqual(validar.url_chave(base + "#show-u2-sp"), validar.url_chave(base + "#show-u2-rio"))
        self.assertEqual(validar.url_chave(base + "#comentarios"), validar.url_chave(base))


class TestGratuitosPorTitulo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fontes = json.loads((RAIZ / "fontes_roles.json").read_text(encoding="utf-8"))["fontes"]
        cls.fontes = {f["id"]: f for f in fontes}

    def classificar(self, fonte_id: str, titulo: str) -> tuple[bool, dict]:
        tags, categoria = importar.classificar_roles(titulo, titulo=titulo)
        ev = {"title": titulo, "tags": tags, "categoria": categoria, "description": {}}
        return importar.aplicar_padrao(ev, self.fontes[fonte_id], None), ev

    def test_titulos_de_show_viram_shows_no_rio_e_em_sp(self):
        casos = [
            "Jazz Proibidão anuncia edição gratuita em dezembro no Rio",
            "SVRVRV leva Bridge BR Tour à Praça XV em dezembro",
            "Oratório de Natal de Bach — concerto gratuito na Tijuca",
        ]
        for fonte_id in ("agendacultural:gratuitos", "agendacultural:sp-gratuitos"):
            for titulo in casos:
                with self.subTest(fonte=fonte_id, titulo=titulo):
                    entra, ev = self.classificar(fonte_id, titulo)
                    self.assertTrue(entra)
                    self.assertEqual(ev["categoria"], "shows")
                    self.assertIn("shows", ev["tags"])

    def test_natal_em_shopping_continua_de_fora(self):
        for fonte_id in ("agendacultural:gratuitos", "agendacultural:sp-gratuitos"):
            entra, ev = self.classificar(fonte_id, "Natal Toy Story no Via Parque Shopping")
            self.assertFalse(entra)
            self.assertIsNone(ev["categoria"])

    def test_concerto_de_natal_em_shopping_tambem_fica_de_fora(self):
        entra, _ = self.classificar("agendacultural:gratuitos", "Concerto de Natal no Shopping Leblon")
        self.assertFalse(entra)

    def test_concerto_de_natal_fora_de_shopping_entra(self):
        self.assertFalse(importar.fora_do_tema_roles("Oratório de Natal de Bach — concerto gratuito na Tijuca"))
        self.assertFalse(importar.fora_do_tema_roles("Orquestra toca Natal na Igreja da Candelária"))

    def test_cantata_no_texto_nao_tira_concerto_das_fontes_gratis(self):
        """A exclusão de cantata olha o texto inteiro. No Grátis, o título de concerto manda."""
        titulo = "Oratório de Natal de Bach — concerto gratuito na Tijuca"
        desc = "As três primeiras cantatas do Oratório de Natal de Johann Sebastian Bach."
        blob = f"{titulo}\n{desc}"
        for fonte_id in ("agendacultural:gratuitos", "agendacultural:sp-gratuitos"):
            with self.subTest(fonte=fonte_id):
                tags, categoria = importar.classificar_roles(blob, titulo=titulo)
                ev = {
                    "title": titulo,
                    "tags": tags,
                    "categoria": categoria,
                    "description": {"pt": desc},
                }
                entra = importar.aplicar_padrao(ev, self.fontes[fonte_id], None)
                self.assertTrue(entra)
                self.assertEqual(ev["categoria"], "shows")
                self.assertIn("shows", ev["tags"])
        orquestra = "Orquestra toca Natal na Igreja da Candelária"
        tags, categoria = importar.classificar_roles(
            f"{orquestra}\nCantata de Natal com a orquestra.", titulo=orquestra,
        )
        ev = {
            "title": orquestra,
            "tags": tags,
            "categoria": categoria,
            "description": {"pt": "Cantata de Natal com a orquestra."},
        }
        entra = importar.aplicar_padrao(ev, self.fontes["agendacultural:sp-gratuitos"], None)
        self.assertTrue(entra)
        self.assertEqual(ev["categoria"], "shows")
        shopping = {
            "title": "Concerto de Natal no Shopping Leblon",
            "tags": [],
            "categoria": None,
            "description": {"pt": "Cantata de Natal no shopping."},
            "venue": "Shopping Leblon",
        }
        self.assertFalse(importar.aplicar_padrao(shopping, self.fontes["agendacultural:gratuitos"], None))
        outra = {
            "title": titulo,
            "tags": [],
            "categoria": None,
            "description": {"pt": desc},
        }
        self.assertFalse(importar.aplicar_padrao(outra, self.fontes["agendacultural:fim-de-semana"], None))

    def test_stand_up_nao_vira_shows(self):
        entra, ev = self.classificar("agendacultural:gratuitos", "Renato Albani apresenta novo show de comédia")
        self.assertTrue(entra)
        self.assertEqual(ev["categoria"], "cultura")
        self.assertIn("stand-up", ev["tags"])

    def test_outras_fontes_nao_mudam(self):
        fonte = self.fontes["agendacultural:fim-de-semana"]
        ev = {"title": "Jazz Proibidão anuncia edição gratuita", "tags": [], "categoria": None, "description": {}}
        self.assertFalse(importar.aplicar_padrao(ev, fonte, None))


if __name__ == "__main__":
    unittest.main()
