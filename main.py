"""Ponto de entrada do Comparador Inteligente de Orçamentos: base de propostas → análise por fase (modelo) → JSON → Excel + relatório HTML.

Resultados em output/BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME_DA_BASE>/ (arquivos .xlsx, .html e .json com o mesmo nome).

    python main.py                                    # usa [execucao] de config/settings.toml (ou o único arquivo em data/)
    python main.py data/propostas.xlsx               # analisa esta base
    python main.py data/alfa.xlsx data/beta.xlsx data/gama.csv --name REFORMA_AGENCIA   # bases separadas, juntadas
    python main.py data/                             # todas as bases da pasta, juntadas
    python main.py data/propostas.xlsx --sheet Base --model anthropic:claude-sonnet-5-5
    python main.py data/base_ficticia.csv --simulated data/respostas_simuladas.json   # demonstração, sem chamar o modelo
    python main.py --excel output/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS.json
    python main.py data/propostas.xlsx --redo     # ignora checkpoints e chama o modelo de novo
    python main.py --test-connection                   # 1 chamada mínima: valida chaves (Anthropic ou IARA) e modelo
    python main.py --panel                           # painel web: executar pelo navegador, acompanhar ao vivo e exportar
    python main.py data/propostas.xlsx --panel      # analisa pelo terminal e abre o resultado no painel ao terminar

A base pode ter preços (colunas unit_price e total_price) ou só quantidades (id;fornecedor;fase;item_id;descricao;
tender_specs;unit;qtd): sem preços, a análise é só técnica (equivalência, cobertura e escopo).

Dentro do Itaú, basta preencher iara_client_id e iara_client_secret em config/.secrets.toml: com elas, a análise usa
[llm].modelo_iara (config/settings.toml) pela IARA GenAI.

Execuções interrompidas (queda, erro de API) retomam do último checkpoint: basta rodar o mesmo comando de novo.
"""

import argparse
import logging
import os
import sys
import time
from pathlib import Path

from smart_budget_comparator.config import ROOT, load_config, read_settings
from smart_budget_comparator.providers import ProviderError
from smart_budget_comparator.pipeline import IncompleteRun, analyze, excel_from_json, result_name_for
from smart_budget_comparator.verification import verify_xlsx

DATA_DIR = ROOT / "data"
EXTENSIONS = {".xlsx", ".xlsm", ".csv"}
log = logging.getLogger("smart_budget_comparator")


def _path(value: str | Path | None) -> Path | None:
    if not value:
        return None
    p = Path(value)
    return p if p.is_absolute() else (Path.cwd() / p if (Path.cwd() / p).exists() else ROOT / p)


def _inputs_in_folder(folder: Path) -> list[Path]:
    """Bases (.xlsx, .xlsm, .csv) de uma pasta, em ordem de nome (ignora temporários do Excel '~$...')."""
    return sorted(p for p in folder.glob("*") if p.suffix.lower() in EXTENSIONS and not p.name.startswith("~$")) if folder.exists() else []


def _default_inputs() -> list[Path]:
    """Único arquivo de base em data/ (com vários, pede para escolher ou passar a pasta inteira)."""
    candidates = _inputs_in_folder(DATA_DIR)
    if len(candidates) == 1:
        return candidates
    if not candidates:
        raise SystemExit(f"Nenhuma base informada. Passe o caminho (python main.py <base> [<base> ...]), defina [execucao].base em "
                         f"config/settings.toml ou coloque o arquivo em {DATA_DIR}.")
    raise SystemExit("Há mais de uma base em data/. Informe quais analisar (python main.py data/a.xlsx data/b.xlsx) ou use todas "
                     "juntas (python main.py data/):\n  " + "\n  ".join(p.name for p in candidates))


