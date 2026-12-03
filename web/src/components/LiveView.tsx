import { useEffect, useRef } from "react";
import { usePanel } from "../context";
import { duration, num, CALL_STATUS } from "../format";
import type { Run } from "../types";
import { Gantt } from "./charts";
import { ExportButtons } from "./ExportButtons";
import { Kpi, Notice, LabelWithInfo, Spinner, StatusTag } from "./ui";

export const STAGES = [
  {
    id: "carregando base",
    label: "Leitura da base e hierarquia",
    tip: "Lê a planilha, detecta o formato dos números e monta a hierarquia pelo id_item. Categorias e subtotais viram agregadores (só conciliação).",
  },
  {
    id: "match contextual (modelo)",
    label: "Match Contextual (modelo)",
    tip: "O modelo agrupa os itens equivalentes entre os fornecedores, fase por fase e em paralelo. Fases grandes são divididas por disciplina. Cada chamada concluída é salva no checkpoint.",
  },
  {
    id: "consolidando",
    label: "Consolidação e conciliação",
    tip: "O Python copia preços e quantidades da base, calcula o menor preço, confere totais declarados e subtotais e protege contra erros do modelo (ids duplicados, inexistentes, esquecidos).",
  },
  {
    id: "gerando Excel e relatório",
    label: "Excel e relatório",
    tip: "Gera o Excel (7 abas, com fórmulas), o relatório HTML e o JSON com o nome BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>, e verifica o Excel.",
  },
  { id: "concluída", label: "Concluída", tip: "Resultado disponível na aba Resultado e no Histórico." },
];

const PHASE_STATUS: Record<string, string> = {
  pending: "Aguardando",
  running: "Em análise",
  done: "Concluída",
  "done (checkpoint)": "Concluída (checkpoint)",
  "done (simulated)": "Concluída (simulado)",
  failed: "Falhou",
  interrupted: "Interrompida",
};

/**
 * Execução ao vivo: etapas do fluxo, indicadores, uma ficha por fase, a linha do tempo de cada chamada ao modelo
 * (fila, execução, checkpoint) e o log. Ao terminar, oferece o resultado e as exportações.
 */
