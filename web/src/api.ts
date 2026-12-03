import { useCallback, useEffect, useState } from "react";
import type { InputFile, Run, InfoBase, PanelConfig, FullResult, ResultListItem, CheckpointInfo } from "./types";

/** Chama a API e devolve o JSON; erros HTTP viram `Error` com o `detail` da API. */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, { headers: { "Content-Type": "application/json" }, ...init });
  if (!r.ok) {
    let detail = `${r.status} ${r.statusText}`;
    try {
      const body = await r.json();
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* corpo sem JSON */
    }
    throw new Error(detail);
  }
  return r.json() as Promise<T>;
}

const post = <T,>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export interface RunParams {
  /** uma ou várias bases (juntadas na análise) */
  bases: string[];
  /** nome do resultado, sem o prefixo BASE_RESULTADO_MATCH_CONTEXTUAL_ (vazio = derivado das bases) */
  name: string | null;
  /** nome do case (projeto/obra) exibido no título do relatório e do painel */
  case_name?: string | null;
  sheet: string | null;
  model: string | null;
  effort: string | null;
  max_parallel: number | null;
  split_above: number | null;
  /** registros por chamada; null = o do settings.toml (reusar uma execução usa o valor dela) */
  max_records_per_call?: number | null;
  redo: boolean;
  /** any_model: reaproveita checkpoints de qualquer modelo; same_model: só do modelo escolhido; none: do zero */
  reuse?: "any_model" | "same_model" | "none";
  simulated: string | null;
}

const enc = encodeURIComponent;

export const api = {
  config: () => request<PanelConfig>("/config"),
  bases: () => request<{ bases: InputFile[]; simulated: InputFile[] }>("/bases"),
  sheets: (path: string) => request<string[]>(`/bases/sheets?path=${enc(path)}`),
  info: (path: string, sheet?: string | null) => request<InfoBase>(`/bases/info?path=${enc(path)}${sheet ? `&sheet=${enc(sheet)}` : ""}`),
  resultName: (bases: string[], name?: string | null) =>
    request<{ name: string }>(`/result-name?${bases.map((b) => `bases=${enc(b)}`).join("&")}${name ? `&name=${enc(name)}` : ""}`),
  upload: (name: string, contentBase64: string) => post<InputFile>("/bases/upload", { name, content_base64: contentBase64 }),
  setCase: (id: string, case_name: string) => request<{ id: string; case_name: string }>(`/results/${enc(id)}/case`, { method: "PUT", body: JSON.stringify({ case_name }) }),
  start: (p: RunParams) => post<Run>("/runs", p),
  checkpoints: (bases: string[], name?: string | null) =>
    request<CheckpointInfo>(`/checkpoints?${bases.map((b) => `bases=${enc(b)}`).join("&")}${name ? `&name=${enc(name)}` : ""}`),
  run: (id: string) => request<Run>(`/runs/${enc(id)}`),
  current: () => request<Run | { status: "none" }>("/runs/current"),
  stop: (id: string) => post<Run>(`/runs/${enc(id)}/stop`),
  results: () => request<ResultListItem[]>("/results"),
  result: (id: string) => request<FullResult>(`/results/${enc(id)}`),
  /** Endereço para baixar (ou abrir, com `as_download=false`) um arquivo do resultado. */
  file: (id: string, kind: "excel" | "html" | "json", asDownload = true) =>
    `/api/results/${enc(id)}/file/${kind}${asDownload ? "" : "?as_download=false"}`,
};

/** Carrega dados com estado de carregamento/erro e recarga. */
export function useApi<T>(loader: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(loader, deps);
  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await load());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [load]);
  useEffect(() => {
    void reload();
  }, [reload]);
  return { data, error, loading, reload };
}

/** Lê um arquivo do computador como base64 (sem o prefixo data:). */
export function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",", 2)[1] ?? "");
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}
