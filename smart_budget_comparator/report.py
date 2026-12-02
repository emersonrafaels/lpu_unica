"""Relatório HTML do resultado (arquivo único, sem dependências externas) para enviar aos stakeholders.

Gerado junto com o Excel em toda execução (output/BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>/<mesmo nome>.html) e exportável pelo painel web.

O relatório tem duas visões (abas no topo) e um seletor de escopo (Todas as fases / Fase 1 / Fase 2...):
- **Visão executiva**: manchete, funil de comparação em linguagem simples, ranking de fornecedores, maiores oportunidades e pontos de atenção.
- **Visão ciência de dados**: distribuições das classificações, indicadores técnicos e todas as tabelas de detalhe.
Cada escopo é renderizado por inteiro (os números de toda a tela mudam com o seletor); o JS só alterna o que está visível.
"""

from __future__ import annotations

import base64
import json
from html import escape
from pathlib import Path
from typing import Any

from .metrics import EQUIVALENCE_CLASSES, COVERAGE_CLASSES, COMPARABILITY_CLASSES, summary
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
# verde = confirmado; âmbar = parcial/incerto; vermelho = exclusivo; cinza = sem correspondente
TONE = {
    "EQUIVALENTE": "good", "EQUIVALENCIA_COMPOSTA": "good", "PARCIALMENTE_EQUIVALENTE": "warning", "POSSIVEL_EQUIVALENCIA": "warning",
    "NAO_EQUIVALENTE": "neutral", "PRESENTE_NOS_TRES": "good", "PRESENTE_EM_DOIS": "warning", "COBERTURA_INDETERMINADA": "warning",
    "EXCLUSIVO_DE_UM": "critical", "COMPARAVEL_DIRETAMENTE": "good", "COMPARAVEL_POR_COMPOSICAO": "good",
    "COMPARAVEL_APOS_CONVERSAO": "warning", "COMPARAVEL_COM_RESSALVAS": "warning", "NAO_COMPARAVEL": "neutral",
}
SUPPLIER_COLORS = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)"]


def _e(v: Any) -> str:
    return escape("" if v is None else str(v))


def _num(v: float | None, digits: int = 0) -> str:
    if v is None:
        return "—"
    return f"{v:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _money(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{'−' if v < 0 else ''}R$ {_num(abs(v), 2)}"


def _money_short(v: float | None) -> str:
    """R$ 1,25 mi / R$ 78,1 mil (manchetes)."""
    if v is None:
        return "—"
    a = abs(v)
    if a >= 1e6:
        return f"R$ {_num(v / 1e6, 2)} mi"
    if a >= 1e3:
        return f"R$ {_num(v / 1e3, 1)} mil"
    return _money(v)


def _pct(v: float | None) -> str:
    return "—" if v is None else _num(v * 100, 1) + "%"


def _plural(n: int, one: str, many: str) -> str:
    return f"{_num(n)} {one if n == 1 else many}"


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
    total = sum(counts.values())
    if not total:
        return '<p class="empty">Sem serviços neste escopo.</p>'
    parts = "".join(f'<span class="sg {TONE.get(k, "neutral")}" style="width:{counts.get(k, 0) / total * 100:.2f}%" title="{_e(LABELS.get(k, k))}: {counts.get(k, 0)}"></span>'
                    for k in order if counts.get(k))
    legend = "".join(f'<span class="leg"><span class="dot {TONE.get(k, "neutral")}"></span>{_e(LABELS.get(k, k))} <b>{counts.get(k, 0)}</b></span>'
                     for k in order if counts.get(k))
    return f'<div class="stacked">{parts}</div><div class="legend">{legend}</div>'


def _kpi(label: str, value: str, sub: str = "") -> str:
    return f'<div class="kpi"><div class="kpi-label">{_e(label)}</div><div class="kpi-value">{value}</div>' + (f'<div class="kpi-sub">{sub}</div>' if sub else "") + "</div>"


# ---------------------------------------------------------------------------------------------------------------- visão executiva


def _funnel(sc: dict, has_prices: bool) -> str:
    """Funil encadeado em linguagem simples: cada etapa está contida na anterior."""
    f = sc["funnel"]
    steps = [
        (f["services"], "serviços identificados",
         f'A IA leu {_plural(sc["records"], "linha", "linhas")} das propostas e organizou os itens em serviços. '
         "Cada serviço junta o item correspondente de cada fornecedor, mesmo com nomes ou códigos diferentes."),
        (f["multi_supplier"], "cotados por mais de um fornecedor",
         f'Os outros {_num(f["services"] - f["multi_supplier"])} aparecem em uma única proposta (veja "Itens em uma só proposta").'),
        (f["same_service"], "confirmados como o mesmo serviço",
         f'Nos outros {_num(f["multi_supplier"] - f["same_service"])}, há diferença de escopo, material ou especificação: '
         "não dá para dizer quem é mais barato sem conferir."),
    ]
    if has_prices:
        steps.append((f["price_compared"], "com preço comparado lado a lado",
                      "Mesma unidade e mesmo escopo: é aqui que o menor preço e o potencial de negociação são calculados."))
    top = max(f["services"], 1)
    rows = "".join(
        f'<div class="fstep"><div class="fnum">{_num(n)}</div><div class="fbody"><div class="ftitle">{_e(t)}</div>'
        f'<div class="ftrack"><span style="width:{max(n / top * 100, 2 if n else 0):.1f}%"></span></div><div class="fdesc">{_e(d)}</div></div></div>'
        for n, t, d in steps)
    return ('<div class="card"><h3>Como a IA chegou ao resultado</h3><p class="sub">Leia de cima para baixo: cada número está contido no anterior.</p>'
            f'<div class="funnel">{rows}</div></div>')