export function LiveView({ run, onStop }: { run: Run; onStop: () => void }) {
  const { openResult } = usePanel();
  const p = run.progress;
  const active = run.status === "running";
  const stageIdx = STAGES.findIndex((e) => e.id === p.stage);
  const calls = p.calls ?? [];
  const counts = calls.reduce<Record<string, number>>((a, c) => ({ ...a, [c.status]: (a[c.status] ?? 0) + 1 }), {});
  const expected = Object.values(p.phases ?? {}).reduce((s, f) => s + (f.expected_calls ?? 0), 0);
  const completed = Object.values(p.phases ?? {}).reduce((s, f) => s + (f.done_calls ?? 0), 0);
  const phases = p.phase_list ?? Object.keys(p.phases ?? {});
  const consoleRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = consoleRef.current;
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 80) el.scrollTop = el.scrollHeight;
  }, [run.logs.length]);

  return (
    <section className="stack" aria-live="polite">
      <div className="card stack">
        <div className="card-head" style={{ marginBottom: 0 }}>
          <div>
            <h3 className="row">
              Execução · {run.bases.length > 1 ? `${run.bases.length} bases` : run.base} <StatusTag status={run.status} />
              {run.stopping && <span className="status-tag tone-warning">interrompendo…</span>}
            </h3>
            <p>
              <span className="mono">{run.result_id}</span>
              {run.bases.length > 1 && <> · {run.bases.join(", ")}</>}
              <br />
              {run.params.model} · effort {run.params.effort || "padrão"} · até {run.params.max_parallel} chamadas simultâneas ·
              divide por disciplina acima de {run.params.split_above} registros{run.params.redo ? " · ignorando checkpoints" : ""}
            </p>
          </div>
          <div className="export-wrap">
            {active && !run.stopping && (
              <button className="btn btn-sm" onClick={onStop} title="As chamadas em andamento terminam; as seguintes não começam. Tudo o que concluiu fica salvo nos checkpoints.">
                ■ Interromper
              </button>
            )}
            {run.status === "done" && (
              <>
                <button className="btn btn-sm btn-primary" onClick={() => openResult(run.result_id)} title="Abre indicadores, gráficos e tabelas na aba Resultado">
                  Ver resultado ›
                </button>
                <ExportButtons id={run.result_id} name={run.result_id} size="sm" />
              </>
            )}
          </div>
        </div>
        <div className="stepper">
          {STAGES.map((e, i) => {
            const done = run.status === "done" || i < stageIdx;
            const current = i === stageIdx && run.status !== "done";
            const error = current && (run.status === "failed" || run.status === "incomplete" || run.status === "interrupted");
            return (
              <div key={e.id} className={`step${done ? " done" : ""}${current ? " current" : ""}${error ? " error" : ""}`} title={e.tip}>
                <span className="n">{done ? "✓" : error ? "!" : i + 1}</span>
                {e.label}
                {current && active && <Spinner />}
              </div>
            );
          })}
        </div>
        {run.status === "done" && (
          <Notice kind="good">
            <span>
              Análise concluída em {duration(run.elapsed_s)}. O Excel, o relatório HTML e o JSON estão em <code>output/{run.result_id}/</code>, todos com o
              nome <code>{run.result_id}</code>.
            </span>
          </Notice>
        )}
        {(run.status === "incomplete" || run.status === "interrupted") && (
          <Notice>
            <span>
              <b>{run.status === "interrupted" ? "Execução interrompida." : "Execução incompleta."}</b> As chamadas concluídas ficaram salvas nos
              checkpoints: rode de novo a mesma base (sem "ignorar checkpoints") para refazer só o que faltou.
              {run.error && <span className="mono small" style={{ display: "block", marginTop: 6, whiteSpace: "pre-wrap" }}>{run.error}</span>}
            </span>
          </Notice>
        )}
        {run.status === "failed" && <Notice kind="error">Falha: {run.error}</Notice>}
      </div>

      <div className="kpis">
        <Kpi label="Tempo decorrido" value={duration(run.elapsed_s)} sub={`iniciada ${new Date(run.started_at).toLocaleTimeString("pt-BR")}`} />
        <Kpi
          label="Chamadas ao modelo"
          info="Concluídas / previstas. O total previsto cresce quando uma fase é dividida por disciplina (a classificação define quantas chamadas haverá)."
          value={`${num(completed)} / ${num(expected)}`}
          sub={`${num(counts.running ?? 0)} executando · ${num(counts.queued ?? 0)} na fila`}
          highlight={active}
        />
        <Kpi
          label="Reaproveitadas de checkpoint"
          info="Chamadas já feitas em execuções anteriores, com o mesmo modelo, prompt e registros: lidas do disco, sem custo e sem espera."
          value={num(p.cache_calls)} sub={`${num(p.api_calls)} chamadas novas à API`} />
        <Kpi
          label="Tokens (entrada / saída)"
          info="Volume enviado ao modelo e gerado por ele nas chamadas novas desta execução. É a base do custo da API."
          value={`${num((p.input_tokens ?? 0) / 1000, 1)}k / ${num((p.output_tokens ?? 0) / 1000, 1)}k`} />
        <Kpi
          label="Base"
          info="Registros lidos da base (todas as fases), quantidade de fornecedores e de fases."
          value={num(p.records)}
          sub={p.suppliers ? `${p.suppliers.length} fornecedores · ${phases.length} fases` : "carregando…"}
        />
      </div>

      {phases.length > 0 && (
        <div className="phase-cards">
          {phases.map((name) => {
            const f = p.phases?.[name];
            if (!f) return null;
            const phasePct = f.expected_calls ? (f.done_calls / f.expected_calls) * 100 : f.status.startsWith("done") ? 100 : 0;
            return (
              <div key={name} className={`phase-card${f.status === "running" ? " active" : ""}`}>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <h4>{name}</h4>
                  <span className="small muted">
                    {f.status === "running" && <Spinner />} {PHASE_STATUS[f.status] ?? f.status}
                  </span>
                </div>
                <div className="progress" role="progressbar" aria-valuenow={f.done_calls} aria-valuemax={f.expected_calls}>
                  <div className="progress-fill" style={{ width: `${phasePct}%`, background: f.status === "failed" ? "var(--critical)" : undefined }} />
                </div>
                <div className="small muted">
                  <span title="Itens enviados ao Match Contextual (folhas da hierarquia).">{num(f.records)} registros comparáveis</span>
                  {f.aggregators ? (
                    <span title="Categorias e subtotais (têm itens filhos com valor): não são comparados, mas o valor declarado é conferido com a soma dos filhos.">
                      {` · ${num(f.aggregators)} agregadores (só conciliação)`}
                    </span>
                  ) : (
                    ""
                  )}
                  <br />
                  {f.mode ? `${f.mode}${f.disciplines ? ` · ${f.disciplines} chamadas por disciplina` : ""} · ` : ""}
                  {num(f.done_calls)}/{num(f.expected_calls)} chamadas
                  {f.stage && f.status === "running" ? ` · ${f.stage}` : ""}
                  {f.duration_s != null ? ` · ${duration(f.duration_s)}` : ""}
                </div>
                {f.note && <div className="small" style={{ color: "var(--warning)" }}>{f.note}</div>}
              </div>
            );
          })}
        </div>
      )}

      <div className="card">
        <div className="card-head">
          <div>
            <h3>
              <LabelWithInfo
                text="Linha do tempo das chamadas"
                info="Cinza claro: a chamada esperando vaga (limite de chamadas simultâneas). Colorido: o modelo processando. A linha tracejada marca o instante atual. Chamadas lidas do checkpoint não aparecem (são instantâneas)."
              />
            </h3>
            <p>
              Cada linha é uma chamada ao modelo: fase inteira (bases pequenas) ou classificação + uma chamada por disciplina, em paralelo.
              Passe o mouse para ver registros, duração e tokens.
            </p>
          </div>
          <div className="legend" style={{ marginTop: 0 }}>
            {Object.entries(counts).map(([s, n]) => (
              <span className="legend-item" key={s}>
                <span className="dot" style={{ background: CALL_STATUS[s]?.color }} />
                {CALL_STATUS[s]?.label ?? s} <b>{n}</b>
              </span>
            ))}
          </div>
        </div>
        <Gantt calls={calls} now={p.elapsed_s} active={active} />
        {p.failures?.length > 0 && (
          <details style={{ marginTop: 10 }}>
            <summary className="small">Falhas ({p.failures.length})</summary>
            <ul className="small mono">{p.failures.map((f, i) => <li key={i}>{f}</li>)}</ul>
          </details>
        )}
      </div>

      <div className="card">
        <div className="card-head">
          <h3>
            <LabelWithInfo text="Log da execução" info="As mesmas mensagens que o python main.py mostra no terminal. Avisos em amarelo; erros em vermelho." />
          </h3>
          <span className="small muted">o mesmo do terminal (main.py)</span>
        </div>
        <div className="console" ref={consoleRef}>
          {run.logs.length === 0 && <span className="time">aguardando…</span>}
          {run.logs.map((l, i) => (
            <div key={i} className={l.level}>
              <span className="time">{l.time}</span>
              {l.msg}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

/**
 * Barra fixa no topo enquanto a execução roda (e depois dela, nesta sessão): etapa, progresso das chamadas e o botão Interromper,
 * para acompanhar sem rolar até o acompanhamento ao vivo.
 */
export function RunBar({ run, onStop }: { run: Run; onStop: () => void }) {
  const { openResult } = usePanel();
  const p = run.progress;
  const active = run.status === "running";
  const expected = Object.values(p.phases ?? {}).reduce((s, f) => s + (f.expected_calls ?? 0), 0);
  const completed = Object.values(p.phases ?? {}).reduce((s, f) => s + (f.done_calls ?? 0), 0);
  const progressPct = expected ? Math.min(100, (completed / expected) * 100) : run.status === "done" ? 100 : 0;
  const stage = STAGES.find((e) => e.id === p.stage)?.label ?? p.stage;
  return (
    <div className={`run-bar${active ? "" : " finished"}`} role="status" aria-live="polite">
      <div className="run-bar-main">
        <div className="row">
          {active ? <Spinner /> : null}
          <b>{active ? (run.stopping ? "Interrompendo…" : "Execução em andamento") : <StatusTag status={run.status} />}</b>
          <span className="small muted">
            {stage} · {duration(run.elapsed_s)}
            {expected > 0 && ` · ${num(completed)}/${num(expected)} chamadas`}
          </span>
        </div>
        <div className="progress" role="progressbar" aria-valuenow={completed} aria-valuemax={expected}>
          <div className="progress-fill" style={{ width: `${progressPct}%` }} />
        </div>
      </div>
      {active && !run.stopping && (
        <button className="btn btn-sm" onClick={onStop} title="As chamadas em andamento terminam; as seguintes não começam. O que concluiu fica salvo nos checkpoints.">
          ■ Interromper
        </button>
      )}
      {run.status === "done" && (
        <button className="btn btn-sm btn-primary" onClick={() => openResult(run.result_id)}>
          Ver resultado ›
        </button>
      )}
    </div>
  );
}
