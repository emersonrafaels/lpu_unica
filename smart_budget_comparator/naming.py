"""Nome padronizado dos resultados: BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME_DA_BASE> (pasta em output/ e arquivos)."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

RESULT_PREFIX = "BASE_RESULTADO_MATCH_CONTEXTUAL_"
EXTENSIONS = {"json": ".json", "excel": ".xlsx", "html": ".html"}
# nomes usados antes da padronização (resultados antigos continuam abrindo no painel e no --excel)
LEGACY = {"json": "analise_comparativa.json", "excel": "comparativo_propostas.xlsx", "html": "relatorio_comparativo.html"}


def _normalize(stem: str) -> str:
    s = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]+", "_", s).strip("_")


def inputs_name(bases: list[str | Path]) -> str:
    """Nome usado no resultado quando há várias bases: o prefixo comum dos nomes dos arquivos (ex.: propostas_alfa.xlsx +
    propostas_beta.xlsx → PROPOSTAS) ou, sem prefixo comum, o primeiro arquivo + _E_MAIS_<n>."""
    stems = [_normalize(Path(str(b)).stem) for b in bases]
    if len(stems) == 1:
        return stems[0] or "BASE"
    parts = [s.split("_") for s in stems]
    common = []
    for tokens in zip(*parts):
        if len(set(tokens)) != 1:
            break
        common.append(tokens[0])
    prefix = "_".join(common)
    return prefix if len(prefix) >= 3 else f"{stems[0]}_E_MAIS_{len(stems) - 1}"


def result_name(base: str | Path) -> str:
    """'base_ficticia.csv' → 'BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA' (maiúsculas, sem acento, só A-Z, 0-9 e _)."""
    stem = Path(str(base)).stem
    if stem.upper().startswith(RESULT_PREFIX):
        stem = stem[len(RESULT_PREFIX):]
    s = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode().upper()
    return RESULT_PREFIX + (re.sub(r"[^A-Z0-9]+", "_", s).strip("_") or "BASE")


def analysis_name(analysis) -> str:
    """Nome gravado no resultado (ou, em resultados antigos, derivado de source_input)."""
    return getattr(analysis, "result_name", "") or result_name(analysis.source_input)
