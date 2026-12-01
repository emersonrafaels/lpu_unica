/** Tipos das respostas da API do painel (comparador_inteligente/painel/app.py). */

export interface Provedor {
  nome: string;
  rotulo: string;
  credencial: boolean;
  variaveis: string[];
  modelos: string[];
}

export interface PainelConfig {
  versao: string;
  modelo: string;
  modelo_padrao: string;
  modelo_iara: string;
  iara_ativa: boolean;
  effort: string;
  max_paralelo: number;
  paralelizar_acima: number;
  max_registros_por_chamada: number;
  score_minimo_sem_validacao: number;
  ambiente_iara: string | null;
  provedores: Provedor[];
}

export interface ArquivoBase {
  nome: string;
  caminho: string;
  pasta: string;
  tamanho: number;
  modificado: string;
}

/** Resumo de uma base (GET /api/bases/info) para avisar antes de executar. */
export interface InfoBase {
  colunas?: string[];
  extras?: string[];
  registros?: number;
  fornecedores?: string[];
  fases?: string[];
  tem_precos?: boolean;
  fornecedor_pelo_arquivo?: boolean;
  fase_unica?: boolean;
  erro?: string;
}

export type StatusChamada = "na_fila" | "executando" | "concluida" | "checkpoint" | "falhou" | "interrompida";

export interface Chamada {
  fase: string;
  tarefa: string;
  rotulo: string;
  etapa: "particao" | "equivalencia";
  registros: number;
  status: StatusChamada;
  na_fila_s: number;
  inicio_s?: number;
  fim_s?: number;
  tokens_entrada?: number;
  tokens_saida?: number;
  modelo?: string;
  erro?: string;
}

export interface FaseProgresso {
  status: string;
  etapa?: string;
  modo?: string;
  chamadas_previstas: number;
  chamadas_concluidas: number;
  registros?: number;
  registros_base?: number;
  agregadores?: number;
  disciplinas?: number;
  duracao_s?: number;
  observacao?: string;
}

export interface Progresso {
  inicio: string;
  status: string;
  etapa: string;
  base?: string;
  modelo?: string;
  registros?: number;
  fornecedores?: string[];
  lista_fases?: string[];
  fases: Record<string, FaseProgresso>;
  tokens_entrada: number;
  tokens_saida: number;
  chamadas_api: number;
  chamadas_cache: number;
  falhas: string[];
  chamadas: Chamada[];
  decorrido_s: number;
  duracao_s?: number;
}

export type StatusExecucao = "executando" | "concluida" | "incompleta" | "interrompida" | "falhou";

export interface Execucao {
  id: string;
  status: StatusExecucao;
  erro: string | null;
  base: string;
  bases: string[];
  resultado_id: string;
  iniciado_em: string;
  decorrido_s: number;
  interrompendo: boolean;
  parametros: { modelo: string; effort: string; max_paralelo: number; paralelizar_acima: number; refazer: boolean; aba: string | null; base: string };
  progresso: Progresso;
  logs: { hora: string; nivel: string; msg: string }[];
}

export interface ResultadoResumoLista {
  id: string;
  /** BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE> */
  nome: string;
  possui_precos: boolean;
  arquivos_origem: string[];
  base: string;
  gerado_em: string;
  modelo: string;
  fornecedores: string[];
  fases: string[];
  grupos: number;
  validacao_humana: number;
  duracao_s: number | null;
  chamadas_api: number | null;
  chamadas_cache: number | null;
  tokens_entrada: number | null;
  tokens_saida: number | null;
}

export interface FornecedorFase {
  fornecedor: string;
  tem_precos: boolean;
  valor_analisado: number;
  total_declarado: number | null;
  diferenca_declarado: number | null;
  registros_base: number;
  registros_agrupados: number;
  registros_excluidos: number;
  valor_excluidos_com_valor: number;
  grupos_presente: number;
  exclusivos: number;
  valor_comparavel: number;
  pct_comparavel: number | null;
  vezes_menor_preco: number;
  excedente_sobre_menor_preco: number;
}

