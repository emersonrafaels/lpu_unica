import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, useApi } from "../api";
import { HBars, Stacked } from "../components/charts";
import { DataTable, type Column } from "../components/DataTable";
import { Exportar } from "../components/Exportar";
import { ClasseTag, Drawer, InfoBox, InfoTip, Kpi, Loading, Notice, Rotulo } from "../components/ui";
import { usePainel } from "../context";
import {
  brl,
  brlCurto,
  corFornecedor,
  dataHora,
  duracao,
  num,
  ORDEM_CLASSIFICACAO,
  ORDEM_COBERTURA,
  ORDEM_COMPARABILIDADE,
  pct,
  rotulo,
} from "../format";
import type { Alerta, Exclusivo, Grupo, Oportunidade, ResultadoCompleto } from "../types";

type Visao = "grupos" | "oportunidades" | "exclusivos" | "validacao" | "alertas";

/** Textos das dicas (ⓘ) da aba Resultado. */
const DICA = {
  registros: "Linhas da base de propostas (todas as fases e fornecedores). Categorias e subtotais não entram nos grupos: são só conciliados.",
  grupos: "Conjuntos de itens que o Match Contextual considerou o mesmo serviço (ou o mais próximo) entre os fornecedores. Cada grupo é uma linha do comparativo.",
  equivalentes: "Grupos classificados como Equivalente ou Equivalência composta: os únicos em que o menor preço é apontado.",
  exclusivos: "Itens localizados em apenas um fornecedor. Não é necessariamente omissão: veja a hipótese (incorporado em outro item, fora do escopo…).",
  validacao: "Grupos com score abaixo do mínimo, classificação incerta, unidades diferentes ou contradições. Confirme antes de usar na negociação.",
  excedente:
    "Soma de quanto cada fornecedor cobra acima do menor preço comparável do mesmo grupo (preço × quantidade do próprio fornecedor). É um teto de negociação, não economia garantida.",
  valorAnalisado: "Soma dos itens da proposta que entraram em grupos comparativos (sem categorias, subtotais e linhas de total).",
  declarado: "Total que a própria proposta declara (linha de total geral ou soma das categorias). Vazio quando a proposta não traz total.",
  diferenca: "Valor analisado menos o declarado. Diferente de zero indica erro de soma na proposta ou item fora dos grupos: veja os alertas.",
  comparavel: "Parcela do valor da proposta que está em grupos com preço efetivamente comparado com outro fornecedor.",
  presente: "Em quantos grupos comparativos desta fase o fornecedor tem pelo menos um item.",
  menorPreco: "Em quantos grupos comparáveis este fornecedor tem o menor preço.",
  excedenteForn: "Quanto este fornecedor cobra acima do menor preço, somado em todos os grupos comparáveis da fase.",
  valorPropostas: "Soma dos itens comparados de cada proposta. Escopos diferentes (itens exclusivos) afetam a comparação direta dos totais.",
  equivalencia: "Quão parecidos são os itens de cada grupo, segundo o Match Contextual. Passe o mouse na legenda para ver cada classificação.",
  cobertura: "Em quantos fornecedores o serviço do grupo foi localizado.",
  comparabilidade: "Se dá para comparar os preços do grupo e de que forma (preço unitário, composição, após conversão ou com ressalvas).",
  disciplina: "Distribuição dos grupos por disciplina de engenharia (classificação feita pelo modelo).",
};

