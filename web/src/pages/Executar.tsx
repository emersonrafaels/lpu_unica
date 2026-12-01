import { useEffect, useRef, useState } from "react";
import { api, lerBase64, useApi, type ParametrosExecucao } from "../api";
import { AoVivo } from "../components/AoVivo";
import { SeletorBases } from "../components/SeletorBases";
import { InfoBox, InfoTip, Loading, Notice, Rotulo } from "../components/ui";
import { usePainel } from "../context";
import { num } from "../format";
import type { Execucao, InfoBase } from "../types";

const POLL_MS = 1000;

/** Aba Executar: escolhe a base e os parâmetros, inicia a análise e acompanha ao vivo. */
export function Executar() {
  const { config } = usePainel();
  const bases = useApi(() => api.bases(), []);
  const [ex, setEx] = useState<Execucao | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  const [selecionadas, setSelecionadas] = useState<string[]>([]);
  const [infos, setInfos] = useState<Record<string, InfoBase>>({});
  const [nome, setNome] = useState("");
  const [nomeFinal, setNomeFinal] = useState("");
  const [aba, setAba] = useState("");
  const [abas, setAbas] = useState<string[]>([]);
  const [provedor, setProvedor] = useState(config.modelo.split(":")[0]);
  const [modelo, setModelo] = useState(config.modelo.split(":").slice(1).join(":"));
  const [effort, setEffort] = useState(config.effort);
  const [maxParalelo, setMaxParalelo] = useState(config.max_paralelo);
  const [paralelizarAcima, setParalelizarAcima] = useState(config.paralelizar_acima);
  const [refazer, setRefazer] = useState(false);
  const [simulado, setSimulado] = useState("");

  // Retoma a execução em andamento (ou a última) ao abrir a aba.
  useEffect(() => {
    api.atual().then((r) => "id" in r && setEx(r)).catch(() => undefined);
  }, []);

  // Começa com a primeira base marcada.
  const iniciou = useRef(false);
  useEffect(() => {
    if (!iniciou.current && bases.data?.bases.length) {
      iniciou.current = true;
      setSelecionadas([bases.data.bases[0].caminho]);
    }
  }, [bases.data]);

  // Abas: as das planilhas marcadas (a escolhida vale para as que a tiverem; nas demais, a primeira aba).
  useEffect(() => {
    const planilhas = selecionadas.filter((c) => /\.xls[xm]$/i.test(c));
    Promise.all(planilhas.map((c) => api.abas(c).catch(() => [] as string[]))).then((ls) => {
      const todas = [...new Set(ls.flat())];
      setAbas(todas);
      if (aba && !todas.includes(aba)) setAba("");
    });
  }, [selecionadas.join("|")]);

  // Nome que o resultado terá (BASE_RESULTADO_MATCH_CONTEXTUAL_...).
  useEffect(() => {
    if (!selecionadas.length) return setNomeFinal("");
    const t = window.setTimeout(() => {
      api.nomeResultado(selecionadas, nome.trim() || null).then((r) => setNomeFinal(r.nome)).catch(() => setNomeFinal(""));
    }, 250);
    return () => window.clearTimeout(t);
  }, [selecionadas.join("|"), nome]);

  // Acompanha a execução enquanto ela roda.
  useEffect(() => {
    if (!ex || ex.status !== "executando") return;
    const t = window.setInterval(() => {
      api.execucao(ex.id).then(setEx).catch((e) => setErro(String(e)));
    }, POLL_MS);
    return () => window.clearInterval(t);
  }, [ex?.id, ex?.status]);

  const prov = config.provedores.find((p) => p.nome === provedor);
  const enviar = async (arquivos: File[]) => {
    setErro(null);
    setEnviando(true);
    try {
      const novos: string[] = [];
      for (const arquivo of arquivos) novos.push((await api.upload(arquivo.name, await lerBase64(arquivo))).caminho);
      await bases.reload();
      // os enviados agora ficam marcados (junto com as outras bases de dados/ já marcadas)
      setSelecionadas((sel) => [...new Set([...(arquivos.length > 1 ? [] : sel.filter((c) => c.startsWith("dados/"))), ...novos])]);
    } catch (e) {
      setErro(e instanceof Error ? e.message : String(e));
    } finally {
      setEnviando(false);
    }
  };

  const iniciar = async () => {
    setErro(null);
    const p: ParametrosExecucao = {
      bases: selecionadas,
      nome: nome.trim() || null,
      aba: aba || null,
      modelo: simulado ? null : `${provedor}:${modelo.trim()}`,
      effort: effort,
      max_paralelo: maxParalelo,
      paralelizar_acima: paralelizarAcima,
      refazer,
      simulado: simulado || null,
    };
    try {
      setEx(await api.iniciar(p));
    } catch (e) {
      setErro(e instanceof Error ? e.message : String(e));
    }
  };

  const interromper = async () => {
    if (ex) setEx(await api.interromper(ex.id));
  };

  const rodando = ex?.status === "executando";
  const infosSel = selecionadas.map((c) => infos[c]).filter((i): i is InfoBase => !!i && !i.erro);
  const fornecedoresSel = [...new Set(infosSel.flatMap((i) => i.fornecedores ?? []))];
  const fasesSel = [...new Set(infosSel.flatMap((i) => i.fases ?? []))];
  const precos = infosSel.length ? (infosSel.every((i) => i.tem_precos) ? "todas" : infosSel.some((i) => i.tem_precos) ? "algumas" : "nenhuma") : null;

  return (
    <>
      <div className="page-head">
        <div>
          <h2>Executar análise</h2>
          <p>
            Mesma análise do <code>python main.py</code>: as fases rodam em paralelo, fases grandes são divididas por disciplina e cada chamada
            concluída fica salva no checkpoint. Interromper ou falhar não perde o que já foi feito.
          </p>
        </div>
      </div>

      <InfoBox id="executar-como-funciona" titulo="Como funciona a execução">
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
            faltou, sem pagar de novo pelo resto.
          </li>
          <li>
            <b>Resultado:</b> <code>saida/BASE_RESULTADO_MATCH_CONTEXTUAL_&lt;BASE&gt;/</code>, com o Excel, o relatório HTML e o JSON de mesmo nome.
            Ele abre na aba Resultado.
          </li>
        </ul>
      </InfoBox>

      {erro && <Notice kind="error">{erro}</Notice>}

      <section className="card stack">
        <div className="card-head" style={{ marginBottom: 0 }}>
          <h3>Base e parâmetros</h3>
          {config.iara_ativa && (
            <span
              className="status-tag tom-info"
              title="As chaves da IARA estão em config/.secrets.toml: por padrão, a análise usa a IARA GenAI (plataforma de LLM do Itaú)."
            >
              IARA ativa · ambiente {config.ambiente_iara}
            </span>
          )}
        </div>
        {bases.loading && <Loading what="bases" />}
        {bases.data && (
          <div className="form-grid">
            <div className="field" style={{ gridColumn: "1 / -1" }}>
              <Rotulo
                texto="Bases de propostas"
                info="Marque uma base com tudo ou várias bases separadas (ex.: uma por fornecedor ou por fase): elas são juntadas numa só análise. Bases em dados/ são suas; exemplos/ tem a base fictícia de demonstração."
              />
              <SeletorBases
                bases={bases.data.bases}
                selecionadas={selecionadas}
                onChange={setSelecionadas}
                onEnviar={(fs) => void enviar(fs)}
                enviando={enviando}
                desabilitado={rodando}
                aba={aba}
                onInfos={setInfos}
              />
              {selecionadas.length > 0 && infosSel.length > 0 && (
                <div className="resumo-bases small">
                  <b>
                    {selecionadas.length} base{selecionadas.length > 1 ? "s" : ""}
                  </b>{" "}
                  · {num(infosSel.reduce((n, i) => n + (i.registros ?? 0), 0))} registros · {fornecedoresSel.length} fornecedor
                  {fornecedoresSel.length === 1 ? "" : "es"} · {fasesSel.length} fase{fasesSel.length === 1 ? "" : "s"}
                  {precos === "nenhuma" && <span className="status-tag tom-atencao">sem preços: análise só técnica</span>}
                  {precos === "algumas" && (
                    <span className="status-tag tom-atencao" title="Os fornecedores sem preço entram na equivalência técnica, mas não na comparação de preços.">
                      preços em parte das bases
                    </span>
                  )}
                  {fornecedoresSel.length > 0 && fornecedoresSel.length < 2 && (
                    <span className="status-tag tom-critico" title="A comparação precisa de pelo menos 2 fornecedores (o esperado são 3).">
                      só 1 fornecedor
                    </span>
                  )}
                </div>
              )}
            </div>
            <label className="field">
              <Rotulo
                texto="Nome do resultado"
                info="Opcional. O resultado (pasta e arquivos) se chama BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME>. Vazio = nome da base ou, com várias bases, o início comum dos nomes dos arquivos."
              />
              <input className="input" value={nome} onChange={(e) => setNome(e.target.value)} placeholder="automático" disabled={rodando} />
              {nomeFinal && <span className="mono small muted" style={{ overflowWrap: "anywhere" }}>{nomeFinal}</span>}
            </label>
            <label className="field">
              <Rotulo texto="Aba da planilha" info="Aba onde está a base. Vazio usa a primeira. Com várias planilhas, vale para as que tiverem essa aba; nas demais, a primeira." />
              <select className="input" value={aba} onChange={(e) => setAba(e.target.value)} disabled={rodando || abas.length === 0}>
                <option value="">{abas.length ? "Primeira aba" : "— (CSV ou aba única)"}</option>
                {abas.map((a) => (
                  <option key={a}>{a}</option>
                ))}
              </select>
            </label>

            <label className="field">
              <Rotulo texto="Provedor" info="Quem executa o modelo. Dentro do Itaú, use a IARA (Bedrock/Azure pela plataforma do banco). Provedores sem chave em config/.secrets.toml aparecem como “sem chave”." />
              <select
                className="input"
                value={provedor}
                disabled={rodando || !!simulado}
                onChange={(e) => {
                  setProvedor(e.target.value);
                  const p = config.provedores.find((x) => x.nome === e.target.value);
                  if (p?.modelos.length) setModelo(p.modelos[0]);
                }}
              >
                {config.provedores.map((p) => (
                  <option key={p.nome} value={p.nome}>
                    {p.rotulo}
                    {p.credencial ? "" : " (sem chave)"}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <Rotulo texto="Modelo" info="Id do modelo no provedor. Para a análise, prefira os mais fortes (ex.: claude-opus-5-5): a equivalência técnica exige raciocínio e respostas longas." />
              <input className="input" list="modelos" value={modelo} onChange={(e) => setModelo(e.target.value)} disabled={rodando || !!simulado} />
              <datalist id="modelos">
                {prov?.modelos.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </label>
            <label className="field">
              <Rotulo texto="Esforço de raciocínio (effort)" info="Quanto o modelo pensa antes de responder. high é o padrão recomendado; medium responde mais rápido; xhigh/max para bases difíceis. Backends que não aceitam o parâmetro o ignoram." />
              <select className="input" value={effort} onChange={(e) => setEffort(e.target.value)} disabled={rodando || !!simulado}>
                <option value="">Padrão do modelo</option>
                {["low", "medium", "high", "xhigh", "max"].map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
            </label>
            <label className="field">
              <Rotulo texto="Chamadas simultâneas (máx.)" info="Limite de chamadas ao modelo ao mesmo tempo. Mais é mais rápido, mas pode estourar o limite de taxa da conta (erro 429). Na IARA, comece com 4." />
              <input
                className="input"
                type="number"
                min={1}
                max={32}
                value={maxParalelo}
                onChange={(e) => setMaxParalelo(Number(e.target.value) || 1)}
                disabled={rodando}
              />
            </label>
            <label className="field">
              <Rotulo texto="Dividir por disciplina acima de (registros)" info="Fases com mais registros que isso são analisadas em duas etapas: classificação por disciplina e depois uma chamada por disciplina, em paralelo. Valor menor deixa a execução mais rápida, mas equivalências entre disciplinas diferentes deixam de ser vistas." />
              <input
                className="input"
                type="number"
                min={1}
                value={paralelizarAcima}
                onChange={(e) => setParalelizarAcima(Number(e.target.value) || 1)}
                disabled={rodando}
              />
            </label>
            <label className="field">
              <Rotulo texto="Respostas simuladas (sem chamar o modelo)" info="Usa respostas prontas de um JSON em vez do modelo: serve para demonstração e testes, sem custo. Só vale para a base correspondente (ex.: exemplos/base_ficticia.csv)." />
              <select className="input" value={simulado} onChange={(e) => setSimulado(e.target.value)} disabled={rodando}>
                <option value="">Não — usar o modelo</option>
                {bases.data.simulados.map((s) => (
                  <option key={s.caminho} value={s.caminho}>
                    {s.caminho}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
        {prov && !prov.credencial && !simulado && (
          <Notice kind="error">
            Sem credencial para {prov.rotulo}: preencha {prov.variaveis.join(" ou ").toLowerCase()} em <code>config/.secrets.toml</code> e reinicie o
            painel.
          </Notice>
        )}
        <div className="row" style={{ justifyContent: "space-between" }}>
          <label className="check">
            <input type="checkbox" checked={refazer} onChange={(e) => setRefazer(e.target.checked)} disabled={rodando} />
            Ignorar checkpoints e chamar o modelo de novo (<code>--refazer</code>)
            <InfoTip label="Ignorar checkpoints">
              Normalmente, chamadas já feitas com o mesmo modelo, prompt e registros são reaproveitadas, sem custo. Marque para forçar uma análise nova
              (por exemplo, para comparar respostas). Os novos resultados substituem os checkpoints.
            </InfoTip>
          </label>
          <button
            className="btn btn-primary"
            onClick={iniciar}
            disabled={rodando || !selecionadas.length || (!simulado && !modelo.trim())}
            title={rodando ? "Já há uma execução em andamento" : "Inicia a análise em segundo plano; acompanhe o andamento abaixo"}
          >
            ▶ Executar Match Contextual
          </button>
        </div>
      </section>

      {ex && <AoVivo ex={ex} onInterromper={interromper} />}
    </>
  );
}
