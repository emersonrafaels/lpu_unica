import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, useApi } from "../api";
import { HBars, Stacked } from "../components/charts";
import { DataTable, type Column } from "../components/DataTable";
import { ExportButtons } from "../components/ExportButtons";
import { ClassTag, Drawer, InfoBox, InfoTip, Kpi, Loading, Notice, LabelWithInfo } from "../components/ui";
import { usePanel } from "../context";
import {
  brl,
  brlShort,
  supplierColor,
  dateTime,
  duration,
  num,
  EQUIVALENCE_ORDER,
  COVERAGE_ORDER,
  COMPARABILITY_ORDER,
  pct,
  label,
} from "../format";
import type { Alert, Exclusive, Group, Opportunity, FullResult } from "../types";

type View = "groups" | "opportunities" | "exclusives" | "review" | "alerts";

/** Textos das dicas (ⓘ) da aba Resultado. */
const TIPS = {
  records: "Linhas da base de propostas (todas as fases e fornecedores). Categorias e subtotais não entram nos grupos: são só conciliados.",
  groups: "Conjuntos de itens que o Match Contextual considerou o mesmo serviço (ou o mais próximo) entre os fornecedores. Cada grupo é uma linha do comparativo.",
  equivalent: "Grupos classificados como Equivalente ou Equivalência composta: os únicos em que o menor preço é apontado.",
  exclusives: "Itens localizados em apenas um fornecedor. Não é necessariamente omissão: veja a hipótese (incorporado em outro item, fora do escopo…).",
  review: "Grupos com score abaixo do mínimo, classificação incerta, unidades diferentes ou contradições. Confirme antes de usar na negociação.",
  excess:
    "Soma de quanto cada fornecedor cobra acima do menor preço comparável do mesmo grupo (preço × quantidade do próprio fornecedor). É um teto de negociação, não economia garantida.",
  analyzedValue: "Soma dos itens da proposta que entraram em grupos comparativos (sem categorias, subtotais e linhas de total).",
  declared: "Total que a própria proposta declara (linha de total geral ou soma das categorias). Vazio quando a proposta não traz total.",
  diff: "Valor analisado menos o declarado. Diferente de zero indica erro de soma na proposta ou item fora dos grupos: veja os alertas.",
  comparable: "Parcela do valor da proposta que está em grupos com preço efetivamente comparado com outro fornecedor.",
  present: "Em quantos grupos comparativos desta fase o fornecedor tem pelo menos um item.",
  lowestPrice: "Em quantos grupos comparáveis este fornecedor tem o menor preço.",
  supplierExcess: "Quanto este fornecedor cobra acima do menor preço, somado em todos os grupos comparáveis da fase.",
  proposalValue: "Soma dos itens comparados de cada proposta. Escopos diferentes (itens exclusivos) afetam a comparação direta dos totais.",
  equivalence: "Quão parecidos são os itens de cada grupo, segundo o Match Contextual. Passe o mouse na legenda para ver cada classificação.",
  coverage: "Em quantos fornecedores o serviço do grupo foi localizado.",
  comparability: "Se dá para comparar os preços do grupo e de que forma (preço unitário, composição, após conversão ou com ressalvas).",
  discipline: "Distribuição dos grupos por disciplina de engenharia (classificação feita pelo modelo).",
};

