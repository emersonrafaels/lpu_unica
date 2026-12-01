import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { bytes, dataHora, num } from "../format";
import type { ArquivoBase, InfoBase } from "../types";
import { InfoTip, Spinner } from "./ui";

/** Etiqueta "com preços" / "sem preços" de uma base. */
function TagPrecos({ tem }: { tem: boolean | undefined }) {
  if (tem === undefined) return null;
  return tem ? (
    <span className="status-tag tom-bom" title="Tem valor_unitario e/ou valor_total: a análise compara preços.">
      com preços
    </span>
  ) : (
    <span
      className="status-tag tom-atencao"
      title="Só quantidades (sem valor_unitario e valor_total): a análise é só técnica (equivalência, cobertura e escopo)."
    >
      sem preços
    </span>
  );
}

/**
 * Lista de bases com seleção múltipla, envio de vários arquivos e um resumo de cada base marcada (colunas reconhecidas,
 * fornecedores, fases e se tem preços). Várias bases (ex.: uma por fornecedor) são juntadas numa só análise.
 */
export function SeletorBases(props: {
  bases: ArquivoBase[];
  selecionadas: string[];
  onChange: (caminhos: string[]) => void;
  onEnviar: (arquivos: File[]) => void;
  enviando: boolean;
  desabilitado: boolean;
  aba: string;
  onInfos?: (infos: Record<string, InfoBase>) => void;
}) {
  const { bases, selecionadas, onChange, desabilitado } = props;
  const [infos, setInfos] = useState<Record<string, InfoBase>>({});
  const [sobre, setSobre] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  // Resumo de cada base marcada (lido uma vez por base e aba).
  useEffect(() => {
    let vivo = true;
    for (const c of selecionadas) {
      const chave = `${c}|${props.aba}`;
      if (infos[chave]) continue;
      api
        .info(c, props.aba || null)
        .then((i) => vivo && setInfos((x) => ({ ...x, [chave]: i })))
        .catch((e) => vivo && setInfos((x) => ({ ...x, [chave]: { erro: String(e) } })));
    }
    return () => {
      vivo = false;
    };
  }, [selecionadas.join("|"), props.aba]);

  const infoDe = (c: string) => infos[`${c}|${props.aba}`];
  useEffect(() => {
    props.onInfos?.(Object.fromEntries(selecionadas.map((c) => [c, infoDe(c)]).filter(([, i]) => i)));
  }, [infos, selecionadas.join("|"), props.aba]);

  const alternar = (c: string) => onChange(selecionadas.includes(c) ? selecionadas.filter((x) => x !== c) : [...selecionadas, c]);
  const pastas = [...new Set(bases.map((b) => b.pasta))];
  const arquivos = (lista: FileList | null) => {
    const fs = Array.from(lista ?? []);
    if (fs.length) props.onEnviar(fs);
  };

  return (
    <div className="seletor-bases">
      <div className="seletor-lista" role="group" aria-label="Bases de propostas">
        {bases.length === 0 && <p className="muted small" style={{ padding: 12 }}>Nenhuma base em dados/ — envie ao lado.</p>}
        {pastas.map((pasta) => (
          <div key={pasta}>
            <div className="seletor-pasta">
              <span>{pasta}/</span>
              {bases.filter((b) => b.pasta === pasta).length > 1 && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={desabilitado}
                  onClick={() => onChange([...new Set([...selecionadas, ...bases.filter((b) => b.pasta === pasta).map((b) => b.caminho)])])}
                  title={`Marca todas as bases de ${pasta}/ (serão analisadas juntas)`}
                >
                  marcar todas
                </button>
              )}
            </div>
            {bases
              .filter((b) => b.pasta === pasta)
              .map((b) => {
                const marcada = selecionadas.includes(b.caminho);
                const info = marcada ? infoDe(b.caminho) : undefined;
                return (
                  <label key={b.caminho} className={`seletor-item${marcada ? " marcada" : ""}`}>
                    <input type="checkbox" checked={marcada} disabled={desabilitado} onChange={() => alternar(b.caminho)} />
                    <div style={{ minWidth: 0 }}>
                      <div className="row" style={{ gap: 6 }}>
                        <b className="small">{b.nome}</b>
                        <span className="muted small">
                          {bytes(b.tamanho)} · {dataHora(b.modificado)}
                        </span>
                        {info && !info.erro && <TagPrecos tem={info.tem_precos} />}
                        {marcada && !info && <Spinner />}
                      </div>
                      {info?.erro && <div className="small" style={{ color: "var(--critical)" }}>{info.erro}</div>}
                      {info && !info.erro && (
                        <div className="small muted">
                          {num(info.registros)} registros · {info.fornecedores?.length} fornecedor{info.fornecedores?.length === 1 ? "" : "es"} (
                          {info.fornecedores?.join(", ")}) · {info.fases?.join(", ")}
                          {info.fornecedor_pelo_arquivo && (
                            <span style={{ color: "var(--warning)" }} title="A base não tem a coluna fornecedor: o nome do arquivo é usado como fornecedor.">
                              {" "}
                              · fornecedor = nome do arquivo
                            </span>
                          )}
                          {info.fase_unica && (
                            <span style={{ color: "var(--warning)" }} title="A base não tem a coluna fase: todos os registros ficam em “Fase única”.">
                              {" "}
                              · sem coluna fase
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  </label>
                );
              })}
          </div>
        ))}
      </div>
      <div
        className={`dropzone${sobre ? " sobre" : ""}`}
        role="button"
        tabIndex={0}
        aria-disabled={desabilitado}
        onClick={() => !desabilitado && input.current?.click()}
        onKeyDown={(e) => e.key === "Enter" && !desabilitado && input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setSobre(true);
        }}
        onDragLeave={() => setSobre(false)}
        onDrop={(e) => {
          e.preventDefault();
          setSobre(false);
          if (!desabilitado) arquivos(e.dataTransfer.files);
        }}
        title="Os arquivos são salvos em dados/ e ficam marcados. Um arquivo com o mesmo nome é substituído."
      >
        {props.enviando ? (
          <>
            <Spinner /> Enviando…
          </>
        ) : (
          <>
            <b>⬆ Enviar bases</b>
            <span>
              Arraste ou clique. Uma base com tudo ou várias separadas (ex.: uma por fornecedor). <code>.xlsx</code>, <code>.xlsm</code> ou{" "}
              <code>.csv</code>, com ou sem preços.
            </span>
          </>
        )}
        <input
          ref={input}
          type="file"
          accept=".xlsx,.xlsm,.csv"
          multiple
          hidden
          onChange={(e) => {
            arquivos(e.target.files);
            e.target.value = "";
          }}
        />
        <InfoTip label="Formatos aceitos">
          Com preços: id;fornecedor;fase;id_item;descricao;especificacoes_do_edital;unidade_medida;qtd;valor_unitario;valor_total. Sem preços: as mesmas
          colunas até qtd. Bases separadas sem a coluna fornecedor usam o nome do arquivo como fornecedor.
        </InfoTip>
      </div>
    </div>
  );
}
