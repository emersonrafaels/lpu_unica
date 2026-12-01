import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { bytes, dateTime, num } from "../format";
import type { InputFile, InfoBase } from "../types";
import { InfoTip, Spinner } from "./ui";

/** Etiqueta "com preços" / "sem preços" de uma base. */
function PriceTag({ has }: { has: boolean | undefined }) {
  if (has === undefined) return null;
  return has ? (
    <span className="status-tag tone-good" title="Tem valor_unitario e/ou valor_total: a análise compara preços.">
      com preços
    </span>
  ) : (
    <span
      className="status-tag tone-warning"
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
export function InputSelector(props: {
  bases: InputFile[];
  selected: string[];
  onChange: (paths: string[]) => void;
  onUpload: (files: File[]) => void;
  uploading: boolean;
  disabled: boolean;
  sheet: string;
  onInfos?: (infos: Record<string, InfoBase>) => void;
}) {
  const { bases, selected, onChange, disabled } = props;
  const [infos, setInfos] = useState<Record<string, InfoBase>>({});
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  // Resumo de cada base marcada (lido uma vez por base e aba).
  useEffect(() => {
    let alive = true;
    for (const c of selected) {
      const key = `${c}|${props.sheet}`;
      if (infos[key]) continue;
      api
        .info(c, props.sheet || null)
        .then((i) => alive && setInfos((x) => ({ ...x, [key]: i })))
        .catch((e) => alive && setInfos((x) => ({ ...x, [key]: { error: String(e) } })));
    }
    return () => {
      alive = false;
    };
  }, [selected.join("|"), props.sheet]);

  const infoOf = (c: string) => infos[`${c}|${props.sheet}`];
  useEffect(() => {
    props.onInfos?.(Object.fromEntries(selected.map((c) => [c, infoOf(c)]).filter(([, i]) => i)));
  }, [infos, selected.join("|"), props.sheet]);

  const toggle = (c: string) => onChange(selected.includes(c) ? selected.filter((x) => x !== c) : [...selected, c]);
  const folders = [...new Set(bases.map((b) => b.folder))];
  const files = (resultsList: FileList | null) => {
    const fs = Array.from(resultsList ?? []);
    if (fs.length) props.onUpload(fs);
  };

  return (
    <div className="input-selector">
      <div className="input-list" role="group" aria-label="Bases de propostas">
        {bases.length === 0 && <p className="muted small" style={{ padding: 12 }}>Nenhuma base em data/ — envie ao lado.</p>}
        {folders.map((folder) => (
          <div key={folder}>
            <div className="input-folder">
              <span>{folder}/</span>
              {bases.filter((b) => b.folder === folder).length > 1 && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={disabled}
                  onClick={() => onChange([...new Set([...selected, ...bases.filter((b) => b.folder === folder).map((b) => b.path)])])}
                  title={`Marca todas as bases de ${folder}/ (serão analisadas juntas)`}
                >
                  marcar todas
                </button>
              )}
            </div>
            {bases
              .filter((b) => b.folder === folder)
              .map((b) => {
                const checkedItem = selected.includes(b.path);
                const info = checkedItem ? infoOf(b.path) : undefined;
                return (
                  <label key={b.path} className={`input-item${checkedItem ? " checked" : ""}`}>
                    <input type="checkbox" checked={checkedItem} disabled={disabled} onChange={() => toggle(b.path)} />
                    <div style={{ minWidth: 0 }}>
                      <div className="row" style={{ gap: 6 }}>
                        <b className="small">{b.name}</b>
                        <span className="muted small">
                          {bytes(b.size)} · {dateTime(b.modified)}
                        </span>
                        {info && !info.error && <PriceTag has={info.has_prices} />}
                        {checkedItem && !info && <Spinner />}
                      </div>
                      {info?.error && <div className="small" style={{ color: "var(--critical)" }}>{info.error}</div>}
                      {info && !info.error && (
                        <div className="small muted">
                          {num(info.records)} registros · {info.suppliers?.length} fornecedor{info.suppliers?.length === 1 ? "" : "es"} (
                          {info.suppliers?.join(", ")}) · {info.phases?.join(", ")}
                          {info.supplier_from_file && (
                            <span style={{ color: "var(--warning)" }} title="A base não tem a coluna fornecedor: o nome do arquivo é usado como fornecedor.">
                              {" "}
                              · fornecedor = nome do arquivo
                            </span>
                          )}
                          {info.single_phase && (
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
        className={`dropzone${over ? " over" : ""}`}
        role="button"
        tabIndex={0}
        aria-disabled={disabled}
        onClick={() => !disabled && input.current?.click()}
        onKeyDown={(e) => e.key === "Enter" && !disabled && input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          if (!disabled) files(e.dataTransfer.files);
        }}
        title="Os arquivos são salvos em data/ e ficam marcados. Um arquivo com o mesmo nome é substituído."
      >
        {props.uploading ? (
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
            files(e.target.files);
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
