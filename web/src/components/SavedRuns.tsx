import { InfoTip, Notice } from "./ui";
import { dateTime, duration, num, RUN_STATUS } from "../format";
import type { CheckpointInfo, SavedRun } from "../types";

export type Reuse = "any_model" | "same_model" | "none";

/** O checkpoint (modelo devolvido pelo provedor, às vezes com sufixo de versão) é deste modelo escolhido? */
const sameModel = (saved: string, chosen: string) => {
  const a = saved.toLowerCase();
  const b = chosen.toLowerCase().split("/").pop() ?? "";
  return !!b && (a === b || a.includes(b) || b.includes(a));
};

/**
 * Antes de executar: o que já foi rodado para este resultado (chamadas salvas por modelo e histórico de execuções)
 * e a escolha do que reaproveitar. Evita que trocar de modelo recomece tudo sem a pessoa perceber.
 */
export function SavedRuns(props: {
  info: CheckpointInfo | null;
  model: string;
  reuse: Reuse;
  onReuse: (r: Reuse) => void;
  onUseRun: (r: SavedRun) => void;
  disabled: boolean;
}) {
  const { info, model, reuse } = props;
  const mine = info?.models.filter((m) => sameModel(m.model, model)).reduce((n, m) => n + m.calls, 0) ?? 0;
  const others = (info?.calls ?? 0) - mine;
  const options: [Reuse, string, string][] = [
    [
      "any_model",
      "Reaproveitar tudo o que já foi rodado, de qualquer modelo",
      "O modelo escolhido só faz as chamadas que faltam. Ideal para terminar uma execução com outro modelo.",
    ],
    ["same_model", "Reaproveitar só o que foi rodado com o modelo escolhido", "Chamadas feitas por outros modelos são refeitas com este."],
    ["none", "Começar do zero", "Ignora os checkpoints e chama o modelo de novo em tudo (os novos resultados substituem os salvos)."],
  ];

  return (
    <div className="saved-runs stack">
      <div className="card-head" style={{ marginBottom: 0 }}>
        <h4>
          Checkpoints e execuções anteriores
          <InfoTip label="Checkpoints">
            Cada chamada concluída fica salva em output/&lt;resultado&gt;/cache_llm. Nada é apagado ao trocar de modelo: escolha abaixo o que
            reaproveitar.
          </InfoTip>
        </h4>
        {info && <span className="mono small muted">output/{info.result_id}</span>}
      </div>

      {!info || info.calls === 0 ? (
        <p className="small muted">Nenhuma chamada salva para este resultado ainda: a execução começa do início.</p>
      ) : (
        <>
          <div className="row">
            {info.models.map((m) => (
              <span key={m.model} className={`status-tag ${sameModel(m.model, model) ? "tone-good" : "tone-info"}`} title={`última em ${dateTime(m.last_saved)}`}>
                {m.model} · {num(m.calls)} chamadas salvas
              </span>
            ))}
            {!!info.obsolete && (
              <span className="small muted" title="Arquivos gravados por uma versão antiga do código (outros nomes de tarefa); a versão atual não os reaproveita.">
                + {num(info.obsolete)} de uma versão antiga (não reaproveitáveis)
              </span>
            )}
          </div>
          <div className="reuse-options" role="radiogroup" aria-label="O que reaproveitar">
            {options.map(([value, title, desc]) => (
              <label key={value} className={`reuse-option${reuse === value ? " selected" : ""}`}>
                <input type="radio" name="reuse" checked={reuse === value} onChange={() => props.onReuse(value)} disabled={props.disabled} />
                <span>
                  <b>{title}</b>
                  {value === "any_model" && <span className="status-tag tone-good">recomendado</span>}
                  <span className="small muted">{desc}</span>
                </span>
              </label>
            ))}
          </div>
          {reuse === "any_model" && (
            <Notice kind="good">
              <span>
                {num(info.calls)} chamadas salvas serão reaproveitadas quando o conteúdo for o mesmo; <b>{model || "o modelo escolhido"}</b> só faz as que
                faltam.
              </span>
            </Notice>
          )}
          {reuse === "same_model" && others > 0 && (
            <Notice>
              <span>
                {mine ? `${num(mine)} chamadas salvas são de ${model}.` : `Nenhuma chamada salva é de ${model}.`} As outras {num(others)} (de outros modelos)
                serão <b>refeitas</b>.
              </span>
            </Notice>
          )}
          {reuse === "none" && (
            <Notice>
              <span>
                As {num(info.calls)} chamadas salvas serão ignoradas e <b>todas</b> refeitas (com custo).
              </span>
            </Notice>
          )}
        </>
      )}

      {info && info.runs.length > 0 && (
        <details className="saved-history">
          <summary>Histórico de execuções ({info.runs.length})</summary>
          <table className="data-table small">
            <thead>
              <tr>
                <th>Início</th>
                <th>Modelo</th>
                <th>Status</th>
                <th className="num">Chamadas à API</th>
                <th className="num">Do checkpoint</th>
                <th className="num">Duração</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {info.runs.map((r) => (
                <tr key={r.run_id ?? r.started_at}>
                  <td>{dateTime(r.started_at)}</td>
                  <td className="mono">{r.model ?? "—"}</td>
                  <td>
                    {RUN_STATUS[r.status ?? ""]?.label ?? r.status ?? "—"}
                    {r.fallbacks ? ` · ${r.fallbacks} em contingência` : ""}
                  </td>
                  <td className="num">{num(r.api_calls)}</td>
                  <td className="num">
                    {num(r.cache_calls)}
                    {r.other_model_calls ? ` (${num(r.other_model_calls)} de outro modelo)` : ""}
                  </td>
                  <td className="num">{duration(r.duration_s)}</td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={props.disabled}
                      onClick={() => props.onUseRun(r)}
                      title="Reaproveita tudo desta execução: mesma divisão em partes (registros por chamada e divisão por disciplina) e checkpoints de qualquer modelo. O modelo escolhido faz só o que falta."
                    >
                      Reusar
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </div>
  );
}
