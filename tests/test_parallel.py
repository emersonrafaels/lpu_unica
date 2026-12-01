"""Paralelismo e checkpoints da etapa do modelo, com um provedor falso (sem chamadas de API)."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from smart_budget_comparator import providers
from smart_budget_comparator.config import load_config
from smart_budget_comparator.pipeline import IncompleteRun, analyze
from smart_budget_comparator.providers import Provider, ProviderError, ProviderResponse, Usage
from smart_budget_comparator.schemas import DisciplinePartitionLLM

BASE = Path(__file__).resolve().parent.parent / "data" / "base_ficticia.csv"


class FakeProvider(Provider):
    """Partição: disciplina pela palavra-chave; equivalência: cada registro vira um grupo próprio. Mede concorrência."""

    name = "fake"

    def __init__(self, delay: float = 0.15, fail_on: str | None = None):
        self.delay, self.fail_on = delay, fail_on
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
    def use(**kw):
        f = FakeProvider(**kw)
        providers.set_instance("fake", f)
        return f

    yield use
    providers.clear_instances()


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


def test_resumes_from_checkpoint_after_failure(fake, tmp_path):
    cfg = _cfg(split_above=10, max_parallel=4)
    f = fake(fail_on="eletrica")
    with pytest.raises(IncompleteRun):
        analyze(BASE, tmp_path, cfg)
    done_calls = [t for t in f.calls if "eletrica" not in t]
    assert done_calls and json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))["status"] == "incomplete"
    assert (tmp_path / "checkpoints").exists()  # a fase que não falhou já tem checkpoint

    f2 = fake()  # segunda execução: só o que falhou volta ao modelo
    _, xlsx = analyze(BASE, tmp_path, cfg)
    assert xlsx.exists()
    assert f2.calls and all("eletrica" in t for t in f2.calls)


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