/** Caixa "Como ler este resultado" (recolhível; lembra se foi fechada). */
function HowToRead() {
  return (
    <InfoBox id="resultado-como-ler" title="Como ler este resultado">
      <p>
        O <b>Match Contextual</b> agrupa os itens dos fornecedores que representam o mesmo serviço, pelo contexto técnico (descrição, especificação,
        unidade, hierarquia), e não pelo código ou texto exato. Preços e quantidades vêm sempre da base original: o modelo só agrupa.
      </p>
      <dl>
        <dt>Equivalência</dt>
        <dd>
          <span className="status-tag tone-good">verde</span> confirmada · <span className="status-tag tone-warning">âmbar</span> parcial ou incerta ·{" "}
          <span className="status-tag tone-neutral">cinza</span> sem correspondente.
        </dd>
        <dt>Menor preço</dt>
        <dd>Só é apontado (em verde) em grupos equivalentes com a mesma base de comparação: preço unitário na mesma unidade ou valor total da composição.</dd>
        <dt>Excedente</dt>
        <dd>Quanto um fornecedor cobra acima do menor preço do grupo. Use para priorizar a negociação.</dd>
        <dt>Validação humana</dt>
        <dd>Grupos incertos ou com alertas. Revise-os antes de enviar o resultado; clique em um grupo para ver os itens originais e a justificativa.</dd>
        <dt>Exportar</dt>
        <dd>
          <b>HTML</b> é o relatório para os stakeholders (um arquivo, abre no navegador); <b>Excel</b> tem as 7 abas com fórmulas; <b>Abrir</b> mostra o
          HTML numa aba (Ctrl+P salva em PDF); <b>JSON</b> são os dados completos.
        </dd>
      </dl>
    </InfoBox>
  );
}

/** Título de card com dica. */
const Title = ({ text, info, mb }: { text: string; info: ReactNode; mb?: number }) => (
  <h3 style={mb != null ? { marginBottom: mb } : undefined}>
    <LabelWithInfo text={text} info={info} />
  </h3>
);

/** Aba Resultado: indicadores, gráficos e tabelas de um resultado, com exportação em HTML e Excel. */
export function ResultPage() {
  const { resultId, openResult, goTo } = usePanel();
  const resultsList = useApi(() => api.results(), []);
  const id = resultId ?? resultsList.data?.[0]?.id ?? null;
  const [data, setData] = useState<FullResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [phase, setPhase] = useState<string>("");
  const [overview, setView] = useState<View>("groups");
  const [openGroupItem, setOpenGroupItem] = useState<Group | null>(null);

  useEffect(() => {
    if (!id) return;
    setData(null);
    setError(null);
    api
      .result(id)
      .then((d) => {
        setData(d);
        setPhase(d.summary.phases[0] ?? "");
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [id]);

  if (resultsList.loading) return <Loading what="resultados" />;
  if (resultsList.error) return <Notice kind="error">{resultsList.error}</Notice>;
  if (!id)
    return (
      <div className="card empty stack" style={{ justifyItems: "center" }}>
        <p>Nenhum resultado ainda. Rode a análise pela aba Executar (ou com python main.py).</p>
        <button className="btn btn-primary" onClick={() => goTo("run")}>
          ▶ Executar análise
        </button>
      </div>
    );

  return (
    <>
      <div className="page-head">
        <div>
          <h2>Resultado do Match Contextual</h2>
          <p>
            Grupos de serviços equivalentes entre os fornecedores, preços comparáveis, itens exclusivos e pontos para validação humana. Exporte o relatório
            HTML ou o Excel para enviar aos stakeholders.
          </p>
        </div>
        <label className="field" style={{ minWidth: 300 }}>
          <LabelWithInfo text="Resultado" info="Cada base analisada gera um resultado BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>. Uma nova execução da mesma base o substitui." />
          <select className="input" value={id} onChange={(e) => openResult(e.target.value)}>
            {resultsList.data?.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name} · {dateTime(r.generated_at)}
                {r.id !== r.name ? ` · pasta output/${r.id}` : ""}
              </option>
            ))}
          </select>
        </label>
      </div>
      <HowToRead />
      {error && <Notice kind="error">{error}</Notice>}
      {!data && !error && <Loading what="resultado" />}
      {data && (
        <ResultContent
          data={data}
          phase={phase}
          setPhase={setPhase}
          overview={overview}
          setView={setView}
          openGroup={(groupId) => setOpenGroupItem(data.groups.find((g) => g.comparison_group_id === groupId) ?? null)}
        />
      )}
      {openGroupItem && data && <GroupDetail g={openGroupItem} suppliers={data.summary.suppliers} onClose={() => setOpenGroupItem(null)} />}
    </>
  );
}

