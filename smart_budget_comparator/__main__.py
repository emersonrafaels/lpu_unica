"""Linha de comando.

    python -m smart_budget_comparator analisar data/propostas.xlsx                 # base → JSON + Excel (chama o modelo)
    python -m smart_budget_comparator analisar base.csv --simulated respostas.json   # sem modelo: respostas prontas por fase
    python -m smart_budget_comparator excel output/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS.json
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import ROOT, load_config
from .pipeline import analyze, excel_from_json, result_name_for
from .verification import verify_xlsx


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="smart_budget_comparator", description="Comparativo técnico-comercial de propostas de obra")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="analisa a base consolidada e gera JSON + Excel")
    a.add_argument("base", type=Path, help="base consolidada (.xlsx, .xlsm ou .csv)")
    a.add_argument("--sheet", help="aba da planilha (padrão: a primeira)")
    a.add_argument("--output", type=Path, help="pasta de saída (padrão: output/<nome da base>)")
    a.add_argument("--model", help='"provedor:modelo" (sobrescreve config/settings.toml)')
    a.add_argument("--simulated", type=Path, help="JSON {fase: resposta do modelo} para rodar sem chamar o modelo")
    e = sub.add_parser("excel", help="regera o Excel e o HTML a partir do JSON de um resultado")
    e.add_argument("json", type=Path)
    e.add_argument("--output", type=Path)
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for name in ("httpx", "anthropic"):
        logging.getLogger(name).setLevel(logging.WARNING)

    if args.cmd == "analyze":
        output = args.output or ROOT / "output" / result_name_for(args.base)
        json_file, xlsx_file = analyze(args.base, output, load_config(args.model), args.sheet, args.simulated)
        print(f"JSON:  {json_file}")
    else:
        xlsx_file = excel_from_json(args.json, args.output or args.json.parent)
    problems = verify_xlsx(xlsx_file)
    print(f"Excel: {xlsx_file}")
    if problems:
        print("Problemas na verificação do Excel:\n- " + "\n- ".join(problems))
        return 1
    print("Verificação do Excel: OK (abre, abas obrigatórias presentes, fórmulas íntegras)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
