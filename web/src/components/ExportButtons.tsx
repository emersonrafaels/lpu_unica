import type { ReactElement } from "react";
import { api } from "../api";

type Kind = "html" | "excel" | "open" | "json";

const ICON_DOWNLOAD = (
  <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
    <path d="M8 2.5v8M4.5 7.5 8 11l3.5-3.5M3 13.5h10" />
  </svg>
);
const ICON_OPEN = (
  <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
    <path d="M9 3h4v4M13 3 7.5 8.5M11.5 9.5V13h-8.5V4.5H6.5" />
  </svg>
);

const ITEMS: Record<Kind, { label: string; ext: string; icone: ReactElement; tip: string }> = {
  html: {
    label: "HTML",
    ext: ".html",
    icone: ICON_DOWNLOAD,
    tip: "Relatório em um único arquivo, com gráficos e tabelas, para enviar aos stakeholders. Abre em qualquer navegador, sem instalar nada.",
  },
  excel: {
    label: "Excel",
    ext: ".xlsx",
    icone: ICON_DOWNLOAD,
    tip: "Planilha com as 7 abas (Resumo Executivo, comparativo por fase, exclusivos, divergências, validação humana e rastreabilidade), com fórmulas e filtros.",
  },
  open: {
    label: "Abrir",
    ext: ".html",
    icone: ICON_OPEN,
    tip: "Abre o relatório HTML em outra aba do navegador. Use Ctrl+P para salvar em PDF.",
  },
  json: {
    label: "JSON",
    ext: ".json",
    icone: ICON_DOWNLOAD,
    tip: "Dados completos da análise (grupos, rastreabilidade, alertas). Serve para regerar o Excel e o HTML ou integrar com outros sistemas.",
  },
};

/**
 * Botões de exportação de um resultado, sempre no mesmo estilo e na mesma ordem (HTML, Excel, Abrir, JSON).
 * Os arquivos baixados se chamam BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>.<ext>.
 *
 * @param id Pasta do resultado em output/.
 * @param nome Nome padronizado do resultado (aparece na dica de cada botão).
 * @param tamanho "md" no cabeçalho do resultado; "sm" em listas e na execução ao vivo.
 */
export function ExportButtons({ id, name, size = "md" }: { id: string; name?: string; size?: "md" | "sm" }) {
  return (
    <div className={`export-group export-${size}`} role="group" aria-label="Exportar resultado" onClick={(e) => e.stopPropagation()}>
      {(Object.keys(ITEMS) as Kind[]).map((kind) => {
        const it = ITEMS[kind];
        const open = kind === "open";
        const file = name ? `${name}${it.ext}` : "";
        return (
          <a
            key={kind}
            className="export-btn"
            href={api.file(id, open ? "html" : kind, !open)}
            target={open ? "_blank" : undefined}
            rel={open ? "noreferrer" : undefined}
            title={`${it.tip}${file ? `\n\nArquivo: ${file}` : ""}`}
            aria-label={open ? "Abrir relatório HTML em outra aba" : `Baixar ${it.label}`}
          >
            {it.icone}
            {it.label}
          </a>
        );
      })}
    </div>
  );
}
