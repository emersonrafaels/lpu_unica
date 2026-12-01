"""Formatos de entrada: base com ou sem preços, uma base com tudo ou várias bases separadas."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from smart_budget_comparator import providers
from smart_budget_comparator.config import load_config
from smart_budget_comparator.loader import load_input, load_inputs, inspect_input
from smart_budget_comparator.naming import inputs_name
from smart_budget_comparator.pipeline import analyze, load_analysis
from smart_budget_comparator.verification import verify_xlsx
from tests.test_parallel import FakeProvider

EX = Path(__file__).resolve().parent.parent / "data"
BASE, SIMULATED = EX / "base_ficticia.csv", EX / "respostas_simuladas.json"
# colunas das bases de exemplo (dados do usuário, em português) e os campos internos que o loader reconhece
NO_PRICE_COLUMNS = ["id", "fornecedor", "fase", "id_item", "descricao", "especificacoes_do_edital", "unidade_medida", "qtd"]
NO_PRICE_FIELDS = ["id", "supplier", "phase", "item_id", "description", "tender_specs", "unit", "qty"]


def _rows() -> list[dict[str, str]]:
    return list(csv.DictReader(BASE.read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))


def _write(file: Path, rows: list[dict[str, str]], columns: list[str]) -> Path:
    with file.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return file


def _dispositions(json_file: Path) -> dict[str, str]:
    return {t.record_id: t.disposition for t in load_analysis(json_file).traceability}


def test_input_without_prices(tmp_path):
    base = _write(tmp_path / "base_sem_precos.csv", _rows(), NO_PRICE_COLUMNS)
    info = inspect_input(base)
    assert info["has_prices"] is False and info["columns"] == NO_PRICE_FIELDS

    priced, _ = analyze(BASE, tmp_path / "priced", load_config(), simulated=SIMULATED)
    unpriced, xlsx = analyze(base, tmp_path / "unpriced", load_config(), simulated=SIMULATED)
    a = load_analysis(unpriced)
    assert a.has_prices is False and "não tem preços" in a.limitations[0]
    assert all(g.comparison_basis == "NAO_COMPARADO" and g.lowest_comparable_price is None for g in a.groups)
    # categorias e subtotais continuam fora da comparação (detectados pela quantidade, sem preço)
    assert _dispositions(unpriced) == _dispositions(priced)
    assert not [al for al in a.alerts if al.kind == "AGREGADOR_EM_GRUPO"]
    # ausência de preço não manda grupos para validação humana
    assert not any("Valores ausentes" in m or "Preço unitário não informado" in m for g in a.groups for m in g.human_review_reasons)
    assert not verify_xlsx(xlsx)
    assert xlsx.with_suffix(".html").exists()


def test_separate_inputs_per_supplier(tmp_path):
    rows = _rows()
    file_list = []
    for supplier in dict.fromkeys(l["fornecedor"] for l in rows):
        name = "proposta_" + supplier.split()[1].lower() + ".csv"
        file_list.append(_write(tmp_path / name, [l for l in rows if l["fornecedor"] == supplier], list(rows[0])))
    single, _ = analyze(BASE, tmp_path / "single", load_config(), simulated=SIMULATED)
    sep, xlsx = analyze(file_list, tmp_path / "sep", load_config(), simulated=SIMULATED)
    a, b = load_analysis(single), load_analysis(sep)
    assert len(b.groups) == len(a.groups) and b.suppliers == a.suppliers
    assert [(t.supplier, t.grouped_value) for t in b.totals] == [(t.supplier, t.grouped_value) for t in a.totals]
    assert b.result_name == "BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTA" and xlsx.name == "BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTA.xlsx"
    assert b.source_files == [p.name for p in file_list] and " + " in b.source_input
    assert {t.source_file for t in b.traceability} == {p.name for p in file_list}
    assert not verify_xlsx(xlsx)


def test_inputs_without_supplier_column_and_repeated_ids(tmp_path):
    """Uma base por fornecedor, sem a coluna fornecedor e com ids que se repetem entre os arquivos (1, 2, 3...)."""
    rows = _rows()
    file_list = []
    for supplier in dict.fromkeys(l["fornecedor"] for l in rows):
        of_supplier = [dict(l, id=str(i)) for i, l in enumerate((l for l in rows if l["fornecedor"] == supplier), start=1)]
        file_list.append(_write(tmp_path / f"{supplier.split()[1]}.csv", of_supplier, [c for c in NO_PRICE_COLUMNS if c != "fornecedor"]))
    regs = load_inputs(file_list)
    assert len({r.id for r in regs}) == len(regs) == len(rows)  # ids únicos depois de juntar
    assert {r.supplier for r in regs} == {"Alfa", "Beta", "Gama"}  # nome do arquivo
    assert all(r.id.startswith(("B1-", "B2-", "B3-")) for r in regs)

    providers.set_instance("fake", FakeProvider(delay=0))
    try:
        file, xlsx = analyze(file_list, tmp_path / "output", load_config("fake:test"), name="Reforma Agência 12")
    finally:
        providers.clear_instances()
    a = load_analysis(file)
    assert a.result_name == "BASE_RESULTADO_MATCH_CONTEXTUAL_REFORMA_AGENCIA_12" and a.has_prices is False
    assert sorted(a.suppliers) == ["Alfa", "Beta", "Gama"]
    assert not verify_xlsx(xlsx)
    assert json.loads((tmp_path / "output" / "progress.json").read_text(encoding="utf-8"))["status"] == "done"


def test_without_phase_column_and_mixed_input(tmp_path):
    rows = [l for l in _rows() if l["fase"] == "Fase 1"]
    base = _write(tmp_path / "f1.csv", rows, [c for c in NO_PRICE_COLUMNS if c != "fase"] + ["valor_unitario", "valor_total"])
    assert {r.phase for r in load_input(base)} == {"Fase única"}
    # base mista: um fornecedor com preços e outro sem
    alfa = _write(tmp_path / "alfa.csv", [l for l in rows if "Alfa" in l["fornecedor"]], list(_rows()[0]))
    beta = _write(tmp_path / "beta.csv", [l for l in rows if "Beta" in l["fornecedor"]], NO_PRICE_COLUMNS)
    regs = load_inputs([alfa, beta])
    aggr = {f: sum(r.aggregator for r in regs if r.supplier == f) for f in {r.supplier for r in regs}}
    assert len(aggr) == 2
    assert all(n > 0 for n in aggr.values())  # categorias detectadas nos dois (por valor e por quantidade)


def test_name_of_multiple_inputs():
    assert inputs_name(["data/propostas_alfa.xlsx", "data/propostas_beta.csv"]) == "PROPOSTAS"
    assert inputs_name(["alfa.xlsx", "beta.xlsx", "gama.xlsx"]) == "ALFA_E_MAIS_2"
    assert inputs_name(["Orçamento Reforma.xlsx"]) == "ORCAMENTO_REFORMA"
