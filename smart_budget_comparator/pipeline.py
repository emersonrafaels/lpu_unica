"""Orquestração: base → (modelo, fases em paralelo) → JSON consolidado → Excel + relatório HTML.

Os resultados se chamam sempre BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME_DA_BASE> (pasta em output/ e os arquivos .xlsx,
.html e .json dentro dela), ex.: base_ficticia.csv → output/BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA/.

O andamento (etapa, fases, cada chamada ao modelo) vai para `Progress`: gravado em output/<base>/progress.json e lido ao
vivo pelo painel web, que também pode pedir a interrupção (`Progress.cancelled`).
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import Config, load_secrets
from .consolidation import Consolidator
from .excel import build_excel
from .llm import Progress
from .loader import load_inputs, phases, suppliers, has_prices
from .naming import EXTENSIONS, LEGACY, RESULT_PREFIX, inputs_name, result_name  # noqa: F401 — reexportados
from .report import save_html
from .schemas import ConsolidatedAnalysis, PhaseResultLLM

log = logging.getLogger(__name__)

PROGRESS_FILE = "progress.json"
def result_files(name: str, folder: Path) -> dict[str, Path]:
    """Caminhos do JSON, Excel e HTML de um resultado: <pasta>/<nome>.json|.xlsx|.html."""
    return {kind: folder / f"{name}{ext}" for kind, ext in EXTENSIONS.items()}


def find_result(folder: Path) -> dict[str, Path] | None:
    """Arquivos de um resultado já gravado (padrão novo ou nomes antigos); None se a pasta não tem resultado."""
    added = sorted(folder.glob(f"{RESULT_PREFIX}*.json"))
    if added:
        return result_files(added[0].stem, folder)
    if (folder / LEGACY["json"]).exists():
        return {kind: folder / name for kind, name in LEGACY.items()}
    return None


class IncompleteRun(RuntimeError):
    """Alguma fase falhou; as chamadas concluídas ficaram nos checkpoints e a próxima execução retoma dali."""


def result_name_for(bases: Path | list[Path], name: str | None = None) -> str:
    """Nome do resultado: BASE_RESULTADO_MATCH_CONTEXTUAL_<nome informado | base | prefixo comum das bases>."""
    path_list = bases if isinstance(bases, list | tuple) else [bases]
    return result_name(name or inputs_name(path_list))


def analyze(base: Path | list[Path], output: Path, cfg: Config, sheet: str | None = None, simulated: Path | None = None,
             redo: bool = False, progress: Progress | None = None, name: str | None = None) -> tuple[Path, Path]:
    """Roda a análise completa e devolve (JSON, Excel); o relatório HTML fica na mesma pasta.

    Args:
        base: uma base com tudo ou várias bases separadas (ex.: uma por fornecedor), que são juntadas.
        progresso: andamento compartilhado (o painel passa o seu para acompanhar e interromper); None cria um novo.
        nome: nome do resultado (sem o prefixo); None deriva das bases.

    Raises:
        IncompleteRun: alguma fase falhou ou a execução foi interrompida; rodar de novo retoma dos checkpoints.
    """
    t0 = time.perf_counter()
    output.mkdir(parents=True, exist_ok=True)
    prog = progress or Progress(output / PROGRESS_FILE)
    if prog.file is None:
        prog.file = output / PROGRESS_FILE
    bases = list(base) if isinstance(base, list | tuple) else [base]
    prog.event(stage="carregando base", base=" + ".join(b.name for b in bases), bases=[b.name for b in bases], output=str(output),
                result_name=result_name_for(bases, name), model=cfg.model if not simulated else f"simulado ({simulated.name})")
    try:
        return _analyze(bases, output, cfg, sheet, simulated, redo, prog, t0, name)
    except IncompleteRun:
        prog.event(status="interrupted" if prog.cancelled.is_set() else "incomplete")
        raise
    except Exception as e:
        prog.event(status="failed", failure=f"{type(e).__name__}: {e}")
        raise


def _analyze(bases: list[Path], output: Path, cfg: Config, sheet: str | None, simulated: Path | None, redo: bool, prog: Progress,
              t0: float, name: str | None) -> tuple[Path, Path]:
    records = load_inputs(bases, sheet)
    phase_list, supplier_list = phases(records), suppliers(records)
    prices = has_prices(records)
    log.info("base: %d registros · fornecedores: %s · fases: %s%s", len(records), ", ".join(supplier_list), ", ".join(phase_list),
             "" if prices else " · sem preços (análise só técnica)")
    if len(supplier_list) != 3:
        log.warning("a base tem %d fornecedores (esperado: 3); a análise segue com todos", len(supplier_list))
    prog.event(records=len(records), suppliers=supplier_list, phase_list=phase_list, has_prices=prices)

    phase_inputs = {}
    for phase in phase_list:
        in_block = [r for r in records if r.phase == phase]
        candidates = [r for r in in_block if not r.aggregator]
        sups = [f for f in supplier_list if any(r.supplier == f for r in in_block)]
        phase_inputs[phase] = (candidates, sups)
        prog.event(phase, input_records=len(in_block), records=len(candidates), aggregators=len(in_block) - len(candidates))
        log.info("%s: %d registros (%d candidatos, %d agregadores)", phase, len(in_block), len(candidates), len(in_block) - len(candidates))

    prog.event(stage="match contextual (modelo)")
    if simulated:
        from .llm import Simulated

        source = Simulated(simulated)
        results: dict[str, PhaseResultLLM] = {}
        for f in phase_list:
            results[f] = source.result(f)
            prog.event(f, status="done (simulated)")
        model = f"simulado ({simulated.name})"
    else:
        from .llm import LLMAnalyzer

        load_secrets()
        llm = LLMAnalyzer(cfg, output, redo=redo, progress=prog)
        results, errors = {}, {}
        # fases independentes rodam ao mesmo tempo; o semáforo do analisador limita as chamadas simultâneas
        with ThreadPoolExecutor(max_workers=len(phase_list), thread_name_prefix="phase") as ex:
            futs = {f: ex.submit(llm.analyze_phase, f, *phase_inputs[f]) for f in phase_list}
            for phase, fut in futs.items():
                try:
                    results[phase] = fut.result()
                except Exception as e:  # noqa: BLE001 — as outras fases continuam e ficam salvas
                    errors[phase] = e
                    prog.event(phase, status="interrupted" if prog.cancelled.is_set() else "failed")
                    prog.event(failure=f"{phase}: {e}")
                    log.error("[%s] falhou: %s", phase, e)
        if errors:
            reason = "interrompida pelo usuário" if prog.cancelled.is_set() else f"{len(errors)} fase(s) falharam: {', '.join(errors)}"
            raise IncompleteRun(
                f"Execução {reason}. O que foi concluído está salvo em {output / 'cache_llm'} e {output / 'checkpoints'}; "
                "rode de novo para retomar só o que faltou.\n" + "\n".join(f"- {f}: {e}" for f, e in errors.items()))
        model = ", ".join(sorted(llm.models_used)) or cfg.model

    prog.event(stage="consolidando")
    cons = Consolidator(records, supplier_list, phase_list, cfg.min_score_without_review)
    for phase in phase_list:  # consolidação em ordem fixa: numeração dos grupos é estável entre execuções
        cons.phase(phase, results[phase])
    final_name = result_name_for(bases, name)
    analysis = cons.result(" + ".join(b.name for b in bases), model, final_name, [b.name for b in bases])
    files = result_files(final_name, output)
    json_file = files["json"]
    json_file.write_text(analysis.model_dump_json(indent=2), encoding="utf-8")
    prog.event(stage="gerando Excel e relatório")
    xlsx_file = build_excel(analysis, files["excel"])
    html_file = save_html(analysis, files["html"])
    p = prog.data
    prog.event(status="done", stage="concluída", json=str(json_file), excel=str(xlsx_file), html=str(html_file),
                duration_s=round(time.perf_counter() - t0, 1))
    log.info("concluído em %.0f s — chamadas à API: %d, reaproveitadas de checkpoint: %d, tokens entrada/saída: %d/%d",
             time.perf_counter() - t0, p["api_calls"], p["cache_calls"], p["input_tokens"], p["output_tokens"])
    return json_file, xlsx_file


def load_analysis(json_file: Path) -> ConsolidatedAnalysis:
    return ConsolidatedAnalysis.model_validate(json.loads(json_file.read_text(encoding="utf-8")))


def excel_from_json(json_file: Path, output: Path) -> Path:
    """Regera o Excel e o relatório HTML a partir do JSON do resultado (nomes BASE_RESULTADO_MATCH_CONTEXTUAL_<base>)."""
    analysis = load_analysis(json_file)
    output.mkdir(parents=True, exist_ok=True)
    files = result_files(analysis.result_name or result_name(analysis.source_input), output)
    save_html(analysis, files["html"])
    return build_excel(analysis, files["excel"])
