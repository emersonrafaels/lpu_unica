"""IARA GenAI (Itaú): seleção automática do modelo pelas chaves, opções do provedor e análise completa com um SDK falso."""

from __future__ import annotations

import json
import sys
import threading
import types
from pathlib import Path

import pytest

from smart_budget_comparator import providers
from smart_budget_comparator.config import load_config, choose_model
from smart_budget_comparator.llm import test_connection as _test_connection
from smart_budget_comparator.pipeline import analyze
from smart_budget_comparator.verification import verify_xlsx

BASE = Path(__file__).resolve().parent.parent / "data" / "base_ficticia.csv"
VARS = ("IARA_CLIENT_ID", "IARA_CLIENT_SECRET", "IARA_ACCESS_TOKEN", "COMPARATOR_MODEL")


def _text(messages: list[dict]) -> str:
    parts = []
    for m in messages:
        c = m.get("content")
        parts += [c] if isinstance(c, str) else [p.get("text", "") for p in c or [] if isinstance(p, dict)]
    return "\n".join(parts)


def _response(content: str, finish: str = "stop"):
    ns = types.SimpleNamespace
    return ns(id="r1", model="claude-opus-5-5", choices=[ns(message=ns(content=content, refusal=None, tool_calls=None), finish_reason=finish)],
              usage=ns(prompt_tokens=100, completion_tokens=50, prompt_tokens_details=None))


class APIConnectionError(Exception):
    """Mesmo nome da exceção dos SDKs (openai/anthropic) que a IARA repassa."""


class FakeSdk:
    """Imita `iaragenai.IaraGenAI`: guarda os argumentos do cliente e das chamadas; responde no formato Chat Completions."""

    clients: list[dict] = []
    calls: list[dict] = []
    reject_reasoning = False
    reject_message = "Error code: 400 - Unsupported parameter: 'reasoning_effort'"
    fail_times = 0  # quantas chamadas seguidas falham com APIConnectionError antes de responder
    reject_timeout = False  # imita um SDK que não aceita o parâmetro timeout
    lock = threading.Lock()

    def __init__(self, **kw):
        with self.lock:
            FakeSdk.clients.append(kw)
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self._create))

    def _create(self, **kw):
        with self.lock:
            FakeSdk.calls.append(kw)
        if FakeSdk.reject_reasoning and "reasoning_effort" in kw:
            raise RuntimeError(FakeSdk.reject_message)
        if FakeSdk.reject_timeout and "timeout" in kw:
            raise TypeError("create() got an unexpected keyword argument 'timeout'")
        with self.lock:
            fail = FakeSdk.fail_times > 0
            FakeSdk.fail_times -= fail
        if fail:
            try:
                raise OSError("Server disconnected without sending a response.")
            except OSError as cause:
                raise APIConnectionError("Connection error.") from cause
        regs = [json.loads(row) for row in _text(kw["messages"]).splitlines() if row.startswith("{")]
        if kw["response_format"]["json_schema"]["name"] == "DisciplinePartitionLLM":
            return _response(json.dumps({"records": [{"record_id": r["id"], "discipline": "Geral"} for r in regs]}))
        groups = [{"group_id": f"G{i:03d}", "discipline": "Geral", "category": "x", "subcategory": "", "nature": "SERVICO",
                   "standard_description": r["description"], "record_ids": [r["id"]], "equivalence_class": "NAO_EQUIVALENTE",
                   "relationship_type": "1:0", "financial_comparability": "NAO_COMPARAVEL", "confidence_score": 50,
                   "technical_rationale": "test", "divergences": [], "coverage_undetermined": False,
                   "absence_hypothesis": "INDETERMINADO", "absence_rationale": "", "needs_human_review": False,
                   "human_review_reason": "", "supplier_notes": []} for i, r in enumerate(regs)]
        # Claude via bedrock costuma devolver o JSON cercado de ```json: o provedor precisa aceitar
        return _response("```json\n" + json.dumps({"groups": groups, "excluded_records": [], "main_scope_divergences": []}) + "\n```")


@pytest.fixture
def iara(monkeypatch):
    FakeSdk.clients, FakeSdk.calls, FakeSdk.reject_reasoning = [], [], False
    FakeSdk.fail_times, FakeSdk.reject_timeout = 0, False
    FakeSdk.reject_message = "Error code: 400 - Unsupported parameter: 'reasoning_effort'"
    monkeypatch.setitem(sys.modules, "iaragenai", types.SimpleNamespace(IaraGenAI=FakeSdk))
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("IARA_CLIENT_ID", "id-teste")
    monkeypatch.setenv("IARA_CLIENT_SECRET", "segredo-teste")
    providers.clear_instances()
    yield FakeSdk
    providers.clear_instances()


