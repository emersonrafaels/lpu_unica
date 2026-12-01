import { useEffect, useRef } from "react";
import { usePainel } from "../context";
import { duracao, num, STATUS_CHAMADA } from "../format";
import type { Execucao } from "../types";
import { Gantt } from "./charts";
import { Exportar } from "./Exportar";
import { Kpi, Notice, Rotulo, Spinner, StatusTag } from "./ui";

const ETAPAS = [
  {
    id: "carregando base",
    rotulo: "Leitura da base e hierarquia",
    dica: "Lê a planilha, detecta o formato dos números e monta a hierarquia pelo id_item. Categorias e subtotais viram agregadores (só conciliação).",
  },
  {
    id: "match contextual (modelo)",
    rotulo: "Match Contextual (modelo)",
    dica: "O modelo agrupa os itens equivalentes entre os fornecedores, fase por fase e em paralelo. Fases grandes são divididas por disciplina. Cada chamada concluída é salva no checkpoint.",
  },
  {
    id: "consolidando",
    rotulo: "Consolidação e conciliação",
    dica: "O Python copia preços e quantidades da base, calcula o menor preço, confere totais declarados e subtotais e protege contra erros do modelo (ids duplicados, inexistentes, esquecidos).",
  },
  {
    id: "gerando Excel e relatório",
    rotulo: "Excel e relatório",
    dica: "Gera o Excel (7 abas, com fórmulas), o relatório HTML e o JSON com o nome BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>, e verifica o Excel.",
  },
  { id: "concluída", rotulo: "Concluída", dica: "Resultado disponível na aba Resultado e no Histórico." },
];

const STATUS_FASE: Record<string, string> = {
  pendente: "Aguardando",
  executando: "Em análise",
  concluida: "Concluída",
  "concluida (checkpoint)": "Concluída (checkpoint)",
  "concluida (simulado)": "Concluída (simulado)",
  falhou: "Falhou",
  interrompida: "Interrompida",
};

/**
 * Execução ao vivo: etapas do fluxo, indicadores, uma ficha por fase, a linha do tempo de cada chamada ao modelo
 * (fila, execução, checkpoint) e o log. Ao terminar, oferece o resultado e as exportações.
 */
