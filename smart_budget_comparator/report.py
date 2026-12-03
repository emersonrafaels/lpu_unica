"""Relatório HTML do resultado (arquivo único, sem dependências externas) para enviar aos stakeholders.

Gerado junto com o Excel em toda execução (output/BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>/<mesmo nome>.html) e exportável pelo painel web.

Formato "resultado consolidado das propostas": cabeçalho com o nome do case, barra de filtros fixa (busca, fase, disciplina, equivalência,
revisão), visão executiva (indicadores, equivalência técnica, disciplinas, fornecedores), explorador paginado de todos os grupos comparados,
divergências de escopo e limitações. Os dados vão embutidos no arquivo e o JavaScript recalcula a tela inteira a cada filtro.
"""

from __future__ import annotations

import json
from html import escape
from typing import Any

from .metrics import summary
from .naming import analysis_name
from .schemas import ConsolidatedAnalysis

TITLE = "Resultado consolidado das propostas"
KICKER = "Datacraft · Comparador inteligente de orçamentos"
MAX_OPPORTUNITIES = 300
MAX_EXCLUSIVES = 300
MAX_ALERTS = 200

LABELS = {
    "EQUIVALENTE": "Equivalente", "EQUIVALENCIA_COMPOSTA": "Equivalência composta", "PARCIALMENTE_EQUIVALENTE": "Parcialmente equivalente",
    "POSSIVEL_EQUIVALENCIA": "Possível equivalência", "NAO_EQUIVALENTE": "Não equivalente",
    "PRESENTE_NOS_TRES": "Presente nos três", "PRESENTE_EM_DOIS": "Presente em dois", "EXCLUSIVO_DE_UM": "Exclusivo de um",
    "COBERTURA_INDETERMINADA": "Cobertura indeterminada",
    "COMPARAVEL_DIRETAMENTE": "Comparável diretamente", "COMPARAVEL_POR_COMPOSICAO": "Comparável por composição",
    "COMPARAVEL_APOS_CONVERSAO": "Comparável após conversão", "COMPARAVEL_COM_RESSALVAS": "Comparável com ressalvas", "NAO_COMPARAVEL": "Não comparável",
    "PRECO_UNITARIO": "Preço unitário", "VALOR_TOTAL": "Valor total", "NAO_COMPARADO": "Não comparado",
}
# verde = confirmado; âmbar = parcial/incerto; vermelho = exclusivo; cinza = sem correspondente
TONE = {
    "EQUIVALENTE": "good", "EQUIVALENCIA_COMPOSTA": "good", "PARCIALMENTE_EQUIVALENTE": "warn", "POSSIVEL_EQUIVALENCIA": "warn",
    "NAO_EQUIVALENTE": "bad", "PRESENTE_NOS_TRES": "good", "PRESENTE_EM_DOIS": "warn", "COBERTURA_INDETERMINADA": "neutral",
    "EXCLUSIVO_DE_UM": "bad", "COMPARAVEL_DIRETAMENTE": "good", "COMPARAVEL_POR_COMPOSICAO": "good",
    "COMPARAVEL_APOS_CONVERSAO": "warn", "COMPARAVEL_COM_RESSALVAS": "warn", "NAO_COMPARAVEL": "bad",
}
EQUIVALENCE_ORDER = ["EQUIVALENTE", "EQUIVALENCIA_COMPOSTA", "PARCIALMENTE_EQUIVALENTE", "POSSIVEL_EQUIVALENCIA", "NAO_EQUIVALENTE"]
COVERAGE_ORDER = ["PRESENTE_NOS_TRES", "PRESENTE_EM_DOIS", "COBERTURA_INDETERMINADA", "EXCLUSIVO_DE_UM"]
SUPPLIER_COLORS = ["#2450b8", "#d9692e", "#1b9a6c", "#8a4fc4", "#c23a6e"]


def _e(v: Any) -> str:
    return escape("" if v is None else str(v))


def _group_value(g, supplier: str) -> float | None:
    """Valor do fornecedor na base de comparação do grupo (preço unitário ou total da composição)."""
    f = next((x for x in g.suppliers if x.supplier_name == supplier), None)
    if f is None or f.coverage_status != "PRESENTE":
        return None
    if g.comparison_basis == "PRECO_UNITARIO" and f.unit_prices:
        return f.unit_prices[0]
    return f.composition_total


