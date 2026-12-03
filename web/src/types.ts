/** Tipos das respostas da API do painel (smart_budget_comparator/panel/app.py). */

export interface ProviderInfo {
  name: string;
  label: string;
  has_credential: boolean;
  env_vars: string[];
  models: string[];
  /** modelos em grupos (recomendados primeiro; na IARA, depois por backend) */
  groups: { label: string; models: string[] }[];
}

export interface PanelConfig {
  version: string;
  model: string;
  default_model: string;
  iara_model: string;
  iara_active: boolean;
  effort: string;
  max_parallel: number;
  split_above: number;
  max_records_per_call: number;
  min_score_without_review: number;
  iara_environment: string | null;
  provider_list: ProviderInfo[];
}

export interface InputFile {
  name: string;
  path: string;
  folder: string;
  size: number;
  modified: string;
}

/** Resumo de uma base (GET /api/bases/info) para avisar antes de executar. */
export interface InfoBase {
  columns?: string[];
  extras?: string[];
  records?: number;
  suppliers?: string[];
  phases?: string[];
  has_prices?: boolean;
  supplier_from_file?: boolean;
  single_phase?: boolean;
  error?: string;
}

/** "fallback": a IA falhou e o bloco foi agrupado sem LLM (embeddings); "skipped": seguiu como não classificado. */
export type CallStatus = "queued" | "running" | "done" | "checkpoint" | "failed" | "interrupted" | "fallback" | "skipped";

export interface Call {
  phase: string;
  task: string;
  label: string;
  stage: "partition" | "equivalence";
  records: number;
  status: CallStatus;
  queued_s: number;
  start_s?: number;
  end_s?: number;
  input_tokens?: number;
  output_tokens?: number;
  model?: string;
  error?: string;
}

export interface PhaseProgress {
  status: string;
  stage?: string;
  mode?: string;
  expected_calls: number;
  done_calls: number;
  records?: number;
  input_records?: number;
  aggregators?: number;
  disciplines?: number;
  duration_s?: number;
  note?: string;
}

export interface Progress {
  start: string;
  status: string;
  stage: string;
  base?: string;
  model?: string;
  records?: number;
  suppliers?: string[];
  phase_list?: string[];
  phases: Record<string, PhaseProgress>;
  input_tokens: number;
  output_tokens: number;
  api_calls: number;
  cache_calls: number;
  failures: string[];
  calls: Call[];
  elapsed_s: number;
  duration_s?: number;
}

export type RunStatus = "running" | "done" | "incomplete" | "interrupted" | "failed";

export interface Run {
  id: string;
  status: RunStatus;
  error: string | null;
  base: string;
  bases: string[];
  result_id: string;
  started_at: string;
  elapsed_s: number;
  stopping: boolean;
  params: { model: string; effort: string; max_parallel: number; split_above: number; redo: boolean; sheet: string | null; base: string };
  progress: Progress;
  logs: { time: string; level: string; msg: string }[];
}

export interface ResultListItem {
  id: string;
  /** BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE> */
  name: string;
  has_prices: boolean;
  source_files: string[];
  base: string;
  generated_at: string;
  model: string;
  suppliers: string[];
  phases: string[];
  groups: number;
  human_review: number;
  duration_s: number | null;
  api_calls: number | null;
  cache_calls: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
}

export interface SupplierPhase {
  supplier: string;
  has_prices: boolean;
  analyzed_value: number;
  declared_total: number | null;
  declared_diff: number | null;
  input_records: number;
  grouped_records: number;
  excluded_records: number;
  excluded_value: number;
  groups_present: number;
  exclusives: number;
  comparable_value: number;
  comparable_pct: number | null;
  lowest_price_count: number;
  excess_over_lowest: number;
}

/** Indicadores de um escopo: "Todas as fases" (key "all") ou uma fase (key = nome da fase). */
export interface PhaseSummary {
  key: string;
  /** rótulo do escopo ("Todas as fases", "Fase 1"...) */
  phase: string;
  phases: string[];
  records: number;
  grouped_records: number;
  groups: number;
  compared_groups: number;
  /** funil encadeado: cada etapa é subconjunto da anterior */
  funnel: { services: number; multi_supplier: number; same_service: number; price_compared: number };
  coverage: { all_suppliers: number; some_suppliers: number; one_supplier: number };
  exclusives: number;
  total_excess: number;
  opportunities_count: number;
  cheapest_supplier: string | null;
  cheapest_value: number | null;
  priciest_supplier: string | null;
  priciest_value: number | null;
  human_review: number;
  avg_score: number | null;
  per_equivalence: Record<string, number>;
  per_coverage: Record<string, number>;
  per_comparability: Record<string, number>;
  per_discipline: Record<string, number>;
  alerts: number;
  suppliers: SupplierPhase[];
}