function ResultContent(props: {
  data: FullResult;
  phase: string;
  setPhase: (f: string) => void;
  overview: View;
  setView: (v: View) => void;
  openGroup: (id: string) => void;
}) {
  const { data, phase, overview } = props;
  const r = data.summary;
  const g = r.overall;
  const pf = r.per_phase.find((x) => x.phase === phase) ?? r.per_phase[0];
  const suppliers = r.suppliers;
  const lowestValue = pf
    ? [...pf.suppliers].filter((f) => f.analyzed_value && f.has_prices).sort((a, b) => a.analyzed_value - b.analyzed_value)[0]
    : undefined;
  const noPrices = !r.has_prices;
  const suppliersWithoutPrice = [...new Set(r.per_phase.flatMap((x) => x.suppliers.filter((f) => !f.has_prices).map((f) => f.supplier)))];
  const run = data.run;
  const supplierRow = (lbl: string, info: string, value: ReactNode, color?: string) => (
    <>
      <dt>
        {lbl}
        <InfoTip label={lbl}>{info}</InfoTip>
      </dt>
      <dd style={color ? { color: color } : undefined}>{value}</dd>
    </>
  );

  return (
    <>
      <section className="card stack">
        <div className="card-head" style={{ marginBottom: 0 }}>
          <div>
            <h3 className="mono" style={{ fontSize: 15 }}>
              {data.name}
            </h3>
            <p>
              {r.source_files.length > 1 ? `${r.source_files.length} bases (${r.source_files.join(", ")})` : `Base ${r.base}`} · gerado em {dateTime(r.generated_at)} · modelo {r.model} · fornecedores: {suppliers.join(", ")}
              {run.duration_s != null && ` · execução em ${duration(run.duration_s)}`}
              {run.api_calls != null && ` · ${num(run.api_calls)} chamadas à API, ${num(run.cache_calls)} de checkpoint`}
            </p>
          </div>
          <div className="export-wrap">
            <span className="export-label">Exportar</span>
            <ExportButtons id={data.id} name={data.name} />
          </div>
        </div>
      </section>

      {noPrices && (
        <Notice>
          <span>
            <b>Base sem preços: análise só técnica.</b> As bases trazem quantidades, mas não valor unitário nem valor total. Os grupos mostram
            equivalência, cobertura e diferenças de escopo e de quantidade entre os fornecedores. Menor preço, oportunidades e conciliação de valores não se
            aplicam.
          </span>
        </Notice>
      )}
      {!noPrices && suppliersWithoutPrice.length > 0 && (
        <Notice>
          <span>
            <b>Fornecedor(es) sem preços: {suppliersWithoutPrice.join(", ")}.</b> Eles entram na equivalência técnica, mas não na comparação de preços.
          </span>
        </Notice>
      )}

      <div className="kpis kpis-6">
        <Kpi label="Registros analisados" info={TIPS.records} value={num(g.records)} sub={`${num(g.grouped_records)} em grupos comparativos`} />
        <Kpi label="Grupos comparativos" info={TIPS.groups} value={num(g.groups)} sub={`${num(g.compared_groups)} com preço comparado`} />
        <Kpi label="Equivalentes" info={TIPS.equivalent} value={num(g.equivalent)} sub={`${num(g.present_in_all)} presentes em todos os fornecedores`} />
        <Kpi label="Itens exclusivos" info={TIPS.exclusives} value={num(g.exclusives)} sub="localizados em um só fornecedor" />
        <Kpi
          label="Validação humana"
          info={TIPS.review}
          value={num(g.human_review)}
          sub={`${num(g.alerts)} alertas de conciliação · score médio ${num(g.avg_score, 1)}`}
        />
        {noPrices ? (
          <Kpi label="Excedente sobre o menor preço" info={TIPS.excess} value="—" sub="base sem preços: não se aplica" />
        ) : (
          <Kpi label="Excedente sobre o menor preço" info={TIPS.excess} value={brlShort(g.total_excess)} sub="itens comparáveis acima do menor preço" highlight />
        )}
      </div>

      <div className="row" style={{ justifyContent: "space-between" }}>
        <div className="seg-toggle" role="group" aria-label="Fase">
          {r.phases.map((f) => (
            <button key={f} aria-pressed={f === pf?.phase} onClick={() => props.setPhase(f)} title={`Ver indicadores e tabelas da ${f}. Cada fase é analisada de forma independente.`}>
              {f}
            </button>
          ))}
        </div>
        {pf && (
          <span className="small muted">
            {num(pf.groups)} grupos · {num(pf.compared_groups)} comparados · score médio {num(pf.avg_score, 1)} · {num(pf.human_review)} para validação
          </span>
        )}
      </div>

      {pf && (
        <>
          <div className="supplier-cards">
            {pf.suppliers.map((f) => (
              <div key={f.supplier} className="supplier-card" style={{ ["--c" as string]: supplierColor(suppliers, f.supplier) }}>
                <h4>
                  <span>{f.supplier}</span>
                  {lowestValue === f && (
                    <span className="status-tag tone-good" title="Menor valor analisado nesta fase. Compare também o escopo: itens exclusivos mudam o total.">
                      menor valor
                    </span>
                  )}
                </h4>
                {f.has_prices ? (
                  <div className="big" title={TIPS.analyzedValue}>
                    {brl(f.analyzed_value)}
                  </div>
                ) : (
                  <div className="big" title="Base sem preços para este fornecedor: só a equivalência técnica é analisada.">
                    {num(f.grouped_records)} <span className="small muted">itens comparados · sem preços</span>
                  </div>
                )}
                <dl>
                  {f.has_prices && supplierRow("Total declarado", TIPS.declared, brl(f.declared_total))}
                  {f.has_prices && supplierRow("Analisado − declarado", TIPS.diff, brl(f.declared_diff), f.declared_diff ? "var(--critical)" : undefined)}
                  {f.has_prices && supplierRow("% financeiramente comparável", TIPS.comparable, pct(f.comparable_pct))}
                  {supplierRow("Grupos em que está presente", TIPS.present, num(f.groups_present))}
                  {supplierRow("Vezes com o menor preço", TIPS.lowestPrice, num(f.lowest_price_count))}
                  {supplierRow("Itens exclusivos", TIPS.exclusives, num(f.exclusives))}
                  {f.has_prices && supplierRow("Excedente sobre o menor preço", TIPS.supplierExcess, brl(f.excess_over_lowest))}
                </dl>
              </div>
            ))}
          </div>

          <div className="grid grid-2">
            <div className="card">
              {noPrices ? (
                <>
                  <div className="card-head">
                    <Title text="Itens comparados por fornecedor" info="Registros de cada fornecedor que entraram em grupos comparativos (sem categorias e subtotais)." />
                  </div>
                  <HBars
                    items={pf.suppliers.map((f) => ({ label: f.supplier, value: f.grouped_records, color: supplierColor(suppliers, f.supplier) }))}
                    fmt={(v) => num(v)}
                  />
                </>
              ) : (
                <>
                  <div className="card-head">
                    <Title text="Valor das propostas (itens analisados)" info={TIPS.proposalValue} />
                  </div>
                  <HBars
                    items={pf.suppliers.map((f) => ({
                      label: f.supplier,
                      value: f.has_prices ? f.analyzed_value : null,
                      color: supplierColor(suppliers, f.supplier),
                      title: f.has_prices ? undefined : "sem preços na base",
                    }))}
                    fmt={(v) => (v == null ? "sem preços" : brl(v))}
                  />
                </>
              )}
            </div>
            <div className="card stack">
              <div>
                <Title text="Equivalência técnica" info={TIPS.equivalence} mb={8} />
                <Stacked counts={pf.per_equivalence} order={EQUIVALENCE_ORDER} />
              </div>
              <div>
                <Title text="Cobertura entre fornecedores" info={TIPS.coverage} mb={8} />
                <Stacked counts={pf.per_coverage} order={COVERAGE_ORDER} />
              </div>
              <div>
                <Title text="Comparabilidade financeira" info={TIPS.comparability} mb={8} />
                <Stacked counts={pf.per_comparability} order={COMPARABILITY_ORDER} />
              </div>
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <Title text="Grupos por disciplina" info={TIPS.discipline} />
            </div>
            <HBars
              items={Object.entries(pf.per_discipline).map(([d, n]) => ({ label: d, value: n, color: "var(--accent)" }))}
              fmt={(v) => num(v)}
            />
          </div>
        </>
      )}

      <section className="card stack">
        <div className="seg-toggle" role="tablist" aria-label="Detalhe">
          {(
            [
              ["groups", `Grupos (${data.groups.filter((x) => x.phase === pf?.phase).length})`, "Todos os grupos comparativos da fase. Clique numa linha para ver os itens originais."],
              [
                "opportunities",
                `Oportunidades (${r.opportunities.filter((o) => o.phase === pf?.phase).length})`,
                "Fornecedores acima do menor preço comparável, ordenados pelo excedente.",
              ],
              ["exclusives", `Exclusivos (${r.exclusives.filter((x) => x.phase === pf?.phase).length})`, TIPS.exclusives],
              ["review", `Validação humana (${r.human_review.filter((x) => x.phase === pf?.phase).length})`, TIPS.review],
              [
                "alerts",
                `Alertas (${r.alerts.filter((x) => x.phase === pf?.phase).length})`,
                "Verificações automáticas: totais declarados que não batem, subtotais divergentes, ids inválidos devolvidos pelo modelo.",
              ],
            ] as [View, string, string][]
          ).map(([v, t, tip]) => (
            <button key={v} role="tab" aria-pressed={overview === v} onClick={() => props.setView(v)} title={tip}>
              {t}
            </button>
          ))}
        </div>
        {overview === "groups" && <GroupsTable groups={data.groups.filter((x) => x.phase === pf?.phase)} suppliers={suppliers} open={props.openGroup} />}
        {overview === "opportunities" && <OpportunitiesTable rows={r.opportunities.filter((o) => o.phase === pf?.phase)} open={props.openGroup} />}
        {overview === "exclusives" && <ExclusivesTable rows={r.exclusives.filter((x) => x.phase === pf?.phase)} open={props.openGroup} />}
        {overview === "review" && (
          <DataTable
            rows={r.human_review.filter((x) => x.phase === pf?.phase)}
            rowKey={(x) => x.group_id}
            onRowClick={(x) => props.openGroup(x.group_id)}
            empty="Nenhum grupo exige validação humana nesta fase."
            columns={[
              { key: "g", label: "Grupo", value: (x) => x.group_id, render: (x) => <span className="mono small">{x.group_id}</span> },
              { key: "d", label: "Serviço", className: "col-larga", value: (x) => x.description, render: (x) => x.description },
              { key: "c", label: "Classificação", filter: "select", value: (x) => label(x.classification), render: (x) => <ClassTag code={x.classification} /> },
              {
                key: "s",
                label: "Score",
                className: "num",
                info: "Confiança do Match Contextual no agrupamento (0 a 100). Abaixo do mínimo configurado, o grupo vai para validação.",
                value: (x) => x.score,
                render: (x) => num(x.score),
              },
              { key: "m", label: "Motivos", value: (x) => x.reasons.join(" "), render: (x) => <span className="small">{x.reasons.join(" · ")}</span> },
            ]}
          />
        )}
        {overview === "alerts" && <AlertsTable rows={r.alerts.filter((x) => x.phase === pf?.phase)} />}
      </section>

      {Object.values(r.model_scope_divergences).some((d) => d.length) && (
        <section className="card">
          <div className="card-head">
            <Title
              text="Principais divergências de escopo"
              info="Diferenças relevantes de escopo entre as propostas apontadas pelo modelo ao analisar a fase (ex.: um fornecedor inclui um serviço que os outros não)."
            />
          </div>
          <ul className="search-list">
            {Object.entries(r.model_scope_divergences).flatMap(([f, ds]) =>
              ds.map((d, i) => (
                <li key={f + i}>
                  <b>{f}:</b> {d}
                </li>
              )),
            )}
          </ul>
        </section>
      )}

      <details className="card">
        <summary>Limitações da análise</summary>
        <ul className="search-list" style={{ marginTop: 10 }}>
          {r.limitations.map((l, i) => (
            <li key={i} className="small">
              {l}
            </li>
          ))}
        </ul>
      </details>
    </>
  );
}