def _hero(sc: dict, r: dict, n_suppliers: int) -> str:
    has_prices = r["has_prices"]
    f = sc["funnel"]
    power = (f'A IA leu <b>{_num(sc["records"])}</b> linhas de <b>{_num(n_suppliers)}</b> propostas, organizou <b>{_num(f["services"])}</b> '
             f'serviços e confirmou <b>{_num(f["same_service"])}</b> como o mesmo serviço entre fornecedores — '
             "cada número rastreável até a linha original da planilha.")
    if has_prices and sc["total_excess"] > 0:
        headline = f'Até <em>{_money_short(sc["total_excess"])}</em> em potencial de negociação'
        lead = (f'É quanto se reduziria se cada fornecedor igualasse o menor preço oferecido nos {_plural(f["price_compared"], "serviço comparado", "serviços comparados")} '
                "lado a lado. É um teto para a negociação, não uma economia garantida.")
    elif has_prices:
        headline = f'<em>{_num(f["services"])}</em> serviços comparados entre {_num(n_suppliers)} propostas'
        lead = "Não foi encontrada diferença de preço nos serviços comparáveis deste escopo."
    else:
        headline = f'<em>{_num(f["services"])}</em> serviços mapeados entre {_num(n_suppliers)} propostas'
        lead = "Base sem preços: a análise mostra o que cada fornecedor cotou e onde os escopos divergem. Menor preço e negociação não se aplicam."
    stats = []
    if has_prices and sc["cheapest_supplier"]:
        stats.append(("Proposta de menor valor", _money_short(sc["cheapest_value"]), _e(sc["cheapest_supplier"])))
        if sc["priciest_supplier"]:
            gap = sc["priciest_value"] - sc["cheapest_value"]
            stats.append(("Diferença entre a menor e a maior", _money_short(gap),
                          f'{_pct(gap / sc["priciest_value"] if sc["priciest_value"] else None)} abaixo de {_e(sc["priciest_supplier"])}'))
    stats.append(("Mesmo serviço confirmado", f'{_num(f["same_service"])} <small>de {_num(f["services"])}</small>', "serviços prontos para comparar"))
    stats.append(("Precisam de conferência", _num(sc["human_review"]), "serviços com dúvida técnica ou de valor"))
    stat_html = "".join(f'<div class="hstat"><div class="hlabel">{_e(a)}</div><div class="hvalue">{b}</div><div class="hsub">{c}</div></div>' for a, b, c in stats)
    return (f'<div class="hero"><div class="eyebrow">Resultado · {_e(sc["phase"])}</div><h2 class="headline">{headline}</h2>'
            f'<p class="lead">{_e(lead)}</p><div class="hstats">{stat_html}</div><p class="power">{power}</p></div>')


def _suppliers_exec(sc: dict, color: dict[str, str], has_prices: bool) -> str:
    sups = sc["suppliers"]
    priced = has_prices and any(s["has_prices"] for s in sups)
    ordered = sorted(sups, key=lambda s: (not s["has_prices"], s["analyzed_value"])) if priced else sups
    top = max((s["analyzed_value"] for s in sups), default=0) or 1
    compared = sc["funnel"]["price_compared"]
    cards = []
    for i, s in enumerate(ordered):
        badge = '<span class="tag good">menor valor</span>' if priced and s["supplier"] == sc["cheapest_supplier"] else ""
        if priced and s["has_prices"]:
            value = f'<div class="sval">{_money(s["analyzed_value"])}</div><div class="strack"><span style="width:{s["analyzed_value"] / top * 100:.1f}%;background:{color[s["supplier"]]}"></span></div>'
            facts = [
                f'Mais barato em <b>{_num(s["lowest_price_count"])}</b> de {_plural(compared, "serviço comparado", "serviços comparados")}',
                f'Cobra <b>{_money(s["excess_over_lowest"])}</b> acima do menor preço' if s["excess_over_lowest"] else "Não cobra acima do menor preço em nenhum serviço comparado",
            ]
        else:
            value = f'<div class="sval">{_num(s["grouped_records"])} <small>itens cotados</small></div>'
            facts = []
        facts.append(f'Presente em <b>{_num(s["groups_present"])}</b> de {_num(sc["groups"])} serviços')
        facts.append(f'<b>{_num(s["exclusives"])}</b> {"item" if s["exclusives"] == 1 else "itens"} só nesta proposta')
        rank = f'<span class="rank">{i + 1}º</span>' if priced else ""
        cards.append(f'<div class="scard" style="--c:{color[s["supplier"]]}"><div class="shead">{rank}<b>{_e(s["supplier"])}</b>{badge}</div>{value}'
                     f'<ul>{"".join(f"<li>{x}</li>" for x in facts)}</ul></div>')
    title = "Ranking das propostas" if priced else "O que cada fornecedor cotou"
    sub = ("Valor dos itens analisados de cada proposta, do menor para o maior. Escopos diferentes (itens em uma só proposta) também mudam o total."
           if priced else "Quantidade de itens e presença de cada fornecedor nos serviços.")
    return f'<div class="card"><h3>{title}</h3><p class="sub">{sub}</p><div class="scards">{"".join(cards)}</div></div>'


