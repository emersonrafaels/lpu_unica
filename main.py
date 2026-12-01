"""Ponto de entrada do Comparador Inteligente de Orçamentos: base de propostas → análise por fase (modelo) → JSON → Excel + relatório HTML.

Resultados em saida/BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME_DA_BASE>/ (arquivos .xlsx, .html e .json com o mesmo nome).

    python main.py                                    # usa [execucao] de config/settings.toml (ou o único arquivo em dados/)
    python main.py dados/propostas.xlsx               # analisa esta base
    python main.py dados/alfa.xlsx dados/beta.xlsx dados/gama.csv --nome REFORMA_AGENCIA   # bases separadas, juntadas
    python main.py dados/                             # todas as bases da pasta, juntadas
    python main.py dados/propostas.xlsx --aba Base --modelo anthropic:claude-sonnet-5-5
    python main.py --simulado exemplos/respostas_simuladas.json exemplos/base_ficticia.csv
    python main.py --excel saida/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS.json
    python main.py dados/propostas.xlsx --refazer     # ignora checkpoints e chama o modelo de novo
    python main.py --testar-conexao                   # 1 chamada mínima: valida chaves (Anthropic ou IARA) e modelo
    python main.py --painel                           # painel web: executar pelo navegador, acompanhar ao vivo e exportar
    python main.py dados/propostas.xlsx --painel      # analisa pelo terminal e abre o resultado no painel ao terminar

A base pode ter preços (colunas valor_unitario e valor_total) ou só quantidades (id;fornecedor;fase;id_item;descricao;
especificacoes_do_edital;unidade_medida;qtd): sem preços, a análise é só técnica (equivalência, cobertura e escopo).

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

from comparador_inteligente.config import ROOT, carregar_config, ler_settings
from comparador_inteligente.providers import ProviderError
from comparador_inteligente.pipeline import ExecucaoIncompleta, analisar, excel_de_json, resultado_de
from comparador_inteligente.verificacao import verificar_xlsx

DIR_DADOS = ROOT / "dados"
EXTENSOES = {".xlsx", ".xlsm", ".csv"}
log = logging.getLogger("comparador_inteligente")


def _caminho(valor: str | Path | None) -> Path | None:
    if not valor:
        return None
    p = Path(valor)
    return p if p.is_absolute() else (Path.cwd() / p if (Path.cwd() / p).exists() else ROOT / p)


def _bases_da_pasta(pasta: Path) -> list[Path]:
    """Bases (.xlsx, .xlsm, .csv) de uma pasta, em ordem de nome (ignora temporários do Excel '~$...')."""
    return sorted(p for p in pasta.glob("*") if p.suffix.lower() in EXTENSOES and not p.name.startswith("~$")) if pasta.exists() else []


def _base_padrao() -> list[Path]:
    """Único arquivo de base em dados/ (com vários, pede para escolher ou passar a pasta inteira)."""
    candidatos = _bases_da_pasta(DIR_DADOS)
    if len(candidatos) == 1:
        return candidatos
    if not candidatos:
        raise SystemExit(f"Nenhuma base informada. Passe o caminho (python main.py <base> [<base> ...]), defina [execucao].base em "
                         f"config/settings.toml ou coloque o arquivo em {DIR_DADOS}.")
    raise SystemExit("Há mais de uma base em dados/. Informe quais analisar (python main.py dados/a.xlsx dados/b.xlsx) ou use todas "
                     "juntas (python main.py dados/):\n  " + "\n  ".join(p.name for p in candidatos))


def _resolver_bases(valores: list[Path]) -> list[Path]:
    """Arquivos e pastas da linha de comando → lista de bases (pasta = todas as bases dentro dela)."""
    bases: list[Path] = []
    for v in valores:
        c = _caminho(v)
        if c is None or not c.exists():
            raise SystemExit(f"Base não encontrada: {v}")
        novas = _bases_da_pasta(c) if c.is_dir() else [c]
        if c.is_dir() and not novas:
            raise SystemExit(f"Nenhuma base (.xlsx, .xlsm, .csv) na pasta {c}")
        bases += [b for b in novas if b not in bases]
    return bases


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Comparativo técnico-comercial de propostas de obra (Comparador Inteligente de Orçamentos)")
    p.add_argument("base", nargs="*", type=Path,
                   help="uma ou mais bases (.xlsx, .xlsm, .csv) ou uma pasta; várias bases (ex.: uma por fornecedor) são juntadas")
    p.add_argument("--nome", help="nome do resultado (vira BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME>); padrão: nome da base ou prefixo comum das bases")
    p.add_argument("--aba", help="aba da planilha (padrão: a primeira)")
    p.add_argument("--saida", type=Path, help="pasta de saída (padrão: saida/BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME>)")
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
        from comparador_inteligente.painel.launcher import subir

        return subir(porta=args.porta)

    if args.excel:
        arq_json = _caminho(args.excel)
        arq_xlsx = excel_de_json(arq_json, _caminho(args.saida) or arq_json.parent)
    else:
        padrao = ex.get("base")
        bases = _resolver_bases(args.base) if args.base else (_resolver_bases(padrao if isinstance(padrao, list) else [padrao]) if padrao else _base_padrao())
        nome = args.nome or ex.get("nome") or None
        saida = _caminho(args.saida) or _caminho(ex.get("saida")) or ROOT / "saida" / resultado_de(bases, nome)
        simulado = _caminho(args.simulado) or _caminho(ex.get("simulado"))
        cfg = carregar_config(args.modelo)
        if args.paralelo:
            cfg.max_paralelo = args.paralelo
        log.info("bases: %s · saída: %s · %s", ", ".join(b.name for b in bases), saida, f"simulado: {simulado.name}" if simulado else f"modelo: {cfg.modelo}")
        try:
            arq_json, arq_xlsx = analisar(bases, saida, cfg, args.aba or ex.get("aba") or None, simulado, refazer=args.refazer, nome=nome)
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
        from comparador_inteligente.painel.launcher import subir

        return subir(porta=args.porta, caminho=f"#/resultado?id={arq_xlsx.parent.name}")
    return 0


def _testar_conexao(args: argparse.Namespace) -> int:
    from comparador_inteligente.llm import testar_conexao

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