/** Valor do fornecedor na base de comparação do grupo. */
function valueInGroup(g: Group, supplier: string): number | null {
  const f = g.suppliers.find((x) => x.supplier_name === supplier);
  if (!f || f.coverage_status !== "PRESENTE") return null;
  return g.comparison_basis === "PRECO_UNITARIO" ? (f.unit_prices[0] ?? null) : f.composition_total;
}

function GroupsTable({ groups, suppliers, open }: { groups: Group[]; suppliers: string[]; open: (id: string) => void }) {
  const columns = useMemo<Column<Group>[]>(
    () => [
      { key: "id", label: "Grupo", value: (g) => g.comparison_group_id, render: (g) => <span className="mono small">{g.comparison_group_id}</span> },
      { key: "discipline", label: "Disciplina", filter: "select", className: "col-media", value: (g) => g.discipline, render: (g) => <span className="small">{g.discipline}</span> },
      {
        key: "desc",
        label: "Serviço",
        className: "col-larga",
        value: (g) => g.standard_description,
        render: (g) => (
          <div>
            <div className="cell-strong">{g.standard_description}</div>
            <div className="cell-sub">{[g.category, g.subcategory].filter(Boolean).join(" / ")}</div>
          </div>
        ),
      },
      {
        key: "equivalence",
        label: "Equivalência",
        filter: "select",
        info: "Classificação técnica do grupo pelo Match Contextual.",
        value: (g) => label(g.equivalence_class),
        render: (g) => <ClassTag code={g.equivalence_class} />,
      },
      {
        key: "coverage",
        label: "Cobertura",
        filter: "select",
        info: "Em quantos fornecedores o serviço do grupo foi localizado.",
        value: (g) => label(g.coverage_class),
        render: (g) => <ClassTag code={g.coverage_class} />,
      },
      ...suppliers.map<Column<Group>>((f) => ({
        key: `f-${f}`,
        label: f,
        className: "num",
        info: "Preço unitário (comparação direta) ou valor total da composição; o menor preço aparece em verde.",
        value: (g) => valueInGroup(g, f),
        render: (g) => {
          const v = valueInGroup(g, f);
          const present = g.suppliers.some((x) => x.supplier_name === f && x.coverage_status === "PRESENTE");
          if (!present) return <span className="muted small">não localizado</span>;
          return <span className={g.lowest_price_supplier === f ? "lowest-price" : ""}>{brl(v)}</span>;
        },
      })),
      {
        key: "diff",
        label: "Maior × menor",
        info: "Quanto o maior preço do grupo supera o menor, em porcentagem. Só em grupos com preço comparado.",
        className: "num",
        value: (g) => g.max_min_diff_pct,
        render: (g) => pct(g.max_min_diff_pct),
      },
      {
        key: "score",
        label: "Score",
        className: "num",
        info: "Confiança do Match Contextual no agrupamento (0 a 100). É uma avaliação heurística, não uma probabilidade.",
        value: (g) => g.confidence_score,
        render: (g) => num(g.confidence_score),
      },
      {
        key: "val",
        label: "Validação",
        info: "Grupos que precisam de revisão humana antes do uso. Clique na linha para ver os motivos.",
        filter: "select",
        value: (g) => (g.needs_human_review ? "Sim" : "Não"),
        render: (g) => (g.needs_human_review ? <span className="status-tag tone-warning">validar</span> : <span className="muted small">—</span>),
      },
    ],
    [suppliers],
  );
  return <DataTable rows={groups} columns={columns} rowKey={(g) => g.comparison_group_id} onRowClick={(g) => open(g.comparison_group_id)} label="Grupos comparativos" />;
}