def _opportunities_exec(ops: list[dict]) -> str:
    if not ops:
        return ""
    def item(o: dict) -> str:
        extra = f' (preço {_pct(o["diff_pct"])} maior)' if o["diff_pct"] is not None else ""
        return (f'<li><div class="otitle">{_e(o["description"])}</div><div class="otext"><b>{_e(o["supplier"])}</b> cobra '
                f'<b class="hot">{_money(o["excess"])}</b> a mais que <b>{_e(o["lowest_price_supplier"])}</b>{extra}</div></li>')
    items = "".join(item(o) for o in ops[:5])
    return ('<div class="card"><h3>Maiores oportunidades de negociação</h3><p class="sub">Onde um fornecedor cobra mais do que outro pelo mesmo serviço. '
            f'Comece a negociação por aqui.</p><ol class="opps">{items}</ol></div>')


def _attention(sc: dict, has_prices: bool) -> str:
    tiles = [
        ("warning", sc["human_review"], "precisam de conferência",
         "Serviços em que a IA não teve certeza (descrição vaga, unidade diferente, escopo parcial). Confirme antes de usar na negociação."),
        ("critical", sc["exclusives"], "itens em uma só proposta",
         "Não é necessariamente esquecimento: o serviço pode estar embutido em outro item do concorrente ou fora do escopo."),
    ]
    if has_prices:
        tiles.append(("neutral", sc["alerts"], "alertas de soma",
                      "Totais declarados na proposta que não batem com a soma dos itens, ou subtotais divergentes."))
    html = "".join(f'<div class="atile {t}"><div class="anum">{_num(n)}</div><div><div class="atitle">{_e(lbl)}</div><div class="adesc">{_e(d)}</div></div></div>'
                   for t, n, lbl, d in tiles)
    return f'<div class="card"><h3>Pontos de atenção</h3><div class="atiles">{html}</div></div>'


GLOSSARY = [
    ("Serviço", "Um item de obra (ex.: concreto, pintura) com a linha correspondente de cada fornecedor lado a lado, mesmo que cada um use nome ou código diferente."),
    ("Mesmo serviço confirmado", "A IA conferiu escopo, especificação e unidade e concluiu que os fornecedores estão cotando a mesma coisa."),
    ("Preço comparado lado a lado", "Serviço confirmado em que os preços estão na mesma unidade (ou o total do conjunto de itens), então dá para dizer quem é mais barato."),
    ("Potencial de negociação", "Quanto cada fornecedor cobra acima do menor preço oferecido para o mesmo serviço, somado. É o máximo que se pode negociar, não economia garantida."),
    ("Conferência humana", "Serviço em que a IA ficou em dúvida. Alguém da equipe técnica deve confirmar antes da decisão."),
]


def _exec_view(sc: dict, r: dict, color: dict[str, str], n_suppliers: int, ops: list[dict]) -> str:
    has_prices = r["has_prices"]
    glossary = "".join(f"<div><dt>{_e(a)}</dt><dd>{_e(b)}</dd></div>" for a, b in GLOSSARY)
    return (_hero(sc, r, n_suppliers)
            + '<div class="two-col">' + _funnel(sc, has_prices) + _attention(sc, has_prices) + "</div>"
            + _suppliers_exec(sc, color, has_prices)
            + (_opportunities_exec(ops) if has_prices else "")
            + f'<details class="card glossary"><summary>Glossário: o que significa cada termo</summary><dl>{glossary}</dl></details>')


# ---------------------------------------------------------------------------------------------------------------- visão ciência de dados


