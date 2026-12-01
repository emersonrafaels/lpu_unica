"""Verificação final do arquivo gerado: abre com openpyxl, confere abas obrigatórias e referências das fórmulas."""

from __future__ import annotations

import re
from pathlib import Path

ABAS_FIXAS = ["Resumo Executivo", "Itens Exclusivos", "Divergências Técnicas", "Validação Humana", "Rastreabilidade"]


def verificar_xlsx(caminho: Path) -> list[str]:
    import openpyxl

    problemas: list[str] = []
    try:
        wb = openpyxl.load_workbook(caminho)  # fórmulas como texto
    except Exception as e:  # noqa: BLE001
        return [f"o arquivo não abre: {e}"]
    nomes = wb.sheetnames
    for aba in ABAS_FIXAS:
        if aba not in nomes:
            problemas.append(f"aba obrigatória ausente: {aba}")
    if not any(n.startswith("Comparativo ") for n in nomes):
        problemas.append("nenhuma aba 'Comparativo <fase>'")
    ref_aba = re.compile(r"'([^']+)'!")
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                v = c.value
                if isinstance(v, str) and v.startswith("="):
                    if v.count("(") != v.count(")"):
                        problemas.append(f"{ws.title}!{c.coordinate}: parênteses desbalanceados")
                    for alvo in ref_aba.findall(v):
                        if alvo not in nomes:
                            problemas.append(f"{ws.title}!{c.coordinate}: referência a aba inexistente '{alvo}'")
                    if "#REF" in v:
                        problemas.append(f"{ws.title}!{c.coordinate}: #REF")
    wb.close()
    return problemas
