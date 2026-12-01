const fmt = (digits: number) => new Intl.NumberFormat("pt-BR", { minimumFractionDigits: digits, maximumFractionDigits: digits });

/** Número pt-BR ("—" para nulo). */
export const num = (v: number | null | undefined, digits = 0) => (v == null || Number.isNaN(v) ? "—" : fmt(digits).format(v));

/** Valor em reais. */
export const brl = (v: number | null | undefined) =>
  v == null ? "—" : v.toLocaleString("pt-BR", { style: "currency", currency: "BRL", minimumFractionDigits: 2 });

/** Valor em reais abreviado (R$ 1,2 mi). */
export const brlCurto = (v: number | null | undefined) => {
  if (v == null) return "—";
  const a = Math.abs(v);
  if (a >= 1e6) return `R$ ${num(v / 1e6, 2)} mi`;
  if (a >= 1e3) return `R$ ${num(v / 1e3, 1)} mil`;
  return brl(v);
};

/** Fração 0–1 como porcentagem. */
export const pct = (v: number | null | undefined, digits = 1) => (v == null ? "—" : `${fmt(digits).format(v * 100)}%`);

/** Data e hora locais. */
export const dataHora = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "—";

/** Duração legível em segundos: "42 s", "3 min 07 s". */
export function duracao(s: number | null | undefined): string {
  if (s == null) return "—";
  if (s < 60) return `${num(s, s < 10 ? 1 : 0)} s`;
  const m = Math.floor(s / 60);
  return `${m} min ${String(Math.round(s - m * 60)).padStart(2, "0")} s`;
}