export interface Opportunity {
  phase: string;
  group_id: string;
  description: string;
  supplier: string;
  base: string;
  supplier_price: number;
  lowest_price: number;
  lowest_price_supplier: string;
  excess: number;
  diff_pct: number | null;
}

export interface Exclusive {
  phase: string;
  supplier: string;
  record_id: string;
  item_id: string;
  description: string;
  category: string;
  qty: number | null;
  unit: string;
  total_price: number | null;
  group_id: string;
  coverage: string;
  rationale: string;
  score: number;
}

export interface Alert {
  phase: string;
  supplier: string | null;
  kind: string;
  description: string;
  record_ids: string[];
}

export interface Summary {
  name: string;
  /** nome do case (projeto/obra) informado ao executar; vazio se não houver */
  case_name?: string;
  has_prices: boolean;
  source_files: string[];
  base: string;
  model: string;
  generated_at: string;
  suppliers: string[];
  phases: string[];
  overall: {
    records: number;
    grouped_records: number;
    groups: number;
    compared_groups: number;
    equivalent: number;
    present_in_all: number;
    exclusives: number;
    human_review: number;
    alerts: number;
    avg_score: number | null;
    total_excess: number;
  };
  per_phase: PhaseSummary[];
  /** seletor de escopo: "Todas as fases" (se houver mais de uma) e cada fase */
  scopes: PhaseSummary[];
  opportunities: Opportunity[];
  largest_differences: {
    phase: string;
    group_id: string;
    description: string;
    base: string;
    diff_pct: number | null;
    lowest_price: number | null;
    lowest_price_supplier: string | null;
    classification: string;
  }[];
  exclusives: Exclusive[];
  human_review: { phase: string; group_id: string; description: string; classification: string; comparability: string; score: number; reasons: string[] }[];
  alerts: Alert[];
  model_scope_divergences: Record<string, string[]>;
  limitations: string[];
}

export interface SupplierInGroup {
  supplier_name: string;
  coverage_status: "PRESENTE" | "NAO_LOCALIZADO";
  original_record_ids: string[];
  original_item_ids: string[];
  original_descriptions: string[];
  original_specifications: (string | null)[];
  units: (string | null)[];
  quantities: (number | null)[];
  unit_prices: (number | null)[];
  total_prices: (number | null)[];
  composition_total: number | null;
  composition_incomplete: boolean;
  technical_notes: string;
}

export interface Group {
  comparison_group_id: string;
  phase: string;
  discipline: string;
  category: string;
  subcategory: string;
  nature: string;
  standard_description: string;
  equivalence_class: string;
  coverage_class: string;
  relationship_type: string;
  financial_comparability: string;
  confidence_score: number;
  technical_rationale: string;
  divergences: { kind: string; description: string; origin: string }[];
  needs_human_review: boolean;
  human_review_reasons: string[];
  absence_hypothesis: string;
  absence_rationale: string;
  comparison_basis: "PRECO_UNITARIO" | "VALOR_TOTAL" | "NAO_COMPARADO";
  lowest_comparable_price: number | null;
  lowest_price_supplier: string | null;
  max_min_diff_pct: number | null;
  suppliers: SupplierInGroup[];
}

export interface FullResult {
  id: string;
  name: string;
  summary: Summary;
  groups: Group[];
  run: {
    duration_s: number | null;
    api_calls: number | null;
    cache_calls: number | null;
    input_tokens: number | null;
    output_tokens: number | null;
    calls: Call[] | null;
    phase_list: string[] | null;
  };
}

/** Execução registrada em output/<resultado>/runs.json (ou o progress.json de pastas antigas). */
export interface SavedRun {
  run_id?: string;
  started_at: string;
  model?: string;
  status?: string;
  effort?: string;
  split_above?: number;
  max_records_per_call?: number;
  reuse?: string;
  api_calls?: number;
  cache_calls?: number;
  other_model_calls?: number;
  duration_s?: number;
  fallbacks?: number;
}

/** GET /api/checkpoints: o que já foi rodado para o resultado das bases escolhidas. */
export interface CheckpointInfo {
  result_id: string;
  exists: boolean;
  calls: number;
  /** checkpoints de versões antigas do código (não reaproveitáveis) */
  obsolete?: number;
  models: { model: string; calls: number; last_saved: string }[];
  runs: SavedRun[];
}
