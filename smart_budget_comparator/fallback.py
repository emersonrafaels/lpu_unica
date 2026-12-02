"""Contingência sem LLM: agrupa os registros de um bloco por similaridade semântica (embeddings, ex.: BAAI/bge-m3).

Usada quando uma chamada de equivalência falha mesmo depois das tentativas e de ser dividida em partes menores
(`LLMAnalyzer._equivalence_resilient`). O resultado é conservador:
- só junta itens de fornecedores **diferentes** (no máximo um por fornecedor), por vizinho mais próximo mútuo acima de
  um limiar de similaridade;
- todo grupo sai como POSSIVEL_EQUIVALENCIA, com conferência humana: o preço nunca é comparado automaticamente;
- registros sem par ficam fora da resposta e a consolidação os inclui como "não classificado".

Se o modelo de embeddings não estiver disponível (pacote ausente, download bloqueado, erro ao carregar), `available()`
devolve False uma vez e para sempre nesta execução, e quem chama segue em frente sem ele.
"""

from __future__ import annotations

import logging
import math
import threading
from pathlib import Path
from typing import Protocol

from .loader import Record
from .schemas import GroupLLM, PhaseResultLLM

log = logging.getLogger(__name__)

BATCH = 64


class Embedder(Protocol):
    name: str

    def encode(self, texts: list[str]) -> list[list[float]]: ...


class SentenceTransformerEmbedder:
    """Embeddings locais com `sentence-transformers` (nome no HuggingFace ou pasta local com o modelo)."""

    def __init__(self, model: str):
        from sentence_transformers import SentenceTransformer  # dependência opcional

        self.name = model.rstrip("/\\").split("/")[-1].split("\\")[-1] or model
        self.model = SentenceTransformer(model)
        self.lock = threading.Lock()  # o modelo é compartilhado pelas threads das fases

    def encode(self, texts: list[str]) -> list[list[float]]:
        with self.lock:
            vecs = self.model.encode(texts, normalize_embeddings=True, batch_size=BATCH, show_progress_bar=False)
        return [list(map(float, v)) for v in vecs]


_lock = threading.Lock()
_embedder: Embedder | None = None
_unavailable: str | None = None  # motivo, depois da primeira falha ao carregar


def set_embedder(embedder: Embedder | None, unavailable: str | None = None) -> None:
    """Injeta um embedder (testes) ou marca como indisponível; `set_embedder(None)` volta ao carregamento normal."""
    global _embedder, _unavailable
    with _lock:
        _embedder, _unavailable = embedder, unavailable


def resolve_model(model: str) -> str:
    """Pasta local do modelo, quando existir: o caminho informado (absoluto ou relativo à raiz do projeto) ou
    models/<nome> (onde scripts/download_bge_m3.py salva). Senão, o nome no Hugging Face, como veio."""
    from .config import ROOT

    for candidate in (Path(model), ROOT / model, ROOT / "models" / model.rstrip("/").split("/")[-1]):
        if (candidate / "config.json").exists():
            return str(candidate)
    return model


def get_embedder(model: str) -> Embedder | None:
    """Embedder carregado uma vez por execução; None (com um aviso só) se não estiver disponível."""
    global _embedder, _unavailable
    with _lock:
        if _embedder is not None or _unavailable is not None:
            return _embedder
        try:
            path = resolve_model(model)
            log.info("contingência sem LLM: carregando o modelo de embeddings %s...", path)
            _embedder = SentenceTransformerEmbedder(path)
        except Exception as e:  # noqa: BLE001 — pacote ausente, rede bloqueada, modelo inexistente...
            _unavailable = f"{type(e).__name__}: {e}"
            log.warning("contingência sem LLM indisponível (%s); os blocos que falharem seguem como não classificados. "
                        "Para habilitar: pip install sentence-transformers e python scripts/download_bge_m3.py.", _unavailable)
        return _embedder


def unavailable_reason() -> str | None:
    return _unavailable


def _text(r: Record) -> str:
    parts = [r.description]
    if r.specifications:
        parts.append(r.specifications)
    if r.unit:
        parts.append(f"unidade: {r.unit}")
    if r.context:
        parts.append("contexto: " + " > ".join(r.context))
    return ". ".join(parts)


