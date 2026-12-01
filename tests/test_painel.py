"""Painel web: API, execução em segundo plano com acompanhamento ao vivo, interrupção/retomada e exportações."""

from __future__ import annotations

import base64
import time

import pytest
from fastapi.testclient import TestClient

from comparador_inteligente import providers
from comparador_inteligente.painel import app as painel_app
from tests.test_paralelo import Falso

BASE = "exemplos/base_ficticia.csv"
NOME = "BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA"
SIMULADO = "exemplos/respostas_simuladas.json"


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(painel_app, "DIR_SAIDA", tmp_path / "saida")
    monkeypatch.setattr(painel_app, "DIR_DADOS", tmp_path / "dados")
    yield TestClient(painel_app.create_app(web_dist=None, aquecer=False))
    providers.clear_instances()


def _esperar(c: TestClient, id_: str, limite: float = 60) -> dict:
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        ex = c.get(f"/api/execucoes/{id_}").json()
        if ex["status"] != "executando":
            return ex
        time.sleep(0.1)
    raise AssertionError("execução não terminou")


def test_config_e_bases(cliente):
    cfg = cliente.get("/api/config").json()
    assert cfg["modelo"] and {p["nome"] for p in cfg["provedores"]} >= {"anthropic", "iara"}
    iara = next(p for p in cfg["provedores"] if p["nome"] == "iara")
    assert "claude-opus-5-5" in iara["modelos"]
    bases = cliente.get("/api/bases").json()
    assert BASE in [b["caminho"] for b in bases["bases"]] and SIMULADO in [s["caminho"] for s in bases["simulados"]]


def test_execucao_simulada_resultado_e_exportacoes(cliente):
    ex = cliente.post("/api/execucoes", json={"base": BASE, "simulado": SIMULADO}).json()
    ex = _esperar(cliente, ex["id"])
    assert ex["status"] == "concluida", ex["erro"]
    assert ex["progresso"]["etapa"] == "concluída" and ex["progresso"]["registros"] == 65
    assert any("concluído" in l["msg"] for l in ex["logs"])

    lista = cliente.get("/api/resultados").json()
    assert [r["id"] for r in lista] == [NOME]
    r = cliente.get(f"/api/resultados/{NOME}").json()
    geral = r["resumo"]["geral"]
    assert geral["grupos"] == len(r["grupos"]) and geral["registros"] == 65
    assert geral["excedente_total"] == pytest.approx(sum(o["excedente"] for o in r["resumo"]["oportunidades"]))
    forn = r["resumo"]["por_fase"][0]["fornecedores"]
    assert len(forn) == 3 and all(f["valor_analisado"] > 0 for f in forn)

    html = cliente.get(f"/api/resultados/{NOME}/arquivo/html")
    assert html.status_code == 200 and "attachment" in html.headers["content-disposition"]
    assert f'filename="{NOME}.html"' in html.headers["content-disposition"]
    assert "Construtora Alfa" in html.text and "Maiores oportunidades" in html.text
    xlsx = cliente.get(f"/api/resultados/{NOME}/arquivo/excel")
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK" and f"{NOME}.xlsx" in xlsx.headers["content-disposition"]
    assert "inline" in cliente.get(f"/api/resultados/{NOME}/arquivo/html?baixar=false").headers["content-disposition"]


