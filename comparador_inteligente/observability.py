"""Eventos estruturados no log (usado pelos provedores, ex.: IARA: JSON reparado, resposta cortada, troca de json_mode)."""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger("comparador_inteligente.eventos")


def event(name: str, level: int = logging.INFO, **fields: Any) -> None:
    """Registra um evento nomeado com seus campos (no terminal: `nome campo=valor ...`)."""
    if not log.isEnabledFor(level):
        return
    detalhes = " ".join(f"{k}={str(v)[:300]!s}" for k, v in fields.items() if v not in (None, "", [], {}))
    log.log(level, "%s %s", name, detalhes, extra={"event": name, **{f"ev_{k}": v for k, v in fields.items()}})
