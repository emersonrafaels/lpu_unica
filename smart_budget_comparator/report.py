"""Relatório HTML do resultado (arquivo único, sem dependências externas) para enviar aos stakeholders.

Gerado junto com o Excel em toda execução (output/BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>/<mesmo nome>.html) e exportável pelo painel web.
"""

from __future__ import annotations

import base64
import json
from html import escape
from pathlib import Path
from typing import Any

from .metrics import EQUIVALENCE_CLASSES, COVERAGE_CLASSES, summary
from .naming import analysis_name
from .schemas import ConsolidatedAnalysis

LOGO = Path(__file__).resolve().parent / "assets" / "itau.png"

LABELS = {
    "EQUIVALENTE": "Equivalente", "EQUIVALENCIA_COMPOSTA": "Equivalência composta", "PARCIALMENTE_EQUIVALENTE": "Parcialmente equivalente",
    "POSSIVEL_EQUIVALENCIA": "Possível equivalência", "NAO_EQUIVALENTE": "Não equivalente",
    "PRESENTE_NOS_TRES": "Presente em todos", "PRESENTE_EM_DOIS": "Presente em dois", "EXCLUSIVO_DE_UM": "Exclusivo de um",
    "COBERTURA_INDETERMINADA": "Cobertura indeterminada",
    "COMPARAVEL_DIRETAMENTE": "Comparável diretamente", "COMPARAVEL_POR_COMPOSICAO": "Comparável por composição",
    "COMPARAVEL_APOS_CONVERSAO": "Comparável após conversão", "COMPARAVEL_COM_RESSALVAS": "Comparável com ressalvas", "NAO_COMPARAVEL": "Não comparável",
    "PRECO_UNITARIO": "Preço unitário", "VALOR_TOTAL": "Valor total", "NAO_COMPARADO": "Não comparado",
}
# verde = equivalente/presente em todos; âmbar = parcial/indeterminado; vermelho = exclusivo; cinza = não equivalente
TONE = {
    "EQUIVALENTE": "good", "EQUIVALENCIA_COMPOSTA": "good", "PARCIALMENTE_EQUIVALENTE": "warning", "POSSIVEL_EQUIVALENCIA": "warning",
    "NAO_EQUIVALENTE": "neutral", "PRESENTE_NOS_TRES": "good", "PRESENTE_EM_DOIS": "warning", "COBERTURA_INDETERMINADA": "warning",
    "EXCLUSIVO_DE_UM": "critical",
}
SUPPLIER_COLORS = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)"]


def _e(v: Any) -> str:
    return escape("" if v is None else str(v))


def _money(v: float | None) -> str:
    if v is None:
        return "—"
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'−' if v < 0 else ''}R$ {s}"


def _num(v: float | None, digits: int = 0) -> str:
    if v is None:
        return "—"
    return f"{v:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(v: float | None) -> str:
    return "—" if v is None else _num(v * 100, 1) + "%"


def _tag(code: str) -> str:
    return f'<span class="tag {TONE.get(code, "neutral")}">{_e(LABELS.get(code, code))}</span>'


def _table(header: list[str], rows: list[list[str]], num: set[int] = frozenset(), empty: str = "Nada a mostrar.", with_filter: bool = False) -> str:
    if not rows:
        return f'<p class="empty">{_e(empty)}</p>'
    th = "".join(f'<th class="{"num" if i in num else ""}">{_e(c)}</th>' for i, c in enumerate(header))
    trs = "".join("<tr>" + "".join(f'<td class="{"num" if i in num else ""}">{c}</td>' for i, c in enumerate(l)) + "</tr>" for l in rows)
    busca = '<input class="filter-input" type="search" placeholder="Filtrar esta tabela…" aria-label="Filtrar tabela">' if with_filter else ""
    return f'{busca}<div class="table-wrap"><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>'


def _bars(entries: list[tuple[str, float | None, str]], fmt=_money) -> str:
    """Barras horizontais (rótulo, valor, cor) com o valor escrito ao lado."""
    max_value = max((v or 0 for _, v, _ in entries), default=0) or 1
    rows = "".join(
        f'<div class="bar"><span class="label">{_e(r)}</span><span class="track"><span class="fill" style="width:{(v or 0) / max_value * 100:.1f}%;background:{c}"></span></span>'
        f'<span class="value">{fmt(v)}</span></div>' for r, v, c in entries)
    return f'<div class="bars">{rows}</div>'


