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
import type { Alert, Exclusive, Group, Opportunity, FullResult, PhaseSummary } from "../types";

type Detail = "groups" | "opportunities" | "exclusives" | "review" | "alerts";
type View = "exec" | "ds";

/** Textos das dicas (ⓘ) da aba Resultado. */
const TIPS = {
  records: "Linhas lidas das propostas (todas as fornecedoras do escopo). Categorias e subtotais não viram serviços: são só conciliados.",
  groups: "Cada grupo é um serviço: junta o item correspondente de cada fornecedor, mesmo com nome ou código diferente. É uma linha do comparativo.",
  score: "Confiança da IA no agrupamento (0 a 100). É uma avaliação heurística, não uma probabilidade.",
  exclusives: "Itens localizados em apenas uma proposta. Não é necessariamente omissão: veja a hipótese (incorporado em outro item, fora do escopo…).",
  review: "Serviços com score abaixo do mínimo, classificação incerta, unidades diferentes ou contradições. Confirme antes de usar na negociação.",
  excess:
    "Soma de quanto cada fornecedor cobra acima do menor preço comparável do mesmo serviço (preço × quantidade do próprio fornecedor). É um teto de negociação, não economia garantida.",
  analyzedValue: "Soma dos itens da proposta que entraram em serviços (sem categorias, subtotais e linhas de total).",
  declared: "Total que a própria proposta declara (linha de total geral ou soma das categorias). Vazio quando alguma fase do escopo não traz total.",
  diff: "Valor analisado menos o declarado. Diferente de zero indica erro de soma na proposta ou item fora dos grupos: veja os alertas.",
  comparable: "Parcela do valor da proposta que está em serviços com preço efetivamente comparado com outro fornecedor.",
  present: "Em quantos serviços do escopo o fornecedor tem pelo menos um item.",
  lowestPrice: "Em quantos serviços comparáveis este fornecedor tem o menor preço.",
  supplierExcess: "Quanto este fornecedor cobra acima do menor preço, somado em todos os serviços comparáveis do escopo.",
  equivalence: "Quão parecidos são os itens de cada grupo, segundo a IA. Passe o mouse na legenda para ver cada classificação.",
  coverage: "Em quantos fornecedores o serviço do grupo foi localizado.",
  comparability: "Se dá para comparar os preços do grupo e de que forma (preço unitário, composição, após conversão ou com ressalvas).",
  discipline: "Distribuição dos grupos por disciplina de engenharia (classificação feita pela IA).",
};

const GLOSSARY: [string, string][] = [
  ["Serviço", "Um item de obra (ex.: concreto, pintura) com a linha correspondente de cada fornecedor lado a lado, mesmo que cada um use nome ou código diferente."],
  ["Mesmo serviço confirmado", "A IA conferiu escopo, especificação e unidade e concluiu que os fornecedores estão cotando a mesma coisa."],
  ["Preço comparado lado a lado", "Serviço confirmado em que os preços estão na mesma unidade (ou o total do conjunto de itens), então dá para dizer quem é mais barato."],
  ["Potencial de negociação", "Quanto cada fornecedor cobra acima do menor preço oferecido para o mesmo serviço, somado. É o máximo que se pode negociar, não economia garantida."],
  ["Conferência humana", "Serviço em que a IA ficou em dúvida. Alguém da equipe técnica deve confirmar antes da decisão."],
];

const plural = (n: number, one: string, many: string) => `${num(n)} ${n === 1 ? one : many}`;

/** Título de card com dica. */
const Title = ({ text, info, mb }: { text: string; info: ReactNode; mb?: number }) => (
  <h3 style={mb != null ? { marginBottom: mb } : undefined}>
    <LabelWithInfo text={text} info={info} />
  </h3>
);

