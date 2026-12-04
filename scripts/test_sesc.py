"""Filtro do Sesc RJ: município, categoria e preço. Sem rede."""
from __future__ import annotations

import datetime as dt
import json
import unittest
from pathlib import Path

import importar
import sesc
import validar

ROOT = Path(__file__).resolve().parents[1]
HOJE = dt.date(2026, 12, 4)
URL = "https://www.sescrio.org.br/programacao/cultura/espetaculo-aspera/"

PAGINA = """
<html><head>
<meta property="og:image" content="https://www.sescrio.org.br/capa.webp" />
</head><body>
<div class="page-single-project">
<a href="https://www.sescrio.org.br/programacao/artes-cenicas/" class="card-tag">Artes Cênicas</a>
<span class="card-tag">18+</span>
<h1 class="font-weight-bold">Espetáculo “Àspera”</h1>
<article><p>SONORIDADE SECRETA DO ORGANIZADOR que não entra na agenda.</p></article>
<div class="accordion-item">
<span class="accordion-title">Sesc Niterói</span>
<span class="card-tag bg-blue">gratuito</span>
<div class="events-calendar__item-td">19/12 - 20h às 21h</div>
</div>
<div class="accordion-item">
<span class="accordion-title">Sesc Copacabana</span>
<span class="card-tag bg-blue">pago</span>
<span class="card-tag bg-blue">gratuito</span>
<div class="events-calendar__item-td is-off">Sem programação</div>
<div class="events-calendar__item-td">06/12 - 19h às 20h30</div>
<div class="events-calendar__item-td">07/12 - 19h às 20h30</div>
<p>Valor: R$ 40 (inteira); R$ 36 (conveniados); R$ 28 (credencial plena Sesc); R$ 20 (meia-entrada para estudantes); Gratuito (público cadastrado no PCG)</p>
</div>
</div>
"""

SHOW = """
<html><body>
<a href="https://www.sescrio.org.br/programacao/musica/" class="card-tag">Música</a>
<h1>Show “Nós 4”</h1>
<article><p>Texto que não copiamos.</p></article>
<div class="accordion-item">
<span class="accordion-title">Sesc Ginástico</span>
<span class="card-tag bg-blue">gratuito</span>
<div class="events-calendar__item-td">10/12 - 20h às 21h</div>
<p>Entrada gratuita. Também online.</p>
</div>
</body></html>
"""


class Municipio(unittest.TestCase):
    def test_niteroi_fora_e_copacabana_dentro(self):
        fora = [
            "Sesc Niterói",
            "Sesc São Gonçalo",
            "Sesc Nova Iguaçu",
            "Sesc Duque de Caxias",
            "Sesc São João de Meriti",
            "Sesc Teresópolis",
            "Teatro Sesc Rosinha de Valença",
            "Sesc Barra Mansa",
        ]
        for nome in fora:
            dentro, _bairro, motivo = sesc.classificar_unidade(nome)
            self.assertFalse(dentro, nome)
            self.assertEqual(motivo, "fora do município do Rio", nome)
        dentro, bairro, motivo = sesc.classificar_unidade("Sesc Copacabana")
        self.assertTrue(dentro)
        self.assertIsNone(motivo)
        self.assertEqual(bairro, "Copacabana")
        for nome, bairro_esperado in (
            ("Sesc Tijuca", "Tijuca"),
            ("Sesc Flamengo", "Flamengo"),
            ("Arte Sesc", "Flamengo"),
            ("Sesc Engenho de Dentro", None),
            ("Sesc Madureira", "Madureira"),
            ("Sesc Madureira II – Shopping dos Peixinhos", "Madureira"),
            ("Sesc Ramos", "Ramos"),
            ("Sesc Cocotá – Biblioteca Euclides da Cunha", "Ilha do Governador"),
            ("Sesc Ginástico", "Centro"),
            ("Sesc Restaurante Barra Shopping", "Barra da Tijuca"),
        ):
            ok, bairro, motivo = sesc.classificar_unidade(nome)
            self.assertTrue(ok, nome)
            self.assertIsNone(motivo, nome)
            self.assertEqual(bairro, bairro_esperado, nome)

    def test_pagina_descarta_niteroi_e_fica_com_copacabana(self):
        eventos, motivos = sesc.eventos_da_pagina(PAGINA, URL, HOJE)
        self.assertEqual(len(eventos), 1)
        self.assertEqual(eventos[0]["venue"], "Sesc Copacabana")
        self.assertTrue(any("Niterói" in m and "fora do município do Rio" in m for m in motivos), motivos)
        self.assertNotIn("Niterói", eventos[0]["venue"])


