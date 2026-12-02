import type { ReactNode } from "react";
import { colorOf, description, label, CALL_STATUS } from "../format";
import type { Call } from "../types";

/** Barras horizontais com o valor escrito ao lado (identidade pelo rótulo, não só pela cor). */
export function HBars(props: { items: { label: ReactNode; value: number | null; color: string; title?: string }[]; fmt: (v: number | null) => string }) {
  const max = Math.max(1, ...props.items.map((i) => i.value ?? 0));
  return (
    <div className="hbars">
      {props.items.map((i, k) => (
        <div className="hbar" key={k} title={i.title}>
          <span className="hbar-label">{i.label}</span>
          <span className="hbar-track">
            <span className="hbar-fill" style={{ display: "block", width: `${((i.value ?? 0) / max) * 100}%`, background: i.color }} />
          </span>
          <span className="hbar-value">{props.fmt(i.value)}</span>
        </div>
      ))}
    </div>
  );
}

/** Barra empilhada 100% de contagens por classificação, com legenda. */
export function Stacked({ counts, order }: { counts: Record<string, number>; order: string[] }) {
  const keys = [...order, ...Object.keys(counts).filter((k) => !order.includes(k))].filter((k) => counts[k]);
  const total = keys.reduce((s, k) => s + counts[k], 0);
  if (!total) return <p className="muted small">Sem grupos.</p>;
  return (
    <div>
      <div className="stacked" role="img" aria-label={keys.map((k) => `${label(k)}: ${counts[k]}`).join(", ")}>
        {keys.map((k) => (
          <div key={k} style={{ flex: counts[k], background: colorOf(k) }} title={`${label(k)}: ${counts[k]}\n${description(k)}`} />
        ))}
      </div>
      <div className="legend">
        {keys.map((k) => (
          <span className="legend-item" key={k} title={description(k)} style={{ cursor: "help" }}>
            <span className="dot" style={{ background: colorOf(k) }} />
            {label(k)} <b>{counts[k]}</b>
          </span>
        ))}
      </div>
    </div>
  );
}

/**
 * Linha do tempo das chamadas ao modelo: espera na fila (cinza claro) e execução (cor do status), com a marca do
 * instante atual. Mostra o efeito do paralelismo e do limite de chamadas simultâneas.
 */
export function Gantt({ calls, now, active }: { calls: Call[]; now: number; active: boolean }) {
  const rows = calls.filter((c) => c.status !== "checkpoint");
  const doCache = calls.length - rows.length;
  if (!rows.length)
    return (
      <p className="muted small">
        {doCache ? `Todas as ${doCache} chamadas vieram dos checkpoints (sem custo).` : "Nenhuma chamada ao modelo ainda."}
      </p>
    );
  const end = Math.max(now, ...rows.map((c) => c.end_s ?? (active ? now : c.start_s ?? c.queued_s)), 1);
  const W = 900, labelW = 250, h = 22, top = 22;
  const x = (s: number) => labelW + (s / end) * (W - labelW - 12);
  const step = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600].find((p) => end / p <= 8) ?? 1200;
  const ticks = Array.from({ length: Math.floor(end / step) + 1 }, (_, i) => i * step);
  const H = top + rows.length * h + 6;
  return (
    <div className="gantt">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Linha do tempo das chamadas ao modelo">
        {ticks.map((t) => (
          <g key={t}>
            <line className="grid-l" x1={x(t)} x2={x(t)} y1={top - 6} y2={H} />
            <text x={x(t)} y={12} textAnchor="middle">
              {t >= 60 ? `${Math.floor(t / 60)}m${t % 60 ? String(t % 60).padStart(2, "0") : ""}` : `${t}s`}
            </text>
          </g>
        ))}
        {rows.map((c, i) => {
          const y = top + i * h;
          const ini = c.start_s;
          const endC = c.end_s ?? (active ? now : ini ?? c.queued_s);
          const color = CALL_STATUS[c.status]?.color ?? "var(--neutral)";
          const title = `${c.phase} · ${c.label} · ${c.records} registros · ${CALL_STATUS[c.status]?.label ?? c.status}${
            ini != null ? ` · ${(endC - ini).toFixed(0)} s` : ""
          }${c.output_tokens ? ` · ${c.input_tokens}/${c.output_tokens} tokens` : ""}${c.error ? ` · ${c.error}` : ""}`;
          return (
            <g key={`${c.phase}-${c.task}`}>
              <title>{title}</title>
              <text className="label" x={4} y={y + 15}>
                {(c.phase + " · " + c.label).slice(0, 38)}
              </text>
              <rect className="waiting" x={x(c.queued_s)} y={y + 6} width={Math.max(1, x(ini ?? endC) - x(c.queued_s))} height={h - 12} rx={2} />
              {ini != null && (
                <rect className={c.status} x={x(ini)} y={y + 3} width={Math.max(2, x(endC) - x(ini))} height={h - 6} rx={3} fill={color} />
              )}
            </g>
          );
        })}
        {active && <line className="now" x1={x(now)} x2={x(now)} y1={top - 6} y2={H} />}
      </svg>
      <div className="legend">
        {["queued", "running", "done", "failed", "interrupted", ...["fallback", "skipped"].filter((s) => rows.some((c) => c.status === s))].map((s) => (
          <span className="legend-item" key={s}>
            <span className="dot" style={{ background: s === "queued" ? "var(--surface-3)" : CALL_STATUS[s].color }} />
            {s === "queued" ? "Esperando vaga (limite de chamadas simultâneas)" : CALL_STATUS[s].label}
          </span>
        ))}
        {doCache > 0 && <span className="legend-item muted">+ {doCache} chamadas reaproveitadas dos checkpoints</span>}
      </div>
    </div>
  );
}
