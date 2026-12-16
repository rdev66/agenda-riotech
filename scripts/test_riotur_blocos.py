"""Parser Riotur blocos: fixture 2026, sem rede."""
from __future__ import annotations

import datetime as dt
import json
import unittest
from pathlib import Path

import importar
import riotur_blocos
import validar

FIX = Path(__file__).parent / "fixtures" / "riotur_blocos_2026.txt"
URL = "https://www.carnavalderua.rio/"


class TestRioturBlocos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.texto = FIX.read_text(encoding="utf-8")
        cls.evs = riotur_blocos.eventos_do_texto(cls.texto, URL, ano=2026)

    def test_fixture_conta_e_pula_sambodromo(self):
        titulos = [e["title"] for e in self.evs]
        self.assertIn("Cordão da Bola Preta", titulos)
        self.assertIn("Bloquinho Infantil do Leblon", titulos)
        self.assertIn("Megabloco da Orla", titulos)
        self.assertTrue(all("ensaio" not in t.lower() for t in titulos))
        self.assertTrue(all("sambódromo" not in (e.get("venue") or "").lower() for e in self.evs))
        self.assertEqual(len(self.evs), 7)

    def test_campos_concentracao_e_gratis(self):
        bola = next(e for e in self.evs if e["title"] == "Cordão da Bola Preta")
        self.assertEqual(bola["start"], "2026-02-14T07:00:00-03:00")
        self.assertEqual(bola["bairro"], "Centro")
        self.assertIn("Primeiro de Março", bola["venue"])
        self.assertEqual(bola["cost"]["type"], "gratis")
        self.assertIn("de-graca", bola["tags"])
        self.assertIn("megabloco", bola["tags"])
        self.assertIn("massivo", bola["tags"])
        self.assertEqual(bola["capacidade"], 500000)
        self.assertEqual(bola["categoria"], "megabloco")
        self.assertEqual(bola["fonte"], "riotur:blocos")

    def test_fim_e_infantil(self):
        banda = next(e for e in self.evs if e["title"] == "Banda de Ipanema")
        self.assertEqual(banda["end"], "2026-02-15T19:00:00-03:00")
        kids = next(e for e in self.evs if "Infantil" in e["title"])
        self.assertIn("infantil", kids["tags"])
        self.assertEqual(kids["categoria"], "infantil")
        self.assertEqual(kids["bairro"], "Leblon")

    def test_json_api_e_html(self):
        payload = {
            "blocos": [
                {
                    "nome": "Bloco Teste API",
                    "date": "2026-02-16",
                    "hora": "11:00",
                    "endereco": "Praça Mauá, 1",
                    "bairro": "Centro",
                    "megabloco": False,
                    "publico": 800,
                }
            ]
        }
        evs = riotur_blocos.eventos_do_json(payload, URL)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["title"], "Bloco Teste API")
        self.assertEqual(evs[0]["start"], "2026-02-16T11:00:00-03:00")
        self.assertIn("intimo", evs[0]["tags"])

        html = "<html><body><p>Dia 14/02:</p><p>Bloco HTML Av. Rio Branco, 1 (Centro) Horário: 08:00</p></body></html>"
        html_evs = riotur_blocos.eventos_da_pagina(html, URL, hoje=dt.date(2026, 1, 10))
        self.assertEqual(len(html_evs), 1)
        self.assertEqual(html_evs[0]["title"], "Bloco HTML")

    def test_importador_agenda_blocos_dry(self):
        """A fonte existe, é do tipo riotur_blocos e o caminho --agenda blocos grava blocos.json."""
        fontes = json.loads((validar.ROOT / "fontes_roles.json").read_text(encoding="utf-8"))
        fonte = next(f for f in fontes["fontes"] if f["id"] == "riotur:blocos")
        self.assertIn("ativo", fonte)
        self.assertEqual(fonte["tipo"], "riotur_blocos")
        destino = importar._arquivo_agenda("blocos", "rio")
        self.assertTrue(str(destino).endswith("data/rio/blocos.json"))

    def test_dedup_com_roles_e_tech(self):
        lista: list[dict] = []
        hoje = dt.date(2026, 1, 10)
        novo = dict(self.evs[0])
        outra = [
            {
                "title": novo["title"],
                "start": novo["start"],
                "venue": novo["venue"],
                "url": "https://exemplo.org/ja-no-roles",
                "tags": ["festa-popular"],
            }
        ]
        # Mesmo título+hora+lugar na outra agenda → não entra.
        self.assertEqual(
            importar.merge(lista, novo, hoje, set(), agenda="blocos", outra=outra),
            "já na outra agenda",
        )
        self.assertEqual(len(lista), 0)
        self.assertEqual(
            importar.merge(lista, novo, hoje, set(), agenda="blocos", outra=[]),
            "novo",
        )


if __name__ == "__main__":
    unittest.main()