def test_iara_keys_switch_model(monkeypatch):
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    llm = {"model": "anthropic:claude-opus-5-5", "iara_model": "iara:claude-opus-5-5"}
    assert choose_model(llm) == "anthropic:claude-opus-5-5"  # fora do banco: nada muda
    monkeypatch.setenv("IARA_CLIENT_ID", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")  # mesmo com a chave da Anthropic esquecida no arquivo
    assert choose_model(llm) == "iara:claude-opus-5-5"
    assert choose_model(llm, "anthropic:claude-sonnet-5-5") == "anthropic:claude-sonnet-5-5"  # --model manda
    assert choose_model({**llm, "iara_model": ""}) == "anthropic:claude-opus-5-5"  # vazio = nunca troca
    monkeypatch.setenv("COMPARATOR_MODEL", "iara:gpt-5.5")
    assert choose_model(llm) == "iara:gpt-5.5"


def test_project_config_points_to_iara(iara):
    cfg = load_config()
    assert cfg.model.startswith("iara:")
    options = cfg.provider_options["iara"]
    assert options["environment"] in ("dev", "homol", "prod")
    assert cfg.model.split(":", 1)[1] in options["models"]["bedrock"]  # vai para o bedrock pelo catálogo


def test_full_analysis_through_iara(iara, tmp_path):
    cfg = load_config()
    cfg.split_above, cfg.max_parallel = 10, 4  # força a divisão por disciplina: várias chamadas em paralelo
    _, xlsx = analyze(BASE, tmp_path, cfg)
    assert not verify_xlsx(xlsx)
    assert len(iara.clients) == 1  # um cliente só, mesmo com chamadas simultâneas
    client = iara.clients[0]
    assert client["client_id"] == "id-teste" and client["client_secret"] == "segredo-teste"
    assert client["provider"] == "bedrock" and client["environment"] == cfg.provider_options["iara"]["environment"]
    assert iara.calls and all(c["model"] == "claude-opus-5-5" for c in iara.calls)
    assert all(c["response_format"]["type"] == "json_schema" for c in iara.calls)


def test_backend_without_reasoning_effort(iara):
    iara.reject_reasoning = True
    cfg = load_config()
    cfg.effort = "high"
    assert "Geral" in _test_connection(cfg)
    assert "reasoning_effort" in iara.calls[0] and "reasoning_effort" not in iara.calls[-1]


def test_bedrock_thinking_error_falls_back_and_is_remembered(iara):
    """BadRequestError 400 do Bedrock: "thinking.type.enabled is not supported for this model" (reasoning_effort virou thinking)."""
    iara.reject_reasoning = True
    iara.reject_message = ("BadRequestError: 400 BedrockException - the model returned the following errors: "
                           "thinking.type.enabled is not supported for this model")
    cfg = load_config()
    cfg.effort = "high"
    assert "Geral" in _test_connection(cfg)
    assert "reasoning_effort" in iara.calls[0] and "reasoning_effort" not in iara.calls[-1]
    n = len(iara.calls)
    assert "Geral" in _test_connection(cfg)  # o modelo é lembrado: a próxima chamada já vai sem o parâmetro (1 só chamada)
    assert len(iara.calls) == n + 1 and "reasoning_effort" not in iara.calls[-1]


def test_iara_does_not_send_effort_by_default(iara):
    cfg = load_config()
    assert cfg.model.startswith("iara:") and cfg.effort == ""
    _test_connection(cfg)
    assert all("reasoning_effort" not in c for c in iara.calls)


def test_connection_error_is_retried_with_backoff(iara, monkeypatch, caplog):
    from smart_budget_comparator.providers import iara as iara_module

    waits: list[float] = []
    monkeypatch.setattr(iara_module.time, "sleep", waits.append)
    iara.fail_times = 2
    cfg = load_config()
    assert "Geral" in _test_connection(cfg)
    assert len(iara.calls) == 3 and len(waits) == 2 and waits[0] >= 3  # espera de segundos, não de 1 s
    retries = [r for r in caplog.records if "iara_retry" in r.getMessage()]
    assert len(retries) == 2 and "causa: OSError" in retries[0].getMessage()  # a causa de baixo nível aparece no log


def test_connection_error_after_all_retries_is_transient(iara, monkeypatch):
    from smart_budget_comparator.providers import ProviderError
    from smart_budget_comparator.providers import iara as iara_module

    monkeypatch.setattr(iara_module.time, "sleep", lambda s: None)
    iara.fail_times = 99
    cfg = load_config()
    with pytest.raises(ProviderError) as err:
        _test_connection(cfg)
    assert err.value.transient and "APIConnectionError" in str(err.value) and "causa: OSError" in str(err.value)


def test_timeout_is_sent_and_dropped_if_rejected(iara):
    cfg = load_config()
    _test_connection(cfg)
    assert iara.calls[-1]["timeout"] == cfg.timeout_s  # o timeout_s do settings.toml chega ao SDK
    providers.clear_instances()
    iara.reject_timeout, iara.calls = True, []
    assert "Geral" in _test_connection(cfg)
    assert "timeout" in iara.calls[0] and "timeout" not in iara.calls[-1]
