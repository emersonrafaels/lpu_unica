"""Formatos de entrada: base com ou sem preços, uma base com tudo ou várias bases separadas."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from comparador_inteligente import providers
from comparador_inteligente.config import carregar_config
from comparador_inteligente.loader import carregar_base, carregar_bases, inspecionar
from comparador_inteligente.nomes import nome_bases
from comparador_inteligente.pipeline import analisar, carregar_analise
from comparador_inteligente.verificacao import verificar_xlsx
from tests.test_paralelo import Falso

EX = Path(__file__).resolve().parent.parent / "exemplos"
BASE, SIMULADO = EX / "base_ficticia.csv", EX / "respostas_simuladas.json"
SEM_PRECO = ["id", "fornecedor", "fase", "id_item", "descricao", "especificacoes_do_edital", "unidade_medida", "qtd"]


def _linhas() -> list[dict[str, str]]:
    return list(csv.DictReader(BASE.read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))


def _gravar(arq: Path, linhas: list[dict[str, str]], colunas: list[str]) -> Path:
    with arq.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=colunas, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(linhas)
    return arq


def _situacoes(arq_json: Path) -> dict[str, str]:
    return {t.id_registro: t.situacao for t in carregar_analise(arq_json).rastreabilidade}


def test_base_sem_precos(tmp_path):
    base = _gravar(tmp_path / "base_sem_precos.csv", _linhas(), SEM_PRECO)
    info = inspecionar(base)
    assert info["tem_precos"] is False and info["colunas"] == SEM_PRECO

    com, _ = analisar(BASE, tmp_path / "com", carregar_config(), simulado=SIMULADO)
    sem, xlsx = analisar(base, tmp_path / "sem", carregar_config(), simulado=SIMULADO)
    a = carregar_analise(sem)
    assert a.possui_precos is False and "não tem preços" in a.limitacoes[0]
    assert all(g.base_comparacao == "NAO_COMPARADO" and g.menor_preco_comparavel is None for g in a.grupos)
    # categorias e subtotais continuam fora da comparação (detectados pela quantidade, sem preço)
    assert _situacoes(sem) == _situacoes(com)
    assert not [al for al in a.alertas if al.tipo == "AGREGADOR_EM_GRUPO"]
    # ausência de preço não manda grupos para validação humana
    assert not any("Valores ausentes" in m or "Preço unitário não informado" in m for g in a.grupos for m in g.motivos_validacao_humana)
    assert not verificar_xlsx(xlsx)
    assert xlsx.with_suffix(".html").exists()


def test_bases_separadas_por_fornecedor(tmp_path):
    linhas = _linhas()
    arquivos = []
    for forn in dict.fromkeys(l["fornecedor"] for l in linhas):
        nome = "proposta_" + forn.split()[1].lower() + ".csv"
        arquivos.append(_gravar(tmp_path / nome, [l for l in linhas if l["fornecedor"] == forn], list(linhas[0])))
    unica, _ = analisar(BASE, tmp_path / "unica", carregar_config(), simulado=SIMULADO)
    sep, xlsx = analisar(arquivos, tmp_path / "sep", carregar_config(), simulado=SIMULADO)
    a, b = carregar_analise(unica), carregar_analise(sep)
    assert len(b.grupos) == len(a.grupos) and b.fornecedores == a.fornecedores
    assert [(t.fornecedor, t.valor_agrupado) for t in b.totais] == [(t.fornecedor, t.valor_agrupado) for t in a.totais]
    assert b.nome_resultado == "BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTA" and xlsx.name == "BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTA.xlsx"
    assert b.arquivos_origem == [p.name for p in arquivos] and " + " in b.base_origem
    assert {t.arquivo_origem for t in b.rastreabilidade} == {p.name for p in arquivos}
    assert not verificar_xlsx(xlsx)


def test_bases_sem_coluna_fornecedor_e_ids_repetidos(tmp_path):
    """Uma base por fornecedor, sem a coluna fornecedor e com ids que se repetem entre os arquivos (1, 2, 3...)."""
    linhas = _linhas()
    arquivos = []
    for forn in dict.fromkeys(l["fornecedor"] for l in linhas):
        do_forn = [dict(l, id=str(i)) for i, l in enumerate((l for l in linhas if l["fornecedor"] == forn), start=1)]
        arquivos.append(_gravar(tmp_path / f"{forn.split()[1]}.csv", do_forn, [c for c in SEM_PRECO if c != "fornecedor"]))
    regs = carregar_bases(arquivos)
    assert len({r.id for r in regs}) == len(regs) == len(linhas)  # ids únicos depois de juntar
    assert {r.fornecedor for r in regs} == {"Alfa", "Beta", "Gama"}  # nome do arquivo
    assert all(r.id.startswith(("B1-", "B2-", "B3-")) for r in regs)

    providers.set_instance("falso", Falso(atraso=0))
    try:
        arq, xlsx = analisar(arquivos, tmp_path / "saida", carregar_config("falso:teste"), nome="Reforma Agência 12")
    finally:
        providers.clear_instances()
    a = carregar_analise(arq)
    assert a.nome_resultado == "BASE_RESULTADO_MATCH_CONTEXTUAL_REFORMA_AGENCIA_12" and a.possui_precos is False
    assert sorted(a.fornecedores) == ["Alfa", "Beta", "Gama"]
    assert not verificar_xlsx(xlsx)
    assert json.loads((tmp_path / "saida" / "progresso.json").read_text(encoding="utf-8"))["status"] == "concluida"


def test_sem_coluna_fase_e_base_mista(tmp_path):
    linhas = [l for l in _linhas() if l["fase"] == "Fase 1"]
    base = _gravar(tmp_path / "f1.csv", linhas, [c for c in SEM_PRECO if c != "fase"] + ["valor_unitario", "valor_total"])
    assert {r.fase for r in carregar_base(base)} == {"Fase única"}
    # base mista: um fornecedor com preços e outro sem
    alfa = _gravar(tmp_path / "alfa.csv", [l for l in linhas if "Alfa" in l["fornecedor"]], list(_linhas()[0]))
    beta = _gravar(tmp_path / "beta.csv", [l for l in linhas if "Beta" in l["fornecedor"]], SEM_PRECO)
    regs = carregar_bases([alfa, beta])
    agreg = {f: sum(r.agregador for r in regs if r.fornecedor == f) for f in {r.fornecedor for r in regs}}
    assert len(agreg) == 2
    assert all(n > 0 for n in agreg.values())  # categorias detectadas nos dois (por valor e por quantidade)


def test_nome_de_varias_bases():
    assert nome_bases(["dados/propostas_alfa.xlsx", "dados/propostas_beta.csv"]) == "PROPOSTAS"
    assert nome_bases(["alfa.xlsx", "beta.xlsx", "gama.xlsx"]) == "ALFA_E_MAIS_2"
    assert nome_bases(["Orçamento Reforma.xlsx"]) == "ORCAMENTO_REFORMA"