def _encode(embedder: Embedder, records: list[Record]) -> dict[str, list[float]]:
    """Vetores por id. Lote que falhar é refeito registro a registro; o registro que ainda falhar é pulado."""
    out: dict[str, list[float]] = {}
    for i in range(0, len(records), BATCH):
        chunk = records[i : i + BATCH]
        try:
            out.update(zip((r.id for r in chunk), embedder.encode([_text(r) for r in chunk])))
            continue
        except Exception as e:  # noqa: BLE001
            log.warning("embeddings: lote de %d registros falhou (%s); tentando um a um", len(chunk), e)
        for r in chunk:
            try:
                out[r.id] = embedder.encode([_text(r)])[0]
            except Exception as e:  # noqa: BLE001 — segue para o próximo registro
                log.warning("embeddings: registro %s pulado (%s)", r.id, e)
    return out


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def group_by_similarity(records: list[Record], suppliers: list[str], embedder: Embedder, threshold: float,
                        discipline: str = "") -> PhaseResultLLM:
    """Grupos por vizinho mais próximo mútuo entre fornecedores (no máximo um registro por fornecedor por grupo).

    Returns:
        PhaseResultLLM só com os grupos de 2+ fornecedores; registros sem par (ou sem vetor) ficam de fora e a
        consolidação os trata como não classificados.
    """
    vecs = _encode(embedder, records)
    regs = [r for r in records if r.id in vecs]
    by_sup: dict[str, list[Record]] = {}
    for r in regs:
        by_sup.setdefault(r.supplier, []).append(r)
    sups = [s for s in suppliers if s in by_sup] + [s for s in by_sup if s not in suppliers]

    # arestas: pares de vizinhos mais próximos mútuos entre dois fornecedores, acima do limiar
    edges: list[tuple[float, str, str]] = []
    for i, a in enumerate(sups):
        for b in sups[i + 1 :]:
            sim = {(x.id, y.id): _cos(vecs[x.id], vecs[y.id]) for x in by_sup[a] for y in by_sup[b]}
            best_a = {x.id: max(by_sup[b], key=lambda y: sim[x.id, y.id]).id for x in by_sup[a]}
            best_b = {y.id: max(by_sup[a], key=lambda x: sim[x.id, y.id]).id for y in by_sup[b]}
            edges += [(sim[x, y], x, y) for x, y in best_a.items() if best_b.get(y) == x and sim[x, y] >= threshold]

    # união das arestas, da mais forte para a mais fraca, sem repetir fornecedor no mesmo grupo
    supplier_of = {r.id: r.supplier for r in regs}
    comp: dict[str, set[str]] = {r.id: {r.id} for r in regs}
    sims: dict[int, list[float]] = {}
    for s, x, y in sorted(edges, reverse=True):
        cx, cy = comp[x], comp[y]
        if cx is cy or {supplier_of[i] for i in cx} & {supplier_of[i] for i in cy}:
            continue
        merged = cx | cy
        sims[id(merged)] = sims.pop(id(cx), []) + sims.pop(id(cy), []) + [s]
        for i in merged:
            comp[i] = merged

    order = {r.id: k for k, r in enumerate(records)}
    seen: set[int] = set()
    groups: list[GroupLLM] = []
    for r in regs:
        c = comp[r.id]
        if id(c) in seen or len(c) < 2:
            continue
        seen.add(id(c))
        ids = sorted(c, key=order.__getitem__)
        first = next(x for x in records if x.id == ids[0])
        sim = sum(sims[id(c)]) / len(sims[id(c)])
        sim_txt = f"{sim:.2f}".replace(".", ",")
        model = getattr(embedder, "name", "embeddings")
        groups.append(GroupLLM(
            group_id=f"E{len(groups) + 1:03d}", discipline=discipline or "Não classificado",
            category=first.context[0] if first.context else (discipline or "Não classificado"), subcategory="",
            nature="OUTRO", standard_description=first.description, record_ids=ids, equivalence_class="POSSIVEL_EQUIVALENCIA",
            relationship_type="1:1", financial_comparability="COMPARAVEL_COM_RESSALVAS", confidence_score=min(60, round(sim * 100)),
            technical_rationale=f"Agrupado por similaridade semântica ({model}, sem LLM; similaridade média {sim_txt}) porque a "
                                "chamada ao modelo de linguagem falhou. Confirme a equivalência antes de comparar preços.",
            divergences=[], coverage_undetermined=len(ids) < len(sups), absence_hypothesis="INDETERMINADO",
            absence_rationale="Não avaliado: agrupamento feito sem LLM." if len(ids) < len(sups) else "",
            needs_human_review=True, human_review_reason=f"Agrupado sem LLM ({model}, similaridade {sim_txt}); confirme a equivalência.",
            supplier_notes=[],
        ))
    return PhaseResultLLM(groups=groups, excluded_records=[], main_scope_divergences=[])