def test_acompanha_chamadas_interrompe_e_retoma(cliente):
    falso = Falso(atraso=0.4)
    providers.set_instance("falso", falso)
    corpo = {"base": BASE, "modelo": "falso:teste", "paralelizar_acima": 10, "max_paralelo": 1}
    ex = cliente.post("/api/execucoes", json=corpo).json()
    assert cliente.post("/api/execucoes", json=corpo).status_code == 409  # uma execução por vez
    time.sleep(0.6)
    vivo = cliente.get(f"/api/execucoes/{ex['id']}").json()
    assert vivo["status"] == "executando" and vivo["progresso"]["chamadas"]  # linha do tempo já tem chamadas
    cliente.post(f"/api/execucoes/{ex['id']}/interromper")
    ex = _esperar(cliente, ex["id"])
    assert ex["status"] == "interrompida"
    status = {c["status"] for c in ex["progresso"]["chamadas"]}
    assert "concluida" in status and "interrompida" in status
    feitas = len(falso.chamadas)

    ex2 = _esperar(cliente, cliente.post("/api/execucoes", json=corpo).json()["id"])
    assert ex2["status"] == "concluida", ex2["erro"]
    assert ex2["progresso"]["chamadas_cache"] >= feitas  # o que concluiu antes veio do checkpoint
    assert {c["status"] for c in ex2["progresso"]["chamadas"]} <= {"concluida", "checkpoint"}
    assert all(c.get("inicio_s") is not None for c in ex2["progresso"]["chamadas"])


def test_upload_e_caminhos_protegidos(cliente):
    conteudo = (painel_app.ROOT / BASE).read_bytes()
    r = cliente.post("/api/bases/upload", json={"nome": "../minha base.csv", "conteudo_base64": base64.b64encode(conteudo).decode()})
    assert r.status_code == 200 and r.json()["nome"] == "minha base.csv"
    assert cliente.post("/api/bases/upload", json={"nome": "x.exe", "conteudo_base64": "AA=="}).status_code == 400
    assert cliente.post("/api/execucoes", json={"base": "../config/.secrets.toml"}).status_code == 404
    assert cliente.get("/api/resultados/..%2Fconfig/arquivo/json").status_code in (400, 404)


def test_varias_bases_sem_precos_pelo_painel(cliente, tmp_path, monkeypatch):
    """Envia 3 bases (uma por fornecedor, sem preços), confere o aviso da base, o nome do resultado e a execução."""
    import csv

    linhas = list(csv.DictReader((painel_app.ROOT / BASE).read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))
    colunas = ["id", "fornecedor", "fase", "id_item", "descricao", "especificacoes_do_edital", "unidade_medida", "qtd"]
    enviados = []
    for forn in dict.fromkeys(l["fornecedor"] for l in linhas):
        texto = ";".join(colunas) + "\n" + "\n".join(";".join(l[c] for c in colunas) for l in linhas if l["fornecedor"] == forn)
        r = cliente.post("/api/bases/upload", json={"nome": f"orcamento_{forn.split()[1].lower()}.csv",
                                                    "conteudo_base64": base64.b64encode(texto.encode()).decode()})
        enviados.append(r.json()["caminho"])
    info = cliente.get("/api/bases/info", params={"caminho": enviados[0]}).json()
    assert info["tem_precos"] is False and len(info["fornecedores"]) == 1
    assert cliente.get("/api/nome-resultado", params={"bases": enviados}).json()["nome"] == "BASE_RESULTADO_MATCH_CONTEXTUAL_ORCAMENTO"
    nome = cliente.get("/api/nome-resultado", params={"bases": enviados, "nome": "Reforma Sé"}).json()["nome"]
    assert nome == "BASE_RESULTADO_MATCH_CONTEXTUAL_REFORMA_SE"

    ex = cliente.post("/api/execucoes", json={"bases": enviados, "simulado": SIMULADO, "nome": "Reforma Sé"}).json()
    ex = _esperar(cliente, ex["id"])
    assert ex["status"] == "concluida", ex["erro"]
    assert ex["resultado_id"] == nome and len(ex["bases"]) == 3
    r = cliente.get(f"/api/resultados/{nome}").json()
    assert r["resumo"]["possui_precos"] is False and len(r["resumo"]["arquivos_origem"]) == 3
    assert all(not f["tem_precos"] for pf in r["resumo"]["por_fase"] for f in pf["fornecedores"])
    assert f'filename="{nome}.xlsx"' in cliente.get(f"/api/resultados/{nome}/arquivo/excel").headers["content-disposition"]
