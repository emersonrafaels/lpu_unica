import type { ReactElement } from "react";
import { api } from "../api";

type Tipo = "html" | "excel" | "abrir" | "json";

const ICONE_BAIXAR = (
  <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
    <path d="M8 2.5v8M4.5 7.5 8 11l3.5-3.5M3 13.5h10" />
  </svg>
);
const ICONE_ABRIR = (
  <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
    <path d="M9 3h4v4M13 3 7.5 8.5M11.5 9.5V13h-8.5V4.5H6.5" />
  </svg>
);

const ITENS: Record<Tipo, { rotulo: string; ext: string; icone: ReactElement; dica: string }> = {
  html: {
    rotulo: "HTML",
    ext: ".html",
    icone: ICONE_BAIXAR,
    dica: "Relatório em um único arquivo, com gráficos e tabelas, para enviar aos stakeholders. Abre em qualquer navegador, sem instalar nada.",
  },
  excel: {
    rotulo: "Excel",
    ext: ".xlsx",
    icone: ICONE_BAIXAR,
    dica: "Planilha com as 7 abas (Resumo Executivo, comparativo por fase, exclusivos, divergências, validação humana e rastreabilidade), com fórmulas e filtros.",
  },
  abrir: {
    rotulo: "Abrir",
    ext: ".html",
    icone: ICONE_ABRIR,
    dica: "Abre o relatório HTML em outra aba do navegador. Use Ctrl+P para salvar em PDF.",
  },
  json: {
    rotulo: "JSON",
    ext: ".json",
    icone: ICONE_BAIXAR,
    dica: "Dados completos da análise (grupos, rastreabilidade, alertas). Serve para regerar o Excel e o HTML ou integrar com outros sistemas.",
  },
};

/**
 * Botões de exportação de um resultado, sempre no mesmo estilo e na mesma ordem (HTML, Excel, Abrir, JSON).
 * Os arquivos baixados se chamam BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>.<ext>.
 *
 * @param id Pasta do resultado em saida/.
 * @param nome Nome padronizado do resultado (aparece na dica de cada botão).
 * @param tamanho "md" no cabeçalho do resultado; "sm" em listas e na execução ao vivo.
 */
export function Exportar({ id, nome, tamanho = "md" }: { id: string; nome?: string; tamanho?: "md" | "sm" }) {
  return (
    <div className={`export-group export-${tamanho}`} role="group" aria-label="Exportar resultado" onClick={(e) => e.stopPropagation()}>
      {(Object.keys(ITENS) as Tipo[]).map((tipo) => {
        const it = ITENS[tipo];
        const abrir = tipo === "abrir";
        const arquivo = nome ? `${nome}${it.ext}` : "";
        return (
          <a
            key={tipo}
            className="export-btn"
            href={api.arquivo(id, abrir ? "html" : tipo, !abrir)}
            target={abrir ? "_blank" : undefined}
            rel={abrir ? "noreferrer" : undefined}
            title={`${it.dica}${arquivo ? `\n\nArquivo: ${arquivo}` : ""}`}
            aria-label={abrir ? "Abrir relatório HTML em outra aba" : `Baixar ${it.rotulo}`}
          >
            {it.icone}
            {it.rotulo}
          </a>
        );
      })}
    </div>
  );
}
