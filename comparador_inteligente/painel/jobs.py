"""Execuções do Match Contextual em segundo plano, acompanhadas ao vivo pelo painel.

O painel inicia a execução (`POST /api/execucoes`) e consulta o andamento (`GET /api/execucoes/{id}`): etapa, fases,
cada chamada ao modelo (na fila, executando, concluída, checkpoint, falhou), tokens e o log. A interrupção deixa as
chamadas em andamento terminarem e não começa as seguintes; o que foi concluído fica nos checkpoints, e rodar de novo
retoma dali (o mesmo comportamento do `main.py`).
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..llm import Progresso

log = logging.getLogger("comparador_inteligente.painel")

EXECUTANDO, CONCLUIDA, INCOMPLETA, INTERROMPIDA, FALHOU = "executando", "concluida", "incompleta", "interrompida", "falhou"
MANTER_TERMINADAS = 5
MAX_LOG = 400


class _ColetorLog(logging.Handler):
    """Guarda as últimas linhas do log da análise para o painel mostrar."""

    def __init__(self, destino: deque):
        super().__init__(logging.INFO)
        self.destino = destino
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.destino.append({"hora": datetime.fromtimestamp(record.created).strftime("%H:%M:%S"), "nivel": record.levelname,
                                 "msg": self.format(record)})
        except Exception:  # noqa: BLE001 — log nunca derruba a análise
            pass


@dataclass
class Execucao:
    bases: list[Path]
    saida: Path
    parametros: dict[str, Any]
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: str = EXECUTANDO
    erro: str | None = None
    iniciado_em: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    progresso: Progresso = field(init=False)
    logs: deque = field(default_factory=lambda: deque(maxlen=MAX_LOG))
    _fim: float | None = None
    _inicio: float = field(default_factory=time.perf_counter)

    def __post_init__(self) -> None:
        self.progresso = Progresso(self.saida / "progresso.json")

    @property
    def terminada(self) -> bool:
        return self.status != EXECUTANDO

    def interromper(self) -> None:
        self.progresso.cancelado.set()

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id, "status": self.status, "erro": self.erro, "base": " + ".join(b.name for b in self.bases), "bases": [b.name for b in self.bases], "resultado_id": self.saida.name,
            "iniciado_em": self.iniciado_em, "parametros": self.parametros,
            "decorrido_s": round((self._fim or time.perf_counter()) - self._inicio, 1),
            "interrompendo": self.progresso.cancelado.is_set() and not self.terminada,
            "progresso": self.progresso.snapshot(), "logs": list(self.logs),
        }


class RegistroExecucoes:
    """Execuções conhecidas pelo servidor: a em andamento (uma por vez) e as últimas terminadas."""

    def __init__(self) -> None:
        self._execucoes: dict[str, Execucao] = {}
        self._lock = threading.Lock()

    def iniciar(self, ex: Execucao, trabalho: Callable[[Execucao], None]) -> Execucao:
        with self._lock:
            if any(not e.terminada for e in self._execucoes.values()):
                raise RuntimeError("já há uma execução em andamento; aguarde ou interrompa-a")
            terminadas = [e for e in self._execucoes.values() if e.terminada]
            for velha in terminadas[: max(0, len(terminadas) - MANTER_TERMINADAS + 1)]:
                del self._execucoes[velha.id]
            self._execucoes[ex.id] = ex

        def alvo() -> None:
            coletor = _ColetorLog(ex.logs)
            raiz = logging.getLogger("comparador_inteligente")
            raiz.addHandler(coletor)
            if raiz.level == logging.NOTSET or raiz.level > logging.INFO:
                raiz.setLevel(logging.INFO)
            try:
                trabalho(ex)
                ex.status = CONCLUIDA
            except Exception as e:  # noqa: BLE001 — a falha vira estado da execução, não some na thread
                from ..pipeline import ExecucaoIncompleta

                if isinstance(e, ExecucaoIncompleta):
                    ex.status = INTERROMPIDA if ex.progresso.cancelado.is_set() else INCOMPLETA
                else:
                    ex.status = FALHOU
                    log.exception("falha na execução %s", ex.id)
                ex.erro = f"{e}" if isinstance(e, ExecucaoIncompleta) else f"{type(e).__name__}: {e}"
            finally:
                ex._fim = time.perf_counter()
                raiz.removeHandler(coletor)

        threading.Thread(target=alvo, name=f"execucao-{ex.id[:8]}", daemon=True).start()
        return ex

    def obter(self, id_: str) -> Execucao | None:
        with self._lock:
            return self._execucoes.get(id_)

    def ultima(self) -> Execucao | None:
        with self._lock:
            todas = list(self._execucoes.values())
        andamento = [e for e in todas if not e.terminada]
        return andamento[-1] if andamento else max(todas, key=lambda e: e.iniciado_em, default=None)