/** Aba Resultado: visão executiva e visão ciência de dados, filtradas pelo escopo (todas as fases ou uma fase). */
export function ResultPage() {
  const { resultId, openResult, goTo } = usePanel();
  const resultsList = useApi(() => api.results(), []);
  const id = resultId ?? resultsList.data?.[0]?.id ?? null;
  const [data, setData] = useState<FullResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [scopeKey, setScopeKey] = useState<string>("");
  const [view, setView] = useState<View>("exec");
  const [detail, setDetail] = useState<Detail>("groups");
  const [openGroupItem, setOpenGroupItem] = useState<Group | null>(null);

  useEffect(() => {
    if (!id) return;
    setData(null);
    setError(null);
    api
      .result(id)
      .then((d) => {
        setData(d);
        setScopeKey((d.summary.scopes ?? d.summary.per_phase)[0]?.key ?? "");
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
          <h2>Resultado da comparação</h2>
          <p>
            A <b>visão executiva</b> resume quanto dá para negociar e quem tem a melhor proposta; a <b>visão ciência de dados</b> traz as classificações e
            todas as tabelas de detalhe. O seletor de fase filtra todos os números da tela.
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
      {error && <Notice kind="error">{error}</Notice>}
      {!data && !error && <Loading what="resultado" />}
      {data && !data.summary.scopes && (
        <Notice kind="error">Resultado em formato antigo para este painel. Reinicie o painel (python main.py --panel) e recarregue a página.</Notice>
      )}
      {data?.summary.scopes && (
        <ResultContent
          data={data}
          scopeKey={scopeKey}
          setScopeKey={setScopeKey}
          view={view}
          setView={setView}
          detail={detail}
          setDetail={setDetail}
          openGroup={(groupId) => setOpenGroupItem(data.groups.find((g) => g.comparison_group_id === groupId) ?? null)}
        />
      )}
      {openGroupItem && data && <GroupDetail g={openGroupItem} suppliers={data.summary.suppliers} onClose={() => setOpenGroupItem(null)} />}
    </>
  );
}

function ResultContent(props: {
  data: FullResult;
  scopeKey: string;
  setScopeKey: (k: string) => void;
  view: View;
  setView: (v: View) => void;
  detail: Detail;
  setDetail: (d: Detail) => void;
  openGroup: (id: string) => void;
}) {
  const { data, view } = props;
  const r = data.summary;
  const sc = r.scopes.find((x) => x.key === props.scopeKey) ?? r.scopes[0];
  const noPrices = !r.has_prices;
  const suppliersWithoutPrice = [...new Set(r.per_phase.flatMap((x) => x.suppliers.filter((f) => !f.has_prices).map((f) => f.supplier)))];
  const run = data.run;

  return (
    <>
      <section className="card stack">
        <div className="card-head" style={{ marginBottom: 0 }}>
          <div>
            <h3 className="mono" style={{ fontSize: 15 }}>
              {data.name}
            </h3>
            <p>
              {r.source_files.length > 1 ? `${r.source_files.length} bases (${r.source_files.join(", ")})` : `Base ${r.base}`} · gerado em {dateTime(r.generated_at)} · modelo {r.model} · fornecedores: {r.suppliers.join(", ")}
              {run.duration_s != null && ` · execução em ${duration(run.duration_s)}`}
            </p>
          </div>
          <div className="export-wrap">
            <span className="export-label">Exportar</span>
            <ExportButtons id={data.id} name={data.name} />
          </div>
        </div>
      </section>

      <div className="result-controls">
        <div className="seg-toggle seg-lg seg-view" role="tablist" aria-label="Visão">
          <button role="tab" aria-pressed={view === "exec"} onClick={() => props.setView("exec")} title="Resumo para decisão: potencial de negociação, ranking e pontos de atenção.">
            Visão executiva
          </button>
          <button role="tab" aria-pressed={view === "ds"} onClick={() => props.setView("ds")} title="Classificações técnicas, distribuições e todas as tabelas de detalhe.">
            Visão ciência de dados
          </button>
        </div>
        {r.scopes.length > 1 && (
          <div className="seg-toggle seg-lg" role="group" aria-label="Fase">
            {r.scopes.map((s) => (
              <button key={s.key} aria-pressed={s.key === sc.key} onClick={() => props.setScopeKey(s.key)} title={`Todos os números da tela passam a considerar: ${s.phase}.`}>
                {s.phase}
              </button>
            ))}
          </div>
        )}
      </div>

      {noPrices && (
        <Notice>
          <span>
            <b>Base sem preços: análise só técnica.</b> As propostas trazem quantidades, mas não valores. A análise mostra o que cada fornecedor cotou e onde
            os escopos divergem; menor preço e negociação não se aplicam.
          </span>
        </Notice>
      )}
      {!noPrices && suppliersWithoutPrice.length > 0 && (
        <Notice>
          <span>
            <b>Fornecedor(es) sem preços: {suppliersWithoutPrice.join(", ")}.</b> Entram na comparação técnica, mas não na de preços.
          </span>
        </Notice>
      )}

      {view === "exec" ? (
        <ExecView data={data} sc={sc} openGroup={props.openGroup} goDetail={(d) => (props.setDetail(d), props.setView("ds"))} />
      ) : (
        <DataScienceView data={data} sc={sc} detail={props.detail} setDetail={props.setDetail} openGroup={props.openGroup} />
      )}
    </>
  );
}

/* ------------------------------------------------------------------------------------------------ visão executiva */

function ExecView({ data, sc, openGroup, goDetail }: { data: FullResult; sc: PhaseSummary; openGroup: (id: string) => void; goDetail: (d: Detail) => void }) {
  const r = data.summary;
  const hasPrices = r.has_prices;
  const f = sc.funnel;
  const nSup = r.suppliers.length;
  const ops = r.opportunities.filter((o) => sc.phases.includes(o.phase));
  const gap = sc.priciest_value != null && sc.cheapest_value != null ? sc.priciest_value - sc.cheapest_value : null;

  let headline: ReactNode, lead: string;
  if (hasPrices && sc.total_excess > 0) {
    headline = (
      <>
        Até <em>{brlShort(sc.total_excess)}</em> em potencial de negociação
      </>
    );
    lead = `É quanto se reduziria se cada fornecedor igualasse o menor preço oferecido nos ${plural(f.price_compared, "serviço comparado", "serviços comparados")} lado a lado. É um teto para a negociação, não uma economia garantida.`;
  } else if (hasPrices) {
    headline = (
      <>
        <em>{num(f.services)}</em> serviços comparados entre {num(nSup)} propostas
      </>
    );
    lead = "Não foi encontrada diferença de preço nos serviços comparáveis deste escopo.";
  } else {
    headline = (
      <>
        <em>{num(f.services)}</em> serviços mapeados entre {num(nSup)} propostas
      </>
    );
    lead = "Base sem preços: a análise mostra o que cada fornecedor cotou e onde os escopos divergem.";
  }

  const steps: [number, string, string][] = [
    [
      f.services,
      "serviços identificados",
      `A IA leu ${plural(sc.records, "linha", "linhas")} das propostas e organizou os itens em serviços. Cada serviço junta o item correspondente de cada fornecedor, mesmo com nomes ou códigos diferentes.`,
    ],
    [f.multi_supplier, "cotados por mais de um fornecedor", `Os outros ${num(f.services - f.multi_supplier)} aparecem em uma única proposta.`],
    [
      f.same_service,
      "confirmados como o mesmo serviço",
      `Nos outros ${num(f.multi_supplier - f.same_service)}, há diferença de escopo, material ou especificação: não dá para dizer quem é mais barato sem conferir.`,
    ],
  ];
  if (hasPrices) steps.push([f.price_compared, "com preço comparado lado a lado", "Mesma unidade e mesmo escopo: é aqui que o menor preço e o potencial de negociação são calculados."]);

  const priced = hasPrices && sc.suppliers.some((s) => s.has_prices);
  const ranked = priced ? [...sc.suppliers].sort((a, b) => Number(!a.has_prices) - Number(!b.has_prices) || a.analyzed_value - b.analyzed_value) : sc.suppliers;
  const maxValue = Math.max(1, ...sc.suppliers.map((s) => s.analyzed_value));

  return (
    <>
      <section className="exec-hero">
        <div className="eyebrow">Resultado · {sc.phase}</div>
        <h2 className="headline">{headline}</h2>
        <p className="lead">{lead}</p>
        <div className="hstats">
          {hasPrices && sc.cheapest_supplier && (
            <div className="hstat">
              <div className="hlabel">Proposta de menor valor</div>
              <div className="hvalue">{brlShort(sc.cheapest_value)}</div>
              <div className="hsub">{sc.cheapest_supplier}</div>
            </div>
          )}
          {hasPrices && gap != null && sc.priciest_supplier && (
            <div className="hstat">
              <div className="hlabel">Diferença entre a menor e a maior</div>
              <div className="hvalue">{brlShort(gap)}</div>
              <div className="hsub">
                {pct(sc.priciest_value ? gap / sc.priciest_value : null)} abaixo de {sc.priciest_supplier}
              </div>
            </div>
          )}
          <div className="hstat">
            <div className="hlabel">Mesmo serviço confirmado</div>
            <div className="hvalue">
              {num(f.same_service)} <small>de {num(f.services)}</small>
            </div>
            <div className="hsub">serviços prontos para comparar</div>
          </div>
          <div className="hstat">
            <div className="hlabel">Precisam de conferência</div>
            <div className="hvalue">{num(sc.human_review)}</div>
            <div className="hsub">serviços com dúvida técnica ou de valor</div>
          </div>
        </div>
        <p className="power">
          A IA leu <b>{num(sc.records)}</b> linhas de <b>{num(nSup)}</b> propostas, organizou <b>{num(f.services)}</b> serviços e confirmou{" "}
          <b>{num(f.same_service)}</b> como o mesmo serviço entre fornecedores
          {data.run.duration_s != null && (
            <>
              {" "}
              — em <b>{duration(data.run.duration_s)}</b>
            </>
          )}
          . Cada número é rastreável até a linha original da planilha.
        </p>
      </section>

      <div className="grid grid-2">
        <div className="card">
          <h3>Como a IA chegou ao resultado</h3>
          <p className="small muted" style={{ marginBottom: 14 }}>
            Leia de cima para baixo: cada número está contido no anterior.
          </p>
          <div className="funnel">
            {steps.map(([n, t, d]) => (
              <div className="fstep" key={t}>
                <div className="fnum">{num(n)}</div>
                <div>
                  <div className="ftitle">{t}</div>
                  <div className="ftrack">
                    <span style={{ width: `${n ? Math.max((n / Math.max(f.services, 1)) * 100, 2) : 0}%` }} />
                  </div>
                  <div className="fdesc">{d}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
        <div className="card">
          <h3>Pontos de atenção</h3>
          <p className="small muted" style={{ marginBottom: 14 }}>
            Clique para ver a lista na visão ciência de dados.
          </p>
          <div className="atiles">
            <button type="button" className="atile tone-warning" onClick={() => goDetail("review")}>
              <span className="anum">{num(sc.human_review)}</span>
              <span>
                <span className="atitle">precisam de conferência</span>
                <span className="adesc">Serviços em que a IA não teve certeza (descrição vaga, unidade diferente, escopo parcial). Confirme antes de negociar.</span>
              </span>
            </button>
            <button type="button" className="atile tone-critical" onClick={() => goDetail("exclusives")}>
              <span className="anum">{num(sc.exclusives)}</span>
              <span>
                <span className="atitle">itens em uma só proposta</span>
                <span className="adesc">Não é necessariamente esquecimento: o serviço pode estar embutido em outro item do concorrente ou fora do escopo.</span>
              </span>
            </button>
            {hasPrices && (
              <button type="button" className="atile tone-neutral" onClick={() => goDetail("alerts")}>
                <span className="anum">{num(sc.alerts)}</span>
                <span>
                  <span className="atitle">alertas de soma</span>
                  <span className="adesc">Totais declarados na proposta que não batem com a soma dos itens, ou subtotais divergentes.</span>
                </span>
              </button>
            )}
          </div>
        </div>
      </div>

      <section className="card">
        <h3>{priced ? "Ranking das propostas" : "O que cada fornecedor cotou"}</h3>
        <p className="small muted" style={{ marginBottom: 14 }}>
          {priced
            ? "Valor dos itens analisados de cada proposta, do menor para o maior. Escopos diferentes (itens em uma só proposta) também mudam o total."
            : "Quantidade de itens e presença de cada fornecedor nos serviços."}
        </p>
        <div className="rank-cards">
          {ranked.map((s, i) => (
            <div key={s.supplier} className="rank-card" style={{ ["--c" as string]: supplierColor(r.suppliers, s.supplier) }}>
              <div className="row">
                {priced && <span className="rank">{i + 1}º</span>}
                <b>{s.supplier}</b>
                {priced && s.supplier === sc.cheapest_supplier && <span className="status-tag tone-good">menor valor</span>}
              </div>
              {priced && s.has_prices ? (
                <>
                  <div className="rank-value">{brl(s.analyzed_value)}</div>
                  <div className="rank-track">
                    <span style={{ width: `${(s.analyzed_value / maxValue) * 100}%` }} />
                  </div>
                </>
              ) : (
                <div className="rank-value">
                  {num(s.grouped_records)} <small>itens cotados</small>
                </div>
              )}
              <ul>
                {priced && s.has_prices && (
                  <li>
                    Mais barato em <b>{num(s.lowest_price_count)}</b> de {plural(f.price_compared, "serviço comparado", "serviços comparados")}
                  </li>
                )}
                {priced && s.has_prices && (
                  <li>
                    {s.excess_over_lowest ? (
                      <>
                        Cobra <b>{brl(s.excess_over_lowest)}</b> acima do menor preço
                      </>
                    ) : (
                      "Não cobra acima do menor preço em nenhum serviço comparado"
                    )}
                  </li>
                )}
                <li>
                  Presente em <b>{num(s.groups_present)}</b> de {num(sc.groups)} serviços
                </li>
                <li>
                  <b>{num(s.exclusives)}</b> {s.exclusives === 1 ? "item" : "itens"} só nesta proposta
                </li>
              </ul>
            </div>
          ))}
        </div>
      </section>

      {hasPrices && ops.length > 0 && (
        <section className="card">
          <h3>Maiores oportunidades de negociação</h3>
          <p className="small muted" style={{ marginBottom: 6 }}>
            Onde um fornecedor cobra mais do que outro pelo mesmo serviço. Comece a negociação por aqui; clique para ver os itens originais.
          </p>
          <ol className="opps">
            {ops.slice(0, 5).map((o) => (
              <li key={o.group_id + o.supplier}>
                <button type="button" onClick={() => openGroup(o.group_id)}>
                  <span className="otitle">{o.description}</span>
                  <span className="otext">
                    <b>{o.supplier}</b> cobra <b className="hot">{brl(o.excess)}</b> a mais que <b>{o.lowest_price_supplier}</b>
                    {o.diff_pct != null && ` (preço ${pct(o.diff_pct)} maior)`}
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </section>
      )}

      <details className="card glossary">
        <summary>Glossário: o que significa cada termo</summary>
        <dl>
          {GLOSSARY.map(([t, d]) => (
            <div key={t}>
              <dt>{t}</dt>
              <dd>{d}</dd>
            </div>
          ))}
        </dl>
      </details>
    </>
  );
}

/* ------------------------------------------------------------------------------------------------ visão ciência de dados */

/** Caixa "Como ler" da visão técnica (recolhível; lembra se foi fechada). */
function HowToRead() {
  return (
    <InfoBox id="resultado-como-ler" title="Como ler a visão ciência de dados">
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
        <dt>Exportar</dt>
        <dd>
          <b>HTML</b> é o relatório para os stakeholders (as duas visões e o seletor de fase, em um arquivo); <b>Excel</b> tem as 7 abas com fórmulas;{" "}
          <b>Abrir</b> mostra o HTML numa aba (Ctrl+P salva em PDF); <b>JSON</b> são os dados completos.
        </dd>
      </dl>
    </InfoBox>
  );
}

function DataScienceView(props: { data: FullResult; sc: PhaseSummary; detail: Detail; setDetail: (d: Detail) => void; openGroup: (id: string) => void }) {
  const { data, sc, detail } = props;
  const r = data.summary;
  const noPrices = !r.has_prices;
  const suppliers = r.suppliers;
  const multi = sc.phases.length > 1;
  const inScope = (x: { phase: string }) => sc.phases.includes(x.phase);
  const groups = data.groups.filter(inScope);
  const ops = r.opportunities.filter(inScope);
  const excl = r.exclusives.filter(inScope);
  const review = r.human_review.filter(inScope);
  const alerts = r.alerts.filter(inScope);
  const run = data.run;
  const scopeDivs = Object.entries(r.model_scope_divergences).filter(([f]) => sc.phases.includes(f) || !r.phases.includes(f));
  const supplierRow = (lbl: string, info: string, value: ReactNode, color?: string) => (
    <>
      <dt>
        {lbl}
        <InfoTip label={lbl}>{info}</InfoTip>
      </dt>
      <dd style={color ? { color } : undefined}>{value}</dd>
    </>
  );

  return (
    <>
      <HowToRead />
      <div className="kpis kpis-6">
        <Kpi label="Linhas lidas" info={TIPS.records} value={num(sc.records)} sub={`${num(sc.grouped_records)} entraram em grupos`} />
        <Kpi label="Grupos (serviços)" info={TIPS.groups} value={num(sc.groups)} sub={`${num(sc.compared_groups)} com preço comparado`} />
        <Kpi label="Confiança média da IA" info={TIPS.score} value={num(sc.avg_score, 1)} sub="score de 0 a 100 por grupo" />
        <Kpi label="Conferência humana" info={TIPS.review} value={num(sc.human_review)} sub={`${pct(sc.groups ? sc.human_review / sc.groups : null)} dos grupos`} />
        <Kpi label="Itens exclusivos" info={TIPS.exclusives} value={num(sc.exclusives)} sub={`${num(sc.alerts)} alertas de conciliação`} />
        {noPrices ? (
          <Kpi label="Excedente sobre o menor preço" info={TIPS.excess} value="—" sub="base sem preços: não se aplica" />
        ) : (
          <Kpi label="Excedente sobre o menor preço" info={TIPS.excess} value={brlShort(sc.total_excess)} sub={plural(sc.opportunities_count, "par fornecedor × grupo", "pares fornecedor × grupo")} highlight />
        )}
      </div>

      <div className="supplier-cards">
        {sc.suppliers.map((f) => (
          <div key={f.supplier} className="supplier-card" style={{ ["--c" as string]: supplierColor(suppliers, f.supplier) }}>
            <h4>
              <span>{f.supplier}</span>
              {sc.cheapest_supplier === f.supplier && <span className="status-tag tone-good">menor valor</span>}
            </h4>
            {f.has_prices ? (
              <div className="big" title={TIPS.analyzedValue}>
                {brl(f.analyzed_value)}
              </div>
            ) : (
              <div className="big">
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
        <div className="card stack">
          <div>
            <Title text="Equivalência técnica" info={TIPS.equivalence} mb={8} />
            <Stacked counts={sc.per_equivalence} order={EQUIVALENCE_ORDER} />
          </div>
          <div>
            <Title text="Cobertura entre fornecedores" info={TIPS.coverage} mb={8} />
            <Stacked counts={sc.per_coverage} order={COVERAGE_ORDER} />
          </div>
          <div>
            <Title text="Comparabilidade financeira" info={TIPS.comparability} mb={8} />
            <Stacked counts={sc.per_comparability} order={COMPARABILITY_ORDER} />
          </div>
        </div>
        <div className="card">
          <div className="card-head">
            <Title text="Grupos por disciplina" info={TIPS.discipline} />
          </div>
          <HBars items={Object.entries(sc.per_discipline).map(([d, n]) => ({ label: d, value: n, color: "var(--accent)" }))} fmt={(v) => num(v)} />
        </div>
      </div>

      <section className="card stack">
        <div className="seg-toggle" role="tablist" aria-label="Detalhe">
          {(
            [
              ["groups", `Grupos (${groups.length})`, "Todos os grupos do escopo. Clique numa linha para ver os itens originais."],
              ["opportunities", `Oportunidades (${ops.length})`, "Fornecedores acima do menor preço comparável, ordenados pelo excedente."],
              ["exclusives", `Exclusivos (${excl.length})`, TIPS.exclusives],
              ["review", `Conferência humana (${review.length})`, TIPS.review],
              ["alerts", `Alertas (${alerts.length})`, "Verificações automáticas: totais declarados que não batem, subtotais divergentes, ids inválidos devolvidos pelo modelo."],
            ] as [Detail, string, string][]
          ).map(([v, t, tip]) => (
            <button key={v} role="tab" aria-pressed={detail === v} onClick={() => props.setDetail(v)} title={tip}>
              {t}
            </button>
          ))}
        </div>
        {detail === "groups" && <GroupsTable groups={groups} suppliers={suppliers} open={props.openGroup} showPhase={multi} />}
        {detail === "opportunities" && <OpportunitiesTable rows={ops} open={props.openGroup} showPhase={multi} />}
        {detail === "exclusives" && <ExclusivesTable rows={excl} open={props.openGroup} showPhase={multi} />}
        {detail === "review" && (
          <DataTable
            rows={review}
            rowKey={(x) => x.group_id}
            onRowClick={(x) => props.openGroup(x.group_id)}
            empty="Nenhum grupo exige conferência neste escopo."
            columns={withPhase<FullResult["summary"]["human_review"][number]>(multi, [
              { key: "g", label: "Grupo", value: (x) => x.group_id, render: (x) => <span className="mono small">{x.group_id}</span> },
              { key: "d", label: "Serviço", className: "col-larga", value: (x) => x.description, render: (x) => x.description },
              { key: "c", label: "Classificação", filter: "select", value: (x) => label(x.classification), render: (x) => <ClassTag code={x.classification} /> },
              { key: "s", label: "Score", className: "num", info: TIPS.score, value: (x) => x.score, render: (x) => num(x.score) },
              { key: "m", label: "Motivos", value: (x) => x.reasons.join(" "), render: (x) => <span className="small">{x.reasons.join(" · ")}</span> },
            ])}
          />
        )}
        {detail === "alerts" && <AlertsTable rows={alerts} showPhase={multi} />}
      </section>

      {scopeDivs.some(([, d]) => d.length) && (
        <section className="card">
          <div className="card-head">
            <Title
              text="Principais divergências de escopo"
              info="Diferenças relevantes de escopo entre as propostas apontadas pela IA ao analisar a fase (ex.: um fornecedor inclui um serviço que os outros não)."
            />
          </div>
          <ul className="search-list">
            {scopeDivs.flatMap(([f, ds]) =>
              ds.map((d, i) => (
                <li key={f + i}>
                  {multi && <b>{f}: </b>}
                  {d}
                </li>
              )),
            )}
          </ul>
        </section>
      )}

      <details className="card">
        <summary>Limitações da análise e dados da execução</summary>
        <ul className="search-list" style={{ marginTop: 10 }}>
          {r.limitations.map((l, i) => (
            <li key={i} className="small">
              {l}
            </li>
          ))}
          {run.api_calls != null && (
            <li className="small muted">
              Execução: {num(run.api_calls)} chamadas à API, {num(run.cache_calls)} de checkpoint
              {run.input_tokens != null && ` · ${num(run.input_tokens)} tokens de entrada, ${num(run.output_tokens)} de saída`}
            </li>
          )}
        </ul>
      </details>
    </>
  );
}

/** Acrescenta a coluna Fase quando o escopo tem mais de uma fase. */
function withPhase<T extends { phase: string }>(show: boolean, cols: Column<T>[]): Column<T>[] {
  if (!show) return cols;
  return [{ key: "phase", label: "Fase", filter: "select", value: (x) => x.phase, render: (x) => <span className="small">{x.phase}</span> }, ...cols];
}

/** Valor do fornecedor na base de comparação do grupo. */
function valueInGroup(g: Group, supplier: string): number | null {
  const f = g.suppliers.find((x) => x.supplier_name === supplier);
  if (!f || f.coverage_status !== "PRESENTE") return null;
  return g.comparison_basis === "PRECO_UNITARIO" ? (f.unit_prices[0] ?? null) : f.composition_total;
}

function GroupsTable({ groups, suppliers, open, showPhase }: { groups: Group[]; suppliers: string[]; open: (id: string) => void; showPhase: boolean }) {
  const columns = useMemo<Column<Group>[]>(
    () => withPhase<Group>(showPhase, [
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
    ]),
    [suppliers, showPhase],
  );
  return <DataTable rows={groups} columns={columns} rowKey={(g) => g.comparison_group_id} onRowClick={(g) => open(g.comparison_group_id)} label="Grupos comparativos" />;
}

function OpportunitiesTable({ rows, open, showPhase }: { rows: Opportunity[]; open: (id: string) => void; showPhase: boolean }) {
  return (
    <DataTable
      rows={rows}
      rowKey={(o) => o.group_id + o.supplier}
      onRowClick={(o) => open(o.group_id)}
      empty="Nenhum grupo comparável com diferença de preço neste escopo."
      columns={withPhase<Opportunity>(showPhase, [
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
      ])}
    />
  );
}

function ExclusivesTable({ rows, open, showPhase }: { rows: Exclusive[]; open: (id: string) => void; showPhase: boolean }) {
  return (
    <DataTable
      rows={rows}
      rowKey={(x) => x.record_id}
      onRowClick={(x) => open(x.group_id)}
      empty="Nenhum item exclusivo neste escopo."
      columns={withPhase<Exclusive>(showPhase, [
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
      ])}
    />
  );
}

function AlertsTable({ rows, showPhase }: { rows: Alert[]; showPhase: boolean }) {
  return (
    <DataTable
      rows={rows}
      rowKey={(a) => a.kind + a.description}
      empty="Nenhum alerta de conciliação neste escopo."
      columns={withPhase<Alert>(showPhase, [
        { key: "f", label: "Fornecedor", filter: "select", value: (a) => a.supplier ?? "—", render: (a) => a.supplier ?? "—" },
        { key: "t", label: "Tipo", filter: "select", value: (a) => a.kind, render: (a) => <span className="mono small">{a.kind}</span> },
        { key: "d", label: "Descrição", value: (a) => a.description, render: (a) => a.description },
        { key: "r", label: "Registros", value: (a) => a.record_ids.join(", "), render: (a) => <span className="mono small">{a.record_ids.join(", ")}</span> },
      ])}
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
