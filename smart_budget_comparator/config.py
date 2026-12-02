"""Configuração: config/settings.toml (+ settings.local.toml) e segredos de config/.secrets.toml → variáveis de ambiente."""

from __future__ import annotations

import logging
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
log = logging.getLogger("smart_budget_comparator")

# Variáveis de ambiente que provam ter credencial de cada provedor (a IARA também aceita só o token de acesso).
CREDENTIALS = {
    "anthropic": ("ANTHROPIC_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "google": ("GOOGLE_API_KEY", "GEMINI_API_KEY"),
    "iara": ("IARA_CLIENT_ID", "IARA_ACCESS_TOKEN"),
}


def _merge(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    out = dict(a)
    for k, v in b.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


@dataclass
class Config:
    model: str
    effort: str
    max_tokens: int
    timeout_s: float
    max_retries: int
    max_records_per_call: int
    split_above: int
    max_parallel: int
    cache: bool
    min_score_without_review: int
    top_opportunities: int
    top_divergences: int
    system_prompt: str
    provider_options: dict[str, dict[str, Any]] = field(default_factory=dict)
    # contingência sem LLM ([fallback]): se uma chamada falhar mesmo após tentativas e divisões, agrupa por
    # similaridade de embeddings (ex.: bge-m3); se o modelo de embeddings não estiver disponível, segue em frente
    fallback_enabled: bool = True
    fallback_model: str = "BAAI/bge-m3"
    fallback_threshold: float = 0.80


def load_secrets() -> None:
    """Exporta as chaves de config/.secrets.toml para o ambiente (sem sobrescrever o que já existe)."""
    file = CONFIG_DIR / ".secrets.toml"
    if not file.exists():
        return
    data = tomllib.loads(file.read_text(encoding="utf-8"))
    data = {**data, **data.get("default", {})}
    for k, v in data.items():
        if isinstance(v, str) and v and not v.endswith("..."):
            os.environ.setdefault(k.upper(), v)
    if "GEMINI_API_KEY" in os.environ:
        os.environ.setdefault("GOOGLE_API_KEY", os.environ["GEMINI_API_KEY"])


def read_settings() -> dict[str, Any]:
    """config/settings.toml mesclado com config/settings.local.toml (se existir)."""
    data: dict[str, Any] = {}
    for name in ("settings.toml", "settings.local.toml"):
        file = CONFIG_DIR / name
        if file.exists():
            data = _merge(data, tomllib.loads(file.read_text(encoding="utf-8")))
    return data


def has_credential(provider: str) -> bool:
    """True se há credencial do provedor no ambiente (provedor desconhecido: assume que sim)."""
    return any(os.getenv(v) for v in CREDENTIALS[provider]) if provider in CREDENTIALS else True


def choose_model(llm: dict[str, Any], explicit: str | None = None) -> str:
    """Modelo da execução: --model > LPU_MODELO > IARA (se houver as chaves dela) > [llm].modelo.

    Com as chaves da IARA em config/.secrets.toml (ou no ambiente), usa [llm].modelo_iara: dentro do Itaú só a IARA é
    alcançável, mesmo que a chave da Anthropic tenha ficado no arquivo. Fora do banco, sem as chaves da IARA, nada muda.
    """
    if explicit or os.getenv("COMPARATOR_MODEL"):
        return explicit or os.environ["COMPARATOR_MODEL"]
    model = llm.get("model", "anthropic:claude-opus-5-5")
    alternative = llm.get("iara_model", "")
    if alternative and not model.lower().startswith("iara:") and has_credential("iara"):
        log.info("chaves da IARA encontradas: usando %s", alternative)
        return alternative
    return model


def load_config(model: str | None = None) -> Config:
    load_secrets()
    data = read_settings()
    llm, analysis, fallback = data.get("llm", {}), data.get("analysis", {}), data.get("fallback", {})
    chosen_model = choose_model(llm, model)
    return Config(
        model=chosen_model,
        effort=llm.get("iara_effort", "") if chosen_model.lower().startswith("iara:") else llm.get("effort", ""),
        max_tokens=int(llm.get("max_tokens", 64000)),
        timeout_s=float(llm.get("timeout_s", 900)),
        max_retries=int(llm.get("max_retries", 4)),
        max_records_per_call=int(llm.get("max_records_per_call", 260)),
        split_above=int(llm.get("split_above", 80)),
        max_parallel=int(llm.get("max_parallel", 6)),
        cache=bool(llm.get("cache", True)),
        min_score_without_review=int(analysis.get("min_score_without_review", 80)),
        top_opportunities=int(analysis.get("top_opportunities", 15)),
        top_divergences=int(analysis.get("top_divergences", 10)),
        system_prompt=(CONFIG_DIR / "system_prompt.md").read_text(encoding="utf-8"),
        provider_options={k: v for k, v in llm.get("provider_options", {}).items() if isinstance(v, dict)},
        fallback_enabled=bool(fallback.get("enabled", True)),
        fallback_model=str(fallback.get("model", "BAAI/bge-m3")),
        fallback_threshold=float(fallback.get("threshold", 0.80)),
    )
