import type { ReactNode } from "react";
import { corDe, descricao, rotulo, STATUS_CHAMADA } from "../format";
import type { Chamada } from "../types";

/** Barras horizontais com o valor escrito ao lado (identidade pelo rótulo, não só pela cor). */
export function HBars(props: { itens: { rotulo: ReactNode; valor: number | null; cor: string; titulo?: string }[]; fmt: (v: number | null) => string }) {
  const max = Math.max(1, ...props.itens.map((i) => i.valor ?? 0));
  return (
    <div className="hbars">
      {props.itens.map((i, k) => (
        <div className="hbar" key={k} title={i.titulo}>
          <span className="hbar-label">{i.rotulo}</span>
          <span className="hbar-track">
            <span className="hbar-fill" style={{ display: "block", width: `${((i.valor ?? 0) / max) * 100}%`, background: i.cor }} />
          </span>
          <span className="hbar-value">{props.fmt(i.valor)}</span>
        </div>
      ))}
    </div>
  );
}

/** Barra empilhada 100% de contagens por classificação, com legenda. */
export function Stacked({ contagem, ordem }: { contagem: Record<string, number>; ordem: string[] }) {
  const chaves = [...ordem, ...Object.keys(contagem).filter((k) => !ordem.includes(k))].filter((k) => contagem[k]);
  const total = chaves.reduce((s, k) => s + contagem[k], 0);
  if (!total) return <p className="muted small">Sem grupos.</p>;
  return (
    <div>
      <div className="stacked" role="img" aria-label={chaves.map((k) => `${rotulo(k)}: ${contagem[k]}`).join(", ")}>
        {chaves.map((k) => (
          <div key={k} style={{ flex: contagem[k], background: corDe(k) }} title={`${rotulo(k)}: ${contagem[k]}\n${descricao(k)}`} />
        ))}
      </div>
      <div className="legend">
        {chaves.map((k) => (
          <span className="legend-item" key={k} title={descricao(k)} style={{ cursor: "help" }}>
            <span className="dot" style={{ background: corDe(k) }} />
            {rotulo(k)} <b>{contagem[k]}</b>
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
export function Gantt({ chamadas, agora, ativo }: { chamadas: Chamada[]; agora: number; ativo: boolean }) {
  const linhas = chamadas.filter((c) => c.status !== "checkpoint");
  const doCache = chamadas.length - linhas.length;
  if (!linhas.length)
    return (
      <p className="muted small">
        {doCache ? `Todas as ${doCache} chamadas vieram dos checkpoints (sem custo).` : "Nenhuma chamada ao modelo ainda."}
      </p>
    );
  const fim = Math.max(agora, ...linhas.map((c) => c.fim_s ?? (ativo ? agora : c.inicio_s ?? c.na_fila_s)), 1);
  const W = 900, rotW = 250, h = 22, top = 22;
  const x = (s: number) => rotW + (s / fim) * (W - rotW - 12);
  const passo = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600].find((p) => fim / p <= 8) ?? 1200;
  const ticks = Array.from({ length: Math.floor(fim / passo) + 1 }, (_, i) => i * passo);
  const H = top + linhas.length * h + 6;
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
        {linhas.map((c, i) => {
          const y = top + i * h;
          const ini = c.inicio_s;
          const fimC = c.fim_s ?? (ativo ? agora : ini ?? c.na_fila_s);
          const cor = STATUS_CHAMADA[c.status]?.cor ?? "var(--neutral)";
          const titulo = `${c.fase} · ${c.rotulo} · ${c.registros} registros · ${STATUS_CHAMADA[c.status]?.rotulo ?? c.status}${
            ini != null ? ` · ${(fimC - ini).toFixed(0)} s` : ""
          }${c.tokens_saida ? ` · ${c.tokens_entrada}/${c.tokens_saida} tokens` : ""}${c.erro ? ` · ${c.erro}` : ""}`;
          return (
            <g key={`${c.fase}-${c.tarefa}`}>
              <title>{titulo}</title>
              <text className="rot" x={4} y={y + 15}>
                {(c.fase + " · " + c.rotulo).slice(0, 38)}
              </text>
              <rect className="espera" x={x(c.na_fila_s)} y={y + 6} width={Math.max(1, x(ini ?? fimC) - x(c.na_fila_s))} height={h - 12} rx={2} />
              {ini != null && (
                <rect className={c.status} x={x(ini)} y={y + 3} width={Math.max(2, x(fimC) - x(ini))} height={h - 6} rx={3} fill={cor} />
              )}
            </g>
          );
        })}
        {ativo && <line className="agora" x1={x(agora)} x2={x(agora)} y1={top - 6} y2={H} />}
      </svg>
      <div className="legend">
        {["na_fila", "executando", "concluida", "falhou", "interrompida"].map((s) => (
          <span className="legend-item" key={s}>
            <span className="dot" style={{ background: s === "na_fila" ? "var(--surface-3)" : STATUS_CHAMADA[s].cor }} />
            {s === "na_fila" ? "Esperando vaga (limite de chamadas simultâneas)" : STATUS_CHAMADA[s].rotulo}
          </span>
        ))}
        {doCache > 0 && <span className="legend-item muted">+ {doCache} chamadas reaproveitadas dos checkpoints</span>}
      </div>
    </div>
  );
}
