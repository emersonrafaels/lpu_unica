"""IARA GenAI (Itaú): seleção automática do modelo pelas chaves, opções do provedor e análise completa com um SDK falso."""

from __future__ import annotations

import json
import sys
import threading
import types
from pathlib import Path

import pytest

from comparador_inteligente import providers
from comparador_inteligente.config import carregar_config, escolher_modelo
from comparador_inteligente.llm import testar_conexao as _testar_conexao
from comparador_inteligente.pipeline import analisar
from comparador_inteligente.verificacao import verificar_xlsx

BASE = Path(__file__).resolve().parent.parent / "exemplos" / "base_ficticia.csv"
VARS = ("IARA_CLIENT_ID", "IARA_CLIENT_SECRET", "IARA_ACCESS_TOKEN", "LPU_MODELO")


def _texto(messages: list[dict]) -> str:
    partes = []
    for m in messages:
        c = m.get("content")
        partes += [c] if isinstance(c, str) else [p.get("text", "") for p in c or [] if isinstance(p, dict)]
    return "\n".join(partes)


def _resposta(conteudo: str, finish: str = "stop"):
    ns = types.SimpleNamespace
    return ns(id="r1", model="claude-opus-5-5", choices=[ns(message=ns(content=conteudo, refusal=None, tool_calls=None), finish_reason=finish)],
              usage=ns(prompt_tokens=100, completion_tokens=50, prompt_tokens_details=None))


class SdkFalso:
    """Imita `iaragenai.IaraGenAI`: guarda os argumentos do cliente e das chamadas; responde no formato Chat Completions."""

    clientes: list[dict] = []
    chamadas: list[dict] = []
    recusar_reasoning = False
    lock = threading.Lock()

    def __init__(self, **kw):
        with self.lock:
            SdkFalso.clientes.append(kw)
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self._create))

    def _create(self, **kw):
        with self.lock:
            SdkFalso.chamadas.append(kw)
        if SdkFalso.recusar_reasoning and "reasoning_effort" in kw:
            raise RuntimeError("Error code: 400 - Unsupported parameter: 'reasoning_effort'")
        regs = [json.loads(linha) for linha in _texto(kw["messages"]).splitlines() if linha.startswith("{")]
        if kw["response_format"]["json_schema"]["name"] == "ParticaoDisciplinasLLM":
            return _resposta(json.dumps({"registros": [{"id_registro": r["id"], "disciplina": "Geral"} for r in regs]}))
        grupos = [{"id_grupo": f"G{i:03d}", "disciplina": "Geral", "categoria": "x", "subcategoria": "", "natureza": "SERVICO",
                   "descricao_padronizada": r["descricao"], "ids_registros": [r["id"]], "classificacao_equivalencia": "NAO_EQUIVALENTE",
                   "tipo_relacionamento": "1:0", "comparabilidade_financeira": "NAO_COMPARAVEL", "score_confianca": 50,
                   "justificativa_tecnica": "teste", "divergencias_identificadas": [], "cobertura_indeterminada": False,
                   "hipotese_ausencia": "INDETERMINADO", "justificativa_ausencia": "", "requer_validacao_humana": False,
                   "motivo_validacao_humana": "", "observacoes_por_fornecedor": []} for i, r in enumerate(regs)]
        # Claude via bedrock costuma devolver o JSON cercado de ```json: o provedor precisa aceitar
        return _resposta("```json\n" + json.dumps({"grupos": grupos, "registros_excluidos": [], "principais_divergencias_escopo": []}) + "\n```")


@pytest.fixture
def iara(monkeypatch):
    SdkFalso.clientes, SdkFalso.chamadas, SdkFalso.recusar_reasoning = [], [], False
    monkeypatch.setitem(sys.modules, "iaragenai", types.SimpleNamespace(IaraGenAI=SdkFalso))
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("IARA_CLIENT_ID", "id-teste")
    monkeypatch.setenv("IARA_CLIENT_SECRET", "segredo-teste")
    providers.clear_instances()
    yield SdkFalso
    providers.clear_instances()


def test_chaves_da_iara_trocam_o_modelo(monkeypatch):
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    llm = {"modelo": "anthropic:claude-opus-5-5", "modelo_iara": "iara:claude-opus-5-5"}
    assert escolher_modelo(llm) == "anthropic:claude-opus-5-5"  # fora do banco: nada muda
    monkeypatch.setenv("IARA_CLIENT_ID", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")  # mesmo com a chave da Anthropic esquecida no arquivo
    assert escolher_modelo(llm) == "iara:claude-opus-5-5"
    assert escolher_modelo(llm, "anthropic:claude-sonnet-5-5") == "anthropic:claude-sonnet-5-5"  # --modelo manda
    assert escolher_modelo({**llm, "modelo_iara": ""}) == "anthropic:claude-opus-5-5"  # vazio = nunca troca
    monkeypatch.setenv("LPU_MODELO", "iara:gpt-5.5")
    assert escolher_modelo(llm) == "iara:gpt-5.5"


def test_config_do_projeto_aponta_para_a_iara(iara):
    cfg = carregar_config()
    assert cfg.modelo.startswith("iara:")
    opcoes = cfg.provider_options["iara"]
    assert opcoes["environment"] in ("dev", "homol", "prod")
    assert cfg.modelo.split(":", 1)[1] in opcoes["models"]["bedrock"]  # vai para o bedrock pelo catálogo


def test_analise_completa_pela_iara(iara, tmp_path):
    cfg = carregar_config()
    cfg.paralelizar_acima, cfg.max_paralelo = 10, 4  # força a divisão por disciplina: várias chamadas em paralelo
    _, xlsx = analisar(BASE, tmp_path, cfg)
    assert not verificar_xlsx(xlsx)
    assert len(iara.clientes) == 1  # um cliente só, mesmo com chamadas simultâneas
    cliente = iara.clientes[0]
    assert cliente["client_id"] == "id-teste" and cliente["client_secret"] == "segredo-teste"
    assert cliente["provider"] == "bedrock" and cliente["environment"] == cfg.provider_options["iara"]["environment"]
    assert iara.chamadas and all(c["model"] == "claude-opus-5-5" for c in iara.chamadas)
    assert all(c["response_format"]["type"] == "json_schema" for c in iara.chamadas)


def test_backend_sem_reasoning_effort(iara):
    iara.recusar_reasoning = True
    cfg = carregar_config()
    cfg.effort = "high"
    assert "Geral" in _testar_conexao(cfg)
    assert "reasoning_effort" in iara.chamadas[0] and "reasoning_effort" not in iara.chamadas[-1]