def _resolve_inputs(values_list: list[Path]) -> list[Path]:
    """Arquivos e pastas da linha de comando → lista de bases (pasta = todas as bases dentro dela)."""
    bases: list[Path] = []
    for v in values_list:
        c = _path(v)
        if c is None or not c.exists():
            raise SystemExit(f"Base não encontrada: {v}")
        found = _inputs_in_folder(c) if c.is_dir() else [c]
        if c.is_dir() and not found:
            raise SystemExit(f"Nenhuma base (.xlsx, .xlsm, .csv) na pasta {c}")
        bases += [b for b in found if b not in bases]
    return bases


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Comparativo técnico-comercial de propostas de obra (Comparador Inteligente de Orçamentos)")
    p.add_argument("base", nargs="*", type=Path,
                   help="uma ou mais bases (.xlsx, .xlsm, .csv) ou uma pasta; várias bases (ex.: uma por fornecedor) são juntadas")
    p.add_argument("--name", help="nome do resultado (vira BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME>); padrão: nome da base ou prefixo comum das bases")
    p.add_argument("--case", dest="case_name", help="nome do case (projeto/obra) exibido no título do relatório")
    p.add_argument("--sheet", help="aba da planilha (padrão: a primeira)")
    p.add_argument("--output", type=Path, help="pasta de saída (padrão: output/BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME>)")
    p.add_argument("--model", help='"provedor:modelo" (sobrescreve config/settings.toml)')
    p.add_argument("--simulated", type=Path, help="JSON {fase: resposta do modelo}, para rodar sem chamar o modelo")
    p.add_argument("--excel", type=Path, metavar="JSON", help="só regera o Excel e o HTML a partir do JSON de um resultado")
    p.add_argument("--open", dest="open_after", action="store_true", help="abre o Excel ao terminar")
    p.add_argument("--redo", action="store_true", help="ignora os checkpoints e chama o modelo de novo (os novos resultados são salvos)")
    p.add_argument("--reuse-any-model", action="store_true",
                   help="reaproveita checkpoints feitos com outro modelo (mesmo conteúdo); o modelo atual só faz as chamadas que faltam")
    p.add_argument("--parallel", type=int, metavar="N", help="máximo de chamadas simultâneas ao modelo (sobrescreve llm.max_paralelo)")
    p.add_argument("--test-connection", action="store_true", help="faz 1 chamada mínima ao modelo configurado e sai (valida chaves e modelo)")
    p.add_argument("--panel", action="store_true",
                   help="sobe o painel web (sem base: só o painel; com base: analisa e abre o resultado no painel)")
    p.add_argument("--port", type=int, default=8000, help="porta do painel web (padrão: 8000; se ocupada, a próxima livre)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = _args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for name in ("httpx", "anthropic", "openai", "google_genai"):
        logging.getLogger(name).setLevel(logging.WARNING)

    ex = read_settings().get("run", {})
    start = time.perf_counter()

    if args.test_connection:
        return _test_connection(args)
    if args.panel and not args.base and not args.excel:
        from smart_budget_comparator.panel.launcher import serve

        return serve(port=args.port)

    if args.excel:
        json_file = _path(args.excel)
        xlsx_file = excel_from_json(json_file, _path(args.output) or json_file.parent)
    else:
        default_value = ex.get("base")
        bases = _resolve_inputs(args.base) if args.base else (_resolve_inputs(default_value if isinstance(default_value, list) else [default_value]) if default_value else _default_inputs())
        name = args.name or ex.get("name") or None
        output = _path(args.output) or _path(ex.get("output")) or ROOT / "output" / result_name_for(bases, name)
        simulated = _path(args.simulated) or _path(ex.get("simulated"))
        cfg = load_config(args.model)
        if args.parallel:
            cfg.max_parallel = args.parallel
        log.info("bases: %s · saída: %s · %s", ", ".join(b.name for b in bases), output, f"simulado: {simulated.name}" if simulated else f"modelo: {cfg.model}")
        try:
            json_file, xlsx_file = analyze(bases, output, cfg, args.sheet or ex.get("sheet") or None, simulated, redo=args.redo, name=name,
                                               reuse_other_models=args.reuse_any_model,
                                               case_name=args.case_name or ex.get("case") or None)
        except IncompleteRun as e:
            print(f"\nExecução incompleta ({time.perf_counter() - start:.0f} s).\n{e}")
            return 2

    problems = verify_xlsx(xlsx_file)
    print(f"\nJSON:      {json_file}\nExcel:     {xlsx_file}\nRelatório: {xlsx_file.with_suffix('.html')}\nTempo: {time.perf_counter() - start:.0f} s")
    if problems:
        print("Problemas na verificação do Excel:\n- " + "\n- ".join(problems))
        return 1
    print("Verificação do Excel: OK")
    if (args.open_after or ex.get("open_excel")) and hasattr(os, "startfile"):
        os.startfile(xlsx_file)  # noqa: S606 — abre no aplicativo padrão (Windows)
    if args.panel and xlsx_file.parent.parent == ROOT / "output":
        from smart_budget_comparator.panel.launcher import serve

        return serve(port=args.port, path=f"#/resultado?id={xlsx_file.parent.name}")
    return 0


def _test_connection(args: argparse.Namespace) -> int:
    from smart_budget_comparator.llm import test_connection

    cfg = load_config(args.model)
    print(f"Testando {cfg.model} ...")
    try:
        print("Conexão OK\n" + test_connection(cfg))
        return 0
    except (ProviderError, ImportError) as e:
        print(f"Falha na conexão com {cfg.model}:\n{e}")
        if cfg.model.startswith("iara:"):
            print("Confira: pacote iara_genai_sdk instalado (Artifactory), iara_client_id/iara_client_secret em "
                  "config/.secrets.toml e [llm.provider_options.iara].environment (dev/homol/prod).")
        return 1


if __name__ == "__main__":
    sys.exit(main())
