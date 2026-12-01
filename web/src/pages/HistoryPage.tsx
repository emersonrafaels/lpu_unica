import { api, useApi } from "../api";
import { DataTable } from "../components/DataTable";
import { ExportButtons } from "../components/ExportButtons";
import { InfoBox, Loading, Notice } from "../components/ui";
import { usePanel } from "../context";
import { dateTime, duration, num } from "../format";

/** Aba Histórico: todos os resultados em output/ (do painel ou do main.py), com exportação. */
export function HistoryPage() {
  const { openResult } = usePanel();
  const resultsList = useApi(() => api.results(), []);
  return (
    <>
      <div className="page-head">
        <div>
          <h2>Histórico de resultados</h2>
          <p>Todos os resultados gravados em <code>output/</code>, seja pelo painel ou pelo <code>python main.py</code>. Clique numa linha para abrir.</p>
        </div>
        <button className="btn" onClick={() => void resultsList.reload()} title="Lê de novo a pasta output/ (ex.: depois de rodar pelo terminal)">
          ↻ Atualizar
        </button>
      </div>
      <InfoBox id="history" title="Como os resultados são nomeados e guardados">
        <ul>
          <li>
            Cada base gera um resultado chamado <code>BASE_RESULTADO_MATCH_CONTEXTUAL_&lt;NOME_DA_BASE&gt;</code>, em maiúsculas e sem acentos. Por
            exemplo, <code>base_ficticia.csv</code> gera <code>BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA</code>.
          </li>
          <li>
            A pasta em <code>output/</code> e os arquivos <code>.xlsx</code>, <code>.html</code> e <code>.json</code> têm esse mesmo nome, inclusive quando
            baixados pelo painel.
          </li>
          <li>Rodar de novo a mesma base substitui o resultado e reaproveita os checkpoints: só o que mudou volta ao modelo.</li>
        </ul>
      </InfoBox>
      {resultsList.loading && <Loading what="histórico" />}
      {resultsList.error && <Notice kind="error">{resultsList.error}</Notice>}
      {resultsList.data && (
        <section className="card">
          <DataTable
            rows={resultsList.data}
            rowKey={(r) => r.id}
            onRowClick={(r) => openResult(r.id)}
            empty="Nenhum resultado em output/ ainda."
            columns={[
              {
                key: "name",
                label: "Resultado",
                className: "col-larga",
                info: "Nome padronizado do resultado (pasta e arquivos) e a base de origem.",
                value: (r) => `${r.name} ${r.base} ${r.suppliers.join(" ")}`,
                render: (r) => (
                  <div>
                    <div className="cell-strong mono small">
                      {r.name}
                      {!r.has_prices && (
                        <span className="status-tag tone-warning" style={{ marginLeft: 6 }} title="Base sem preços: análise só técnica">
                          sem preços
                        </span>
                      )}
                    </div>
                    <div className="cell-sub">
                      {r.source_files.length > 1 ? `${r.source_files.length} bases` : `base ${r.base}`} ·{" "}
                      <span title={r.suppliers.join(", ")}>
                        {r.suppliers.length} fornecedores, {r.phases.length} fases
                      </span>
                      {r.id !== r.name && <span title="Pasta gravada antes da padronização de nomes ou com --output personalizada"> · pasta output/{r.id}</span>}
                    </div>
                  </div>
                ),
              },
              { key: "data", label: "Gerado em", className: "nowrap", value: (r) => r.generated_at, filter: "none", render: (r) => dateTime(r.generated_at) },
              { key: "model", label: "Modelo", filter: "select", className: "col-media", value: (r) => r.model, render: (r) => <span className="small">{r.model}</span> },
              { key: "groups", label: "Grupos", className: "num", info: "Grupos comparativos em todas as fases.", value: (r) => r.groups, render: (r) => num(r.groups) },
              {
                key: "val",
                label: "Validação",
                className: "num",
                info: "Grupos que exigem validação humana antes do uso.",
                value: (r) => r.human_review,
                render: (r) => num(r.human_review),
              },
              { key: "duration", label: "Duração", className: "num nowrap", value: (r) => r.duration_s, render: (r) => duration(r.duration_s) },
              {
                key: "calls",
                label: "Chamadas",
                className: "num",
                info: "Chamadas novas à API / reaproveitadas dos checkpoints (sem custo) na última execução.",
                value: (r) => r.api_calls,
                render: (r) => (r.api_calls == null ? "—" : `${num(r.api_calls)} / ${num(r.cache_calls)}`),
              },
              {
                key: "export",
                label: "Exportar",
                info: "HTML: relatório para stakeholders · Excel: 7 abas · Abrir: HTML em outra aba · JSON: dados completos.",
                render: (r) => <ExportButtons id={r.id} name={r.name} size="sm" />,
              },
            ]}
          />
        </section>
      )}
    </>
  );
}
