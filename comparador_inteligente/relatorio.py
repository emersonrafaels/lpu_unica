"""Relatório HTML do resultado (arquivo único, sem dependências externas) para enviar aos stakeholders.

Gerado junto com o Excel em toda execução (saida/BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>/<mesmo nome>.html) e exportável pelo painel web.
"""

from __future__ import annotations

import base64
import json
from html import escape
from pathlib import Path
from typing import Any

from .metricas import CLASSIFICACOES, COBERTURAS, resumo
from .nomes import nome_da_analise
from .schemas import AnaliseConsolidada

LOGO = Path(__file__).resolve().parent / "assets" / "itau.png"

ROTULOS = {
    "EQUIVALENTE": "Equivalente", "EQUIVALENCIA_COMPOSTA": "Equivalência composta", "PARCIALMENTE_EQUIVALENTE": "Parcialmente equivalente",
    "POSSIVEL_EQUIVALENCIA": "Possível equivalência", "NAO_EQUIVALENTE": "Não equivalente",
    "PRESENTE_NOS_TRES": "Presente em todos", "PRESENTE_EM_DOIS": "Presente em dois", "EXCLUSIVO_DE_UM": "Exclusivo de um",
    "COBERTURA_INDETERMINADA": "Cobertura indeterminada",
    "COMPARAVEL_DIRETAMENTE": "Comparável diretamente", "COMPARAVEL_POR_COMPOSICAO": "Comparável por composição",
    "COMPARAVEL_APOS_CONVERSAO": "Comparável após conversão", "COMPARAVEL_COM_RESSALVAS": "Comparável com ressalvas", "NAO_COMPARAVEL": "Não comparável",
    "PRECO_UNITARIO": "Preço unitário", "VALOR_TOTAL": "Valor total", "NAO_COMPARADO": "Não comparado",
}
# verde = equivalente/presente em todos; âmbar = parcial/indeterminado; vermelho = exclusivo; cinza = não equivalente
TOM = {
    "EQUIVALENTE": "bom", "EQUIVALENCIA_COMPOSTA": "bom", "PARCIALMENTE_EQUIVALENTE": "atencao", "POSSIVEL_EQUIVALENCIA": "atencao",
    "NAO_EQUIVALENTE": "neutro", "PRESENTE_NOS_TRES": "bom", "PRESENTE_EM_DOIS": "atencao", "COBERTURA_INDETERMINADA": "atencao",
    "EXCLUSIVO_DE_UM": "critico",
}
CORES_FORN = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)"]


def _e(v: Any) -> str:
    return escape("" if v is None else str(v))


def _moeda(v: float | None) -> str:
    if v is None:
        return "—"
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'−' if v < 0 else ''}R$ {s}"


def _num(v: float | None, casas: int = 0) -> str:
    if v is None:
        return "—"
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(v: float | None) -> str:
    return "—" if v is None else _num(v * 100, 1) + "%"


def _tag(cod: str) -> str:
    return f'<span class="tag {TOM.get(cod, "neutro")}">{_e(ROTULOS.get(cod, cod))}</span>'


def _tabela(cab: list[str], linhas: list[list[str]], num: set[int] = frozenset(), vazio: str = "Nada a mostrar.", filtro: bool = False) -> str:
    if not linhas:
        return f'<p class="vazio">{_e(vazio)}</p>'
    th = "".join(f'<th class="{"num" if i in num else ""}">{_e(c)}</th>' for i, c in enumerate(cab))
    trs = "".join("<tr>" + "".join(f'<td class="{"num" if i in num else ""}">{c}</td>' for i, c in enumerate(l)) + "</tr>" for l in linhas)
    busca = '<input class="filtro" type="search" placeholder="Filtrar esta tabela…" aria-label="Filtrar tabela">' if filtro else ""
    return f'{busca}<div class="tabela"><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>'


def _barras(itens: list[tuple[str, float | None, str]], fmt=_moeda) -> str:
    """Barras horizontais (rótulo, valor, cor) com o valor escrito ao lado."""
    maximo = max((v or 0 for _, v, _ in itens), default=0) or 1
    linhas = "".join(
        f'<div class="barra"><span class="rot">{_e(r)}</span><span class="trilho"><span class="fill" style="width:{(v or 0) / maximo * 100:.1f}%;background:{c}"></span></span>'
        f'<span class="val">{fmt(v)}</span></div>' for r, v, c in itens)
    return f'<div class="barras">{linhas}</div>'