export interface ResumoFase {
  fase: string;
  grupos: number;
  grupos_comparados: number;
  validacao_humana: number;
  score_medio: number | null;
  por_classificacao: Record<string, number>;
  por_cobertura: Record<string, number>;
  por_comparabilidade: Record<string, number>;
  por_disciplina: Record<string, number>;
  alertas: number;
  fornecedores: FornecedorFase[];
}

export interface Oportunidade {
  fase: string;
  id_grupo: string;
  descricao: string;
  fornecedor: string;
  base: string;
  preco_fornecedor: number;
  menor_preco: number;
  fornecedor_menor_preco: string;
  excedente: number;
  diferenca_percentual: number | null;
}

export interface Exclusivo {
  fase: string;
  fornecedor: string;
  id_registro: string;
  id_item: string;
  descricao: string;
  categoria: string;
  qtd: number | null;
  unidade: string;
  valor_total: number | null;
  id_grupo: string;
  cobertura: string;
  justificativa: string;
  score: number;
}

export interface Alerta {
  fase: string;
  fornecedor: string | null;
  tipo: string;
  descricao: string;
  ids_registros: string[];
}

export interface Resumo {
  nome: string;
  possui_precos: boolean;
  arquivos_origem: string[];
  base: string;
  modelo: string;
  gerado_em: string;
  fornecedores: string[];
  fases: string[];
  geral: {
    registros: number;
    registros_agrupados: number;
    grupos: number;
    grupos_comparados: number;
    equivalentes: number;
    presentes_em_todos: number;
    exclusivos: number;
    validacao_humana: number;
    alertas: number;
    score_medio: number | null;
    excedente_total: number;
  };
  por_fase: ResumoFase[];
  oportunidades: Oportunidade[];
  maiores_divergencias: {
    fase: string;
    id_grupo: string;
    descricao: string;
    base: string;
    diferenca_percentual: number | null;
    menor_preco: number | null;
    fornecedor_menor_preco: string | null;
    classificacao: string;
  }[];
  exclusivos: Exclusivo[];
  validacao_humana: { fase: string; id_grupo: string; descricao: string; classificacao: string; comparabilidade: string; score: number; motivos: string[] }[];
  alertas: Alerta[];
  divergencias_escopo_modelo: Record<string, string[]>;
  limitacoes: string[];
}

export interface FornecedorNoGrupo {
  nome_fornecedor: string;
  status_cobertura: "PRESENTE" | "NAO_LOCALIZADO";
  ids_registros_originais: string[];
  ids_itens_originais: string[];
  descricoes_originais: string[];
  especificacoes_originais: (string | null)[];
  unidades_medida: (string | null)[];
  quantidades: (number | null)[];
  valores_unitarios: (number | null)[];
  valores_totais: (number | null)[];
  valor_total_composicao: number | null;
  valor_total_incompleto: boolean;
  observacoes_tecnicas: string;
}

export interface Grupo {
  id_grupo_comparacao: string;
  fase: string;
  disciplina: string;
  categoria: string;
  subcategoria: string;
  natureza: string;
  descricao_padronizada: string;
  classificacao_equivalencia: string;
  classificacao_cobertura: string;
  tipo_relacionamento: string;
  comparabilidade_financeira: string;
  score_confianca: number;
  justificativa_tecnica: string;
  divergencias_identificadas: { tipo: string; descricao: string; origem: string }[];
  requer_validacao_humana: boolean;
  motivos_validacao_humana: string[];
  hipotese_ausencia: string;
  justificativa_ausencia: string;
  base_comparacao: "PRECO_UNITARIO" | "VALOR_TOTAL" | "NAO_COMPARADO";
  menor_preco_comparavel: number | null;
  fornecedor_menor_preco: string | null;
  diferenca_percentual_maior_menor: number | null;
  fornecedores: FornecedorNoGrupo[];
}

export interface ResultadoCompleto {
  id: string;
  nome: string;
  resumo: Resumo;
  grupos: Grupo[];
  execucao: {
    duracao_s: number | null;
    chamadas_api: number | null;
    chamadas_cache: number | null;
    tokens_entrada: number | null;
    tokens_saida: number | null;
    chamadas: Chamada[] | null;
    lista_fases: string[] | null;
  };
}
