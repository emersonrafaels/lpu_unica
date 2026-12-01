"""Testes do pipeline com a base fictícia e respostas simuladas do modelo (sem chamadas de API)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import openpyxl
import pytest

from comparador_inteligente.config import carregar_config
from comparador_inteligente.consolidar import Consolidador, normalizar_unidade
from comparador_inteligente.excel import gerar_excel
from comparador_inteligente.loader import carregar_base, detectar_decimal_virgula, fases, fornecedores, para_numero
from comparador_inteligente.pipeline import analisar
from comparador_inteligente.schemas import ResultadoFaseLLM
from comparador_inteligente.verificacao import verificar_xlsx

EX = Path(__file__).resolve().parent.parent / "exemplos"
BASE, SIMULADO = EX / "base_ficticia.csv", EX / "respostas_simuladas.json"
ALFA, BETA, GAMA = "Construtora Alfa (fictícia)", "Engenharia Beta (fictícia)", "Obras Gama (fictícia)"


def _consolidar(respostas: dict):
    regs = carregar_base(BASE)
    cons = Consolidador(regs, fornecedores(regs), fases(regs), 80)
    for f in fases(regs):
        cons.fase(f, ResultadoFaseLLM.model_validate(respostas[f]))
    return regs, cons.resultado(BASE.name, "teste")


@pytest.fixture(scope="module")
def respostas() -> dict:
    return json.loads(SIMULADO.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def analise(respostas):
    return _consolidar(respostas)[1]


def _grupo(analise, gid):
    return next(g for g in analise.grupos if g.id_grupo_comparacao == gid)


# ---------------------------------------------------------------- leitura
def test_numeros_formato_brasileiro():
    assert para_numero("1.234,56") == 1234.56
    assert para_numero("R$ 1.250,00") == 1250.0
    assert para_numero("1.250") == 1250.0  # milhar no padrão brasileiro
    assert para_numero("1234.56", decimal_virgula=False) == 1234.56
    assert para_numero("") is None and para_numero("-") is None and para_numero(None) is None
    assert detectar_decimal_virgula(["1.250", "6,50"]) is True
    assert detectar_decimal_virgula(["1250.50", "6.5"]) is False


def test_carga_e_hierarquia():
    regs = {r.id: r for r in carregar_base(BASE)}
    assert len(regs) == 65
    assert regs["A24"].qtd == 1200 and regs["C23"].qtd == 1250
    assert regs["C15"].valor_unitario is None and regs["C15"].valor_total == 28380  # vazio não vira zero
    assert regs["A01"].agregador and regs["A20"].agregador  # A20 sem valor próprio, mas com filhos valorados
    assert not regs["A02"].agregador and regs["A02"].pai == "A01"
    assert regs["A02"].contexto == ["1 PRELIMINARES, CANTEIRO E ADMINISTRAÇÃO"]
    assert not regs["A14"].agregador  # linha de total sem id_item


def test_unidades():
    assert normalizar_unidade("m²") == normalizar_unidade("M2") == "m2"
    assert normalizar_unidade("Vb") == normalizar_unidade("verba") == "vb"
    assert normalizar_unidade("m") != normalizar_unidade("m²")


# ---------------------------------------------------------------- consolidação
def test_cada_registro_em_um_lugar(analise):
    ids = [rid for g in analise.grupos for f in g.fornecedores for rid in f.ids_registros_originais]
    assert len(ids) == len(set(ids))
    assert len(analise.rastreabilidade) == 65
    situacoes = {t.id_registro: t.situacao for t in analise.rastreabilidade}
    assert situacoes["A01"] == "AGREGADOR_HIERARQUICO" and situacoes["A14"] == "EXCLUIDO" and situacoes["B16"] == "EXCLUIDO"


def test_fases_segregadas(analise):
    fase_de = {t.id_registro: t.fase for t in analise.rastreabilidade}
    for g in analise.grupos:
        assert {fase_de[r] for f in g.fornecedores for r in f.ids_registros_originais} == {g.fase}


def test_conciliacao(analise):
    tot = {(t.fase, t.fornecedor): t for t in analise.totais}
    assert tot[("Fase 1", ALFA)].valor_agrupado == 360995 == tot[("Fase 1", ALFA)].total_declarado
    assert tot[("Fase 1", GAMA)].diferenca_total_declarado == 0
    assert tot[("Fase 1", BETA)].diferenca_total_declarado == 540  # subtotal "4 ACABAMENTOS" digitado errado na base
    assert tot[("Fase 2", ALFA)].total_declarado is None  # sem linha de total nem valores nas categorias
    tipos = {a.tipo for a in analise.alertas}
    assert tipos == {"DIVERGENCIA_HIERARQUIA", "DIVERGENCIA_TOTAL_DECLARADO"}


def test_comparacao_direta(analise):
    g = _grupo(analise, "F1-G001")  # mobilização, vb
    assert g.base_comparacao == "PRECO_UNITARIO" and g.menor_preco_comparavel == 15800 and g.fornecedor_menor_preco == GAMA
    assert g.diferenca_percentual_maior_menor == pytest.approx((22500 - 15800) / 15800, abs=1e-6)
    g = _grupo(analise, "F2-G002")  # limpeza: quantidades diferentes → divergências separadas
    tipos = {d.tipo for d in g.divergencias_identificadas if d.origem == "calculo"}
    assert {"QUANTITATIVO", "PRECO_UNITARIO", "VALOR_TOTAL"} <= tipos


def test_composicao(analise):
    g = _grupo(analise, "F1-G008")  # elétrica: Beta 3.1 + 3.2
    beta = next(f for f in g.fornecedores if f.nome_fornecedor == BETA)
    assert beta.valor_total_composicao == 140000 and g.base_comparacao == "VALOR_TOTAL"
    assert g.fornecedor_menor_preco == BETA


def test_sem_preco_unitario_compara_total_com_mesma_quantidade(analise):
    g = _grupo(analise, "F1-G012")  # Gama sem preço unitário; quantidades iguais
    assert g.comparabilidade_financeira == "COMPARAVEL_DIRETAMENTE" and g.base_comparacao == "VALOR_TOTAL"


def test_nao_aponta_menor_preco_sem_comparabilidade(analise):
    for gid in ("F1-G003", "F1-G005", "F1-G009", "F1-G011", "F1-G004"):
        g = _grupo(analise, gid)
        assert g.menor_preco_comparavel is None and g.fornecedor_menor_preco is None


def test_exclusivos_e_cobertura(analise):
    assert _grupo(analise, "F1-G010").classificacao_cobertura == "EXCLUSIVO_DE_UM"
    assert _grupo(analise, "F1-G004").classificacao_cobertura == "COBERTURA_INDETERMINADA"
    nl = [f for f in _grupo(analise, "F1-G010").fornecedores if f.status_cobertura == "NAO_LOCALIZADO"]
    assert len(nl) == 2 and all(f.valor_total_composicao is None for f in nl)


def test_protecoes_contra_erros_do_modelo(respostas):
    r = copy.deepcopy(respostas)
    f1 = r["Fase 1"]
    f1["grupos"][1]["ids_registros"].append("A02")  # duplicado (já está no G001)
    f1["grupos"][0]["ids_registros"].append("Z99")  # inexistente
    f1["grupos"][0]["ids_registros"].append("A01")  # agregador
    f1["grupos"][0]["ids_registros"].append("A21")  # registro de outra fase
    f1["grupos"] = [g for g in f1["grupos"] if g["id_grupo"] != "G010"]  # esquece C12
    f1["grupos"][2]["comparabilidade_financeira"] = "COMPARAVEL_DIRETAMENTE"  # placa m² × un
    _, a = _consolidar(r)
    tipos = [x.tipo for x in a.alertas]
    for t in ("DUPLA_CONTAGEM_EVITADA", "ID_INEXISTENTE_NA_FASE", "AGREGADOR_EM_GRUPO", "REGISTRO_NAO_CLASSIFICADO"):
        assert t in tipos, t
    nc = next(g for g in a.grupos if any("C12" in f.ids_registros_originais for f in g.fornecedores))
    assert nc.requer_validacao_humana and nc.score_confianca == 0
    placa = next(g for g in a.grupos if g.fase == "Fase 1" and any("A04" in f.ids_registros_originais for f in g.fornecedores))
    assert placa.base_comparacao == "NAO_COMPARADO" and any(d.tipo == "UNIDADE_MEDIDA" for d in placa.divergencias_identificadas)


# ---------------------------------------------------------------- Excel
def test_excel(analise, tmp_path):
    arq = gerar_excel(analise, tmp_path / "comparativo_propostas.xlsx")
    assert verificar_xlsx(arq) == []
    wb = openpyxl.load_workbook(arq, data_only=True)
    assert wb.sheetnames == ["Resumo Executivo", "Comparativo Fase 1", "Comparativo Fase 2", "Itens Exclusivos",
                             "Divergências Técnicas", "Validação Humana", "Rastreabilidade"]
    ws = wb["Comparativo Fase 1"]
    assert ws["E4"].value == ALFA and ws["A6"].value == "F1-G001"
    # G010 (SPDA, só Gama): Alfa e Beta "NÃO LOCALIZADO" com campos financeiros vazios
    linha = next(r for r in range(6, 30) if ws.cell(r, 1).value == "F1-G010")
    assert ws.cell(linha, 5).value == "NÃO LOCALIZADO" and ws.cell(linha, 10).value is None
    assert wb["Rastreabilidade"].max_row >= 4 + 65


def test_formulas_recalculadas(analise, tmp_path):
    """Recalcula todas as fórmulas com um motor independente e compara com os valores gravados."""
    formulas = pytest.importorskip("formulas")
    import numpy as np

    arq = gerar_excel(analise, tmp_path / "c.xlsx")
    cache, form = openpyxl.load_workbook(arq, data_only=True), openpyxl.load_workbook(arq)
    sol = formulas.ExcelModel().loads(str(arq)).finish().calculate()
    calc = {str(k).upper().replace("'", "").split("]")[-1]: v for k, v in sol.items() if "!" in str(k)}
    n = 0
    for ws in form.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if not (isinstance(c.value, str) and c.value.startswith("=")):
                    continue
                esperado = cache[ws.title][c.coordinate].value
                if c.value.startswith("=SUBTOTAL(109,"):  # o motor não implementa SUBTOTAL: confere como SUM
                    faixa = c.value[len("=SUBTOTAL(109,") : -1]
                    v = sum(x.value or 0 for linha in ws[faixa] for x in linha if isinstance(x.value, int | float))
                else:
                    v = calc[f"{ws.title.upper()}!{c.coordinate}"].value[0][0]
                    v = v.item() if isinstance(v, np.generic) else v
                    v = None if v == "" or str(v) == "#EMPTY" else v
                esperado = None if esperado == "" else esperado
                assert v == pytest.approx(esperado, abs=1e-6) if isinstance(esperado, float | int) else v == esperado, f"{ws.title}!{c.coordinate}: {c.value}"
                n += 1
    assert n > 100


def test_pipeline_cli_simulado(tmp_path):
    arq_json, arq_xlsx = analisar(BASE, tmp_path, carregar_config(), simulado=SIMULADO)
    nome = "BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA"
    assert arq_xlsx.name == f"{nome}.xlsx" and arq_xlsx.exists()
    assert arq_json.name == f"{nome}.json" and (tmp_path / f"{nome}.html").exists()
    assert json.loads(arq_json.read_text(encoding="utf-8"))["fases"] == ["Fase 1", "Fase 2"]


def test_nome_resultado():
    from comparador_inteligente.pipeline import nome_resultado

    assert nome_resultado("dados/base_ficticia.csv") == "BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA"
    assert nome_resultado("Propostas Reforma Agência 123 (v2).xlsx") == "BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS_REFORMA_AGENCIA_123_V2"
    assert nome_resultado("BASE_RESULTADO_MATCH_CONTEXTUAL_X.json") == "BASE_RESULTADO_MATCH_CONTEXTUAL_X"  # não duplica o prefixo
