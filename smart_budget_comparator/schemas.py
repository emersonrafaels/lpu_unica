"""Contratos de dados: o que o modelo devolve (enxuto, só ids) e o JSON final consolidado pelo Python.

O modelo nunca copia preços, quantidades ou descrições: ele só referencia ids de registros. Todos os valores do JSON
final vêm da base original, o que impede números inventados e garante a rastreabilidade.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

EquivalenceClass = Literal[
    "EQUIVALENTE",
    "PARCIALMENTE_EQUIVALENTE",
    "POSSIVEL_EQUIVALENCIA",
    "EQUIVALENCIA_COMPOSTA",
    "NAO_EQUIVALENTE",
]
CoverageClass = Literal["PRESENTE_NOS_TRES", "PRESENTE_EM_DOIS", "EXCLUSIVO_DE_UM", "COBERTURA_INDETERMINADA"]
RelationshipType = Literal["1:1", "1:N", "N:1", "N:N", "1:0"]
Comparability = Literal[
    "COMPARAVEL_DIRETAMENTE",
    "COMPARAVEL_APOS_CONVERSAO",
    "COMPARAVEL_POR_COMPOSICAO",
    "COMPARAVEL_COM_RESSALVAS",
    "NAO_COMPARAVEL",
]
DivergenceType = Literal[
    "ESCOPO",
    "ESPECIFICACAO_TECNICA",
    "MATERIAL",
    "QUANTITATIVO",
    "UNIDADE_MEDIDA",
    "COMPOSICAO",
    "PRECO_UNITARIO",
    "VALOR_TOTAL",
]
ExcludedRecordType = Literal[
    "CATEGORIA",
    "SUBCATEGORIA",
    "SUBTOTAL",
    "TOTAL_GERAL",
    "INSTRUCAO_PREENCHIMENTO",
    "ADMINISTRATIVO",
    "SEM_CONTEUDO",
    "OUTRO",
]
AbsenceHypothesis = Literal[
    "INCORPORADO_EM_OUTRO_SERVICO",
    "AGRUPADO_EM_COMPOSICAO",
    "NOMENCLATURA_DIFERENTE",
    "FORA_DO_ESCOPO",
    "AUSENTE_DA_PROPOSTA",
    "INDETERMINADO",
]
ItemNature = Literal["SERVICO", "MATERIAL", "EQUIPAMENTO", "COMPOSICAO_DE_CUSTOS", "MAO_DE_OBRA", "VERBA", "OUTRO"]


# --------------------------------------------------------------------------- resposta do modelo
class DivergenceLLM(BaseModel):
    kind: DivergenceType
    description: str = Field(description="Diferença objetiva, citando os fornecedores envolvidos")


class SupplierNoteLLM(BaseModel):
    supplier: str
    note: str


class GroupLLM(BaseModel):
    """Um grupo de comparação: itens equivalentes entre fornecedores ou um item sem correspondência."""

    group_id: str = Field(description="Identificador curto e único dentro da resposta, ex.: G001")
    discipline: str
    category: str
    subcategory: str
    nature: ItemNature
    standard_description: str
    record_ids: list[str] = Field(description="ids (campo 'id') de TODOS os registros do grupo, de qualquer fornecedor")
    equivalence_class: EquivalenceClass
    relationship_type: RelationshipType
    financial_comparability: Comparability
    confidence_score: int = Field(description="0 a 100, heurístico")
    technical_rationale: str
    divergences: list[DivergenceLLM]
    coverage_undetermined: bool = Field(
        description="true quando a ausência num fornecedor pode ser incorporação/agrupamento em outro item dele"
    )
    absence_hypothesis: AbsenceHypothesis = Field(description="Para grupos sem correspondência em algum fornecedor")
    absence_rationale: str
    needs_human_review: bool
    human_review_reason: str
    supplier_notes: list[SupplierNoteLLM]


class ExcludedRecordLLM(BaseModel):
    record_id: str
    record_type: ExcludedRecordType
    rationale: str


class PhaseResultLLM(BaseModel):
    """Resposta do modelo para uma fase (ou para uma disciplina dentro da fase)."""

    groups: list[GroupLLM]
    excluded_records: list[ExcludedRecordLLM]
    main_scope_divergences: list[str] = Field(description="Até 8 frases objetivas sobre lacunas/diferenças de escopo")


class RecordDisciplineLLM(BaseModel):
    record_id: str
    discipline: str


class DisciplinePartitionLLM(BaseModel):
    """Etapa 1 da análise em duas etapas (fases grandes): disciplina de cada registro."""

    records: list[RecordDisciplineLLM]


# --------------------------------------------------------------------------- JSON final (consolidado)
class Divergence(BaseModel):
    kind: str
    description: str
    origin: Literal["model", "computed"] = "model"


class SupplierInGroup(BaseModel):
    supplier_name: str
    coverage_status: Literal["PRESENTE", "NAO_LOCALIZADO"]
    original_record_ids: list[str] = Field(default_factory=list)
    original_item_ids: list[str] = Field(default_factory=list)
    original_descriptions: list[str] = Field(default_factory=list)
    original_specifications: list[str | None] = Field(default_factory=list)
    units: list[str | None] = Field(default_factory=list)
    quantities: list[float | None] = Field(default_factory=list)
    unit_prices: list[float | None] = Field(default_factory=list)
    total_prices: list[float | None] = Field(default_factory=list)
    composition_total: float | None = None
    composition_incomplete: bool = False
    technical_notes: str = ""


class ComparisonGroup(BaseModel):
    comparison_group_id: str
    phase: str
    discipline: str
    category: str
    subcategory: str
    nature: str
    standard_description: str
    equivalence_class: EquivalenceClass
    coverage_class: CoverageClass
    relationship_type: RelationshipType
    financial_comparability: Comparability
    confidence_score: int
    technical_rationale: str
    divergences: list[Divergence]
    needs_human_review: bool
    human_review_reasons: list[str]
    absence_hypothesis: str = ""
    absence_rationale: str = ""
    # calculados pelo Python a partir dos valores originais
    comparison_basis: Literal["PRECO_UNITARIO", "VALOR_TOTAL", "NAO_COMPARADO"] = "NAO_COMPARADO"
    lowest_comparable_price: float | None = None
    lowest_price_supplier: str | None = None
    max_min_diff_pct: float | None = None
    suppliers: list[SupplierInGroup]


class TraceRecord(BaseModel):
    record_id: str
    phase: str
    supplier: str
    item_id: str
    description: str
    unit: str | None
    qty: float | None
    unit_price: float | None
    total_price: float | None
    disposition: Literal["AGRUPADO", "EXCLUIDO", "AGREGADOR_HIERARQUICO"]
    comparison_group_id: str | None = None
    record_type: str
    rationale: str
    source_file: str = ""


class ReconciliationAlert(BaseModel):
    phase: str
    supplier: str | None = None
    kind: str
    description: str
    record_ids: list[str] = Field(default_factory=list)


class SupplierPhaseTotals(BaseModel):
    phase: str
    supplier: str
    input_records: int
    grouped_records: int
    excluded_record_count: int
    grouped_value: float
    excluded_records_value: float
    declared_total: float | None = None
    declared_total_diff: float | None = None


class ConsolidatedAnalysis(BaseModel):
    generated_at: str
    source_input: str
    model: str
    suppliers: list[str]
    phases: list[str]
    groups: list[ComparisonGroup]
    traceability: list[TraceRecord]
    totals: list[SupplierPhaseTotals]
    alerts: list[ReconciliationAlert]
    model_scope_divergences: dict[str, list[str]]
    limitations: list[str]
    # BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE> (vazio em resultados antigos: deriva de source_input)
    result_name: str = ""
    source_files: list[str] = Field(default_factory=list)
    has_prices: bool = True
    # nome do case (projeto/obra) informado pelo usuário; aparece no título do relatório e do painel
    case_name: str = ""