def _ds_view(sc: dict, r: dict, analysis: ConsolidatedAnalysis, color: dict[str, str], phases: list[str]) -> str:
    has_prices = r["has_prices"]
    multi = len(phases) > 1  # escopo com várias fases: as tabelas ganham a coluna Fase
    in_scope = lambda x: x["phase"] in phases  # noqa: E731
    ph = lambda x: [_e(x["phase"])] if multi else []  # noqa: E731
    phase_col = ["Fase"] if multi else []
    off = 1 if multi else 0
    sp = '<span class="muted">sem preços</span>'
    out = []

    out.append('<div class="kpis">' + "".join([
        _kpi("Linhas lidas", _num(sc["records"]), f'{_num(sc["grouped_records"])} entraram em serviços (o resto é categoria, subtotal ou total)'),
        _kpi("Grupos (serviços)", _num(sc["groups"]), f'{_num(sc["compared_groups"])} com preço comparado'),
        _kpi("Confiança média da IA", _num(sc["avg_score"], 1), "score de 0 a 100 por grupo (heurístico)"),
        _kpi("Conferência humana", _num(sc["human_review"]), f'{_pct(sc["human_review"] / sc["groups"] if sc["groups"] else None)} dos grupos'),
        _kpi("Alertas de conciliação", _num(sc["alerts"]), "somas e totais que não batem"),
        _kpi("Excedente sobre o menor preço", _money(sc["total_excess"]) if has_prices else "—",
             f'{_plural(sc["opportunities_count"], "par fornecedor × grupo", "pares fornecedor × grupo")}' if has_prices else "base sem preços"),
    ]) + "</div>")

    disc = sc["per_discipline"]
    out.append('<div class="two-col"><div class="card"><h3>Equivalência técnica</h3>' + _stacked(sc["per_equivalence"], EQUIVALENCE_CLASSES)
               + '<h3 class="mt">Cobertura entre fornecedores</h3>' + _stacked(sc["per_coverage"], COVERAGE_CLASSES)
               + '<h3 class="mt">Comparabilidade financeira</h3>' + _stacked(sc["per_comparability"], COMPARABILITY_CLASSES) + "</div>"
               + '<div class="card"><h3>Grupos por disciplina</h3>' + _bars([(d, n, "var(--ac)") for d, n in disc.items()], fmt=lambda v: _num(v)) + "</div></div>")

    sups = sc["suppliers"]
    rows = [[
        f'<span class="dot" style="background:{color[f["supplier"]]}"></span>{_e(f["supplier"])}',
        _money(f["analyzed_value"]) if f["has_prices"] else sp, _money(f["declared_total"]) if f["has_prices"] else sp,
        f'<span class="{"alert" if f["declared_diff"] else ""}">{_money(f["declared_diff"])}</span>' if f["has_prices"] else sp,
        _num(f["grouped_records"]), _num(f["groups_present"]), _num(f["exclusives"]), _pct(f["comparable_pct"]) if f["has_prices"] else sp,
        _num(f["lowest_price_count"]), _money(f["excess_over_lowest"]) if f["has_prices"] else sp,
    ] for f in sups]
    out.append('<div class="card"><h3>Indicadores por fornecedor</h3>' + _table(
        ["Fornecedor", "Valor analisado", "Total declarado", "Analisado − declarado", "Registros agrupados", "Grupos presentes", "Exclusivos",
         "% comparável", "Vezes com menor preço", "Excedente"], rows, num=set(range(1, 10))) + "</div>")

    if has_prices:
        ops = [o for o in r["opportunities"] if in_scope(o)]
        out.append('<div class="card"><h3>Oportunidades (excedente por fornecedor e grupo)</h3><p class="sub">Preço × quantidade do próprio fornecedor acima do menor preço '
                   'comparável do grupo. Só grupos confirmados com a mesma base de comparação.</p>' + _table(
                       [*phase_col, "Grupo", "Serviço", "Fornecedor", "Base", "Preço do fornecedor", "Menor preço", "Quem tem o menor", "Diferença", "Excedente"],
                       [[*ph(o), f'<span class="mono">{_e(o["group_id"])}</span>', _e(o["description"]), _e(o["supplier"]), _e(LABELS.get(o["base"], o["base"])),
                         _money(o["supplier_price"]), _money(o["lowest_price"]), _e(o["lowest_price_supplier"]), _pct(o["diff_pct"]),
                         f'<b>{_money(o["excess"])}</b>'] for o in ops],
                       num={4 + off, 5 + off, 7 + off, 8 + off}, empty="Nenhum grupo comparável com diferença de preço.", with_filter=len(ops) > 15) + "</div>")
        diffs = [d for d in r["largest_differences"] if in_scope(d)][:15]
        out.append('<div class="card"><h3>Maiores diferenças de preço (maior × menor)</h3>' + _table(
            [*phase_col, "Grupo", "Serviço", "Classificação", "Base", "Menor preço", "Quem tem o menor", "Maior × menor"],
            [[*ph(d), f'<span class="mono">{_e(d["group_id"])}</span>', _e(d["description"]), _tag(d["classification"]), _e(LABELS.get(d["base"], d["base"])),
              _money(d["lowest_price"]), _e(d["lowest_price_supplier"]), f'<b>{_pct(d["diff_pct"])}</b>'] for d in diffs],
            num={4 + off, 6 + off}, empty="Sem grupos com preço comparado.") + "</div>")

    excl = sorted((x for x in r["exclusives"] if in_scope(x)), key=lambda x: -(x["total_price"] or 0))
    out.append('<div class="card"><h3>Itens exclusivos (em uma só proposta)</h3><p class="sub">Não significa omissão: o serviço pode estar incorporado em outro item, '
               'agrupado ou fora do escopo (veja a hipótese).</p>' + _table(
                   [*phase_col, "Fornecedor", "Item", "Descrição original", "Qtd", "Un", "Valor total", "Cobertura", "Hipótese para a ausência"],
                   [[*ph(x), _e(x["supplier"]), f'<span class="mono">{_e(x["item_id"])}</span>', _e(x["description"]), _num(x["qty"], 2),
                     _e(x["unit"]), _money(x["total_price"]), _tag(x["coverage"]), _e(x["rationale"] or "—")] for x in excl],
                   num={3 + off, 5 + off}, empty="Nenhum item exclusivo.", with_filter=len(excl) > 15) + "</div>")

    rev = [v for v in r["human_review"] if in_scope(v)]
    out.append('<div class="card"><h3>Grupos para conferência humana</h3>' + _table(
        [*phase_col, "Grupo", "Serviço", "Classificação", "Comparabilidade", "Score", "Motivos"],
        [[*ph(v), f'<span class="mono">{_e(v["group_id"])}</span>', _e(v["description"]), _tag(v["classification"]),
          _e(LABELS.get(v["comparability"], v["comparability"])), _num(v["score"]), "<br>".join(_e(m) for m in v["reasons"]) or "—"] for v in rev],
        num={4 + off}, empty="Nenhum grupo exige conferência.", with_filter=len(rev) > 15) + "</div>")

    alerts = [a for a in r["alerts"] if in_scope(a)]
    out.append('<div class="card"><h3>Alertas de conciliação</h3>' + _table(
        [*phase_col, "Fornecedor", "Tipo", "Descrição", "Registros"],
        [[*ph(a), _e(a["supplier"] or "—"), f'<span class="mono">{_e(a["kind"])}</span>', _e(a["description"]), _e(", ".join(a["record_ids"]))]
         for a in alerts], empty="Nenhum alerta.") + "</div>")

    rows = []
    for gr in (x for x in analysis.groups if x.phase in phases):
        values_list = []
        for supplier in analysis.suppliers:
            fn = next((x for x in gr.suppliers if x.supplier_name == supplier), None)
            if fn is None or fn.coverage_status != "PRESENTE":
                values_list.append('<span class="muted">não localizado</span>')
            else:
                v = fn.unit_prices[0] if gr.comparison_basis == "PRECO_UNITARIO" and fn.unit_prices else fn.composition_total
                values_list.append(f'<span class="{"lowest" if gr.lowest_price_supplier == supplier else ""}">{_money(v)}</span>')
        rows.append([*([_e(gr.phase)] if multi else []), f'<span class="mono">{_e(gr.comparison_group_id)}</span>', _e(gr.discipline), _e(gr.standard_description),
                     _tag(gr.equivalence_class), _tag(gr.coverage_class), _e(LABELS.get(gr.comparison_basis, gr.comparison_basis)), *values_list,
                     _pct(gr.max_min_diff_pct), _num(gr.confidence_score)])
    n = len(analysis.suppliers)
    out.append(f'<details class="card"><summary>Todos os grupos comparativos · {len(rows)}</summary><p class="sub">Valores pela base de comparação do grupo '
               '(preço unitário ou valor total da composição); o menor preço aparece em destaque. O detalhamento por item está no Excel.</p>' + _table(
                   [*phase_col, "Grupo", "Disciplina", "Serviço", "Equivalência", "Cobertura", "Base", *analysis.suppliers, "Maior × menor", "Score"], rows,
                   num=set(range(6 + off, 8 + n + off)), with_filter=True) + "</details>")
    scope_divs = [(f, d) for f, ds in r["model_scope_divergences"].items() if f in phases or f not in r["phases"] for d in ds]
    if scope_divs:
        out.append('<div class="card"><h3>Principais divergências de escopo (apontadas pela IA)</h3><ul>'
                   + "".join(f"<li>{f'<b>{_e(f)}:</b> ' if multi else ''}{_e(d)}</li>" for f, d in scope_divs) + "</ul></div>")
    return "".join(out)


