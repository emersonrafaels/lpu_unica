import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import itauLogo from "./assets/itau.png";
import { ErrorBoundary, Loading, Notice } from "./components/ui";
import { PanelContext, type PanelState, type TabId } from "./context";
import { RunPage } from "./pages/RunPage";
import { HistoryPage } from "./pages/HistoryPage";
import { ResultPage } from "./pages/ResultPage";
import type { PanelConfig } from "./types";

const TABS: { id: TabId; label: string }[] = [
  { id: "result", label: "Resultado" },
  { id: "run", label: "Executar" },
  { id: "history", label: "Histórico" },
];

/** Rota no hash: `#/<aba>?id=<resultado>`. */
const readHash = () => {
  const [path, query = ""] = window.location.hash.replace(/^#\/?/, "").split("?");
  const tab = TABS.some((t) => t.id === path) ? (path as TabId) : ("result" as TabId);
  return { tab, id: new URLSearchParams(query).get("id") };
};

type Theme = "auto" | "light" | "dark";

function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      return (localStorage.getItem("comparator-theme") as Theme) || "auto";
    } catch {
      return "auto";
    }
  });
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "auto") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("comparator-theme", theme);
    } catch {
      /* armazenamento indisponível */
    }
  }, [theme]);
  return [theme, setTheme] as const;
}

/** Raiz do painel: carrega a configuração e alterna as abas. */
export function App() {
  const initial = readHash();
  const [tab, setTab] = useState<TabId>(initial.tab);
  const [resultId, setResultId] = useState<string | null>(initial.id);
  const [config, setConfig] = useState<PanelConfig | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [theme, setTheme] = useTheme();

  useEffect(() => {
    api.config().then(setConfig).catch((e) => setError(e instanceof Error ? e.message : String(e)));
    const onHash = () => {
      const h = readHash();
      setTab(h.tab);
      if (h.id) setResultId(h.id);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const goTo = useCallback((id: TabId) => {
    window.location.hash = `/${id}`;
    setTab(id);
  }, []);

  const value = useMemo<PanelState | null>(
    () =>
      config && {
        config,
        goTo,
        resultId,
        openResult: (id: string) => {
          setResultId(id);
          window.location.hash = `/resultado?id=${encodeURIComponent(id)}`;
          setTab("result");
        },
      },
    [config, goTo, resultId],
  );

  return (
    <>
      <header className="app-header">
        <div className="header-inner">
          <div className="brand">
            <img className="brand-logo" src={itauLogo} alt="Itaú" width={36} height={36} />
            <span className="brand-divider" aria-hidden />
            <div>
              <h1>Comparador Inteligente de Orçamentos</h1>
              <small>
                Match Contextual · comparativo de propostas{config && <> · v{config.version}</>}
              </small>
            </div>
          </div>
          <div className="header-meta">
            {config && (
              <span className={`status-tag ${config.iara_active ? "tone-info" : "tone-neutral"}`} title="Modelo padrão das execuções">
                {config.model}
              </span>
            )}
            <a className="btn btn-sm" href="/guide" target="_blank" rel="noreferrer" title="Documentação do produto e do fluxo de execução">
              📘 Guia
            </a>
            <select
              className="input"
              style={{ width: "auto", padding: "3px 6px", fontSize: 12 }}
              value={theme}
              onChange={(e) => setTheme(e.target.value as Theme)}
              aria-label="Tema"
            >
              <option value="auto">Tema: sistema</option>
              <option value="light">Tema: claro</option>
              <option value="dark">Tema: escuro</option>
            </select>
          </div>
        </div>
        <div className="header-sub">
          <div className="header-sub-inner">
            <nav className="tabs" role="tablist" aria-label="Seções">
              {TABS.map((t) => (
                <button key={t.id} className="tab" role="tab" aria-selected={tab === t.id} onClick={() => goTo(t.id)}>
                  {t.label}
                </button>
              ))}
            </nav>
          </div>
        </div>
      </header>

      <main>
        {error && (
          <Notice kind="error">
            Não foi possível falar com a API: {error}. Ela está rodando? <code>python main.py --panel</code>
          </Notice>
        )}
        {!error && !value && <Loading what="painel" />}
        {value && (
          <PanelContext.Provider value={value}>
            <ErrorBoundary resetKey={tab}>
              {tab === "result" && <ResultPage />}
              {tab === "run" && <RunPage />}
              {tab === "history" && <HistoryPage />}
            </ErrorBoundary>
          </PanelContext.Provider>
        )}
      </main>
    </>
  );
}
