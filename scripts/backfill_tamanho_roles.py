#!/usr/bin/env python3
"""Aplica capacidade + tags massivo/grande nos rolês já gravados.

Idempotente: roda de novo sem mudar o que já está certo.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import importar
import validar

ROOT = Path(__file__).resolve().parents[1]


def _gravar(path: Path, dados: dict) -> None:
    path.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def backfill(root: Path | None = None) -> dict[str, dict[str, int]]:
    """Atualiza roles.json das cidades ativas. Devolve contagens por arquivo."""
    base = root or ROOT
    cfg = base / "config.json"
    cidades = validar.cidades_ativas(cfg) if cfg.exists() else validar.cidades_ativas()
    contagem: dict[str, dict[str, int]] = {}
    for cidade in cidades:
        pasta = base / "data" / cidade["id"]
        path = pasta / "roles.json"
        if not path.exists():
            continue
        dados = json.loads(path.read_text(encoding="utf-8"))
        n = 0
        massivo = 0
        grande = 0
        for ev in dados.get("events") or []:
            if not isinstance(ev, dict):
                continue
            if importar.aplicar_tamanho_recinto(ev, cidade):
                n += 1
            tags = ev.get("tags") or []
            if "massivo" in tags:
                massivo += 1
            elif "grande" in tags:
                grande += 1
        if n:
            _gravar(path, dados)
        contagem[f"{cidade['id']}/roles.json"] = {
            "alterados": n,
            "massivo": massivo,
            "grande": grande,
        }
    return contagem


def main(argv=None) -> int:
    contagem = backfill()
    for nome, nums in contagem.items():
        print(
            f"{nome}: alterados={nums['alterados']} "
            f"massivo={nums['massivo']} grande={nums['grande']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