def _payload(analysis: ConsolidatedAnalysis, title: str) -> dict[str, Any]:
    r = summary(analysis)
    names = analysis.suppliers
    groups = []
    for g in analysis.groups:
        present = [x for x in g.suppliers if x.coverage_status == "PRESENTE"]
        items = " | ".join(d for x in present for d in x.original_descriptions)
        groups.append({
            "id": g.comparison_group_id, "ph": g.phase, "di": g.discipline or "Não classificado", "ca": g.category or g.subcategory or "",
            "de": g.standard_description, "eq": g.equivalence_class, "co": g.coverage_class, "cm": g.financial_comparability,
            "sc": g.confidence_score, "rv": 1 if g.needs_human_review else 0, "rs": g.human_review_reasons, "ra": g.technical_rationale,
            "ba": g.comparison_basis, "it": items, "pr": [x.supplier_name for x in present],
            "v": [_group_value(g, s) for s in names] if analysis.has_prices else [],
            "lo": names.index(g.lowest_price_supplier) if g.lowest_price_supplier in names else -1,
        })
    return {
        "title": title, "case": getattr(analysis, "case_name", "") or "", "result": analysis_name(analysis),
        "files": r["source_files"], "generated_at": analysis.generated_at, "model": analysis.model, "has_prices": analysis.has_prices,
        "suppliers": names, "phases": analysis.phases, "colors": SUPPLIER_COLORS,
        "no_price_suppliers": sorted({f["supplier"] for pf in r["per_phase"] for f in pf["suppliers"] if not f["has_prices"]}),
        "scopes": {s["key"]: s for s in r["scopes"]},
        "groups": groups,
        "opportunities": r["opportunities"][:MAX_OPPORTUNITIES],
        "exclusives": sorted(r["exclusives"], key=lambda x: -(x["total_price"] or 0))[:MAX_EXCLUSIVES], "exclusives_total": len(r["exclusives"]),
        "alerts": r["alerts"][:MAX_ALERTS], "alerts_total": len(r["alerts"]),
        "divergences": r["model_scope_divergences"], "limitations": r["limitations"],
        "labels": LABELS, "tone": TONE, "eq_order": EQUIVALENCE_ORDER, "co_order": COVERAGE_ORDER,
    }


def _json_for_script(data: Any) -> str:
    """JSON seguro para ir dentro de <script type="application/json"> (sem fechar a tag nem abrir comentário)."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/").replace("<!--", "<\\!--")


def build_html(analysis: ConsolidatedAnalysis, title: str = TITLE) -> str:
    data = _payload(analysis, title)
    case = data["case"]
    page_title = f"{title} · {case}" if case else title
    return (TEMPLATE.replace("%%TITLE%%", _e(page_title)).replace("%%CSS%%", CSS).replace("%%JS%%", JS)
            .replace("%%KICKER%%", _e(KICKER)).replace("%%H1%%", _e(title))
            .replace("%%CASE%%", f'<span class="case">Case {_e(case)}</span>' if case else "")
            .replace("%%DATA%%", _json_for_script(data)))


def save_html(analysis: ConsolidatedAnalysis, path) -> Any:
    path.write_text(build_html(analysis), encoding="utf-8")
    return path


TEMPLATE = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%%TITLE%%</title>
<style>%%CSS%%</style>
</head>
<body>
<header class="hero"><div class="hero-inner">
<div class="hero-text"><div class="kicker">%%KICKER%%</div><h1>%%H1%%%%CASE%%</h1></div>
<div class="hero-meta" id="heroMeta"></div>
</div></header>
<div class="filters" id="filters"><div class="filters-inner">
<label class="search"><span aria-hidden="true">⌕</span><input id="fq" type="search" placeholder="Buscar grupo, serviço, disciplina ou item" aria-label="Buscar"></label>
<select id="fph" aria-label="Fase"></select>
<select id="fdi" aria-label="Disciplina"></select>
<select id="feq" aria-label="Equivalência"></select>
<select id="frv" aria-label="Revisão"></select>
<button type="button" class="btn accent" id="gloss">Glossário</button>
<button type="button" class="btn" id="fclear">Limpar</button>
</div></div>
<main>
<section><h2>Visão executiva</h2><p class="muted" id="recorte"></p><div class="kpis" id="kpis"></div></section>
<section class="card"><h3>Equivalência técnica dos grupos</h3><div id="eqBars"></div></section>
<div class="two"><section class="card"><h3>Distribuição por disciplina</h3><div id="diBars"></div></section>
<section class="card"><h3>Indicadores por fornecedor</h3><div class="sup-cards" id="supCards"></div></section></div>
<div id="pricing"></div>
<section class="card" id="explorer"><div class="ex-head"><div><h3>Explorador dos grupos comparados</h3><p class="muted" id="exCount"></p></div>
<button type="button" class="btn" id="print">Imprimir visão</button></div>
<div class="ex-filters">
<label class="search"><span aria-hidden="true">⌕</span><input id="eq_q" type="search" placeholder="Buscar por nome do item (filtro em tempo real)" aria-label="Buscar item"></label>
<select id="eph" aria-label="Fase"></select><select id="edi" aria-label="Disciplina"></select><select id="eeq" aria-label="Equivalência"></select>
<select id="eco" aria-label="Cobertura"></select><select id="erv" aria-label="Revisão"></select><button type="button" class="btn" id="eclear">Limpar filtros</button></div>
<div class="table-wrap"><table id="tbl"><thead><tr><th>Grupo</th><th>Descrição padronizada</th><th>Disciplina</th><th>Equivalência</th><th>Cobertura</th><th>Comparabilidade</th><th>Confiança</th><th>Revisão</th></tr></thead><tbody id="tbody"></tbody></table></div>
<div class="pager"><span class="muted" id="pageInfo"></span><button type="button" class="btn" id="prev">Anterior</button><button type="button" class="btn" id="next">Próxima</button></div></section>
<div class="two"><section class="card"><h3>Principais divergências de escopo</h3><ol class="notes" id="divs"></ol></section>
<section class="card"><h3>Limitações e alertas da análise</h3><ul class="notes" id="lims"></ul></section></div>
</main>
<footer id="foot"></footer>
<dialog id="glossary"><div class="dlg-head"><h3>Glossário</h3><button type="button" class="btn" id="gclose">Fechar</button></div><dl id="glossaryList"></dl></dialog>
<script type="application/json" id="data">%%DATA%%</script>
<script>%%JS%%</script>
</body>
</html>"""

