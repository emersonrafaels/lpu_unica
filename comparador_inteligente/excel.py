"""Geração do Excel do resultado (BASE_RESULTADO_MATCH_CONTEXTUAL_<base>.xlsx) a partir do JSON consolidado (AnaliseConsolidada).

Abas: Resumo Executivo, Comparativo Fase N (uma por fase), Itens Exclusivos, Divergências Técnicas, Validação Humana e
Rastreabilidade. Indicadores financeiros são fórmulas (com o valor já calculado gravado como resultado em cache, para o
arquivo abrir preenchido mesmo em visualizadores que não recalculam).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import xlsxwriter
from xlsxwriter.utility import xl_col_to_name, xl_rowcol_to_cell

from .consolidar import oportunidades
from .schemas import AnaliseConsolidada, GrupoComparacao
from .nomes import nome_da_analise

NAO_LOC = "NÃO LOCALIZADO"
BASE_ROTULO = {"PRECO_UNITARIO": "PREÇO UNITÁRIO", "VALOR_TOTAL": "VALOR TOTAL DA COMPOSIÇÃO", "NAO_COMPARADO": "NÃO COMPARADO"}
CORES_FORN = [("#1F4E79", "#DDEBF7"), ("#833C0B", "#FBE5D6"), ("#3F3F76", "#E4DFEC"), ("#375623", "#E2EFDA"), ("#7F6000", "#FFF2CC"), ("#244062", "#DCE6F1")]
VERDE, VERDE_TXT = "#C6EFCE", "#006100"
AMARELO, AMARELO_TXT = "#FFEB9C", "#9C5700"
VERMELHO, VERMELHO_TXT = "#FFC7CE", "#9C0006"
CINZA, CINZA_TXT = "#E7E6E6", "#595959"
AZUL_ESCURO = "#203864"

N_ID = 4  # colunas de identificação
N_FORN_COLS = 6
ANALISE_COLS = [
    ("Classificação de equivalência técnica", 22), ("Cobertura entre fornecedores", 20), ("Comparabilidade financeira", 22),
    ("Menor preço comparável", 16), ("Fornecedor com menor preço comparável", 20), ("Diferença % maior × menor preço", 14),
    ("Score de confiança", 10), ("Justificativa técnica", 60), ("Necessidade de validação humana", 12),
]
EXTRA_COLS = [("Disciplina", 22), ("Tipo de relacionamento", 12), ("Base de comparação", 18), ("Divergências identificadas", 60), ("Motivos da validação humana", 50)]
PRIMEIRA_LINHA = 5  # índice 0 da primeira linha de dados nas abas comparativas


def _num_br(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


@dataclass
class _Fase:
    nome: str
    aba: str
    grupos: list[GrupoComparacao]
    linhas: tuple[int, int] = (0, 0)  # (primeira, última) índice 0
    col_forn: dict[str, int] = field(default_factory=dict)  # fornecedor → primeira coluna do bloco
    col_analise: int = 0

    def faixa(self, col: int) -> str:
        a, b = self.linhas
        return f"'{self.aba}'!${xl_col_to_name(col)}${a + 1}:${xl_col_to_name(col)}${max(a, b) + 1}"


class GeradorExcel:
    def __init__(self, analise: AnaliseConsolidada, caminho: str | Path):
        self.a = analise
        self.caminho = Path(caminho)
        self.wb = xlsxwriter.Workbook(str(self.caminho), {"strings_to_numbers": False, "nan_inf_to_errors": True})
        self.wb.set_properties({"title": "Comparador Inteligente de Orçamentos — comparativo de propostas", "subject": "Equalização de propostas", "comments": f"Base: {analise.base_origem}"})
        self.cor = {f: CORES_FORN[i % len(CORES_FORN)] for i, f in enumerate(analise.fornecedores)}
        self.f = self._formatos()
        self.fases = [_Fase(nome=f, aba=f"Comparativo {f}"[:31], grupos=[g for g in analise.grupos if g.fase == f]) for f in analise.fases]

    # ------------------------------------------------------------------ formatos
    def _formatos(self) -> dict:
        w = self.wb
        base = {"font_name": "Calibri", "font_size": 10, "valign": "top", "border": 1, "border_color": "#BFBFBF"}

        def fmt(**kw):
            return w.add_format({**base, **kw})

        f = {
            "titulo": w.add_format({"font_name": "Calibri", "bold": True, "font_size": 16, "font_color": AZUL_ESCURO}),
            "sub": w.add_format({"font_name": "Calibri", "italic": True, "font_size": 9, "font_color": "#595959"}),
            "secao": w.add_format({"font_name": "Calibri", "bold": True, "font_size": 12, "font_color": "#FFFFFF", "bg_color": AZUL_ESCURO}),
            "subsecao": w.add_format({"font_name": "Calibri", "bold": True, "font_size": 11, "font_color": AZUL_ESCURO, "bottom": 2, "bottom_color": AZUL_ESCURO}),
            "cab": fmt(bold=True, bg_color=AZUL_ESCURO, font_color="#FFFFFF", text_wrap=True, align="center", valign="vcenter"),
            "cab_grupo": fmt(bold=True, bg_color="#404040", font_color="#FFFFFF", align="center", valign="vcenter"),
            "txt": fmt(), "wrap": fmt(text_wrap=True), "centro": fmt(align="center"),
            "moeda": fmt(num_format='"R$" #,##0.00;[Red]-"R$" #,##0.00'),
            "num": fmt(num_format="#,##0.00"), "int": fmt(num_format="#,##0"), "pct": fmt(num_format="0.0%"),
            "moeda_b": fmt(bold=True, num_format='"R$" #,##0.00;[Red]-"R$" #,##0.00', bg_color="#F2F2F2"),
            "txt_b": fmt(bold=True, bg_color="#F2F2F2"), "pct_b": fmt(bold=True, num_format="0.0%", bg_color="#F2F2F2"),
            "rotulo": fmt(bold=True, bg_color="#F2F2F2", text_wrap=True),
            "nao_loc": fmt(italic=True, font_color=VERMELHO_TXT, bg_color=VERMELHO),
            "verde": w.add_format({"bg_color": VERDE, "font_color": VERDE_TXT}),
            "verde_b": w.add_format({"bg_color": VERDE, "font_color": VERDE_TXT, "bold": True}),
            "amarelo": w.add_format({"bg_color": AMARELO, "font_color": AMARELO_TXT}),
            "vermelho": w.add_format({"bg_color": VERMELHO, "font_color": VERMELHO_TXT}),
            "cinza": w.add_format({"bg_color": CINZA, "font_color": CINZA_TXT}),
            "legenda": w.add_format({"font_name": "Calibri", "font_size": 9, "border": 1, "border_color": "#BFBFBF"}),
            "bullet": w.add_format({"font_name": "Calibri", "font_size": 10, "text_wrap": True, "valign": "top"}),
        }
        for forn, (escura, clara) in self.cor.items():
            f[("forn_cab", forn)] = fmt(bold=True, bg_color=escura, font_color="#FFFFFF", align="center", valign="vcenter", text_wrap=True)
            f[("forn_sub", forn)] = fmt(bold=True, bg_color=clara, font_color=escura, align="center", valign="vcenter", text_wrap=True)
        return f

    # ------------------------------------------------------------------ geração
    def gerar(self) -> Path:
        resumo = self.wb.add_worksheet("Resumo Executivo")
        for fase in self.fases:
            self._aba_fase(fase)
        self._aba_exclusivos()
        self._aba_divergencias()
        self._aba_validacao()
        self._aba_rastreabilidade()
        self._aba_resumo(resumo)  # por último: depende das faixas das outras abas
        resumo.activate()
        self.wb.close()
        return self.caminho

    # ------------------------------------------------------------------ comparativo por fase
    def _aba_fase(self, fase: _Fase) -> None:
        ws = self.wb.add_worksheet(fase.aba)
        f = self.f
        forns = [fn.nome_fornecedor for fn in (fase.grupos[0].fornecedores if fase.grupos else [])] or self.a.fornecedores
        ws.write(0, 0, f"Comparativo técnico-comercial — {fase.nome}", f["titulo"])
        ws.write(1, 0, f"Base: {self.a.base_origem} · Modelo: {self.a.modelo} · Gerado em {self.a.gerado_em} · "
                       "Verde = equivalência confirmada / menor preço válido · Amarelo = parcial ou incerta · Vermelho claro = não localizado · Cinza = não comparável", f["sub"])
        lin_g, lin_c = 3, 4
        ws.merge_range(lin_g, 0, lin_g, N_ID - 1, "Identificação padronizada", f["cab_grupo"])
        cols = [("ID do grupo comparativo", 11), ("Categoria", 18), ("Subcategoria", 18), ("Descrição padronizada do serviço", 45)]
        for i, (n, w) in enumerate(cols):
            ws.write(lin_c, i, n, f["cab"])
            ws.set_column(i, i, w)
        c = N_ID
        for forn in forns:
            fase.col_forn[forn] = c
            ws.merge_range(lin_g, c, lin_g, c + N_FORN_COLS - 1, forn, f[("forn_cab", forn)])
            for j, (n, w) in enumerate([("IDs dos itens originais", 14), ("Descrições originais", 42), ("Unidade de medida", 9),
                                        ("Quantidade", 11), ("Preço unitário", 14), ("Preço total", 16)]):
                ws.write(lin_c, c + j, n, f[("forn_sub", forn)])
                ws.set_column(c + j, c + j, w)
            c += N_FORN_COLS
        fase.col_analise = c
        ws.merge_range(lin_g, c, lin_g, c + len(ANALISE_COLS) - 1, "Análise comparativa", f["cab_grupo"])
        ws.merge_range(lin_g, c + len(ANALISE_COLS), lin_g, c + len(ANALISE_COLS) + len(EXTRA_COLS) - 1, "Complementos da análise", f["cab_grupo"])
        for j, (n, w) in enumerate(ANALISE_COLS + EXTRA_COLS):
            ws.write(lin_c, c + j, n, f["cab"])
            ws.set_column(c + j, c + j, w)
        ws.set_row(lin_c, 42)

        A = fase.col_analise
        c_classe, c_cob, c_comp, c_min, c_quem, c_dif, c_score, c_just, c_val = range(A, A + 9)
        c_disc, c_rel, c_base, c_divs, c_mot = range(A + 9, A + 14)
        r = PRIMEIRA_LINHA
        for g in fase.grupos:
            ws.write(r, 0, g.id_grupo_comparacao, f["txt"])
            ws.write(r, 1, g.categoria, f["wrap"])
            ws.write(r, 2, g.subcategoria, f["wrap"])
            ws.write(r, 3, g.descricao_padronizada, f["wrap"])
            celulas_preco: dict[str, str] = {}
            for fn in g.fornecedores:
                c0 = fase.col_forn[fn.nome_fornecedor]
                if fn.status_cobertura == "NAO_LOCALIZADO":
                    ws.write(r, c0, NAO_LOC, f["nao_loc"])
                    for j in range(1, N_FORN_COLS):
                        ws.write_blank(r, c0 + j, None, f["nao_loc"])
                    continue
                unico = len(fn.ids_registros_originais) == 1
                ids = [f"{it or '—'} [{rid}]" for it, rid in zip(fn.ids_itens_originais, fn.ids_registros_originais, strict=True)]
                ws.write(r, c0, "\n".join(ids), f["wrap"])
                ws.write(r, c0 + 1, "\n".join(("• " if not unico else "") + d for d in fn.descricoes_originais), f["wrap"])
                if unico:
                    ws.write(r, c0 + 2, fn.unidades_medida[0] or "", f["centro"])
                    self._num(ws, r, c0 + 3, fn.quantidades[0], f["num"])
                    self._num(ws, r, c0 + 4, fn.valores_unitarios[0], f["moeda"])
                else:
                    ws.write(r, c0 + 2, "\n".join(u or "—" for u in fn.unidades_medida), f["wrap"])
                    ws.write(r, c0 + 3, "\n".join(_num_br(q) for q in fn.quantidades), f["wrap"])
                    ws.write(r, c0 + 4, "\n".join("R$ " + _num_br(v) if v is not None else "—" for v in fn.valores_unitarios), f["wrap"])
                self._num(ws, r, c0 + 5, fn.valor_total_composicao, f["moeda"])
                if fn.valor_total_incompleto:
                    ws.write_comment(r, c0 + 5, "Composição com registro(s) sem valor total na base: soma parcial.")
                col_cmp = c0 + 4 if g.base_comparacao == "PRECO_UNITARIO" else c0 + 5
                celulas_preco[fn.nome_fornecedor] = xl_rowcol_to_cell(r, col_cmp)
            ws.write(r, c_classe, g.classificacao_equivalencia, f["txt"])
            ws.write(r, c_cob, g.classificacao_cobertura, f["txt"])
            ws.write(r, c_comp, g.comparabilidade_financeira, f["txt"])
            if g.base_comparacao != "NAO_COMPARADO" and len(celulas_preco) >= 2:
                lista = ",".join(celulas_preco.values())
                cmin = xl_rowcol_to_cell(r, c_min)
                ws.write_formula(r, c_min, f"=MIN({lista})", f["moeda"], g.menor_preco_comparavel)
                quem = '""'
                for nome, cel in reversed(list(celulas_preco.items())):
                    quem = f'IF({cel}={cmin},"{nome}",{quem})'
                ws.write_formula(r, c_quem, "=" + quem, f["txt"], g.fornecedor_menor_preco)
                ws.write_formula(r, c_dif, f"=IF({cmin}>0,(MAX({lista})-{cmin})/{cmin},\"\")", f["pct"],
                                 g.diferenca_percentual_maior_menor if g.diferenca_percentual_maior_menor is not None else "")
            else:
                for cc in (c_min, c_quem, c_dif):
                    ws.write_blank(r, cc, None, f["txt"])
            ws.write_number(r, c_score, g.score_confianca, f["int"])
            ws.write(r, c_just, g.justificativa_tecnica, f["wrap"])
            ws.write(r, c_val, "SIM" if g.requer_validacao_humana else "NÃO", f["centro"])
            ws.write(r, c_disc, g.disciplina, f["wrap"])
            ws.write(r, c_rel, g.tipo_relacionamento, f["centro"])
            ws.write(r, c_base, BASE_ROTULO[g.base_comparacao], f["txt"])
            ws.write(r, c_divs, "\n".join(f"[{d.tipo}] {d.descricao}" for d in g.divergencias_identificadas), f["wrap"])
            ws.write(r, c_mot, "\n".join(g.motivos_validacao_humana), f["wrap"])
            r += 1
        fase.linhas = (PRIMEIRA_LINHA, r - 1)
        ult = max(r - 1, PRIMEIRA_LINHA)

        # linha de totais (SUBTOTAL respeita filtros)
        r_tot = ult + 2
        ws.write(r_tot, 3, "TOTAL DOS GRUPOS VISÍVEIS (respeita filtros)", f["txt_b"])
        for forn, c0 in fase.col_forn.items():
            col = xl_col_to_name(c0 + 5)
            soma = round(sum(fn.valor_total_composicao or 0 for g in fase.grupos for fn in g.fornecedores if fn.nome_fornecedor == forn), 2)
            ws.write_formula(r_tot, c0 + 5, f"=SUBTOTAL(109,{col}{PRIMEIRA_LINHA + 1}:{col}{ult + 1})", f["moeda_b"], soma)

        ws.autofilter(lin_c, 0, ult, c_mot)
        ws.freeze_panes(PRIMEIRA_LINHA, N_ID)
        ws.set_zoom(85)
        ws.set_landscape()
        ws.repeat_rows(lin_g, lin_c)
        if not fase.grupos:
            ws.write(PRIMEIRA_LINHA, 3, "Nenhum item nesta fase.", f["sub"])
            return

        # formatação condicional
        a, b = PRIMEIRA_LINHA, ult
        cl = xl_col_to_name(c_classe)
        self._cond_texto(ws, a, c_classe, b, c_classe)
        for col in (3,):
            ws.conditional_format(a, col, b, col, {"type": "formula", "criteria": f'=OR(${cl}{a + 1}="EQUIVALENTE",${cl}{a + 1}="EQUIVALENCIA_COMPOSTA")', "format": f["verde"]})
            ws.conditional_format(a, col, b, col, {"type": "formula", "criteria": f'=OR(${cl}{a + 1}="PARCIALMENTE_EQUIVALENTE",${cl}{a + 1}="POSSIVEL_EQUIVALENCIA")', "format": f["amarelo"]})
            ws.conditional_format(a, col, b, col, {"type": "formula", "criteria": f'=${cl}{a + 1}="NAO_EQUIVALENTE"', "format": f["cinza"]})
        for crit, fm in (("PRESENTE_NOS_TRES", "verde"), ("PRESENTE_EM_DOIS", "amarelo"), ("COBERTURA_INDETERMINADA", "amarelo"), ("EXCLUSIVO_DE_UM", "vermelho")):
            ws.conditional_format(a, c_cob, b, c_cob, {"type": "cell", "criteria": "==", "value": f'"{crit}"', "format": f[fm]})
        for crit, fm in (("COMPARAVEL_DIRETAMENTE", "verde"), ("COMPARAVEL_POR_COMPOSICAO", "verde"), ("COMPARAVEL_APOS_CONVERSAO", "amarelo"),
                         ("COMPARAVEL_COM_RESSALVAS", "amarelo"), ("NAO_COMPARAVEL", "cinza")):
            ws.conditional_format(a, c_comp, b, c_comp, {"type": "cell", "criteria": "==", "value": f'"{crit}"', "format": f[fm]})
        ws.conditional_format(a, c_base, b, c_base, {"type": "cell", "criteria": "==", "value": '"NÃO COMPARADO"', "format": f["cinza"]})
        ws.conditional_format(a, c_score, b, c_score, {"type": "cell", "criteria": ">=", "value": 80, "format": f["verde"]})
        ws.conditional_format(a, c_score, b, c_score, {"type": "cell", "criteria": "between", "minimum": 60, "maximum": 79, "format": f["amarelo"]})
        ws.conditional_format(a, c_score, b, c_score, {"type": "cell", "criteria": "<", "value": 60, "format": f["vermelho"]})
        ws.conditional_format(a, c_val, b, c_val, {"type": "cell", "criteria": "==", "value": '"SIM"', "format": f["amarelo"]})
        ws.conditional_format(a, c_min, b, c_min, {"type": "no_blanks", "format": f["verde_b"]})
        bc, mc = xl_col_to_name(c_base), xl_col_to_name(c_min)
        for c0 in fase.col_forn.values():
            for col, rot in ((c0 + 4, "PREÇO UNITÁRIO"), (c0 + 5, "VALOR TOTAL DA COMPOSIÇÃO")):
                cel = f"{xl_col_to_name(col)}{a + 1}"
                ws.conditional_format(a, col, b, col, {"type": "formula", "format": f["verde_b"],
                                                        "criteria": f'=AND(${bc}{a + 1}="{rot}",ISNUMBER(${mc}{a + 1}),ISNUMBER({cel}),{cel}=${mc}{a + 1})'})

    def _cond_texto(self, ws, a: int, c0: int, b: int, c1: int) -> None:
        f = self.f
        for crit, fm in (("EQUIVALENTE", "verde"), ("EQUIVALENCIA_COMPOSTA", "verde"), ("PARCIALMENTE_EQUIVALENTE", "amarelo"),
                         ("POSSIVEL_EQUIVALENCIA", "amarelo"), ("NAO_EQUIVALENTE", "cinza")):
            ws.conditional_format(a, c0, b, c1, {"type": "cell", "criteria": "==", "value": f'"{crit}"', "format": f[fm]})

    @staticmethod
    def _num(ws, r: int, c: int, v: float | None, fmt) -> None:
        if v is None:
            ws.write_blank(r, c, None, fmt)
        else:
            ws.write_number(r, c, v, fmt)

    def _tabela(self, ws, lin: int, colunas: list[tuple[str, int]], linhas: list[list], fmts: list[str]) -> tuple[int, int]:
        """Escreve cabeçalho + linhas; devolve (primeira, última) linha de dados."""
        f = self.f
        for j, (n, w) in enumerate(colunas):
            ws.write(lin, j, n, f["cab"])
            ws.set_column(j, j, w)
        ws.set_row(lin, 32)
        for i, linha in enumerate(linhas, start=lin + 1):
            for j, v in enumerate(linha):
                fm = f[fmts[j]]
                if v is None or v == "":
                    ws.write_blank(i, j, None, fm)
                elif isinstance(v, int | float) and not isinstance(v, bool):
                    ws.write_number(i, j, v, fm)
                else:
                    ws.write_string(i, j, str(v), fm)
        ult = lin + max(len(linhas), 1)
        ws.autofilter(lin, 0, ult, len(colunas) - 1)
        ws.freeze_panes(lin + 1, 0)
        return lin + 1, ult

    # ------------------------------------------------------------------ itens exclusivos
    def _exclusivos(self) -> list[list]:
        out = []
        for g in self.a.grupos:
            presentes = [fn for fn in g.fornecedores if fn.status_cobertura == "PRESENTE"]
            if len(presentes) != 1:
                continue
            fn = presentes[0]
            just = " — ".join(x for x in (g.hipotese_ausencia, g.justificativa_ausencia) if x)
            for i, rid in enumerate(fn.ids_registros_originais):
                out.append([g.fase, fn.nome_fornecedor, rid, fn.ids_itens_originais[i], fn.descricoes_originais[i],
                            " / ".join(x for x in (g.categoria, g.subcategoria) if x), fn.quantidades[i], fn.unidades_medida[i] or "",
                            fn.valores_totais[i], g.id_grupo_comparacao, g.classificacao_cobertura, just or "—", g.score_confianca])
        return out

    def _aba_exclusivos(self) -> None:
        ws = self.wb.add_worksheet("Itens Exclusivos")
        ws.write(0, 0, "Itens localizados em apenas um fornecedor", self.f["titulo"])
        ws.write(1, 0, "Item sem correspondência não é automaticamente omissão: veja a hipótese (incorporado, agrupado, outra nomenclatura, fora do escopo ou ausente).", self.f["sub"])
        cols = [("Fase", 9), ("Fornecedor", 18), ("ID registro", 11), ("ID item original", 11), ("Descrição original", 55), ("Categoria", 26),
                ("Quantidade", 11), ("Unidade de medida", 9), ("Valor total", 16), ("Grupo", 11), ("Cobertura", 22),
                ("Possível justificativa para a ausência de correspondência", 60), ("Score", 8)]
        linhas = self._exclusivos()
        self.rng_excl = self._tabela(ws, 3, cols, linhas, ["txt", "txt", "txt", "txt", "wrap", "wrap", "num", "centro", "moeda", "txt", "txt", "wrap", "int"])
        a, b = self.rng_excl
        ws.conditional_format(a, 10, b, 10, {"type": "cell", "criteria": "==", "value": '"COBERTURA_INDETERMINADA"', "format": self.f["amarelo"]})
        ws.conditional_format(a, 10, b, 10, {"type": "cell", "criteria": "==", "value": '"EXCLUSIVO_DE_UM"', "format": self.f["vermelho"]})

    # ------------------------------------------------------------------ divergências
    def _aba_divergencias(self) -> None:
        ws = self.wb.add_worksheet("Divergências Técnicas")
        ws.write(0, 0, "Divergências técnicas e comerciais por grupo", self.f["titulo"])
        ws.write(1, 0, "Origem 'modelo' = análise técnica do modelo; 'cálculo' = diferença calculada a partir dos valores originais.", self.f["sub"])
        linhas = []
        for g in self.a.grupos:
            presentes = ", ".join(fn.nome_fornecedor for fn in g.fornecedores if fn.status_cobertura == "PRESENTE")
            for d in g.divergencias_identificadas:
                linhas.append([g.fase, g.id_grupo_comparacao, g.descricao_padronizada, g.classificacao_equivalencia, g.comparabilidade_financeira,
                               d.tipo, "cálculo" if d.origem == "calculo" else "modelo", d.descricao, presentes])
        cols = [("Fase", 9), ("Grupo", 11), ("Descrição padronizada", 45), ("Classificação", 22), ("Comparabilidade", 22), ("Tipo de divergência", 18),
                ("Origem", 9), ("Descrição da divergência", 80), ("Fornecedores presentes", 30)]
        a, b = self._tabela(ws, 3, cols, linhas, ["txt", "txt", "wrap", "txt", "txt", "txt", "centro", "wrap", "wrap"])
        self._cond_texto(ws, a, 3, b, 3)

    # ------------------------------------------------------------------ validação humana
    def _aba_validacao(self) -> None:
        ws = self.wb.add_worksheet("Validação Humana")
        ws.write(0, 0, "Relacionamentos que exigem validação humana", self.f["titulo"])
        ws.write(1, 0, "Grupos com equivalência incerta, score abaixo do mínimo, comparação dependente de conversão/composição e alertas de processamento.", self.f["sub"])
        linhas = []
        for g in self.a.grupos:
            if not g.requer_validacao_humana:
                continue
            ids = "\n".join(f"{fn.nome_fornecedor}: " + (", ".join(f"{i} [{r}]" for i, r in zip(fn.ids_itens_originais, fn.ids_registros_originais, strict=True))
                                                       if fn.status_cobertura == "PRESENTE" else NAO_LOC) for fn in g.fornecedores)
            evid = g.justificativa_tecnica + ("\n" + "\n".join(f"[{d.tipo}] {d.descricao}" for d in g.divergencias_identificadas) if g.divergencias_identificadas else "")
            linhas.append([g.fase, "Grupo comparativo", g.id_grupo_comparacao, g.descricao_padronizada, g.classificacao_equivalencia,
                           g.comparabilidade_financeira, g.score_confianca, ids, evid, "\n".join(g.motivos_validacao_humana)])
        for al in self.a.alertas:
            linhas.append([al.fase, f"Alerta: {al.tipo}", "—", al.descricao, "", "", None,
                           (al.fornecedor + ": " if al.fornecedor else "") + ", ".join(al.ids_registros), "Verificação automática do processamento.",
                           "Confirmar o tratamento dado ao(s) registro(s)."])
        cols = [("Fase", 9), ("Origem", 18), ("Grupo", 11), ("Descrição padronizada / alerta", 45), ("Classificação", 22), ("Comparabilidade", 22),
                ("Score", 8), ("Itens por fornecedor", 40), ("Evidências encontradas", 70), ("Motivo da revisão humana", 55)]
        a, b = self._tabela(ws, 3, cols, linhas, ["txt", "txt", "txt", "wrap", "txt", "txt", "int", "wrap", "wrap", "wrap"])
        self._cond_texto(ws, a, 4, b, 4)
        ws.conditional_format(a, 6, b, 6, {"type": "cell", "criteria": "<", "value": 60, "format": self.f["vermelho"]})

    # ------------------------------------------------------------------ rastreabilidade
    def _aba_rastreabilidade(self) -> None:
        ws = self.wb.add_worksheet("Rastreabilidade")
        ws.write(0, 0, "Rastreabilidade: cada registro da base original e seu destino na análise", self.f["titulo"])
        ws.write(1, 0, "AGRUPADO = está em um grupo comparativo · EXCLUIDO = categoria/subtotal/instrução/administrativo · AGREGADOR_HIERARQUICO = tem itens subordinados com valor.", self.f["sub"])
        linhas = [[t.id_registro, t.fase, t.fornecedor, t.id_item, t.descricao, t.unidade_medida or "", t.qtd, t.valor_unitario, t.valor_total,
                   t.situacao, t.id_grupo_comparacao or "—", t.tipo_registro, t.justificativa, t.arquivo_origem] for t in self.a.rastreabilidade]
        cols = [("ID registro", 11), ("Fase", 9), ("Fornecedor", 18), ("ID item original", 11), ("Descrição original", 55), ("Unidade", 9), ("Quantidade", 11),
                ("Valor unitário", 14), ("Valor total", 16), ("Situação", 22), ("Grupo comparativo", 12), ("Tipo de registro", 22), ("Justificativa", 55),
                ("Arquivo de origem", 24)]
        self.rng_rast = self._tabela(ws, 3, cols, linhas, ["txt", "txt", "txt", "txt", "wrap", "centro", "num", "moeda", "moeda", "txt", "txt", "txt", "wrap", "txt"])
        a, b = self.rng_rast
        ws.conditional_format(a, 9, b, 9, {"type": "cell", "criteria": "==", "value": '"AGRUPADO"', "format": self.f["verde"]})
        ws.conditional_format(a, 9, b, 9, {"type": "cell", "criteria": "!=", "value": '"AGRUPADO"', "format": self.f["cinza"]})

    # ------------------------------------------------------------------ resumo executivo
    def _aba_resumo(self, ws) -> None:
        f, a = self.f, self.a
        ws.set_column(0, 0, 46)
        ws.set_column(1, 12, 20)
        ws.write(0, 0, "Comparador Inteligente de Orçamentos — Resumo Executivo", f["titulo"])
        ws.write(1, 0, f"{nome_da_analise(a)} · Base: {a.base_origem} · Fornecedores: {', '.join(a.fornecedores)} · Modelo: {a.modelo} · "
                       f"Gerado em {a.gerado_em}", f["sub"])
        r = 3
        if not a.possui_precos or a.limitacoes and a.limitacoes[0].startswith("Fornecedor(es) sem preços"):
            ws.write(2, 0, ("ATENÇÃO: " + a.limitacoes[0]) if a.limitacoes else "ATENÇÃO: base sem preços.", f["txt_b"])
            r = 4
        totais = {(t.fase, t.fornecedor): t for t in a.totais}
        excl = self._exclusivos()
        e1, e2 = self.rng_excl
        faixa_excl = lambda col: f"'Itens Exclusivos'!${xl_col_to_name(col)}${e1 + 1}:${xl_col_to_name(col)}${max(e1, e2) + 1}"  # noqa: E731
        for fase in self.fases:
            forns = list(fase.col_forn)
            ws.merge_range(r, 0, r, len(forns), f"{fase.nome.upper()}", f["secao"])
            r += 2
            ws.write(r, 0, "Indicadores por fornecedor", f["subsecao"])
            r += 1
            ws.write(r, 0, "Indicador", f["cab"])
            for j, forn in enumerate(forns, start=1):
                ws.write(r, j, forn, f[("forn_cab", forn)])
            r += 1
            A = fase.col_analise
            linha_ini = r
            ind = [
                ("Valor total da proposta — itens analisados (R$)", "moeda"),
                ("Total declarado pela proposta (linha de total ou soma das categorias) (R$)", "moeda"),
                ("Diferença: analisado − declarado (R$)", "moeda"),
                ("Registros na base (fase)", "int"),
                ("Itens analisados (registros em grupos comparativos)", "int"),
                ("Registros excluídos (categorias, subtotais, instruções)", "int"),
                ("Valor de registros excluídos que possuem valor (R$)", "moeda"),
                ("Grupos comparativos em que o fornecedor está presente", "int"),
                ("Itens exclusivos do fornecedor (sem correspondência)", "int"),
                ("Valor financeiramente comparável (R$)", "moeda"),
                ("Percentual financeiro efetivamente comparável", "pct"),
                ("Grupos em que o fornecedor tem o menor preço comparável", "int"),
            ]
            for i, (rot, _) in enumerate(ind):
                ws.write(r + i, 0, rot, f["rotulo"])
            for j, forn in enumerate(forns, start=1):
                c0 = fase.col_forn[forn]
                t = totais.get((fase.nome, forn))
                col = xl_col_to_name(j)
                cel = lambda i: f"{col}{linha_ini + i + 1}"  # noqa: B023,E731
                grupos_presente = sum(1 for g in fase.grupos for fn in g.fornecedores if fn.nome_fornecedor == forn and fn.status_cobertura == "PRESENTE")
                comparavel = round(sum(fn.valor_total_composicao or 0 for g in fase.grupos if g.base_comparacao != "NAO_COMPARADO"
                                       for fn in g.fornecedores if fn.nome_fornecedor == forn), 2)
                analisado = t.valor_agrupado if t else 0.0
                ws.write_formula(r + 0, j, f"=SUM({fase.faixa(c0 + 5)})", f["moeda"], analisado)
                if t and t.total_declarado is not None:
                    ws.write_number(r + 1, j, t.total_declarado, f["moeda"])
                    ws.write_formula(r + 2, j, f"={cel(0)}-{cel(1)}", f["moeda"], round(analisado - t.total_declarado, 2))
                else:
                    ws.write(r + 1, j, "não declarado", f["centro"])
                    ws.write_blank(r + 2, j, None, f["moeda"])
                ws.write_number(r + 3, j, t.qtd_registros_base if t else 0, f["int"])
                ws.write_number(r + 4, j, t.qtd_registros_agrupados if t else 0, f["int"])
                ws.write_number(r + 5, j, (t.qtd_registros_base - t.qtd_registros_agrupados) if t else 0, f["int"])
                ws.write_number(r + 6, j, t.valor_registros_excluidos_com_valor if t else 0, f["moeda"])
                ws.write_formula(r + 7, j, f'=COUNTIF({fase.faixa(c0)},"<>{NAO_LOC}")-COUNTBLANK({fase.faixa(c0)})', f["int"], grupos_presente)
                ws.write_formula(r + 8, j, f'=COUNTIFS({faixa_excl(0)},"{fase.nome}",{faixa_excl(1)},"{forn}")', f["int"],
                                 sum(1 for x in excl if x[0] == fase.nome and x[1] == forn))
                ws.write_formula(r + 9, j, f'=SUMIFS({fase.faixa(c0 + 5)},{fase.faixa(A + 11)},"<>NÃO COMPARADO")', f["moeda"], comparavel)
                ws.write_formula(r + 10, j, f'=IF({cel(0)}>0,{cel(9)}/{cel(0)},"")', f["pct"], comparavel / analisado if analisado else "")
                ws.write_formula(r + 11, j, f'=COUNTIF({fase.faixa(A + 4)},"{forn}")', f["int"],
                                 sum(1 for g in fase.grupos if g.fornecedor_menor_preco == forn))
            r += len(ind) + 1

            ws.write(r, 0, "Indicadores de equivalência (grupos comparativos)", f["subsecao"])
            r += 1
            ws.write(r, 0, "Indicador", f["cab"])
            ws.write(r, 1, "Grupos", f["cab"])
            r += 1
            gs = fase.grupos
            cnt = lambda campo, v: sum(1 for g in gs if getattr(g, campo) == v)  # noqa: E731
            cob, cla, val, bas = fase.faixa(A + 1), fase.faixa(A), fase.faixa(A + 8), fase.faixa(A + 11)
            itens = [
                ("Total de grupos comparativos", f"=COUNTA({fase.faixa(0)})", len(gs)),
                ("Presentes em todos os fornecedores", f'=COUNTIF({cob},"PRESENTE_NOS_TRES")', cnt("classificacao_cobertura", "PRESENTE_NOS_TRES")),
                ("Presentes em apenas dois fornecedores", f'=COUNTIF({cob},"PRESENTE_EM_DOIS")', cnt("classificacao_cobertura", "PRESENTE_EM_DOIS")),
                ("Exclusivos de um fornecedor (sem indício de item correspondente nos demais)", f'=COUNTIF({cob},"EXCLUSIVO_DE_UM")',
                 cnt("classificacao_cobertura", "EXCLUSIVO_DE_UM")),
                ("Cobertura indeterminada (pode estar incorporado em outro item dos demais)", f'=COUNTIF({cob},"COBERTURA_INDETERMINADA")',
                 cnt("classificacao_cobertura", "COBERTURA_INDETERMINADA")),
                ("Equivalentes", f'=COUNTIF({cla},"EQUIVALENTE")', cnt("classificacao_equivalencia", "EQUIVALENTE")),
                ("Equivalências compostas", f'=COUNTIF({cla},"EQUIVALENCIA_COMPOSTA")', cnt("classificacao_equivalencia", "EQUIVALENCIA_COMPOSTA")),
                ("Equivalências parciais", f'=COUNTIF({cla},"PARCIALMENTE_EQUIVALENTE")', cnt("classificacao_equivalencia", "PARCIALMENTE_EQUIVALENTE")),
                ("Possíveis equivalências (incertas)", f'=COUNTIF({cla},"POSSIVEL_EQUIVALENCIA")', cnt("classificacao_equivalencia", "POSSIVEL_EQUIVALENCIA")),
                ("Grupos com comparação financeira válida", f'=COUNTIF({bas},"PREÇO UNITÁRIO")+COUNTIF({bas},"VALOR TOTAL DA COMPOSIÇÃO")',
                 sum(1 for g in gs if g.base_comparacao != "NAO_COMPARADO")),
                ("Grupos que requerem validação humana", f'=COUNTIF({val},"SIM")', sum(1 for g in gs if g.requer_validacao_humana)),
            ]
            for rot, form, v in itens:
                ws.write(r, 0, rot, f["rotulo"])
                ws.write_formula(r, 1, form, f["int"], v)
                r += 1
            r += 1

            # divergências de escopo
            ws.write(r, 0, "Principais divergências de escopo", f["subsecao"])
            r += 1
            for txt in a.divergencias_escopo_modelo.get(fase.nome, [])[:8]:
                ws.merge_range(r, 0, r, 6, f"• {txt}", f["bullet"])
                ws.set_row(r, 30)
                r += 1
            top_excl = sorted((x for x in excl if x[0] == fase.nome and x[8] is not None), key=lambda x: -x[8])[:10]
            if top_excl:
                r += 1
                ws.write(r, 0, "Maiores itens sem correspondência (por valor)", f["cab"])
                for j, n in enumerate(["Fornecedor", "ID item", "Valor total", "Hipótese / justificativa"], start=1):
                    ws.write(r, j, n, f["cab"])
                r += 1
                for x in top_excl:
                    ws.write(r, 0, x[4], f["wrap"])
                    ws.write(r, 1, x[1], f["txt"])
                    ws.write(r, 2, x[3], f["txt"])
                    ws.write_number(r, 3, x[8], f["moeda"])
                    ws.merge_range(r, 4, r, 6, x[11], f["wrap"])
                    r += 1
            parciais = sorted((g for g in gs if g.classificacao_equivalencia in ("PARCIALMENTE_EQUIVALENTE", "POSSIVEL_EQUIVALENCIA")),
                              key=lambda g: -max((fn.valor_total_composicao or 0) for fn in g.fornecedores))[:8]
            if parciais:
                r += 1
                ws.write(r, 0, "Maiores equivalências parciais/incertas (por valor)", f["cab"])
                for j, n in enumerate(["Grupo", "Classificação", "Maior valor no grupo", "Principal divergência"], start=1):
                    ws.write(r, j, n, f["cab"])
                r += 1
                for g in parciais:
                    ws.write(r, 0, g.descricao_padronizada, f["wrap"])
                    ws.write(r, 1, g.id_grupo_comparacao, f["txt"])
                    ws.write(r, 2, g.classificacao_equivalencia, f["txt"])
                    ws.write_number(r, 3, max((fn.valor_total_composicao or 0) for fn in g.fornecedores), f["moeda"])
                    ws.merge_range(r, 4, r, 6, g.divergencias_identificadas[0].descricao if g.divergencias_identificadas else g.justificativa_tecnica, f["wrap"])
                    r += 1
            r += 1

            # oportunidades de negociação
            ops = [o for o in oportunidades(fase.grupos)][: 15]
            ws.write(r, 0, "Oportunidades de negociação (grupos com comparação financeira válida)", f["subsecao"])
            r += 1
            if not ops:
                ws.write(r, 0, "Nenhum grupo com comparação financeira válida nesta fase.", f["sub"])
                r += 2
            else:
                cab = ["Serviço (grupo)", "Fornecedor", "Base de comparação", "Preço do fornecedor", "Menor preço comparável", "Fornecedor do menor preço",
                       "Diferença %", "Quantidade do fornecedor", "Excedente estimado sobre o menor preço (R$)"]
                for j, n in enumerate(cab):
                    ws.write(r, j, n, f["cab"])
                ws.set_row(r, 32)
                r += 1
                r_ini = r
                for o in ops:
                    g = next(g for g in fase.grupos if g.id_grupo_comparacao == o["id_grupo"])
                    fn = next(fn for fn in g.fornecedores if fn.nome_fornecedor == o["fornecedor"])
                    qtd = fn.quantidades[0] if o["base"] == "PRECO_UNITARIO" else None
                    ws.write(r, 0, f"{o['id_grupo']} — {o['descricao']}", f["wrap"])
                    ws.write(r, 1, o["fornecedor"], f["txt"])
                    ws.write(r, 2, BASE_ROTULO[o["base"]], f["txt"])
                    ws.write_number(r, 3, o["preco_fornecedor"], f["moeda"])
                    ws.write_number(r, 4, o["menor_preco"], f["moeda"])
                    ws.write(r, 5, o["fornecedor_menor_preco"], f["txt"])
                    d, e, h = (xl_rowcol_to_cell(r, c) for c in (3, 4, 7))
                    ws.write_formula(r, 6, f"=IF({e}>0,({d}-{e})/{e},\"\")", f["pct"], o["diferenca_percentual"])
                    self._num(ws, r, 7, qtd, f["num"])
                    ws.write_formula(r, 8, f"=IF(ISNUMBER({h}),({d}-{e})*{h},{d}-{e})", f["moeda"], o["excedente"])
                    r += 1
                ws.write(r, 0, "Soma dos excedentes listados (referência para negociação, não é economia garantida)", f["txt_b"])
                ws.write_formula(r, 8, f"=SUM({xl_rowcol_to_cell(r_ini, 8)}:{xl_rowcol_to_cell(r - 1, 8)})", f["moeda_b"], sum(o["excedente"] for o in ops))
                r += 2

        # conciliação
        ws.merge_range(r, 0, r, 6, "CONCILIAÇÃO E VALIDAÇÃO FINAL", f["secao"])
        r += 2
        n_regs, n_rast = len({t.id_registro for t in a.rastreabilidade}), len(a.rastreabilidade)
        cont = {}
        for g in a.grupos:
            for fn in g.fornecedores:
                for rid in fn.ids_registros_originais:
                    cont[rid] = cont.get(rid, 0) + 1
        checks = [
            ("Registros da base processados (rastreabilidade)", f"{n_rast} de {n_regs}", n_rast == n_regs),
            ("Registros contabilizados em mais de um grupo", str(sum(1 for v in cont.values() if v > 1)), all(v == 1 for v in cont.values())),
            ("Grupos com registros de mais de uma fase", "0", all(len({self._fase_reg(rid) for fn in g.fornecedores for rid in fn.ids_registros_originais}) <= 1 for g in a.grupos)),
            ("Divergências de conciliação de valores (hierarquia/total declarado)",
             str(sum(1 for al in a.alertas if al.tipo.startswith("DIVERGENCIA"))), not any(al.tipo.startswith("DIVERGENCIA") for al in a.alertas)),
            ("Alertas de processamento do modelo (ids inexistentes, não classificados, duplicidades)",
             str(sum(1 for al in a.alertas if not al.tipo.startswith("DIVERGENCIA"))), not any(not al.tipo.startswith("DIVERGENCIA") for al in a.alertas)),
        ]
        for j, n in enumerate(["Verificação", "Resultado", "Situação"]):
            ws.write(r, j, n, f["cab"])
        r += 1
        for rot, res, ok in checks:
            ws.write(r, 0, rot, f["rotulo"])
            ws.write(r, 1, res, f["centro"])
            ws.write(r, 2, "OK" if ok else "VERIFICAR", f["centro"])
            r += 1
        ws.conditional_format(r - len(checks), 2, r - 1, 2, {"type": "cell", "criteria": "==", "value": '"OK"', "format": f["verde"]})
        ws.conditional_format(r - len(checks), 2, r - 1, 2, {"type": "cell", "criteria": "==", "value": '"VERIFICAR"', "format": f["vermelho"]})
        r += 1
        if a.alertas:
            ws.write(r, 0, "Alertas de conciliação e processamento", f["subsecao"])
            r += 1
            for j, n in enumerate(["Descrição", "Fase", "Tipo", "Fornecedor"]):
                ws.write(r, j, n, f["cab"])
            r += 1
            for al in a.alertas:
                ws.write(r, 0, al.descricao, f["wrap"])
                ws.write(r, 1, al.fase, f["txt"])
                ws.write(r, 2, al.tipo, f["txt"])
                ws.write(r, 3, al.fornecedor or "—", f["txt"])
                r += 1
        else:
            ws.write(r, 0, "Nenhuma divergência de conciliação identificada.", f["sub"])
            r += 1
        r += 1
        ws.merge_range(r, 0, r, 6, "LIMITAÇÕES E PREMISSAS", f["secao"])
        r += 1
        for lim in a.limitacoes:
            ws.merge_range(r, 0, r, 6, f"• {lim}", f["bullet"])
            ws.set_row(r, 28)
            r += 1
        r += 1
        ws.write(r, 0, "Legenda de cores", f["subsecao"])
        r += 1
        for txt, fm in (("Equivalência técnica confirmada / menor preço com comparação válida", "verde"), ("Equivalência parcial ou incerta", "amarelo"),
                        ("Correspondência não localizada", "vermelho"), ("Item não comparável", "cinza")):
            ws.write(r, 0, txt, f[fm])
            r += 1
        ws.set_zoom(90)

    def _fase_reg(self, rid: str) -> str:
        if not hasattr(self, "_mapa_fase"):
            self._mapa_fase = {t.id_registro: t.fase for t in self.a.rastreabilidade}
        return self._mapa_fase[rid]


def gerar_excel(analise: AnaliseConsolidada, caminho: str | Path) -> Path:
    return GeradorExcel(analise, caminho).gerar()
