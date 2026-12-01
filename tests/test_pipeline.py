"""Testes do pipeline com a base fictícia e respostas simuladas do modelo (sem chamadas de API)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import openpyxl
import pytest

from smart_budget_comparator.config import load_config
from smart_budget_comparator.consolidation import Consolidator, normalize_unit
from smart_budget_comparator.excel import build_excel
from smart_budget_comparator.loader import load_input, detect_decimal_comma, phases, suppliers, to_number
from smart_budget_comparator.pipeline import analyze
from smart_budget_comparator.schemas import PhaseResultLLM
from smart_budget_comparator.verification import verify_xlsx

EX = Path(__file__).resolve().parent.parent / "data"
BASE, SIMULATED = EX / "base_ficticia.csv", EX / "respostas_simuladas.json"
ALFA, BETA, GAMA = "Construtora Alfa (fictícia)", "Engenharia Beta (fictícia)", "Obras Gama (fictícia)"


def _consolidate(responses: dict):
    regs = load_input(BASE)
    cons = Consolidator(regs, suppliers(regs), phases(regs), 80)
    for f in phases(regs):
        cons.phase(f, PhaseResultLLM.model_validate(responses[f]))
    return regs, cons.result(BASE.name, "test")


@pytest.fixture(scope="module")
def responses() -> dict:
    return json.loads(SIMULATED.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def analysis(responses):
    return _consolidate(responses)[1]


def _group(analysis, gid):
    return next(g for g in analysis.groups if g.comparison_group_id == gid)


# ---------------------------------------------------------------- leitura
def test_brazilian_number_format():
    assert to_number("1.234,56") == 1234.56
    assert to_number("R$ 1.250,00") == 1250.0
    assert to_number("1.250") == 1250.0  # milhar no padrão brasileiro
    assert to_number("1234.56", decimal_comma=False) == 1234.56
    assert to_number("") is None and to_number("-") is None and to_number(None) is None
    assert detect_decimal_comma(["1.250", "6,50"]) is True
    assert detect_decimal_comma(["1250.50", "6.5"]) is False


def test_load_and_hierarchy():
    regs = {r.id: r for r in load_input(BASE)}
    assert len(regs) == 65
    assert regs["A24"].qty == 1200 and regs["C23"].qty == 1250
    assert regs["C15"].unit_price is None and regs["C15"].total_price == 28380  # vazio não vira zero
    assert regs["A01"].aggregator and regs["A20"].aggregator  # A20 sem valor próprio, mas com filhos valorados
    assert not regs["A02"].aggregator and regs["A02"].parent == "A01"
    assert regs["A02"].context == ["1 PRELIMINARES, CANTEIRO E ADMINISTRAÇÃO"]
    assert not regs["A14"].aggregator  # linha de total sem item_id


def test_units():
    assert normalize_unit("m²") == normalize_unit("M2") == "m2"
    assert normalize_unit("Vb") == normalize_unit("verba") == "vb"
    assert normalize_unit("m") != normalize_unit("m²")


# ---------------------------------------------------------------- consolidação
def test_each_record_in_one_place(analysis):
    ids = [rid for g in analysis.groups for f in g.suppliers for rid in f.original_record_ids]
    assert len(ids) == len(set(ids))
    assert len(analysis.traceability) == 65
    dispositions = {t.record_id: t.disposition for t in analysis.traceability}
    assert dispositions["A01"] == "AGREGADOR_HIERARQUICO" and dispositions["A14"] == "EXCLUIDO" and dispositions["B16"] == "EXCLUIDO"


def test_phases_segregated(analysis):
    phase_of = {t.record_id: t.phase for t in analysis.traceability}
    for g in analysis.groups:
        assert {phase_of[r] for f in g.suppliers for r in f.original_record_ids} == {g.phase}


def test_reconciliation(analysis):
    tot = {(t.phase, t.supplier): t for t in analysis.totals}
    assert tot[("Fase 1", ALFA)].grouped_value == 360995 == tot[("Fase 1", ALFA)].declared_total
    assert tot[("Fase 1", GAMA)].declared_total_diff == 0
    assert tot[("Fase 1", BETA)].declared_total_diff == 540  # subtotal "4 ACABAMENTOS" digitado errado na base
    assert tot[("Fase 2", ALFA)].declared_total is None  # sem linha de total nem valores nas categorias
    kinds = {a.kind for a in analysis.alerts}
    assert kinds == {"DIVERGENCIA_HIERARQUIA", "DIVERGENCIA_TOTAL_DECLARADO"}


def test_direct_comparison(analysis):
    g = _group(analysis, "F1-G001")  # mobilização, vb
    assert g.comparison_basis == "PRECO_UNITARIO" and g.lowest_comparable_price == 15800 and g.lowest_price_supplier == GAMA
    assert g.max_min_diff_pct == pytest.approx((22500 - 15800) / 15800, abs=1e-6)
    g = _group(analysis, "F2-G002")  # limpeza: quantidades diferentes → divergências separadas
    kinds = {d.kind for d in g.divergences if d.origin == "computed"}
    assert {"QUANTITATIVO", "PRECO_UNITARIO", "VALOR_TOTAL"} <= kinds


def test_composition(analysis):
    g = _group(analysis, "F1-G008")  # elétrica: Beta 3.1 + 3.2
    beta = next(f for f in g.suppliers if f.supplier_name == BETA)
    assert beta.composition_total == 140000 and g.comparison_basis == "VALOR_TOTAL"
    assert g.lowest_price_supplier == BETA


def test_missing_unit_price_compares_total_with_same_qty(analysis):
    g = _group(analysis, "F1-G012")  # Gama sem preço unitário; quantidades iguais
    assert g.financial_comparability == "COMPARAVEL_DIRETAMENTE" and g.comparison_basis == "VALOR_TOTAL"


def test_no_lowest_price_without_comparability(analysis):
    for gid in ("F1-G003", "F1-G005", "F1-G009", "F1-G011", "F1-G004"):
        g = _group(analysis, gid)
        assert g.lowest_comparable_price is None and g.lowest_price_supplier is None


def test_exclusives_and_coverage(analysis):
    assert _group(analysis, "F1-G010").coverage_class == "EXCLUSIVO_DE_UM"
    assert _group(analysis, "F1-G004").coverage_class == "COBERTURA_INDETERMINADA"
    nl = [f for f in _group(analysis, "F1-G010").suppliers if f.coverage_status == "NAO_LOCALIZADO"]
    assert len(nl) == 2 and all(f.composition_total is None for f in nl)


def test_protections_against_model_errors(responses):
    r = copy.deepcopy(responses)
    f1 = r["Fase 1"]
    f1["groups"][1]["record_ids"].append("A02")  # duplicado (já está no G001)
    f1["groups"][0]["record_ids"].append("Z99")  # inexistente
    f1["groups"][0]["record_ids"].append("A01")  # agregador
    f1["groups"][0]["record_ids"].append("A21")  # registro de outra fase
    f1["groups"] = [g for g in f1["groups"] if g["group_id"] != "G010"]  # esquece C12
    f1["groups"][2]["financial_comparability"] = "COMPARAVEL_DIRETAMENTE"  # placa m² × un
    _, a = _consolidate(r)
    kinds = [x.kind for x in a.alerts]
    for t in ("DUPLA_CONTAGEM_EVITADA", "ID_INEXISTENTE_NA_FASE", "AGREGADOR_EM_GRUPO", "REGISTRO_NAO_CLASSIFICADO"):
        assert t in kinds, t
    nc = next(g for g in a.groups if any("C12" in f.original_record_ids for f in g.suppliers))
    assert nc.needs_human_review and nc.confidence_score == 0
    placa = next(g for g in a.groups if g.phase == "Fase 1" and any("A04" in f.original_record_ids for f in g.suppliers))
    assert placa.comparison_basis == "NAO_COMPARADO" and any(d.kind == "UNIDADE_MEDIDA" for d in placa.divergences)


# ---------------------------------------------------------------- Excel
def test_excel(analysis, tmp_path):
    file = build_excel(analysis, tmp_path / "comparativo_propostas.xlsx")
    assert verify_xlsx(file) == []
    wb = openpyxl.load_workbook(file, data_only=True)
    assert wb.sheetnames == ["Resumo Executivo", "Comparativo Fase 1", "Comparativo Fase 2", "Itens Exclusivos",
                             "Divergências Técnicas", "Validação Humana", "Rastreabilidade"]
    ws = wb["Comparativo Fase 1"]
    assert ws["E4"].value == ALFA and ws["A6"].value == "F1-G001"
    # G010 (SPDA, só Gama): Alfa e Beta "NÃO LOCALIZADO" com campos financeiros vazios
    row = next(r for r in range(6, 30) if ws.cell(r, 1).value == "F1-G010")
    assert ws.cell(row, 5).value == "NÃO LOCALIZADO" and ws.cell(row, 10).value is None
    assert wb["Rastreabilidade"].max_row >= 4 + 65


def test_formulas_recalculated(analysis, tmp_path):
    """Recalcula todas as fórmulas com um motor independente e compara com os valores gravados."""
    formulas = pytest.importorskip("formulas")
    import numpy as np

    file = build_excel(analysis, tmp_path / "c.xlsx")
    cache, form = openpyxl.load_workbook(file, data_only=True), openpyxl.load_workbook(file)
    sol = formulas.ExcelModel().loads(str(file)).finish().calculate()
    calc = {str(k).upper().replace("'", "").split("]")[-1]: v for k, v in sol.items() if "!" in str(k)}
    n = 0
    for ws in form.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if not (isinstance(c.value, str) and c.value.startswith("=")):
                    continue
                expected = cache[ws.title][c.coordinate].value
                if c.value.startswith("=SUBTOTAL(109,"):  # o motor não implementa SUBTOTAL: confere como SUM
                    range_ref = c.value[len("=SUBTOTAL(109,") : -1]
                    v = sum(x.value or 0 for row in ws[range_ref] for x in row if isinstance(x.value, int | float))
                else:
                    v = calc[f"{ws.title.upper()}!{c.coordinate}"].value[0][0]
                    v = v.item() if isinstance(v, np.generic) else v
                    v = None if v == "" or str(v) == "#EMPTY" else v
                expected = None if expected == "" else expected
                assert v == pytest.approx(expected, abs=1e-6) if isinstance(expected, float | int) else v == expected, f"{ws.title}!{c.coordinate}: {c.value}"
                n += 1
    assert n > 100


def test_pipeline_cli_simulated(tmp_path):
    json_file, xlsx_file = analyze(BASE, tmp_path, load_config(), simulated=SIMULATED)
    name = "BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA"
    assert xlsx_file.name == f"{name}.xlsx" and xlsx_file.exists()
    assert json_file.name == f"{name}.json" and (tmp_path / f"{name}.html").exists()
    assert json.loads(json_file.read_text(encoding="utf-8"))["phases"] == ["Fase 1", "Fase 2"]


def test_result_name():
    from smart_budget_comparator.pipeline import result_name

    assert result_name("data/base_ficticia.csv") == "BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA"
    assert result_name("Propostas Reforma Agência 123 (v2).xlsx") == "BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS_REFORMA_AGENCIA_123_V2"
    assert result_name("BASE_RESULTADO_MATCH_CONTEXTUAL_X.json") == "BASE_RESULTADO_MATCH_CONTEXTUAL_X"  # não duplica o prefixo
