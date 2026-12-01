import { createContext, useContext } from "react";
import type { PanelConfig } from "./types";

export type TabId = "result" | "run" | "history";

/** Estado compartilhado entre as abas do painel. */
export interface PanelState {
  config: PanelConfig;
  goTo: (tab: TabId) => void;
  /** Resultado aberto na aba Resultado (id = pasta em output/). */
  resultId: string | null;
  openResult: (id: string) => void;
}

export const PanelContext = createContext<PanelState | null>(null);

export function usePanel(): PanelState {
  const ctx = useContext(PanelContext);
  if (!ctx) throw new Error("usePanel fora do PanelContext");
  return ctx;
}
