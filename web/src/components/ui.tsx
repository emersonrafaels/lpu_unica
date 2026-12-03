import { Component, useEffect, useLayoutEffect, useRef, useState, type ErrorInfo, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { CLASSES, DESCRIPTIONS, RUN_STATUS } from "../format";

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
export function ClassTag({ code }: { code: string | null | undefined }) {
  if (!code) return <span className="muted">—</span>;
  const meta = CLASSES[code] ?? { label: code, tone: "neutral" };
  return (
    <span className={`status-tag tone-${meta.tone}`} title={DESCRIPTIONS[code]}>
      {meta.label}
    </span>
  );
}

/** Título com dica (ⓘ) ao lado: rótulos de campos, cabeçalhos de cards e indicadores. */
export function LabelWithInfo({ text, info }: { text: ReactNode; info?: ReactNode }) {
  if (!info) return <>{text}</>;
  return (
    <span className="label-info">
      {text}
      <InfoTip label={typeof text === "string" ? text : "este item"}>{info}</InfoTip>
    </span>
  );
}

/**
 * Caixa explicativa recolhível ("Como ler…"). Fica aberta na primeira visita; o estado aberto/fechado é lembrado no
 * navegador por `id`.
 */
export function InfoBox({ id, title, children, defaultOpen = true }: { id: string; title: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  const key = `comparator-infobox-${id}`;
  const [isOpen, setAberta] = useState(() => {
    try {
      const saved = localStorage.getItem(key);
      return saved === null ? defaultOpen : saved !== "0";
    } catch {
      return defaultOpen;
    }
  });
  const toggle = () => {
    setAberta((a) => {
      try {
        localStorage.setItem(key, a ? "0" : "1");
      } catch {
        /* armazenamento indisponível */
      }
      return !a;
    });
  };
  return (
    <section className={`infobox${isOpen ? " open" : ""}`}>
      <button type="button" className="infobox-head" onClick={toggle} aria-expanded={isOpen}>
        <span className="infobox-icon" aria-hidden>
          i
        </span>
        <span className="infobox-title">{title}</span>
        <span className="infobox-arrow" aria-hidden>
          {isOpen ? "Ocultar ▴" : "Mostrar ▾"}
        </span>
      </button>
      {isOpen && <div className="infobox-body">{children}</div>}
    </section>
  );
}

/** Status de uma execução. */
export function StatusTag({ status }: { status: string }) {
  const meta = RUN_STATUS[status] ?? { label: status, tone: "neutral" as const };
  return (
    <span className={`status-tag tone-${meta.tone}`}>
      {status === "running" && <Spinner />}
      {meta.label}
    </span>
  );
}

/** Card de indicador. */
export function Kpi(props: { label: string; value: ReactNode; sub?: ReactNode; highlight?: boolean; info?: ReactNode }) {
  return (
    <div className={`kpi${props.highlight ? " kpi-highlight" : ""}`}>
      <div className="kpi-label">
        <LabelWithInfo text={props.label} info={props.info} />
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
            Se você atualizou o projeto, reinicie o painel (Ctrl+C e <code>python main.py --panel</code>) e recarregue a página.
          </span>
        </div>
      </Notice>
    );
  }
}

/** Stepper horizontal de um formulário em etapas: cada etapa mostra número (ou ✓), nome e selo; clicável para navegar. */
export function Stepper(props: {
  steps: { n: number; label: string; tone: "good" | "warning" | "neutral"; hint?: string }[];
  current: number;
  onSelect: (n: number) => void;
}) {
  return (
    <ol className="hstepper" aria-label="Etapas">
      {props.steps.map((st) => {
        const done = st.tone === "good" && st.n !== props.current;
        return (
          <li key={st.n} className={`hstep${st.n === props.current ? " is-current" : ""}${done ? " is-done" : ""}${st.tone === "warning" ? " is-warn" : ""}`}>
            <button type="button" onClick={() => props.onSelect(st.n)} aria-current={st.n === props.current ? "step" : undefined}>
              <span className="step-num">{done ? "✓" : st.n}</span>
              <span className="hstep-text">
                <b>{st.label}</b>
                {st.hint && <small>{st.hint}</small>}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

/** Painel de uma etapa (fica montado mesmo oculto, para não perder o que foi lido da base). */
export function StepCard(props: {
  title: ReactNode;
  status?: { tone: "good" | "warning" | "neutral"; text: string };
  active: boolean;
  children: ReactNode;
}) {
  return (
    <section className="card step-card" hidden={!props.active}>
      <header className="step-card-head">
        <h3>{props.title}</h3>
        {props.status && <span className={`status-tag tone-${props.status.tone}`}>{props.status.text}</span>}
      </header>
      <div className="step-card-body stack">{props.children}</div>
    </section>
  );
}
