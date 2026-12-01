"""Configuração: config/settings.toml (+ settings.local.toml) e segredos de config/.secrets.toml → variáveis de ambiente."""

from __future__ import annotations

import logging
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DIR_CONFIG = ROOT / "config"
log = logging.getLogger("comparador_inteligente")

# Variáveis de ambiente que provam ter credencial de cada provedor (a IARA também aceita só o token de acesso).
CREDENCIAIS = {
    "anthropic": ("ANTHROPIC_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "google": ("GOOGLE_API_KEY", "GEMINI_API_KEY"),
    "iara": ("IARA_CLIENT_ID", "IARA_ACCESS_TOKEN"),
}


def _mesclar(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    out = dict(a)
    for k, v in b.items():
        out[k] = _mesclar(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


@dataclass
class Config:
    modelo: str
    effort: str
    max_tokens: int
    timeout_s: float
    max_retries: int
    max_registros_por_chamada: int
    paralelizar_acima: int
    max_paralelo: int
    cache: bool
    score_minimo_sem_validacao: int
    top_oportunidades: int
    top_divergencias: int
    prompt_sistema: str
    provider_options: dict[str, dict[str, Any]] = field(default_factory=dict)


def carregar_segredos() -> None:
    """Exporta as chaves de config/.secrets.toml para o ambiente (sem sobrescrever o que já existe)."""
    arq = DIR_CONFIG / ".secrets.toml"
    if not arq.exists():
        return
    dados = tomllib.loads(arq.read_text(encoding="utf-8"))
    dados = {**dados, **dados.get("default", {})}
    for k, v in dados.items():
        if isinstance(v, str) and v and not v.endswith("..."):
            os.environ.setdefault(k.upper(), v)
    if "GEMINI_API_KEY" in os.environ:
        os.environ.setdefault("GOOGLE_API_KEY", os.environ["GEMINI_API_KEY"])


def ler_settings() -> dict[str, Any]:
    """config/settings.toml mesclado com config/settings.local.toml (se existir)."""
    dados: dict[str, Any] = {}
    for nome in ("settings.toml", "settings.local.toml"):
        arq = DIR_CONFIG / nome
        if arq.exists():
            dados = _mesclar(dados, tomllib.loads(arq.read_text(encoding="utf-8")))
    return dados


def tem_credencial(provedor: str) -> bool:
    """True se há credencial do provedor no ambiente (provedor desconhecido: assume que sim)."""
    return any(os.getenv(v) for v in CREDENCIAIS[provedor]) if provedor in CREDENCIAIS else True


def escolher_modelo(llm: dict[str, Any], explicito: str | None = None) -> str:
    """Modelo da execução: --modelo > LPU_MODELO > IARA (se houver as chaves dela) > [llm].modelo.

    Com as chaves da IARA em config/.secrets.toml (ou no ambiente), usa [llm].modelo_iara: dentro do Itaú só a IARA é
    alcançável, mesmo que a chave da Anthropic tenha ficado no arquivo. Fora do banco, sem as chaves da IARA, nada muda.
    """
    if explicito or os.getenv("LPU_MODELO"):
        return explicito or os.environ["LPU_MODELO"]
    modelo = llm.get("modelo", "anthropic:claude-opus-5-5")
    alternativo = llm.get("modelo_iara", "")
    if alternativo and not modelo.lower().startswith("iara:") and tem_credencial("iara"):
        log.info("chaves da IARA encontradas: usando %s", alternativo)
        return alternativo
    return modelo


def carregar_config(modelo: str | None = None) -> Config:
    carregar_segredos()
    dados = ler_settings()
    llm, analise = dados.get("llm", {}), dados.get("analise", {})
    return Config(
        modelo=escolher_modelo(llm, modelo),
        effort=llm.get("effort", ""),
        max_tokens=int(llm.get("max_tokens", 64000)),
        timeout_s=float(llm.get("timeout_s", 900)),
        max_retries=int(llm.get("max_retries", 4)),
        max_registros_por_chamada=int(llm.get("max_registros_por_chamada", 260)),
        paralelizar_acima=int(llm.get("paralelizar_acima", 80)),
        max_paralelo=int(llm.get("max_paralelo", 6)),
        cache=bool(llm.get("cache", True)),
        score_minimo_sem_validacao=int(analise.get("score_minimo_sem_validacao", 80)),
        top_oportunidades=int(analise.get("top_oportunidades", 15)),
        top_divergencias=int(analise.get("top_divergencias", 10)),
        prompt_sistema=(DIR_CONFIG / "prompt_sistema.md").read_text(encoding="utf-8"),
        provider_options={k: v for k, v in llm.get("provider_options", {}).items() if isinstance(v, dict)},
    )
