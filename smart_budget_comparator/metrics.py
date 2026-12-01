"""Métricas do resultado (mesma lógica da aba Resumo Executivo do Excel), usadas pelo painel web e pelo relatório HTML."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .consolidation import opportunities
from .naming import analysis_name
from .schemas import ConsolidatedAnalysis, ComparisonGroup

EQUIVALENCE_CLASSES = ["EQUIVALENTE", "EQUIVALENCIA_COMPOSTA", "PARCIALMENTE_EQUIVALENTE", "POSSIVEL_EQUIVALENCIA", "NAO_EQUIVALENTE"]
COVERAGE_CLASSES = ["PRESENTE_NOS_TRES", "PRESENTE_EM_DOIS", "EXCLUSIVO_DE_UM", "COBERTURA_INDETERMINADA"]
COMPARABILITY_CLASSES = ["COMPARAVEL_DIRETAMENTE", "COMPARAVEL_POR_COMPOSICAO", "COMPARAVEL_APOS_CONVERSAO", "COMPARAVEL_COM_RESSALVAS", "NAO_COMPARAVEL"]


def _count(groups: list[ComparisonGroup], field_name: str, order: list[str]) -> dict[str, int]:
    c = Counter(getattr(g, field_name) for g in groups)
    return {k: c.get(k, 0) for k in order} | {k: v for k, v in c.items() if k not in order}


def _present(g: ComparisonGroup, supplier: str):
    return next((fn for fn in g.suppliers if fn.supplier_name == supplier and fn.coverage_status == "PRESENTE"), None)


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


def summary(analysis: ConsolidatedAnalysis, top: int = 15) -> dict[str, Any]:
    """Indicadores gerais, por fase e por fornecedor, mais as listas de destaque (oportunidades, divergências...)."""
    totals = {(t.phase, t.supplier): t for t in analysis.totals}
    excl = exclusives(analysis)
    ops = opportunities(analysis.groups)
    per_phase = []
    for phase in analysis.phases:
        gs = [g for g in analysis.groups if g.phase == phase]
        sups = []
        for supplier in analysis.suppliers:
            t = totals.get((phase, supplier))
            if t is None:
                continue
            comparable = sum(fn.composition_total or 0 for g in gs if g.comparison_basis != "NAO_COMPARADO" if (fn := _present(g, supplier)))
            has_price = any(t2.unit_price is not None or t2.total_price is not None
                            for t2 in analysis.traceability if t2.phase == phase and t2.supplier == supplier)
            sups.append({
                "supplier": supplier,
                "has_prices": has_price,
                "analyzed_value": round(t.grouped_value, 2),
                "declared_total": t.declared_total,
                "declared_diff": round(t.grouped_value - t.declared_total, 2) if t.declared_total is not None else None,
                "input_records": t.input_records,
                "grouped_records": t.grouped_records,
                "excluded_records": t.input_records - t.grouped_records,
                "excluded_value": t.excluded_records_value,
                "groups_present": sum(1 for g in gs if _present(g, supplier)),
                "exclusives": sum(1 for x in excl if x["phase"] == phase and x["supplier"] == supplier),
                "comparable_value": round(comparable, 2),
                "comparable_pct": comparable / t.grouped_value if t.grouped_value else None,
                "lowest_price_count": sum(1 for g in gs if g.lowest_price_supplier == supplier),
                "excess_over_lowest": round(sum(o["excess"] for o in ops if o["phase"] == phase and o["supplier"] == supplier), 2),
            })
        compared = [g for g in gs if g.comparison_basis != "NAO_COMPARADO"]
        per_phase.append({
            "phase": phase,
            "groups": len(gs),
            "compared_groups": len(compared),
            "human_review": sum(g.needs_human_review for g in gs),
            "avg_score": round(sum(g.confidence_score for g in gs) / len(gs), 1) if gs else None,
            "per_equivalence": _count(gs, "equivalence_class", EQUIVALENCE_CLASSES),
            "per_coverage": _count(gs, "coverage_class", COVERAGE_CLASSES),
            "per_comparability": _count(gs, "financial_comparability", COMPARABILITY_CLASSES),
            "per_discipline": dict(Counter(g.discipline or "—" for g in gs).most_common()),
            "alerts": sum(1 for a in analysis.alerts if a.phase == phase),
            "suppliers": sups,
        })

    divergent = sorted((g for g in analysis.groups if g.max_min_diff_pct is not None),
                         key=lambda g: -(g.max_min_diff_pct or 0))
    return {
        "name": analysis_name(analysis),
        "has_prices": analysis.has_prices,
        "source_files": analysis.source_files or [analysis.source_input],
        "base": analysis.source_input,
        "model": analysis.model,
        "generated_at": analysis.generated_at,
        "suppliers": analysis.suppliers,
        "phases": analysis.phases,
        "overall": {
            "records": len(analysis.traceability),
            "grouped_records": sum(r.disposition == "AGRUPADO" for r in analysis.traceability),
            "groups": len(analysis.groups),
            "compared_groups": sum(g.comparison_basis != "NAO_COMPARADO" for g in analysis.groups),
            "equivalent": sum(g.equivalence_class in ("EQUIVALENTE", "EQUIVALENCIA_COMPOSTA") for g in analysis.groups),
            "present_in_all": sum(g.coverage_class == "PRESENTE_NOS_TRES" for g in analysis.groups),
            "exclusives": len(excl),
            "human_review": sum(g.needs_human_review for g in analysis.groups),
            "alerts": len(analysis.alerts),
            "avg_score": round(sum(g.confidence_score for g in analysis.groups) / len(analysis.groups), 1) if analysis.groups else None,
            "total_excess": round(sum(o["excess"] for o in ops), 2),
        },
        "per_phase": per_phase,
        "opportunities": ops[: top * 4],
        "largest_differences": [{
            "phase": g.phase, "group_id": g.comparison_group_id, "description": g.standard_description, "base": g.comparison_basis,
            "diff_pct": g.max_min_diff_pct, "lowest_price": g.lowest_comparable_price,
            "lowest_price_supplier": g.lowest_price_supplier, "classification": g.equivalence_class,
        } for g in divergent[:top]],
        "exclusives": excl,
        "human_review": [{
            "phase": g.phase, "group_id": g.comparison_group_id, "description": g.standard_description, "classification": g.equivalence_class,
            "comparability": g.financial_comparability, "score": g.confidence_score, "reasons": g.human_review_reasons,
        } for g in analysis.groups if g.needs_human_review],
        "alerts": [a.model_dump() for a in analysis.alerts],
        "model_scope_divergences": analysis.model_scope_divergences,
        "limitations": analysis.limitations,
    }
