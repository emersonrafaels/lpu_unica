const fmt = (digits: number) => new Intl.NumberFormat("pt-BR", { minimumFractionDigits: digits, maximumFractionDigits: digits });

/** Número pt-BR ("—" para nulo). */
export const num = (v: number | null | undefined, digits = 0) => (v == null || Number.isNaN(v) ? "—" : fmt(digits).format(v));

/** Valor em reais. */
export const brl = (v: number | null | undefined) =>
  v == null ? "—" : v.toLocaleString("pt-BR", { style: "currency", currency: "BRL", minimumFractionDigits: 2 });

/** Valor em reais abreviado (R$ 1,2 mi). */
export const brlShort = (v: number | null | undefined) => {
  if (v == null) return "—";
  const a = Math.abs(v);
  if (a >= 1e6) return `R$ ${num(v / 1e6, 2)} mi`;
  if (a >= 1e3) return `R$ ${num(v / 1e3, 1)} mil`;
  return brl(v);
};

/** Fração 0–1 como porcentagem. */
export const pct = (v: number | null | undefined, digits = 1) => (v == null ? "—" : `${fmt(digits).format(v * 100)}%`);

/** Data e hora locais. */
export const dateTime = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "—";

/** Duração legível em segundos: "42 s", "3 min 07 s". */
export function duration(s: number | null | undefined): string {
  if (s == null) return "—";
  if (s < 60) return `${num(s, s < 10 ? 1 : 0)} s`;
  const m = Math.floor(s / 60);
  return `${m} min ${String(Math.round(s - m * 60)).padStart(2, "0")} s`;
}

/** Tamanho de arquivo. */
export const bytes = (n: number) => (n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${num(n / 1024, 0)} KB` : `${num(n / 1024 ** 2, 1)} MB`);

type Tone = "good" | "warning" | "critical" | "neutral" | "info";

/** Rótulo e tom (cor de status) de cada classificação da análise. */
export const CLASSES: Record<string, { label: string; tone: Tone }> = {
  EQUIVALENTE: { label: "Equivalente", tone: "good" },
  EQUIVALENCIA_COMPOSTA: { label: "Equivalência composta", tone: "good" },
  PARCIALMENTE_EQUIVALENTE: { label: "Parcialmente equivalente", tone: "warning" },
  POSSIVEL_EQUIVALENCIA: { label: "Possível equivalência", tone: "warning" },
  NAO_EQUIVALENTE: { label: "Não equivalente", tone: "critical" },
  PRESENTE_NOS_TRES: { label: "Presente nos três", tone: "good" },
  PRESENTE_EM_DOIS: { label: "Presente em dois", tone: "warning" },
  EXCLUSIVO_DE_UM: { label: "Exclusivo de um", tone: "critical" },
  COBERTURA_INDETERMINADA: { label: "Cobertura indeterminada", tone: "neutral" },
  COMPARAVEL_DIRETAMENTE: { label: "Comparável diretamente", tone: "good" },
  COMPARAVEL_POR_COMPOSICAO: { label: "Comparável por composição", tone: "good" },
  COMPARAVEL_APOS_CONVERSAO: { label: "Comparável após conversão", tone: "warning" },
  COMPARAVEL_COM_RESSALVAS: { label: "Comparável com ressalvas", tone: "warning" },
  NAO_COMPARAVEL: { label: "Não comparável", tone: "critical" },
  PRECO_UNITARIO: { label: "Preço unitário", tone: "info" },
  VALOR_TOTAL: { label: "Valor total", tone: "info" },
  NAO_COMPARADO: { label: "Não comparado", tone: "neutral" },
};

export const EQUIVALENCE_ORDER = ["EQUIVALENTE", "EQUIVALENCIA_COMPOSTA", "PARCIALMENTE_EQUIVALENTE", "POSSIVEL_EQUIVALENCIA", "NAO_EQUIVALENTE"];
export const COVERAGE_ORDER = ["PRESENTE_NOS_TRES", "PRESENTE_EM_DOIS", "COBERTURA_INDETERMINADA", "EXCLUSIVO_DE_UM"];
export const COMPARABILITY_ORDER = [
  "COMPARAVEL_DIRETAMENTE",
  "COMPARAVEL_POR_COMPOSICAO",
  "COMPARAVEL_APOS_CONVERSAO",
  "COMPARAVEL_COM_RESSALVAS",
  "NAO_COMPARAVEL",
];

/** Cor de cada tom (variáveis do tema). */
export const TONE_COLOR: Record<Tone, string> = {
  good: "var(--good)",
  warning: "var(--warning)",
  critical: "var(--critical)",
  neutral: "var(--neutral)",
  info: "var(--accent)",
};

/** O que significa cada classificação (dicas das etiquetas, legendas e filtros). */
export const DESCRIPTIONS: Record<string, string> = {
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

export const label = (code: string) => CLASSES[code]?.label ?? code;
export const description = (code: string) => DESCRIPTIONS[code] ?? "";
export const colorOf = (code: string) => TONE_COLOR[CLASSES[code]?.tone ?? "neutral"];

/** Cor categórica de cada fornecedor (na ordem da base). */
const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)"];
export const supplierColor = (suppliers: string[], name: string) => SERIES[Math.max(0, suppliers.indexOf(name)) % SERIES.length];

/** Rótulo de etapa e de status de chamada. */
export const CALL_STATUS: Record<string, { label: string; color: string }> = {
  queued: { label: "Na fila", color: "var(--surface-3)" },
  running: { label: "Executando", color: "var(--accent)" },
  done: { label: "Concluída", color: "var(--good)" },
  checkpoint: { label: "Checkpoint", color: "var(--neutral)" },
  failed: { label: "Falhou", color: "var(--critical)" },
  interrupted: { label: "Interrompida", color: "var(--warning)" },
  fallback: { label: "Sem IA (contingência)", color: "var(--serious)" },
  skipped: { label: "Pulada (não classificada)", color: "var(--neutral)" },
};

export const RUN_STATUS: Record<string, { label: string; tone: Tone }> = {
  running: { label: "Em andamento", tone: "info" },
  done: { label: "Concluída", tone: "good" },
  incomplete: { label: "Incompleta (retomável)", tone: "warning" },
  interrupted: { label: "Interrompida (retomável)", tone: "warning" },
  failed: { label: "Falhou", tone: "critical" },
};
