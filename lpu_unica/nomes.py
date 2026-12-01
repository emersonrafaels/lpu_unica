"""Nome padronizado dos resultados: BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME_DA_BASE> (pasta em saida/ e arquivos)."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

PREFIXO_RESULTADO = "BASE_RESULTADO_MATCH_CONTEXTUAL_"
EXTENSOES = {"json": ".json", "excel": ".xlsx", "html": ".html"}
# nomes usados antes da padronização (resultados antigos continuam abrindo no painel e no --excel)
LEGADO = {"json": "analise_comparativa.json", "excel": "comparativo_propostas.xlsx", "html": "relatorio_comparativo.html"}


def nome_resultado(base: str | Path) -> str:
    """'base_ficticia.csv' → 'BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA' (maiúsculas, sem acento, só A-Z, 0-9 e _)."""
    stem = Path(str(base)).stem
    if stem.upper().startswith(PREFIXO_RESULTADO):
        stem = stem[len(PREFIXO_RESULTADO):]
    s = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode().upper()
    return PREFIXO_RESULTADO + (re.sub(r"[^A-Z0-9]+", "_", s).strip("_") or "BASE")
