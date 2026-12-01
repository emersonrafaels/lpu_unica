"""Execuções do Match Contextual em segundo plano, acompanhadas ao vivo pelo painel.

O painel inicia a execução (`POST /api/runs`) e consulta o andamento (`GET /api/runs/{id}`): etapa, fases,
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

from ..llm import Progress

log = logging.getLogger("smart_budget_comparator.panel")

RUNNING, DONE, INCOMPLETE, INTERRUPTED, FAILED = "running", "done", "incomplete", "interrupted", "failed"
KEEP_FINISHED = 5
MAX_LOG = 400


class _LogCollector(logging.Handler):
    """Guarda as últimas linhas do log da análise para o painel mostrar."""

    def __init__(self, dest: deque):
        super().__init__(logging.INFO)
        self.dest = dest
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.dest.append({"time": datetime.fromtimestamp(record.created).strftime("%H:%M:%S"), "level": record.levelname,
                                 "msg": self.format(record)})
        except Exception:  # noqa: BLE001 — log nunca derruba a análise
            pass


@dataclass
class Run:
    bases: list[Path]
    output: Path
    params: dict[str, Any]
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: str = RUNNING
    error: str | None = None
    started_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    progress: Progress = field(init=False)
    logs: deque = field(default_factory=lambda: deque(maxlen=MAX_LOG))
    _end: float | None = None
    _start: float = field(default_factory=time.perf_counter)

    def __post_init__(self) -> None:
        self.progress = Progress(self.output / "progress.json")

    @property
    def finished(self) -> bool:
        return self.status != RUNNING

    def stop(self) -> None:
        self.progress.cancelled.set()

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id, "status": self.status, "error": self.error, "base": " + ".join(b.name for b in self.bases), "bases": [b.name for b in self.bases], "result_id": self.output.name,
            "started_at": self.started_at, "params": self.params,
            "elapsed_s": round((self._end or time.perf_counter()) - self._start, 1),
            "stopping": self.progress.cancelled.is_set() and not self.finished,
            "progress": self.progress.snapshot(), "logs": list(self.logs),
        }


class RunRegistry:
    """Execuções conhecidas pelo servidor: a em andamento (uma por vez) e as últimas terminadas."""

    def __init__(self) -> None:
        self._runs: dict[str, Run] = {}
        self._lock = threading.Lock()

    def start(self, ex: Run, work: Callable[[Run], None]) -> Run:
        with self._lock:
            if any(not e.finished for e in self._runs.values()):
                raise RuntimeError("já há uma execução em andamento; aguarde ou interrompa-a")
            finished_runs = [e for e in self._runs.values() if e.finished]
            for old in finished_runs[: max(0, len(finished_runs) - KEEP_FINISHED + 1)]:
                del self._runs[old.id]
            self._runs[ex.id] = ex

        def target() -> None:
            collector = _LogCollector(ex.logs)
            root_logger = logging.getLogger("smart_budget_comparator")
            root_logger.addHandler(collector)
            if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
                root_logger.setLevel(logging.INFO)
            try:
                work(ex)
                ex.status = DONE
            except Exception as e:  # noqa: BLE001 — a falha vira estado da execução, não some na thread
                from ..pipeline import IncompleteRun

                if isinstance(e, IncompleteRun):
                    ex.status = INTERRUPTED if ex.progress.cancelled.is_set() else INCOMPLETE
                else:
                    ex.status = FAILED
                    log.exception("falha na execução %s", ex.id)
                ex.error = f"{e}" if isinstance(e, IncompleteRun) else f"{type(e).__name__}: {e}"
            finally:
                ex._end = time.perf_counter()
                root_logger.removeHandler(collector)

        threading.Thread(target=target, name=f"execucao-{ex.id[:8]}", daemon=True).start()
        return ex

    def get(self, id_: str) -> Run | None:
        with self._lock:
            return self._runs.get(id_)

    def latest(self) -> Run | None:
        with self._lock:
            all_items = list(self._runs.values())
        andamento = [e for e in all_items if not e.finished]
        return andamento[-1] if andamento else max(all_items, key=lambda e: e.started_at, default=None)