def _stacked(counts: dict[str, int], order: list[str]) -> str:
    total = sum(counts.values()) or 1
    parts = "".join(f'<span class="seg {TONE.get(k, "neutral")}" style="width:{counts.get(k, 0) / total * 100:.2f}%" title="{_e(LABELS.get(k, k))}: {counts.get(k, 0)}"></span>'
                     for k in order if counts.get(k))
    legend = "".join(f'<span class="leg"><span class="dot {TONE.get(k, "neutral")}"></span>{_e(LABELS.get(k, k))} <b>{counts.get(k, 0)}</b></span>'
                      for k in order if counts.get(k))
    return f'<div class="stacked">{parts}</div><div class="legend">{legend}</div>'


def _kpi(label: str, value: str, sub: str = "") -> str:
    return f'<div class="kpi"><div class="kpi-label">{_e(label)}</div><div class="kpi-value">{value}</div>' + (f'<div class="kpi-sub">{sub}</div>' if sub else "") + "</div>"


def build_html(analysis: ConsolidatedAnalysis, title: str = "Comparativo de propostas") -> str:
    r = summary(analysis)
    g = r["overall"]
    color = {f: SUPPLIER_COLORS[i % len(SUPPLIER_COLORS)] for i, f in enumerate(analysis.suppliers)}
    logo = f'<img src="data:image/png;base64,{base64.b64encode(LOGO.read_bytes()).decode()}" alt="Itaú" width="40" height="40">' if LOGO.exists() else ""

    sections: list[str] = []
    no_price = [f["supplier"] for pf in r["per_phase"] for f in pf["suppliers"] if not f["has_prices"]]
    notice = ""
    if not r["has_prices"]:
        notice = ('<div class="notice"><b>Base sem preços: análise só técnica.</b> As bases trazem quantidades, mas não valor unitário nem valor '
                 "total. O relatório mostra equivalência, cobertura e diferenças de escopo entre os fornecedores; menor preço, oportunidades "
                 "e conciliação de valores não se aplicam.</div>")
    elif no_price:
        notice = (f'<div class="notice"><b>Fornecedor(es) sem preços:</b> {_e(", ".join(dict.fromkeys(no_price)))}. Eles entram na '
                 "equivalência técnica, mas não na comparação de preços.</div>")
    if len(r["source_files"]) > 1:
        notice += (f'<div class="notice info"><b>{len(r["source_files"])} bases analisadas juntas:</b> '
                  f'{_e(", ".join(r["source_files"]))}. A aba Rastreabilidade do Excel indica o arquivo de origem de cada registro.</div>')
    sections.append('<section id="overview"><h2>Visão geral</h2>' + notice + '<div class="kpis">' + "".join([
        _kpi("Registros analisados", _num(g["records"]), f'{_num(g["grouped_records"])} em grupos comparativos'),
        _kpi("Grupos comparativos", _num(g["groups"]), f'{_num(g["compared_groups"])} com preço comparado'),
        _kpi("Equivalentes", _num(g["equivalent"]), f'{_num(g["present_in_all"])} presentes em todos os fornecedores'),
        _kpi("Itens exclusivos", _num(g["exclusives"]), "localizados em um só fornecedor"),
        _kpi("Validação humana", _num(g["human_review"]), f'{_num(g["alerts"])} alertas de conciliação'),
        _kpi("Excedente sobre o menor preço", _money(g["total_excess"]), "soma dos itens comparáveis acima do menor preço")
        if r["has_prices"] else _kpi("Excedente sobre o menor preço", "—", "base sem preços"),
    ]) + "</div></section>")

    for pf in r["per_phase"]:
        fid = "phase-" + "".join(ch if ch.isalnum() else "-" for ch in pf["phase"].lower())
        sups = pf["suppliers"]
        lowest = min((f for f in sups if f["analyzed_value"] and f["has_prices"]), key=lambda f: f["analyzed_value"], default=None)
        sp = '<span class="muted">sem preços</span>'
        rows = [[
            f'<span class="dot" style="background:{color[f["supplier"]]}"></span>{_e(f["supplier"])}' + (' <span class="tag good">menor valor</span>' if lowest and f is lowest else ""),
            _money(f["analyzed_value"]) if f["has_prices"] else sp, _money(f["declared_total"]) if f["has_prices"] else sp,
            f'<span class="{"alerta" if f["declared_diff"] else ""}">{_money(f["declared_diff"])}</span>' if f["has_prices"] else sp,
            _num(f["groups_present"]), _num(f["exclusives"]), _pct(f["comparable_pct"]) if f["has_prices"] else sp, _num(f["lowest_price_count"]),
            _money(f["excess_over_lowest"]) if f["has_prices"] else sp,
        ] for f in sups]
        if r["has_prices"]:
            chart = ('<h3>Valor das propostas (itens analisados)</h3>'
                       + _bars([(f["supplier"], f["analyzed_value"] if f["has_prices"] else None, color[f["supplier"]]) for f in sups]))
        else:
            chart = ('<h3>Itens comparados por fornecedor</h3>'
                       + _bars([(f["supplier"], f["grouped_records"], color[f["supplier"]]) for f in sups], fmt=lambda v: _num(v)))
        sections.append(
            f'<section id="{fid}"><h2>{_e(pf["phase"])}</h2>'
            f'<p class="sub">{_num(pf["groups"])} grupos comparativos · {_num(pf["compared_groups"])} com preço comparado · '
            f'score médio {_num(pf["avg_score"], 1)} · {_num(pf["human_review"])} para validação humana · {_num(pf["alerts"])} alertas</p>'
            '<div class="two-col"><div class="card">' + chart
            + '</div><div class="card"><h3>Equivalência técnica dos grupos</h3>' + _stacked(pf["per_equivalence"], EQUIVALENCE_CLASSES)
            + '<h3 style="margin-top:18px">Cobertura entre fornecedores</h3>' + _stacked(pf["per_coverage"], COVERAGE_CLASSES) + "</div></div>"
            + '<div class="card"><h3>Indicadores por fornecedor</h3>'
            + _table(["Fornecedor", "Valor analisado", "Total declarado", "Analisado − declarado", "Grupos presentes", "Exclusivos",
                       "% comparável", "Vezes com menor preço", "Excedente sobre o menor preço"], rows, num=set(range(1, 9)))
            + "</div></section>")

    ops = r["opportunities"][:15]
    sections.append('<section id="opportunities"><h2>Maiores oportunidades de negociação</h2>'
                  '<p class="sub">Quanto cada fornecedor cobra acima do menor preço comparável do mesmo grupo (preço × quantidade do próprio fornecedor). '
                  'Só entram grupos equivalentes com a mesma base de comparação.</p><div class="card">' + _table(
                      ["Fase", "Grupo", "Serviço", "Fornecedor", "Base", "Preço do fornecedor", "Menor preço", "Fornecedor com menor preço", "Diferença", "Excedente"],
                      [[_e(o["phase"]), f'<span class="mono">{_e(o["group_id"])}</span>', _e(o["description"]), _e(o["supplier"]), _e(LABELS.get(o["base"], o["base"])),
                        _money(o["supplier_price"]), _money(o["lowest_price"]), _e(o["lowest_price_supplier"]), _pct(o["diff_pct"]),
                        f'<b>{_money(o["excess"])}</b>'] for o in ops], num={5, 6, 8, 9}, empty="Nenhum grupo comparável com diferença de preço.")
                  + "</div></section>")

    sections.append('<section id="divergences"><h2>Maiores diferenças de preço entre fornecedores</h2><div class="card">' + _table(
        ["Fase", "Grupo", "Serviço", "Classificação", "Base", "Menor preço", "Fornecedor com menor preço", "Maior × menor"],
        [[_e(d["phase"]), f'<span class="mono">{_e(d["group_id"])}</span>', _e(d["description"]), _tag(d["classification"]), _e(LABELS.get(d["base"], d["base"])),
          _money(d["lowest_price"]), _e(d["lowest_price_supplier"]), f'<b>{_pct(d["diff_pct"])}</b>'] for d in r["largest_differences"]],
        num={5, 7}, empty="Sem grupos com preço comparado.") + "</div></section>")

    excl = sorted(r["exclusives"], key=lambda x: -(x["total_price"] or 0))
    sections.append('<section id="exclusives"><h2>Itens exclusivos</h2><p class="sub">Itens localizados em apenas um fornecedor. '
                  'Não significa omissão: o serviço pode estar incorporado em outro item, agrupado ou fora do escopo (veja a hipótese).</p><div class="card">'
                  + _table(["Fase", "Fornecedor", "Item", "Descrição original", "Qtd", "Un", "Valor total", "Cobertura", "Hipótese para a ausência"],
                            [[_e(x["phase"]), _e(x["supplier"]), f'<span class="mono">{_e(x["item_id"])}</span>', _e(x["description"]), _num(x["qty"], 2),
                              _e(x["unit"]), _money(x["total_price"]), _tag(x["coverage"]), _e(x["rationale"] or "—")] for x in excl],
                            num={4, 6}, empty="Nenhum item exclusivo.", with_filter=len(excl) > 15) + "</div></section>")

    sections.append('<section id="review"><h2>Pontos para validação humana</h2><div class="card">' + _table(
        ["Fase", "Grupo", "Serviço", "Classificação", "Comparability", "Score", "Motivos"],
        [[_e(v["phase"]), f'<span class="mono">{_e(v["group_id"])}</span>', _e(v["description"]), _tag(v["classification"]),
          _e(LABELS.get(v["comparability"], v["comparability"])), _num(v["score"]), "<br>".join(_e(m) for m in v["reasons"]) or "—"] for v in r["human_review"]],
        num={5}, empty="Nenhum grupo exige validação humana.", with_filter=len(r["human_review"]) > 15) + "</div>"
        + '<h3>Alertas de conciliação</h3><div class="card">' + _table(
            ["Fase", "Fornecedor", "Tipo", "Descrição", "Registros"],
            [[_e(a["phase"]), _e(a["supplier"] or "—"), f'<span class="mono">{_e(a["kind"])}</span>', _e(a["description"]), _e(", ".join(a["record_ids"]))]
             for a in r["alerts"]], empty="Nenhum alerta.") + "</div></section>")

    scope = [(f, d) for f, ds in r["model_scope_divergences"].items() for d in ds]
    if scope:
        sections.append('<section id="scope"><h2>Principais divergências de escopo</h2><div class="card"><ul>'
                      + "".join(f"<li><b>{_e(f)}:</b> {_e(d)}</li>" for f, d in scope) + "</ul></div></section>")

    detail_sections = []
    for phase in analysis.phases:
        rows = []
        for gr in (x for x in analysis.groups if x.phase == phase):
            values_list = []
            for supplier in analysis.suppliers:
                fn = next((x for x in gr.suppliers if x.supplier_name == supplier), None)
                if fn is None or fn.coverage_status != "PRESENTE":
                    values_list.append('<span class="muted">não localizado</span>')
                else:
                    v = fn.unit_prices[0] if gr.comparison_basis == "PRECO_UNITARIO" and fn.unit_prices else fn.composition_total
                    highlight = gr.lowest_price_supplier == supplier
                    values_list.append(f'<span class="{"lowest" if highlight else ""}">{_money(v)}</span>')
            rows.append([f'<span class="mono">{_e(gr.comparison_group_id)}</span>', _e(gr.discipline), _e(gr.standard_description), _tag(gr.equivalence_class),
                           _tag(gr.coverage_class), _e(LABELS.get(gr.comparison_basis, gr.comparison_basis)), *values_list,
                           _pct(gr.max_min_diff_pct), _num(gr.confidence_score)])
        n = len(analysis.suppliers)
        detail_sections.append(f'<details><summary>{_e(phase)} · {len(rows)} grupos</summary>' + _table(
            ["Grupo", "Disciplina", "Serviço", "Equivalência", "Cobertura", "Base", *analysis.suppliers, "Maior × menor", "Score"], rows,
            num=set(range(6, 8 + n)), with_filter=True) + "</details>")
    sections.append('<section id="detail"><h2>Todos os grupos comparativos</h2><p class="sub">Valores pela base de comparação do grupo '
                  '(preço unitário ou valor total da composição); o menor preço aparece em destaque. O detalhamento por item está no Excel.</p>'
                  + "".join(detail_sections) + "</section>")

    sections.append('<section id="limitations"><h2>Limitações da análise</h2><ul class="limits">' + "".join(f"<li>{_e(x)}</li>" for x in r["limitations"]) + "</ul></section>")

    nav = "".join(f'<a href="#{i}">{_e(t)}</a>' for i, t in [("overview", "Visão geral")] + [
        ("phase-" + "".join(ch if ch.isalnum() else "-" for ch in f.lower()), f) for f in analysis.phases] + [
        ("opportunities", "Oportunidades"), ("divergences", "Diferenças de preço"), ("exclusives", "Exclusivos"), ("review", "Validação"),
        ("detail", "Todos os grupos")])
    meta = json.dumps({"base": analysis.source_input, "generated_at": analysis.generated_at}, ensure_ascii=False)
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(analysis_name(analysis))}</title>
<meta name="comparador-inteligente" content='{_e(meta)}'>
<style>{CSS}</style>
</head>
<body>
<header class="top"><div class="top-inner">{logo}<div><div class="brand">Comparador Inteligente de Orçamentos · Match Contextual</div>
<h1>{_e(title)}</h1><p class="meta"><b class="mono">{_e(analysis_name(analysis))}</b> · base: <b>{_e(analysis.source_input)}</b> · fornecedores: {_e(", ".join(analysis.suppliers))} ·
gerado em {_e(analysis.generated_at.replace("T", " "))} · modelo: {_e(analysis.model)}</p></div></div>
<nav>{nav}</nav></header>
<main>{"".join(sections)}</main>
<footer>Comparador Inteligente de Orçamentos · Match Contextual — a equivalência técnica é proposta por modelo de linguagem; preços e quantidades vêm da base original.
Os pontos marcados para validação humana devem ser confirmados antes de qualquer decisão.</footer>
<script>{JS}</script>
</body>
</html>"""


def save_html(analysis: ConsolidatedAnalysis, path: Path) -> Path:
    path.write_text(build_html(analysis), encoding="utf-8")
    return path


CSS = """
:root{--bg:#eef2f6;--sf:#fff;--sf2:#f5f7fa;--bd:#d5dde7;--tx:#12233f;--tx2:#3b4a60;--mu:#5e6b7e;--ac:#2450b8;--ac-s:#e3eafa;
--good:#23784f;--good-s:#e3f2ea;--at:#a66d07;--at-s:#fdf1dc;--cr:#b42a1f;--cr-s:#fbefed;--ne:#9aa5b5;--ne-s:#eef1f5;
--s1:#2450b8;--s2:#d9692e;--s3:#1b9a6c;--s4:#8a4fc4;--s5:#c23a6e;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#0d1626;--sf:#14203a;--sf2:#18264a;--bd:#2a3a5c;--tx:#e6ecf6;--tx2:#c2cde0;--mu:#94a2ba;--ac:#7d9be0;
--ac-s:#1d2f5c;--good:#5cc495;--good-s:#173a2c;--at:#e0a842;--at-s:#3d2f12;--cr:#ef7a6e;--cr-s:#45201c;--ne:#7c8aa2;--ne-s:#222f4a;
--s1:#7d9be0;--s2:#f0955e;--s3:#4cc79a;--s4:#b48ae6;--s5:#ef7aa6;color-scheme:dark}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.5 "Segoe UI",system-ui,-apple-system,sans-serif}
.top{background:var(--sf);border-bottom:1px solid var(--bd);position:sticky;top:0;z-index:2}
.top-inner{max-width:1280px;margin:0 auto;padding:14px 20px 8px;display:flex;gap:14px;align-items:center}
.top img{border-radius:8px}.brand{font-size:12px;color:var(--ac);font-weight:600;letter-spacing:.02em}
h1{font-size:20px;margin:0}.meta{margin:2px 0 0;color:var(--mu);font-size:12.5px}
nav{max-width:1280px;margin:0 auto;padding:0 20px 8px;display:flex;gap:4px;flex-wrap:wrap}
nav a{font-size:12.5px;color:var(--tx2);text-decoration:none;padding:3px 10px;border-radius:999px;border:1px solid var(--bd)}
nav a:hover{background:var(--ac-s);color:var(--ac)}
main{max-width:1280px;margin:0 auto;padding:8px 20px 40px}section{margin-top:28px;scroll-margin-top:120px}
h2{font-size:18px;margin:0 0 4px}h3{font-size:14px;margin:0 0 10px;color:var(--tx2)}.sub{color:var(--mu);margin:0 0 12px}
.card{background:var(--sf);border:1px solid var(--bd);border-radius:12px;padding:16px;margin-bottom:14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin-top:10px}
.kpi{background:var(--sf);border:1px solid var(--bd);border-radius:12px;padding:14px}.kpi-label{font-size:12px;color:var(--mu)}
.kpi-value{font-size:24px;font-weight:650;margin:2px 0;font-variant-numeric:tabular-nums}.kpi-sub{font-size:12px;color:var(--mu)}
.two-col{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px}
.bars{display:grid;gap:10px}.bar{display:grid;grid-template-columns:minmax(90px,180px) 1fr auto;gap:10px;align-items:center}
.label{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.track{height:14px;background:var(--sf2);border-radius:4px;overflow:hidden}
.fill{display:block;height:100%;border-radius:4px}.value{font-variant-numeric:tabular-nums;font-size:13px;font-weight:600}
.stacked{display:flex;height:16px;border-radius:4px;overflow:hidden;background:var(--sf2);gap:2px}.seg{display:block;height:100%}
.legend{display:flex;flex-wrap:wrap;gap:4px 14px;margin-top:8px;font-size:12.5px;color:var(--tx2)}.leg{display:inline-flex;align-items:center;gap:6px}
.dot{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.good{background:var(--good)}.warning{background:var(--at)}.critical{background:var(--cr)}.neutral{background:var(--ne)}
.tag{display:inline-block;font-size:11.5px;padding:1px 8px;border-radius:999px;white-space:nowrap;font-weight:550}
.tag.bom{background:var(--good-s);color:var(--good)}.tag.atencao{background:var(--at-s);color:var(--at)}.tag.critico{background:var(--cr-s);color:var(--cr)}
.tag.neutro{background:var(--ne-s);color:var(--mu)}
.table-wrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;font-weight:600;color:var(--mu);font-size:12px;border-bottom:1px solid var(--bd);padding:7px 8px;white-space:nowrap;background:var(--sf2)}
td{border-bottom:1px solid var(--bd);padding:7px 8px;vertical-align:top}td:first-child,td .mono{white-space:nowrap}.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:12px}.muted{color:var(--mu);font-size:12px}
.notice{border:1px solid var(--at);background:var(--at-s);border-radius:12px;padding:12px 16px;margin:10px 0;color:var(--tx)}
.notice.info{border-color:var(--ac);background:var(--ac-s)}
.lowest{color:var(--good);font-weight:650}.alert{color:var(--cr);font-weight:600}.empty{color:var(--mu);margin:0}
details{background:var(--sf);border:1px solid var(--bd);border-radius:12px;padding:12px 16px;margin-bottom:10px}
summary{cursor:pointer;font-weight:600}details[open] summary{margin-bottom:10px}
.filter-input{width:100%;max-width:340px;padding:6px 10px;border:1px solid var(--bd);border-radius:8px;background:var(--sf);color:var(--tx);margin-bottom:8px}
.limits{color:var(--tx2)}footer{max-width:1280px;margin:0 auto;padding:16px 20px 40px;color:var(--mu);font-size:12px}
@media print{.top{position:static}nav,.filter-input{display:none}details{break-inside:avoid}details:not([open])>*:not(summary){display:block}
body{background:#fff}.card,.kpi{break-inside:avoid}}
@media (max-width:640px){.top-inner,main,nav,footer{padding-left:16px;padding-right:16px}.bar{grid-template-columns:90px 1fr auto}}
"""

JS = """
document.querySelectorAll('.filter-input').forEach(function(inp){
  var tb=inp.nextElementSibling.querySelector('tbody');
  inp.addEventListener('input',function(){
    var q=inp.value.normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLowerCase();
    tb.querySelectorAll('tr').forEach(function(tr){
      var t=tr.textContent.normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLowerCase();
      tr.style.display=t.indexOf(q)<0?'none':'';
    });
  });
});
window.addEventListener('beforeprint',function(){document.querySelectorAll('details').forEach(function(d){d.open=true;});});
"""
