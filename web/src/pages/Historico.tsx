import { api, useApi } from "../api";
import { DataTable } from "../components/DataTable";
import { Exportar } from "../components/Exportar";
import { InfoBox, Loading, Notice } from "../components/ui";
import { usePainel } from "../context";
import { dataHora, duracao, num } from "../format";

/** Aba Histórico: todos os resultados em saida/ (do painel ou do main.py), com exportação. */
export function Historico() {
  const { abrirResultado } = usePainel();
  const lista = useApi(() => api.resultados(), []);
  return (
    <>
      <div className="page-head">
        <div>
          <h2>Histórico de resultados</h2>
          <p>Todos os resultados gravados em <code>saida/</code>, seja pelo painel ou pelo <code>python main.py</code>. Clique numa linha para abrir.</p>
        </div>
        <button className="btn" onClick={() => void lista.reload()} title="Lê de novo a pasta saida/ (ex.: depois de rodar pelo terminal)">
          ↻ Atualizar
        </button>
      </div>
      <InfoBox id="historico" titulo="Como os resultados são nomeados e guardados">
        <ul>
          <li>
            Cada base gera um resultado chamado <code>BASE_RESULTADO_MATCH_CONTEXTUAL_&lt;NOME_DA_BASE&gt;</code>, em maiúsculas e sem acentos. Por
            exemplo, <code>base_ficticia.csv</code> gera <code>BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA</code>.
          </li>
          <li>
            A pasta em <code>saida/</code> e os arquivos <code>.xlsx</code>, <code>.html</code> e <code>.json</code> têm esse mesmo nome, inclusive quando
            baixados pelo painel.
          </li>
          <li>Rodar de novo a mesma base substitui o resultado e reaproveita os checkpoints: só o que mudou volta ao modelo.</li>
        </ul>
      </InfoBox>
      {lista.loading && <Loading what="histórico" />}
      {lista.error && <Notice kind="error">{lista.error}</Notice>}
      {lista.data && (
        <section className="card">
          <DataTable
            rows={lista.data}
            rowKey={(r) => r.id}
            onRowClick={(r) => abrirResultado(r.id)}
            empty="Nenhum resultado em saida/ ainda."
            columns={[
              {
                key: "nome",
                label: "Resultado",
                className: "col-larga",
                info: "Nome padronizado do resultado (pasta e arquivos) e a base de origem.",
                value: (r) => `${r.nome} ${r.base} ${r.fornecedores.join(" ")}`,
                render: (r) => (
                  <div>
                    <div className="cell-strong mono small">
                      {r.nome}
                      {!r.possui_precos && (
                        <span className="status-tag tom-atencao" style={{ marginLeft: 6 }} title="Base sem preços: análise só técnica">
                          sem preços
                        </span>
                      )}
                    </div>
                    <div className="cell-sub">
                      {r.arquivos_origem.length > 1 ? `${r.arquivos_origem.length} bases` : `base ${r.base}`} ·{" "}
                      <span title={r.fornecedores.join(", ")}>
                        {r.fornecedores.length} fornecedores, {r.fases.length} fases
                      </span>
                      {r.id !== r.nome && <span title="Pasta gravada antes da padronização de nomes ou com --saida personalizada"> · pasta saida/{r.id}</span>}
                    </div>
                  </div>
                ),
              },
              { key: "data", label: "Gerado em", className: "nowrap", value: (r) => r.gerado_em, filter: "none", render: (r) => dataHora(r.gerado_em) },
              { key: "modelo", label: "Modelo", filter: "select", className: "col-media", value: (r) => r.modelo, render: (r) => <span className="small">{r.modelo}</span> },
              { key: "grupos", label: "Grupos", className: "num", info: "Grupos comparativos em todas as fases.", value: (r) => r.grupos, render: (r) => num(r.grupos) },
              {
                key: "val",
                label: "Validação",
                className: "num",
                info: "Grupos que exigem validação humana antes do uso.",
                value: (r) => r.validacao_humana,
                render: (r) => num(r.validacao_humana),
              },
              { key: "dur", label: "Duração", className: "num nowrap", value: (r) => r.duracao_s, render: (r) => duracao(r.duracao_s) },
              {
                key: "cham",
                label: "Chamadas",
                className: "num",
                info: "Chamadas novas à API / reaproveitadas dos checkpoints (sem custo) na última execução.",
                value: (r) => r.chamadas_api,
                render: (r) => (r.chamadas_api == null ? "—" : `${num(r.chamadas_api)} / ${num(r.chamadas_cache)}`),
              },
              {
                key: "exp",
                label: "Exportar",
                info: "HTML: relatório para stakeholders · Excel: 7 abas · Abrir: HTML em outra aba · JSON: dados completos.",
                render: (r) => <Exportar id={r.id} nome={r.nome} tamanho="sm" />,
              },
            ]}
          />
        </section>
      )}
    </>
  );
}