# ---------------------------------------------------------------------------------------------------------------- página


def build_html(analysis: ConsolidatedAnalysis, title: str = "Comparativo de propostas") -> str:
    r = summary(analysis)
    color = {f: SUPPLIER_COLORS[i % len(SUPPLIER_COLORS)] for i, f in enumerate(analysis.suppliers)}
    logo = f'<img src="data:image/png;base64,{base64.b64encode(LOGO.read_bytes()).decode()}" alt="Itaú" width="44" height="44">' if LOGO.exists() else ""
    n_sup = len(analysis.suppliers)

    notice = ""
    no_price = [f["supplier"] for pf in r["per_phase"] for f in pf["suppliers"] if not f["has_prices"]]
    if not r["has_prices"]:
        notice = ('<div class="notice"><b>Base sem preços: análise só técnica.</b> As propostas trazem quantidades, mas não valores. O relatório mostra '
                  "o que cada fornecedor cotou e onde os escopos divergem; menor preço e negociação não se aplicam.</div>")
    elif no_price:
        notice = (f'<div class="notice"><b>Fornecedor(es) sem preços:</b> {_e(", ".join(dict.fromkeys(no_price)))}. Entram na comparação técnica, '
                  "mas não na de preços.</div>")
    if len(r["source_files"]) > 1:
        notice += (f'<div class="notice info"><b>{len(r["source_files"])} arquivos analisados juntos:</b> {_e(", ".join(r["source_files"]))}. '
                   "A aba Rastreabilidade do Excel indica o arquivo de origem de cada linha.</div>")

    scope_blocks, scope_buttons, scope_css = [], [], []
    for i, sc in enumerate(r["scopes"]):
        sid = f"s{i}"
        ops = [o for o in r["opportunities"] if o["phase"] in sc["phases"]]
        scope_buttons.append(f'<button type="button" data-scope-btn="{sid}" aria-pressed="{"true" if i == 0 else "false"}">{_e(sc["phase"])}</button>')
        scope_css.append(f'body[data-scope="{sid}"] .scope[data-scope="{sid}"]{{display:block}}')
        scope_blocks.append(f'<div class="scope" data-scope="{sid}"><div class="view" data-view="exec">{_exec_view(sc, r, color, n_sup, ops)}</div>'
                            f'<div class="view" data-view="ds">{_ds_view(sc, r, analysis, color, sc["phases"])}</div></div>')

    extras = ('<div class="view" data-view="ds"><details class="card"><summary>Limitações da análise</summary><ul class="limits">'
               + "".join(f"<li>{_e(x)}</li>" for x in r["limitations"]) + "</ul></details></div>")

    scope_toggle = (f'<div class="seg" role="group" aria-label="Fase">{"".join(scope_buttons)}</div>' if len(r["scopes"]) > 1
                    else f'<span class="seg-single">{_e(r["scopes"][0]["phase"])}</span>')
    meta = json.dumps({"base": analysis.source_input, "generated_at": analysis.generated_at}, ensure_ascii=False)
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(analysis_name(analysis))}</title>
<meta name="comparador-inteligente" content='{_e(meta)}'>
<style>{CSS}{"".join(scope_css)}</style>
</head>
<body data-scope="s0" data-view="exec">
<header class="top"><div class="top-inner">
<div class="id">{logo}<div><div class="brand">Comparador Inteligente de Orçamentos · Match Contextual</div>
<h1>{_e(title)}</h1><p class="meta">{_e(", ".join(analysis.suppliers))} · gerado em {_e(analysis.generated_at.replace("T", " ")[:16])}</p></div></div>
<div class="controls"><div class="seg views" role="tablist" aria-label="Visão">
<button type="button" data-view-btn="exec" aria-pressed="true">Visão executiva</button>
<button type="button" data-view-btn="ds" aria-pressed="false">Visão ciência de dados</button></div>{scope_toggle}</div>
</div></header>
<main>{notice}{"".join(scope_blocks)}{extras}</main>
<footer><b class="mono">{_e(analysis_name(analysis))}</b> · base: {_e(analysis.source_input)} · modelo: {_e(analysis.model)}<br>
A equivalência técnica é proposta por modelo de linguagem; preços e quantidades vêm sempre da base original. Os pontos marcados para conferência
devem ser confirmados antes de qualquer decisão.</footer>
<script>{JS}</script>
</body>
</html>"""


def save_html(analysis: ConsolidatedAnalysis, path: Path) -> Path:
    path.write_text(build_html(analysis), encoding="utf-8")
    return path


CSS = """
:root{--bg:#eef2f6;--sf:#fff;--sf2:#f5f7fa;--bd:#d5dde7;--tx:#12233f;--tx2:#3b4a60;--mu:#5e6b7e;--ac:#2450b8;--ac-s:#e3eafa;
--good:#23784f;--good-s:#e3f2ea;--at:#a66d07;--at-s:#fdf1dc;--cr:#b42a1f;--cr-s:#fbefed;--ne:#9aa5b5;--ne-s:#eef1f5;--hot:#ec7000;
--hero1:#0b1d45;--hero2:#1d3f9a;--s1:#2450b8;--s2:#d9692e;--s3:#1b9a6c;--s4:#8a4fc4;--s5:#c23a6e;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#0d1626;--sf:#14203a;--sf2:#18264a;--bd:#2a3a5c;--tx:#e6ecf6;--tx2:#c2cde0;--mu:#94a2ba;--ac:#7d9be0;
--ac-s:#1d2f5c;--good:#5cc495;--good-s:#173a2c;--at:#e0a842;--at-s:#3d2f12;--cr:#ef7a6e;--cr-s:#45201c;--ne:#7c8aa2;--ne-s:#222f4a;--hot:#ff9a3c;
--hero1:#08142f;--hero2:#18357f;--s1:#7d9be0;--s2:#f0955e;--s3:#4cc79a;--s4:#b48ae6;--s5:#ef7aa6;color-scheme:dark}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.5 "Segoe UI",system-ui,-apple-system,sans-serif}
.top{background:var(--sf);border-bottom:1px solid var(--bd);position:sticky;top:0;z-index:2}
.top-inner{max-width:1280px;margin:0 auto;padding:12px 20px;display:flex;gap:12px 20px;align-items:center;justify-content:space-between;flex-wrap:wrap}
.id{display:flex;gap:14px;align-items:center;min-width:0}.top img{border-radius:10px}.brand{font-size:12px;color:var(--ac);font-weight:600;letter-spacing:.02em}
h1{font-size:19px;margin:0}.meta{margin:2px 0 0;color:var(--mu);font-size:12.5px}
.controls{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.seg{display:inline-flex;border:1px solid var(--bd);border-radius:10px;overflow:hidden;background:var(--sf)}
.seg button{border:0;background:transparent;color:var(--mu);padding:7px 14px;font:inherit;font-size:13px;cursor:pointer}
.seg button+button{border-left:1px solid var(--bd)}.seg button:hover{color:var(--tx)}
.seg button[aria-pressed=true]{background:var(--ac);color:#fff;font-weight:600}
.seg.views button[aria-pressed=true]{background:var(--tx);color:var(--sf)}
.seg-single{font-size:13px;color:var(--mu);padding:7px 12px;border:1px solid var(--bd);border-radius:10px}
main{max-width:1280px;margin:0 auto;padding:18px 20px 40px}
.scope,.view{display:none}body[data-view=exec] .view[data-view=exec],body[data-view=ds] .view[data-view=ds]{display:block}
h2{font-size:18px;margin:0 0 4px}h3{font-size:15px;margin:0 0 4px}.mt{margin-top:18px}.sub{color:var(--mu);margin:0 0 14px;font-size:13px}
.card{background:var(--sf);border:1px solid var(--bd);border-radius:14px;padding:18px;margin-bottom:16px}
.hero{background:linear-gradient(135deg,var(--hero1),var(--hero2));color:#fff;border-radius:18px;padding:30px 30px 24px;margin-bottom:16px;position:relative;overflow:hidden}
.hero:after{content:"";position:absolute;right:-80px;top:-80px;width:280px;height:280px;border-radius:50%;background:radial-gradient(circle,rgba(236,112,0,.35),transparent 70%)}
.eyebrow{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:#ffd2a6;font-weight:600}
.headline{font-size:clamp(24px,4vw,38px);line-height:1.15;margin:8px 0 8px;font-weight:700;max-width:860px}.headline em{font-style:normal;color:#ffb066}
.lead{margin:0;max-width:760px;color:#d6e0f5;font-size:15px}
.hstats{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin-top:22px;position:relative;z-index:1}
.hstat{background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.14);border-radius:12px;padding:14px}
.hlabel{font-size:12px;color:#b9c7e6}.hvalue{font-size:26px;font-weight:700;font-variant-numeric:tabular-nums;margin:2px 0}.hvalue small{font-size:14px;font-weight:500;color:#b9c7e6}
.hsub{font-size:12.5px;color:#d6e0f5}.power{margin:18px 0 0;font-size:13px;color:#b9c7e6;border-top:1px solid rgba(255,255,255,.14);padding-top:12px}.power b{color:#fff}
.two-col{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr));gap:16px}.two-col>.card{margin-bottom:16px}
.funnel{display:grid;gap:14px}.fstep{display:grid;grid-template-columns:64px 1fr;gap:12px;align-items:start}
.fnum{font-size:30px;font-weight:750;line-height:1;text-align:right;font-variant-numeric:tabular-nums;color:var(--ac)}
.ftitle{font-weight:650}.ftrack{height:10px;background:var(--sf2);border-radius:6px;overflow:hidden;margin:6px 0}
.ftrack span{display:block;height:100%;background:linear-gradient(90deg,var(--ac),var(--hot));border-radius:6px}.fdesc{font-size:12.5px;color:var(--mu)}
.atiles{display:grid;gap:10px;margin-top:10px}.atile{display:grid;grid-template-columns:56px 1fr;gap:12px;align-items:center;border-radius:12px;padding:12px;border:1px solid var(--bd)}
.anum{font-size:28px;font-weight:750;text-align:center;font-variant-numeric:tabular-nums}.atitle{font-weight:650}.adesc{font-size:12.5px;color:var(--mu)}
.atile.warning{background:var(--at-s)}.atile.warning .anum{color:var(--at)}.atile.critical{background:var(--cr-s)}.atile.critical .anum{color:var(--cr)}
.atile.neutral{background:var(--ne-s)}.atile.neutral .anum{color:var(--mu)}
.scards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr));gap:12px}
.scard{border:1px solid var(--bd);border-top:4px solid var(--c);border-radius:12px;padding:14px 16px;background:var(--sf)}
.shead{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.rank{font-size:12px;font-weight:700;color:var(--mu)}
.sval{font-size:24px;font-weight:700;margin-top:6px;font-variant-numeric:tabular-nums}.sval small{font-size:13px;font-weight:500;color:var(--mu)}
.strack{height:8px;background:var(--sf2);border-radius:4px;overflow:hidden;margin:6px 0 4px}.strack span{display:block;height:100%}
.scard ul{margin:8px 0 0;padding-left:18px;font-size:13px;color:var(--tx2)}.scard li{margin:3px 0}
.opps{margin:0;padding-left:22px}.opps li{padding:10px 0;border-bottom:1px solid var(--bd)}.opps li:last-child{border-bottom:0}
.otitle{font-weight:650}.otext{font-size:13.5px;color:var(--tx2)}.hot{color:var(--hot)}
.glossary dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));gap:12px;margin:12px 0 0}.glossary dt{font-weight:650}.glossary dd{margin:2px 0 0;color:var(--tx2);font-size:13px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,190px),1fr));gap:12px;margin-bottom:16px}
.kpi{background:var(--sf);border:1px solid var(--bd);border-radius:12px;padding:14px}.kpi-label{font-size:12px;color:var(--mu)}
.kpi-value{font-size:24px;font-weight:650;margin:2px 0;font-variant-numeric:tabular-nums}.kpi-sub{font-size:12px;color:var(--mu)}
.bars{display:grid;gap:10px}.bar{display:grid;grid-template-columns:minmax(90px,180px) 1fr auto;gap:10px;align-items:center}
.label{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.track{height:14px;background:var(--sf2);border-radius:4px;overflow:hidden}
.fill{display:block;height:100%;border-radius:4px}.value{font-variant-numeric:tabular-nums;font-size:13px;font-weight:600}
.stacked{display:flex;height:16px;border-radius:4px;overflow:hidden;background:var(--sf2);gap:2px;margin-top:8px}.sg{display:block;height:100%}
.legend{display:flex;flex-wrap:wrap;gap:4px 14px;margin-top:8px;font-size:12.5px;color:var(--tx2)}.leg{display:inline-flex;align-items:center;gap:6px}
.dot{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.stacked .good,.dot.good{background:var(--good)}.stacked .warning,.dot.warning{background:var(--at)}.stacked .critical,.dot.critical{background:var(--cr)}.stacked .neutral,.dot.neutral{background:var(--ne)}
.tag{display:inline-block;font-size:11.5px;padding:1px 8px;border-radius:999px;white-space:nowrap;font-weight:600}
.tag.good{background:var(--good-s);color:var(--good)}.tag.warning{background:var(--at-s);color:var(--at)}.tag.critical{background:var(--cr-s);color:var(--cr)}
.tag.neutral{background:var(--ne-s);color:var(--mu)}
.table-wrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;font-weight:600;color:var(--mu);font-size:12px;border-bottom:1px solid var(--bd);padding:7px 8px;white-space:nowrap;background:var(--sf2)}
td{border-bottom:1px solid var(--bd);padding:7px 8px;vertical-align:top}td .mono{white-space:nowrap}.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:12px}.muted{color:var(--mu);font-size:12px}
.notice{border:1px solid var(--at);background:var(--at-s);border-radius:12px;padding:12px 16px;margin:0 0 14px;color:var(--tx)}
.notice.info{border-color:var(--ac);background:var(--ac-s)}
.lowest{color:var(--good);font-weight:650}.alert{color:var(--cr);font-weight:600}.empty{color:var(--mu);margin:0}
details.card>summary{cursor:pointer;font-weight:650}details[open]>summary{margin-bottom:10px}
.filter-input{width:100%;max-width:340px;padding:6px 10px;border:1px solid var(--bd);border-radius:8px;background:var(--sf);color:var(--tx);margin-bottom:8px}
.limits{color:var(--tx2)}footer{max-width:1280px;margin:0 auto;padding:4px 20px 40px;color:var(--mu);font-size:12px}
@media print{.top{position:static}.controls,.filter-input{display:none}details:not([open])>*:not(summary){display:block}
body{background:#fff}.card,.kpi,.hero,.scard{break-inside:avoid}.hero{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
@media (max-width:640px){.top-inner,main,footer{padding-left:16px;padding-right:16px}.hero{padding:22px 18px}.bar{grid-template-columns:90px 1fr auto}
.seg button{padding:7px 10px}.fstep{grid-template-columns:48px 1fr}.fnum{font-size:24px}}
"""

JS = """
(function(){
  var b=document.body;
  function press(attr,val){document.querySelectorAll('['+attr+']').forEach(function(x){x.setAttribute('aria-pressed',x.getAttribute(attr)===val?'true':'false');});}
  function setView(v){b.dataset.view=v;press('data-view-btn',v);save();}
  function setScope(s){b.dataset.scope=s;press('data-scope-btn',s);save();}
  function save(){try{history.replaceState(null,'','#'+b.dataset.view+'/'+b.dataset.scope);}catch(e){}}
  document.querySelectorAll('[data-view-btn]').forEach(function(x){x.addEventListener('click',function(){setView(x.getAttribute('data-view-btn'));});});
  document.querySelectorAll('[data-scope-btn]').forEach(function(x){x.addEventListener('click',function(){setScope(x.getAttribute('data-scope-btn'));});});
  var h=(location.hash||'').slice(1).split('/');
  if(h[0]==='exec'||h[0]==='ds'){setView(h[0]);}
  if(h[1]&&document.querySelector('[data-scope-btn="'+h[1]+'"]')){setScope(h[1]);}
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
  window.addEventListener('beforeprint',function(){document.querySelectorAll('.scope[data-scope="'+b.dataset.scope+'"] details').forEach(function(d){d.open=true;});});
})();
"""
