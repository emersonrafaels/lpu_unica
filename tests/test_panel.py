"""Painel web: API, execução em segundo plano com acompanhamento ao vivo, interrupção/retomada e exportações."""

from __future__ import annotations

import base64
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from smart_budget_comparator import providers
from smart_budget_comparator.panel import app as panel_app
from tests.test_parallel import FakeProvider

RESULT_NAME = "BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA"
SAMPLES = ("base_ficticia.csv", "respostas_simuladas.json")
# caminhos das bases como a API os devolve; definidos pela fixture (data/ isolado numa pasta temporária)
BASE = SIMULATED = ""


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Painel com data/ e output/ temporários (uploads e resultados não tocam nas pastas reais), com os exemplos fictícios."""
    data = (tmp_path / "data").resolve()
    data.mkdir()
    for name in SAMPLES:
        shutil.copy(panel_app.ROOT / "data" / name, data / name)
    monkeypatch.setattr(panel_app, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(panel_app, "DATA_DIR", data)
    monkeypatch.setitem(globals(), "BASE", (data / SAMPLES[0]).as_posix())
    monkeypatch.setitem(globals(), "SIMULATED", (data / SAMPLES[1]).as_posix())
    yield TestClient(panel_app.create_app(web_dist=None, warm_up=False))
    providers.clear_instances()


def _wait(c: TestClient, id_: str, limit: float = 60) -> dict:
    end = time.monotonic() + limit
    while time.monotonic() < end:
        ex = c.get(f"/api/runs/{id_}").json()
        if ex["status"] != "running":
            return ex
        time.sleep(0.1)
    raise AssertionError("execução não terminou")


def test_config_and_inputs(client):
    cfg = client.get("/api/config").json()
    assert cfg["model"] and {p["name"] for p in cfg["provider_list"]} >= {"anthropic", "iara"}
    iara = next(p for p in cfg["provider_list"] if p["name"] == "iara")
    assert "claude-opus-5-5" in iara["models"]
    bases = client.get("/api/bases").json()
    assert BASE in [b["path"] for b in bases["bases"]] and SIMULATED in [s["path"] for s in bases["simulated"]]


def test_simulated_run_result_and_exports(client):
    ex = client.post("/api/runs", json={"base": BASE, "simulated": SIMULATED}).json()
    ex = _wait(client, ex["id"])
    assert ex["status"] == "done", ex["error"]
    assert ex["progress"]["stage"] == "concluída" and ex["progress"]["records"] == 65
    assert any("concluído" in l["msg"] for l in ex["logs"])

    path_list = client.get("/api/results").json()
    assert [r["id"] for r in path_list] == [RESULT_NAME]
    r = client.get(f"/api/results/{RESULT_NAME}").json()
    overall = r["summary"]["overall"]
    assert overall["groups"] == len(r["groups"]) and overall["records"] == 65
    assert overall["total_excess"] == pytest.approx(sum(o["excess"] for o in r["summary"]["opportunities"]))
    supplier = r["summary"]["per_phase"][0]["suppliers"]
    assert len(supplier) == 3 and all(f["analyzed_value"] > 0 for f in supplier)

    html = client.get(f"/api/results/{RESULT_NAME}/file/html")
    assert html.status_code == 200 and "attachment" in html.headers["content-disposition"]
    assert f'filename="{RESULT_NAME}.html"' in html.headers["content-disposition"]
    assert "Construtora Alfa" in html.text and "Maiores oportunidades" in html.text
    xlsx = client.get(f"/api/results/{RESULT_NAME}/file/excel")
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK" and f"{RESULT_NAME}.xlsx" in xlsx.headers["content-disposition"]
    assert "inline" in client.get(f"/api/results/{RESULT_NAME}/file/html?as_download=false").headers["content-disposition"]

    # nome do case: sem nome o título não tem "Case"; ao definir, vai para o resumo e para o HTML
    assert r["summary"]["case_name"] == "" and "Case Esther Towers" not in html.text
    put = client.put(f"/api/results/{RESULT_NAME}/case", json={"case_name": "  Esther Towers  "})
    assert put.status_code == 200 and put.json()["case_name"] == "Esther Towers"
    assert client.get(f"/api/results/{RESULT_NAME}").json()["summary"]["case_name"] == "Esther Towers"
    assert "Case Esther Towers" in client.get(f"/api/results/{RESULT_NAME}/file/html").text


def test_tracks_calls_stops_and_resumes(client):
    fake = FakeProvider(delay=0.4)
    providers.set_instance("fake", fake)
    body_text = {"base": BASE, "model": "fake:test", "split_above": 10, "max_parallel": 1}
    ex = client.post("/api/runs", json=body_text).json()
    assert client.post("/api/runs", json=body_text).status_code == 409  # uma execução por vez
    time.sleep(0.6)
    alive = client.get(f"/api/runs/{ex['id']}").json()
    assert alive["status"] == "running" and alive["progress"]["calls"]  # linha do tempo já tem chamadas
    client.post(f"/api/runs/{ex['id']}/stop")
    ex = _wait(client, ex["id"])
    assert ex["status"] == "interrupted"
    status = {c["status"] for c in ex["progress"]["calls"]}
    assert "done" in status and "interrupted" in status
    done_calls = len(fake.calls)

    ex2 = _wait(client, client.post("/api/runs", json=body_text).json()["id"])
    assert ex2["status"] == "done", ex2["error"]
    assert ex2["progress"]["cache_calls"] >= done_calls  # o que concluiu antes veio do checkpoint
    assert {c["status"] for c in ex2["progress"]["calls"]} <= {"done", "checkpoint"}
    assert all(c.get("start_s") is not None for c in ex2["progress"]["calls"])


def test_upload_and_protected_paths(client):
    content = (panel_app.ROOT / BASE).read_bytes()
    r = client.post("/api/bases/upload", json={"name": "../minha base.csv", "content_base64": base64.b64encode(content).decode()})
    assert r.status_code == 200 and r.json()["name"] == "minha base.csv"
    assert client.post("/api/bases/upload", json={"name": "x.exe", "content_base64": "AA=="}).status_code == 400
    assert client.post("/api/runs", json={"base": "../config/.secrets.toml"}).status_code == 404
    assert client.get("/api/results/..%2Fconfig/file/json").status_code in (400, 404)


def test_multiple_unpriced_inputs_through_panel(client, tmp_path, monkeypatch):
    """Envia 3 bases (uma por fornecedor, sem preços), confere o aviso da base, o nome do resultado e a execução."""
    import csv

    rows = list(csv.DictReader((panel_app.ROOT / BASE).read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))
    columns = ["id", "fornecedor", "fase", "id_item", "descricao", "especificacoes_do_edital", "unidade_medida", "qtd"]
    uploaded = []
    for supplier in dict.fromkeys(l["fornecedor"] for l in rows):
        text = ";".join(columns) + "\n" + "\n".join(";".join(l[c] for c in columns) for l in rows if l["fornecedor"] == supplier)
        r = client.post("/api/bases/upload", json={"name": f"orcamento_{supplier.split()[1].lower()}.csv",
                                                    "content_base64": base64.b64encode(text.encode()).decode()})
        uploaded.append(r.json()["path"])
    info = client.get("/api/bases/info", params={"path": uploaded[0]}).json()
    assert info["has_prices"] is False and len(info["suppliers"]) == 1
    assert client.get("/api/result-name", params={"bases": uploaded}).json()["name"] == "BASE_RESULTADO_MATCH_CONTEXTUAL_ORCAMENTO"
    name = client.get("/api/result-name", params={"bases": uploaded, "name": "Reforma Sé"}).json()["name"]
    assert name == "BASE_RESULTADO_MATCH_CONTEXTUAL_REFORMA_SE"

    ex = client.post("/api/runs", json={"bases": uploaded, "simulated": SIMULATED, "name": "Reforma Sé"}).json()
    ex = _wait(client, ex["id"])
    assert ex["status"] == "done", ex["error"]
    assert ex["result_id"] == name and len(ex["bases"]) == 3
    r = client.get(f"/api/results/{name}").json()
    assert r["summary"]["has_prices"] is False and len(r["summary"]["source_files"]) == 3
    assert all(not f["has_prices"] for pf in r["summary"]["per_phase"] for f in pf["suppliers"])
    assert f'filename="{name}.xlsx"' in client.get(f"/api/results/{name}/file/excel").headers["content-disposition"]