/** Caixa "Como ler este resultado" (recolhível; lembra se foi fechada). */
function ComoLer() {
  return (
    <InfoBox id="resultado-como-ler" titulo="Como ler este resultado">
      <p>
        O <b>Match Contextual</b> agrupa os itens dos fornecedores que representam o mesmo serviço, pelo contexto técnico (descrição, especificação,
        unidade, hierarquia), e não pelo código ou texto exato. Preços e quantidades vêm sempre da base original: o modelo só agrupa.
      </p>
      <dl>
        <dt>Equivalência</dt>
        <dd>
          <span className="status-tag tom-bom">verde</span> confirmada · <span className="status-tag tom-atencao">âmbar</span> parcial ou incerta ·{" "}
          <span className="status-tag tom-neutro">cinza</span> sem correspondente.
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
const Titulo = ({ texto, info, mb }: { texto: string; info: ReactNode; mb?: number }) => (
  <h3 style={mb != null ? { marginBottom: mb } : undefined}>
    <Rotulo texto={texto} info={info} />
  </h3>
);

/** Aba Resultado: indicadores, gráficos e tabelas de um resultado, com exportação em HTML e Excel. */
export function Resultado() {
  const { resultadoId, abrirResultado, goTo } = usePainel();
  const lista = useApi(() => api.resultados(), []);
  const id = resultadoId ?? lista.data?.[0]?.id ?? null;
  const [dados, setDados] = useState<ResultadoCompleto | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [fase, setFase] = useState<string>("");
  const [visao, setVisao] = useState<Visao>("grupos");
  const [grupoAberto, setGrupoAberto] = useState<Grupo | null>(null);

  useEffect(() => {
    if (!id) return;
    setDados(null);
    setErro(null);
    api
      .resultado(id)
      .then((d) => {
        setDados(d);
        setFase(d.resumo.fases[0] ?? "");
      })
      .catch((e) => setErro(e instanceof Error ? e.message : String(e)));
  }, [id]);

  if (lista.loading) return <Loading what="resultados" />;
  if (lista.error) return <Notice kind="error">{lista.error}</Notice>;
  if (!id)
    return (
      <div className="card empty stack" style={{ justifyItems: "center" }}>
        <p>Nenhum resultado ainda. Rode a análise pela aba Executar (ou com python main.py).</p>
        <button className="btn btn-primary" onClick={() => goTo("executar")}>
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
          <Rotulo texto="Resultado" info="Cada base analisada gera um resultado BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>. Uma nova execução da mesma base o substitui." />
          <select className="input" value={id} onChange={(e) => abrirResultado(e.target.value)}>
            {lista.data?.map((r) => (
              <option key={r.id} value={r.id}>
                {r.nome} · {dataHora(r.gerado_em)}
                {r.id !== r.nome ? ` · pasta saida/${r.id}` : ""}
              </option>
            ))}
          </select>
        </label>
      </div>
      <ComoLer />
      {erro && <Notice kind="error">{erro}</Notice>}
      {!dados && !erro && <Loading what="resultado" />}
      {dados && (
        <ConteudoResultado
          dados={dados}
          fase={fase}
          setFase={setFase}
          visao={visao}
          setVisao={setVisao}
          abrirGrupo={(idGrupo) => setGrupoAberto(dados.grupos.find((g) => g.id_grupo_comparacao === idGrupo) ?? null)}
        />
      )}
      {grupoAberto && dados && <DetalheGrupo g={grupoAberto} fornecedores={dados.resumo.fornecedores} onClose={() => setGrupoAberto(null)} />}
    </>
  );
}

function ConteudoResultado(props: {
  dados: ResultadoCompleto;
  fase: string;
  setFase: (f: string) => void;
  visao: Visao;
  setVisao: (v: Visao) => void;
  abrirGrupo: (id: string) => void;
}) {
  const { dados, fase, visao } = props;
  const r = dados.resumo;
  const g = r.geral;
  const pf = r.por_fase.find((x) => x.fase === fase) ?? r.por_fase[0];
  const forns = r.fornecedores;
  const menorValor = pf
    ? [...pf.fornecedores].filter((f) => f.valor_analisado && f.tem_precos).sort((a, b) => a.valor_analisado - b.valor_analisado)[0]
    : undefined;
  const semPrecos = !r.possui_precos;
  const fornSemPreco = [...new Set(r.por_fase.flatMap((x) => x.fornecedores.filter((f) => !f.tem_precos).map((f) => f.fornecedor)))];
  const ex = dados.execucao;
  const linhaForn = (rot: string, info: string, valor: ReactNode, cor?: string) => (
    <>
      <dt>
        {rot}
        <InfoTip label={rot}>{info}</InfoTip>
      </dt>
      <dd style={cor ? { color: cor } : undefined}>{valor}</dd>
    </>
  );

  return (
    <>
      <section className="card stack">
        <div className="card-head" style={{ marginBottom: 0 }}>
          <div>
            <h3 className="mono" style={{ fontSize: 15 }}>
              {dados.nome}
            </h3>
            <p>
              {r.arquivos_origem.length > 1 ? `${r.arquivos_origem.length} bases (${r.arquivos_origem.join(", ")})` : `Base ${r.base}`} · gerado em {dataHora(r.gerado_em)} · modelo {r.modelo} · fornecedores: {forns.join(", ")}
              {ex.duracao_s != null && ` · execução em ${duracao(ex.duracao_s)}`}
              {ex.chamadas_api != null && ` · ${num(ex.chamadas_api)} chamadas à API, ${num(ex.chamadas_cache)} de checkpoint`}
            </p>
          </div>
          <div className="export-wrap">
            <span className="export-rot">Exportar</span>
            <Exportar id={dados.id} nome={dados.nome} />
          </div>
        </div>
      </section>

      {semPrecos && (
        <Notice>
          <span>
            <b>Base sem preços: análise só técnica.</b> As bases trazem quantidades, mas não valor unitário nem valor total. Os grupos mostram
            equivalência, cobertura e diferenças de escopo e de quantidade entre os fornecedores. Menor preço, oportunidades e conciliação de valores não se
            aplicam.
          </span>
        </Notice>
      )}
      {!semPrecos && fornSemPreco.length > 0 && (
        <Notice>
          <span>
            <b>Fornecedor(es) sem preços: {fornSemPreco.join(", ")}.</b> Eles entram na equivalência técnica, mas não na comparação de preços.
          </span>
        </Notice>
      )}

      <div className="kpis kpis-6">
        <Kpi label="Registros analisados" info={DICA.registros} value={num(g.registros)} sub={`${num(g.registros_agrupados)} em grupos comparativos`} />
        <Kpi label="Grupos comparativos" info={DICA.grupos} value={num(g.grupos)} sub={`${num(g.grupos_comparados)} com preço comparado`} />
        <Kpi label="Equivalentes" info={DICA.equivalentes} value={num(g.equivalentes)} sub={`${num(g.presentes_em_todos)} presentes em todos os fornecedores`} />
        <Kpi label="Itens exclusivos" info={DICA.exclusivos} value={num(g.exclusivos)} sub="localizados em um só fornecedor" />
        <Kpi
          label="Validação humana"
          info={DICA.validacao}
          value={num(g.validacao_humana)}
          sub={`${num(g.alertas)} alertas de conciliação · score médio ${num(g.score_medio, 1)}`}
        />
        {semPrecos ? (
          <Kpi label="Excedente sobre o menor preço" info={DICA.excedente} value="—" sub="base sem preços: não se aplica" />
        ) : (
          <Kpi label="Excedente sobre o menor preço" info={DICA.excedente} value={brlCurto(g.excedente_total)} sub="itens comparáveis acima do menor preço" highlight />
        )}
      </div>

      <div className="row" style={{ justifyContent: "space-between" }}>
        <div className="seg-toggle" role="group" aria-label="Fase">
          {r.fases.map((f) => (
            <button key={f} aria-pressed={f === pf?.fase} onClick={() => props.setFase(f)} title={`Ver indicadores e tabelas da ${f}. Cada fase é analisada de forma independente.`}>
              {f}
            </button>
          ))}
        </div>
        {pf && (
          <span className="small muted">
            {num(pf.grupos)} grupos · {num(pf.grupos_comparados)} comparados · score médio {num(pf.score_medio, 1)} · {num(pf.validacao_humana)} para validação
          </span>
        )}
      </div>

      {pf && (
        <>
          <div className="forn-cards">
            {pf.fornecedores.map((f) => (
              <div key={f.fornecedor} className="forn-card" style={{ ["--c" as string]: corFornecedor(forns, f.fornecedor) }}>
                <h4>
                  <span>{f.fornecedor}</span>
                  {menorValor === f && (
                    <span className="status-tag tom-bom" title="Menor valor analisado nesta fase. Compare também o escopo: itens exclusivos mudam o total.">
                      menor valor
                    </span>
                  )}
                </h4>
                {f.tem_precos ? (
                  <div className="big" title={DICA.valorAnalisado}>
                    {brl(f.valor_analisado)}
                  </div>
                ) : (
                  <div className="big" title="Base sem preços para este fornecedor: só a equivalência técnica é analisada.">
                    {num(f.registros_agrupados)} <span className="small muted">itens comparados · sem preços</span>
                  </div>
                )}
                <dl>
                  {f.tem_precos && linhaForn("Total declarado", DICA.declarado, brl(f.total_declarado))}
                  {f.tem_precos && linhaForn("Analisado − declarado", DICA.diferenca, brl(f.diferenca_declarado), f.diferenca_declarado ? "var(--critical)" : undefined)}
                  {f.tem_precos && linhaForn("% financeiramente comparável", DICA.comparavel, pct(f.pct_comparavel))}
                  {linhaForn("Grupos em que está presente", DICA.presente, num(f.grupos_presente))}
                  {linhaForn("Vezes com o menor preço", DICA.menorPreco, num(f.vezes_menor_preco))}
                  {linhaForn("Itens exclusivos", DICA.exclusivos, num(f.exclusivos))}
                  {f.tem_precos && linhaForn("Excedente sobre o menor preço", DICA.excedenteForn, brl(f.excedente_sobre_menor_preco))}
                </dl>
              </div>
            ))}
          </div>

          <div className="grid grid-2">
            <div className="card">
              {semPrecos ? (
                <>
                  <div className="card-head">
                    <Titulo texto="Itens comparados por fornecedor" info="Registros de cada fornecedor que entraram em grupos comparativos (sem categorias e subtotais)." />
                  </div>
                  <HBars
                    itens={pf.fornecedores.map((f) => ({ rotulo: f.fornecedor, valor: f.registros_agrupados, cor: corFornecedor(forns, f.fornecedor) }))}
                    fmt={(v) => num(v)}
                  />
                </>
              ) : (
                <>
                  <div className="card-head">
                    <Titulo texto="Valor das propostas (itens analisados)" info={DICA.valorPropostas} />
                  </div>
                  <HBars
                    itens={pf.fornecedores.map((f) => ({
                      rotulo: f.fornecedor,
                      valor: f.tem_precos ? f.valor_analisado : null,
                      cor: corFornecedor(forns, f.fornecedor),
                      titulo: f.tem_precos ? undefined : "sem preços na base",
                    }))}
                    fmt={(v) => (v == null ? "sem preços" : brl(v))}
                  />
                </>
              )}
            </div>
            <div className="card stack">
              <div>
                <Titulo texto="Equivalência técnica" info={DICA.equivalencia} mb={8} />
                <Stacked contagem={pf.por_classificacao} ordem={ORDEM_CLASSIFICACAO} />
              </div>
              <div>
                <Titulo texto="Cobertura entre fornecedores" info={DICA.cobertura} mb={8} />
                <Stacked contagem={pf.por_cobertura} ordem={ORDEM_COBERTURA} />
              </div>
              <div>
                <Titulo texto="Comparabilidade financeira" info={DICA.comparabilidade} mb={8} />
                <Stacked contagem={pf.por_comparabilidade} ordem={ORDEM_COMPARABILIDADE} />
              </div>
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <Titulo texto="Grupos por disciplina" info={DICA.disciplina} />
            </div>
            <HBars
              itens={Object.entries(pf.por_disciplina).map(([d, n]) => ({ rotulo: d, valor: n, cor: "var(--accent)" }))}
              fmt={(v) => num(v)}
            />
          </div>
        </>
      )}

      <section className="card stack">
        <div className="seg-toggle" role="tablist" aria-label="Detalhe">
          {(
            [
              ["grupos", `Grupos (${dados.grupos.filter((x) => x.fase === pf?.fase).length})`, "Todos os grupos comparativos da fase. Clique numa linha para ver os itens originais."],
              [
                "oportunidades",
                `Oportunidades (${r.oportunidades.filter((o) => o.fase === pf?.fase).length})`,
                "Fornecedores acima do menor preço comparável, ordenados pelo excedente.",
              ],
              ["exclusivos", `Exclusivos (${r.exclusivos.filter((x) => x.fase === pf?.fase).length})`, DICA.exclusivos],
              ["validacao", `Validação humana (${r.validacao_humana.filter((x) => x.fase === pf?.fase).length})`, DICA.validacao],
              [
                "alertas",
                `Alertas (${r.alertas.filter((x) => x.fase === pf?.fase).length})`,
                "Verificações automáticas: totais declarados que não batem, subtotais divergentes, ids inválidos devolvidos pelo modelo.",
              ],
            ] as [Visao, string, string][]
          ).map(([v, t, dica]) => (
            <button key={v} role="tab" aria-pressed={visao === v} onClick={() => props.setVisao(v)} title={dica}>
              {t}
            </button>
          ))}
        </div>
        {visao === "grupos" && <TabelaGrupos grupos={dados.grupos.filter((x) => x.fase === pf?.fase)} fornecedores={forns} abrir={props.abrirGrupo} />}
        {visao === "oportunidades" && <TabelaOportunidades linhas={r.oportunidades.filter((o) => o.fase === pf?.fase)} abrir={props.abrirGrupo} />}
        {visao === "exclusivos" && <TabelaExclusivos linhas={r.exclusivos.filter((x) => x.fase === pf?.fase)} abrir={props.abrirGrupo} />}
        {visao === "validacao" && (
          <DataTable
            rows={r.validacao_humana.filter((x) => x.fase === pf?.fase)}
            rowKey={(x) => x.id_grupo}
            onRowClick={(x) => props.abrirGrupo(x.id_grupo)}
            empty="Nenhum grupo exige validação humana nesta fase."
            columns={[
              { key: "g", label: "Grupo", value: (x) => x.id_grupo, render: (x) => <span className="mono small">{x.id_grupo}</span> },
              { key: "d", label: "Serviço", className: "col-larga", value: (x) => x.descricao, render: (x) => x.descricao },
              { key: "c", label: "Classificação", filter: "select", value: (x) => rotulo(x.classificacao), render: (x) => <ClasseTag cod={x.classificacao} /> },
              {
                key: "s",
                label: "Score",
                className: "num",
                info: "Confiança do Match Contextual no agrupamento (0 a 100). Abaixo do mínimo configurado, o grupo vai para validação.",
                value: (x) => x.score,
                render: (x) => num(x.score),
              },
              { key: "m", label: "Motivos", value: (x) => x.motivos.join(" "), render: (x) => <span className="small">{x.motivos.join(" · ")}</span> },
            ]}
          />
        )}
        {visao === "alertas" && <TabelaAlertas linhas={r.alertas.filter((x) => x.fase === pf?.fase)} />}
      </section>

      {Object.values(r.divergencias_escopo_modelo).some((d) => d.length) && (
        <section className="card">
          <div className="card-head">
            <Titulo
              texto="Principais divergências de escopo"
              info="Diferenças relevantes de escopo entre as propostas apontadas pelo modelo ao analisar a fase (ex.: um fornecedor inclui um serviço que os outros não)."
            />
          </div>
          <ul className="search-list">
            {Object.entries(r.divergencias_escopo_modelo).flatMap(([f, ds]) =>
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
          {r.limitacoes.map((l, i) => (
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
function valorNoGrupo(g: Grupo, forn: string): number | null {
  const f = g.fornecedores.find((x) => x.nome_fornecedor === forn);
  if (!f || f.status_cobertura !== "PRESENTE") return null;
  return g.base_comparacao === "PRECO_UNITARIO" ? (f.valores_unitarios[0] ?? null) : f.valor_total_composicao;
}

function TabelaGrupos({ grupos, fornecedores, abrir }: { grupos: Grupo[]; fornecedores: string[]; abrir: (id: string) => void }) {
  const columns = useMemo<Column<Grupo>[]>(
    () => [
      { key: "id", label: "Grupo", value: (g) => g.id_grupo_comparacao, render: (g) => <span className="mono small">{g.id_grupo_comparacao}</span> },
      { key: "disc", label: "Disciplina", filter: "select", className: "col-media", value: (g) => g.disciplina, render: (g) => <span className="small">{g.disciplina}</span> },
      {
        key: "desc",
        label: "Serviço",
        className: "col-larga",
        value: (g) => g.descricao_padronizada,
        render: (g) => (
          <div>
            <div className="cell-strong">{g.descricao_padronizada}</div>
            <div className="cell-sub">{[g.categoria, g.subcategoria].filter(Boolean).join(" / ")}</div>
          </div>
        ),
      },
      {
        key: "eq",
        label: "Equivalência",
        filter: "select",
        info: "Classificação técnica do grupo pelo Match Contextual.",
        value: (g) => rotulo(g.classificacao_equivalencia),
        render: (g) => <ClasseTag cod={g.classificacao_equivalencia} />,
      },
      {
        key: "cob",
        label: "Cobertura",
        filter: "select",
        info: "Em quantos fornecedores o serviço do grupo foi localizado.",
        value: (g) => rotulo(g.classificacao_cobertura),
        render: (g) => <ClasseTag cod={g.classificacao_cobertura} />,
      },
      ...fornecedores.map<Column<Grupo>>((f) => ({
        key: `f-${f}`,
        label: f,
        className: "num",
        info: "Preço unitário (comparação direta) ou valor total da composição; o menor preço aparece em verde.",
        value: (g) => valorNoGrupo(g, f),
        render: (g) => {
          const v = valorNoGrupo(g, f);
          const presente = g.fornecedores.some((x) => x.nome_fornecedor === f && x.status_cobertura === "PRESENTE");
          if (!presente) return <span className="muted small">não localizado</span>;
          return <span className={g.fornecedor_menor_preco === f ? "menor-preco" : ""}>{brl(v)}</span>;
        },
      })),
      {
        key: "dif",
        label: "Maior × menor",
        info: "Quanto o maior preço do grupo supera o menor, em porcentagem. Só em grupos com preço comparado.",
        className: "num",
        value: (g) => g.diferenca_percentual_maior_menor,
        render: (g) => pct(g.diferenca_percentual_maior_menor),
      },
      {
        key: "score",
        label: "Score",
        className: "num",
        info: "Confiança do Match Contextual no agrupamento (0 a 100). É uma avaliação heurística, não uma probabilidade.",
        value: (g) => g.score_confianca,
        render: (g) => num(g.score_confianca),
      },
      {
        key: "val",
        label: "Validação",
        info: "Grupos que precisam de revisão humana antes do uso. Clique na linha para ver os motivos.",
        filter: "select",
        value: (g) => (g.requer_validacao_humana ? "Sim" : "Não"),
        render: (g) => (g.requer_validacao_humana ? <span className="status-tag tom-atencao">validar</span> : <span className="muted small">—</span>),
      },
    ],
    [fornecedores],
  );
  return <DataTable rows={grupos} columns={columns} rowKey={(g) => g.id_grupo_comparacao} onRowClick={(g) => abrir(g.id_grupo_comparacao)} label="Grupos comparativos" />;
}

function TabelaOportunidades({ linhas, abrir }: { linhas: Oportunidade[]; abrir: (id: string) => void }) {
  return (
    <DataTable
      rows={linhas}
      rowKey={(o) => o.id_grupo + o.fornecedor}
      onRowClick={(o) => abrir(o.id_grupo)}
      empty="Nenhum grupo comparável com diferença de preço nesta fase."
      columns={[
        { key: "g", label: "Grupo", value: (o) => o.id_grupo, render: (o) => <span className="mono small">{o.id_grupo}</span> },
        { key: "d", label: "Serviço", className: "col-larga", value: (o) => o.descricao, render: (o) => o.descricao },
        { key: "f", label: "Fornecedor", filter: "select", value: (o) => o.fornecedor, render: (o) => o.fornecedor },
        { key: "b", label: "Base", filter: "select", value: (o) => rotulo(o.base), render: (o) => <ClasseTag cod={o.base} /> },
        { key: "p", label: "Preço do fornecedor", className: "num", value: (o) => o.preco_fornecedor, render: (o) => brl(o.preco_fornecedor) },
        { key: "m", label: "Menor preço", className: "num", value: (o) => o.menor_preco, render: (o) => <span className="menor-preco">{brl(o.menor_preco)}</span> },
        { key: "fm", label: "Quem tem o menor", filter: "select", value: (o) => o.fornecedor_menor_preco, render: (o) => o.fornecedor_menor_preco },
        { key: "dp", label: "Diferença", className: "num", value: (o) => o.diferenca_percentual, render: (o) => pct(o.diferenca_percentual) },
        {
          key: "e",
          label: "Excedente",
          className: "num",
          info: "Quanto o fornecedor cobra acima do menor preço comparável (preço × quantidade do próprio fornecedor).",
          value: (o) => o.excedente,
          render: (o) => <b>{brl(o.excedente)}</b>,
        },
      ]}
    />
  );
}

function TabelaExclusivos({ linhas, abrir }: { linhas: Exclusivo[]; abrir: (id: string) => void }) {
  return (
    <DataTable
      rows={linhas}
      rowKey={(x) => x.id_registro}
      onRowClick={(x) => abrir(x.id_grupo)}
      empty="Nenhum item exclusivo nesta fase."
      columns={[
        { key: "f", label: "Fornecedor", filter: "select", value: (x) => x.fornecedor, render: (x) => x.fornecedor },
        { key: "i", label: "Item", value: (x) => x.id_item, render: (x) => <span className="mono small">{x.id_item}</span> },
        { key: "d", label: "Descrição original", className: "col-larga", value: (x) => x.descricao, render: (x) => x.descricao },
        { key: "q", label: "Qtd", className: "num", value: (x) => x.qtd, render: (x) => `${num(x.qtd, 2)} ${x.unidade}` },
        { key: "v", label: "Valor total", className: "num", value: (x) => x.valor_total, render: (x) => brl(x.valor_total) },
        { key: "c", label: "Cobertura", filter: "select", value: (x) => rotulo(x.cobertura), render: (x) => <ClasseTag cod={x.cobertura} /> },
        {
          key: "j",
          label: "Hipótese para a ausência",
          info: "Item sem correspondência não é automaticamente omissão: pode estar incorporado, agrupado, com outra nomenclatura ou fora do escopo.",
          value: (x) => x.justificativa,
          render: (x) => <span className="small">{x.justificativa || "—"}</span>,
        },
      ]}
    />
  );
}

function TabelaAlertas({ linhas }: { linhas: Alerta[] }) {
  return (
    <DataTable
      rows={linhas}
      rowKey={(a) => a.tipo + a.descricao}
      empty="Nenhum alerta de conciliação nesta fase."
      columns={[
        { key: "f", label: "Fornecedor", filter: "select", value: (a) => a.fornecedor ?? "—", render: (a) => a.fornecedor ?? "—" },
        { key: "t", label: "Tipo", filter: "select", value: (a) => a.tipo, render: (a) => <span className="mono small">{a.tipo}</span> },
        { key: "d", label: "Descrição", value: (a) => a.descricao, render: (a) => a.descricao },
        { key: "r", label: "Registros", value: (a) => a.ids_registros.join(", "), render: (a) => <span className="mono small">{a.ids_registros.join(", ")}</span> },
      ]}
    />
  );
}

/** Detalhe de um grupo: itens originais de cada fornecedor, valores, justificativa e divergências. */
function DetalheGrupo({ g, fornecedores, onClose }: { g: Grupo; fornecedores: string[]; onClose: () => void }) {
  return (
    <Drawer
      onClose={onClose}
      title={
        <div>
          <div className="mono small muted">
            {g.fase} · {g.id_grupo_comparacao} · {g.tipo_relacionamento}
          </div>
          <h3 style={{ margin: "2px 0 6px" }}>{g.descricao_padronizada}</h3>
          <div className="row">
            <ClasseTag cod={g.classificacao_equivalencia} />
            <ClasseTag cod={g.classificacao_cobertura} />
            <ClasseTag cod={g.comparabilidade_financeira} />
            <span className="status-tag tom-neutro" title="Confiança do Match Contextual no agrupamento (0 a 100)">
              score {g.score_confianca}
            </span>
            <span className="status-tag tom-neutro" title="Tipo de relacionamento: 1:1 (um item por fornecedor), 1:N / N:1 / N:N (composições) ou 1:0 (sem correspondente)">
              {g.tipo_relacionamento}
            </span>
          </div>
        </div>
      }
    >
      {g.requer_validacao_humana && (
        <Notice>
          <span>
            <b>Requer validação humana:</b> {g.motivos_validacao_humana.join(" · ")}
          </span>
        </Notice>
      )}
      <div>
        <h4>Justificativa técnica</h4>
        <p className="small">{g.justificativa_tecnica}</p>
      </div>
      <div>
        <h4 style={{ marginBottom: 8 }}>
          Itens por fornecedor · base de comparação: {rotulo(g.base_comparacao)}
          {g.menor_preco_comparavel != null && ` · menor preço ${brl(g.menor_preco_comparavel)} (${g.fornecedor_menor_preco})`}
        </h4>
        <div className="forn-vals">
          {fornecedores.map((nome) => {
            const f = g.fornecedores.find((x) => x.nome_fornecedor === nome);
            const presente = f?.status_cobertura === "PRESENTE";
            return (
              <div key={nome} className={`forn-val${presente ? "" : " ausente"}`} style={{ ["--c" as string]: corFornecedor(fornecedores, nome) }}>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <b>{nome}</b>
                  {presente ? (
                    <span className={g.fornecedor_menor_preco === nome ? "menor-preco" : ""}>
                      {brl(f!.valor_total_composicao)}
                      {f!.valor_total_incompleto && " (parcial)"}
                    </span>
                  ) : (
                    <span className="muted small">NÃO LOCALIZADO</span>
                  )}
                </div>
                {presente &&
                  f!.ids_registros_originais.map((rid, i) => (
                    <div key={rid} className="small" style={{ marginTop: 6 }}>
                      <span className="mono muted">{f!.ids_itens_originais[i]}</span> {f!.descricoes_originais[i]}
                      <div className="muted">
                        {num(f!.quantidades[i], 2)} {f!.unidades_medida[i] ?? ""} × {brl(f!.valores_unitarios[i])} = {brl(f!.valores_totais[i])}
                      </div>
                    </div>
                  ))}
                {f?.observacoes_tecnicas && <div className="small muted" style={{ marginTop: 6 }}>{f.observacoes_tecnicas}</div>}
              </div>
            );
          })}
        </div>
      </div>
      {g.divergencias_identificadas.length > 0 && (
        <div>
          <h4>Divergências identificadas</h4>
          <ul className="search-list small">
            {g.divergencias_identificadas.map((d, i) => (
              <li key={i}>
                <b>{d.tipo}</b> ({d.origem === "calculo" ? "cálculo" : "modelo"}): {d.descricao}
              </li>
            ))}
          </ul>
        </div>
      )}
      {(g.hipotese_ausencia || g.justificativa_ausencia) && (
        <div>
          <h4>Hipótese para a ausência</h4>
          <p className="small">{[g.hipotese_ausencia, g.justificativa_ausencia].filter(Boolean).join(" — ")}</p>
        </div>
      )}
    </Drawer>
  );
}
