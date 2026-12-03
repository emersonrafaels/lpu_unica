import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, readBase64, useApi, type RunParams } from "../api";
import { LiveView, RunBar } from "../components/LiveView";
import { InputSelector } from "../components/InputSelector";
import { SavedRuns, type Reuse } from "../components/SavedRuns";
import { InfoBox, Loading, Notice, LabelWithInfo, StepCard, Stepper } from "../components/ui";
import { usePanel } from "../context";
import { dateTime, num } from "../format";
import type { Run, InfoBase, CheckpointInfo, SavedRun } from "../types";

const POLL_MS = 1000;
const OTHER = "__other__";

/** Aba Executar: passos (bases, case e modelo, reaproveitamento, revisão), inicia a análise e acompanha ao vivo. */
export function RunPage() {
  const { config } = usePanel();
  const bases = useApi(() => api.bases(), []);
  const [run, setRun] = useState<Run | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);

  const [selected, setSelected] = useState<string[]>([]);
  const [infos, setInfos] = useState<Record<string, InfoBase>>({});
  const [name, setName] = useState("");
  const [caseName, setCaseName] = useState("");
  const [finalName, setFinalName] = useState("");
  const [sheet, setSheet] = useState("");
  const [sheets, setSheets] = useState<string[]>([]);
  const [provider, setProvider] = useState(config.model.split(":")[0]);
  const [model, setModel] = useState(config.model.split(":").slice(1).join(":"));
  const [effort, setEffort] = useState(config.effort);
  const [maxParallel, setMaxParallel] = useState(config.max_parallel);
  const [splitAbove, setSplitAbove] = useState(config.split_above);
  const [reuse, setReuse] = useState<Reuse>("any_model");
  const [maxRecords, setMaxRecords] = useState(config.max_records_per_call);
  const [saved, setSaved] = useState<CheckpointInfo | null>(null);
  const [reusedRun, setReusedRun] = useState<SavedRun | null>(null);
  const [simulated, setSimulated] = useState("");
  const [step, setStep] = useState(1);
  const [advOpen, setAdvOpen] = useState(false);
  const [sawRunning, setSawRunning] = useState(false);
  const page = useRef<HTMLDivElement>(null);
  const live = useRef<HTMLDivElement>(null);

  // a barra de progresso fixa gruda logo abaixo do cabeçalho do painel
  useLayoutEffect(() => {
    const header = document.querySelector<HTMLElement>(".app-header");
    if (!header) return;
    const set = () => page.current?.style.setProperty("--hdr", `${header.offsetHeight}px`);
    set();
    const ro = new ResizeObserver(set);
    ro.observe(header);
    return () => ro.disconnect();
  }, []);

  // execução simulada é uma opção técnica: abre o bloco para a pessoa ver que está ligada
  useEffect(() => {
    if (simulated) setAdvOpen(true);
  }, [simulated]);
  useEffect(() => {
    if (run?.status === "running") setSawRunning(true);
  }, [run?.status]);

  // Retoma a execução em andamento (ou a última) ao abrir a aba.
  useEffect(() => {
    api.current().then((r) => "id" in r && setRun(r)).catch(() => undefined);
  }, []);

  // Começa com a primeira base marcada.
  const started = useRef(false);
  useEffect(() => {
    if (!started.current && bases.data?.bases.length) {
      started.current = true;
      setSelected([bases.data.bases[0].path]);
    }
  }, [bases.data]);

  // Abas: as das planilhas marcadas (a escolhida vale para as que a tiverem; nas demais, a primeira aba).
  useEffect(() => {
    const spreadsheets = selected.filter((c) => /\.xls[xm]$/i.test(c));
    Promise.all(spreadsheets.map((c) => api.sheets(c).catch(() => [] as string[]))).then((ls) => {
      const all_items = [...new Set(ls.flat())];
      setSheets(all_items);
      if (sheet && !all_items.includes(sheet)) setSheet("");
    });
  }, [selected.join("|")]);

  // Nome que o resultado terá (BASE_RESULTADO_MATCH_CONTEXTUAL_...).
  useEffect(() => {
    if (!selected.length) return setFinalName("");
    const t = window.setTimeout(() => {
      api.resultName(selected, name.trim() || null).then((r) => setFinalName(r.name)).catch(() => setFinalName(""));
    }, 250);
    return () => window.clearTimeout(t);
  }, [selected.join("|"), name]);

  // O que já foi rodado para este resultado (checkpoints por modelo e histórico); recarrega quando uma execução termina.
  useEffect(() => {
    if (!selected.length) return setSaved(null);
    const t = window.setTimeout(() => {
      api.checkpoints(selected, name.trim() || null).then(setSaved).catch(() => setSaved(null));
    }, 300);
    return () => window.clearTimeout(t);
  }, [selected.join("|"), name, run?.status]);

  const useRun = (r: SavedRun) => {
    setReuse("any_model");
    if (r.split_above) setSplitAbove(r.split_above);
    if (r.max_records_per_call) setMaxRecords(r.max_records_per_call);
    setReusedRun(r);
  };

  // Acompanha a execução enquanto ela roda.
  useEffect(() => {
    if (!run || run.status !== "running") return;
    const t = window.setInterval(() => {
      api.run(run.id).then(setRun).catch((e) => setError(String(e)));
    }, POLL_MS);
    return () => window.clearInterval(t);
  }, [run?.id, run?.status]);

  const prov = config.provider_list.find((p) => p.name === provider);
  const upload = async (files: File[]) => {
    setError(null);
    setUploading(true);
    try {
      const added: string[] = [];
      for (const file of files) added.push((await api.upload(file.name, await readBase64(file))).path);
      await bases.reload();
      // os enviados agora ficam marcados (junto com as outras bases de data/ já marcadas)
      setSelected((sel) => [...new Set([...(files.length > 1 ? [] : sel.filter((c) => c.startsWith("data/"))), ...added])]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
    }
  };

  const start = async () => {
    setError(null);
    const p: RunParams = {
      bases: selected,
      name: name.trim() || null,
      case_name: caseName.trim() || null,
      sheet: sheet || null,
      model: simulated ? null : `${provider}:${model.trim()}`,
      effort: effort,
      max_parallel: maxParallel,
      split_above: splitAbove,
      max_records_per_call: maxRecords,
      redo: reuse === "none",
      reuse,
      simulated: simulated || null,
    };
    try {
      setRun(await api.start(p));
      window.setTimeout(() => live.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 80);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const stop = async () => {
    if (run) setRun(await api.stop(run.id));
  };

  const running = run?.status === "running";
  const selectedInfos = selected.map((c) => infos[c]).filter((i): i is InfoBase => !!i && !i.error);
  const selectedSuppliers = [...new Set(selectedInfos.flatMap((i) => i.suppliers ?? []))];
  const selectedPhases = [...new Set(selectedInfos.flatMap((i) => i.phases ?? []))];
  const totalRecords = selectedInfos.reduce((n, i) => n + (i.records ?? 0), 0);
  const prices = selectedInfos.length ? (selectedInfos.every((i) => i.has_prices) ? "all" : selectedInfos.some((i) => i.has_prices) ? "some" : "none") : null;

  // validação em um lugar só: alimenta o selo de cada passo e a lista ao lado do botão
  const noBase = !selected.length;
  const noModel = !simulated && !model.trim();
  const noCredential = !!prov && !prov.has_credential && !simulated;
  const problems: string[] = [];
  if (noBase) problems.push("Escolha ao menos uma base (passo 1).");
  if (noModel) problems.push("Informe o modelo (passo 2).");
  if (noCredential) problems.push(`Sem credencial para ${prov?.label} (passo 2).`);
  const modelText = simulated ? `simulado (${simulated.split("/").pop()})` : `${provider}:${model.trim() || "—"}`;
  const reuseText: Record<Reuse, string> = {
    any_model: "reaproveita checkpoints de qualquer modelo",
    same_model: "só checkpoints do modelo escolhido",
    none: "do zero (ignora checkpoints)",
  };
  const advSummary = [
    `effort ${effort || "padrão"}`,
    `até ${maxParallel} simultâneas`,
    `divide acima de ${splitAbove}`,
    `${maxRecords} reg./chamada`,
    name.trim() ? `resultado: ${name.trim()}` : "",
    simulated ? "respostas simuladas" : "",
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="run-page" ref={page}>
      <div className="page-head">
        <div>
          <h2>Executar análise</h2>
          <p>Escolha as bases, o case e o modelo e inicie. Cada chamada concluída fica salva: interromper ou falhar não perde o que já foi feito.</p>
        </div>
      </div>

      {run && sawRunning && <RunBar run={run} onStop={stop} />}

      <InfoBox id="executar-como-funciona" title="Como funciona a execução" defaultOpen={false}>
        <ul>
          <li>
            <b>Bases:</b> uma planilha (.xlsx ou .csv) com tudo ou várias separadas (ex.: uma por fornecedor ou por fase), marcadas juntas ou
            enviadas de uma vez. Elas são juntadas numa só análise.
          </li>
          <li>
            <b>Colunas:</b> <code>id;fornecedor;fase;id_item;descricao;especificacoes_do_edital;unidade_medida;qtd</code>, com ou sem{" "}
            <code>valor_unitario;valor_total</code>. Sem preços, a análise é só técnica: equivalência, cobertura e diferenças de escopo e de
            quantidade. Sem a coluna <code>fornecedor</code>, o nome do arquivo vira o fornecedor.
          </li>
          <li>
            <b>Match Contextual:</b> o modelo agrupa os itens equivalentes de cada fase. As fases rodam ao mesmo tempo e as fases grandes são divididas por
            disciplina.
          </li>
          <li>
            <b>Checkpoints:</b> cada chamada concluída é salva na hora. Se você interromper, se a rede cair ou se a API falhar, rodar de novo refaz só o que
            faltou, sem pagar de novo pelo resto. Trocar de modelo não apaga nada: escolha antes de executar se quer reaproveitar o que outros modelos já
            fizeram.
          </li>
          <li>
            <b>Resultado:</b> <code>output/BASE_RESULTADO_MATCH_CONTEXTUAL_&lt;BASE&gt;/</code>, com o Excel, o relatório HTML e o JSON de mesmo nome.
            Ele abre na aba Resultado.
          </li>
        </ul>
      </InfoBox>

      {error && <Notice kind="error">{error}</Notice>}
      {running && (
        <Notice>
          <span>
            <b>Execução em andamento.</b> Os campos ficam travados até ela terminar; acompanhe abaixo ou pela barra de progresso no topo.
          </span>
        </Notice>
      )}
      {bases.loading && <Loading what="bases" />}

      {bases.data && (
        <Stepper
          current={step}
          onSelect={setStep}
          steps={[
            { n: 1, label: "Bases", tone: noBase ? "warning" : "good", hint: noBase ? "escolha uma" : `${selected.length} · ${num(totalRecords)} reg.` },
            { n: 2, label: "Case e modelo", tone: noModel || noCredential ? "warning" : "good", hint: simulated ? "simulado" : model.trim() || "informe o modelo" },
            { n: 3, label: "Reaproveitamento", tone: "neutral", hint: simulated ? "não se aplica" : saved && saved.calls > 0 ? `${num(saved.calls)} salvas` : "nada salvo" },
            { n: 4, label: "Revisar e executar", tone: running ? "neutral" : problems.length ? "warning" : "good", hint: running ? "em andamento" : problems.length ? `${problems.length} pendência${problems.length > 1 ? "s" : ""}` : "pronto" },
          ]}
        />
      )}

      {bases.data && (
        <div className="wizard">
          <StepCard
            active={step === 1}
            title="Bases de propostas"
            status={
              noBase
                ? { tone: "warning", text: "escolha ao menos uma" }
                : { tone: "good", text: `${selected.length} base${selected.length > 1 ? "s" : ""}${totalRecords ? ` · ${num(totalRecords)} registros` : ""}` }
            }
          >
            <div className="field">
              <LabelWithInfo
                text="Marque as bases ou envie arquivos"
                info="Marque uma base com tudo ou várias bases separadas (ex.: uma por fornecedor ou por fase): elas são juntadas numa só análise. Todas as bases ficam em data/ (inclusive a base fictícia de demonstração); subpastas aparecem separadas."
              />
              <InputSelector
                bases={bases.data.bases}
                selected={selected}
                onChange={setSelected}
                onUpload={(fs) => void upload(fs)}
                uploading={uploading}
                disabled={running}
                sheet={sheet}
                onInfos={setInfos}
              />
            </div>
            {selected.length > 0 && selectedInfos.length > 0 && (
              <div className="chips" aria-label="Resumo das bases marcadas">
                <span className="chip">
                  <b>{num(totalRecords)}</b> registros
                </span>
                <span className="chip">
                  <b>{selectedSuppliers.length}</b> fornecedor{selectedSuppliers.length === 1 ? "" : "es"}
                </span>
                <span className="chip">
                  <b>{selectedPhases.length}</b> fase{selectedPhases.length === 1 ? "" : "s"}
                </span>
                {prices === "all" && <span className="status-tag tone-good">com preços</span>}
                {prices === "none" && <span className="status-tag tone-warning">sem preços: análise só técnica</span>}
                {prices === "some" && (
                  <span className="status-tag tone-warning" title="Os fornecedores sem preço entram na equivalência técnica, mas não na comparação de preços.">
                    preços em parte das bases
                  </span>
                )}
                {selectedSuppliers.length === 1 && (
                  <span className="status-tag tone-critical" title="A comparação precisa de pelo menos 2 fornecedores (o esperado são 3).">
                    só 1 fornecedor
                  </span>
                )}
              </div>
            )}
            {sheets.length > 1 && (
              <label className="field" style={{ maxWidth: 320 }}>
                <LabelWithInfo text="Aba da planilha" info="Aba onde está a base. Vazio usa a primeira. Com várias planilhas, vale para as que tiverem essa aba; nas demais, a primeira." />
                <select className="input" value={sheet} onChange={(e) => setSheet(e.target.value)} disabled={running}>
                  <option value="">Primeira aba</option>
                  {sheets.map((a) => (
                    <option key={a}>{a}</option>
                  ))}
                </select>
              </label>
            )}
          </StepCard>

          <StepCard
            active={step === 2}
            title="Case e modelo"
            status={noModel || noCredential ? { tone: "warning", text: noCredential ? "sem credencial" : "informe o modelo" } : { tone: "good", text: modelText }}
          >
            {config.iara_active && (
              <div>
                <span
                  className="status-tag tone-info"
                  title="As chaves da IARA estão em config/.secrets.toml: por padrão, a análise usa a IARA GenAI (plataforma de LLM do Itaú)."
                >
                  IARA ativa · ambiente {config.iara_environment}
                </span>
              </div>
            )}
            <div className="form-grid">
              <label className="field" style={{ gridColumn: "1 / -1" }}>
                <LabelWithInfo
                  text="Nome do case"
                  info="Opcional. Nome do projeto/obra (ex.: Esther Towers). Aparece no título do painel e do relatório HTML (“Resultado consolidado das propostas — Case …”). Dá para trocar depois na aba Resultado."
                />
                <input
                  className="input input-lg"
                  value={caseName}
                  maxLength={120}
                  onChange={(e) => setCaseName(e.target.value)}
                  placeholder="ex.: Esther Towers"
                  disabled={running}
                />
              </label>
              <label className="field">
                <LabelWithInfo
                  text="Provedor"
                  info="Quem executa o modelo. Dentro do Itaú, use a IARA (Bedrock/Azure pela plataforma do banco). Provedores sem chave em config/.secrets.toml aparecem como “sem chave”."
                />
                <select
                  className="input"
                  value={provider}
                  disabled={running || !!simulated}
                  onChange={(e) => {
                    setProvider(e.target.value);
                    const p = config.provider_list.find((x) => x.name === e.target.value);
                    if (p?.models.length) setModel(p.models[0]);
                    // na IARA o effort vai vazio (a IARA o traduz em "thinking", recusado por alguns modelos Claude)
                    setEffort(e.target.value === "iara" ? "" : config.effort || "high");
                  }}
                >
                  {config.provider_list.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.label}
                      {p.has_credential ? "" : " (sem chave)"}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <LabelWithInfo
                  text="Modelo"
                  info="Id do modelo no provedor. Para a análise, prefira os mais fortes (ex.: claude-opus-5-5): a equivalência técnica exige raciocínio e respostas longas."
                />
                <select
                  className="input"
                  value={prov?.models.includes(model) ? model : OTHER}
                  onChange={(e) => setModel(e.target.value === OTHER ? "" : e.target.value)}
                  disabled={running || !!simulated}
                >
                  {prov?.groups.map((g) => (
                    <optgroup key={g.label} label={g.label}>
                      {g.models.map((m) => (
                        <option key={`${g.label}-${m}`} value={m}>
                          {m}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                  <option value={OTHER}>Outro modelo (digitar)…</option>
                </select>
                {!prov?.models.includes(model) && (
                  <input className="input" value={model} placeholder="id do modelo no provedor" onChange={(e) => setModel(e.target.value)} disabled={running || !!simulated} />
                )}
              </label>
            </div>
            {noCredential && (
              <Notice kind="error">
                Sem credencial para {prov?.label}: preencha {prov?.env_vars.join(" ou ").toLowerCase()} em <code>config/.secrets.toml</code> e reinicie o painel.
              </Notice>
            )}
            <details className="adv" open={advOpen} onToggle={(e) => setAdvOpen((e.currentTarget as HTMLDetailsElement).open)}>
              <summary>
                <span className="adv-title">Opções avançadas</span>
                <span className="adv-summary">{advSummary}</span>
              </summary>
              <div className="form-grid adv-body">
                <label className="field">
                  <LabelWithInfo
                    text="Nome do resultado"
                    info="Opcional. O resultado (pasta e arquivos) se chama BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME>. Vazio = nome da base ou, com várias bases, o início comum dos nomes dos arquivos."
                  />
                  <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="automático" disabled={running} />
                  {finalName && (
                    <span className="mono small muted" style={{ overflowWrap: "anywhere" }}>
                      {finalName}
                    </span>
                  )}
                </label>
                <label className="field">
                  <LabelWithInfo
                    text="Esforço de raciocínio (effort)"
                    info="Quanto o modelo pensa antes de responder. high é o padrão recomendado; medium responde mais rápido; xhigh/max para bases difíceis. Backends que não aceitam o parâmetro o ignoram."
                  />
                  <select className="input" value={effort} onChange={(e) => setEffort(e.target.value)} disabled={running || !!simulated}>
                    <option value="">Padrão do modelo</option>
                    {["low", "medium", "high", "xhigh", "max"].map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <LabelWithInfo
                    text="Chamadas simultâneas (máx.)"
                    info="Limite de chamadas ao modelo ao mesmo tempo. Mais é mais rápido, mas pode estourar o limite de taxa da conta (erro 429). Na IARA, comece com 4."
                  />
                  <input
                    className="input"
                    type="number"
                    min={1}
                    max={32}
                    value={maxParallel}
                    onChange={(e) => setMaxParallel(Math.min(32, Math.max(1, Number(e.target.value) || 1)))}
                    disabled={running}
                  />
                </label>
                <label className="field">
                  <LabelWithInfo
                    text="Dividir por disciplina acima de (registros)"
                    info="Fases com mais registros que isso são analisadas em duas etapas: classificação por disciplina e depois uma chamada por disciplina, em paralelo. Valor menor deixa a execução mais rápida, mas equivalências entre disciplinas diferentes deixam de ser vistas."
                  />
                  <input className="input" type="number" min={1} value={splitAbove} onChange={(e) => setSplitAbove(Number(e.target.value) || 1)} disabled={running} />
                </label>
                <label className="field">
                  <LabelWithInfo
                    text="Registros por chamada (máx.)"
                    info="Disciplinas com mais registros que isso são divididas em partes. Mudar o valor muda a divisão: as partes deixam de bater com os checkpoints e são refeitas. Ao reusar uma execução, o valor dela é usado."
                  />
                  <input className="input" type="number" min={10} value={maxRecords} onChange={(e) => setMaxRecords(Number(e.target.value) || 10)} disabled={running} />
                </label>
                <label className="field">
                  <LabelWithInfo
                    text="Respostas simuladas (sem chamar o modelo)"
                    info="Usa respostas prontas de um JSON em vez do modelo: serve para demonstração e testes, sem custo. Só vale para a base correspondente (ex.: data/base_ficticia.csv)."
                  />
                  <select className="input" value={simulated} onChange={(e) => setSimulated(e.target.value)} disabled={running}>
                    <option value="">Não — usar o modelo</option>
                    {bases.data.simulated.map((s) => (
                      <option key={s.path} value={s.path}>
                        {s.path}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            </details>
          </StepCard>

          <StepCard
            active={step === 3}
            title="Reaproveitamento"
            status={
              simulated
                ? { tone: "neutral", text: "não se aplica" }
                : saved && saved.calls > 0
                  ? { tone: "neutral", text: `${num(saved.calls)} chamadas salvas` }
                  : { tone: "neutral", text: "nada salvo ainda" }
            }
          >
            {simulated ? (
              <p className="small muted">Execução simulada: não chama o modelo e não usa checkpoints.</p>
            ) : (
              <SavedRuns info={saved} model={model} reuse={reuse} onReuse={setReuse} onUseRun={useRun} disabled={running} />
            )}
            {reusedRun && !simulated && (
              <Notice kind="good">
                <span>
                  Reusando a execução de {dateTime(reusedRun.started_at)} ({reusedRun.model}): mesma divisão em partes
                  {reusedRun.max_records_per_call ? ` (${reusedRun.max_records_per_call} registros por chamada` : " ("}
                  {reusedRun.split_above ? `, divisão por disciplina acima de ${reusedRun.split_above})` : ")"} e checkpoints de qualquer modelo.
                </span>
              </Notice>
            )}
          </StepCard>

          <StepCard
            active={step === 4}
            title="Revisar e executar"
            status={
              running
                ? { tone: "neutral", text: "em andamento" }
                : problems.length
                  ? { tone: "warning", text: `${problems.length} pendência${problems.length > 1 ? "s" : ""}` }
                  : { tone: "good", text: "pronto para executar" }
            }
          >
            <dl className="run-summary">
              <div>
                <dt>Bases</dt>
                <dd>{selected.length ? selected.map((c) => c.split("/").pop()).join(", ") : "—"}</dd>
              </div>
              <div>
                <dt>Case</dt>
                <dd>{caseName.trim() || <span className="muted">sem nome (opcional)</span>}</dd>
              </div>
              <div>
                <dt>Resultado</dt>
                <dd className="mono">{finalName || "—"}</dd>
              </div>
              <div>
                <dt>Modelo</dt>
                <dd className="mono">{modelText}</dd>
              </div>
              <div>
                <dt>Checkpoints</dt>
                <dd>{simulated ? "não usa" : saved && saved.calls > 0 ? reuseText[reuse] : "nada salvo: começa do início"}</dd>
              </div>
            </dl>
            <div className="run-actions">
              <ul className="run-problems" role="status" aria-live="polite">
                {problems.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
              <button
                className="btn btn-primary btn-lg"
                onClick={start}
                disabled={running || problems.length > 0}
                title={running ? "Já há uma execução em andamento" : "Inicia a análise em segundo plano; acompanhe o andamento abaixo"}
              >
                ▶ Executar Match Contextual
              </button>
            </div>
          </StepCard>
          <div className="wizard-nav">
            <button type="button" className="btn" disabled={step === 1} onClick={() => setStep(step - 1)}>
              ‹ Voltar
            </button>
            {step < 4 && (
              <button type="button" className="btn btn-primary" onClick={() => setStep(step + 1)} disabled={(step === 1 && noBase) || (step === 2 && (noModel || noCredential))}>
                Avançar ›
              </button>
            )}
          </div>
        </div>
      )}

      {run && (
        <div ref={live} className="run-live">
          <LiveView run={run} onStop={stop} />
        </div>
      )}
    </div>
  );
}