function OpportunitiesTable({ rows, open }: { rows: Opportunity[]; open: (id: string) => void }) {
  return (
    <DataTable
      rows={rows}
      rowKey={(o) => o.group_id + o.supplier}
      onRowClick={(o) => open(o.group_id)}
      empty="Nenhum grupo comparável com diferença de preço nesta fase."
      columns={[
        { key: "g", label: "Grupo", value: (o) => o.group_id, render: (o) => <span className="mono small">{o.group_id}</span> },
        { key: "d", label: "Serviço", className: "col-larga", value: (o) => o.description, render: (o) => o.description },
        { key: "f", label: "Fornecedor", filter: "select", value: (o) => o.supplier, render: (o) => o.supplier },
        { key: "b", label: "Base", filter: "select", value: (o) => label(o.base), render: (o) => <ClassTag code={o.base} /> },
        { key: "p", label: "Preço do fornecedor", className: "num", value: (o) => o.supplier_price, render: (o) => brl(o.supplier_price) },
        { key: "m", label: "Menor preço", className: "num", value: (o) => o.lowest_price, render: (o) => <span className="lowest-price">{brl(o.lowest_price)}</span> },
        { key: "fm", label: "Quem tem o menor", filter: "select", value: (o) => o.lowest_price_supplier, render: (o) => o.lowest_price_supplier },
        { key: "diff_pct", label: "Diferença", className: "num", value: (o) => o.diff_pct, render: (o) => pct(o.diff_pct) },
        {
          key: "e",
          label: "Excedente",
          className: "num",
          info: "Quanto o fornecedor cobra acima do menor preço comparável (preço × quantidade do próprio fornecedor).",
          value: (o) => o.excess,
          render: (o) => <b>{brl(o.excess)}</b>,
        },
      ]}
    />
  );
}

