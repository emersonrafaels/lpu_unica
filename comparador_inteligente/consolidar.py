"""Consolidação determinística: transforma a resposta do modelo (ids) no JSON final, com valores da base original.

Garantias aplicadas aqui, independentemente do que o modelo responder:
- cada registro aparece em exatamente um lugar (grupo, excluído ou agregador hierárquico);
- registros esquecidos pelo modelo viram grupos "não classificados" com validação humana obrigatória;
- preços, quantidades e descrições vêm da base; ausência de valor fica None (nunca zero);
- menor preço só é apontado quando a comparação financeira é válida (mesma unidade ou composição equivalente);
- totais conciliados com a base e com os totais/subtotais declarados pelos fornecedores.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime

from .loader import Registro
from .schemas import (
    AlertaConciliacao,
    AnaliseConsolidada,
    Divergencia,
    FornecedorNoGrupo,
    GrupoComparacao,
    GrupoLLM,
    RegistroRastreabilidade,
    ResultadoFaseLLM,
    TotaisFornecedorFase,
)

CLASSES_CONFIRMADAS = ("EQUIVALENTE", "EQUIVALENCIA_COMPOSTA")
TOL = 0.005  # 0,5% — abaixo disso não é divergência

_UNIDADES = {
    "m2": "m2", "m²": "m2", "mq": "m2", "metro quadrado": "m2", "metros quadrados": "m2",
    "m3": "m3", "m³": "m3", "metro cubico": "m3", "metros cubicos": "m3",
    "m": "m", "ml": "m", "metro": "m", "metros": "m", "metro linear": "m", "m linear": "m",
    "un": "un", "und": "un", "unid": "un", "unidade": "un", "unidades": "un", "pc": "un", "peca": "un", "pç": "un", "cj": "cj", "conj": "cj", "conjunto": "cj",
    "vb": "vb", "verba": "vb", "gl": "vb", "global": "vb", "vg": "vb", "verba global": "vb", "sv": "vb", "serv": "vb",
    "kg": "kg", "quilograma": "kg", "t": "t", "ton": "t", "tonelada": "t",
    "h": "h", "hr": "h", "hora": "h", "horas": "h", "mes": "mes", "meses": "mes", "dia": "dia", "dias": "dia",
    "l": "l", "litro": "l", "litros": "l", "pt": "pt", "ponto": "pt", "pontos": "pt",
}


def normalizar_unidade(u: str | None) -> str | None:
    if not u:
        return None
    s = unicodedata.normalize("NFKD", u.strip().lower()).encode("ascii", "ignore").decode()  # m² → m2, pç → pc
    s = re.sub(r"\s+", " ", s.replace(".", "")).strip()
    return _UNIDADES.get(s, s)


def _fmt(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _spread(vals: list[float]) -> float | None:
    vals = [v for v in vals if v is not None]
    if len(vals) < 2 or min(vals) <= 0:
        return None
    return (max(vals) - min(vals)) / min(vals)


def _cobertura(presentes: int, total: int, indeterminada: bool) -> str:
    if presentes >= total:
        return "PRESENTE_NOS_TRES"
    if indeterminada:
        return "COBERTURA_INDETERMINADA"
    return "EXCLUSIVO_DE_UM" if presentes == 1 else "PRESENTE_EM_DOIS"


class Consolidador:
    def __init__(self, registros: list[Registro], fornecedores: list[str], fases: list[str], score_minimo: int):
        self.regs = {r.id: r for r in registros}
        self.todos = registros
        self.fornecedores = fornecedores
        self.fases = fases
        self.score_minimo = score_minimo
        self.grupos: list[GrupoComparacao] = []
        self.rastreabilidade: list[RegistroRastreabilidade] = []
        self.totais: list[TotaisFornecedorFase] = []
        self.alertas: list[AlertaConciliacao] = []
        self.divergencias_modelo: dict[str, list[str]] = {}

    # ------------------------------------------------------------------ por fase
    def fase(self, fase: str, res: ResultadoFaseLLM) -> None:
        n_fase = self.fases.index(fase) + 1
        do_bloco = [r for r in self.todos if r.fase == fase]
        forn_fase = [f for f in self.fornecedores if any(r.fornecedor == f for r in do_bloco)]
        candidatos = {r.id for r in do_bloco if not r.agregador}
        agregadores = {r.id for r in do_bloco if r.agregador}
        alocado: dict[str, str] = {}  # id registro → id_grupo do modelo
        grupos_validos: list[tuple[GrupoLLM, list[str], list[str]]] = []  # (grupo, ids, motivos extras)

        for g in res.grupos:
            ids, motivos = [], []
            for rid in dict.fromkeys(i.strip() for i in g.ids_registros):
                if rid not in self.regs or self.regs[rid].fase != fase:
                    self._alerta(fase, "ID_INEXISTENTE_NA_FASE", f"O modelo citou o id '{rid}' no grupo {g.id_grupo}, que não existe nesta fase; ignorado.", [rid])
                elif rid in agregadores:
                    self._alerta(fase, "AGREGADOR_EM_GRUPO", f"Registro agregador '{rid}' citado no grupo {g.id_grupo}; ignorado (seus filhos é que são comparados).", [rid])
                elif rid in alocado:
                    self._alerta(fase, "DUPLA_CONTAGEM_EVITADA",
                                 f"Registro '{rid}' citado nos grupos {alocado[rid]} e {g.id_grupo}; mantido só no primeiro.", [rid], self.regs[rid].fornecedor)
                    motivos.append(f"Registro {rid} também se relaciona com este grupo, mas foi contabilizado no grupo {alocado[rid]} (analisar composição de custos).")
                else:
                    alocado[rid] = g.id_grupo
                    ids.append(rid)
            if ids:
                grupos_validos.append((g, ids, motivos))
            else:
                self._alerta(fase, "GRUPO_VAZIO", f"Grupo {g.id_grupo} ('{g.descricao_padronizada}') ficou sem registros válidos e foi descartado.")

        excluidos: dict[str, tuple[str, str]] = {}
        for e in res.registros_excluidos:
            rid = e.id_registro.strip()
            if rid not in candidatos:
                if rid not in agregadores:
                    self._alerta(fase, "ID_INEXISTENTE_NA_FASE", f"O modelo excluiu o id '{rid}', que não existe nesta fase.", [rid])
                continue
            if rid in alocado:
                self._alerta(fase, "CLASSIFICACAO_CONTRADITORIA", f"Registro '{rid}' aparece em grupo e como excluído; mantido no grupo {alocado[rid]}.", [rid])
                continue
            excluidos[rid] = (e.tipo_registro, e.justificativa)

        # registros que o modelo não classificou → grupos próprios, com validação humana
        for rid in sorted(candidatos - set(alocado) - set(excluidos), key=lambda i: self.regs[i].linha_origem):
            r = self.regs[rid]
            self._alerta(fase, "REGISTRO_NAO_CLASSIFICADO", f"O modelo não classificou o registro '{rid}' ({r.id_item} {r.descricao[:80]}); incluído como item sem correspondência.", [rid], r.fornecedor)
            g = GrupoLLM(
                id_grupo=f"NC-{rid}", disciplina="Não classificado", categoria="Não classificado", subcategoria="",
                natureza="OUTRO", descricao_padronizada=r.descricao, ids_registros=[rid], classificacao_equivalencia="NAO_EQUIVALENTE",
                tipo_relacionamento="1:0", comparabilidade_financeira="NAO_COMPARAVEL", score_confianca=0,
                justificativa_tecnica="Registro não classificado pelo modelo; correspondência não avaliada.", divergencias_identificadas=[],
                cobertura_indeterminada=True, hipotese_ausencia="INDETERMINADO", justificativa_ausencia="Não avaliado pelo modelo.",
                requer_validacao_humana=True, motivo_validacao_humana="Registro não classificado automaticamente.", observacoes_por_fornecedor=[],
            )
            grupos_validos.append((g, [rid], []))
            alocado[rid] = g.id_grupo

        id_final: dict[str, str] = {}
        for seq, (g, ids, motivos) in enumerate(grupos_validos, start=1):
            gc = self._grupo(fase, f"F{n_fase}-G{seq:03d}", g, ids, motivos, forn_fase)
            self.grupos.append(gc)
            for rid in ids:
                id_final[rid] = gc.id_grupo_comparacao

        self._rastrear(fase, do_bloco, id_final, excluidos)
        self._conciliar(fase, do_bloco, forn_fase, id_final, excluidos)
        self.divergencias_modelo[fase] = list(res.principais_divergencias_escopo)

    # ------------------------------------------------------------------ grupo
    def _grupo(self, fase: str, gid: str, g: GrupoLLM, ids: list[str], motivos: list[str], forn_fase: list[str]) -> GrupoComparacao:
        por_forn: dict[str, list[Registro]] = {}
        for rid in ids:
            r = self.regs[rid]
            por_forn.setdefault(r.fornecedor, []).append(r)
        obs = {o.fornecedor.strip().lower(): o.observacao for o in g.observacoes_por_fornecedor}
        fornecedores = []
        for f in forn_fase:
            rs = sorted(por_forn.get(f, []), key=lambda r: r.linha_origem)
            if not rs:
                fornecedores.append(FornecedorNoGrupo(nome_fornecedor=f, status_cobertura="NAO_LOCALIZADO"))
                continue
            totais = [r.valor_total for r in rs]
            com_valor = [v for v in totais if v is not None]
            fornecedores.append(
                FornecedorNoGrupo(
                    nome_fornecedor=f, status_cobertura="PRESENTE",
                    ids_registros_originais=[r.id for r in rs], ids_itens_originais=[r.id_item for r in rs],
                    descricoes_originais=[r.descricao for r in rs], especificacoes_originais=[r.especificacoes for r in rs],
                    unidades_medida=[r.unidade for r in rs], quantidades=[r.qtd for r in rs],
                    valores_unitarios=[r.valor_unitario for r in rs], valores_totais=totais,
                    valor_total_composicao=round(sum(com_valor), 2) if com_valor else None,
                    valor_total_incompleto=bool(com_valor) and len(com_valor) < len(totais),
                    observacoes_tecnicas=obs.get(f.strip().lower(), ""),
                )
            )
        presentes = [f for f in fornecedores if f.status_cobertura == "PRESENTE"]
        motivos = list(motivos)
        divs = [Divergencia(tipo=d.tipo, descricao=d.descricao) for d in g.divergencias_identificadas]
        classe, rel, comp = g.classificacao_equivalencia, g.tipo_relacionamento, g.comparabilidade_financeira
        score = max(0, min(100, int(g.score_confianca)))

        if len(presentes) == 1:
            if classe != "NAO_EQUIVALENTE" or rel != "1:0":
                classe, rel = "NAO_EQUIVALENTE", "1:0"
            comp = "NAO_COMPARAVEL"
        else:
            if rel == "1:0":
                rel = "1:1" if all(len(f.ids_registros_originais) == 1 for f in presentes) else "N:N"
            if rel == "1:1" and any(len(f.ids_registros_originais) > 1 for f in presentes):
                rel = "1:N"
                motivos.append("Relacionamento informado como 1:1, mas há fornecedor com mais de um registro no grupo.")
            if classe == "NAO_EQUIVALENTE":
                motivos.append("Grupo com mais de um fornecedor classificado como não equivalente.")

        # ---- comparação financeira (só com dados originais)
        base, menor, quem, dif = "NAO_COMPARADO", None, None, None
        unicos = all(len(f.ids_registros_originais) == 1 for f in presentes)
        unidades = {normalizar_unidade(f.unidades_medida[0]) for f in presentes} if unicos else set()
        if len(presentes) >= 2 and unicos and len(unidades) > 1 and comp in ("COMPARAVEL_DIRETAMENTE", "COMPARAVEL_POR_COMPOSICAO"):
            divs.append(Divergencia(tipo="UNIDADE_MEDIDA", origem="calculo",
                                    descricao="Unidades diferentes entre fornecedores: " + "; ".join(f"{f.nome_fornecedor}: {f.unidades_medida[0] or '—'}" for f in presentes)))
            motivos.append("Comparação direta informada, mas as unidades de medida diferem; preço não comparado automaticamente.")
            comp = "COMPARAVEL_COM_RESSALVAS"
        if comp == "COMPARAVEL_APOS_CONVERSAO":
            motivos.append("Comparação depende de conversão de unidade; o fator precisa ser validado antes de comparar preços.")
        totais_completos = all(f.valor_total_composicao is not None and not f.valor_total_incompleto for f in presentes)
        # base (ou fornecedores) sem preços: a análise é só técnica; ausência de preço não é motivo de revisão
        algum_preco = any(v is not None for f in presentes for v in (*f.valores_unitarios, *f.valores_totais))
        if len(presentes) >= 2 and classe in CLASSES_CONFIRMADAS:
            direto_unico = comp == "COMPARAVEL_DIRETAMENTE" and unicos and len(unidades) == 1
            if direto_unico and all(f.valores_unitarios[0] is not None for f in presentes):
                base = "PRECO_UNITARIO"
            elif direto_unico:
                sem_vu = [f.nome_fornecedor for f in presentes if f.valores_unitarios[0] is None]
                qtds = {f.quantidades[0] for f in presentes}
                if totais_completos and len(qtds) == 1 and None not in qtds:
                    base = "VALOR_TOTAL"
                    divs.append(Divergencia(tipo="PRECO_UNITARIO", origem="calculo",
                                            descricao=f"Preço unitário não informado por {', '.join(sem_vu)}; comparado pelo valor total (quantidades iguais)."))
                elif algum_preco:
                    motivos.append(f"Preço unitário não informado por {', '.join(sem_vu)} e quantidades diferentes; comparação financeira não realizada.")
            elif comp == "COMPARAVEL_DIRETAMENTE" and not unicos and totais_completos:
                base, comp = "VALOR_TOTAL", "COMPARAVEL_POR_COMPOSICAO"
                motivos.append("Comparação direta informada, mas há fornecedor com mais de um registro; comparado pelo valor total da composição.")
            elif comp == "COMPARAVEL_POR_COMPOSICAO" and totais_completos:
                base = "VALOR_TOTAL"
            elif comp in ("COMPARAVEL_DIRETAMENTE", "COMPARAVEL_POR_COMPOSICAO") and algum_preco:
                motivos.append("Valores ausentes ou incompletos em algum fornecedor; comparação financeira não realizada.")
        if base != "NAO_COMPARADO":
            precos = {f.nome_fornecedor: (f.valores_unitarios[0] if base == "PRECO_UNITARIO" else f.valor_total_composicao) for f in presentes}
            menor = min(precos.values())
            quem = next(n for n, v in precos.items() if v == menor)
            dif = _spread(list(precos.values()))
        divs += self._divergencias_calculadas(presentes, unicos, unidades, base)

        if g.requer_validacao_humana and g.motivo_validacao_humana:
            motivos.insert(0, g.motivo_validacao_humana)
        elif g.requer_validacao_humana:
            motivos.insert(0, "Sinalizado pelo modelo.")
        if score < self.score_minimo:
            motivos.append(f"Score de confiança {score} abaixo do mínimo de {self.score_minimo}.")
        if classe in ("PARCIALMENTE_EQUIVALENTE", "POSSIVEL_EQUIVALENCIA"):
            motivos.append(f"Equivalência classificada como {classe}.")
        motivos = list(dict.fromkeys(m for m in motivos if m))

        return GrupoComparacao(
            id_grupo_comparacao=gid, fase=fase, disciplina=g.disciplina, categoria=g.categoria, subcategoria=g.subcategoria,
            natureza=g.natureza, descricao_padronizada=g.descricao_padronizada, classificacao_equivalencia=classe,
            classificacao_cobertura=_cobertura(len(presentes), len(forn_fase), g.cobertura_indeterminada),
            tipo_relacionamento=rel, comparabilidade_financeira=comp, score_confianca=score,
            justificativa_tecnica=g.justificativa_tecnica, divergencias_identificadas=divs,
            requer_validacao_humana=bool(motivos), motivos_validacao_humana=motivos,
            hipotese_ausencia=g.hipotese_ausencia if len(presentes) < len(forn_fase) else "",
            justificativa_ausencia=g.justificativa_ausencia if len(presentes) < len(forn_fase) else "",
            base_comparacao=base, menor_preco_comparavel=menor, fornecedor_menor_preco=quem,
            diferenca_percentual_maior_menor=round(dif, 6) if dif is not None else None, fornecedores=fornecedores,
        )

    @staticmethod
    def _divergencias_calculadas(presentes: list[FornecedorNoGrupo], unicos: bool, unidades: set, base: str) -> list[Divergencia]:
        """Diferenças de preço unitário, quantidade e valor total, calculadas separadamente a partir da base."""
        out: list[Divergencia] = []
        if len(presentes) < 2:
            return out
        qtd_diverge = False
        if unicos and len(unidades) == 1:
            qtds = [f.quantidades[0] for f in presentes]
            if all(q is not None for q in qtds) and (s := _spread(qtds)) is not None and s > TOL:
                qtd_diverge = True
                out.append(Divergencia(tipo="QUANTITATIVO", origem="calculo",
                                       descricao=f"Quantidades diferentes (variação de {s:.1%}): " + "; ".join(f"{f.nome_fornecedor}: {_fmt(f.quantidades[0])} {f.unidades_medida[0] or ''}".strip() for f in presentes)))
            vus = [f.valores_unitarios[0] for f in presentes]
            if all(v is not None for v in vus) and (s := _spread(vus)) is not None and s > TOL:
                out.append(Divergencia(tipo="PRECO_UNITARIO", origem="calculo",
                                       descricao=f"Preço unitário varia {s:.1%} entre o menor e o maior: " + "; ".join(f"{f.nome_fornecedor}: R$ {_fmt(f.valores_unitarios[0])}" for f in presentes)))
        # valor total só é destacado à parte quando não é mera repetição do preço unitário (quantidades/unidades/composição diferem)
        tots = [f.valor_total_composicao for f in presentes]
        mesma_base_unitaria = unicos and len(unidades) == 1 and not qtd_diverge and all(f.valores_unitarios[0] is not None for f in presentes)
        if all(t is not None for t in tots) and (s := _spread(tots)) is not None and s > TOL and not mesma_base_unitaria:
            out.append(Divergencia(tipo="VALOR_TOTAL", origem="calculo",
                                   descricao=f"Valor total varia {s:.1%} entre o menor e o maior: " + "; ".join(f"{f.nome_fornecedor}: R$ {_fmt(f.valor_total_composicao)}" for f in presentes)))
        return out

    # ------------------------------------------------------------------ rastreabilidade e conciliação
    def _rastrear(self, fase: str, do_bloco: list[Registro], id_final: dict[str, str], excluidos: dict[str, tuple[str, str]]) -> None:
        for r in sorted(do_bloco, key=lambda r: r.linha_origem):
            base = dict(id_registro=r.id, fase=fase, fornecedor=r.fornecedor, id_item=r.id_item, descricao=r.descricao,
                        unidade_medida=r.unidade, qtd=r.qtd, valor_unitario=r.valor_unitario, valor_total=r.valor_total, arquivo_origem=r.arquivo)
            if r.id in id_final:
                self.rastreabilidade.append(RegistroRastreabilidade(**base, situacao="AGRUPADO", id_grupo_comparacao=id_final[r.id],
                                                                    tipo_registro="ITEM_ORCAMENTARIO", justificativa="Incluído no grupo comparativo."))
            elif r.agregador:
                self.rastreabilidade.append(RegistroRastreabilidade(
                    **base, situacao="AGREGADOR_HIERARQUICO", tipo_registro="CATEGORIA/SUBTOTAL HIERÁRQUICO",
                    justificativa=f"Possui {len(r.filhos)} item(ns) subordinado(s) com valor; comparados individualmente para evitar dupla contagem."))
            else:
                tipo, just = excluidos[r.id]
                self.rastreabilidade.append(RegistroRastreabilidade(**base, situacao="EXCLUIDO", tipo_registro=tipo, justificativa=just))
                if r.valor_total not in (None, 0) and tipo not in ("SUBTOTAL", "TOTAL_GERAL"):
                    self._alerta(fase, "EXCLUIDO_COM_VALOR",
                                 f"Registro '{r.id}' ({r.id_item} {r.descricao[:80]}) excluído como {tipo}, mas tem valor total R$ {_fmt(r.valor_total)}; confirmar que não é serviço contratado.",
                                 [r.id], r.fornecedor)

    def _conciliar(self, fase: str, do_bloco: list[Registro], forn_fase: list[str], id_final: dict[str, str], excluidos: dict[str, tuple[str, str]]) -> None:
        # agregadores: valor declarado × soma dos itens-folha subordinados
        for r in do_bloco:
            if not r.agregador or r.valor_total is None:
                continue
            folhas = [self.regs[f] for f in r.filhos if not self.regs[f].agregador]
            soma = sum(f.valor_total for f in folhas if f.valor_total is not None)
            if abs(soma - r.valor_total) > max(0.05, abs(r.valor_total) * 0.0001):
                self._alerta(fase, "DIVERGENCIA_HIERARQUIA",
                             f"'{r.id_item} {r.descricao[:60]}' declara R$ {_fmt(r.valor_total)}, mas a soma dos itens subordinados é R$ {_fmt(soma)} (diferença R$ {_fmt(r.valor_total - soma)}).",
                             [r.id], r.fornecedor)
        for f in forn_fase:
            regs = [r for r in do_bloco if r.fornecedor == f]
            agrupados = [r for r in regs if r.id in id_final]
            excl = [r for r in regs if r.id in excluidos]
            valor_agrupado = round(sum(r.valor_total for r in agrupados if r.valor_total is not None), 2)
            totais_gerais = [r for r in excl if excluidos[r.id][0] == "TOTAL_GERAL" and r.valor_total is not None]
            declarado = None
            if totais_gerais:
                declarado = max(r.valor_total for r in totais_gerais)
                if len({r.valor_total for r in totais_gerais}) > 1:
                    self._alerta(fase, "MULTIPLOS_TOTAIS", f"Mais de um total geral declarado; usado o maior (R$ {_fmt(declarado)}).", [r.id for r in totais_gerais], f)
            elif any(r.pai is None and r.agregador and r.valor_total is not None for r in regs):
                topo = [r for r in regs if r.pai is None and (r.agregador or r.id in id_final)]
                declarado = round(sum(r.valor_total for r in topo if r.valor_total is not None), 2)
            dif = round(valor_agrupado - declarado, 2) if declarado is not None else None
            if dif is not None and abs(dif) > max(0.05, declarado * 0.0001):
                self._alerta(fase, "DIVERGENCIA_TOTAL_DECLARADO",
                             f"Soma dos itens analisados (R$ {_fmt(valor_agrupado)}) difere do total declarado pela proposta (R$ {_fmt(declarado)}) em R$ {_fmt(dif)}.",
                             fornecedor=f)
            self.totais.append(TotaisFornecedorFase(
                fase=fase, fornecedor=f, qtd_registros_base=len(regs), qtd_registros_agrupados=len(agrupados), qtd_registros_excluidos=len(excl),
                valor_agrupado=valor_agrupado,
                valor_registros_excluidos_com_valor=round(sum(r.valor_total for r in excl if r.valor_total is not None and excluidos[r.id][0] not in ("SUBTOTAL", "TOTAL_GERAL")), 2),
                total_declarado=declarado, diferenca_total_declarado=dif,
            ))

    def _alerta(self, fase: str, tipo: str, descricao: str, ids: list[str] | None = None, fornecedor: str | None = None) -> None:
        self.alertas.append(AlertaConciliacao(fase=fase, fornecedor=fornecedor, tipo=tipo, descricao=descricao, ids_registros=ids or []))

    # ------------------------------------------------------------------ verificação final e saída
    def verificar(self) -> None:
        """Checagens de integridade; falha alto se alguma garantia for violada (bug, não dado)."""
        contagem: dict[str, int] = {}
        for g in self.grupos:
            for f in g.fornecedores:
                for rid in f.ids_registros_originais:
                    contagem[rid] = contagem.get(rid, 0) + 1
                    assert self.regs[rid].fase == g.fase, f"registro {rid} em grupo de outra fase"
                    assert self.regs[rid].fornecedor == f.nome_fornecedor
        dup = [k for k, v in contagem.items() if v > 1]
        assert not dup, f"registros contabilizados mais de uma vez: {dup}"
        rastreados = [t.id_registro for t in self.rastreabilidade]
        assert sorted(rastreados) == sorted(self.regs), "há registros da base fora da rastreabilidade"
        for t in self.totais:
            soma = sum(f.valor_total_composicao or 0 for g in self.grupos if g.fase == t.fase for f in g.fornecedores if f.nome_fornecedor == t.fornecedor)
            assert abs(soma - t.valor_agrupado) < 0.05, f"conciliação {t.fase}/{t.fornecedor}: {soma} × {t.valor_agrupado}"

    def resultado(self, base_origem: str, modelo: str, nome_resultado: str = "", arquivos: list[str] | None = None) -> AnaliseConsolidada:
        self.verificar()
        possui_precos = any(r.valor_unitario is not None or r.valor_total is not None for r in self.todos)
        sem_preco = [f for f in self.fornecedores
                     if not any(r.valor_unitario is not None or r.valor_total is not None for r in self.todos if r.fornecedor == f)]
        limitacoes = list(LIMITACOES)
        if not possui_precos:
            limitacoes.insert(0, "A base não tem preços (colunas valor_unitario e valor_total ausentes ou vazias): a análise é só técnica "
                                 "(equivalência, cobertura e escopo). Menor preço, oportunidades e conciliação de valores não se aplicam.")
        elif sem_preco:
            limitacoes.insert(0, f"Fornecedor(es) sem preços na base: {', '.join(sem_preco)}. Eles entram na equivalência técnica, mas não na "
                                 "comparação de preços.")
        return AnaliseConsolidada(
            gerado_em=datetime.now().isoformat(timespec="seconds"), base_origem=base_origem, modelo=modelo,
            fornecedores=self.fornecedores, fases=self.fases, grupos=self.grupos, rastreabilidade=self.rastreabilidade,
            totais=self.totais, alertas=self.alertas, divergencias_escopo_modelo=self.divergencias_modelo,
            limitacoes=limitacoes, nome_resultado=nome_resultado, arquivos_origem=arquivos or [], possui_precos=possui_precos,
        )


LIMITACOES = [
    "A equivalência técnica foi proposta por modelo de linguagem a partir das descrições, especificações e hierarquia "
    "presentes na base; não houve acesso a projetos, memoriais ou composições de custos detalhadas.",
    "O score de confiança é uma avaliação heurística, não uma probabilidade estatisticamente calibrada.",
    "Preços, quantidades e descrições são copiados da base original pelo sistema; o modelo apenas agrupa ids.",
    "Menor preço só é apontado em grupos EQUIVALENTE/EQUIVALENCIA_COMPOSTA com comparabilidade direta (mesma unidade) "
    "ou por composição (valor total completo em todos os fornecedores presentes).",
    "Conversões de unidade não são aplicadas automaticamente: grupos COMPARAVEL_APOS_CONVERSAO vão para validação humana.",
    "Registros com itens subordinados com valor (categorias/subtotais hierárquicos) não são comparados; seus valores são "
    "conciliados com a soma dos itens subordinados.",
    "Valores não informados permanecem vazios e nunca são tratados como zero.",
]


def oportunidades(grupos: list[GrupoComparacao]) -> list[dict]:
    """Excedente de cada fornecedor sobre o menor preço comparável do grupo (preço × quantidade do próprio fornecedor)."""
    out = []
    for g in grupos:
        if g.base_comparacao == "NAO_COMPARADO" or g.menor_preco_comparavel is None:
            continue
        for f in g.fornecedores:
            if f.status_cobertura != "PRESENTE" or f.nome_fornecedor == g.fornecedor_menor_preco:
                continue
            if g.base_comparacao == "PRECO_UNITARIO":
                preco, qtd = f.valores_unitarios[0], f.quantidades[0]
                if preco is None or qtd is None or preco <= g.menor_preco_comparavel:
                    continue
                excedente = (preco - g.menor_preco_comparavel) * qtd
            else:
                preco = f.valor_total_composicao
                if preco is None or preco <= g.menor_preco_comparavel:
                    continue
                excedente = preco - g.menor_preco_comparavel
            out.append({
                "fase": g.fase, "id_grupo": g.id_grupo_comparacao, "descricao": g.descricao_padronizada, "fornecedor": f.nome_fornecedor,
                "base": g.base_comparacao, "preco_fornecedor": preco, "menor_preco": g.menor_preco_comparavel,
                "fornecedor_menor_preco": g.fornecedor_menor_preco, "excedente": excedente,
                "diferenca_percentual": (preco - g.menor_preco_comparavel) / g.menor_preco_comparavel if g.menor_preco_comparavel else None,
            })
    return sorted(out, key=lambda o: -o["excedente"])

