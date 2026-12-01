"""Verificação final do arquivo gerado: abre com openpyxl, confere abas obrigatórias e referências das fórmulas."""

from __future__ import annotations

import re
from pathlib import Path

FIXED_SHEETS = ["Resumo Executivo", "Itens Exclusivos", "Divergências Técnicas", "Validação Humana", "Rastreabilidade"]


def verify_xlsx(path: Path) -> list[str]:
    import openpyxl

    problems: list[str] = []
    try:
        wb = openpyxl.load_workbook(path)  # fórmulas como texto
    except Exception as e:  # noqa: BLE001
        return [f"o arquivo não abre: {e}"]
    naming = wb.sheetnames
    for sheet in FIXED_SHEETS:
        if sheet not in naming:
            problems.append(f"aba obrigatória ausente: {sheet}")
    if not any(n.startswith("Comparativo ") for n in naming):
        problems.append("nenhuma aba 'Comparativo <fase>'")
    ref_aba = re.compile(r"'([^']+)'!")
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                v = c.value
                if isinstance(v, str) and v.startswith("="):
                    if v.count("(") != v.count(")"):
                        problems.append(f"{ws.title}!{c.coordinate}: parênteses desbalanceados")
                    for target in ref_aba.findall(v):
                        if target not in naming:
                            problems.append(f"{ws.title}!{c.coordinate}: referência a aba inexistente '{target}'")
                    if "#REF" in v:
                        problems.append(f"{ws.title}!{c.coordinate}: #REF")
    wb.close()
    return problems
