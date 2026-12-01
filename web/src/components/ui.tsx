import { Component, useEffect, useLayoutEffect, useRef, useState, type ErrorInfo, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { CLASSES, DESCRICOES, STATUS_EXECUCAO } from "../format";

/** Dica (ⓘ) que explica um título: abre ao passar o mouse, focar ou tocar (copiada do painel do Golden Dataset). */
export function InfoTip({ label, children }: { label: string; children: ReactNode }) {
  const ref = useRef<HTMLButtonElement>(null);
  const tipRef = useRef<HTMLSpanElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const show = () => {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    const width = Math.min(300, window.innerWidth - 24);
    setPos({ left: Math.max(12, Math.min(r.left - 12, window.innerWidth - width - 12)), top: r.bottom + 8 });
  };
  const hide = () => setPos(null);
  useLayoutEffect(() => {
    const tip = tipRef.current;
    const r = ref.current?.getBoundingClientRect();
    if (!pos || !tip || !r) return;
    const h = tip.offsetHeight;
    if (pos.top + h > window.innerHeight - 8 && r.top - h - 8 >= 8) setPos({ left: pos.left, top: r.top - h - 8 });
  }, [pos]);
  useEffect(() => {
    if (!pos) return;
    window.addEventListener("scroll", hide, true);
    return () => window.removeEventListener("scroll", hide, true);
  }, [pos !== null]);
  return (
    <>
      <button
        ref={ref}
        type="button"
        className="info-tip"
        aria-label={`O que é: ${label}`}
        aria-expanded={pos !== null}
        onMouseEnter={show}
        onMouseLeave={hide}
        onFocus={show}
        onBlur={hide}
        onClick={(e) => {
          e.stopPropagation();
          if (pos) hide();
          else show();
        }}
        onKeyDown={(e) => e.key === "Escape" && hide()}
      >
        i
      </button>
      {pos &&
        createPortal(
          <span ref={tipRef} role="tooltip" className="tooltip info-tooltip" style={{ left: pos.left, top: pos.top, maxWidth: Math.min(300, window.innerWidth - 24) }}>
            {children}
          </span>,
          document.body,
        )}
    </>
  );
}

/** Classificação da análise com cor de status e rótulo (nunca só a cor). */
export function ClasseTag({ cod }: { cod: string | null | undefined }) {
  if (!cod) return <span className="muted">—</span>;
  const meta = CLASSES[cod] ?? { rotulo: cod, tom: "neutro" };
  return (
    <span className={`status-tag tom-${meta.tom}`} title={DESCRICOES[cod]}>
      {meta.rotulo}
    </span>
  );
}

/** Título com dica (ⓘ) ao lado: rótulos de campos, cabeçalhos de cards e indicadores. */
export function Rotulo({ texto, info }: { texto: ReactNode; info?: ReactNode }) {
  if (!info) return <>{texto}</>;
  return (
    <span className="rotulo-info">
      {texto}
      <InfoTip label={typeof texto === "string" ? texto : "este item"}>{info}</InfoTip>
    </span>
  );
}

/**
 * Caixa explicativa recolhível ("Como ler…"). Fica aberta na primeira visita; o estado aberto/fechado é lembrado no
 * navegador por `id`.
 */
export function InfoBox({ id, titulo, children }: { id: string; titulo: ReactNode; children: ReactNode }) {
  const chave = `comparador-infobox-${id}`;
  const [aberta, setAberta] = useState(() => {
    try {
      return localStorage.getItem(chave) !== "0";
    } catch {
      return true;
    }
  });
  const alternar = () => {
    setAberta((a) => {
      try {
        localStorage.setItem(chave, a ? "0" : "1");
      } catch {
        /* armazenamento indisponível */
      }
      return !a;
    });
  };
  return (
    <section className={`infobox${aberta ? " aberta" : ""}`}>
      <button type="button" className="infobox-head" onClick={alternar} aria-expanded={aberta}>
        <span className="infobox-icone" aria-hidden>
          i
        </span>
        <span className="infobox-titulo">{titulo}</span>
        <span className="infobox-seta" aria-hidden>
          {aberta ? "Ocultar ▴" : "Mostrar ▾"}
        </span>
      </button>
      {aberta && <div className="infobox-corpo">{children}</div>}
    </section>
  );
}

/** Status de uma execução. */
export function StatusTag({ status }: { status: string }) {
  const meta = STATUS_EXECUCAO[status] ?? { rotulo: status, tom: "neutro" as const };
  return (
    <span className={`status-tag tom-${meta.tom}`}>
      {status === "executando" && <Spinner />}
      {meta.rotulo}
    </span>
  );
}

/** Card de indicador. */
export function Kpi(props: { label: string; value: ReactNode; sub?: ReactNode; highlight?: boolean; info?: ReactNode }) {
  return (
    <div className={`kpi${props.highlight ? " kpi-highlight" : ""}`}>
      <div className="kpi-label">
        <Rotulo texto={props.label} info={props.info} />
      </div>
      <div className="kpi-value">{props.value}</div>
      {props.sub != null && <div className="kpi-sub">{props.sub}</div>}
    </div>
  );
}

/** Aviso em caixa. */
export function Notice(props: { kind?: "info" | "error" | "good"; children: ReactNode }) {
  const cls = props.kind === "error" ? " notice-error" : props.kind === "good" ? " notice-good" : "";
  return (
    <div className={`notice${cls}`} role={props.kind === "error" ? "alert" : undefined}>
      {props.children}
    </div>
  );
}

export const Spinner = () => <span className="spinner" aria-label="carregando" />;

export function Loading({ what = "dados" }: { what?: string }) {
  return (
    <div className="empty row" style={{ justifyContent: "center" }}>
      <Spinner /> Carregando {what}…
    </div>
  );
}

/** Painel lateral modal; fecha com Esc ou clique fora. */
export function Drawer(props: { title: ReactNode; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && props.onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [props]);
  return (
    <>
      <div className="drawer-backdrop" onClick={props.onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" style={{ width: "min(720px, 100vw)" }}>
        <div className="drawer-head">
          <div style={{ flex: 1, minWidth: 0 }}>{props.title}</div>
          <button className="btn btn-ghost icon-btn" onClick={props.onClose} aria-label="Fechar">
            ✕
          </button>
        </div>
        <div className="drawer-body">{props.children}</div>
      </aside>
    </>
  );
}

/** Barreira de erro: se uma aba quebrar, mostra o erro em vez de deixar a página em branco. */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Erro no painel:", error, info.componentStack);
  }

  componentDidUpdate(prev: { resetKey?: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <Notice kind="error">
        <div className="stack" style={{ gap: 6 }}>
          <b>Esta tela encontrou um erro e não pôde ser exibida.</b>
          <span className="mono small">{this.state.error.message}</span>
          <span>
            Se você atualizou o projeto, reinicie o painel (Ctrl+C e <code>python main.py --painel</code>) e recarregue a página.
          </span>
        </div>
      </Notice>
    );
  }
}
