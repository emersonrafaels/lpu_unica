"""Ponto de entrada da LPU Única: base de propostas → análise por fase (modelo) → JSON → Excel + relatório HTML.

Resultados em saida/BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME_DA_BASE>/ (arquivos .xlsx, .html e .json com o mesmo nome).

    python main.py                                    # usa [execucao] de config/settings.toml (ou o único arquivo em dados/)
    python main.py dados/propostas.xlsx               # analisa esta base
    python main.py dados/propostas.xlsx --aba Base --modelo anthropic:claude-sonnet-5-5
    python main.py --simulado exemplos/respostas_simuladas.json exemplos/base_ficticia.csv
    python main.py --excel saida/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS.json
    python main.py dados/propostas.xlsx --refazer     # ignora checkpoints e chama o modelo de novo
    python main.py --testar-conexao                   # 1 chamada mínima: valida chaves (Anthropic ou IARA) e modelo
    python main.py --painel                           # painel web: executar pelo navegador, acompanhar ao vivo e exportar
    python main.py dados/propostas.xlsx --painel      # analisa pelo terminal e abre o resultado no painel ao terminar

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

from lpu_unica.config import ROOT, carregar_config, ler_settings
from lpu_unica.providers import ProviderError
from lpu_unica.pipeline import ExecucaoIncompleta, analisar, excel_de_json, nome_resultado
from lpu_unica.verificacao import verificar_xlsx

DIR_DADOS = ROOT / "dados"
EXTENSOES = {".xlsx", ".xlsm", ".csv"}
log = logging.getLogger("lpu_unica")


def _caminho(valor: str | Path | None) -> Path | None:
    if not valor:
        return None
    p = Path(valor)
    return p if p.is_absolute() else (Path.cwd() / p if (Path.cwd() / p).exists() else ROOT / p)


def _base_padrao() -> Path:
    """Único arquivo de base em dados/ (ignora temporários do Excel '~$...')."""
    candidatos = sorted(p for p in DIR_DADOS.glob("*") if p.suffix.lower() in EXTENSOES and not p.name.startswith("~$")) if DIR_DADOS.exists() else []
    if len(candidatos) == 1:
        return candidatos[0]
    if not candidatos:
        raise SystemExit(f"Nenhuma base informada. Passe o caminho (python main.py <base>), defina [execucao].base em "
                         f"config/settings.toml ou coloque o arquivo em {DIR_DADOS}.")
    raise SystemExit("Há mais de uma base em dados/; informe qual analisar:\n  " + "\n  ".join(p.name for p in candidatos))


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Comparativo técnico-comercial de propostas de obra (LPU Única)")
    p.add_argument("base", nargs="?", type=Path, help="base consolidada (.xlsx, .xlsm ou .csv)")
    p.add_argument("--aba", help="aba da planilha (padrão: a primeira)")
    p.add_argument("--saida", type=Path, help="pasta de saída (padrão: saida/<nome da base>)")
    p.add_argument("--modelo", help='"provedor:modelo" (sobrescreve config/settings.toml)')
    p.add_argument("--simulado", type=Path, help="JSON {fase: resposta do modelo}, para rodar sem chamar o modelo")
    p.add_argument("--excel", type=Path, metavar="JSON", help="só regera o Excel e o HTML a partir do JSON de um resultado")
    p.add_argument("--abrir", action="store_true", help="abre o Excel ao terminar")
    p.add_argument("--refazer", action="store_true", help="ignora os checkpoints e chama o modelo de novo (os novos resultados são salvos)")
    p.add_argument("--paralelo", type=int, metavar="N", help="máximo de chamadas simultâneas ao modelo (sobrescreve llm.max_paralelo)")
    p.add_argument("--testar-conexao", action="store_true", help="faz 1 chamada mínima ao modelo configurado e sai (valida chaves e modelo)")
    p.add_argument("--painel", action="store_true",
                   help="sobe o painel web (sem base: só o painel; com base: analisa e abre o resultado no painel)")
    p.add_argument("--porta", type=int, default=8000, help="porta do painel web (padrão: 8000; se ocupada, a próxima livre)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    for fluxo in (sys.stdout, sys.stderr):
        if hasattr(fluxo, "reconfigure"):
            fluxo.reconfigure(encoding="utf-8", errors="replace")
    args = _args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for nome in ("httpx", "anthropic", "openai", "google_genai"):
        logging.getLogger(nome).setLevel(logging.WARNING)

    ex = ler_settings().get("execucao", {})
    inicio = time.perf_counter()

    if args.testar_conexao:
        return _testar_conexao(args)
    if args.painel and not args.base and not args.excel:
        from lpu_unica.painel.launcher import subir

        return subir(porta=args.porta)

    if args.excel:
        arq_json = _caminho(args.excel)
        arq_xlsx = excel_de_json(arq_json, _caminho(args.saida) or arq_json.parent)
    else:
        base = _caminho(args.base) or _caminho(ex.get("base")) or _base_padrao()
        if not base.exists():
            raise SystemExit(f"Base não encontrada: {base}")
        saida = _caminho(args.saida) or _caminho(ex.get("saida")) or ROOT / "saida" / nome_resultado(base)
        simulado = _caminho(args.simulado) or _caminho(ex.get("simulado"))
        cfg = carregar_config(args.modelo)
        if args.paralelo:
            cfg.max_paralelo = args.paralelo
        log.info("base: %s · saída: %s · %s", base, saida, f"simulado: {simulado.name}" if simulado else f"modelo: {cfg.modelo}")
        try:
            arq_json, arq_xlsx = analisar(base, saida, cfg, args.aba or ex.get("aba") or None, simulado, refazer=args.refazer)
        except ExecucaoIncompleta as e:
            print(f"\nExecução incompleta ({time.perf_counter() - inicio:.0f} s).\n{e}")
            return 2

    problemas = verificar_xlsx(arq_xlsx)
    print(f"\nJSON:      {arq_json}\nExcel:     {arq_xlsx}\nRelatório: {arq_xlsx.with_suffix('.html')}\nTempo: {time.perf_counter() - inicio:.0f} s")
    if problemas:
        print("Problemas na verificação do Excel:\n- " + "\n- ".join(problemas))
        return 1
    print("Verificação do Excel: OK")
    if (args.abrir or ex.get("abrir_excel")) and hasattr(os, "startfile"):
        os.startfile(arq_xlsx)  # noqa: S606 — abre no aplicativo padrão (Windows)
    if args.painel and arq_xlsx.parent.parent == ROOT / "saida":
        from lpu_unica.painel.launcher import subir

        return subir(porta=args.porta, caminho=f"#/resultado?id={arq_xlsx.parent.name}")
    return 0


def _testar_conexao(args: argparse.Namespace) -> int:
    from lpu_unica.llm import testar_conexao

    cfg = carregar_config(args.modelo)
    print(f"Testando {cfg.modelo} ...")
    try:
        print("Conexão OK\n" + testar_conexao(cfg))
        return 0
    except (ProviderError, ImportError) as e:
        print(f"Falha na conexão com {cfg.modelo}:\n{e}")
        if cfg.modelo.startswith("iara:"):
            print("Confira: pacote iara_genai_sdk instalado (Artifactory), iara_client_id/iara_client_secret em "
                  "config/.secrets.toml e [llm.provider_options.iara].environment (dev/homol/prod).")
        return 1


if __name__ == "__main__":
    sys.exit(main())