function ExclusivesTable({ rows, open }: { rows: Exclusive[]; open: (id: string) => void }) {
  return (
    <DataTable
      rows={rows}
      rowKey={(x) => x.record_id}
      onRowClick={(x) => open(x.group_id)}
      empty="Nenhum item exclusivo nesta fase."
      columns={[
        { key: "f", label: "Fornecedor", filter: "select", value: (x) => x.supplier, render: (x) => x.supplier },
        { key: "i", label: "Item", value: (x) => x.item_id, render: (x) => <span className="mono small">{x.item_id}</span> },
        { key: "d", label: "Descrição original", className: "col-larga", value: (x) => x.description, render: (x) => x.description },
        { key: "q", label: "Qtd", className: "num", value: (x) => x.qty, render: (x) => `${num(x.qty, 2)} ${x.unit}` },
        { key: "v", label: "Valor total", className: "num", value: (x) => x.total_price, render: (x) => brl(x.total_price) },
        { key: "c", label: "Cobertura", filter: "select", value: (x) => label(x.coverage), render: (x) => <ClassTag code={x.coverage} /> },
        {
          key: "j",
          label: "Hipótese para a ausência",
          info: "Item sem correspondência não é automaticamente omissão: pode estar incorporado, agrupado, com outra nomenclatura ou fora do escopo.",
          value: (x) => x.rationale,
          render: (x) => <span className="small">{x.rationale || "—"}</span>,
        },
      ]}
    />
  );
}