def _empilhada(contagem: dict[str, int], ordem: list[str]) -> str:
    total = sum(contagem.values()) or 1
    partes = "".join(f'<span class="seg {TOM.get(k, "neutro")}" style="width:{contagem.get(k, 0) / total * 100:.2f}%" title="{_e(ROTULOS.get(k, k))}: {contagem.get(k, 0)}"></span>'
                     for k in ordem if contagem.get(k))
    legenda = "".join(f'<span class="leg"><span class="pt {TOM.get(k, "neutro")}"></span>{_e(ROTULOS.get(k, k))} <b>{contagem.get(k, 0)}</b></span>'
                      for k in ordem if contagem.get(k))
    return f'<div class="empilhada">{partes}</div><div class="legenda">{legenda}</div>'


def _kpi(rotulo: str, valor: str, sub: str = "") -> str:
    return f'<div class="kpi"><div class="kpi-r">{_e(rotulo)}</div><div class="kpi-v">{valor}</div>' + (f'<div class="kpi-s">{sub}</div>' if sub else "") + "</div>"


def gerar_html(analise: AnaliseConsolidada, titulo: str = "Comparativo de propostas") -> str:
    r = resumo(analise)
    g = r["geral"]
    cor = {f: CORES_FORN[i % len(CORES_FORN)] for i, f in enumerate(analise.fornecedores)}
    logo = f'<img src="data:image/png;base64,{base64.b64encode(LOGO.read_bytes()).decode()}" alt="Itaú" width="40" height="40">' if LOGO.exists() else ""

    secoes: list[str] = []
    sem_preco = [f["fornecedor"] for pf in r["por_fase"] for f in pf["fornecedores"] if not f["tem_precos"]]
    aviso = ""
    if not r["possui_precos"]:
        aviso = ('<div class="aviso"><b>Base sem preços: análise só técnica.</b> As bases trazem quantidades, mas não valor unitário nem valor '
                 "total. O relatório mostra equivalência, cobertura e diferenças de escopo entre os fornecedores; menor preço, oportunidades "
                 "e conciliação de valores não se aplicam.</div>")
    elif sem_preco:
        aviso = (f'<div class="aviso"><b>Fornecedor(es) sem preços:</b> {_e(", ".join(dict.fromkeys(sem_preco)))}. Eles entram na '
                 "equivalência técnica, mas não na comparação de preços.</div>")
    if len(r["arquivos_origem"]) > 1:
        aviso += (f'<div class="aviso info"><b>{len(r["arquivos_origem"])} bases analisadas juntas:</b> '
                  f'{_e(", ".join(r["arquivos_origem"]))}. A aba Rastreabilidade do Excel indica o arquivo de origem de cada registro.</div>')
    secoes.append('<section id="visao"><h2>Visão geral</h2>' + aviso + '<div class="kpis">' + "".join([
        _kpi("Registros analisados", _num(g["registros"]), f'{_num(g["registros_agrupados"])} em grupos comparativos'),
        _kpi("Grupos comparativos", _num(g["grupos"]), f'{_num(g["grupos_comparados"])} com preço comparado'),
        _kpi("Equivalentes", _num(g["equivalentes"]), f'{_num(g["presentes_em_todos"])} presentes em todos os fornecedores'),
        _kpi("Itens exclusivos", _num(g["exclusivos"]), "localizados em um só fornecedor"),
        _kpi("Validação humana", _num(g["validacao_humana"]), f'{_num(g["alertas"])} alertas de conciliação'),
        _kpi("Excedente sobre o menor preço", _moeda(g["excedente_total"]), "soma dos itens comparáveis acima do menor preço")
        if r["possui_precos"] else _kpi("Excedente sobre o menor preço", "—", "base sem preços"),
    ]) + "</div></section>")

    for pf in r["por_fase"]:
        fid = "fase-" + "".join(ch if ch.isalnum() else "-" for ch in pf["fase"].lower())
        forns = pf["fornecedores"]
        menor = min((f for f in forns if f["valor_analisado"] and f["tem_precos"]), key=lambda f: f["valor_analisado"], default=None)
        sp = '<span class="muted">sem preços</span>'
        linhas = [[
            f'<span class="pt" style="background:{cor[f["fornecedor"]]}"></span>{_e(f["fornecedor"])}' + (' <span class="tag bom">menor valor</span>' if menor and f is menor else ""),
            _moeda(f["valor_analisado"]) if f["tem_precos"] else sp, _moeda(f["total_declarado"]) if f["tem_precos"] else sp,
            f'<span class="{"alerta" if f["diferenca_declarado"] else ""}">{_moeda(f["diferenca_declarado"])}</span>' if f["tem_precos"] else sp,
            _num(f["grupos_presente"]), _num(f["exclusivos"]), _pct(f["pct_comparavel"]) if f["tem_precos"] else sp, _num(f["vezes_menor_preco"]),
            _moeda(f["excedente_sobre_menor_preco"]) if f["tem_precos"] else sp,
        ] for f in forns]
        if r["possui_precos"]:
            grafico = ('<h3>Valor das propostas (itens analisados)</h3>'
                       + _barras([(f["fornecedor"], f["valor_analisado"] if f["tem_precos"] else None, cor[f["fornecedor"]]) for f in forns]))
        else:
            grafico = ('<h3>Itens comparados por fornecedor</h3>'
                       + _barras([(f["fornecedor"], f["registros_agrupados"], cor[f["fornecedor"]]) for f in forns], fmt=lambda v: _num(v)))
        secoes.append(
            f'<section id="{fid}"><h2>{_e(pf["fase"])}</h2>'
            f'<p class="sub">{_num(pf["grupos"])} grupos comparativos · {_num(pf["grupos_comparados"])} com preço comparado · '
            f'score médio {_num(pf["score_medio"], 1)} · {_num(pf["validacao_humana"])} para validação humana · {_num(pf["alertas"])} alertas</p>'
            '<div class="duas"><div class="card">' + grafico
            + '</div><div class="card"><h3>Equivalência técnica dos grupos</h3>' + _empilhada(pf["por_classificacao"], CLASSIFICACOES)
            + '<h3 style="margin-top:18px">Cobertura entre fornecedores</h3>' + _empilhada(pf["por_cobertura"], COBERTURAS) + "</div></div>"
            + '<div class="card"><h3>Indicadores por fornecedor</h3>'
            + _tabela(["Fornecedor", "Valor analisado", "Total declarado", "Analisado − declarado", "Grupos presentes", "Exclusivos",
                       "% comparável", "Vezes com menor preço", "Excedente sobre o menor preço"], linhas, num=set(range(1, 9)))
            + "</div></section>")

    ops = r["oportunidades"][:15]
    secoes.append('<section id="oportunidades"><h2>Maiores oportunidades de negociação</h2>'
                  '<p class="sub">Quanto cada fornecedor cobra acima do menor preço comparável do mesmo grupo (preço × quantidade do próprio fornecedor). '
                  'Só entram grupos equivalentes com a mesma base de comparação.</p><div class="card">' + _tabela(
                      ["Fase", "Grupo", "Serviço", "Fornecedor", "Base", "Preço do fornecedor", "Menor preço", "Fornecedor com menor preço", "Diferença", "Excedente"],
                      [[_e(o["fase"]), f'<span class="mono">{_e(o["id_grupo"])}</span>', _e(o["descricao"]), _e(o["fornecedor"]), _e(ROTULOS.get(o["base"], o["base"])),
                        _moeda(o["preco_fornecedor"]), _moeda(o["menor_preco"]), _e(o["fornecedor_menor_preco"]), _pct(o["diferenca_percentual"]),
                        f'<b>{_moeda(o["excedente"])}</b>'] for o in ops], num={5, 6, 8, 9}, vazio="Nenhum grupo comparável com diferença de preço.")
                  + "</div></section>")

    secoes.append('<section id="divergencias"><h2>Maiores diferenças de preço entre fornecedores</h2><div class="card">' + _tabela(
        ["Fase", "Grupo", "Serviço", "Classificação", "Base", "Menor preço", "Fornecedor com menor preço", "Maior × menor"],
        [[_e(d["fase"]), f'<span class="mono">{_e(d["id_grupo"])}</span>', _e(d["descricao"]), _tag(d["classificacao"]), _e(ROTULOS.get(d["base"], d["base"])),
          _moeda(d["menor_preco"]), _e(d["fornecedor_menor_preco"]), f'<b>{_pct(d["diferenca_percentual"])}</b>'] for d in r["maiores_divergencias"]],
        num={5, 7}, vazio="Sem grupos com preço comparado.") + "</div></section>")

    excl = sorted(r["exclusivos"], key=lambda x: -(x["valor_total"] or 0))
    secoes.append('<section id="exclusivos"><h2>Itens exclusivos</h2><p class="sub">Itens localizados em apenas um fornecedor. '
                  'Não significa omissão: o serviço pode estar incorporado em outro item, agrupado ou fora do escopo (veja a hipótese).</p><div class="card">'
                  + _tabela(["Fase", "Fornecedor", "Item", "Descrição original", "Qtd", "Un", "Valor total", "Cobertura", "Hipótese para a ausência"],
                            [[_e(x["fase"]), _e(x["fornecedor"]), f'<span class="mono">{_e(x["id_item"])}</span>', _e(x["descricao"]), _num(x["qtd"], 2),
                              _e(x["unidade"]), _moeda(x["valor_total"]), _tag(x["cobertura"]), _e(x["justificativa"] or "—")] for x in excl],
                            num={4, 6}, vazio="Nenhum item exclusivo.", filtro=len(excl) > 15) + "</div></section>")

    secoes.append('<section id="validacao"><h2>Pontos para validação humana</h2><div class="card">' + _tabela(
        ["Fase", "Grupo", "Serviço", "Classificação", "Comparabilidade", "Score", "Motivos"],
        [[_e(v["fase"]), f'<span class="mono">{_e(v["id_grupo"])}</span>', _e(v["descricao"]), _tag(v["classificacao"]),
          _e(ROTULOS.get(v["comparabilidade"], v["comparabilidade"])), _num(v["score"]), "<br>".join(_e(m) for m in v["motivos"]) or "—"] for v in r["validacao_humana"]],
        num={5}, vazio="Nenhum grupo exige validação humana.", filtro=len(r["validacao_humana"]) > 15) + "</div>"
        + '<h3>Alertas de conciliação</h3><div class="card">' + _tabela(
            ["Fase", "Fornecedor", "Tipo", "Descrição", "Registros"],
            [[_e(a["fase"]), _e(a["fornecedor"] or "—"), f'<span class="mono">{_e(a["tipo"])}</span>', _e(a["descricao"]), _e(", ".join(a["ids_registros"]))]
             for a in r["alertas"]], vazio="Nenhum alerta.") + "</div></section>")

    escopo = [(f, d) for f, ds in r["divergencias_escopo_modelo"].items() for d in ds]
    if escopo:
        secoes.append('<section id="escopo"><h2>Principais divergências de escopo</h2><div class="card"><ul>'
                      + "".join(f"<li><b>{_e(f)}:</b> {_e(d)}</li>" for f, d in escopo) + "</ul></div></section>")

    detalhe = []
    for fase in analise.fases:
        linhas = []
        for gr in (x for x in analise.grupos if x.fase == fase):
            valores = []
            for forn in analise.fornecedores:
                fn = next((x for x in gr.fornecedores if x.nome_fornecedor == forn), None)
                if fn is None or fn.status_cobertura != "PRESENTE":
                    valores.append('<span class="muted">não localizado</span>')
                else:
                    v = fn.valores_unitarios[0] if gr.base_comparacao == "PRECO_UNITARIO" and fn.valores_unitarios else fn.valor_total_composicao
                    destaque = gr.fornecedor_menor_preco == forn
                    valores.append(f'<span class="{"menor" if destaque else ""}">{_moeda(v)}</span>')
            linhas.append([f'<span class="mono">{_e(gr.id_grupo_comparacao)}</span>', _e(gr.disciplina), _e(gr.descricao_padronizada), _tag(gr.classificacao_equivalencia),
                           _tag(gr.classificacao_cobertura), _e(ROTULOS.get(gr.base_comparacao, gr.base_comparacao)), *valores,
                           _pct(gr.diferenca_percentual_maior_menor), _num(gr.score_confianca)])
        n = len(analise.fornecedores)
        detalhe.append(f'<details><summary>{_e(fase)} · {len(linhas)} grupos</summary>' + _tabela(
            ["Grupo", "Disciplina", "Serviço", "Equivalência", "Cobertura", "Base", *analise.fornecedores, "Maior × menor", "Score"], linhas,
            num=set(range(6, 8 + n)), filtro=True) + "</details>")
    secoes.append('<section id="detalhe"><h2>Todos os grupos comparativos</h2><p class="sub">Valores pela base de comparação do grupo '
                  '(preço unitário ou valor total da composição); o menor preço aparece em destaque. O detalhamento por item está no Excel.</p>'
                  + "".join(detalhe) + "</section>")

    secoes.append('<section id="limitacoes"><h2>Limitações da análise</h2><ul class="lim">' + "".join(f"<li>{_e(x)}</li>" for x in r["limitacoes"]) + "</ul></section>")

    nav = "".join(f'<a href="#{i}">{_e(t)}</a>' for i, t in [("visao", "Visão geral")] + [
        ("fase-" + "".join(ch if ch.isalnum() else "-" for ch in f.lower()), f) for f in analise.fases] + [
        ("oportunidades", "Oportunidades"), ("divergencias", "Diferenças de preço"), ("exclusivos", "Exclusivos"), ("validacao", "Validação"),
        ("detalhe", "Todos os grupos")])
    meta = json.dumps({"base": analise.base_origem, "gerado_em": analise.gerado_em}, ensure_ascii=False)
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(nome_da_analise(analise))}</title>
<meta name="comparador-inteligente" content='{_e(meta)}'>
<style>{CSS}</style>
</head>
<body>
<header class="topo"><div class="topo-in">{logo}<div><div class="marca">Comparador Inteligente de Orçamentos · Match Contextual</div>
<h1>{_e(titulo)}</h1><p class="meta"><b class="mono">{_e(nome_da_analise(analise))}</b> · base: <b>{_e(analise.base_origem)}</b> · fornecedores: {_e(", ".join(analise.fornecedores))} ·
gerado em {_e(analise.gerado_em.replace("T", " "))} · modelo: {_e(analise.modelo)}</p></div></div>
<nav>{nav}</nav></header>
<main>{"".join(secoes)}</main>
<footer>Comparador Inteligente de Orçamentos · Match Contextual — a equivalência técnica é proposta por modelo de linguagem; preços e quantidades vêm da base original.
Os pontos marcados para validação humana devem ser confirmados antes de qualquer decisão.</footer>
<script>{JS}</script>
</body>
</html>"""


def salvar_html(analise: AnaliseConsolidada, caminho: Path) -> Path:
    caminho.write_text(gerar_html(analise), encoding="utf-8")
    return caminho


CSS = """
:root{--bg:#eef2f6;--sf:#fff;--sf2:#f5f7fa;--bd:#d5dde7;--tx:#12233f;--tx2:#3b4a60;--mu:#5e6b7e;--ac:#2450b8;--ac-s:#e3eafa;
--bom:#23784f;--bom-s:#e3f2ea;--at:#a66d07;--at-s:#fdf1dc;--cr:#b42a1f;--cr-s:#fbefed;--ne:#9aa5b5;--ne-s:#eef1f5;
--s1:#2450b8;--s2:#d9692e;--s3:#1b9a6c;--s4:#8a4fc4;--s5:#c23a6e;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#0d1626;--sf:#14203a;--sf2:#18264a;--bd:#2a3a5c;--tx:#e6ecf6;--tx2:#c2cde0;--mu:#94a2ba;--ac:#7d9be0;
--ac-s:#1d2f5c;--bom:#5cc495;--bom-s:#173a2c;--at:#e0a842;--at-s:#3d2f12;--cr:#ef7a6e;--cr-s:#45201c;--ne:#7c8aa2;--ne-s:#222f4a;
--s1:#7d9be0;--s2:#f0955e;--s3:#4cc79a;--s4:#b48ae6;--s5:#ef7aa6;color-scheme:dark}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.5 "Segoe UI",system-ui,-apple-system,sans-serif}
.topo{background:var(--sf);border-bottom:1px solid var(--bd);position:sticky;top:0;z-index:2}
.topo-in{max-width:1280px;margin:0 auto;padding:14px 20px 8px;display:flex;gap:14px;align-items:center}
.topo img{border-radius:8px}.marca{font-size:12px;color:var(--ac);font-weight:600;letter-spacing:.02em}
h1{font-size:20px;margin:0}.meta{margin:2px 0 0;color:var(--mu);font-size:12.5px}
nav{max-width:1280px;margin:0 auto;padding:0 20px 8px;display:flex;gap:4px;flex-wrap:wrap}
nav a{font-size:12.5px;color:var(--tx2);text-decoration:none;padding:3px 10px;border-radius:999px;border:1px solid var(--bd)}
nav a:hover{background:var(--ac-s);color:var(--ac)}
main{max-width:1280px;margin:0 auto;padding:8px 20px 40px}section{margin-top:28px;scroll-margin-top:120px}
h2{font-size:18px;margin:0 0 4px}h3{font-size:14px;margin:0 0 10px;color:var(--tx2)}.sub{color:var(--mu);margin:0 0 12px}
.card{background:var(--sf);border:1px solid var(--bd);border-radius:12px;padding:16px;margin-bottom:14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin-top:10px}
.kpi{background:var(--sf);border:1px solid var(--bd);border-radius:12px;padding:14px}.kpi-r{font-size:12px;color:var(--mu)}
.kpi-v{font-size:24px;font-weight:650;margin:2px 0;font-variant-numeric:tabular-nums}.kpi-s{font-size:12px;color:var(--mu)}
.duas{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px}
.barras{display:grid;gap:10px}.barra{display:grid;grid-template-columns:minmax(90px,180px) 1fr auto;gap:10px;align-items:center}
.rot{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.trilho{height:14px;background:var(--sf2);border-radius:4px;overflow:hidden}
.fill{display:block;height:100%;border-radius:4px}.val{font-variant-numeric:tabular-nums;font-size:13px;font-weight:600}
.empilhada{display:flex;height:16px;border-radius:4px;overflow:hidden;background:var(--sf2);gap:2px}.seg{display:block;height:100%}
.legenda{display:flex;flex-wrap:wrap;gap:4px 14px;margin-top:8px;font-size:12.5px;color:var(--tx2)}.leg{display:inline-flex;align-items:center;gap:6px}
.pt{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.bom{background:var(--bom)}.atencao{background:var(--at)}.critico{background:var(--cr)}.neutro{background:var(--ne)}
.tag{display:inline-block;font-size:11.5px;padding:1px 8px;border-radius:999px;white-space:nowrap;font-weight:550}
.tag.bom{background:var(--bom-s);color:var(--bom)}.tag.atencao{background:var(--at-s);color:var(--at)}.tag.critico{background:var(--cr-s);color:var(--cr)}
.tag.neutro{background:var(--ne-s);color:var(--mu)}
.tabela{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;font-weight:600;color:var(--mu);font-size:12px;border-bottom:1px solid var(--bd);padding:7px 8px;white-space:nowrap;background:var(--sf2)}
td{border-bottom:1px solid var(--bd);padding:7px 8px;vertical-align:top}td:first-child,td .mono{white-space:nowrap}.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:12px}.muted{color:var(--mu);font-size:12px}
.aviso{border:1px solid var(--at);background:var(--at-s);border-radius:12px;padding:12px 16px;margin:10px 0;color:var(--tx)}
.aviso.info{border-color:var(--ac);background:var(--ac-s)}
.menor{color:var(--bom);font-weight:650}.alerta{color:var(--cr);font-weight:600}.vazio{color:var(--mu);margin:0}
details{background:var(--sf);border:1px solid var(--bd);border-radius:12px;padding:12px 16px;margin-bottom:10px}
summary{cursor:pointer;font-weight:600}details[open] summary{margin-bottom:10px}
.filtro{width:100%;max-width:340px;padding:6px 10px;border:1px solid var(--bd);border-radius:8px;background:var(--sf);color:var(--tx);margin-bottom:8px}
.lim{color:var(--tx2)}footer{max-width:1280px;margin:0 auto;padding:16px 20px 40px;color:var(--mu);font-size:12px}
@media print{.topo{position:static}nav,.filtro{display:none}details{break-inside:avoid}details:not([open])>*:not(summary){display:block}
body{background:#fff}.card,.kpi{break-inside:avoid}}
@media (max-width:640px){.topo-in,main,nav,footer{padding-left:16px;padding-right:16px}.barra{grid-template-columns:90px 1fr auto}}
"""

JS = """
document.querySelectorAll('.filtro').forEach(function(inp){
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
