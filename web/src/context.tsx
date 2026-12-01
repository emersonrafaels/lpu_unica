import { createContext, useContext } from "react";
import type { PainelConfig } from "./types";

export type TabId = "resultado" | "executar" | "historico";

/** Estado compartilhado entre as abas do painel. */
export interface PainelState {
  config: PainelConfig;
  goTo: (tab: TabId) => void;
  /** Resultado aberto na aba Resultado (id = pasta em saida/). */
  resultadoId: string | null;
  abrirResultado: (id: string) => void;
}

export const PainelContext = createContext<PainelState | null>(null);

export function usePainel(): PainelState {
  const ctx = useContext(PainelContext);
  if (!ctx) throw new Error("usePainel fora do PainelContext");
  return ctx;
}
