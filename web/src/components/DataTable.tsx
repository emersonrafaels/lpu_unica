import { Fragment, useMemo, useState, type ReactNode } from "react";
import { InfoTip } from "./ui";

/** Valor usado para ordenar e filtrar uma coluna. */
type CellValue = string | number | null | undefined;

/** Coluna da `DataTable`. */
export interface Column<T> {
  key: string;
  label: string;
  /** texto da dica (ⓘ) ao lado do título */
  info?: ReactNode;
  /** valor para ordenar e filtrar; sem ele, a coluna não ordena nem filtra */
  value?: (row: T) => CellValue;
  /**
   * Tipo de filtro: "text" (contém, sem diferenciar acento e caixa), "select" (lista dos
   * valores presentes) ou "min" (número mínimo). Padrão: "min" para números, "text" para o resto.
   */
  filter?: "text" | "select" | "min" | "none";
  render: (row: T) => ReactNode;
  className?: string;
}

type SortDir = "asc" | "desc";

/** Texto comparável: minúsculo e sem acentos. */
const fold = (v: CellValue) =>
  String(v ?? "")
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase();

const collator = new Intl.Collator("pt-BR", { numeric: true, sensitivity: "base" });

/** Compara dois valores de célula (vazios sempre por último). */
function compare(a: CellValue, b: CellValue): number {
  const emptyA = a === null || a === undefined || a === "";
  const emptyB = b === null || b === undefined || b === "";
  if (emptyA || emptyB) return emptyA === emptyB ? 0 : emptyA ? 1 : -1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  return collator.compare(String(a), String(b));
}

/**
 * Tabela com ordenação (clique no título: crescente → decrescente → original) e
 * filtro por coluna (texto, lista de valores ou mínimo numérico).
 *
 * @param rows Linhas já pré-filtradas pela página (busca e chips, se houver).
 * @param columns Colunas, com renderização, valor de ordenação/filtro e dica.
 * @param rowKey Chave estável de cada linha.
 * @param onRowClick Clique (e Enter) na linha; deixa a linha focável.
 * @param rowClassName Classe extra da linha (ex.: selecionada).
 * @param renderAfter Linha extra logo abaixo da linha (ex.: detalhe expandido).
 * @param empty Texto quando nada sobra depois dos filtros da página.
 */