class Categorias(unittest.TestCase):
    def test_curso_natacao_infantil_fora_show_e_teatro_dentro(self):
        _c, _t, motivo, _f = sesc.classificar_sesc("Curso de violão", ["cursos-oficinas"])
        self.assertEqual(motivo, "curso ou oficina")
        _c, _t, motivo, _f = sesc.classificar_sesc("Natação adulto", ["natacao"])
        self.assertEqual(motivo, "esporte regular")
        _c, _t, motivo, _f = sesc.classificar_sesc("Ginástica localizada", ["modalidade-esportiva"])
        self.assertEqual(motivo, "esporte regular")
        _c, _t, motivo, _f = sesc.classificar_sesc("Teatro infantil", ["artes-cenicas"])
        self.assertEqual(motivo, "atividade infantil")
        cat, tags, motivo, _f = sesc.classificar_sesc("Show Nós 4", ["musica"])
        self.assertIsNone(motivo)
        self.assertEqual(cat, "shows")
        self.assertEqual(tags, ["shows"])
        cat, tags, motivo, _f = sesc.classificar_sesc("Espetáculo Àspera", ["artes-cenicas"])
        self.assertIsNone(motivo)
        self.assertEqual(cat, "cultura")
        self.assertIn("teatro", tags)

    def test_ginasio_da_unidade_nao_e_esporte(self):
        eventos, motivos = sesc.eventos_da_pagina(SHOW, URL, HOJE)
        self.assertEqual(motivos, [])
        self.assertEqual(len(eventos), 1)
        self.assertEqual(eventos[0]["venue"], "Sesc Ginástico")
        self.assertEqual(eventos[0]["categoria"], "shows")
        self.assertEqual(eventos[0]["format"], "hibrido")
        self.assertEqual(eventos[0]["cost"], {"type": "gratis", "text": "Grátis"})

    def test_exposicao_longa_fora_e_abertura_no_primeiro_dia(self):
        _c, _t, motivo, _f = sesc.classificar_sesc("Exposição Labirinto", ["exposicao"], n_dias=12)
        self.assertEqual(motivo, "exposição de longa duração")
        cat, tags, motivo, _f = sesc.classificar_sesc(
            "Abertura da exposição Labirinto", ["exposicao"], n_dias=12,
        )
        self.assertIsNone(motivo)
        self.assertEqual(cat, "cultura")
        self.assertEqual(tags, ["exposicoes"])

    def test_online_nao_entra(self):
        html = SHOW.replace("Também online.", "Evento somente online.")
        eventos, motivos = sesc.eventos_da_pagina(html, URL, HOJE)
        self.assertEqual(eventos, [])
        self.assertTrue(any(m.endswith("online") for m in motivos), motivos)


