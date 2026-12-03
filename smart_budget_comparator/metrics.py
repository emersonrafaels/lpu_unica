"""Métricas do resultado (mesma lógica da aba Resumo Executivo do Excel), usadas pelo painel web e pelo relatório HTML.

Os indicadores são calculados por **escopo**: "Todas as fases" e cada fase isolada. O painel e o relatório HTML têm um
seletor de escopo, e todos os números da tela passam a refletir só aquele escopo.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from .consolidation import opportunities
from .naming import analysis_name
from .schemas import ConsolidatedAnalysis, ComparisonGroup

EQUIVALENCE_CLASSES = ["EQUIVALENTE", "EQUIVALENCIA_COMPOSTA", "PARCIALMENTE_EQUIVALENTE", "POSSIVEL_EQUIVALENCIA", "NAO_EQUIVALENTE"]
COVERAGE_CLASSES = ["PRESENTE_NOS_TRES", "PRESENTE_EM_DOIS", "EXCLUSIVO_DE_UM", "COBERTURA_INDETERMINADA"]
COMPARABILITY_CLASSES = ["COMPARAVEL_DIRETAMENTE", "COMPARAVEL_POR_COMPOSICAO", "COMPARAVEL_APOS_CONVERSAO", "COMPARAVEL_COM_RESSALVAS", "NAO_COMPARAVEL"]
CONFIRMED = ("EQUIVALENTE", "EQUIVALENCIA_COMPOSTA")
ALL_SCOPE = "all"
ALL_SCOPE_LABEL = "Todas as fases"


def _count(groups: list[ComparisonGroup], field_name: str, order: list[str]) -> dict[str, int]:
    c = Counter(getattr(g, field_name) for g in groups)
    return {k: c.get(k, 0) for k in order} | {k: v for k, v in c.items() if k not in order}


def _present(g: ComparisonGroup, supplier: str):
    return next((fn for fn in g.suppliers if fn.supplier_name == supplier and fn.coverage_status == "PRESENTE"), None)


def _n_present(g: ComparisonGroup) -> int:
    return sum(fn.coverage_status == "PRESENTE" for fn in g.suppliers)


def exclusives(analysis: ConsolidatedAnalysis) -> list[dict[str, Any]]:
    """Registros de grupos com um único fornecedor presente (mesmo critério da aba Itens Exclusivos)."""
    out = []
    for g in analysis.groups:
        present = [fn for fn in g.suppliers if fn.coverage_status == "PRESENTE"]
        if len(present) != 1:
            continue
        fn = present[0]
        for i, rid in enumerate(fn.original_record_ids):
            out.append({
                "phase": g.phase, "supplier": fn.supplier_name, "record_id": rid, "item_id": fn.original_item_ids[i],
                "description": fn.original_descriptions[i], "category": " / ".join(x for x in (g.category, g.subcategory) if x),
                "qty": fn.quantities[i], "unit": fn.units[i] or "", "total_price": fn.total_prices[i],
                "group_id": g.comparison_group_id, "coverage": g.coverage_class,
                "rationale": " — ".join(x for x in (g.absence_hypothesis, g.absence_rationale) if x), "score": g.confidence_score,
            })
    return out


def funnel(gs: list[ComparisonGroup]) -> dict[str, int]:
    """Funil encadeado: cada etapa é um subconjunto da anterior (os números só diminuem).

    services        serviços identificados (cada um junta o item correspondente de cada fornecedor)
    multi_supplier  ... cotados por 2 ou mais fornecedores
    same_service    ... e confirmados como o mesmo serviço (equivalente ou equivalência composta)
    price_compared  ... e com preço comparado lado a lado (mesma base de comparação)
    """
    multi = [g for g in gs if _n_present(g) >= 2]
    same = [g for g in multi if g.equivalence_class in CONFIRMED]
    priced = [g for g in same if g.comparison_basis != "NAO_COMPARADO"]
    return {"services": len(gs), "multi_supplier": len(multi), "same_service": len(same), "price_compared": len(priced)}


def _scope(analysis: ConsolidatedAnalysis, key: str, label: str, phases: list[str], ops: list[dict], excl: list[dict]) -> dict[str, Any]:
    """Indicadores de um escopo (uma fase ou todas): fornecedores, funil, cobertura e destaques."""
    gs = [g for g in analysis.groups if g.phase in phases]
    ops = [o for o in ops if o["phase"] in phases]
    excl = [x for x in excl if x["phase"] in phases]
    trace = [t for t in analysis.traceability if t.phase in phases]
    n_sup = len(analysis.suppliers)
    sups = []
    for supplier in analysis.suppliers:
        totals = [t for t in analysis.totals if t.phase in phases and t.supplier == supplier]
        if not totals:
            continue
        analyzed = sum(t.grouped_value for t in totals)
        # total declarado só quando todas as fases do escopo o declaram (senão a soma enganaria)
        declared = None if any(t.declared_total is None for t in totals) else sum(t.declared_total for t in totals)
        comparable = sum(fn.composition_total or 0 for g in gs if g.comparison_basis != "NAO_COMPARADO" if (fn := _present(g, supplier)))
        has_price = any(t.unit_price is not None or t.total_price is not None for t in trace if t.supplier == supplier)
        sups.append({
            "supplier": supplier,
            "has_prices": has_price,
            "analyzed_value": round(analyzed, 2),
            "declared_total": declared,
            "declared_diff": round(analyzed - declared, 2) if declared is not None else None,
            "input_records": sum(t.input_records for t in totals),
            "grouped_records": sum(t.grouped_records for t in totals),
            "excluded_records": sum(t.input_records - t.grouped_records for t in totals),
            "excluded_value": sum(t.excluded_records_value for t in totals),
            "groups_present": sum(1 for g in gs if _present(g, supplier)),
            "exclusives": sum(1 for x in excl if x["supplier"] == supplier),
            "comparable_value": round(comparable, 2),
            "comparable_pct": comparable / analyzed if analyzed else None,
            "lowest_price_count": sum(1 for g in gs if g.lowest_price_supplier == supplier),
            "excess_over_lowest": round(sum(o["excess"] for o in ops if o["supplier"] == supplier), 2),
        })
    priced = sorted((f for f in sups if f["has_prices"] and f["analyzed_value"]), key=lambda f: f["analyzed_value"])
    cheapest = priced[0] if priced else None
    priciest = priced[-1] if len(priced) > 1 else None
    present_counts = [_n_present(g) for g in gs]
    return {
        "key": key,
        "phase": label,
        "phases": phases,
        "records": len(trace),
        "grouped_records": sum(t.disposition == "AGRUPADO" for t in trace),
        "groups": len(gs),
        "compared_groups": sum(g.comparison_basis != "NAO_COMPARADO" for g in gs),
        "funnel": funnel(gs),
        "coverage": {
            "all_suppliers": sum(c == n_sup for c in present_counts),
            "some_suppliers": sum(2 <= c < n_sup for c in present_counts),
            "one_supplier": sum(c <= 1 for c in present_counts),
        },
        "exclusives": len(excl),
        "human_review": sum(g.needs_human_review for g in gs),
        "alerts": sum(1 for a in analysis.alerts if a.phase in phases),
        "avg_score": round(sum(g.confidence_score for g in gs) / len(gs), 1) if gs else None,
        "total_excess": round(sum(o["excess"] for o in ops), 2),
        "opportunities_count": len(ops),
        "cheapest_supplier": cheapest["supplier"] if cheapest else None,
        "cheapest_value": cheapest["analyzed_value"] if cheapest else None,
        "priciest_supplier": priciest["supplier"] if priciest else None,
        "priciest_value": priciest["analyzed_value"] if priciest else None,
        "per_equivalence": _count(gs, "equivalence_class", EQUIVALENCE_CLASSES),
        "per_coverage": _count(gs, "coverage_class", COVERAGE_CLASSES),
        "per_comparability": _count(gs, "financial_comparability", COMPARABILITY_CLASSES),
        "per_discipline": dict(Counter(g.discipline or "—" for g in gs).most_common()),
        "suppliers": sups,
    }


def summary(analysis: ConsolidatedAnalysis, top: int = 15) -> dict[str, Any]:
    """Indicadores por escopo (todas as fases e cada fase), por fornecedor, mais as listas de destaque."""
    excl = exclusives(analysis)
    ops = opportunities(analysis.groups)
    per_phase = [_scope(analysis, phase, phase, [phase], ops, excl) for phase in analysis.phases]
    whole = _scope(analysis, ALL_SCOPE, ALL_SCOPE_LABEL, list(analysis.phases), ops, excl)
    divergent = sorted((g for g in analysis.groups if g.max_min_diff_pct is not None), key=lambda g: -(g.max_min_diff_pct or 0))
    return {
        "name": analysis_name(analysis),
        "case_name": getattr(analysis, "case_name", ""),
        "has_prices": analysis.has_prices,
        "source_files": analysis.source_files or [analysis.source_input],
        "base": analysis.source_input,
        "model": analysis.model,
        "generated_at": analysis.generated_at,
        "suppliers": analysis.suppliers,
        "phases": analysis.phases,
        # seletor de escopo: "Todas as fases" primeiro; com uma fase só, mostra apenas ela
        "scopes": ([whole] if len(analysis.phases) > 1 else []) + per_phase,
        "overall": {
            "records": whole["records"],
            "grouped_records": whole["grouped_records"],
            "groups": whole["groups"],
            "compared_groups": whole["compared_groups"],
            "equivalent": sum(g.equivalence_class in CONFIRMED for g in analysis.groups),
            "present_in_all": whole["coverage"]["all_suppliers"],
            "exclusives": whole["exclusives"],
            "human_review": whole["human_review"],
            "alerts": whole["alerts"],
            "avg_score": whole["avg_score"],
            "total_excess": whole["total_excess"],
        },
        "per_phase": per_phase,
        "opportunities": ops,
        "largest_differences": [{
            "phase": g.phase, "group_id": g.comparison_group_id, "description": g.standard_description, "base": g.comparison_basis,
            "diff_pct": g.max_min_diff_pct, "lowest_price": g.lowest_comparable_price,
            "lowest_price_supplier": g.lowest_price_supplier, "classification": g.equivalence_class,
        } for g in divergent],
        "exclusives": excl,
        "human_review": [{
            "phase": g.phase, "group_id": g.comparison_group_id, "description": g.standard_description, "classification": g.equivalence_class,
            "comparability": g.financial_comparability, "score": g.confidence_score, "reasons": g.human_review_reasons,
        } for g in analysis.groups if g.needs_human_review],
        "alerts": [a.model_dump() for a in analysis.alerts],
        "model_scope_divergences": analysis.model_scope_divergences,
        "limitations": analysis.limitations,
    }
