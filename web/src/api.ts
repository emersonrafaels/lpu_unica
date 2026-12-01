import { useCallback, useEffect, useState } from "react";
import type { ArquivoBase, Execucao, InfoBase, PainelConfig, ResultadoCompleto, ResultadoResumoLista } from "./types";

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

export interface ParametrosExecucao {
  /** uma ou várias bases (juntadas na análise) */
  bases: string[];
  /** nome do resultado, sem o prefixo BASE_RESULTADO_MATCH_CONTEXTUAL_ (vazio = derivado das bases) */
  nome: string | null;
  aba: string | null;
  modelo: string | null;
  effort: string | null;
  max_paralelo: number | null;
  paralelizar_acima: number | null;
  refazer: boolean;
  simulado: string | null;
}

const enc = encodeURIComponent;

export const api = {
  config: () => request<PainelConfig>("/config"),
  bases: () => request<{ bases: ArquivoBase[]; simulados: ArquivoBase[] }>("/bases"),
  abas: (caminho: string) => request<string[]>(`/bases/abas?caminho=${enc(caminho)}`),
  info: (caminho: string, aba?: string | null) => request<InfoBase>(`/bases/info?caminho=${enc(caminho)}${aba ? `&aba=${enc(aba)}` : ""}`),
  nomeResultado: (bases: string[], nome?: string | null) =>
    request<{ nome: string }>(`/nome-resultado?${bases.map((b) => `bases=${enc(b)}`).join("&")}${nome ? `&nome=${enc(nome)}` : ""}`),
  upload: (nome: string, conteudoBase64: string) => post<ArquivoBase>("/bases/upload", { nome, conteudo_base64: conteudoBase64 }),
  iniciar: (p: ParametrosExecucao) => post<Execucao>("/execucoes", p),
  execucao: (id: string) => request<Execucao>(`/execucoes/${enc(id)}`),
  atual: () => request<Execucao | { status: "nenhuma" }>("/execucoes/atual"),
  interromper: (id: string) => post<Execucao>(`/execucoes/${enc(id)}/interromper`),
  resultados: () => request<ResultadoResumoLista[]>("/resultados"),
  resultado: (id: string) => request<ResultadoCompleto>(`/resultados/${enc(id)}`),
  /** Endereço para baixar (ou abrir, com `baixar=false`) um arquivo do resultado. */
  arquivo: (id: string, tipo: "excel" | "html" | "json", baixar = true) =>
    `/api/resultados/${enc(id)}/arquivo/${tipo}${baixar ? "" : "?baixar=false"}`,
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
export function lerBase64(arquivo: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",", 2)[1] ?? "");
    r.onerror = () => reject(r.error);
    r.readAsDataURL(arquivo);
  });
}
