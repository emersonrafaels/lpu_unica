"""Paralelismo e checkpoints da etapa do modelo, com um provedor falso (sem chamadas de API)."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from smart_budget_comparator import fallback, llm, providers
from smart_budget_comparator.config import load_config
from smart_budget_comparator.pipeline import IncompleteRun, analyze
from smart_budget_comparator.providers import Provider, ProviderError, ProviderResponse, Usage
from smart_budget_comparator.schemas import DisciplinePartitionLLM

BASE = Path(__file__).resolve().parent.parent / "data" / "base_ficticia.csv"


class FakeProvider(Provider):
    """Partição: disciplina pela palavra-chave; equivalência: cada registro vira um grupo próprio. Mede concorrência."""

    name = "fake"

    def __init__(self, delay: float = 0.15, fail_on: str | None = None, fail_above: int | None = None):
        self.delay, self.fail_on, self.fail_above = delay, fail_on, fail_above
        self.lock = threading.Lock()
        self.active = self.peak = 0
        self.calls: list[str] = []

    def generate(self, req, output):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.calls.append(req.task)
        try:
            time.sleep(self.delay)
            if self.fail_on and self.fail_on in req.task:
                raise ProviderError(f"falha simulada em {req.task}", transient=True)
            regs = [json.loads(l) for l in req.parts[0].text.splitlines() if l.startswith("{")]
            if self.fail_above and output is not DisciplinePartitionLLM and len(regs) > self.fail_above:
                raise ProviderError(f"[{req.task}] APIConnectionError: Connection error", transient=True)
            if output is DisciplinePartitionLLM:
                disc = lambda d: "Elétrica" if "létric" in d or "umin" in d else ("Demolições" if "emoli" in d or "etirad" in d else "Geral")  # noqa: E731
                obj = output.model_validate({"records": [{"record_id": r["id"], "discipline": disc(r["description"])} for r in regs]})
            else:
                obj = output.model_validate({"excluded_records": [], "main_scope_divergences": [], "groups": [
                    {"group_id": f"G{i:03d}", "discipline": "x", "category": "x", "subcategory": "", "nature": "SERVICO",
                     "standard_description": r["description"], "record_ids": [r["id"]], "equivalence_class": "NAO_EQUIVALENTE",
                     "relationship_type": "1:0", "financial_comparability": "NAO_COMPARAVEL", "confidence_score": 50,
                     "technical_rationale": "test", "divergences": [], "coverage_undetermined": False,
                     "absence_hypothesis": "INDETERMINADO", "absence_rationale": "", "needs_human_review": False,
                     "human_review_reason": "", "supplier_notes": []} for i, r in enumerate(regs)]})
            return ProviderResponse(obj=obj, usage=Usage(10, 10), resolved_model="falso-1")
        finally:
            with self.lock:
                self.active -= 1


@pytest.fixture
def fake():
    fallback.set_embedder(None, unavailable="sem embeddings nos testes")

    def use(**kw):
        f = FakeProvider(**kw)
        providers.set_instance("fake", f)
        return f

    yield use
    providers.clear_instances()
    fallback.set_embedder(None)


class SameVector:
    """Embedder falso: todo registro tem o mesmo vetor (similaridade 1 entre todos)."""

    name = "falso-embeddings"

    def encode(self, texts):
        return [[1.0, 0.0] for _ in texts]


def _cfg(**kw):
    return replace(load_config("fake:test"), **kw)


def test_phases_and_disciplines_in_parallel(fake, tmp_path):
    f = fake()
    analyze(BASE, tmp_path, _cfg(split_above=10, max_parallel=8))
    assert any(t.startswith("partition_fase_1") for t in f.calls)
    assert sum(t.startswith("equivalence_fase_1_") for t in f.calls) >= 3  # uma chamada por disciplina
    assert f.peak >= 3  # chamadas simultâneas de verdade
    prog = json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))
    assert prog["status"] == "done" and prog["api_calls"] == len(f.calls)


def test_concurrent_call_limit(fake, tmp_path):
    f = fake(delay=0.1)
    analyze(BASE, tmp_path, _cfg(split_above=10, max_parallel=2))
    assert f.peak <= 2


def test_failed_block_does_not_stop_the_run_and_is_retried_next_time(fake, tmp_path):
    cfg = _cfg(split_above=10, max_parallel=4)
    f = fake(fail_on="eletrica")
    json_file, xlsx = analyze(BASE, tmp_path, cfg)  # sem embeddings: o bloco segue como não classificado
    assert xlsx.exists()
    prog = json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))
    assert prog["status"] == "done" and prog["fallbacks"][0]["mode"] == "não classificado"
    assert any(c["status"] == "skipped" for c in prog["calls"])
    analysis = json.loads(json_file.read_text(encoding="utf-8"))
    assert analysis["limitations"][0].startswith("Contingência")
    assert any(g["discipline"] == "Não classificado" for g in analysis["groups"])
    assert not list((tmp_path / "cache_llm").glob("*eletrica*"))  # nada da contingência no cache
    assert not list((tmp_path / "checkpoints").glob("fase_1_*"))  # a fase com contingência não vira checkpoint
    assert list((tmp_path / "checkpoints").glob("fase_2_*"))

    f2 = fake()  # segunda execução: só o bloco que falhou volta ao modelo
    analyze(BASE, tmp_path, cfg)
    assert f2.calls and all("eletrica" in t for t in f2.calls)
    assert "fallbacks" not in json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))


def test_failed_block_is_split_before_contingency(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "MIN_SPLIT", 1)
    f = fake(fail_above=4)  # blocos com mais de 4 registros caem (ex.: conexão derrubada em chamada longa)
    json_file, _ = analyze(BASE, tmp_path, _cfg(split_above=10, max_parallel=4))
    assert any(t.endswith("_a_b") or t.endswith("_a") for t in f.calls)  # divisões
    analysis = json.loads(json_file.read_text(encoding="utf-8"))
    assert not any(l.startswith("Contingência") for l in analysis["limitations"])  # tudo resolvido pela IA
    assert not any(g["discipline"] == "Não classificado" for g in analysis["groups"])


def test_embedding_fallback_groups_for_review(fake, tmp_path):
    fallback.set_embedder(SameVector())
    fake(fail_on="equivalence")  # a IA falha em toda equivalência
    json_file, _ = analyze(BASE, tmp_path, _cfg(split_above=1000))
    analysis = json.loads(json_file.read_text(encoding="utf-8"))
    emb = [g for g in analysis["groups"] if "sem LLM" in g["technical_rationale"]]
    assert emb and all(g["equivalence_class"] == "POSSIVEL_EQUIVALENCIA" and g["needs_human_review"] for g in emb)
    assert all(len({s["supplier_name"] for s in g["suppliers"] if s["coverage_status"] == "PRESENTE"}) >= 2 for g in emb)
    assert all(g["comparison_basis"] == "NAO_COMPARADO" for g in emb)  # preço nunca comparado sem confirmação
    prog = json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))
    assert {x["mode"] for x in prog["fallbacks"]} == {"embeddings"}


def test_cancelled_run_still_stops(fake, tmp_path):
    from smart_budget_comparator.llm import Progress

    fake()
    prog = Progress(tmp_path / "progress.json")
    prog.cancelled.set()
    with pytest.raises(IncompleteRun):
        analyze(BASE, tmp_path, _cfg(split_above=10), progress=prog)


def test_phase_checkpoint_and_redo(fake, tmp_path):
    cfg = _cfg(split_above=1000)
    f = fake()
    analyze(BASE, tmp_path, cfg)
    assert len(f.calls) == 2  # uma por fase (fases pequenas)
    f2 = fake()
    analyze(BASE, tmp_path, cfg)
    assert f2.calls == []  # tudo do checkpoint
    f3 = fake()
    analyze(BASE, tmp_path, cfg, redo=True)
    assert len(f3.calls) == 2


@pytest.mark.parametrize("legacy", [False, True])
def test_other_model_checkpoints_are_reused_only_when_asked(fake, tmp_path, legacy):
    cfg_a = replace(load_config("fake:modelo-a"), split_above=10, max_parallel=4)
    cfg_b = replace(cfg_a, model="fake:modelo-b")
    fake(fail_on="eletrica")
    analyze(BASE, tmp_path, cfg_a)  # modelo A: tudo salvo, menos a disciplina que falhou
    if legacy:  # checkpoints de antes da content_key: a correspondência vem do histórico (runs.json)
        for f in (tmp_path / "cache_llm").glob("*.json"):
            data = json.loads(f.read_text(encoding="utf-8"))
            data.pop("content_key")
            f.write_text(json.dumps(data), encoding="utf-8")
    assert json.loads((tmp_path / "runs.json").read_text(encoding="utf-8"))[-1]["model"] == "fake:modelo-a"

    f2 = fake()
    analyze(BASE, tmp_path, cfg_b, reuse_other_models=True)  # modelo B só faz o que faltou
    assert f2.calls and all("eletrica" in t for t in f2.calls)
    prog = json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))
    assert prog["other_model_calls"] >= 3

    f3 = fake()
    analyze(BASE, tmp_path, replace(cfg_b, model="fake:modelo-c"))  # padrão: só checkpoints do próprio modelo
    assert len(f3.calls) > len(f2.calls)
    history = json.loads((tmp_path / "runs.json").read_text(encoding="utf-8"))
    assert [r["model"] for r in history] == ["fake:modelo-a", "fake:modelo-b", "fake:modelo-c"]
    assert history[1]["reuse"] == "any_model" and history[2]["reuse"] == "same_model"
