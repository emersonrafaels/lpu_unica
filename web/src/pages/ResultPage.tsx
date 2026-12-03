import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, useApi } from "../api";
import { HBars } from "../components/charts";
import { DataTable, type Column } from "../components/DataTable";
import { ExportButtons } from "../components/ExportButtons";
import { ClassTag, Drawer, Loading, Notice } from "../components/ui";
import { usePanel } from "../context";
import { brl, brlShort, supplierColor, dateTime, num, EQUIVALENCE_ORDER, COVERAGE_ORDER, pct, label } from "../format";
import type { Alert, Exclusive, Group, Opportunity, FullResult, PhaseSummary } from "../types";

type Detail = "opportunities" | "exclusives" | "alerts";

const PAGE = 40;
const EQ_COLOR: Record<string, string> = {
  EQUIVALENTE: "#1f8a5f",
  EQUIVALENCIA_COMPOSTA: "#5b4fc4",
  PARCIALMENTE_EQUIVALENTE: "#c77d12",
  POSSIVEL_EQUIVALENCIA: "#1f66d1",
  NAO_EQUIVALENTE: "#c0392b",
};
const DISC_COLORS = ["#d9692e", "#1f66d1", "#1f8a5f", "#5b4fc4"];

const GLOSSARY: [string, string][] = [
  ["Grupo", "Um serviço: junta o item correspondente de cada fornecedor, mesmo com nome ou código diferente."],
  ["Equivalência", "Quão parecidos são os itens do grupo, segundo a IA: equivalente, composta, parcial, possível ou não equivalente."],
  ["Cobertura", "Em quantos fornecedores o serviço foi localizado (três, dois, apenas um ou indeterminada)."],
  ["Comparabilidade", "Se dá para comparar os preços do grupo e de que forma (direta, por composição, após conversão ou com ressalvas)."],
  ["Confiança", "Score de 0 a 100 do agrupamento. É uma avaliação heurística, não uma probabilidade."],
  ["Revisão humana", "Grupo em que a IA ficou em dúvida; a equipe técnica deve confirmar antes de usar."],
  ["Aproveitamento", "Parcela dos registros de entrada do fornecedor que entrou em grupos (o restante é categoria, subtotal ou total)."],
  ["Potencial de negociação", "Quanto cada fornecedor cobra acima do menor preço oferecido para o mesmo serviço, somado. É um teto, não economia garantida."],
];

const plural = (n: number, one: string, many: string) => `${num(n)} ${n === 1 ? one : many}`;
const norm = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const disc = (g: Group) => g.discipline || "Não classificado";

interface Filters {
  q: string;
  ph: string;
  di: string;
  eq: string;
  co: string;
  rv: "" | "sim" | "nao";
}
const NO_FILTERS: Filters = { q: "", ph: "", di: "", eq: "", co: "", rv: "" };
interface Row {
  g: Group;
  s: string;
}
const matches = ({ g, s }: Row, f: Filters) =>
  (!f.q || s.includes(norm(f.q))) &&
  (!f.ph || g.phase === f.ph) &&
  (!f.di || disc(g) === f.di) &&
  (!f.eq || g.equivalence_class === f.eq) &&
  (!f.co || g.coverage_class === f.co) &&
  (!f.rv || (f.rv === "sim") === g.needs_human_review);

function Sel(props: { value: string; onChange: (v: string) => void; first: string; options: [string, string][]; label: string }) {
  return (
    <select className="input rs-select" aria-label={props.label} value={props.value} onChange={(e) => props.onChange(e.target.value)}>
      <option value="">{props.first}</option>
      {props.options.map(([v, t]) => (
        <option key={v} value={v}>
          {t}
        </option>
      ))}
    </select>
  );
}

/** Aba Resultado: "resultado consolidado das propostas" (cabeçalho com o nome do case, filtros fixos, visão executiva e explorador). */
export function ResultPage() {
  const { resultId, openResult, goTo } = usePanel();
  const resultsList = useApi(() => api.results(), []);
  const id = resultId ?? resultsList.data?.[0]?.id ?? null;
  const [data, setData] = useState<FullResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    setData(null);
    setError(null);
    api
      .result(id)
      .then(setData)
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
      {error && <Notice kind="error">{error}</Notice>}
      {!data && !error && <Loading what="resultado" />}
      {data && !data.summary.scopes && (
        <Notice kind="error">Resultado em formato antigo para este painel. Reinicie o painel (python main.py --panel) e recarregue a página.</Notice>
      )}
      {data?.summary.scopes && (
        <ResultContent
          key={data.id}
          data={data}
          options={resultsList.data ?? []}
          onOpenResult={openResult}
          onCaseSaved={() => api.result(data.id).then(setData).catch(() => undefined)}
        />
      )}
    </>
  );
}

