"""Contingência sem LLM: agrupamento por similaridade de embeddings (embedder falso, sem baixar modelo)."""

from __future__ import annotations

from smart_budget_comparator.fallback import group_by_similarity
from smart_budget_comparator.loader import Record

SUPPLIERS = ["Alfa", "Beta", "Gama"]


def _rec(rid: str, supplier: str, desc: str) -> Record:
    return Record(id=rid, supplier=supplier, phase="Fase 1", item_id=rid, description=desc, specifications=None, unit="m2",
                  qty=1.0, unit_price=None, total_price=None, source_row=int(rid[1:]))


class ByKeyword:
    """Vetor pela palavra-chave da descrição; ids em `broken` falham ao vetorizar."""

    name = "falso"

    def __init__(self, broken: set[str] = frozenset()):
        self.broken = broken

    def encode(self, texts):
        out = []
        for t in texts:
            if any(b in t for b in self.broken):
                raise RuntimeError("falha simulada")
            out.append([1.0 if "pintura" in t else 0.0, 1.0 if "piso" in t else 0.0, 1.0 if "forro" in t else 0.0, 0.1])
        return out


def test_mutual_neighbors_one_per_supplier():
    regs = [_rec("A1", "Alfa", "pintura acrílica"), _rec("A2", "Alfa", "piso vinílico"),
            _rec("B1", "Beta", "pintura látex"), _rec("B2", "Beta", "pintura de teto"),
            _rec("C1", "Gama", "piso laminado"), _rec("C2", "Gama", "forro de gesso")]
    res = group_by_similarity(regs, SUPPLIERS, ByKeyword(), threshold=0.8, discipline="Acabamentos")
    groups = [sorted(g.record_ids) for g in res.groups]
    assert ["A1", "B1"] in groups  # B2 também é pintura, mas só um por fornecedor
    assert ["A2", "C1"] in groups
    assert all("C2" not in g for g in groups)  # forro sem par: fica de fora (vira não classificado)
    for g in res.groups:
        assert g.equivalence_class == "POSSIVEL_EQUIVALENCIA" and g.needs_human_review and g.confidence_score <= 60
        assert len({r[0] for r in g.record_ids}) == len(g.record_ids)


def test_threshold_blocks_weak_matches():
    regs = [_rec("A1", "Alfa", "pintura"), _rec("B1", "Beta", "piso")]
    assert group_by_similarity(regs, SUPPLIERS, ByKeyword(), threshold=0.8).groups == []


def test_record_that_fails_to_embed_is_skipped():
    regs = [_rec("A1", "Alfa", "pintura acrílica"), _rec("B1", "Beta", "pintura especial"), _rec("C1", "Gama", "pintura látex")]
    res = group_by_similarity(regs, SUPPLIERS, ByKeyword(broken={"especial"}), threshold=0.8)
    assert [sorted(g.record_ids) for g in res.groups] == [["A1", "C1"]]
