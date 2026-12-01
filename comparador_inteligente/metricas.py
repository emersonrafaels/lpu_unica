"""Métricas do resultado (mesma lógica da aba Resumo Executivo do Excel), usadas pelo painel web e pelo relatório HTML."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .consolidar import oportunidades
from .nomes import nome_da_analise
from .schemas import AnaliseConsolidada, GrupoComparacao

CLASSIFICACOES = ["EQUIVALENTE", "EQUIVALENCIA_COMPOSTA", "PARCIALMENTE_EQUIVALENTE", "POSSIVEL_EQUIVALENCIA", "NAO_EQUIVALENTE"]
COBERTURAS = ["PRESENTE_NOS_TRES", "PRESENTE_EM_DOIS", "EXCLUSIVO_DE_UM", "COBERTURA_INDETERMINADA"]
COMPARABILIDADES = ["COMPARAVEL_DIRETAMENTE", "COMPARAVEL_POR_COMPOSICAO", "COMPARAVEL_APOS_CONVERSAO", "COMPARAVEL_COM_RESSALVAS", "NAO_COMPARAVEL"]


def _contagem(grupos: list[GrupoComparacao], campo: str, ordem: list[str]) -> dict[str, int]:
    c = Counter(getattr(g, campo) for g in grupos)
    return {k: c.get(k, 0) for k in ordem} | {k: v for k, v in c.items() if k not in ordem}


def _presente(g: GrupoComparacao, forn: str):
    return next((fn for fn in g.fornecedores if fn.nome_fornecedor == forn and fn.status_cobertura == "PRESENTE"), None)


def exclusivos(analise: AnaliseConsolidada) -> list[dict[str, Any]]:
    """Registros de grupos com um único fornecedor presente (mesmo critério da aba Itens Exclusivos)."""
    out = []
    for g in analise.grupos:
        presentes = [fn for fn in g.fornecedores if fn.status_cobertura == "PRESENTE"]
        if len(presentes) != 1:
            continue
        fn = presentes[0]
        for i, rid in enumerate(fn.ids_registros_originais):
            out.append({
                "fase": g.fase, "fornecedor": fn.nome_fornecedor, "id_registro": rid, "id_item": fn.ids_itens_originais[i],
                "descricao": fn.descricoes_originais[i], "categoria": " / ".join(x for x in (g.categoria, g.subcategoria) if x),
                "qtd": fn.quantidades[i], "unidade": fn.unidades_medida[i] or "", "valor_total": fn.valores_totais[i],
                "id_grupo": g.id_grupo_comparacao, "cobertura": g.classificacao_cobertura,
                "justificativa": " — ".join(x for x in (g.hipotese_ausencia, g.justificativa_ausencia) if x), "score": g.score_confianca,
            })
    return out


def resumo(analise: AnaliseConsolidada, top: int = 15) -> dict[str, Any]:
    """Indicadores gerais, por fase e por fornecedor, mais as listas de destaque (oportunidades, divergências...)."""
    totais = {(t.fase, t.fornecedor): t for t in analise.totais}
    excl = exclusivos(analise)
    ops = oportunidades(analise.grupos)
    por_fase = []
    for fase in analise.fases:
        gs = [g for g in analise.grupos if g.fase == fase]
        forns = []
        for forn in analise.fornecedores:
            t = totais.get((fase, forn))
            if t is None:
                continue
            comparavel = sum(fn.valor_total_composicao or 0 for g in gs if g.base_comparacao != "NAO_COMPARADO" if (fn := _presente(g, forn)))
            com_preco = any(t2.valor_unitario is not None or t2.valor_total is not None
                            for t2 in analise.rastreabilidade if t2.fase == fase and t2.fornecedor == forn)
            forns.append({
                "fornecedor": forn,
                "tem_precos": com_preco,
                "valor_analisado": round(t.valor_agrupado, 2),
                "total_declarado": t.total_declarado,
                "diferenca_declarado": round(t.valor_agrupado - t.total_declarado, 2) if t.total_declarado is not None else None,
                "registros_base": t.qtd_registros_base,
                "registros_agrupados": t.qtd_registros_agrupados,
                "registros_excluidos": t.qtd_registros_base - t.qtd_registros_agrupados,
                "valor_excluidos_com_valor": t.valor_registros_excluidos_com_valor,
                "grupos_presente": sum(1 for g in gs if _presente(g, forn)),
                "exclusivos": sum(1 for x in excl if x["fase"] == fase and x["fornecedor"] == forn),
                "valor_comparavel": round(comparavel, 2),
                "pct_comparavel": comparavel / t.valor_agrupado if t.valor_agrupado else None,
                "vezes_menor_preco": sum(1 for g in gs if g.fornecedor_menor_preco == forn),
                "excedente_sobre_menor_preco": round(sum(o["excedente"] for o in ops if o["fase"] == fase and o["fornecedor"] == forn), 2),
            })
        comparados = [g for g in gs if g.base_comparacao != "NAO_COMPARADO"]
        por_fase.append({
            "fase": fase,
            "grupos": len(gs),
            "grupos_comparados": len(comparados),
            "validacao_humana": sum(g.requer_validacao_humana for g in gs),
            "score_medio": round(sum(g.score_confianca for g in gs) / len(gs), 1) if gs else None,
            "por_classificacao": _contagem(gs, "classificacao_equivalencia", CLASSIFICACOES),
            "por_cobertura": _contagem(gs, "classificacao_cobertura", COBERTURAS),
            "por_comparabilidade": _contagem(gs, "comparabilidade_financeira", COMPARABILIDADES),
            "por_disciplina": dict(Counter(g.disciplina or "—" for g in gs).most_common()),
            "alertas": sum(1 for a in analise.alertas if a.fase == fase),
            "fornecedores": forns,
        })

    divergentes = sorted((g for g in analise.grupos if g.diferenca_percentual_maior_menor is not None),
                         key=lambda g: -(g.diferenca_percentual_maior_menor or 0))
    return {
        "nome": nome_da_analise(analise),
        "possui_precos": analise.possui_precos,
        "arquivos_origem": analise.arquivos_origem or [analise.base_origem],
        "base": analise.base_origem,
        "modelo": analise.modelo,
        "gerado_em": analise.gerado_em,
        "fornecedores": analise.fornecedores,
        "fases": analise.fases,
        "geral": {
            "registros": len(analise.rastreabilidade),
            "registros_agrupados": sum(r.situacao == "AGRUPADO" for r in analise.rastreabilidade),
            "grupos": len(analise.grupos),
            "grupos_comparados": sum(g.base_comparacao != "NAO_COMPARADO" for g in analise.grupos),
            "equivalentes": sum(g.classificacao_equivalencia in ("EQUIVALENTE", "EQUIVALENCIA_COMPOSTA") for g in analise.grupos),
            "presentes_em_todos": sum(g.classificacao_cobertura == "PRESENTE_NOS_TRES" for g in analise.grupos),
            "exclusivos": len(excl),
            "validacao_humana": sum(g.requer_validacao_humana for g in analise.grupos),
            "alertas": len(analise.alertas),
            "score_medio": round(sum(g.score_confianca for g in analise.grupos) / len(analise.grupos), 1) if analise.grupos else None,
            "excedente_total": round(sum(o["excedente"] for o in ops), 2),
        },
        "por_fase": por_fase,
        "oportunidades": ops[: top * 4],
        "maiores_divergencias": [{
            "fase": g.fase, "id_grupo": g.id_grupo_comparacao, "descricao": g.descricao_padronizada, "base": g.base_comparacao,
            "diferenca_percentual": g.diferenca_percentual_maior_menor, "menor_preco": g.menor_preco_comparavel,
            "fornecedor_menor_preco": g.fornecedor_menor_preco, "classificacao": g.classificacao_equivalencia,
        } for g in divergentes[:top]],
        "exclusivos": excl,
        "validacao_humana": [{
            "fase": g.fase, "id_grupo": g.id_grupo_comparacao, "descricao": g.descricao_padronizada, "classificacao": g.classificacao_equivalencia,
            "comparabilidade": g.comparabilidade_financeira, "score": g.score_confianca, "motivos": g.motivos_validacao_humana,
        } for g in analise.grupos if g.requer_validacao_humana],
        "alertas": [a.model_dump() for a in analise.alertas],
        "divergencias_escopo_modelo": analise.divergencias_escopo_modelo,
        "limitacoes": analise.limitacoes,
    }
