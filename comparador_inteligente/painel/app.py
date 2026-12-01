"""API HTTP do painel web do Comparador Inteligente de Orçamentos · Match Contextual (FastAPI).

Rotas em `/api/*`. Se o build do frontend existir em `web/dist`, ele é servido na raiz e o painel inteiro roda num único
processo (`python main.py --painel` ou `python -m comparador_inteligente.painel`). O guia do produto fica em `/guia`.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..config import CREDENCIAIS, ROOT, carregar_config, carregar_segredos, ler_settings, tem_credencial
from ..metricas import resumo
from ..nomes import nome_da_analise
from ..pipeline import ARQ_PROGRESSO, analisar, arquivos_resultado, carregar_analise, localizar_resultado, nome_resultado, resultado_de
from ..relatorio import salvar_html
from .jobs import Execucao, RegistroExecucoes

WEB_DIST = ROOT / "web" / "dist"
GUIA = ROOT / "docs" / "index.html"
DIR_DADOS, DIR_EXEMPLOS, DIR_SAIDA = ROOT / "dados", ROOT / "exemplos", ROOT / "saida"
EXT_BASE = {".xlsx", ".xlsm", ".csv"}
MIME = {
    "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "html": "text/html; charset=utf-8",
    "json": "application/json",
}
ROTULO_PROVEDOR = {"anthropic": "Anthropic", "iara": "IARA (Itaú)", "openai": "OpenAI", "google": "Google Gemini"}
MODELOS_SUGERIDOS = {
    "anthropic": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
    "openai": ["gpt-5.5", "gpt-5.4"],
    "google": ["gemini-3.5-flash"],
}


class ExecucaoRequest(BaseModel):
    bases: list[str] = Field(default_factory=list, description="uma ou várias bases (dados/... ou exemplos/...), juntadas na análise")
    base: str | None = Field(default=None, description="compatibilidade: uma base só")
    nome: str | None = Field(default=None, max_length=120, description="nome do resultado (sem o prefixo BASE_RESULTADO_MATCH_CONTEXTUAL_)")
    aba: str | None = None
    modelo: str | None = Field(default=None, description='"provedor:modelo"; vazio = o do settings.toml (ou a IARA, se houver as chaves)')
    effort: str | None = None
    max_paralelo: int | None = Field(default=None, ge=1, le=32)
    paralelizar_acima: int | None = Field(default=None, ge=1)
    refazer: bool = False
    simulado: str | None = None


class UploadRequest(BaseModel):
    nome: str = Field(min_length=1, max_length=200)
    conteudo_base64: str = Field(max_length=60_000_000)


def _rel(p: Path) -> str:
    """Caminho relativo ao projeto (ou absoluto, se a pasta estiver fora dele)."""
    p = p.resolve()
    return p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else p.as_posix()


def _dentro(rel: str, *pastas: Path) -> Path:
    """Resolve um caminho relativo garantindo que fica dentro das pastas permitidas."""
    p = (ROOT / rel).resolve()
    if not any(p.is_relative_to(d.resolve()) for d in pastas) or not p.is_file():
        raise HTTPException(404, f"arquivo não encontrado: {rel}")
    return p


def _resultado(id_: str) -> dict[str, Path]:
    """Arquivos (json, excel, html) do resultado `id_` (nome da pasta em saida/)."""
    if not re.fullmatch(r"[\w.\- ]+", id_):
        raise HTTPException(400, "id de resultado inválido")
    pasta = (DIR_SAIDA / id_).resolve()
    arqs = localizar_resultado(pasta) if pasta.is_relative_to(DIR_SAIDA.resolve()) and pasta.is_dir() else None
    if not arqs:
        raise HTTPException(404, f"resultado não encontrado: {id_}")
    return arqs


def _ler_json(arq: Path) -> dict[str, Any]:
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _aquecer_provedor() -> None:
    """Importa o SDK e cria o cliente do provedor padrão em segundo plano: a 1ª execução não espera por isso (~15 s no OneDrive)."""
    try:
        from .. import providers

        cfg = carregar_config()
        prov, _ = providers.split_model(cfg.modelo)
        providers.get(prov, timeout_s=cfg.timeout_s, max_retries=cfg.max_retries, **cfg.provider_options.get(prov, {}))
    except Exception:  # noqa: BLE001 — sem credencial/SDK: o erro aparece (com explicação) só ao executar
        pass


def create_app(web_dist: Path | None = WEB_DIST, aquecer: bool = True) -> FastAPI:
    carregar_segredos()
    if aquecer:
        threading.Thread(target=_aquecer_provedor, name="aquecer-provedor", daemon=True).start()
    execucoes = RegistroExecucoes()
    app = FastAPI(title="Comparador Inteligente de Orçamentos · Match Contextual — painel", version=__version__)
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(ValueError)
    async def _valor(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config")
    def config() -> dict[str, Any]:
        cfg = carregar_config()
        llm = ler_settings().get("llm", {})
        catalogo_iara = cfg.provider_options.get("iara", {}).get("models", {})
        provedores = []
        for nome in ("iara", "anthropic", "openai", "google"):
            modelos = [m for ms in catalogo_iara.values() for m in ms] if nome == "iara" else MODELOS_SUGERIDOS.get(nome, [])
            provedores.append({"nome": nome, "rotulo": ROTULO_PROVEDOR[nome], "credencial": tem_credencial(nome),
                               "variaveis": list(CREDENCIAIS[nome]), "modelos": modelos})
        return {
            "versao": __version__, "modelo": cfg.modelo, "modelo_padrao": llm.get("modelo", ""), "modelo_iara": llm.get("modelo_iara", ""),
            "iara_ativa": cfg.modelo.startswith("iara:"), "effort": cfg.effort, "max_paralelo": cfg.max_paralelo,
            "paralelizar_acima": cfg.paralelizar_acima, "max_registros_por_chamada": cfg.max_registros_por_chamada,
            "score_minimo_sem_validacao": cfg.score_minimo_sem_validacao, "ambiente_iara": cfg.provider_options.get("iara", {}).get("environment"),
            "provedores": provedores,
        }

    @app.get("/api/bases")
    def bases() -> dict[str, Any]:
        def listar(pasta: Path, exts: set[str]) -> list[dict[str, Any]]:
            if not pasta.exists():
                return []
            # a pasta e um nível de subpastas (ex.: dados/obra_x/ com uma base por fornecedor)
            pastas = [pasta] + sorted(d for d in pasta.iterdir() if d.is_dir() and not d.name.startswith((".", "_")))
            return [{"nome": p.name, "caminho": _rel(p), "pasta": _rel(d) if d.is_relative_to(ROOT) else d.name, "tamanho": p.stat().st_size,
                     "modificado": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")}
                    for d in pastas for p in sorted(d.iterdir(), key=lambda x: -x.stat().st_mtime)
                    if p.is_file() and p.suffix.lower() in exts and not p.name.startswith("~$")]
        return {"bases": listar(DIR_DADOS, EXT_BASE) + listar(DIR_EXEMPLOS, EXT_BASE), "simulados": listar(DIR_EXEMPLOS, {".json"})}

    @app.get("/api/bases/abas")
    def abas(caminho: str) -> list[str]:
        p = _dentro(caminho, DIR_DADOS, DIR_EXEMPLOS)
        if p.suffix.lower() not in (".xlsx", ".xlsm"):
            return []
        from openpyxl import load_workbook

        wb = load_workbook(p, read_only=True)
        try:
            return list(wb.sheetnames)
        finally:
            wb.close()

    @app.get("/api/bases/info")
    def info_base(caminho: str, aba: str | None = None) -> dict[str, Any]:
        """Colunas reconhecidas, fornecedores, fases e se a base tem preços (aviso antes de executar)."""
        from ..loader import inspecionar

        p = _dentro(caminho, DIR_DADOS, DIR_EXEMPLOS)
        try:
            return inspecionar(p, aba if aba and p.suffix.lower() != ".csv" else None)
        except ValueError as e:
            return {"erro": str(e)}

    @app.get("/api/nome-resultado")
    def nome_do_resultado(bases: list[str] = Query(default=[]), nome: str | None = None) -> dict[str, str]:
        """Nome que o resultado terá (BASE_RESULTADO_MATCH_CONTEXTUAL_<...>) para as bases escolhidas."""
        return {"nome": resultado_de([Path(b) for b in bases] or [Path("BASE")], nome or None)}

    @app.post("/api/bases/upload")
    def upload(body: UploadRequest) -> dict[str, Any]:
        nome = Path(body.nome).name
        if Path(nome).suffix.lower() not in EXT_BASE:
            raise HTTPException(400, "envie uma planilha .xlsx, .xlsm ou .csv")
        nome = re.sub(r"[^\w.\- ]+", "_", nome)
        try:
            dados = base64.b64decode(body.conteudo_base64, validate=True)
        except binascii.Error as e:
            raise HTTPException(400, "conteúdo do arquivo inválido (base64)") from e
        DIR_DADOS.mkdir(exist_ok=True)
        destino = DIR_DADOS / nome
        destino.write_bytes(dados)
        return {"nome": destino.name, "caminho": _rel(destino), "pasta": "dados", "tamanho": len(dados),
                "modificado": datetime.now().isoformat(timespec="seconds")}

    @app.post("/api/execucoes")
    def iniciar(body: ExecucaoRequest) -> dict[str, Any]:
        caminhos = list(dict.fromkeys(body.bases or ([body.base] if body.base else [])))
        if not caminhos:
            raise HTTPException(422, "escolha ao menos uma base")
        bases = [_dentro(c, DIR_DADOS, DIR_EXEMPLOS) for c in caminhos]
        simulado = _dentro(body.simulado, DIR_EXEMPLOS, DIR_DADOS) if body.simulado else None
        cfg = carregar_config(body.modelo or None)
        mudancas = {k: v for k, v in {"effort": body.effort, "max_paralelo": body.max_paralelo, "paralelizar_acima": body.paralelizar_acima}.items()
                    if v is not None}
        cfg = replace(cfg, **mudancas)
        nome = (body.nome or "").strip() or None
        saida = DIR_SAIDA / resultado_de(bases, nome)
        parametros = {"modelo": f"simulado ({simulado.name})" if simulado else cfg.modelo, "effort": cfg.effort, "max_paralelo": cfg.max_paralelo,
                      "paralelizar_acima": cfg.paralelizar_acima, "refazer": body.refazer, "aba": body.aba or None,
                      "base": " + ".join(_rel(b) for b in bases), "bases": [_rel(b) for b in bases], "nome": saida.name}
        ex = Execucao(bases=bases, saida=saida, parametros=parametros)

        def trabalho(e: Execucao) -> None:
            analisar(bases, saida, cfg, body.aba or None, simulado, refazer=body.refazer, progresso=e.progresso, nome=nome)

        try:
            return execucoes.iniciar(ex, trabalho).snapshot()
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/api/execucoes/atual")
    def atual() -> dict[str, Any]:
        ex = execucoes.ultima()
        return ex.snapshot() if ex else {"status": "nenhuma"}

    @app.get("/api/execucoes/{id_}")
    def execucao(id_: str) -> dict[str, Any]:
        ex = execucoes.obter(id_)
        if ex is None:
            raise HTTPException(404, f"execução {id_} não encontrada")
        return ex.snapshot()

    @app.post("/api/execucoes/{id_}/interromper")
    def interromper(id_: str) -> dict[str, Any]:
        ex = execucoes.obter(id_)
        if ex is None:
            raise HTTPException(404, f"execução {id_} não encontrada")
        ex.interromper()
        return ex.snapshot()

    @app.get("/api/resultados")
    def resultados() -> list[dict[str, Any]]:
        out = []
        if not DIR_SAIDA.exists():
            return out
        for pasta in (d for d in DIR_SAIDA.iterdir() if d.is_dir()):
            arqs = localizar_resultado(pasta)
            dados = _ler_json(arqs["json"]) if arqs else {}
            if not dados:
                continue
            prog = _ler_json(pasta / ARQ_PROGRESSO)
            grupos = dados.get("grupos", [])
            out.append({
                "possui_precos": dados.get("possui_precos", True), "arquivos_origem": dados.get("arquivos_origem") or [dados.get("base_origem")],
                "id": pasta.name, "nome": dados.get("nome_resultado") or nome_resultado(dados.get("base_origem") or pasta.name), "base": dados.get("base_origem"), "gerado_em": dados.get("gerado_em"), "modelo": dados.get("modelo"),
                "fornecedores": dados.get("fornecedores", []), "fases": dados.get("fases", []), "grupos": len(grupos),
                "validacao_humana": sum(1 for g in grupos if g.get("requer_validacao_humana")),
                "duracao_s": prog.get("duracao_s"), "chamadas_api": prog.get("chamadas_api"), "chamadas_cache": prog.get("chamadas_cache"),
                "tokens_entrada": prog.get("tokens_entrada"), "tokens_saida": prog.get("tokens_saida"),
            })
        return sorted(out, key=lambda r: r.get("gerado_em") or "", reverse=True)

    @app.get("/api/resultados/{id_}")
    def resultado(id_: str) -> dict[str, Any]:
        arqs = _resultado(id_)
        analise = carregar_analise(arqs["json"])
        prog = _ler_json(arqs["json"].parent / ARQ_PROGRESSO)
        execucao = {k: prog.get(k) for k in ("duracao_s", "chamadas_api", "chamadas_cache", "tokens_entrada", "tokens_saida", "chamadas", "lista_fases")}
        return {"id": id_, "nome": nome_da_analise(analise), "resumo": resumo(analise),
                "grupos": [g.model_dump() for g in analise.grupos], "execucao": execucao}

    @app.get("/api/resultados/{id_}/arquivo/{tipo}")
    def arquivo(id_: str, tipo: Literal["excel", "html", "json"], baixar: bool = True) -> FileResponse:
        arqs = _resultado(id_)
        alvo = arqs[tipo]
        if tipo == "html" and not alvo.exists():  # resultados de antes do relatório HTML: gera na hora
            salvar_html(carregar_analise(arqs["json"]), alvo)
        if not alvo.exists():
            raise HTTPException(404, f"{alvo.name} não encontrado; regenere com python main.py --excel {_rel(arqs['json'])}")
        # o arquivo baixado sempre se chama BASE_RESULTADO_MATCH_CONTEXTUAL_<base>.<ext>, mesmo em resultados antigos
        download = arquivos_resultado(nome_da_analise(carregar_analise(arqs["json"])), alvo.parent)[tipo].name
        return FileResponse(alvo, media_type=MIME[tipo], filename=download, content_disposition_type="attachment" if baixar else "inline")

    @app.get("/guia", include_in_schema=False)
    def guia() -> FileResponse:
        if not GUIA.exists():
            raise HTTPException(404, "guia não encontrado em docs/index.html")
        return FileResponse(GUIA)

    if web_dist is not None and (web_dist / "index.html").exists():
        _montar_frontend(app, web_dist)
    return app


def _montar_frontend(app: FastAPI, web_dist: Path) -> None:
    """Serve o build do React na raiz, com fallback para o index.html (SPA)."""
    app.mount("/assets", StaticFiles(directory=web_dist / "assets"), name="assets")
    index = web_dist / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404, "rota da API inexistente")
        candidato = (web_dist / path).resolve()
        if path and candidato.is_file() and candidato.is_relative_to(web_dist.resolve()):
            return FileResponse(candidato)
        return FileResponse(index)