CSS = r"""
:root{--bg:#eaf0f6;--sf:#fff;--sf2:#f4f7fb;--bd:#d9e1eb;--tx:#16233b;--tx2:#3d4b63;--mu:#66748a;--ac:#e0661a;--ac-s:#fdeedd;
--good:#1f8a5f;--good-s:#e0f3ea;--warn:#b7791f;--warn-s:#fbefd9;--bad:#b83a2e;--bad-s:#fbe9e6;--ne:#6b7a90;--ne-s:#e8edf3;
--hero1:#161d2b;--hero2:#2a3347;--blue:#1f66d1;--green:#1f8a5f;--purple:#5b4fc4;--orange:#d9692e;--red:#c0392b;--amber:#c77d12;--shadow:0 1px 3px rgba(20,35,60,.08);color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#0e1522;--sf:#162033;--sf2:#1b2740;--bd:#2a3956;--tx:#e8eef8;--tx2:#c3cee2;--mu:#93a1ba;--ac:#ff8a3d;--ac-s:#3d2a1a;
--good:#5cc495;--good-s:#173a2c;--warn:#e0a842;--warn-s:#3d2f12;--bad:#ef7a6e;--bad-s:#45201c;--ne:#8b99b0;--ne-s:#222f4a;color-scheme:dark}}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.5 "Segoe UI",system-ui,-apple-system,sans-serif}
.hero{background:linear-gradient(135deg,var(--hero1),var(--hero2));border-bottom:4px solid var(--ac);color:#fff}
.hero-inner{max-width:1280px;margin:0 auto;padding:34px 28px 30px;display:flex;gap:20px 30px;justify-content:space-between;align-items:flex-start;flex-wrap:wrap}
.kicker{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:#f0a066;font-weight:700}
.hero h1{margin:8px 0 0;font-size:clamp(26px,4vw,40px);line-height:1.12;font-weight:750;letter-spacing:-.01em}.hero h1 .case{display:block}
.hero-meta{background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.15);border-radius:14px;padding:12px 16px;font-size:13px;color:#d4ddf0;max-width:420px}
.hero-meta b{display:block;color:#fff;font-size:14px;overflow-wrap:anywhere}.hero-meta div+div{margin-top:2px}
.filters{position:sticky;top:0;z-index:10;background:var(--bg);padding:10px 0;border-bottom:1px solid transparent}
.filters-inner{max-width:1280px;margin:0 auto;padding:0 28px;display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.search{flex:1 1 200px;min-width:180px;display:flex;align-items:center;gap:8px;background:var(--sf);border:1px solid var(--bd);border-radius:12px;padding:0 12px;box-shadow:var(--shadow)}
.search input{border:0;background:transparent;color:var(--tx);font:inherit;padding:10px 0;width:100%;outline:0}.search span{color:var(--mu)}
select{background:var(--sf);color:var(--tx);border:1px solid var(--bd);border-radius:12px;padding:10px 12px;font:inherit;box-shadow:var(--shadow);max-width:200px;min-width:0}
.btn{white-space:nowrap;border:1px solid var(--bd);background:var(--sf);color:var(--tx);border-radius:12px;padding:10px 16px;font:inherit;font-weight:650;cursor:pointer;box-shadow:var(--shadow)}
.btn:hover{border-color:var(--mu)}.btn:disabled{opacity:.45;cursor:default}.btn.accent{color:var(--ac);border-color:var(--ac);background:var(--ac-s)}
main{max-width:1280px;margin:0 auto;padding:10px 28px 40px}
h2{font-size:20px;margin:14px 0 2px}h3{font-size:16px;margin:0 0 12px}.muted{color:var(--mu);font-size:13px;margin:0 0 12px}
.card{background:var(--sf);border:1px solid var(--bd);border-radius:18px;padding:20px;margin-bottom:18px;box-shadow:var(--shadow)}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:18px}.two>.card{margin-bottom:18px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,178px),1fr));gap:14px;margin-bottom:18px}
.kpi{background:var(--sf);border:1px solid var(--bd);border-top:3px solid transparent;border-radius:16px;padding:16px;box-shadow:var(--shadow)}
.kpi:first-child{border-top-color:var(--ac)}.kpi .l{font-size:12.5px;color:var(--mu)}.kpi .v{font-size:30px;font-weight:750;line-height:1.2;font-variant-numeric:tabular-nums}.kpi .s{font-size:12px;color:var(--mu)}
.bars{display:grid;gap:12px}.bar{display:grid;grid-template-columns:minmax(120px,300px) 1fr 70px;gap:14px;align-items:center}.bar.narrow{grid-template-columns:minmax(110px,200px) 1fr 52px}
.bar .lb{font-size:13px;color:var(--tx2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.bar .tr{height:10px;border-radius:6px;background:var(--ne-s);overflow:hidden}
.bar .fl{display:block;height:100%;border-radius:6px;min-width:3px}.bar .vl{text-align:right;font-weight:650;font-variant-numeric:tabular-nums;font-size:13px}
.sup-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.sup{border:1px solid var(--bd);border-radius:14px;padding:12px 14px;background:var(--sf2)}.sup h4{margin:0 0 8px;font-size:14px;display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.sup dl{margin:0;display:grid;gap:6px}.sup dl div{display:flex;justify-content:space-between;gap:8px;font-size:13px;color:var(--tx2)}.sup dt{min-width:0}.sup dd{white-space:nowrap;margin:0;font-weight:700;color:var(--tx);font-variant-numeric:tabular-nums}
.sup .dot{width:10px;height:10px;border-radius:3px;display:inline-block}
.tag{display:inline-block;font-size:11.5px;font-weight:700;padding:2px 10px;border-radius:999px;white-space:nowrap}
.tag.good{background:var(--good-s);color:var(--good)}.tag.warn{background:var(--warn-s);color:var(--warn)}.tag.bad{background:var(--bad-s);color:var(--bad)}.tag.neutral{background:var(--ne-s);color:var(--ne)}
.ex-head{display:flex;justify-content:space-between;gap:12px;align-items:flex-start;flex-wrap:wrap}.ex-head .muted{margin-bottom:8px}
.ex-filters{display:flex;gap:10px;flex-wrap:wrap;margin:6px 0 14px}.ex-filters .search{box-shadow:none}.ex-filters select,.ex-filters .btn{box-shadow:none}
.table-wrap{overflow:auto;max-height:620px;border:1px solid var(--bd);border-radius:12px}
table{width:100%;border-collapse:collapse;font-size:13px}
th{position:sticky;top:0;z-index:1;background:var(--sf);text-align:left;font-size:11.5px;text-transform:uppercase;letter-spacing:.04em;color:var(--tx2);padding:12px 10px;border-bottom:1px solid var(--bd);white-space:nowrap}
td{padding:11px 10px;border-bottom:1px solid var(--bd);vertical-align:middle}tbody tr.row{cursor:pointer}tbody tr.row:hover td{background:var(--sf2)}
td.id{font:700 11.5px ui-monospace,Consolas,monospace;color:var(--blue);max-width:56px;overflow-wrap:anywhere}td .sub{font-size:12px;color:var(--mu)}td .t{font-weight:600}
td.score{font-weight:750;color:var(--ac);font-variant-numeric:tabular-nums}
tr.detail td{background:var(--sf2);padding:14px 18px}.detail h5{margin:10px 0 4px;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--mu)}.detail h5:first-child{margin-top:0}
.detail p{margin:0;color:var(--tx2)}.detail ul{margin:0;padding-left:18px;color:var(--tx2)}.vals{display:flex;gap:10px;flex-wrap:wrap}.vals span{border:1px solid var(--bd);border-radius:10px;padding:4px 10px;background:var(--sf)}.vals .low{border-color:var(--good);color:var(--good);font-weight:700}
.pager{display:flex;gap:10px;align-items:center;justify-content:flex-end;margin-top:14px}.pager .muted{margin:0}
.notes{margin:0;padding:0;list-style:none;display:grid;gap:10px;counter-reset:n}
.notes li{border-left:4px solid var(--ac);background:var(--warn-s);border-radius:6px 12px 12px 6px;padding:12px 14px;color:var(--tx);counter-increment:n}
ol.notes li:before{content:counter(n) ". ";font-weight:750}
.price-hero{background:linear-gradient(135deg,var(--hero1),var(--hero2));color:#fff;border-radius:18px;padding:22px 26px;margin-bottom:18px}
.price-hero b{color:#ffb066}.price-hero .big{font-size:clamp(22px,3vw,32px);font-weight:750;margin:4px 0}.price-hero p{margin:0;color:#d4ddf0}
.rank{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:12px}.rk{border:1px solid var(--bd);border-top:4px solid var(--c);border-radius:14px;padding:14px;background:var(--sf2)}
.rk .v{font-size:22px;font-weight:750}.rk ul{margin:6px 0 0;padding-left:18px;color:var(--tx2);font-size:13px}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}.hot{color:var(--ac);font-weight:750}
details.card>summary{cursor:pointer;font-weight:700;font-size:16px}details[open]>summary{margin-bottom:12px}
dialog{border:1px solid var(--bd);border-radius:18px;background:var(--sf);color:var(--tx);max-width:680px;width:calc(100% - 32px);padding:20px}dialog::backdrop{background:rgba(10,20,40,.55)}
.dlg-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}.dlg-head h3{margin:0}dl.gl dt{font-weight:700;margin-top:10px}dl.gl dd{margin:2px 0 0;color:var(--tx2)}
footer{max-width:1280px;margin:0 auto;padding:0 28px 40px;color:var(--mu);font-size:12px}.empty{color:var(--mu);margin:0}
@media print{.filters,.pager,.btn,.ex-filters{display:none}body{background:#fff}.table-wrap{max-height:none;overflow:visible}.card,.kpi{break-inside:avoid}.hero{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
@media (max-width:680px){.hero-inner,.filters-inner,main,footer{padding-left:16px;padding-right:16px}.bar,.bar.narrow{grid-template-columns:100px 1fr 48px}select{max-width:100%;flex:1 1 140px}}
"""