export function DataTable<T>(props: {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string;
  onRowClick?: (row: T) => void;
  rowClassName?: (row: T) => string;
  renderAfter?: (row: T) => ReactNode;
  empty?: ReactNode;
  label?: string;
}) {
  const { rows, columns } = props;
  const [sort, setSort] = useState<{ key: string; dir: SortDir } | null>(null);
  const [filters, setFilters] = useState<Record<string, string>>({});
  const active = Object.values(filters).some((v) => v !== "");

  const kindOf = (c: Column<T>) => {
    if (!c.value || c.filter === "none") return "none";
    if (c.filter) return c.filter;
    const sample = rows.map(c.value).find((v) => v !== null && v !== undefined);
    return typeof sample === "number" ? "min" : "text";
  };

  const options = useMemo(() => {
    const out: Record<string, string[]> = {};
    for (const c of columns) {
      if (c.value && c.filter === "select") {
        const values = new Set(rows.map((r) => String(c.value!(r) ?? "")).filter(Boolean));
        out[c.key] = [...values].sort(collator.compare);
      }
    }
    return out;
  }, [rows, columns]);

  const visible = useMemo(() => {
    let out = rows.filter((row) =>
      columns.every((c) => {
        const wanted = filters[c.key];
        if (!wanted || !c.value) return true;
        const v = c.value(row);
        const kind = kindOf(c);
        if (kind === "select") return String(v ?? "") === wanted;
        if (kind === "min") {
          const min = Number(wanted.replace(",", "."));
          return Number.isNaN(min) || (typeof v === "number" && v >= min);
        }
        return fold(v).includes(fold(wanted));
      }),
    );
    if (sort) {
      const col = columns.find((c) => c.key === sort.key);
      if (col?.value) {
        const sign = sort.dir === "asc" ? 1 : -1;
        out = [...out].sort((a, b) => {
          const va = col.value!(a);
          const vb = col.value!(b);
          const emptyA = va === null || va === undefined || va === "";
          const emptyB = vb === null || vb === undefined || vb === "";
          if (emptyA || emptyB) return compare(va, vb); // vazios por último nos dois sentidos
          return sign * compare(va, vb);
        });
      }
    }
    return out;
  }, [rows, columns, filters, sort]);

  const cycleSort = (key: string) =>
    setSort((s) => (s?.key !== key ? { key, dir: "asc" } : s.dir === "asc" ? { key, dir: "desc" } : null));

  return (
    <div className="stack" style={{ gap: 8 }}>
      <div className="row small muted" style={{ minHeight: 26 }}>
        <span>
          {visible.length === rows.length ? `${rows.length} ${rows.length === 1 ? "linha" : "linhas"}` : `${visible.length} de ${rows.length} linhas`}
        </span>
        {(active || sort) && (
          <button
            className="btn btn-sm btn-ghost"
            onClick={() => {
              setFilters({});
              setSort(null);
            }}
          >
            ✕ Limpar filtros e ordenação
          </button>
        )}
      </div>
      <div className="table-wrap">
        <table aria-label={props.label}>
          <thead>
            <tr>
              {columns.map((c) => {
                const dir = sort?.key === c.key ? sort.dir : null;
                return (
                  <th
                    key={c.key}
                    className={c.className}
                    aria-sort={dir === "asc" ? "ascending" : dir === "desc" ? "descending" : undefined}
                  >
                    <span className="th-inner">
                      {c.value ? (
                        <button type="button" className="th-sort" onClick={() => cycleSort(c.key)} title="Ordenar">
                          {c.label}
                          <span className={`sort-mark${dir ? " on" : ""}`} aria-hidden>
                            {dir === "asc" ? "▲" : dir === "desc" ? "▼" : "↕"}
                          </span>
                        </button>
                      ) : (
                        c.label
                      )}
                      {c.info && <InfoTip label={c.label}>{c.info}</InfoTip>}
                    </span>
                  </th>
                );
              })}
            </tr>
            <tr className="filter-row">
              {columns.map((c) => {
                const kind = kindOf(c);
                const value = filters[c.key] ?? "";
                const set = (v: string) => setFilters((f) => ({ ...f, [c.key]: v }));
                return (
                  <th key={c.key}>
                    {kind === "select" && (
                      <select className="input" value={value} onChange={(e) => set(e.target.value)} aria-label={`Filtrar ${c.label}`}>
                        <option value="">Todos</option>
                        {options[c.key]?.map((o) => (
                          <option key={o} value={o}>
                            {o}
                          </option>
                        ))}
                      </select>
                    )}
                    {kind === "text" && (
                      <input
                        className="input"
                        value={value}
                        placeholder="Filtrar…"
                        onChange={(e) => set(e.target.value)}
                        aria-label={`Filtrar ${c.label}`}
                      />
                    )}
                    {kind === "min" && (
                      <input
                        className="input"
                        inputMode="decimal"
                        value={value}
                        placeholder="≥ mín."
                        onChange={(e) => set(e.target.value)}
                        aria-label={`Valor mínimo de ${c.label}`}
                      />
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {visible.map((row) => {
              const key = props.rowKey(row);
              const click = props.onRowClick;
              return (
                <Fragment key={key}>
                  <tr
                    className={`${click ? "clickable " : ""}${props.rowClassName?.(row) ?? ""}`.trim() || undefined}
                    onClick={click ? () => click(row) : undefined}
                    tabIndex={click ? 0 : undefined}
                    onKeyDown={click ? (e) => e.key === "Enter" && click(row) : undefined}
                  >
                    {columns.map((c) => (
                      <td key={c.key} className={c.className}>
                        {c.render(row)}
                      </td>
                    ))}
                  </tr>
                  {props.renderAfter?.(row)}
                </Fragment>
              );
            })}
            {visible.length === 0 && (
              <tr>
                <td colSpan={columns.length} className="empty">
                  {rows.length === 0 ? (props.empty ?? "Nada para mostrar.") : "Nenhuma linha com esses filtros."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