/** Nome do case (título do relatório): lido do resultado e editável aqui; vale também para o HTML exportado. */
function CaseName({ id, value, onSaved }: { id: string; value: string; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(value);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => setText(value), [value]);
  const save = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.setCase(id, text.trim());
      setEditing(false);
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  if (editing)
    return (
      <div className="rs-case-edit">
        <input
          className="input"
          autoFocus
          value={text}
          maxLength={120}
          placeholder="Nome do case (ex.: Esther Towers)"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void save();
            if (e.key === "Escape") (setText(value), setEditing(false));
          }}
        />
        <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => void save()}>
          Salvar
        </button>
        <button className="btn btn-sm" onClick={() => (setText(value), setEditing(false))}>
          Cancelar
        </button>
        {err && <span className="rs-err">{err}</span>}
      </div>
    );
  return (
    <div className="rs-case">
      {value ? <span className="rs-case-name">Case {value}</span> : <span className="rs-case-empty">Sem nome do case</span>}
      <button type="button" className="rs-case-btn" onClick={() => setEditing(true)} title="Define o nome do case no título do painel e do relatório HTML">
        {value ? "✎ editar" : "＋ dar nome ao case"}
      </button>
    </div>
  );
}

function ResultContent({
  data,
  options,
  onOpenResult,
  onCaseSaved,
}: {
  data: FullResult;
  options: { id: string; name: string; generated_at: string }[];
  onOpenResult: (id: string) => void;
  onCaseSaved: () => void;
}) {
  const r = data.summary;
  const hasPrices = r.has_prices;
  const [f, setF] = useState<Filters>(NO_FILTERS);
  const [e, setE] = useState<Filters>(NO_FILTERS);
  const [page, setPage] = useState(0);
  const [detail, setDetail] = useState<Detail>(hasPrices ? "opportunities" : "exclusives");
  const [openGroupItem, setOpenGroupItem] = useState<Group | null>(null);
  const [gloss, setGloss] = useState(false);
  const shell = useRef<HTMLDivElement>(null);

  // a barra de filtros gruda logo abaixo do cabeçalho do painel
  useLayoutEffect(() => {
    const header = document.querySelector<HTMLElement>(".app-header");
    if (!header) return;
    const set = () => shell.current?.style.setProperty("--hdr", `${header.offsetHeight}px`);
    set();
    const ro = new ResizeObserver(set);
    ro.observe(header);
    return () => ro.disconnect();
  }, []);

  const rows = useMemo<Row[]>(
    () =>
      data.groups.map((g) => ({
        g,
        s: norm([g.comparison_group_id, g.standard_description, disc(g), g.category, g.subcategory, g.phase, ...g.suppliers.flatMap((x) => x.original_descriptions)].join(" ")),
      })),
    [data.groups],
  );
  const disciplines = useMemo(() => [...new Set(data.groups.map(disc))].sort((a, b) => a.localeCompare(b, "pt-BR")), [data.groups]);
  const rec = useMemo(() => rows.filter((x) => matches(x, f)), [rows, f]);
  const explorer = useMemo(() => rec.filter((x) => matches(x, e)), [rec, e]);
  const sc: PhaseSummary = r.scopes.find((x) => x.key === (f.ph || "all")) ?? r.scopes[0];
  const multi = sc.phases.length > 1;
  const inScope = (x: { phase: string }) => sc.phases.includes(x.phase);
  const openGroup = (gid: string) => setOpenGroupItem(data.groups.find((g) => g.comparison_group_id === gid) ?? null);
  const suppliersWithoutPrice = [...new Set(r.per_phase.flatMap((x) => x.suppliers.filter((s) => !s.has_prices).map((s) => s.supplier)))];

  const stats = useMemo(() => {
    const n = rec.length;
    const c = (fn: (g: Group) => boolean) => rec.filter((x) => fn(x.g)).length;
    return {
      n,
      eq: c((g) => g.equivalence_class === "EQUIVALENTE"),
      neq: c((g) => g.equivalence_class === "NAO_EQUIVALENTE"),
      tres: c((g) => g.coverage_class === "PRESENTE_NOS_TRES"),
      cmp: c((g) => g.financial_comparability.startsWith("COMPARAVEL_")),
      rv: c((g) => g.needs_human_review),
    };
  }, [rec]);
  const share = (x: number) => (stats.n ? pct(x / stats.n, 0) : "—");
  const eqCounts = useMemo(() => {
    const m: Record<string, number> = {};
    rec.forEach((x) => (m[x.g.equivalence_class] = (m[x.g.equivalence_class] ?? 0) + 1));
    return Object.entries(m).sort((a, b) => b[1] - a[1]);
  }, [rec]);
  const discCounts = useMemo(() => {
    const m: Record<string, number> = {};
    rec.forEach((x) => (m[disc(x.g)] = (m[disc(x.g)] ?? 0) + 1));
    return Object.entries(m).sort((a, b) => b[1] - a[1]);
  }, [rec]);

  const setFilter = (patch: Partial<Filters>) => (setF((p) => ({ ...p, ...patch })), setPage(0));
  const setLocal = (patch: Partial<Filters>) => (setE((p) => ({ ...p, ...patch })), setPage(0));
  const pages = Math.max(1, Math.ceil(explorer.length / PAGE));
  const cur = Math.min(page, pages - 1);
  const slice = explorer.slice(cur * PAGE, cur * PAGE + PAGE);
  const eqOptions = EQUIVALENCE_ORDER.map((c): [string, string] => [c, label(c)]);
  const coOptions = COVERAGE_ORDER.map((c): [string, string] => [c, label(c)]);
  const rvOptions: [string, string][] = [
    ["sim", "Revisão necessária"],
    ["nao", "Sem revisão"],
  ];
  const phaseOptions = r.phases.map((p): [string, string] => [p, p]);
  const discOptions = disciplines.map((d): [string, string] => [d, d]);

  const ops = r.opportunities.filter(inScope);
  const excl = r.exclusives.filter(inScope);
  const alerts = r.alerts.filter(inScope);
  const scopeDivs = Object.entries(r.model_scope_divergences)
    .filter(([ph]) => sc.phases.includes(ph) || !r.phases.includes(ph))
    .flatMap(([ph, ds]) => ds.map((d) => ({ ph, d })));
  const kpis: [string, string, string][] = [
    ["Grupos comparados", num(stats.n), stats.n === data.groups.length ? "Resultado consolidado" : "Recorte filtrado"],
    ["Equivalentes", num(stats.eq), `${share(stats.eq)} do recorte`],
    ["Não equivalentes", num(stats.neq), `${share(stats.neq)} do recorte`],
    ["Cobertura nos três", num(stats.tres), `${share(stats.tres)} do recorte`],
    ["Comparáveis", num(stats.cmp), `${share(stats.cmp)} com algum nível`],
    ["Revisão humana", num(stats.rv), `${share(stats.rv)} do recorte`],
  ];
  const priced = hasPrices && sc.suppliers.some((s) => s.has_prices);
  const ranked = priced ? sc.suppliers.filter((s) => s.has_prices).sort((a, b) => a.analyzed_value - b.analyzed_value) : [];
  const maxValue = Math.max(1, ...sc.suppliers.map((s) => s.analyzed_value));

  return (
    <div className="rs" ref={shell}>
      <header className="rs-hero">
        <div className="rs-hero-text">
          <div className="rs-kicker">Datacraft · Comparador inteligente de orçamentos</div>
          <h2>Resultado consolidado das propostas</h2>
          <CaseName id={data.id} value={r.case_name ?? ""} onSaved={onCaseSaved} />
        </div>
        <div className="rs-hero-meta">
          <b>{r.source_files.length > 1 ? `${r.source_files.length} arquivos analisados` : r.source_files[0] ?? r.base}</b>
          <div>Processado em {dateTime(r.generated_at)}</div>
          {!hasPrices && <div>Base sem preços: análise exclusivamente técnica</div>}
          {hasPrices && suppliersWithoutPrice.length > 0 && <div>Sem preços: {suppliersWithoutPrice.join(", ")}</div>}
          <div className="rs-hero-tools">
            <select className="input" aria-label="Resultado" value={data.id} onChange={(ev) => onOpenResult(ev.target.value)}>
              {options.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name} · {dateTime(o.generated_at)}
                </option>
              ))}
            </select>
            <ExportButtons id={data.id} name={data.name} size="sm" />
          </div>
        </div>
      </header>

      <div className="rs-filters">
        <label className="rs-search">
          <span aria-hidden>⌕</span>
          <input type="search" placeholder="Buscar grupo, serviço, disciplina ou item" aria-label="Buscar" value={f.q} onChange={(ev) => setFilter({ q: ev.target.value })} />
        </label>
        {r.phases.length > 1 && <Sel label="Fase" value={f.ph} onChange={(v) => setFilter({ ph: v })} first="Todas as fases" options={phaseOptions} />}
        <Sel label="Disciplina" value={f.di} onChange={(v) => setFilter({ di: v })} first="Todas as disciplinas" options={discOptions} />
        <Sel label="Equivalência" value={f.eq} onChange={(v) => setFilter({ eq: v })} first="Toda equivalência" options={eqOptions} />
        <Sel label="Revisão" value={f.rv} onChange={(v) => setFilter({ rv: v as Filters["rv"] })} first="Toda revisão" options={rvOptions} />
        <button type="button" className="btn rs-gloss" onClick={() => setGloss(true)}>
          Glossário
        </button>
        <button type="button" className="btn" onClick={() => (setF(NO_FILTERS), setPage(0))}>
          Limpar
        </button>
      </div>

      <section className="rs-section">
        <h3 className="rs-h">Visão executiva</h3>
        <p className="rs-muted">
          {num(stats.n)} grupos no recorte atual de {num(data.groups.length)} grupos analisados.
        </p>
        <div className="rs-kpis">
          {kpis.map(([l, v, s]) => (
            <div className="rs-kpi" key={l}>
              <div className="rs-kpi-l">{l}</div>
              <div className="rs-kpi-v">{v}</div>
              <div className="rs-kpi-s">{s}</div>
            </div>
          ))}
        </div>
      </section>

      <section className="card">
        <h3>Equivalência técnica dos grupos</h3>
        {eqCounts.length ? (
          <HBars items={eqCounts.map(([k, v]) => ({ label: label(k), value: v, color: EQ_COLOR[k] ?? "var(--neutral)" }))} fmt={(v) => num(v)} />
        ) : (
          <p className="muted small">Nenhum grupo neste recorte.</p>
        )}
      </section>

      <div className="grid grid-2">
        <section className="card">
          <h3>Distribuição por disciplina</h3>
          {discCounts.length ? (
            <HBars items={discCounts.map(([k, v], i) => ({ label: k, value: v, color: DISC_COLORS[i % DISC_COLORS.length] }))} fmt={(v) => num(v)} />
          ) : (
            <p className="muted small">Nenhum grupo neste recorte.</p>
          )}
        </section>
        <section className="card">
          <h3>Indicadores por fornecedor</h3>
          <div className="rs-sups">
            {sc.suppliers.map((s) => (
              <div className="rs-sup" key={s.supplier}>
                <h4>
                  <span className="rs-dot" style={{ background: supplierColor(r.suppliers, s.supplier) }} />
                  {s.supplier}
                </h4>
                <dl>
                  <div>
                    <dt>Registros de entrada</dt>
                    <dd>{num(s.input_records)}</dd>
                  </div>
                  <div>
                    <dt>Registros agrupados</dt>
                    <dd>{num(s.grouped_records)}</dd>
                  </div>
                  <div>
                    <dt>Registros excluídos</dt>
                    <dd>{num(s.excluded_records)}</dd>
                  </div>
                  <div>
                    <dt>Aproveitamento</dt>
                    <dd>{s.input_records ? pct(s.grouped_records / s.input_records, 0) : "—"}</dd>
                  </div>
                  {hasPrices && s.has_prices && (
                    <>
                      <div>
                        <dt>Valor analisado</dt>
                        <dd>{brlShort(s.analyzed_value)}</dd>
                      </div>
                      <div>
                        <dt>Menor preço em</dt>
                        <dd>{plural(s.lowest_price_count, "grupo", "grupos")}</dd>
                      </div>
                    </>
                  )}
                </dl>
              </div>
            ))}
          </div>
        </section>
      </div>

      {hasPrices && sc.total_excess > 0 && (
        <section className="rs-price-hero">
          <div>Potencial de negociação</div>
          <div className="rs-price-big">
            Até <b>{brlShort(sc.total_excess)}</b>
          </div>
          <p>
            Quanto se reduziria se cada fornecedor igualasse o menor preço nos {plural(sc.funnel.price_compared, "serviço comparado", "serviços comparados")} lado a lado. É um teto
            para a negociação, não uma economia garantida.
          </p>
        </section>
      )}
      {ranked.length > 0 && (
        <section className="card">
          <h3>Ranking das propostas</h3>
          <p className="small muted" style={{ marginBottom: 14 }}>
            Valor dos itens analisados de cada proposta, do menor para o maior.
          </p>
          <div className="rank-cards">
            {ranked.map((s, i) => (
              <div key={s.supplier} className="rank-card" style={{ ["--c" as string]: supplierColor(r.suppliers, s.supplier) }}>
                <div className="row">
                  <span className="rank">{i + 1}º</span>
                  <b>{s.supplier}</b>
                  {s.supplier === sc.cheapest_supplier && <span className="status-tag tone-good">menor valor</span>}
                </div>
                <div className="rank-value">{brl(s.analyzed_value)}</div>
                <div className="rank-track">
                  <span style={{ width: `${(s.analyzed_value / maxValue) * 100}%` }} />
                </div>
                <ul>
                  <li>
                    Mais barato em <b>{num(s.lowest_price_count)}</b> de {plural(sc.funnel.price_compared, "serviço comparado", "serviços comparados")}
                  </li>
                  <li>
                    {s.excess_over_lowest ? (
                      <>
                        Cobra <b>{brl(s.excess_over_lowest)}</b> acima do menor preço
                      </>
                    ) : (
                      "Não cobra acima do menor preço em nenhum serviço comparado"
                    )}
                  </li>
                </ul>
              </div>
            ))}
          </div>
        </section>
      )}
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

      <section className="card rs-explorer">
        <div className="rs-ex-head">
          <div>
            <h3>Explorador dos grupos comparados</h3>
            <p className="rs-muted">{num(explorer.length)} grupos encontrados</p>
          </div>
          <button type="button" className="btn" onClick={() => window.print()}>
            Imprimir visão
          </button>
        </div>
        <div className="rs-ex-filters">
          <label className="rs-search">
            <span aria-hidden>⌕</span>
            <input type="search" placeholder="Buscar por nome do item (filtro em tempo real)" aria-label="Buscar item" value={e.q} onChange={(ev) => setLocal({ q: ev.target.value })} />
          </label>
          {r.phases.length > 1 && <Sel label="Fase" value={e.ph} onChange={(v) => setLocal({ ph: v })} first="Todas as fases" options={phaseOptions} />}
          <Sel label="Disciplina" value={e.di} onChange={(v) => setLocal({ di: v })} first="Todas as disciplinas" options={discOptions} />
          <Sel label="Equivalência" value={e.eq} onChange={(v) => setLocal({ eq: v })} first="Toda equivalência" options={eqOptions} />
          <Sel label="Cobertura" value={e.co} onChange={(v) => setLocal({ co: v })} first="Toda cobertura" options={coOptions} />
          <Sel label="Revisão" value={e.rv} onChange={(v) => setLocal({ rv: v as Filters["rv"] })} first="Toda revisão" options={rvOptions} />
          <button type="button" className="btn" onClick={() => (setE(NO_FILTERS), setPage(0))}>
            Limpar filtros
          </button>
        </div>
        <div className="rs-table">
          <table>
            <thead>
              <tr>
                <th>Grupo</th>
                <th>Descrição padronizada</th>
                <th>Disciplina</th>
                <th>Equivalência</th>
                <th>Cobertura</th>
                <th>Comparabilidade</th>
                <th>Confiança</th>
                <th>Revisão</th>
              </tr>
            </thead>
            <tbody>
              {slice.map(({ g }) => (
                <tr key={g.comparison_group_id} className="clickable" onClick={() => setOpenGroupItem(g)} title="Ver os itens originais deste grupo">
                  <td>
                    <span className="mono rs-gid">{g.comparison_group_id}</span>
                  </td>
                  <td>
                    <div className="cell-strong">{g.standard_description}</div>
                    <div className="cell-sub">{[g.category || g.subcategory, g.phase].filter(Boolean).join(" · ")}</div>
                  </td>
                  <td>{disc(g)}</td>
                  <td>
                    <ClassTag code={g.equivalence_class} />
                  </td>
                  <td>
                    <ClassTag code={g.coverage_class} />
                  </td>
                  <td>
                    <ClassTag code={g.financial_comparability} />
                  </td>
                  <td className="rs-score">{num(g.confidence_score)}%</td>
                  <td>{g.needs_human_review ? <span className="status-tag tone-critical">Necessária</span> : <span className="status-tag tone-neutral">Dispensada</span>}</td>
                </tr>
              ))}
              {slice.length === 0 && (
                <tr>
                  <td colSpan={8} className="muted" style={{ padding: 20 }}>
                    Nenhum grupo com esses filtros.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="rs-pager">
          <span className="rs-muted">
            Página {cur + 1} de {pages}
          </span>
          <button type="button" className="btn" disabled={cur === 0} onClick={() => setPage(cur - 1)}>
            Anterior
          </button>
          <button type="button" className="btn" disabled={cur >= pages - 1} onClick={() => setPage(cur + 1)}>
            Próxima
          </button>
        </div>
      </section>

      <section className="card stack">
        <div className="seg-toggle" role="tablist" aria-label="Detalhe">
          {(
            [
              ...(hasPrices ? ([["opportunities", `Oportunidades (${ops.length})`, "Fornecedores acima do menor preço comparável, ordenados pelo excedente."]] as [Detail, string, string][]) : []),
              ["exclusives", `Itens exclusivos (${excl.length})`, "Itens localizados em apenas uma proposta. Não é necessariamente omissão: veja a hipótese."],
              ["alerts", `Alertas de conciliação (${alerts.length})`, "Totais declarados que não batem, subtotais divergentes, ids inválidos devolvidos pelo modelo."],
            ] as [Detail, string, string][]
          ).map(([v, t, tip]) => (
            <button key={v} role="tab" aria-pressed={detail === v} onClick={() => setDetail(v)} title={tip}>
              {t}
            </button>
          ))}
        </div>
        {detail === "opportunities" && hasPrices && <OpportunitiesTable rows={ops} open={openGroup} showPhase={multi} />}
        {detail === "exclusives" && <ExclusivesTable rows={excl} open={openGroup} showPhase={multi} />}
        {detail === "alerts" && <AlertsTable rows={alerts} showPhase={multi} />}
      </section>

      <div className="grid grid-2">
        <section className="card">
          <h3>Principais divergências de escopo</h3>
          {scopeDivs.length ? (
            <ol className="rs-notes rs-numbered">
              {scopeDivs.map((x, i) => (
                <li key={x.ph + i}>
                  {r.phases.length > 1 && <b>{x.ph}: </b>}
                  {x.d}
                </li>
              ))}
            </ol>
          ) : (
            <p className="muted small">Nenhuma divergência de escopo apontada pela IA.</p>
          )}
        </section>
        <section className="card">
          <h3>Limitações e alertas da análise</h3>
          <ul className="rs-notes">
            {r.limitations.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
            {alerts.length > 0 && (
              <li>
                <b>{plural(alerts.length, "alerta de conciliação", "alertas de conciliação")}:</b> {alerts.slice(0, 5).map((a) => a.description).join(" · ")}
                {alerts.length > 5 && "…"}
              </li>
            )}
            {data.run.api_calls != null && (
              <li className="rs-run">
                Execução: {num(data.run.api_calls)} chamadas à API, {num(data.run.cache_calls)} de checkpoint
                {data.run.input_tokens != null && ` · ${num(data.run.input_tokens)} tokens de entrada, ${num(data.run.output_tokens)} de saída`}
              </li>
            )}
          </ul>
        </section>
      </div>

      {gloss && (
        <Drawer title={<h3>Glossário</h3>} onClose={() => setGloss(false)}>
          <dl className="rs-gloss-list">
            {GLOSSARY.map(([t, d]) => (
              <div key={t}>
                <dt>{t}</dt>
                <dd>{d}</dd>
              </div>
            ))}
          </dl>
        </Drawer>
      )}
      {openGroupItem && <GroupDetail g={openGroupItem} suppliers={r.suppliers} onClose={() => setOpenGroupItem(null)} />}
    </div>
  );
}

/** Acrescenta a coluna Fase quando o escopo tem mais de uma fase. */
function withPhase<T extends { phase: string }>(show: boolean, cols: Column<T>[]): Column<T>[] {
  if (!show) return cols;
  return [{ key: "phase", label: "Fase", filter: "select", value: (x) => x.phase, render: (x) => <span className="small">{x.phase}</span> }, ...cols];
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
