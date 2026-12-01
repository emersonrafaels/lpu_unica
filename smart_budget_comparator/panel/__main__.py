"""Sobe o painel web: `python -m smart_budget_comparator.panel [--host 127.0.0.1] [--port 8000] [--no-browser]`."""

from __future__ import annotations

import argparse
import sys

from .launcher import serve


def main() -> int:
    p = argparse.ArgumentParser(description="Painel web do Comparador Inteligente de Orçamentos · Match Contextual")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--no-browser", action="store_true", help="não abre o navegador")
    a = p.parse_args()
    return serve(a.host, a.port, open_after=not a.no_browser)


if __name__ == "__main__":
    sys.exit(main())
