"""Orquestração: base → (modelo, fases em paralelo) → JSON consolidado → Excel + relatório HTML.

Os resultados se chamam sempre BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME_DA_BASE> (pasta em saida/ e os arquivos .xlsx,
.html e .json dentro dela), ex.: base_ficticia.csv → saida/BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA/.

O andamento (etapa, fases, cada chamada ao modelo) vai para `Progresso`: gravado em saida/<base>/progresso.json e lido ao
vivo pelo painel web, que também pode pedir a interrupção (`Progresso.cancelado`).
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import Config, carregar_segredos
from .consolidar import Consolidador
from .excel import gerar_excel
from .llm import Progresso
from .loader import carregar_bases, fases, fornecedores, tem_precos
from .nomes import EXTENSOES, LEGADO, PREFIXO_RESULTADO, nome_bases, nome_resultado  # noqa: F401 — reexportados
from .relatorio import salvar_html
from .schemas import AnaliseConsolidada, ResultadoFaseLLM

log = logging.getLogger(__name__)

ARQ_PROGRESSO = "progresso.json"
def arquivos_resultado(nome: str, pasta: Path) -> dict[str, Path]:
    """Caminhos do JSON, Excel e HTML de um resultado: <pasta>/<nome>.json|.xlsx|.html."""
    return {tipo: pasta / f"{nome}{ext}" for tipo, ext in EXTENSOES.items()}


def localizar_resultado(pasta: Path) -> dict[str, Path] | None:
    """Arquivos de um resultado já gravado (padrão novo ou nomes antigos); None se a pasta não tem resultado."""
    novos = sorted(pasta.glob(f"{PREFIXO_RESULTADO}*.json"))
    if novos:
        return arquivos_resultado(novos[0].stem, pasta)
    if (pasta / LEGADO["json"]).exists():
        return {tipo: pasta / nome for tipo, nome in LEGADO.items()}
    return None


class ExecucaoIncompleta(RuntimeError):
    """Alguma fase falhou; as chamadas concluídas ficaram nos checkpoints e a próxima execução retoma dali."""


def resultado_de(bases: Path | list[Path], nome: str | None = None) -> str:
    """Nome do resultado: BASE_RESULTADO_MATCH_CONTEXTUAL_<nome informado | base | prefixo comum das bases>."""
    lista = bases if isinstance(bases, list | tuple) else [bases]
    return nome_resultado(nome or nome_bases(lista))


def analisar(base: Path | list[Path], saida: Path, cfg: Config, aba: str | None = None, simulado: Path | None = None,
             refazer: bool = False, progresso: Progresso | None = None, nome: str | None = None) -> tuple[Path, Path]:
    """Roda a análise completa e devolve (JSON, Excel); o relatório HTML fica na mesma pasta.

    Args:
        base: uma base com tudo ou várias bases separadas (ex.: uma por fornecedor), que são juntadas.
        progresso: andamento compartilhado (o painel passa o seu para acompanhar e interromper); None cria um novo.
        nome: nome do resultado (sem o prefixo); None deriva das bases.

    Raises:
        ExecucaoIncompleta: alguma fase falhou ou a execução foi interrompida; rodar de novo retoma dos checkpoints.
    """
    t0 = time.perf_counter()
    saida.mkdir(parents=True, exist_ok=True)
    prog = progresso or Progresso(saida / ARQ_PROGRESSO)
    if prog.arq is None:
        prog.arq = saida / ARQ_PROGRESSO
    bases = list(base) if isinstance(base, list | tuple) else [base]
    prog.evento(etapa="carregando base", base=" + ".join(b.name for b in bases), bases=[b.name for b in bases], saida=str(saida),
                nome_resultado=resultado_de(bases, nome), modelo=cfg.modelo if not simulado else f"simulado ({simulado.name})")
    try:
        return _analisar(bases, saida, cfg, aba, simulado, refazer, prog, t0, nome)
    except ExecucaoIncompleta:
        prog.evento(status="interrompida" if prog.cancelado.is_set() else "incompleta")
        raise
    except Exception as e:
        prog.evento(status="falhou", falha=f"{type(e).__name__}: {e}")
        raise


def _analisar(bases: list[Path], saida: Path, cfg: Config, aba: str | None, simulado: Path | None, refazer: bool, prog: Progresso,
              t0: float, nome: str | None) -> tuple[Path, Path]:
    registros = carregar_bases(bases, aba)
    lista_fases, lista_forn = fases(registros), fornecedores(registros)
    precos = tem_precos(registros)
    log.info("base: %d registros · fornecedores: %s · fases: %s%s", len(registros), ", ".join(lista_forn), ", ".join(lista_fases),
             "" if precos else " · sem preços (análise só técnica)")
    if len(lista_forn) != 3:
        log.warning("a base tem %d fornecedores (esperado: 3); a análise segue com todos", len(lista_forn))
    prog.evento(registros=len(registros), fornecedores=lista_forn, lista_fases=lista_fases, tem_precos=precos)

    entradas = {}
    for fase in lista_fases:
        do_bloco = [r for r in registros if r.fase == fase]
        candidatos = [r for r in do_bloco if not r.agregador]
        forns = [f for f in lista_forn if any(r.fornecedor == f for r in do_bloco)]
        entradas[fase] = (candidatos, forns)
        prog.evento(fase, registros_base=len(do_bloco), registros=len(candidatos), agregadores=len(do_bloco) - len(candidatos))
        log.info("%s: %d registros (%d candidatos, %d agregadores)", fase, len(do_bloco), len(candidatos), len(do_bloco) - len(candidatos))

    prog.evento(etapa="match contextual (modelo)")
    if simulado:
        from .llm import Simulado

        fonte = Simulado(simulado)
        resultados: dict[str, ResultadoFaseLLM] = {}
        for f in lista_fases:
            resultados[f] = fonte.resultado(f)
            prog.evento(f, status="concluida (simulado)")
        modelo = f"simulado ({simulado.name})"
    else:
        from .llm import AnalisadorLLM

        carregar_segredos()
        llm = AnalisadorLLM(cfg, saida, refazer=refazer, progresso=prog)
        resultados, erros = {}, {}
        # fases independentes rodam ao mesmo tempo; o semáforo do analisador limita as chamadas simultâneas
        with ThreadPoolExecutor(max_workers=len(lista_fases), thread_name_prefix="fase") as ex:
            futs = {f: ex.submit(llm.analisar_fase, f, *entradas[f]) for f in lista_fases}
            for fase, fut in futs.items():
                try:
                    resultados[fase] = fut.result()
                except Exception as e:  # noqa: BLE001 — as outras fases continuam e ficam salvas
                    erros[fase] = e
                    prog.evento(fase, status="interrompida" if prog.cancelado.is_set() else "falhou")
                    prog.evento(falha=f"{fase}: {e}")
                    log.error("[%s] falhou: %s", fase, e)
        if erros:
            motivo = "interrompida pelo usuário" if prog.cancelado.is_set() else f"{len(erros)} fase(s) falharam: {', '.join(erros)}"
            raise ExecucaoIncompleta(
                f"Execução {motivo}. O que foi concluído está salvo em {saida / 'cache_llm'} e {saida / 'checkpoints'}; "
                "rode de novo para retomar só o que faltou.\n" + "\n".join(f"- {f}: {e}" for f, e in erros.items()))
        modelo = ", ".join(sorted(llm.modelos_usados)) or cfg.modelo

    prog.evento(etapa="consolidando")
    cons = Consolidador(registros, lista_forn, lista_fases, cfg.score_minimo_sem_validacao)
    for fase in lista_fases:  # consolidação em ordem fixa: numeração dos grupos é estável entre execuções
        cons.fase(fase, resultados[fase])
    nome_final = resultado_de(bases, nome)
    analise = cons.resultado(" + ".join(b.name for b in bases), modelo, nome_final, [b.name for b in bases])
    arqs = arquivos_resultado(nome_final, saida)
    arq_json = arqs["json"]
    arq_json.write_text(analise.model_dump_json(indent=2), encoding="utf-8")
    prog.evento(etapa="gerando Excel e relatório")
    arq_xlsx = gerar_excel(analise, arqs["excel"])
    arq_html = salvar_html(analise, arqs["html"])
    p = prog.dados
    prog.evento(status="concluida", etapa="concluída", json=str(arq_json), excel=str(arq_xlsx), html=str(arq_html),
                duracao_s=round(time.perf_counter() - t0, 1))
    log.info("concluído em %.0f s — chamadas à API: %d, reaproveitadas de checkpoint: %d, tokens entrada/saída: %d/%d",
             time.perf_counter() - t0, p["chamadas_api"], p["chamadas_cache"], p["tokens_entrada"], p["tokens_saida"])
    return arq_json, arq_xlsx


def carregar_analise(arq_json: Path) -> AnaliseConsolidada:
    return AnaliseConsolidada.model_validate(json.loads(arq_json.read_text(encoding="utf-8")))


def excel_de_json(arq_json: Path, saida: Path) -> Path:
    """Regera o Excel e o relatório HTML a partir do JSON do resultado (nomes BASE_RESULTADO_MATCH_CONTEXTUAL_<base>)."""
    analise = carregar_analise(arq_json)
    saida.mkdir(parents=True, exist_ok=True)
    arqs = arquivos_resultado(analise.nome_resultado or nome_resultado(analise.base_origem), saida)
    salvar_html(analise, arqs["html"])
    return gerar_excel(analise, arqs["excel"])
