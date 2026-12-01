"""Paralelismo e checkpoints da etapa do modelo, com um provedor falso (sem chamadas de API)."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from comparador_inteligente import providers
from comparador_inteligente.config import carregar_config
from comparador_inteligente.pipeline import ExecucaoIncompleta, analisar
from comparador_inteligente.providers import Provider, ProviderError, ProviderResponse, Usage
from comparador_inteligente.schemas import ParticaoDisciplinasLLM

BASE = Path(__file__).resolve().parent.parent / "exemplos" / "base_ficticia.csv"


class Falso(Provider):
    """Partição: disciplina pela palavra-chave; equivalência: cada registro vira um grupo próprio. Mede concorrência."""

    name = "falso"

    def __init__(self, atraso: float = 0.15, falhar_em: str | None = None):
        self.atraso, self.falhar_em = atraso, falhar_em
        self.lock = threading.Lock()
        self.ativos = self.pico = 0
        self.chamadas: list[str] = []

    def generate(self, req, output):
        with self.lock:
            self.ativos += 1
            self.pico = max(self.pico, self.ativos)
            self.chamadas.append(req.task)
        try:
            time.sleep(self.atraso)
            if self.falhar_em and self.falhar_em in req.task:
                raise ProviderError(f"falha simulada em {req.task}", transient=True)
            regs = [json.loads(l) for l in req.parts[0].text.splitlines() if l.startswith("{")]
            if output is ParticaoDisciplinasLLM:
                disc = lambda d: "Elétrica" if "létric" in d or "umin" in d else ("Demolições" if "emoli" in d or "etirad" in d else "Geral")  # noqa: E731
                obj = output.model_validate({"registros": [{"id_registro": r["id"], "disciplina": disc(r["descricao"])} for r in regs]})
            else:
                obj = output.model_validate({"registros_excluidos": [], "principais_divergencias_escopo": [], "grupos": [
                    {"id_grupo": f"G{i:03d}", "disciplina": "x", "categoria": "x", "subcategoria": "", "natureza": "SERVICO",
                     "descricao_padronizada": r["descricao"], "ids_registros": [r["id"]], "classificacao_equivalencia": "NAO_EQUIVALENTE",
                     "tipo_relacionamento": "1:0", "comparabilidade_financeira": "NAO_COMPARAVEL", "score_confianca": 50,
                     "justificativa_tecnica": "teste", "divergencias_identificadas": [], "cobertura_indeterminada": False,
                     "hipotese_ausencia": "INDETERMINADO", "justificativa_ausencia": "", "requer_validacao_humana": False,
                     "motivo_validacao_humana": "", "observacoes_por_fornecedor": []} for i, r in enumerate(regs)]})
            return ProviderResponse(obj=obj, usage=Usage(10, 10), resolved_model="falso-1")
        finally:
            with self.lock:
                self.ativos -= 1


@pytest.fixture
def falso():
    def usar(**kw):
        f = Falso(**kw)
        providers.set_instance("falso", f)
        return f

    yield usar
    providers.clear_instances()


def _cfg(**kw):
    return replace(carregar_config("falso:teste"), **kw)


def test_fases_e_disciplinas_em_paralelo(falso, tmp_path):
    f = falso()
    analisar(BASE, tmp_path, _cfg(paralelizar_acima=10, max_paralelo=8))
    assert any(t.startswith("particao_fase_1") for t in f.chamadas)
    assert sum(t.startswith("equivalencia_fase_1_") for t in f.chamadas) >= 3  # uma chamada por disciplina
    assert f.pico >= 3  # chamadas simultâneas de verdade
    prog = json.loads((tmp_path / "progresso.json").read_text(encoding="utf-8"))
    assert prog["status"] == "concluida" and prog["chamadas_api"] == len(f.chamadas)


def test_limite_de_chamadas_simultaneas(falso, tmp_path):
    f = falso(atraso=0.1)
    analisar(BASE, tmp_path, _cfg(paralelizar_acima=10, max_paralelo=2))
    assert f.pico <= 2


def test_retoma_do_checkpoint_apos_falha(falso, tmp_path):
    cfg = _cfg(paralelizar_acima=10, max_paralelo=4)
    f = falso(falhar_em="eletrica")
    with pytest.raises(ExecucaoIncompleta):
        analisar(BASE, tmp_path, cfg)
    feitas = [t for t in f.chamadas if "eletrica" not in t]
    assert feitas and json.loads((tmp_path / "progresso.json").read_text(encoding="utf-8"))["status"] == "incompleta"
    assert (tmp_path / "checkpoints").exists()  # a fase que não falhou já tem checkpoint

    f2 = falso()  # segunda execução: só o que falhou volta ao modelo
    _, xlsx = analisar(BASE, tmp_path, cfg)
    assert xlsx.exists()
    assert f2.chamadas and all("eletrica" in t for t in f2.chamadas)


def test_checkpoint_de_fase_e_refazer(falso, tmp_path):
    cfg = _cfg(paralelizar_acima=1000)
    f = falso()
    analisar(BASE, tmp_path, cfg)
    assert len(f.chamadas) == 2  # uma por fase (fases pequenas)
    f2 = falso()
    analisar(BASE, tmp_path, cfg)
    assert f2.chamadas == []  # tudo do checkpoint
    f3 = falso()
    analisar(BASE, tmp_path, cfg, refazer=True)
    assert len(f3.chamadas) == 2
