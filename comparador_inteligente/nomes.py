"""Nome padronizado dos resultados: BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME_DA_BASE> (pasta em saida/ e arquivos)."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

PREFIXO_RESULTADO = "BASE_RESULTADO_MATCH_CONTEXTUAL_"
EXTENSOES = {"json": ".json", "excel": ".xlsx", "html": ".html"}
# nomes usados antes da padronização (resultados antigos continuam abrindo no painel e no --excel)
LEGADO = {"json": "analise_comparativa.json", "excel": "comparativo_propostas.xlsx", "html": "relatorio_comparativo.html"}


def _normalizar(stem: str) -> str:
    s = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]+", "_", s).strip("_")


def nome_bases(bases: list[str | Path]) -> str:
    """Nome usado no resultado quando há várias bases: o prefixo comum dos nomes dos arquivos (ex.: propostas_alfa.xlsx +
    propostas_beta.xlsx → PROPOSTAS) ou, sem prefixo comum, o primeiro arquivo + _E_MAIS_<n>."""
    stems = [_normalizar(Path(str(b)).stem) for b in bases]
    if len(stems) == 1:
        return stems[0] or "BASE"
    partes = [s.split("_") for s in stems]
    comum = []
    for tokens in zip(*partes):
        if len(set(tokens)) != 1:
            break
        comum.append(tokens[0])
    prefixo = "_".join(comum)
    return prefixo if len(prefixo) >= 3 else f"{stems[0]}_E_MAIS_{len(stems) - 1}"


def nome_resultado(base: str | Path) -> str:
    """'base_ficticia.csv' → 'BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA' (maiúsculas, sem acento, só A-Z, 0-9 e _)."""
    stem = Path(str(base)).stem
    if stem.upper().startswith(PREFIXO_RESULTADO):
        stem = stem[len(PREFIXO_RESULTADO):]
    s = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode().upper()
    return PREFIXO_RESULTADO + (re.sub(r"[^A-Z0-9]+", "_", s).strip("_") or "BASE")


def nome_da_analise(analise) -> str:
    """Nome gravado no resultado (ou, em resultados antigos, derivado de base_origem)."""
    return getattr(analise, "nome_resultado", "") or nome_resultado(analise.base_origem)
