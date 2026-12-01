"""Geração do Excel do resultado (BASE_RESULTADO_MATCH_CONTEXTUAL_<base>.xlsx) a partir do JSON consolidado (ConsolidatedAnalysis).

Abas: Resumo Executivo, Comparativo Fase N (uma por fase), Itens Exclusivos, Divergências Técnicas, Validação Humana e
Rastreabilidade. Indicadores financeiros são fórmulas (com o valor já calculado gravado como resultado em cache, para o
arquivo abrir preenchido mesmo em visualizadores que não recalculam).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import xlsxwriter
from xlsxwriter.utility import xl_col_to_name, xl_rowcol_to_cell

from .consolidation import opportunities
from .schemas import ConsolidatedAnalysis, ComparisonGroup
from .naming import analysis_name

NOT_FOUND_LABEL = "NÃO LOCALIZADO"
BASIS_LABEL = {"PRECO_UNITARIO": "PREÇO UNITÁRIO", "VALOR_TOTAL": "VALOR TOTAL DA COMPOSIÇÃO", "NAO_COMPARADO": "NÃO COMPARADO"}
SUPPLIER_COLORS = [("#1F4E79", "#DDEBF7"), ("#833C0B", "#FBE5D6"), ("#3F3F76", "#E4DFEC"), ("#375623", "#E2EFDA"), ("#7F6000", "#FFF2CC"), ("#244062", "#DCE6F1")]
GREEN, GREEN_TXT = "#C6EFCE", "#006100"
YELLOW, YELLOW_TXT = "#FFEB9C", "#9C5700"
RED, RED_TXT = "#FFC7CE", "#9C0006"
GRAY, GRAY_TXT = "#E7E6E6", "#595959"
DARK_BLUE = "#203864"

N_ID = 4  # colunas de identificação
N_SUPPLIER_COLS = 6
ANALYSIS_COLS = [
    ("Classificação de equivalência técnica", 22), ("Cobertura entre fornecedores", 20), ("Comparabilidade financeira", 22),
    ("Menor preço comparável", 16), ("Fornecedor com menor preço comparável", 20), ("Diferença % maior × menor preço", 14),
    ("Score de confiança", 10), ("Justificativa técnica", 60), ("Necessidade de validação humana", 12),
]
EXTRA_COLS = [("Disciplina", 22), ("Tipo de relacionamento", 12), ("Base de comparação", 18), ("Divergências identificadas", 60), ("Motivos da validação humana", 50)]
FIRST_ROW = 5  # índice 0 da primeira linha de dados nas abas comparativas


def _num_br(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


@dataclass
class _PhaseSheet:
    name: str
    sheet: str
    groups: list[ComparisonGroup]
    rows: tuple[int, int] = (0, 0)  # (primeira, última) índice 0
    supplier_cols: dict[str, int] = field(default_factory=dict)  # fornecedor → primeira coluna do bloco
    col_analysis: int = 0

    def range_ref(self, col: int) -> str:
        a, b = self.rows
        return f"'{self.sheet}'!${xl_col_to_name(col)}${a + 1}:${xl_col_to_name(col)}${max(a, b) + 1}"


class ExcelBuilder:
    def __init__(self, analysis: ConsolidatedAnalysis, path: str | Path):
        self.a = analysis
        self.path = Path(path)
        self.wb = xlsxwriter.Workbook(str(self.path), {"strings_to_numbers": False, "nan_inf_to_errors": True})
        self.wb.set_properties({"title": "Comparador Inteligente de Orçamentos — comparativo de propostas", "subject": "Equalização de propostas", "comments": f"Base: {analysis.source_input}"})
        self.color = {f: SUPPLIER_COLORS[i % len(SUPPLIER_COLORS)] for i, f in enumerate(analysis.suppliers)}
        self.f = self._formats()
        self.phases = [_PhaseSheet(name=f, sheet=f"Comparativo {f}"[:31], groups=[g for g in analysis.groups if g.phase == f]) for f in analysis.phases]

    # ------------------------------------------------------------------ formatos
    def _formats(self) -> dict:
        w = self.wb
        base = {"font_name": "Calibri", "font_size": 10, "valign": "top", "border": 1, "border_color": "#BFBFBF"}

        def fmt(**kw):
            return w.add_format({**base, **kw})

        f = {
            "title": w.add_format({"font_name": "Calibri", "bold": True, "font_size": 16, "font_color": DARK_BLUE}),
            "sub": w.add_format({"font_name": "Calibri", "italic": True, "font_size": 9, "font_color": "#595959"}),
            "section": w.add_format({"font_name": "Calibri", "bold": True, "font_size": 12, "font_color": "#FFFFFF", "bg_color": DARK_BLUE}),
            "subsection": w.add_format({"font_name": "Calibri", "bold": True, "font_size": 11, "font_color": DARK_BLUE, "bottom": 2, "bottom_color": DARK_BLUE}),
            "header": fmt(bold=True, bg_color=DARK_BLUE, font_color="#FFFFFF", text_wrap=True, align="center", valign="vcenter"),
            "header_group": fmt(bold=True, bg_color="#404040", font_color="#FFFFFF", align="center", valign="vcenter"),
            "txt": fmt(), "wrap": fmt(text_wrap=True), "center": fmt(align="center"),
            "currency": fmt(num_format='"R$" #,##0.00;[Red]-"R$" #,##0.00'),
            "num": fmt(num_format="#,##0.00"), "int": fmt(num_format="#,##0"), "pct": fmt(num_format="0.0%"),
            "currency_b": fmt(bold=True, num_format='"R$" #,##0.00;[Red]-"R$" #,##0.00', bg_color="#F2F2F2"),
            "txt_b": fmt(bold=True, bg_color="#F2F2F2"), "pct_b": fmt(bold=True, num_format="0.0%", bg_color="#F2F2F2"),
            "label": fmt(bold=True, bg_color="#F2F2F2", text_wrap=True),
            "not_found": fmt(italic=True, font_color=RED_TXT, bg_color=RED),
            "green": w.add_format({"bg_color": GREEN, "font_color": GREEN_TXT}),
            "green_b": w.add_format({"bg_color": GREEN, "font_color": GREEN_TXT, "bold": True}),
            "yellow": w.add_format({"bg_color": YELLOW, "font_color": YELLOW_TXT}),
            "red": w.add_format({"bg_color": RED, "font_color": RED_TXT}),
            "gray": w.add_format({"bg_color": GRAY, "font_color": GRAY_TXT}),
            "legend": w.add_format({"font_name": "Calibri", "font_size": 9, "border": 1, "border_color": "#BFBFBF"}),
            "bullet": w.add_format({"font_name": "Calibri", "font_size": 10, "text_wrap": True, "valign": "top"}),
        }
        for supplier, (dark, light) in self.color.items():
            f[("supplier_header", supplier)] = fmt(bold=True, bg_color=dark, font_color="#FFFFFF", align="center", valign="vcenter", text_wrap=True)
            f[("supplier_sub", supplier)] = fmt(bold=True, bg_color=light, font_color=dark, align="center", valign="vcenter", text_wrap=True)
        return f

    # ------------------------------------------------------------------ geração
    def build(self) -> Path:
        summary = self.wb.add_worksheet("Resumo Executivo")
        for phase in self.phases:
            self._phase_sheet(phase)
        self._exclusives_sheet()
        self._divergences_sheet()
        self._review_sheet()
        self._trace_sheet()
        self._summary_sheet(summary)  # por último: depende das faixas das outras abas
        summary.activate()
        self.wb.close()
        return self.path

    # ------------------------------------------------------------------ comparativo por fase
    def _phase_sheet(self, phase: _PhaseSheet) -> None:
        ws = self.wb.add_worksheet(phase.sheet)
        f = self.f
        sups = [fn.supplier_name for fn in (phase.groups[0].suppliers if phase.groups else [])] or self.a.suppliers
        ws.write(0, 0, f"Comparativo técnico-comercial — {phase.name}", f["title"])
        ws.write(1, 0, f"Base: {self.a.source_input} · Modelo: {self.a.model} · Gerado em {self.a.generated_at} · "
                       "Verde = equivalência confirmada / menor preço válido · Amarelo = parcial ou incerta · Vermelho claro = não localizado · Cinza = não comparável", f["sub"])
        lin_g, lin_c = 3, 4
        ws.merge_range(lin_g, 0, lin_g, N_ID - 1, "Identificação padronizada", f["header_group"])
        cols = [("ID do grupo comparativo", 11), ("Categoria", 18), ("Subcategoria", 18), ("Descrição padronizada do serviço", 45)]
        for i, (n, w) in enumerate(cols):
            ws.write(lin_c, i, n, f["header"])
            ws.set_column(i, i, w)
        c = N_ID
        for supplier in sups:
            phase.supplier_cols[supplier] = c
            ws.merge_range(lin_g, c, lin_g, c + N_SUPPLIER_COLS - 1, supplier, f[("supplier_header", supplier)])
            for j, (n, w) in enumerate([("IDs dos itens originais", 14), ("Descrições originais", 42), ("Unidade de medida", 9),
                                        ("Quantidade", 11), ("Preço unitário", 14), ("Preço total", 16)]):
                ws.write(lin_c, c + j, n, f[("supplier_sub", supplier)])
                ws.set_column(c + j, c + j, w)
            c += N_SUPPLIER_COLS
        phase.col_analysis = c
        ws.merge_range(lin_g, c, lin_g, c + len(ANALYSIS_COLS) - 1, "Análise comparativa", f["header_group"])
        ws.merge_range(lin_g, c + len(ANALYSIS_COLS), lin_g, c + len(ANALYSIS_COLS) + len(EXTRA_COLS) - 1, "Complementos da análise", f["header_group"])
        for j, (n, w) in enumerate(ANALYSIS_COLS + EXTRA_COLS):
            ws.write(lin_c, c + j, n, f["header"])
            ws.set_column(c + j, c + j, w)
        ws.set_row(lin_c, 42)

        A = phase.col_analysis
        c_class, c_cov, c_comp, c_min, c_who, c_diff, c_score, c_rationale, c_val = range(A, A + 9)
        c_disc, c_rel, c_base, c_divs, c_reason = range(A + 9, A + 14)
        r = FIRST_ROW
        for g in phase.groups:
            ws.write(r, 0, g.comparison_group_id, f["txt"])
            ws.write(r, 1, g.category, f["wrap"])
            ws.write(r, 2, g.subcategory, f["wrap"])
            ws.write(r, 3, g.standard_description, f["wrap"])
            price_cells: dict[str, str] = {}
            for fn in g.suppliers:
                c0 = phase.supplier_cols[fn.supplier_name]
                if fn.coverage_status == "NAO_LOCALIZADO":
                    ws.write(r, c0, NOT_FOUND_LABEL, f["not_found"])
                    for j in range(1, N_SUPPLIER_COLS):
                        ws.write_blank(r, c0 + j, None, f["not_found"])
                    continue
                single_record = len(fn.original_record_ids) == 1
                ids = [f"{it or '—'} [{rid}]" for it, rid in zip(fn.original_item_ids, fn.original_record_ids, strict=True)]
                ws.write(r, c0, "\n".join(ids), f["wrap"])
                ws.write(r, c0 + 1, "\n".join(("• " if not single_record else "") + d for d in fn.original_descriptions), f["wrap"])
                if single_record:
                    ws.write(r, c0 + 2, fn.units[0] or "", f["center"])
                    self._num(ws, r, c0 + 3, fn.quantities[0], f["num"])
                    self._num(ws, r, c0 + 4, fn.unit_prices[0], f["currency"])
                else:
                    ws.write(r, c0 + 2, "\n".join(u or "—" for u in fn.units), f["wrap"])
                    ws.write(r, c0 + 3, "\n".join(_num_br(q) for q in fn.quantities), f["wrap"])
                    ws.write(r, c0 + 4, "\n".join("R$ " + _num_br(v) if v is not None else "—" for v in fn.unit_prices), f["wrap"])
                self._num(ws, r, c0 + 5, fn.composition_total, f["currency"])
                if fn.composition_incomplete:
                    ws.write_comment(r, c0 + 5, "Composição com registro(s) sem valor total na base: soma parcial.")
                col_cmp = c0 + 4 if g.comparison_basis == "PRECO_UNITARIO" else c0 + 5
                price_cells[fn.supplier_name] = xl_rowcol_to_cell(r, col_cmp)
            ws.write(r, c_class, g.equivalence_class, f["txt"])
            ws.write(r, c_cov, g.coverage_class, f["txt"])
            ws.write(r, c_comp, g.financial_comparability, f["txt"])
            if g.comparison_basis != "NAO_COMPARADO" and len(price_cells) >= 2:
                path_list = ",".join(price_cells.values())
                cmin = xl_rowcol_to_cell(r, c_min)
                ws.write_formula(r, c_min, f"=MIN({path_list})", f["currency"], g.lowest_comparable_price)
                who = '""'
                for name, cell_ref in reversed(list(price_cells.items())):
                    who = f'IF({cell_ref}={cmin},"{name}",{who})'
                ws.write_formula(r, c_who, "=" + who, f["txt"], g.lowest_price_supplier)
                ws.write_formula(r, c_diff, f"=IF({cmin}>0,(MAX({path_list})-{cmin})/{cmin},\"\")", f["pct"],
                                 g.max_min_diff_pct if g.max_min_diff_pct is not None else "")
            else:
                for cc in (c_min, c_who, c_diff):
                    ws.write_blank(r, cc, None, f["txt"])
            ws.write_number(r, c_score, g.confidence_score, f["int"])
            ws.write(r, c_rationale, g.technical_rationale, f["wrap"])
            ws.write(r, c_val, "SIM" if g.needs_human_review else "NÃO", f["center"])
            ws.write(r, c_disc, g.discipline, f["wrap"])
            ws.write(r, c_rel, g.relationship_type, f["center"])
            ws.write(r, c_base, BASIS_LABEL[g.comparison_basis], f["txt"])
            ws.write(r, c_divs, "\n".join(f"[{d.kind}] {d.description}" for d in g.divergences), f["wrap"])
            ws.write(r, c_reason, "\n".join(g.human_review_reasons), f["wrap"])
            r += 1
        phase.rows = (FIRST_ROW, r - 1)
        last_row = max(r - 1, FIRST_ROW)

        # linha de totais (SUBTOTAL respeita filtros)
        r_tot = last_row + 2
        ws.write(r_tot, 3, "TOTAL DOS GRUPOS VISÍVEIS (respeita filtros)", f["txt_b"])
        for supplier, c0 in phase.supplier_cols.items():
            col = xl_col_to_name(c0 + 5)
            total_sum = round(sum(fn.composition_total or 0 for g in phase.groups for fn in g.suppliers if fn.supplier_name == supplier), 2)
            ws.write_formula(r_tot, c0 + 5, f"=SUBTOTAL(109,{col}{FIRST_ROW + 1}:{col}{last_row + 1})", f["currency_b"], total_sum)

        ws.autofilter(lin_c, 0, last_row, c_reason)
        ws.freeze_panes(FIRST_ROW, N_ID)
        ws.set_zoom(85)
        ws.set_landscape()
        ws.repeat_rows(lin_g, lin_c)
        if not phase.groups:
            ws.write(FIRST_ROW, 3, "Nenhum item nesta fase.", f["sub"])
            return

        # formatação condicional
        a, b = FIRST_ROW, last_row
        cl = xl_col_to_name(c_class)
        self._text_condition(ws, a, c_class, b, c_class)
        for col in (3,):
            ws.conditional_format(a, col, b, col, {"type": "formula", "criteria": f'=OR(${cl}{a + 1}="EQUIVALENTE",${cl}{a + 1}="EQUIVALENCIA_COMPOSTA")', "format": f["green"]})
            ws.conditional_format(a, col, b, col, {"type": "formula", "criteria": f'=OR(${cl}{a + 1}="PARCIALMENTE_EQUIVALENTE",${cl}{a + 1}="POSSIVEL_EQUIVALENCIA")', "format": f["yellow"]})
            ws.conditional_format(a, col, b, col, {"type": "formula", "criteria": f'=${cl}{a + 1}="NAO_EQUIVALENTE"', "format": f["gray"]})
        for crit, fm in (("PRESENTE_NOS_TRES", "green"), ("PRESENTE_EM_DOIS", "yellow"), ("COBERTURA_INDETERMINADA", "yellow"), ("EXCLUSIVO_DE_UM", "red")):
            ws.conditional_format(a, c_cov, b, c_cov, {"type": "cell", "criteria": "==", "value": f'"{crit}"', "format": f[fm]})
        for crit, fm in (("COMPARAVEL_DIRETAMENTE", "green"), ("COMPARAVEL_POR_COMPOSICAO", "green"), ("COMPARAVEL_APOS_CONVERSAO", "yellow"),
                         ("COMPARAVEL_COM_RESSALVAS", "yellow"), ("NAO_COMPARAVEL", "gray")):
            ws.conditional_format(a, c_comp, b, c_comp, {"type": "cell", "criteria": "==", "value": f'"{crit}"', "format": f[fm]})
        ws.conditional_format(a, c_base, b, c_base, {"type": "cell", "criteria": "==", "value": '"NÃO COMPARADO"', "format": f["gray"]})
        ws.conditional_format(a, c_score, b, c_score, {"type": "cell", "criteria": ">=", "value": 80, "format": f["green"]})
        ws.conditional_format(a, c_score, b, c_score, {"type": "cell", "criteria": "between", "minimum": 60, "maximum": 79, "format": f["yellow"]})
        ws.conditional_format(a, c_score, b, c_score, {"type": "cell", "criteria": "<", "value": 60, "format": f["red"]})
        ws.conditional_format(a, c_val, b, c_val, {"type": "cell", "criteria": "==", "value": '"SIM"', "format": f["yellow"]})
        ws.conditional_format(a, c_min, b, c_min, {"type": "no_blanks", "format": f["green_b"]})
        bc, mc = xl_col_to_name(c_base), xl_col_to_name(c_min)
        for c0 in phase.supplier_cols.values():
            for col, lbl in ((c0 + 4, "PREÇO UNITÁRIO"), (c0 + 5, "VALOR TOTAL DA COMPOSIÇÃO")):
                cell_ref = f"{xl_col_to_name(col)}{a + 1}"
                ws.conditional_format(a, col, b, col, {"type": "formula", "format": f["green_b"],
                                                        "criteria": f'=AND(${bc}{a + 1}="{lbl}",ISNUMBER(${mc}{a + 1}),ISNUMBER({cell_ref}),{cell_ref}=${mc}{a + 1})'})

    def _text_condition(self, ws, a: int, c0: int, b: int, c1: int) -> None:
        f = self.f
        for crit, fm in (("EQUIVALENTE", "green"), ("EQUIVALENCIA_COMPOSTA", "green"), ("PARCIALMENTE_EQUIVALENTE", "yellow"),
                         ("POSSIVEL_EQUIVALENCIA", "yellow"), ("NAO_EQUIVALENTE", "gray")):
            ws.conditional_format(a, c0, b, c1, {"type": "cell", "criteria": "==", "value": f'"{crit}"', "format": f[fm]})

    @staticmethod
    def _num(ws, r: int, c: int, v: float | None, fmt) -> None:
        if v is None:
            ws.write_blank(r, c, None, fmt)
        else:
            ws.write_number(r, c, v, fmt)

    def _table(self, ws, lin: int, columns: list[tuple[str, int]], rows: list[list], fmts: list[str]) -> tuple[int, int]:
        """Escreve cabeçalho + linhas; devolve (primeira, última) linha de dados."""
        f = self.f
        for j, (n, w) in enumerate(columns):
            ws.write(lin, j, n, f["header"])
            ws.set_column(j, j, w)
        ws.set_row(lin, 32)
        for i, row in enumerate(rows, start=lin + 1):
            for j, v in enumerate(row):
                fm = f[fmts[j]]
                if v is None or v == "":
                    ws.write_blank(i, j, None, fm)
                elif isinstance(v, int | float) and not isinstance(v, bool):
                    ws.write_number(i, j, v, fm)
                else:
                    ws.write_string(i, j, str(v), fm)
        last_row = lin + max(len(rows), 1)
        ws.autofilter(lin, 0, last_row, len(columns) - 1)
        ws.freeze_panes(lin + 1, 0)
        return lin + 1, last_row

    # ------------------------------------------------------------------ itens exclusivos
    def _exclusives(self) -> list[list]:
        out = []
        for g in self.a.groups:
            present = [fn for fn in g.suppliers if fn.coverage_status == "PRESENTE"]
            if len(present) != 1:
                continue
            fn = present[0]
            rationale = " — ".join(x for x in (g.absence_hypothesis, g.absence_rationale) if x)
            for i, rid in enumerate(fn.original_record_ids):
                out.append([g.phase, fn.supplier_name, rid, fn.original_item_ids[i], fn.original_descriptions[i],
                            " / ".join(x for x in (g.category, g.subcategory) if x), fn.quantities[i], fn.units[i] or "",
                            fn.total_prices[i], g.comparison_group_id, g.coverage_class, rationale or "—", g.confidence_score])
        return out

    def _exclusives_sheet(self) -> None:
        ws = self.wb.add_worksheet("Itens Exclusivos")
        ws.write(0, 0, "Itens localizados em apenas um fornecedor", self.f["title"])
        ws.write(1, 0, "Item sem correspondência não é automaticamente omissão: veja a hipótese (incorporado, agrupado, outra nomenclatura, fora do escopo ou ausente).", self.f["sub"])
        cols = [("Fase", 9), ("Fornecedor", 18), ("ID registro", 11), ("ID item original", 11), ("Descrição original", 55), ("Categoria", 26),
                ("Quantidade", 11), ("Unidade de medida", 9), ("Valor total", 16), ("Grupo", 11), ("Cobertura", 22),
                ("Possível justificativa para a ausência de correspondência", 60), ("Score", 8)]
        rows = self._exclusives()
        self.rng_excl = self._table(ws, 3, cols, rows, ["txt", "txt", "txt", "txt", "wrap", "wrap", "num", "center", "currency", "txt", "txt", "wrap", "int"])
        a, b = self.rng_excl
        ws.conditional_format(a, 10, b, 10, {"type": "cell", "criteria": "==", "value": '"COBERTURA_INDETERMINADA"', "format": self.f["yellow"]})
        ws.conditional_format(a, 10, b, 10, {"type": "cell", "criteria": "==", "value": '"EXCLUSIVO_DE_UM"', "format": self.f["red"]})

    # ------------------------------------------------------------------ divergências
    def _divergences_sheet(self) -> None:
        ws = self.wb.add_worksheet("Divergências Técnicas")
        ws.write(0, 0, "Divergências técnicas e comerciais por grupo", self.f["title"])
        ws.write(1, 0, "Origem 'modelo' = análise técnica do modelo; 'cálculo' = diferença calculada a partir dos valores originais.", self.f["sub"])
        rows = []
        for g in self.a.groups:
            present = ", ".join(fn.supplier_name for fn in g.suppliers if fn.coverage_status == "PRESENTE")
            for d in g.divergences:
                rows.append([g.phase, g.comparison_group_id, g.standard_description, g.equivalence_class, g.financial_comparability,
                               d.kind, "cálculo" if d.origin == "computed" else "model", d.description, present])
        cols = [("Fase", 9), ("Grupo", 11), ("Descrição padronizada", 45), ("Classificação", 22), ("Comparability", 22), ("Tipo de divergência", 18),
                ("Origem", 9), ("Descrição da divergência", 80), ("Fornecedores presentes", 30)]
        a, b = self._table(ws, 3, cols, rows, ["txt", "txt", "wrap", "txt", "txt", "txt", "center", "wrap", "wrap"])
        self._text_condition(ws, a, 3, b, 3)

    # ------------------------------------------------------------------ validação humana
    def _review_sheet(self) -> None:
        ws = self.wb.add_worksheet("Validação Humana")
        ws.write(0, 0, "Relacionamentos que exigem validação humana", self.f["title"])
        ws.write(1, 0, "Grupos com equivalência incerta, score abaixo do mínimo, comparação dependente de conversão/composição e alertas de processamento.", self.f["sub"])
        rows = []
        for g in self.a.groups:
            if not g.needs_human_review:
                continue
            ids = "\n".join(f"{fn.supplier_name}: " + (", ".join(f"{i} [{r}]" for i, r in zip(fn.original_item_ids, fn.original_record_ids, strict=True))
                                                       if fn.coverage_status == "PRESENTE" else NOT_FOUND_LABEL) for fn in g.suppliers)
            evidence = g.technical_rationale + ("\n" + "\n".join(f"[{d.kind}] {d.description}" for d in g.divergences) if g.divergences else "")
            rows.append([g.phase, "Grupo comparativo", g.comparison_group_id, g.standard_description, g.equivalence_class,
                           g.financial_comparability, g.confidence_score, ids, evidence, "\n".join(g.human_review_reasons)])
        for al in self.a.alerts:
            rows.append([al.phase, f"Alerta: {al.kind}", "—", al.description, "", "", None,
                           (al.supplier + ": " if al.supplier else "") + ", ".join(al.record_ids), "Verificação automática do processamento.",
                           "Confirmar o tratamento dado ao(s) registro(s)."])
        cols = [("Fase", 9), ("Origem", 18), ("Grupo", 11), ("Descrição padronizada / alerta", 45), ("Classificação", 22), ("Comparability", 22),
                ("Score", 8), ("Itens por fornecedor", 40), ("Evidências encontradas", 70), ("Motivo da revisão humana", 55)]
        a, b = self._table(ws, 3, cols, rows, ["txt", "txt", "txt", "wrap", "txt", "txt", "int", "wrap", "wrap", "wrap"])
        self._text_condition(ws, a, 4, b, 4)
        ws.conditional_format(a, 6, b, 6, {"type": "cell", "criteria": "<", "value": 60, "format": self.f["red"]})

    # ------------------------------------------------------------------ rastreabilidade
    def _trace_sheet(self) -> None:
        ws = self.wb.add_worksheet("Rastreabilidade")
        ws.write(0, 0, "Rastreabilidade: cada registro da base original e seu destino na análise", self.f["title"])
        ws.write(1, 0, "AGRUPADO = está em um grupo comparativo · EXCLUIDO = categoria/subtotal/instrução/administrativo · AGREGADOR_HIERARQUICO = tem itens subordinados com valor.", self.f["sub"])
        rows = [[t.record_id, t.phase, t.supplier, t.item_id, t.description, t.unit or "", t.qty, t.unit_price, t.total_price,
                   t.disposition, t.comparison_group_id or "—", t.record_type, t.rationale, t.source_file] for t in self.a.traceability]
        cols = [("ID registro", 11), ("Fase", 9), ("Fornecedor", 18), ("ID item original", 11), ("Descrição original", 55), ("Unidade", 9), ("Quantidade", 11),
                ("Valor unitário", 14), ("Valor total", 16), ("Situação", 22), ("Grupo comparativo", 12), ("Tipo de registro", 22), ("Justificativa", 55),
                ("Arquivo de origem", 24)]
        self.rng_trace = self._table(ws, 3, cols, rows, ["txt", "txt", "txt", "txt", "wrap", "center", "num", "currency", "currency", "txt", "txt", "txt", "wrap", "txt"])
        a, b = self.rng_trace
        ws.conditional_format(a, 9, b, 9, {"type": "cell", "criteria": "==", "value": '"AGRUPADO"', "format": self.f["green"]})
        ws.conditional_format(a, 9, b, 9, {"type": "cell", "criteria": "!=", "value": '"AGRUPADO"', "format": self.f["gray"]})

    # ------------------------------------------------------------------ resumo executivo
    def _summary_sheet(self, ws) -> None:
        f, a = self.f, self.a
        ws.set_column(0, 0, 46)
        ws.set_column(1, 12, 20)
        ws.write(0, 0, "Comparador Inteligente de Orçamentos — Resumo Executivo", f["title"])
        ws.write(1, 0, f"{analysis_name(a)} · Base: {a.source_input} · Fornecedores: {', '.join(a.suppliers)} · Modelo: {a.model} · "
                       f"Gerado em {a.generated_at}", f["sub"])
        r = 3
        if not a.has_prices or a.limitations and a.limitations[0].startswith("Fornecedor(es) sem preços"):
            ws.write(2, 0, ("ATENÇÃO: " + a.limitations[0]) if a.limitations else "ATENÇÃO: base sem preços.", f["txt_b"])
            r = 4
        totals = {(t.phase, t.supplier): t for t in a.totals}
        excl = self._exclusives()
        e1, e2 = self.rng_excl
        excl_range = lambda col: f"'Itens Exclusivos'!${xl_col_to_name(col)}${e1 + 1}:${xl_col_to_name(col)}${max(e1, e2) + 1}"  # noqa: E731
        for phase in self.phases:
            sups = list(phase.supplier_cols)
            ws.merge_range(r, 0, r, len(sups), f"{phase.name.upper()}", f["section"])
            r += 2
            ws.write(r, 0, "Indicadores por fornecedor", f["subsection"])
            r += 1
            ws.write(r, 0, "Indicador", f["header"])
            for j, supplier in enumerate(sups, start=1):
                ws.write(r, j, supplier, f[("supplier_header", supplier)])
            r += 1
            A = phase.col_analysis
            first_row = r
            ind = [
                ("Valor total da proposta — itens analisados (R$)", "currency"),
                ("Total declarado pela proposta (linha de total ou soma das categorias) (R$)", "currency"),
                ("Diferença: analisado − declarado (R$)", "currency"),
                ("Registros na base (fase)", "int"),
                ("Itens analisados (registros em grupos comparativos)", "int"),
                ("Registros excluídos (categorias, subtotais, instruções)", "int"),
                ("Valor de registros excluídos que possuem valor (R$)", "currency"),
                ("Grupos comparativos em que o fornecedor está presente", "int"),
                ("Itens exclusivos do fornecedor (sem correspondência)", "int"),
                ("Valor financeiramente comparável (R$)", "currency"),
                ("Percentual financeiro efetivamente comparável", "pct"),
                ("Grupos em que o fornecedor tem o menor preço comparável", "int"),
            ]
            for i, (lbl, _) in enumerate(ind):
                ws.write(r + i, 0, lbl, f["label"])
            for j, supplier in enumerate(sups, start=1):
                c0 = phase.supplier_cols[supplier]
                t = totals.get((phase.name, supplier))
                col = xl_col_to_name(j)
                cell_ref = lambda i: f"{col}{first_row + i + 1}"  # noqa: B023,E731
                groups_present = sum(1 for g in phase.groups for fn in g.suppliers if fn.supplier_name == supplier and fn.coverage_status == "PRESENTE")
                comparable = round(sum(fn.composition_total or 0 for g in phase.groups if g.comparison_basis != "NAO_COMPARADO"
                                       for fn in g.suppliers if fn.supplier_name == supplier), 2)
                analyzed = t.grouped_value if t else 0.0
                ws.write_formula(r + 0, j, f"=SUM({phase.range_ref(c0 + 5)})", f["currency"], analyzed)
                if t and t.declared_total is not None:
                    ws.write_number(r + 1, j, t.declared_total, f["currency"])
                    ws.write_formula(r + 2, j, f"={cell_ref(0)}-{cell_ref(1)}", f["currency"], round(analyzed - t.declared_total, 2))
                else:
                    ws.write(r + 1, j, "não declarado", f["center"])
                    ws.write_blank(r + 2, j, None, f["currency"])
                ws.write_number(r + 3, j, t.input_records if t else 0, f["int"])
                ws.write_number(r + 4, j, t.grouped_records if t else 0, f["int"])
                ws.write_number(r + 5, j, (t.input_records - t.grouped_records) if t else 0, f["int"])
                ws.write_number(r + 6, j, t.excluded_records_value if t else 0, f["currency"])
                ws.write_formula(r + 7, j, f'=COUNTIF({phase.range_ref(c0)},"<>{NOT_FOUND_LABEL}")-COUNTBLANK({phase.range_ref(c0)})', f["int"], groups_present)
                ws.write_formula(r + 8, j, f'=COUNTIFS({excl_range(0)},"{phase.name}",{excl_range(1)},"{supplier}")', f["int"],
                                 sum(1 for x in excl if x[0] == phase.name and x[1] == supplier))
                ws.write_formula(r + 9, j, f'=SUMIFS({phase.range_ref(c0 + 5)},{phase.range_ref(A + 11)},"<>NÃO COMPARADO")', f["currency"], comparable)
                ws.write_formula(r + 10, j, f'=IF({cell_ref(0)}>0,{cell_ref(9)}/{cell_ref(0)},"")', f["pct"], comparable / analyzed if analyzed else "")
                ws.write_formula(r + 11, j, f'=COUNTIF({phase.range_ref(A + 4)},"{supplier}")', f["int"],
                                 sum(1 for g in phase.groups if g.lowest_price_supplier == supplier))
            r += len(ind) + 1

            ws.write(r, 0, "Indicadores de equivalência (grupos comparativos)", f["subsection"])
            r += 1
            ws.write(r, 0, "Indicador", f["header"])
            ws.write(r, 1, "Grupos", f["header"])
            r += 1
            gs = phase.groups
            cnt = lambda field_name, v: sum(1 for g in gs if getattr(g, field_name) == v)  # noqa: E731
            cov, cls_range, val, basis_range = phase.range_ref(A + 1), phase.range_ref(A), phase.range_ref(A + 8), phase.range_ref(A + 11)
            entries = [
                ("Total de grupos comparativos", f"=COUNTA({phase.range_ref(0)})", len(gs)),
                ("Presentes em todos os fornecedores", f'=COUNTIF({cov},"PRESENTE_NOS_TRES")', cnt("coverage_class", "PRESENTE_NOS_TRES")),
                ("Presentes em apenas dois fornecedores", f'=COUNTIF({cov},"PRESENTE_EM_DOIS")', cnt("coverage_class", "PRESENTE_EM_DOIS")),
                ("Exclusivos de um fornecedor (sem indício de item correspondente nos demais)", f'=COUNTIF({cov},"EXCLUSIVO_DE_UM")',
                 cnt("coverage_class", "EXCLUSIVO_DE_UM")),
                ("Cobertura indeterminada (pode estar incorporado em outro item dos demais)", f'=COUNTIF({cov},"COBERTURA_INDETERMINADA")',
                 cnt("coverage_class", "COBERTURA_INDETERMINADA")),
                ("Equivalentes", f'=COUNTIF({cls_range},"EQUIVALENTE")', cnt("equivalence_class", "EQUIVALENTE")),
                ("Equivalências compostas", f'=COUNTIF({cls_range},"EQUIVALENCIA_COMPOSTA")', cnt("equivalence_class", "EQUIVALENCIA_COMPOSTA")),
                ("Equivalências parciais", f'=COUNTIF({cls_range},"PARCIALMENTE_EQUIVALENTE")', cnt("equivalence_class", "PARCIALMENTE_EQUIVALENTE")),
                ("Possíveis equivalências (incertas)", f'=COUNTIF({cls_range},"POSSIVEL_EQUIVALENCIA")', cnt("equivalence_class", "POSSIVEL_EQUIVALENCIA")),
                ("Grupos com comparação financeira válida", f'=COUNTIF({basis_range},"PREÇO UNITÁRIO")+COUNTIF({basis_range},"VALOR TOTAL DA COMPOSIÇÃO")',
                 sum(1 for g in gs if g.comparison_basis != "NAO_COMPARADO")),
                ("Grupos que requerem validação humana", f'=COUNTIF({val},"SIM")', sum(1 for g in gs if g.needs_human_review)),
            ]
            for lbl, form, v in entries:
                ws.write(r, 0, lbl, f["label"])
                ws.write_formula(r, 1, form, f["int"], v)
                r += 1
            r += 1

            # divergências de escopo
            ws.write(r, 0, "Principais divergências de escopo", f["subsection"])
            r += 1
            for txt in a.model_scope_divergences.get(phase.name, [])[:8]:
                ws.merge_range(r, 0, r, 6, f"• {txt}", f["bullet"])
                ws.set_row(r, 30)
                r += 1
            top_excl = sorted((x for x in excl if x[0] == phase.name and x[8] is not None), key=lambda x: -x[8])[:10]
            if top_excl:
                r += 1
                ws.write(r, 0, "Maiores itens sem correspondência (por valor)", f["header"])
                for j, n in enumerate(["Fornecedor", "ID item", "Valor total", "Hipótese / justificativa"], start=1):
                    ws.write(r, j, n, f["header"])
                r += 1
                for x in top_excl:
                    ws.write(r, 0, x[4], f["wrap"])
                    ws.write(r, 1, x[1], f["txt"])
                    ws.write(r, 2, x[3], f["txt"])
                    ws.write_number(r, 3, x[8], f["currency"])
                    ws.merge_range(r, 4, r, 6, x[11], f["wrap"])
                    r += 1
            partials = sorted((g for g in gs if g.equivalence_class in ("PARCIALMENTE_EQUIVALENTE", "POSSIVEL_EQUIVALENCIA")),
                              key=lambda g: -max((fn.composition_total or 0) for fn in g.suppliers))[:8]
            if partials:
                r += 1
                ws.write(r, 0, "Maiores equivalências parciais/incertas (por valor)", f["header"])
                for j, n in enumerate(["Grupo", "Classificação", "Maior valor no grupo", "Principal divergência"], start=1):
                    ws.write(r, j, n, f["header"])
                r += 1
                for g in partials:
                    ws.write(r, 0, g.standard_description, f["wrap"])
                    ws.write(r, 1, g.comparison_group_id, f["txt"])
                    ws.write(r, 2, g.equivalence_class, f["txt"])
                    ws.write_number(r, 3, max((fn.composition_total or 0) for fn in g.suppliers), f["currency"])
                    ws.merge_range(r, 4, r, 6, g.divergences[0].description if g.divergences else g.technical_rationale, f["wrap"])
                    r += 1
            r += 1

            # oportunidades de negociação
            ops = [o for o in opportunities(phase.groups)][: 15]
            ws.write(r, 0, "Oportunidades de negociação (grupos com comparação financeira válida)", f["subsection"])
            r += 1
            if not ops:
                ws.write(r, 0, "Nenhum grupo com comparação financeira válida nesta fase.", f["sub"])
                r += 2
            else:
                header = ["Serviço (grupo)", "Fornecedor", "Base de comparação", "Preço do fornecedor", "Menor preço comparável", "Fornecedor do menor preço",
                       "Diferença %", "Quantidade do fornecedor", "Excedente estimado sobre o menor preço (R$)"]
                for j, n in enumerate(header):
                    ws.write(r, j, n, f["header"])
                ws.set_row(r, 32)
                r += 1
                r_ini = r
                for o in ops:
                    g = next(g for g in phase.groups if g.comparison_group_id == o["group_id"])
                    fn = next(fn for fn in g.suppliers if fn.supplier_name == o["supplier"])
                    qty = fn.quantities[0] if o["base"] == "PRECO_UNITARIO" else None
                    ws.write(r, 0, f"{o['group_id']} — {o['description']}", f["wrap"])
                    ws.write(r, 1, o["supplier"], f["txt"])
                    ws.write(r, 2, BASIS_LABEL[o["base"]], f["txt"])
                    ws.write_number(r, 3, o["supplier_price"], f["currency"])
                    ws.write_number(r, 4, o["lowest_price"], f["currency"])
                    ws.write(r, 5, o["lowest_price_supplier"], f["txt"])
                    d, e, h = (xl_rowcol_to_cell(r, c) for c in (3, 4, 7))
                    ws.write_formula(r, 6, f"=IF({e}>0,({d}-{e})/{e},\"\")", f["pct"], o["diff_pct"])
                    self._num(ws, r, 7, qty, f["num"])
                    ws.write_formula(r, 8, f"=IF(ISNUMBER({h}),({d}-{e})*{h},{d}-{e})", f["currency"], o["excess"])
                    r += 1
                ws.write(r, 0, "Soma dos excedentes listados (referência para negociação, não é economia garantida)", f["txt_b"])
                ws.write_formula(r, 8, f"=SUM({xl_rowcol_to_cell(r_ini, 8)}:{xl_rowcol_to_cell(r - 1, 8)})", f["currency_b"], sum(o["excess"] for o in ops))
                r += 2

        # conciliação
        ws.merge_range(r, 0, r, 6, "CONCILIAÇÃO E VALIDAÇÃO FINAL", f["section"])
        r += 2
        n_records, n_trace = len({t.record_id for t in a.traceability}), len(a.traceability)
        tally = {}
        for g in a.groups:
            for fn in g.suppliers:
                for rid in fn.original_record_ids:
                    tally[rid] = tally.get(rid, 0) + 1
        checks = [
            ("Registros da base processados (rastreabilidade)", f"{n_trace} de {n_records}", n_trace == n_records),
            ("Registros contabilizados em mais de um grupo", str(sum(1 for v in tally.values() if v > 1)), all(v == 1 for v in tally.values())),
            ("Grupos com registros de mais de uma fase", "0", all(len({self._record_phase(rid) for fn in g.suppliers for rid in fn.original_record_ids}) <= 1 for g in a.groups)),
            ("Divergências de conciliação de valores (hierarquia/total declarado)",
             str(sum(1 for al in a.alerts if al.kind.startswith("DIVERGENCIA"))), not any(al.kind.startswith("DIVERGENCIA") for al in a.alerts)),
            ("Alertas de processamento do modelo (ids inexistentes, não classificados, duplicidades)",
             str(sum(1 for al in a.alerts if not al.kind.startswith("DIVERGENCIA"))), not any(not al.kind.startswith("DIVERGENCIA") for al in a.alerts)),
        ]
        for j, n in enumerate(["Verificação", "Resultado", "Situação"]):
            ws.write(r, j, n, f["header"])
        r += 1
        for lbl, res, ok in checks:
            ws.write(r, 0, lbl, f["label"])
            ws.write(r, 1, res, f["center"])
            ws.write(r, 2, "OK" if ok else "VERIFICAR", f["center"])
            r += 1
        ws.conditional_format(r - len(checks), 2, r - 1, 2, {"type": "cell", "criteria": "==", "value": '"OK"', "format": f["green"]})
        ws.conditional_format(r - len(checks), 2, r - 1, 2, {"type": "cell", "criteria": "==", "value": '"VERIFICAR"', "format": f["red"]})
        r += 1
        if a.alerts:
            ws.write(r, 0, "Alertas de conciliação e processamento", f["subsection"])
            r += 1
            for j, n in enumerate(["Descrição", "Fase", "Tipo", "Fornecedor"]):
                ws.write(r, j, n, f["header"])
            r += 1
            for al in a.alerts:
                ws.write(r, 0, al.description, f["wrap"])
                ws.write(r, 1, al.phase, f["txt"])
                ws.write(r, 2, al.kind, f["txt"])
                ws.write(r, 3, al.supplier or "—", f["txt"])
                r += 1
        else:
            ws.write(r, 0, "Nenhuma divergência de conciliação identificada.", f["sub"])
            r += 1
        r += 1
        ws.merge_range(r, 0, r, 6, "LIMITAÇÕES E PREMISSAS", f["section"])
        r += 1
        for lim in a.limitations:
            ws.merge_range(r, 0, r, 6, f"• {lim}", f["bullet"])
            ws.set_row(r, 28)
            r += 1
        r += 1
        ws.write(r, 0, "Legenda de cores", f["subsection"])
        r += 1
        for txt, fm in (("Equivalência técnica confirmada / menor preço com comparação válida", "green"), ("Equivalência parcial ou incerta", "yellow"),
                        ("Correspondência não localizada", "red"), ("Item não comparável", "gray")):
            ws.write(r, 0, txt, f[fm])
            r += 1
        ws.set_zoom(90)

    def _record_phase(self, rid: str) -> str:
        if not hasattr(self, "_phase_map"):
            self._phase_map = {t.record_id: t.phase for t in self.a.traceability}
        return self._phase_map[rid]


def build_excel(analysis: ConsolidatedAnalysis, path: str | Path) -> Path:
    return ExcelBuilder(analysis, path).build()