class Preco(unittest.TestCase):
    def test_inteira_meia_e_comerciario(self):
        texto = (
            "Valor: R$ 40 (inteira); R$ 36 (conveniados); "
            "R$ 28 (credencial plena Sesc); R$ 20 (meia-entrada para estudantes)"
        )
        self.assertEqual(
            sesc.preco_sesc(texto, ["pago", "gratuito"]),
            {"type": "pago", "text": "R$ 40 (inteira) · R$ 20 (meia) · R$ 28 (comerciário)"},
        )

    def test_rotulo_antes_do_valor(self):
        texto = (
            "QUI e DOM: Inteira – R$ 50,00 | Meia-entrada – R$ 25,00 | "
            "Credencial Plena e Convênio – R$ 15,00 | "
            "SEX e SÁB: Inteira – R$ 60,00 | Meia-entrada – R$ 30,00"
        )
        self.assertEqual(
            sesc.preco_sesc(texto, ["pago"]),
            {"type": "pago", "text": "R$ 50 (inteira) · R$ 25 (meia) · R$ 15 (comerciário)"},
        )

    def test_so_inteira_e_meia(self):
        self.assertEqual(
            sesc.preco_sesc("R$ 50 (inteira) e R$ 25 (meia)"),
            {"type": "pago", "text": "R$ 50 (inteira) · R$ 25 (meia)"},
        )

    def test_gratis(self):
        self.assertEqual(
            sesc.preco_sesc("Entrada gratuita", ["gratuito"]),
            {"type": "gratis", "text": "Grátis"},
        )

    def test_preco_na_ficha_de_copacabana(self):
        eventos, _motivos = sesc.eventos_da_pagina(PAGINA, URL, HOJE)
        ev = eventos[0]
        self.assertEqual(
            ev["cost"],
            {"type": "pago", "text": "R$ 40 (inteira) · R$ 20 (meia) · R$ 28 (comerciário)"},
        )
        self.assertEqual(ev["registration"], "ingresso")
        self.assertEqual(ev["start"], "2026-12-06T19:00:00-03:00")
        self.assertEqual(ev["end"], "2026-12-07T20:30:00-03:00")
        self.assertEqual(ev["bairro"], "Copacabana")
        self.assertEqual(ev["idade_minima"], 18)
        self.assertEqual(ev["categoria"], "cultura")
        self.assertNotIn("SONORIDADE SECRETA", ev["description"]["pt"])
        self.assertTrue(ev["description"]["pt"].startswith("Teatro no Sesc Copacabana"))
        self.assertTrue(validar.url_chave(ev["url"]).endswith("#show-sesc-copacabana-2026-12-06"))


class Fonte(unittest.TestCase):
    def test_sesc_rio_ativo_e_aceitavel_sem_jsonld(self):
        fontes = json.loads((ROOT / "fontes_roles.json").read_text(encoding="utf-8"))["fontes"]
        fonte = next(f for f in fontes if f["id"] == "sesc:rio")
        self.assertTrue(fonte["ativo"])
        self.assertEqual(fonte["cidade"], "rio")
        self.assertEqual(fonte["frequencia"], "diaria")
        self.assertEqual(fonte["categoria_padrao"], "shows")
        self.assertEqual(fonte["tipo"], "sesc")
        ok, motivo = importar.fonte_aceitavel(
            fonte,
            "User-agent: *\nDisallow:\n",
            "<html>sem json-ld</html>",
        )
        self.assertTrue(ok, motivo)
        ok, motivo = importar.fonte_aceitavel(
            fonte,
            "User-agent: *\nDisallow: /programacao\n",
            "<html></html>",
        )
        self.assertFalse(ok, motivo)
        ok, motivo = importar.fonte_aceitavel(
            fonte,
            "User-agent: *\nDisallow:\n",
            "<html></html>",
            termos="You may not use automated devices, scripts, bots.",
        )
        self.assertFalse(ok)
        self.assertIn("ToS", motivo)

    def test_capacidade_aproximada_no_show(self):
        cidade = validar.cidade_por_id("rio")
        ev = {
            "title": "Show Nós 4",
            "venue": "Sesc Copacabana",
            "categoria": "shows",
            "tags": ["shows"],
            "fonte": "sesc:rio",
        }
        importar.aplicar_tamanho_recinto(ev, cidade)
        self.assertEqual(ev["capacidade"], 600)
        self.assertIn("intimo", ev["tags"])
        tijuca = dict(ev, venue="Sesc Tijuca")
        importar.aplicar_tamanho_recinto(tijuca, cidade)
        self.assertEqual(tijuca["capacidade"], 400)
        ginasio = dict(ev, venue="Sesc Ginástico")
        importar.aplicar_tamanho_recinto(ginasio, cidade)
        self.assertEqual(ginasio["capacidade"], 500)


if __name__ == "__main__":
    unittest.main()
