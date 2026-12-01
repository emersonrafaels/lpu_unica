import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import itauLogo from "./assets/itau.png";
import { ErrorBoundary, Loading, Notice } from "./components/ui";
import { PainelContext, type PainelState, type TabId } from "./context";
import { Executar } from "./pages/Executar";
import { Historico } from "./pages/Historico";
import { Resultado } from "./pages/Resultado";
import type { PainelConfig } from "./types";

const TABS: { id: TabId; label: string }[] = [
  { id: "resultado", label: "Resultado" },
  { id: "executar", label: "Executar" },
  { id: "historico", label: "Histórico" },
];

/** Rota no hash: `#/<aba>?id=<resultado>`. */
const lerHash = () => {
  const [path, query = ""] = window.location.hash.replace(/^#\/?/, "").split("?");
  const tab = TABS.some((t) => t.id === path) ? (path as TabId) : ("resultado" as TabId);
  return { tab, id: new URLSearchParams(query).get("id") };
};

type Theme = "auto" | "light" | "dark";

function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      return (localStorage.getItem("comparador-theme") as Theme) || "auto";
    } catch {
      return "auto";
    }
  });
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "auto") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("comparador-theme", theme);
    } catch {
      /* armazenamento indisponível */
    }
  }, [theme]);
  return [theme, setTheme] as const;
}

/** Raiz do painel: carrega a configuração e alterna as abas. */
export function App() {
  const inicial = lerHash();
  const [tab, setTab] = useState<TabId>(inicial.tab);
  const [resultadoId, setResultadoId] = useState<string | null>(inicial.id);
  const [config, setConfig] = useState<PainelConfig | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [theme, setTheme] = useTheme();

  useEffect(() => {
    api.config().then(setConfig).catch((e) => setErro(e instanceof Error ? e.message : String(e)));
    const onHash = () => {
      const h = lerHash();
      setTab(h.tab);
      if (h.id) setResultadoId(h.id);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const goTo = useCallback((id: TabId) => {
    window.location.hash = `/${id}`;
    setTab(id);
  }, []);

  const value = useMemo<PainelState | null>(
    () =>
      config && {
        config,
        goTo,
        resultadoId,
        abrirResultado: (id: string) => {
          setResultadoId(id);
          window.location.hash = `/resultado?id=${encodeURIComponent(id)}`;
          setTab("resultado");
        },
      },
    [config, goTo, resultadoId],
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
                Match Contextual · comparativo de propostas{config && <> · v{config.versao}</>}
              </small>
            </div>
          </div>
          <div className="header-meta">
            {config && (
              <span className={`status-tag ${config.iara_ativa ? "tom-info" : "tom-neutro"}`} title="Modelo padrão das execuções">
                {config.modelo}
              </span>
            )}
            <a className="btn btn-sm" href="/guia" target="_blank" rel="noreferrer" title="Documentação do produto e do fluxo de execução">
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
        {erro && (
          <Notice kind="error">
            Não foi possível falar com a API: {erro}. Ela está rodando? <code>python main.py --painel</code>
          </Notice>
        )}
        {!erro && !value && <Loading what="painel" />}
        {value && (
          <PainelContext.Provider value={value}>
            <ErrorBoundary resetKey={tab}>
              {tab === "resultado" && <Resultado />}
              {tab === "executar" && <Executar />}
              {tab === "historico" && <Historico />}
            </ErrorBoundary>
          </PainelContext.Provider>
        )}
      </main>
    </>
  );
}