function AlertsTable({ rows }: { rows: Alert[] }) {
  return (
    <DataTable
      rows={rows}
      rowKey={(a) => a.kind + a.description}
      empty="Nenhum alerta de conciliação nesta fase."
      columns={[
        { key: "f", label: "Fornecedor", filter: "select", value: (a) => a.supplier ?? "—", render: (a) => a.supplier ?? "—" },
        { key: "t", label: "Tipo", filter: "select", value: (a) => a.kind, render: (a) => <span className="mono small">{a.kind}</span> },
        { key: "d", label: "Descrição", value: (a) => a.description, render: (a) => a.description },
        { key: "r", label: "Registros", value: (a) => a.record_ids.join(", "), render: (a) => <span className="mono small">{a.record_ids.join(", ")}</span> },
      ]}
    />
  );
}

/** Detalhe de um grupo: itens originais de cada fornecedor, valores, justificativa e divergências. */
function GroupDetail({ g, suppliers, onClose }: { g: Group; suppliers: string[]; onClose: () => void }) {
  return (
    <Drawer
      onClose={onClose}
      title={
        <div>
          <div className="mono small muted">
            {g.phase} · {g.comparison_group_id} · {g.relationship_type}
          </div>
          <h3 style={{ margin: "2px 0 6px" }}>{g.standard_description}</h3>
          <div className="row">
            <ClassTag code={g.equivalence_class} />
            <ClassTag code={g.coverage_class} />
            <ClassTag code={g.financial_comparability} />
            <span className="status-tag tone-neutral" title="Confiança do Match Contextual no agrupamento (0 a 100)">
              score {g.confidence_score}
            </span>
            <span className="status-tag tone-neutral" title="Tipo de relacionamento: 1:1 (um item por fornecedor), 1:N / N:1 / N:N (composições) ou 1:0 (sem correspondente)">
              {g.relationship_type}
            </span>
          </div>
        </div>
      }
    >
      {g.needs_human_review && (
        <Notice>
          <span>
            <b>Requer validação humana:</b> {g.human_review_reasons.join(" · ")}
          </span>
        </Notice>
      )}
      <div>
        <h4>Justificativa técnica</h4>
        <p className="small">{g.technical_rationale}</p>
      </div>
      <div>
        <h4 style={{ marginBottom: 8 }}>
          Itens por fornecedor · base de comparação: {label(g.comparison_basis)}
          {g.lowest_comparable_price != null && ` · menor preço ${brl(g.lowest_comparable_price)} (${g.lowest_price_supplier})`}
        </h4>
        <div className="supplier-values">
          {suppliers.map((name) => {
            const f = g.suppliers.find((x) => x.supplier_name === name);
            const present = f?.coverage_status === "PRESENTE";
            return (
              <div key={name} className={`supplier-value${present ? "" : " absent"}`} style={{ ["--c" as string]: supplierColor(suppliers, name) }}>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <b>{name}</b>
                  {present ? (
                    <span className={g.lowest_price_supplier === name ? "lowest-price" : ""}>
                      {brl(f!.composition_total)}
                      {f!.composition_incomplete && " (parcial)"}
                    </span>
                  ) : (
                    <span className="muted small">NÃO LOCALIZADO</span>
                  )}
                </div>
                {present &&
                  f!.original_record_ids.map((rid, i) => (
                    <div key={rid} className="small" style={{ marginTop: 6 }}>
                      <span className="mono muted">{f!.original_item_ids[i]}</span> {f!.original_descriptions[i]}
                      <div className="muted">
                        {num(f!.quantities[i], 2)} {f!.units[i] ?? ""} × {brl(f!.unit_prices[i])} = {brl(f!.total_prices[i])}
                      </div>
                    </div>
                  ))}
                {f?.technical_notes && <div className="small muted" style={{ marginTop: 6 }}>{f.technical_notes}</div>}
              </div>
            );
          })}
        </div>
      </div>
      {g.divergences.length > 0 && (
        <div>
          <h4>Divergências identificadas</h4>
          <ul className="search-list small">
            {g.divergences.map((d, i) => (
              <li key={i}>
                <b>{d.kind}</b> ({d.origin === "computed" ? "cálculo" : "modelo"}): {d.description}
              </li>
            ))}
          </ul>
        </div>
      )}
      {(g.absence_hypothesis || g.absence_rationale) && (
        <div>
          <h4>Hipótese para a ausência</h4>
          <p className="small">{[g.absence_hypothesis, g.absence_rationale].filter(Boolean).join(" — ")}</p>
        </div>
      )}
    </Drawer>
  );
}
