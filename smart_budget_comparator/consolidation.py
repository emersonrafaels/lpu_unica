"""Consolidação determinística: transforma a resposta do modelo (ids) no JSON final, com valores da base original.

Garantias aplicadas aqui, independentemente do que o modelo responder:
- cada registro aparece em exatamente um lugar (grupo, excluído ou agregador hierárquico);
- registros esquecidos pelo modelo viram grupos "não classificados" com validação humana obrigatória;
- preços, quantidades e descrições vêm da base; ausência de valor fica None (nunca zero);
- menor preço só é apontado quando a comparação financeira é válida (mesma unidade ou composição equivalente);
- totais conciliados com a base e com os totais/subtotais declarados pelos fornecedores.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime

from .loader import Record
from .schemas import (
    ReconciliationAlert,
    ConsolidatedAnalysis,
    Divergence,
    SupplierInGroup,
    ComparisonGroup,
    GroupLLM,
    TraceRecord,
    PhaseResultLLM,
    SupplierPhaseTotals,
)

CONFIRMED_CLASSES = ("EQUIVALENTE", "EQUIVALENCIA_COMPOSTA")
TOL = 0.005  # 0,5% — abaixo disso não é divergência

_UNITS = {
    "m2": "m2", "m²": "m2", "mq": "m2", "metro quadrado": "m2", "metros quadrados": "m2",
    "m3": "m3", "m³": "m3", "metro cubico": "m3", "metros cubicos": "m3",
    "m": "m", "ml": "m", "metro": "m", "metros": "m", "metro linear": "m", "m linear": "m",
    "un": "un", "und": "un", "unid": "un", "unidade": "un", "unidades": "un", "pc": "un", "peca": "un", "pç": "un", "cj": "cj", "conj": "cj", "conjunto": "cj",
    "vb": "vb", "verba": "vb", "gl": "vb", "global": "vb", "vg": "vb", "verba global": "vb", "sv": "vb", "serv": "vb",
    "kg": "kg", "quilograma": "kg", "t": "t", "ton": "t", "tonelada": "t",
    "h": "h", "hr": "h", "hora": "h", "horas": "h", "mes": "mes", "meses": "mes", "dia": "dia", "dias": "dia",
    "l": "l", "litro": "l", "litros": "l", "pt": "pt", "ponto": "pt", "pontos": "pt",
}


def normalize_unit(u: str | None) -> str | None:
    if not u:
        return None
    s = unicodedata.normalize("NFKD", u.strip().lower()).encode("ascii", "ignore").decode()  # m² → m2, pç → pc
    s = re.sub(r"\s+", " ", s.replace(".", "")).strip()
    return _UNITS.get(s, s)


def _fmt(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _spread(vals: list[float]) -> float | None:
    vals = [v for v in vals if v is not None]
    if len(vals) < 2 or min(vals) <= 0:
        return None
    return (max(vals) - min(vals)) / min(vals)


def _coverage(present: int, total: int, undetermined: bool) -> str:
    if present >= total:
        return "PRESENTE_NOS_TRES"
    if undetermined:
        return "COBERTURA_INDETERMINADA"
    return "EXCLUSIVO_DE_UM" if present == 1 else "PRESENTE_EM_DOIS"


class Consolidator:
    def __init__(self, records: list[Record], suppliers: list[str], phases: list[str], min_score: int):
        self.regs = {r.id: r for r in records}
        self.all_records = records
        self.suppliers = suppliers
        self.phases = phases
        self.min_score = min_score
        self.groups: list[ComparisonGroup] = []
        self.traceability: list[TraceRecord] = []
        self.totals: list[SupplierPhaseTotals] = []
        self.alerts: list[ReconciliationAlert] = []
        self.model_divergences: dict[str, list[str]] = {}

    # ------------------------------------------------------------------ por fase
    def phase(self, phase: str, res: PhaseResultLLM) -> None:
        n_phase = self.phases.index(phase) + 1
        in_block = [r for r in self.all_records if r.phase == phase]
        phase_suppliers = [f for f in self.suppliers if any(r.supplier == f for r in in_block)]
        candidates = {r.id for r in in_block if not r.aggregator}
        aggregators = {r.id for r in in_block if r.aggregator}
        allocated: dict[str, str] = {}  # id registro → group_id do modelo
        valid_groups: list[tuple[GroupLLM, list[str], list[str]]] = []  # (grupo, ids, motivos extras)

        for g in res.groups:
            ids, reasons = [], []
            for rid in dict.fromkeys(i.strip() for i in g.record_ids):
                if rid not in self.regs or self.regs[rid].phase != phase:
                    self._alert(phase, "ID_INEXISTENTE_NA_FASE", f"O modelo citou o id '{rid}' no grupo {g.group_id}, que não existe nesta fase; ignorado.", [rid])
                elif rid in aggregators:
                    self._alert(phase, "AGREGADOR_EM_GRUPO", f"Registro agregador '{rid}' citado no grupo {g.group_id}; ignorado (seus filhos é que são comparados).", [rid])
                elif rid in allocated:
                    self._alert(phase, "DUPLA_CONTAGEM_EVITADA",
                                 f"Registro '{rid}' citado nos grupos {allocated[rid]} e {g.group_id}; mantido só no primeiro.", [rid], self.regs[rid].supplier)
                    reasons.append(f"Registro {rid} também se relaciona com este grupo, mas foi contabilizado no grupo {allocated[rid]} (analisar composição de custos).")
                else:
                    allocated[rid] = g.group_id
                    ids.append(rid)
            if ids:
                valid_groups.append((g, ids, reasons))
            else:
                self._alert(phase, "GRUPO_VAZIO", f"Grupo {g.group_id} ('{g.standard_description}') ficou sem registros válidos e foi descartado.")

        excluded: dict[str, tuple[str, str]] = {}
        for e in res.excluded_records:
            rid = e.record_id.strip()
            if rid not in candidates:
                if rid not in aggregators:
                    self._alert(phase, "ID_INEXISTENTE_NA_FASE", f"O modelo excluiu o id '{rid}', que não existe nesta fase.", [rid])
                continue
            if rid in allocated:
                self._alert(phase, "CLASSIFICACAO_CONTRADITORIA", f"Registro '{rid}' aparece em grupo e como excluído; mantido no grupo {allocated[rid]}.", [rid])
                continue
            excluded[rid] = (e.record_type, e.rationale)

        # registros que o modelo não classificou → grupos próprios, com validação humana
        for rid in sorted(candidates - set(allocated) - set(excluded), key=lambda i: self.regs[i].source_row):
            r = self.regs[rid]
            self._alert(phase, "REGISTRO_NAO_CLASSIFICADO", f"O modelo não classificou o registro '{rid}' ({r.item_id} {r.description[:80]}); incluído como item sem correspondência.", [rid], r.supplier)
            g = GroupLLM(
                group_id=f"NC-{rid}", discipline="Não classificado", category="Não classificado", subcategory="",
                nature="OUTRO", standard_description=r.description, record_ids=[rid], equivalence_class="NAO_EQUIVALENTE",
                relationship_type="1:0", financial_comparability="NAO_COMPARAVEL", confidence_score=0,
                technical_rationale="Registro não classificado pelo modelo; correspondência não avaliada.", divergences=[],
                coverage_undetermined=True, absence_hypothesis="INDETERMINADO", absence_rationale="Não avaliado pelo modelo.",
                needs_human_review=True, human_review_reason="Registro não classificado automaticamente.", supplier_notes=[],
            )
            valid_groups.append((g, [rid], []))
            allocated[rid] = g.group_id

        final_id: dict[str, str] = {}
        for seq, (g, ids, reasons) in enumerate(valid_groups, start=1):
            gc = self._group(phase, f"F{n_phase}-G{seq:03d}", g, ids, reasons, phase_suppliers)
            self.groups.append(gc)
            for rid in ids:
                final_id[rid] = gc.comparison_group_id

        self._trace(phase, in_block, final_id, excluded)
        self._reconcile(phase, in_block, phase_suppliers, final_id, excluded)
        self.model_divergences[phase] = list(res.main_scope_divergences)

    # ------------------------------------------------------------------ grupo
    def _group(self, phase: str, gid: str, g: GroupLLM, ids: list[str], reasons: list[str], phase_suppliers: list[str]) -> ComparisonGroup:
        per_supplier: dict[str, list[Record]] = {}
        for rid in ids:
            r = self.regs[rid]
            per_supplier.setdefault(r.supplier, []).append(r)
        obs = {o.supplier.strip().lower(): o.note for o in g.supplier_notes}
        suppliers = []
        for f in phase_suppliers:
            rs = sorted(per_supplier.get(f, []), key=lambda r: r.source_row)
            if not rs:
                suppliers.append(SupplierInGroup(supplier_name=f, coverage_status="NAO_LOCALIZADO"))
                continue
            totals = [r.total_price for r in rs]
            with_value = [v for v in totals if v is not None]
            suppliers.append(
                SupplierInGroup(
                    supplier_name=f, coverage_status="PRESENTE",
                    original_record_ids=[r.id for r in rs], original_item_ids=[r.item_id for r in rs],
                    original_descriptions=[r.description for r in rs], original_specifications=[r.specifications for r in rs],
                    units=[r.unit for r in rs], quantities=[r.qty for r in rs],
                    unit_prices=[r.unit_price for r in rs], total_prices=totals,
                    composition_total=round(sum(with_value), 2) if with_value else None,
                    composition_incomplete=bool(with_value) and len(with_value) < len(totals),
                    technical_notes=obs.get(f.strip().lower(), ""),
                )
            )
        present = [f for f in suppliers if f.coverage_status == "PRESENTE"]
        reasons = list(reasons)
        divs = [Divergence(kind=d.kind, description=d.description) for d in g.divergences]
        eq_class, rel, comp = g.equivalence_class, g.relationship_type, g.financial_comparability
        score = max(0, min(100, int(g.confidence_score)))

        if len(present) == 1:
            if eq_class != "NAO_EQUIVALENTE" or rel != "1:0":
                eq_class, rel = "NAO_EQUIVALENTE", "1:0"
            comp = "NAO_COMPARAVEL"
        else:
            if rel == "1:0":
                rel = "1:1" if all(len(f.original_record_ids) == 1 for f in present) else "N:N"
            if rel == "1:1" and any(len(f.original_record_ids) > 1 for f in present):
                rel = "1:N"
                reasons.append("Relacionamento informado como 1:1, mas há fornecedor com mais de um registro no grupo.")
            if eq_class == "NAO_EQUIVALENTE":
                reasons.append("Grupo com mais de um fornecedor classificado como não equivalente.")

        # ---- comparação financeira (só com dados originais)
        base, lowest, who, diff = "NAO_COMPARADO", None, None, None
        singles = all(len(f.original_record_ids) == 1 for f in present)
        units = {normalize_unit(f.units[0]) for f in present} if singles else set()
        if len(present) >= 2 and singles and len(units) > 1 and comp in ("COMPARAVEL_DIRETAMENTE", "COMPARAVEL_POR_COMPOSICAO"):
            divs.append(Divergence(kind="UNIDADE_MEDIDA", origin="computed",
                                    description="Unidades diferentes entre fornecedores: " + "; ".join(f"{f.supplier_name}: {f.units[0] or '—'}" for f in present)))
            reasons.append("Comparação direta informada, mas as unidades de medida diferem; preço não comparado automaticamente.")
            comp = "COMPARAVEL_COM_RESSALVAS"
        if comp == "COMPARAVEL_APOS_CONVERSAO":
            reasons.append("Comparação depende de conversão de unidade; o fator precisa ser validado antes de comparar preços.")
        complete_totals = all(f.composition_total is not None and not f.composition_incomplete for f in present)
        # base (ou fornecedores) sem preços: a análise é só técnica; ausência de preço não é motivo de revisão
        any_price = any(v is not None for f in present for v in (*f.unit_prices, *f.total_prices))
        if len(present) >= 2 and eq_class in CONFIRMED_CLASSES:
            direct_single = comp == "COMPARAVEL_DIRETAMENTE" and singles and len(units) == 1
            if direct_single and all(f.unit_prices[0] is not None for f in present):
                base = "PRECO_UNITARIO"
            elif direct_single:
                missing_unit_price = [f.supplier_name for f in present if f.unit_prices[0] is None]
                qtys = {f.quantities[0] for f in present}
                if complete_totals and len(qtys) == 1 and None not in qtys:
                    base = "VALOR_TOTAL"
                    divs.append(Divergence(kind="PRECO_UNITARIO", origin="computed",
                                            description=f"Preço unitário não informado por {', '.join(missing_unit_price)}; comparado pelo valor total (quantidades iguais)."))
                elif any_price:
                    reasons.append(f"Preço unitário não informado por {', '.join(missing_unit_price)} e quantidades diferentes; comparação financeira não realizada.")
            elif comp == "COMPARAVEL_DIRETAMENTE" and not singles and complete_totals:
                base, comp = "VALOR_TOTAL", "COMPARAVEL_POR_COMPOSICAO"
                reasons.append("Comparação direta informada, mas há fornecedor com mais de um registro; comparado pelo valor total da composição.")
            elif comp == "COMPARAVEL_POR_COMPOSICAO" and complete_totals:
                base = "VALOR_TOTAL"
            elif comp in ("COMPARAVEL_DIRETAMENTE", "COMPARAVEL_POR_COMPOSICAO") and any_price:
                reasons.append("Valores ausentes ou incompletos em algum fornecedor; comparação financeira não realizada.")
        if base != "NAO_COMPARADO":
            prices = {f.supplier_name: (f.unit_prices[0] if base == "PRECO_UNITARIO" else f.composition_total) for f in present}
            lowest = min(prices.values())
            who = next(n for n, v in prices.items() if v == lowest)
            diff = _spread(list(prices.values()))
        divs += self._computed_divergences(present, singles, units, base)

        if g.needs_human_review and g.human_review_reason:
            reasons.insert(0, g.human_review_reason)
        elif g.needs_human_review:
            reasons.insert(0, "Sinalizado pelo modelo.")
        if score < self.min_score:
            reasons.append(f"Score de confiança {score} abaixo do mínimo de {self.min_score}.")
        if eq_class in ("PARCIALMENTE_EQUIVALENTE", "POSSIVEL_EQUIVALENCIA"):
            reasons.append(f"Equivalência classificada como {eq_class}.")
        reasons = list(dict.fromkeys(m for m in reasons if m))

        return ComparisonGroup(
            comparison_group_id=gid, phase=phase, discipline=g.discipline, category=g.category, subcategory=g.subcategory,
            nature=g.nature, standard_description=g.standard_description, equivalence_class=eq_class,
            coverage_class=_coverage(len(present), len(phase_suppliers), g.coverage_undetermined),
            relationship_type=rel, financial_comparability=comp, confidence_score=score,
            technical_rationale=g.technical_rationale, divergences=divs,
            needs_human_review=bool(reasons), human_review_reasons=reasons,
            absence_hypothesis=g.absence_hypothesis if len(present) < len(phase_suppliers) else "",
            absence_rationale=g.absence_rationale if len(present) < len(phase_suppliers) else "",
            comparison_basis=base, lowest_comparable_price=lowest, lowest_price_supplier=who,
            max_min_diff_pct=round(diff, 6) if diff is not None else None, suppliers=suppliers,
        )

    @staticmethod
    def _computed_divergences(present: list[SupplierInGroup], singles: bool, units: set, base: str) -> list[Divergence]:
        """Diferenças de preço unitário, quantidade e valor total, calculadas separadamente a partir da base."""
        out: list[Divergence] = []
        if len(present) < 2:
            return out
        qty_diverges = False
        if singles and len(units) == 1:
            qtys = [f.quantities[0] for f in present]
            if all(q is not None for q in qtys) and (s := _spread(qtys)) is not None and s > TOL:
                qty_diverges = True
                out.append(Divergence(kind="QUANTITATIVO", origin="computed",
                                       description=f"Quantidades diferentes (variação de {s:.1%}): " + "; ".join(f"{f.supplier_name}: {_fmt(f.quantities[0])} {f.units[0] or ''}".strip() for f in present)))
            vus = [f.unit_prices[0] for f in present]
            if all(v is not None for v in vus) and (s := _spread(vus)) is not None and s > TOL:
                out.append(Divergence(kind="PRECO_UNITARIO", origin="computed",
                                       description=f"Preço unitário varia {s:.1%} entre o menor e o maior: " + "; ".join(f"{f.supplier_name}: R$ {_fmt(f.unit_prices[0])}" for f in present)))
        # valor total só é destacado à parte quando não é mera repetição do preço unitário (quantidades/unidades/composição diferem)
        tots = [f.composition_total for f in present]
        same_unit_basis = singles and len(units) == 1 and not qty_diverges and all(f.unit_prices[0] is not None for f in present)
        if all(t is not None for t in tots) and (s := _spread(tots)) is not None and s > TOL and not same_unit_basis:
            out.append(Divergence(kind="VALOR_TOTAL", origin="computed",
                                   description=f"Valor total varia {s:.1%} entre o menor e o maior: " + "; ".join(f"{f.supplier_name}: R$ {_fmt(f.composition_total)}" for f in present)))
        return out

    # ------------------------------------------------------------------ rastreabilidade e conciliação
    def _trace(self, phase: str, in_block: list[Record], final_id: dict[str, str], excluded: dict[str, tuple[str, str]]) -> None:
        for r in sorted(in_block, key=lambda r: r.source_row):
            base = dict(record_id=r.id, phase=phase, supplier=r.supplier, item_id=r.item_id, description=r.description,
                        unit=r.unit, qty=r.qty, unit_price=r.unit_price, total_price=r.total_price, source_file=r.file_name)
            if r.id in final_id:
                self.traceability.append(TraceRecord(**base, disposition="AGRUPADO", comparison_group_id=final_id[r.id],
                                                                    record_type="ITEM_ORCAMENTARIO", rationale="Incluído no grupo comparativo."))
            elif r.aggregator:
                self.traceability.append(TraceRecord(
                    **base, disposition="AGREGADOR_HIERARQUICO", record_type="CATEGORIA/SUBTOTAL HIERÁRQUICO",
                    rationale=f"Possui {len(r.children)} item(ns) subordinado(s) com valor; comparados individualmente para evitar dupla contagem."))
            else:
                kind, rationale = excluded[r.id]
                self.traceability.append(TraceRecord(**base, disposition="EXCLUIDO", record_type=kind, rationale=rationale))
                if r.total_price not in (None, 0) and kind not in ("SUBTOTAL", "TOTAL_GERAL"):
                    self._alert(phase, "EXCLUIDO_COM_VALOR",
                                 f"Registro '{r.id}' ({r.item_id} {r.description[:80]}) excluído como {kind}, mas tem valor total R$ {_fmt(r.total_price)}; confirmar que não é serviço contratado.",
                                 [r.id], r.supplier)

    def _reconcile(self, phase: str, in_block: list[Record], phase_suppliers: list[str], final_id: dict[str, str], excluded: dict[str, tuple[str, str]]) -> None:
        # agregadores: valor declarado × soma dos itens-folha subordinados
        for r in in_block:
            if not r.aggregator or r.total_price is None:
                continue
            leaves = [self.regs[f] for f in r.children if not self.regs[f].aggregator]
            total_sum = sum(f.total_price for f in leaves if f.total_price is not None)
            if abs(total_sum - r.total_price) > max(0.05, abs(r.total_price) * 0.0001):
                self._alert(phase, "DIVERGENCIA_HIERARQUIA",
                             f"'{r.item_id} {r.description[:60]}' declara R$ {_fmt(r.total_price)}, mas a soma dos itens subordinados é R$ {_fmt(total_sum)} (diferença R$ {_fmt(r.total_price - total_sum)}).",
                             [r.id], r.supplier)
        for f in phase_suppliers:
            regs = [r for r in in_block if r.supplier == f]
            grouped = [r for r in regs if r.id in final_id]
            excl = [r for r in regs if r.id in excluded]
            grouped_value = round(sum(r.total_price for r in grouped if r.total_price is not None), 2)
            grand_totals = [r for r in excl if excluded[r.id][0] == "TOTAL_GERAL" and r.total_price is not None]
            declared = None
            if grand_totals:
                declared = max(r.total_price for r in grand_totals)
                if len({r.total_price for r in grand_totals}) > 1:
                    self._alert(phase, "MULTIPLOS_TOTAIS", f"Mais de um total geral declarado; usado o maior (R$ {_fmt(declared)}).", [r.id for r in grand_totals], f)
            elif any(r.parent is None and r.aggregator and r.total_price is not None for r in regs):
                top_level = [r for r in regs if r.parent is None and (r.aggregator or r.id in final_id)]
                declared = round(sum(r.total_price for r in top_level if r.total_price is not None), 2)
            diff = round(grouped_value - declared, 2) if declared is not None else None
            if diff is not None and abs(diff) > max(0.05, declared * 0.0001):
                self._alert(phase, "DIVERGENCIA_TOTAL_DECLARADO",
                             f"Soma dos itens analisados (R$ {_fmt(grouped_value)}) difere do total declarado pela proposta (R$ {_fmt(declared)}) em R$ {_fmt(diff)}.",
                             supplier=f)
            self.totals.append(SupplierPhaseTotals(
                phase=phase, supplier=f, input_records=len(regs), grouped_records=len(grouped), excluded_record_count=len(excl),
                grouped_value=grouped_value,
                excluded_records_value=round(sum(r.total_price for r in excl if r.total_price is not None and excluded[r.id][0] not in ("SUBTOTAL", "TOTAL_GERAL")), 2),
                declared_total=declared, declared_total_diff=diff,
            ))

    def _alert(self, phase: str, kind: str, description: str, ids: list[str] | None = None, supplier: str | None = None) -> None:
        self.alerts.append(ReconciliationAlert(phase=phase, supplier=supplier, kind=kind, description=description, record_ids=ids or []))

    # ------------------------------------------------------------------ verificação final e saída
    def verify(self) -> None:
        """Checagens de integridade; falha alto se alguma garantia for violada (bug, não dado)."""
        counts: dict[str, int] = {}
        for g in self.groups:
            for f in g.suppliers:
                for rid in f.original_record_ids:
                    counts[rid] = counts.get(rid, 0) + 1
                    assert self.regs[rid].phase == g.phase, f"registro {rid} em grupo de outra fase"
                    assert self.regs[rid].supplier == f.supplier_name
        dupes = [k for k, v in counts.items() if v > 1]
        assert not dupes, f"registros contabilizados mais de uma vez: {dupes}"
        traced = [t.record_id for t in self.traceability]
        assert sorted(traced) == sorted(self.regs), "há registros da base fora da rastreabilidade"
        for t in self.totals:
            total_sum = sum(f.composition_total or 0 for g in self.groups if g.phase == t.phase for f in g.suppliers if f.supplier_name == t.supplier)
            assert abs(total_sum - t.grouped_value) < 0.05, f"conciliação {t.phase}/{t.supplier}: {total_sum} × {t.grouped_value}"

    def result(self, source_input: str, model: str, result_name: str = "", file_list: list[str] | None = None, case_name: str = "") -> ConsolidatedAnalysis:
        self.verify()
        has_prices = any(r.unit_price is not None or r.total_price is not None for r in self.all_records)
        no_price = [f for f in self.suppliers
                     if not any(r.unit_price is not None or r.total_price is not None for r in self.all_records if r.supplier == f)]
        limitations = list(LIMITATIONS)
        if not has_prices:
            limitations.insert(0, "A base não tem preços (colunas valor_unitario e valor_total ausentes ou vazias): a análise é só técnica "
                                 "(equivalência, cobertura e escopo). Menor preço, oportunidades e conciliação de valores não se aplicam.")
        elif no_price:
            limitations.insert(0, f"Fornecedor(es) sem preços na base: {', '.join(no_price)}. Eles entram na equivalência técnica, mas não na "
                                 "comparação de preços.")
        return ConsolidatedAnalysis(
            generated_at=datetime.now().isoformat(timespec="seconds"), source_input=source_input, model=model,
            suppliers=self.suppliers, phases=self.phases, groups=self.groups, traceability=self.traceability,
            totals=self.totals, alerts=self.alerts, model_scope_divergences=self.model_divergences,
            limitations=limitations, result_name=result_name, source_files=file_list or [], has_prices=has_prices,
            case_name=case_name,
        )


LIMITATIONS = [
    "A equivalência técnica foi proposta por modelo de linguagem a partir das descrições, especificações e hierarquia "
    "presentes na base; não houve acesso a projetos, memoriais ou composições de custos detalhadas.",
    "O score de confiança é uma avaliação heurística, não uma probabilidade estatisticamente calibrada.",
    "Preços, quantidades e descrições são copiados da base original pelo sistema; o modelo apenas agrupa ids.",
    "Menor preço só é apontado em grupos EQUIVALENTE/EQUIVALENCIA_COMPOSTA com comparabilidade direta (mesma unidade) "
    "ou por composição (valor total completo em todos os fornecedores presentes).",
    "Conversões de unidade não são aplicadas automaticamente: grupos COMPARAVEL_APOS_CONVERSAO vão para validação humana.",
    "Registros com itens subordinados com valor (categorias/subtotais hierárquicos) não são comparados; seus valores são "
    "conciliados com a soma dos itens subordinados.",
    "Valores não informados permanecem vazios e nunca são tratados como zero.",
]


def opportunities(groups: list[ComparisonGroup]) -> list[dict]:
    """Excedente de cada fornecedor sobre o menor preço comparável do grupo (preço × quantidade do próprio fornecedor)."""
    out = []
    for g in groups:
        if g.comparison_basis == "NAO_COMPARADO" or g.lowest_comparable_price is None:
            continue
        for f in g.suppliers:
            if f.coverage_status != "PRESENTE" or f.supplier_name == g.lowest_price_supplier:
                continue
            if g.comparison_basis == "PRECO_UNITARIO":
                price, qty = f.unit_prices[0], f.quantities[0]
                if price is None or qty is None or price <= g.lowest_comparable_price:
                    continue
                excess = (price - g.lowest_comparable_price) * qty
            else:
                price = f.composition_total
                if price is None or price <= g.lowest_comparable_price:
                    continue
                excess = price - g.lowest_comparable_price
            out.append({
                "phase": g.phase, "group_id": g.comparison_group_id, "description": g.standard_description, "supplier": f.supplier_name,
                "base": g.comparison_basis, "supplier_price": price, "lowest_price": g.lowest_comparable_price,
                "lowest_price_supplier": g.lowest_price_supplier, "excess": excess,
                "diff_pct": (price - g.lowest_comparable_price) / g.lowest_comparable_price if g.lowest_comparable_price else None,
            })
    return sorted(out, key=lambda o: -o["excess"])