JS = r"""
(function(){
var D=JSON.parse(document.getElementById('data').textContent);
var $=function(s){return document.querySelector(s)};
var G=D.groups,L=D.labels,PAGE=40;
var ES={EQUIVALENTE:'#1f8a5f',EQUIVALENCIA_COMPOSTA:'#5b4fc4',PARCIALMENTE_EQUIVALENTE:'#c77d12',POSSIVEL_EQUIVALENCIA:'#1f66d1',NAO_EQUIVALENTE:'#c0392b'};
var DC=['#d9692e','#1f66d1','#1f8a5f','#5b4fc4'];
var num=function(n,d){return n==null?'—':Number(n).toLocaleString('pt-BR',{minimumFractionDigits:d||0,maximumFractionDigits:d||0})};
var brl=function(v){return v==null?'—':Number(v).toLocaleString('pt-BR',{style:'currency',currency:'BRL'})};
var brlS=function(v){if(v==null)return '—';var a=Math.abs(v);return a>=1e6?'R$ '+num(v/1e6,2)+' mi':a>=1e3?'R$ '+num(v/1e3,1)+' mil':brl(v)};
var pct=function(v,d){return v==null?'—':num(v*100,d||0)+'%'};
var esc=function(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})};
var norm=function(s){return String(s||'').normalize('NFD').replace(/[̀-ͯ]/g,'').toLowerCase()};
var lab=function(c){return L[c]||c};
var tag=function(c){return '<span class="tag '+(D.tone[c]||'neutral')+'">'+esc(lab(c))+'</span>'};
G.forEach(function(g){g._s=norm([g.id,g.de,g.di,g.ca,g.ph,g.it].join(' '))});
var uniq=function(a){return a.filter(function(x,i){return x&&a.indexOf(x)===i})};
var discs=uniq(G.map(function(g){return g.di})).sort(function(a,b){return a.localeCompare(b,'pt-BR')});
var F={q:'',ph:'',di:'',eq:'',rv:''},E={q:'',ph:'',di:'',eq:'',co:'',rv:''},page=0;

function fill(sel,first,opts){var el=$(sel);el.innerHTML='<option value="">'+first+'</option>'+opts.map(function(o){var v=Array.isArray(o)?o[0]:o,t=Array.isArray(o)?o[1]:o;return '<option value="'+esc(v)+'">'+esc(t)+'</option>'}).join('')}
var phOpts=D.phases.length>1?D.phases:[];
var eqOpts=D.eq_order.map(function(c){return [c,lab(c)]}),coOpts=D.co_order.map(function(c){return [c,lab(c)]});
var rvOpts=[['sim','Revisão necessária'],['nao','Sem revisão']];
fill('#fph','Todas as fases',phOpts);fill('#fdi','Todas as disciplinas',discs);fill('#feq','Toda equivalência',eqOpts);fill('#frv','Toda revisão',rvOpts);
fill('#eph','Todas as fases',phOpts);fill('#edi','Todas as disciplinas',discs);fill('#eeq','Toda equivalência',eqOpts);fill('#eco','Toda cobertura',coOpts);fill('#erv','Toda revisão',rvOpts);
if(!phOpts.length){['#fph','#eph'].forEach(function(s){$(s).style.display='none'})}

var pass=function(g,f){return(!f.q||g._s.indexOf(norm(f.q))>=0)&&(!f.ph||g.ph===f.ph)&&(!f.di||g.di===f.di)&&(!f.eq||g.eq===f.eq)&&(!f.co||g.co===f.co)&&(!f.rv||(f.rv==='sim')===!!g.rv)};
var count=function(arr,key){var o={};arr.forEach(function(g){o[g[key]]=(o[g[key]]||0)+1});return o};
var scope=function(){return D.scopes[F.ph||'all']||D.scopes[Object.keys(D.scopes)[0]]};

function bars(entries,cls){var max=Math.max.apply(null,entries.map(function(e){return e.v}).concat([1]));
 return entries.length?'<div class="bars">'+entries.map(function(e){return '<div class="bar '+(cls||'')+'"><span class="lb" title="'+esc(e.l)+'">'+esc(e.l)+'</span><span class="tr"><span class="fl" style="width:'+(e.v/max*100)+'%;background:'+e.c+'"></span></span><span class="vl">'+(e.t||num(e.v))+'</span></div>'}).join('')+'</div>':'<p class="empty">Nenhum grupo neste recorte.</p>'}

function header(){var f=D.files.length>1?D.files.length+' arquivos analisados':(D.files[0]||'');var m='<b>'+esc(f)+'</b><div>Processado em '+new Date(D.generated_at).toLocaleString('pt-BR')+'</div>';
 if(!D.has_prices)m+='<div>Base sem preços: análise exclusivamente técnica</div>';else if(D.no_price_suppliers.length)m+='<div>Sem preços: '+esc(D.no_price_suppliers.join(', '))+'</div>';
 if(D.files.length>1)m+='<div>'+esc(D.files.join(', '))+'</div>';$('#heroMeta').innerHTML=m}

function kpis(rec){var n=rec.length,c=function(f){return rec.filter(f).length},p=function(x){return n?pct(x/n):'—'};
 var eqv=c(function(g){return g.eq==='EQUIVALENTE'}),neq=c(function(g){return g.eq==='NAO_EQUIVALENTE'}),tres=c(function(g){return g.co==='PRESENTE_NOS_TRES'}),
 cmp=c(function(g){return g.cm.indexOf('COMPARAVEL_')===0&&g.cm!=='NAO_COMPARAVEL'}),rv=c(function(g){return g.rv});
 $('#recorte').textContent=num(n)+' grupos no recorte atual de '+num(G.length)+' grupos analisados.';
 var cards=[['Grupos comparados',num(n),n===G.length?'Resultado consolidado':'Recorte filtrado'],['Equivalentes',num(eqv),p(eqv)+' do recorte'],['Não equivalentes',num(neq),p(neq)+' do recorte'],
  ['Cobertura nos três',num(tres),p(tres)+' do recorte'],['Comparáveis',num(cmp),p(cmp)+' com algum nível'],['Revisão humana',num(rv),p(rv)+' do recorte']];
 $('#kpis').innerHTML=cards.map(function(k){return '<div class="kpi"><div class="l">'+k[0]+'</div><div class="v">'+k[1]+'</div><div class="s">'+k[2]+'</div></div>'}).join('');
 var ce=count(rec,'eq');$('#eqBars').innerHTML=bars(Object.keys(ce).sort(function(a,b){return ce[b]-ce[a]}).map(function(k){return {l:lab(k),v:ce[k],c:ES[k]||'#6b7a90'}}));
 var cd=count(rec,'di');$('#diBars').innerHTML=bars(Object.keys(cd).sort(function(a,b){return cd[b]-cd[a]}).map(function(k,i){return {l:k,v:cd[k],c:DC[i%DC.length]}}),'narrow')}

function suppliers(){var sc=scope();$('#supCards').innerHTML=sc.suppliers.map(function(s,i){var ap=s.input_records?pct(s.grouped_records/s.input_records):'—';
 var rows=[['Registros de entrada',num(s.input_records)],['Registros agrupados',num(s.grouped_records)],['Registros excluídos',num(s.excluded_records)],['Aproveitamento',ap]];
 if(D.has_prices&&s.has_prices){rows.push(['Valor analisado',brlS(s.analyzed_value)],['Menor preço em',num(s.lowest_price_count)+' grupos'])}
 return '<div class="sup"><h4><span class="dot" style="background:'+D.colors[D.suppliers.indexOf(s.supplier)%D.colors.length]+'"></span>'+esc(s.supplier)+'</h4><dl>'+rows.map(function(r){return '<div><dt>'+r[0]+'</dt><dd>'+r[1]+'</dd></div>'}).join('')+'</dl></div>'}).join('')}

function pricing(){var el=$('#pricing');if(!D.has_prices){el.innerHTML='';return}
 var sc=scope(),f=sc.funnel,ops=D.opportunities.filter(function(o){return!F.ph||o.phase===F.ph}),h='';
 if(sc.total_excess>0)h+='<div class="price-hero"><div>Potencial de negociação</div><div class="big">Até <b>'+brlS(sc.total_excess)+'</b></div><p>Quanto se reduziria se cada fornecedor igualasse o menor preço nos '+num(f.price_compared)+' serviços comparados lado a lado. É um teto para a negociação, não uma economia garantida.</p></div>';
 var priced=sc.suppliers.filter(function(s){return s.has_prices}).sort(function(a,b){return a.analyzed_value-b.analyzed_value});
 if(priced.length){var top=Math.max.apply(null,priced.map(function(s){return s.analyzed_value}).concat([1]));
  h+='<section class="card"><h3>Ranking das propostas</h3><p class="muted">Valor dos itens analisados de cada proposta, do menor para o maior.</p><div class="rank">'+priced.map(function(s,i){var c=D.colors[D.suppliers.indexOf(s.supplier)%D.colors.length];
  return '<div class="rk" style="--c:'+c+'"><b>'+(i+1)+'º '+esc(s.supplier)+'</b>'+(s.supplier===sc.cheapest_supplier?' <span class="tag good">menor valor</span>':'')+'<div class="v">'+brl(s.analyzed_value)+'</div><div class="bar"><span></span><span class="tr"><span class="fl" style="width:'+(s.analyzed_value/top*100)+'%;background:'+c+'"></span></span><span></span></div><ul><li>Mais barato em <b>'+num(s.lowest_price_count)+'</b> de '+num(f.price_compared)+' serviços comparados</li><li>'+(s.excess_over_lowest?'Cobra <b>'+brl(s.excess_over_lowest)+'</b> acima do menor preço':'Não cobra acima do menor preço')+'</li></ul></div>'}).join('')+'</div></section>'}
 if(ops.length)h+='<section class="card"><h3>Maiores oportunidades de negociação</h3><p class="muted">Onde um fornecedor cobra mais do que outro pelo mesmo serviço. Comece a negociação por aqui.</p><div class="table-wrap"><table><thead><tr><th>Grupo</th><th>Serviço</th><th>Fornecedor</th><th class="num">Preço</th><th class="num">Menor preço</th><th>Quem tem o menor</th><th class="num">Excedente</th></tr></thead><tbody>'
  +ops.slice(0,10).map(function(o){return '<tr><td class="id">'+esc(o.group_id)+'</td><td>'+esc(o.description)+'</td><td>'+esc(o.supplier)+'</td><td class="num">'+brl(o.supplier_price)+'</td><td class="num">'+brl(o.lowest_price)+'</td><td>'+esc(o.lowest_price_supplier)+'</td><td class="num hot">'+brl(o.excess)+'</td></tr>'}).join('')+'</tbody></table></div></section>';
 el.innerHTML=h}

function explorer(rec){var rows=rec.filter(function(g){return pass(g,E)});var pages=Math.max(1,Math.ceil(rows.length/PAGE));if(page>=pages)page=pages-1;
 $('#exCount').textContent=num(rows.length)+' grupos encontrados';
 $('#tbody').innerHTML=rows.slice(page*PAGE,page*PAGE+PAGE).map(function(g){var i=G.indexOf(g);
  return '<tr class="row" data-i="'+i+'"><td class="id">'+esc(g.id)+'</td><td><div class="t">'+esc(g.de)+'</div><div class="sub">'+esc((g.ca?g.ca+' · ':'')+g.ph)+'</div></td><td>'+esc(g.di)+'</td><td>'+tag(g.eq)+'</td><td>'+tag(g.co)+'</td><td>'+tag(g.cm)+'</td><td class="score">'+num(g.sc)+'%</td><td>'+(g.rv?'<span class="tag bad">Necessária</span>':'<span class="tag neutral">Dispensada</span>')+'</td></tr>'}).join('')||'<tr><td colspan="8" class="empty" style="padding:20px">Nenhum grupo com esses filtros.</td></tr>';
 $('#pageInfo').textContent='Página '+(page+1)+' de '+pages;$('#prev').disabled=page===0;$('#next').disabled=page>=pages-1}

function notes(){var phs=F.ph?[F.ph]:Object.keys(D.divergences),multi=D.phases.length>1,out=[];
 phs.forEach(function(p){(D.divergences[p]||[]).forEach(function(d){out.push((multi?'<b>'+esc(p)+':</b> ':'')+esc(d))})});
 $('#divs').innerHTML=out.length?out.map(function(x){return '<li>'+x+'</li>'}).join(''):'<li>Nenhuma divergência de escopo apontada pela IA.</li>';
 var l=D.limitations.map(function(x){return '<li>'+esc(x)+'</li>'});
 var al=D.alerts.filter(function(a){return!F.ph||a.phase===F.ph});if(al.length)l.push('<li><b>'+num(al.length)+' alerta(s) de conciliação:</b> '+esc(al.slice(0,5).map(function(a){return a.description}).join(' · '))+(al.length>5?'…':'')+'</li>');
 $('#lims').innerHTML=l.join('')}

function render(){var rec=G.filter(function(g){return pass(g,F)});kpis(rec);suppliers();pricing();explorer(rec);notes()}

function bind(id,obj,key,ev){$(id).addEventListener(ev||'input',function(e){obj[key]=e.target.value;page=0;render()})}
bind('#fq',F,'q');bind('#fph',F,'ph','change');bind('#fdi',F,'di','change');bind('#feq',F,'eq','change');bind('#frv',F,'rv','change');
bind('#eq_q',E,'q');bind('#eph',E,'ph','change');bind('#edi',E,'di','change');bind('#eeq',E,'eq','change');bind('#eco',E,'co','change');bind('#erv',E,'rv','change');
function clear(obj,map){Object.keys(obj).forEach(function(k){obj[k]=''});Object.keys(map).forEach(function(id){$(id).value=''});page=0;render()}
$('#fclear').onclick=function(){clear(F,{'#fq':1,'#fph':1,'#fdi':1,'#feq':1,'#frv':1})};
$('#eclear').onclick=function(){clear(E,{'#eq_q':1,'#eph':1,'#edi':1,'#eeq':1,'#eco':1,'#erv':1})};
$('#prev').onclick=function(){page=Math.max(0,page-1);render();$('#explorer').scrollIntoView({block:'start'})};
$('#next').onclick=function(){page++;render();$('#explorer').scrollIntoView({block:'start'})};
$('#print').onclick=function(){window.print()};

$('#tbody').addEventListener('click',function(e){var tr=e.target.closest('tr.row');if(!tr)return;var nx=tr.nextElementSibling;if(nx&&nx.classList.contains('detail')){nx.remove();return}
 var g=G[+tr.dataset.i],h='<h5>Justificativa técnica</h5><p>'+esc(g.ra||'—')+'</p>';
 if(g.rv)h+='<h5>Motivos da revisão</h5><ul>'+g.rs.map(function(x){return '<li>'+esc(x)+'</li>'}).join('')+'</ul>';
 h+='<h5>Fornecedores com item neste grupo</h5><div class="vals">'+D.suppliers.map(function(s,i){var v=g.v[i],pr=g.pr.indexOf(s)>=0;return '<span class="'+(g.lo===i?'low':'')+'">'+esc(s)+': '+(pr?(D.has_prices?brl(v):'presente'):'não localizado')+'</span>'}).join('')+'</div>';
 if(D.has_prices)h+='<h5>Base de comparação</h5><p>'+esc(lab(g.ba))+'</p>';
 var d=document.createElement('tr');d.className='detail';d.innerHTML='<td colspan="8">'+h+'</td>';tr.after(d)});

var GL=[['Grupo','Um serviço: junta o item correspondente de cada fornecedor, mesmo com nome ou código diferente.'],['Equivalência','Quão parecidos são os itens do grupo, segundo a IA: equivalente, composta, parcial, possível ou não equivalente.'],
 ['Cobertura','Em quantos fornecedores o serviço foi localizado (três, dois, apenas um ou indeterminada).'],['Comparabilidade','Se dá para comparar os preços do grupo e de que forma (direta, por composição, após conversão ou com ressalvas).'],
 ['Confiança','Score de 0 a 100 do agrupamento. É uma avaliação heurística, não uma probabilidade.'],['Revisão humana','Grupo em que a IA ficou em dúvida; a equipe técnica deve confirmar antes de usar.'],
 ['Aproveitamento','Parcela dos registros de entrada do fornecedor que entrou em grupos (o restante é categoria, subtotal ou total).']];
$('#glossaryList').className='gl';$('#glossaryList').innerHTML=GL.map(function(x){return '<dt>'+x[0]+'</dt><dd>'+x[1]+'</dd>'}).join('');
$('#gloss').onclick=function(){$('#glossary').showModal()};$('#gclose').onclick=function(){$('#glossary').close()};
$('#foot').innerHTML='<b>'+esc(D.result)+'</b> · modelo: '+esc(D.model)+'<br>A equivalência técnica é proposta por modelo de linguagem; preços e quantidades vêm sempre da base original. Os pontos marcados para conferência devem ser confirmados antes de qualquer decisão.';
header();render();
})();
"""