export function AoVivo({ ex, onInterromper }: { ex: Execucao; onInterromper: () => void }) {
  const { abrirResultado } = usePainel();
  const p = ex.progresso;
  const ativo = ex.status === "executando";
  const iEtapa = ETAPAS.findIndex((e) => e.id === p.etapa);
  const chamadas = p.chamadas ?? [];
  const contagem = chamadas.reduce<Record<string, number>>((a, c) => ({ ...a, [c.status]: (a[c.status] ?? 0) + 1 }), {});
  const previstas = Object.values(p.fases ?? {}).reduce((s, f) => s + (f.chamadas_previstas ?? 0), 0);
  const concluidas = Object.values(p.fases ?? {}).reduce((s, f) => s + (f.chamadas_concluidas ?? 0), 0);
  const fases = p.lista_fases ?? Object.keys(p.fases ?? {});
  const consoleRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = consoleRef.current;
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 80) el.scrollTop = el.scrollHeight;
  }, [ex.logs.length]);

  return (
    <section className="stack" aria-live="polite">
      <div className="card stack">
        <div className="card-head" style={{ marginBottom: 0 }}>
          <div>
            <h3 className="row">
              Execução · {ex.bases.length > 1 ? `${ex.bases.length} bases` : ex.base} <StatusTag status={ex.status} />
              {ex.interrompendo && <span className="status-tag tom-atencao">interrompendo…</span>}
            </h3>
            <p>
              <span className="mono">{ex.resultado_id}</span>
              {ex.bases.length > 1 && <> · {ex.bases.join(", ")}</>}
              <br />
              {ex.parametros.modelo} · effort {ex.parametros.effort || "padrão"} · até {ex.parametros.max_paralelo} chamadas simultâneas ·
              divide por disciplina acima de {ex.parametros.paralelizar_acima} registros{ex.parametros.refazer ? " · ignorando checkpoints" : ""}
            </p>
          </div>
          <div className="export-wrap">
            {ativo && !ex.interrompendo && (
              <button className="btn btn-sm" onClick={onInterromper} title="As chamadas em andamento terminam; as seguintes não começam. Tudo o que concluiu fica salvo nos checkpoints.">
                ■ Interromper
              </button>
            )}
            {ex.status === "concluida" && (
              <>
                <button className="btn btn-sm btn-primary" onClick={() => abrirResultado(ex.resultado_id)} title="Abre indicadores, gráficos e tabelas na aba Resultado">
                  Ver resultado ›
                </button>
                <Exportar id={ex.resultado_id} nome={ex.resultado_id} tamanho="sm" />
              </>
            )}
          </div>
        </div>
        <div className="stepper">
          {ETAPAS.map((e, i) => {
            const feito = ex.status === "concluida" || i < iEtapa;
            const atual = i === iEtapa && ex.status !== "concluida";
            const erro = atual && (ex.status === "falhou" || ex.status === "incompleta" || ex.status === "interrompida");
            return (
              <div key={e.id} className={`step${feito ? " feito" : ""}${atual ? " atual" : ""}${erro ? " erro" : ""}`} title={e.dica}>
                <span className="n">{feito ? "✓" : erro ? "!" : i + 1}</span>
                {e.rotulo}
                {atual && ativo && <Spinner />}
              </div>
            );
          })}
        </div>
        {ex.status === "concluida" && (
          <Notice kind="good">
            Análise concluída em {duracao(ex.decorrido_s)}. O Excel, o relatório HTML e o JSON estão em <code>saida/{ex.resultado_id}/</code>, todos com o
            nome <code>{ex.resultado_id}</code>.
          </Notice>
        )}
        {(ex.status === "incompleta" || ex.status === "interrompida") && (
          <Notice>
            <span>
              <b>{ex.status === "interrompida" ? "Execução interrompida." : "Execução incompleta."}</b> As chamadas concluídas ficaram salvas nos
              checkpoints: rode de novo a mesma base (sem "ignorar checkpoints") para refazer só o que faltou.
              {ex.erro && <span className="mono small" style={{ display: "block", marginTop: 6, whiteSpace: "pre-wrap" }}>{ex.erro}</span>}
            </span>
          </Notice>
        )}
        {ex.status === "falhou" && <Notice kind="error">Falha: {ex.erro}</Notice>}
      </div>

      <div className="kpis">
        <Kpi label="Tempo decorrido" value={duracao(ex.decorrido_s)} sub={`iniciada ${new Date(ex.iniciado_em).toLocaleTimeString("pt-BR")}`} />
        <Kpi
          label="Chamadas ao modelo"
          info="Concluídas / previstas. O total previsto cresce quando uma fase é dividida por disciplina (a classificação define quantas chamadas haverá)."
          value={`${num(concluidas)} / ${num(previstas)}`}
          sub={`${num(contagem.executando ?? 0)} executando · ${num(contagem.na_fila ?? 0)} na fila`}
          highlight={ativo}
        />
        <Kpi
          label="Reaproveitadas de checkpoint"
          info="Chamadas já feitas em execuções anteriores, com o mesmo modelo, prompt e registros: lidas do disco, sem custo e sem espera."
          value={num(p.chamadas_cache)} sub={`${num(p.chamadas_api)} chamadas novas à API`} />
        <Kpi
          label="Tokens (entrada / saída)"
          info="Volume enviado ao modelo e gerado por ele nas chamadas novas desta execução. É a base do custo da API."
          value={`${num((p.tokens_entrada ?? 0) / 1000, 1)}k / ${num((p.tokens_saida ?? 0) / 1000, 1)}k`} />
        <Kpi
          label="Base"
          info="Registros lidos da base (todas as fases), quantidade de fornecedores e de fases."
          value={num(p.registros)}
          sub={p.fornecedores ? `${p.fornecedores.length} fornecedores · ${fases.length} fases` : "carregando…"}
        />
      </div>

      {fases.length > 0 && (
        <div className="fase-cards">
          {fases.map((nome) => {
            const f = p.fases?.[nome];
            if (!f) return null;
            const pctF = f.chamadas_previstas ? (f.chamadas_concluidas / f.chamadas_previstas) * 100 : f.status.startsWith("concluida") ? 100 : 0;
            return (
              <div key={nome} className={`fase-card${f.status === "executando" ? " ativa" : ""}`}>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <h4>{nome}</h4>
                  <span className="small muted">
                    {f.status === "executando" && <Spinner />} {STATUS_FASE[f.status] ?? f.status}
                  </span>
                </div>
                <div className="progress" role="progressbar" aria-valuenow={f.chamadas_concluidas} aria-valuemax={f.chamadas_previstas}>
                  <div className="progress-fill" style={{ width: `${pctF}%`, background: f.status === "falhou" ? "var(--critical)" : undefined }} />
                </div>
                <div className="small muted">
                  <span title="Itens enviados ao Match Contextual (folhas da hierarquia).">{num(f.registros)} registros comparáveis</span>
                  {f.agregadores ? (
                    <span title="Categorias e subtotais (têm itens filhos com valor): não são comparados, mas o valor declarado é conferido com a soma dos filhos.">
                      {` · ${num(f.agregadores)} agregadores (só conciliação)`}
                    </span>
                  ) : (
                    ""
                  )}
                  <br />
                  {f.modo ? `${f.modo}${f.disciplinas ? ` · ${f.disciplinas} chamadas por disciplina` : ""} · ` : ""}
                  {num(f.chamadas_concluidas)}/{num(f.chamadas_previstas)} chamadas
                  {f.etapa && f.status === "executando" ? ` · ${f.etapa}` : ""}
                  {f.duracao_s != null ? ` · ${duracao(f.duracao_s)}` : ""}
                </div>
                {f.observacao && <div className="small" style={{ color: "var(--warning)" }}>{f.observacao}</div>}
              </div>
            );
          })}
        </div>
      )}

      <div className="card">
        <div className="card-head">
          <div>
            <h3>
              <Rotulo
                texto="Linha do tempo das chamadas"
                info="Cinza claro: a chamada esperando vaga (limite de chamadas simultâneas). Colorido: o modelo processando. A linha tracejada marca o instante atual. Chamadas lidas do checkpoint não aparecem (são instantâneas)."
              />
            </h3>
            <p>
              Cada linha é uma chamada ao modelo: fase inteira (bases pequenas) ou classificação + uma chamada por disciplina, em paralelo.
              Passe o mouse para ver registros, duração e tokens.
            </p>
          </div>
          <div className="legend" style={{ marginTop: 0 }}>
            {Object.entries(contagem).map(([s, n]) => (
              <span className="legend-item" key={s}>
                <span className="dot" style={{ background: STATUS_CHAMADA[s]?.cor }} />
                {STATUS_CHAMADA[s]?.rotulo ?? s} <b>{n}</b>
              </span>
            ))}
          </div>
        </div>
        <Gantt chamadas={chamadas} agora={p.decorrido_s} ativo={ativo} />
        {p.falhas?.length > 0 && (
          <details style={{ marginTop: 10 }}>
            <summary className="small">Falhas ({p.falhas.length})</summary>
            <ul className="small mono">{p.falhas.map((f, i) => <li key={i}>{f}</li>)}</ul>
          </details>
        )}
      </div>

      <div className="card">
        <div className="card-head">
          <h3>
            <Rotulo texto="Log da execução" info="As mesmas mensagens que o python main.py mostra no terminal. Avisos em amarelo; erros em vermelho." />
          </h3>
          <span className="small muted">o mesmo do terminal (main.py)</span>
        </div>
        <div className="console" ref={consoleRef}>
          {ex.logs.length === 0 && <span className="hora">aguardando…</span>}
          {ex.logs.map((l, i) => (
            <div key={i} className={l.nivel}>
              <span className="hora">{l.hora}</span>
              {l.msg}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
