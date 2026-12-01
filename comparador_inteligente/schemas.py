"""Contratos de dados: o que o modelo devolve (enxuto, só ids) e o JSON final consolidado pelo Python.

O modelo nunca copia preços, quantidades ou descrições: ele só referencia ids de registros. Todos os valores do JSON
final vêm da base original, o que impede números inventados e garante a rastreabilidade.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ClassificacaoEquivalencia = Literal[
    "EQUIVALENTE",
    "PARCIALMENTE_EQUIVALENTE",
    "POSSIVEL_EQUIVALENCIA",
    "EQUIVALENCIA_COMPOSTA",
    "NAO_EQUIVALENTE",
]
ClassificacaoCobertura = Literal["PRESENTE_NOS_TRES", "PRESENTE_EM_DOIS", "EXCLUSIVO_DE_UM", "COBERTURA_INDETERMINADA"]
TipoRelacionamento = Literal["1:1", "1:N", "N:1", "N:N", "1:0"]
Comparabilidade = Literal[
    "COMPARAVEL_DIRETAMENTE",
    "COMPARAVEL_APOS_CONVERSAO",
    "COMPARAVEL_POR_COMPOSICAO",
    "COMPARAVEL_COM_RESSALVAS",
    "NAO_COMPARAVEL",
]
TipoDivergencia = Literal[
    "ESCOPO",
    "ESPECIFICACAO_TECNICA",
    "MATERIAL",
    "QUANTITATIVO",
    "UNIDADE_MEDIDA",
    "COMPOSICAO",
    "PRECO_UNITARIO",
    "VALOR_TOTAL",
]
TipoRegistroExcluido = Literal[
    "CATEGORIA",
    "SUBCATEGORIA",
    "SUBTOTAL",
    "TOTAL_GERAL",
    "INSTRUCAO_PREENCHIMENTO",
    "ADMINISTRATIVO",
    "SEM_CONTEUDO",
    "OUTRO",
]
HipoteseAusencia = Literal[
    "INCORPORADO_EM_OUTRO_SERVICO",
    "AGRUPADO_EM_COMPOSICAO",
    "NOMENCLATURA_DIFERENTE",
    "FORA_DO_ESCOPO",
    "AUSENTE_DA_PROPOSTA",
    "INDETERMINADO",
]
NaturezaItem = Literal["SERVICO", "MATERIAL", "EQUIPAMENTO", "COMPOSICAO_DE_CUSTOS", "MAO_DE_OBRA", "VERBA", "OUTRO"]


# --------------------------------------------------------------------------- resposta do modelo
class DivergenciaLLM(BaseModel):
    tipo: TipoDivergencia
    descricao: str = Field(description="Diferença objetiva, citando os fornecedores envolvidos")


class ObservacaoFornecedorLLM(BaseModel):
    fornecedor: str
    observacao: str


class GrupoLLM(BaseModel):
    """Um grupo de comparação: itens equivalentes entre fornecedores ou um item sem correspondência."""

    id_grupo: str = Field(description="Identificador curto e único dentro da resposta, ex.: G001")
    disciplina: str
    categoria: str
    subcategoria: str
    natureza: NaturezaItem
    descricao_padronizada: str
    ids_registros: list[str] = Field(description="ids (campo 'id') de TODOS os registros do grupo, de qualquer fornecedor")
    classificacao_equivalencia: ClassificacaoEquivalencia
    tipo_relacionamento: TipoRelacionamento
    comparabilidade_financeira: Comparabilidade
    score_confianca: int = Field(description="0 a 100, heurístico")
    justificativa_tecnica: str
    divergencias_identificadas: list[DivergenciaLLM]
    cobertura_indeterminada: bool = Field(
        description="true quando a ausência num fornecedor pode ser incorporação/agrupamento em outro item dele"
    )
    hipotese_ausencia: HipoteseAusencia = Field(description="Para grupos sem correspondência em algum fornecedor")
    justificativa_ausencia: str
    requer_validacao_humana: bool
    motivo_validacao_humana: str
    observacoes_por_fornecedor: list[ObservacaoFornecedorLLM]


class RegistroExcluidoLLM(BaseModel):
    id_registro: str
    tipo_registro: TipoRegistroExcluido
    justificativa: str


class ResultadoFaseLLM(BaseModel):
    """Resposta do modelo para uma fase (ou para uma disciplina dentro da fase)."""

    grupos: list[GrupoLLM]
    registros_excluidos: list[RegistroExcluidoLLM]
    principais_divergencias_escopo: list[str] = Field(description="Até 8 frases objetivas sobre lacunas/diferenças de escopo")


class ClassificacaoRegistroLLM(BaseModel):
    id_registro: str
    disciplina: str


class ParticaoDisciplinasLLM(BaseModel):
    """Etapa 1 da análise em duas etapas (fases grandes): disciplina de cada registro."""

    registros: list[ClassificacaoRegistroLLM]


# --------------------------------------------------------------------------- JSON final (consolidado)
class Divergencia(BaseModel):
    tipo: str
    descricao: str
    origem: Literal["modelo", "calculo"] = "modelo"


class FornecedorNoGrupo(BaseModel):
    nome_fornecedor: str
    status_cobertura: Literal["PRESENTE", "NAO_LOCALIZADO"]
    ids_registros_originais: list[str] = Field(default_factory=list)
    ids_itens_originais: list[str] = Field(default_factory=list)
    descricoes_originais: list[str] = Field(default_factory=list)
    especificacoes_originais: list[str | None] = Field(default_factory=list)
    unidades_medida: list[str | None] = Field(default_factory=list)
    quantidades: list[float | None] = Field(default_factory=list)
    valores_unitarios: list[float | None] = Field(default_factory=list)
    valores_totais: list[float | None] = Field(default_factory=list)
    valor_total_composicao: float | None = None
    valor_total_incompleto: bool = False
    observacoes_tecnicas: str = ""


class GrupoComparacao(BaseModel):
    id_grupo_comparacao: str
    fase: str
    disciplina: str
    categoria: str
    subcategoria: str
    natureza: str
    descricao_padronizada: str
    classificacao_equivalencia: ClassificacaoEquivalencia
    classificacao_cobertura: ClassificacaoCobertura
    tipo_relacionamento: TipoRelacionamento
    comparabilidade_financeira: Comparabilidade
    score_confianca: int
    justificativa_tecnica: str
    divergencias_identificadas: list[Divergencia]
    requer_validacao_humana: bool
    motivos_validacao_humana: list[str]
    hipotese_ausencia: str = ""
    justificativa_ausencia: str = ""
    # calculados pelo Python a partir dos valores originais
    base_comparacao: Literal["PRECO_UNITARIO", "VALOR_TOTAL", "NAO_COMPARADO"] = "NAO_COMPARADO"
    menor_preco_comparavel: float | None = None
    fornecedor_menor_preco: str | None = None
    diferenca_percentual_maior_menor: float | None = None
    fornecedores: list[FornecedorNoGrupo]


class RegistroRastreabilidade(BaseModel):
    id_registro: str
    fase: str
    fornecedor: str
    id_item: str
    descricao: str
    unidade_medida: str | None
    qtd: float | None
    valor_unitario: float | None
    valor_total: float | None
    situacao: Literal["AGRUPADO", "EXCLUIDO", "AGREGADOR_HIERARQUICO"]
    id_grupo_comparacao: str | None = None
    tipo_registro: str
    justificativa: str
    arquivo_origem: str = ""


class AlertaConciliacao(BaseModel):
    fase: str
    fornecedor: str | None = None
    tipo: str
    descricao: str
    ids_registros: list[str] = Field(default_factory=list)


class TotaisFornecedorFase(BaseModel):
    fase: str
    fornecedor: str
    qtd_registros_base: int
    qtd_registros_agrupados: int
    qtd_registros_excluidos: int
    valor_agrupado: float
    valor_registros_excluidos_com_valor: float
    total_declarado: float | None = None
    diferenca_total_declarado: float | None = None


class AnaliseConsolidada(BaseModel):
    gerado_em: str
    base_origem: str
    modelo: str
    fornecedores: list[str]
    fases: list[str]
    grupos: list[GrupoComparacao]
    rastreabilidade: list[RegistroRastreabilidade]
    totais: list[TotaisFornecedorFase]
    alertas: list[AlertaConciliacao]
    divergencias_escopo_modelo: dict[str, list[str]]
    limitacoes: list[str]
    # BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE> (vazio em resultados antigos: deriva de base_origem)
    nome_resultado: str = ""
    arquivos_origem: list[str] = Field(default_factory=list)
    possui_precos: bool = True
