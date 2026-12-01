"""Sobe o painel web: `python -m comparador_inteligente.painel [--host 127.0.0.1] [--porta 8000] [--sem-navegador]`."""

from __future__ import annotations

import argparse
import sys

from .launcher import subir


def main() -> int:
    p = argparse.ArgumentParser(description="Painel web do Comparador Inteligente de Orçamentos · Match Contextual")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--porta", type=int, default=8000)
    p.add_argument("--sem-navegador", action="store_true", help="não abre o navegador")
    a = p.parse_args()
    return subir(a.host, a.porta, abrir=not a.sem_navegador)


if __name__ == "__main__":
    sys.exit(main())
