"""Linha de comando.

    python -m comparador_inteligente analisar dados/propostas.xlsx                 # base → JSON + Excel (chama o modelo)
    python -m comparador_inteligente analisar base.csv --simulado respostas.json   # sem modelo: respostas prontas por fase
    python -m comparador_inteligente excel saida/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS.json
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import ROOT, carregar_config
from .pipeline import analisar, excel_de_json, resultado_de
from .verificacao import verificar_xlsx


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="comparador_inteligente", description="Comparativo técnico-comercial de propostas de obra")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analisar", help="analisa a base consolidada e gera JSON + Excel")
    a.add_argument("base", type=Path, help="base consolidada (.xlsx, .xlsm ou .csv)")
    a.add_argument("--aba", help="aba da planilha (padrão: a primeira)")
    a.add_argument("--saida", type=Path, help="pasta de saída (padrão: saida/<nome da base>)")
    a.add_argument("--modelo", help='"provedor:modelo" (sobrescreve config/settings.toml)')
    a.add_argument("--simulado", type=Path, help="JSON {fase: resposta do modelo} para rodar sem chamar o modelo")
    e = sub.add_parser("excel", help="regera o Excel e o HTML a partir do JSON de um resultado")
    e.add_argument("json", type=Path)
    e.add_argument("--saida", type=Path)
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    for fluxo in (sys.stdout, sys.stderr):
        if hasattr(fluxo, "reconfigure"):
            fluxo.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for nome in ("httpx", "anthropic"):
        logging.getLogger(nome).setLevel(logging.WARNING)

    if args.cmd == "analisar":
        saida = args.saida or ROOT / "saida" / resultado_de(args.base)
        arq_json, arq_xlsx = analisar(args.base, saida, carregar_config(args.modelo), args.aba, args.simulado)
        print(f"JSON:  {arq_json}")
    else:
        arq_xlsx = excel_de_json(args.json, args.saida or args.json.parent)
    problemas = verificar_xlsx(arq_xlsx)
    print(f"Excel: {arq_xlsx}")
    if problemas:
        print("Problemas na verificação do Excel:\n- " + "\n- ".join(problemas))
        return 1
    print("Verificação do Excel: OK (abre, abas obrigatórias presentes, fórmulas íntegras)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