/** Tamanho de arquivo. */
export const bytes = (n: number) => (n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${num(n / 1024, 0)} KB` : `${num(n / 1024 ** 2, 1)} MB`);

type Tom = "bom" | "atencao" | "critico" | "neutro" | "info";

/** Rótulo e tom (cor de status) de cada classificação da análise. */
export const CLASSES: Record<string, { rotulo: string; tom: Tom }> = {
  EQUIVALENTE: { rotulo: "Equivalente", tom: "bom" },
  EQUIVALENCIA_COMPOSTA: { rotulo: "Equivalência composta", tom: "bom" },
  PARCIALMENTE_EQUIVALENTE: { rotulo: "Parcialmente equivalente", tom: "atencao" },
  POSSIVEL_EQUIVALENCIA: { rotulo: "Possível equivalência", tom: "atencao" },
  NAO_EQUIVALENTE: { rotulo: "Não equivalente", tom: "neutro" },
  PRESENTE_NOS_TRES: { rotulo: "Presente em todos", tom: "bom" },
  PRESENTE_EM_DOIS: { rotulo: "Presente em dois", tom: "atencao" },
  EXCLUSIVO_DE_UM: { rotulo: "Exclusivo de um", tom: "critico" },
  COBERTURA_INDETERMINADA: { rotulo: "Cobertura indeterminada", tom: "atencao" },
  COMPARAVEL_DIRETAMENTE: { rotulo: "Comparável diretamente", tom: "bom" },
  COMPARAVEL_POR_COMPOSICAO: { rotulo: "Comparável por composição", tom: "bom" },
  COMPARAVEL_APOS_CONVERSAO: { rotulo: "Comparável após conversão", tom: "atencao" },
  COMPARAVEL_COM_RESSALVAS: { rotulo: "Comparável com ressalvas", tom: "atencao" },
  NAO_COMPARAVEL: { rotulo: "Não comparável", tom: "neutro" },
  PRECO_UNITARIO: { rotulo: "Preço unitário", tom: "info" },
  VALOR_TOTAL: { rotulo: "Valor total", tom: "info" },
  NAO_COMPARADO: { rotulo: "Não comparado", tom: "neutro" },
};

export const ORDEM_CLASSIFICACAO = ["EQUIVALENTE", "EQUIVALENCIA_COMPOSTA", "PARCIALMENTE_EQUIVALENTE", "POSSIVEL_EQUIVALENCIA", "NAO_EQUIVALENTE"];
export const ORDEM_COBERTURA = ["PRESENTE_NOS_TRES", "PRESENTE_EM_DOIS", "COBERTURA_INDETERMINADA", "EXCLUSIVO_DE_UM"];
export const ORDEM_COMPARABILIDADE = [
  "COMPARAVEL_DIRETAMENTE",
  "COMPARAVEL_POR_COMPOSICAO",
  "COMPARAVEL_APOS_CONVERSAO",
  "COMPARAVEL_COM_RESSALVAS",
  "NAO_COMPARAVEL",
];

/** Cor de cada tom (variáveis do tema). */
export const COR_TOM: Record<Tom, string> = {
  bom: "var(--good)",
  atencao: "var(--warning)",
  critico: "var(--critical)",
  neutro: "var(--neutral)",
  info: "var(--accent)",
};

/** O que significa cada classificação (dicas das etiquetas, legendas e filtros). */
export const DESCRICOES: Record<string, string> = {
  EQUIVALENTE: "Mesmo serviço nos fornecedores: escopo, especificação e unidade compatíveis. O preço é comparado diretamente.",
  EQUIVALENCIA_COMPOSTA:
    "O mesmo serviço aparece dividido em itens diferentes (1:N, N:1 ou N:N). Compara-se o valor total da composição de cada fornecedor.",
  PARCIALMENTE_EQUIVALENTE: "Serviços parecidos, mas com diferença relevante de escopo, especificação ou material. O preço não é apontado como menor.",
  POSSIVEL_EQUIVALENCIA: "Indícios de equivalência, mas sem informação suficiente para confirmar. Vai para validação humana.",
  NAO_EQUIVALENTE: "Item sem correspondente técnico nos demais fornecedores.",
  PRESENTE_NOS_TRES: "O serviço foi localizado em todos os fornecedores da fase.",
  PRESENTE_EM_DOIS: "O serviço foi localizado em apenas dois fornecedores.",
  EXCLUSIVO_DE_UM: "Só um fornecedor tem o serviço, sem indício de que os demais o tenham incorporado em outro item.",
  COBERTURA_INDETERMINADA: "Só um fornecedor lista o serviço, mas ele pode estar incluído em outro item dos demais (ex.: verba, composição maior).",
  COMPARAVEL_DIRETAMENTE: "Mesma unidade e escopo: os preços unitários podem ser comparados lado a lado.",
  COMPARAVEL_POR_COMPOSICAO: "Comparação pelo valor total da composição (soma dos itens de cada fornecedor).",
  COMPARAVEL_APOS_CONVERSAO: "Unidades diferentes (ex.: m² × un). Exige conversão, que não é feita automaticamente: vai para validação humana.",
  COMPARAVEL_COM_RESSALVAS: "Há diferenças de escopo ou especificação que afetam o preço. Compare com cautela.",
  NAO_COMPARAVEL: "Não há base para comparar preços (item exclusivo, valor ausente ou escopo incompatível).",
  PRECO_UNITARIO: "Comparado pelo preço unitário (um item por fornecedor, mesma unidade).",
  VALOR_TOTAL: "Comparado pelo valor total do grupo (composições ou preço unitário ausente com quantidades iguais).",
  NAO_COMPARADO: "O sistema não comparou preços neste grupo: falta equivalência confirmada, unidade compatível ou valor.",
};

export const rotulo = (cod: string) => CLASSES[cod]?.rotulo ?? cod;
export const descricao = (cod: string) => DESCRICOES[cod] ?? "";
export const corDe = (cod: string) => COR_TOM[CLASSES[cod]?.tom ?? "neutro"];

/** Cor categórica de cada fornecedor (na ordem da base). */
const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)"];
export const corFornecedor = (fornecedores: string[], nome: string) => SERIES[Math.max(0, fornecedores.indexOf(nome)) % SERIES.length];

/** Rótulo de etapa e de status de chamada. */
export const STATUS_CHAMADA: Record<string, { rotulo: string; cor: string }> = {
  na_fila: { rotulo: "Na fila", cor: "var(--surface-3)" },
  executando: { rotulo: "Executando", cor: "var(--accent)" },
  concluida: { rotulo: "Concluída", cor: "var(--good)" },
  checkpoint: { rotulo: "Checkpoint", cor: "var(--neutral)" },
  falhou: { rotulo: "Falhou", cor: "var(--critical)" },
  interrompida: { rotulo: "Interrompida", cor: "var(--warning)" },
};

export const STATUS_EXECUCAO: Record<string, { rotulo: string; tom: Tom }> = {
  executando: { rotulo: "Em andamento", tom: "info" },
  concluida: { rotulo: "Concluída", tom: "bom" },
  incompleta: { rotulo: "Incompleta (retomável)", tom: "atencao" },
  interrompida: { rotulo: "Interrompida (retomável)", tom: "atencao" },
  falhou: { rotulo: "Falhou", tom: "critico" },
};
