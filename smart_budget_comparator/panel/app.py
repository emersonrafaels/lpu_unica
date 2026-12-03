"""API HTTP do painel web do Comparador Inteligente de Orçamentos · Match Contextual (FastAPI).

Rotas em `/api/*`. Se o build do frontend existir em `web/dist`, ele é servido na raiz e o painel inteiro roda num único
processo (`python main.py --panel` ou `python -m smart_budget_comparator.panel`). O guia do produto fica em `/guide`.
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
from ..config import CREDENTIALS, ROOT, load_config, load_secrets, read_settings, has_credential
from ..metrics import summary
from ..naming import analysis_name
from ..pipeline import PROGRESS_FILE, analyze, result_files, load_analysis, find_result, result_name, result_name_for
from ..llm import run_history
from ..report import save_html
from .jobs import Run, RunRegistry

WEB_DIST = ROOT / "web" / "dist"
GUIDE = ROOT / "docs" / "index.html"
DATA_DIR, OUTPUT_DIR = ROOT / "data", ROOT / "output"
INPUT_EXTENSIONS = {".xlsx", ".xlsm", ".csv"}
MIME = {
    "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "html": "text/html; charset=utf-8",
    "json": "application/json",
}
PROVIDER_LABELS = {"anthropic": "Anthropic", "iara": "IARA (Itaú)", "openai": "OpenAI", "google": "Google Gemini"}
SUGGESTED_MODELS = {
    "anthropic": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"],
    "openai": ["gpt-5.5", "gpt-5.4", "gpt-5.4-mini", "gpt-5.2", "gpt-5", "gpt-4.1", "gpt-4.1-mini", "gpt-4o", "o3"],
    "google": ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-2.5-pro", "gemini-2.5-flash"],
}
# modelos mais indicados para esta análise (equivalência técnica exige raciocínio e respostas longas); aparecem primeiro
RECOMMENDED = {
    "iara": ["claude-opus-5-5", "claude-sonnet-5", "claude-opus-4-8", "gpt-5.5", "gpt-5.4"],
    "anthropic": ["claude-opus-5-5", "claude-sonnet-5-5"],
    "openai": ["gpt-5.5", "gpt-5.4"],
    "google": ["gemini-2.5-pro", "gemini-3.6-flash"],
}
IARA_BACKEND_LABELS = {
    "bedrock": "Bedrock (Claude, Nova, Llama, Qwen, DeepSeek, Mistral, Gemma)",
    "azure_openai": "Azure OpenAI (GPT, o3, gpt-oss, Kimi)",
    "vertex": "Vertex (Gemini)",
}


def _model_groups(provider: str, iara_catalog: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Modelos de um provedor em grupos para o seletor do painel: recomendados primeiro, depois por backend (IARA)."""
    groups = [(IARA_BACKEND_LABELS.get(k, k), list(v)) for k, v in iara_catalog.items()] if provider == "iara" else [("Modelos", SUGGESTED_MODELS.get(provider, []))]
    todos = [m for _, ms in groups for m in ms]
    recomendados = [m for m in RECOMMENDED.get(provider, []) if m in todos]
    out = [{"label": "Recomendados para esta análise", "models": recomendados}] if recomendados else []
    return out + [{"label": label, "models": ms} for label, ms in groups if ms]


class RunRequest(BaseModel):
    bases: list[str] = Field(default_factory=list, description="uma ou várias bases em data/, juntadas na análise")
    base: str | None = Field(default=None, description="compatibilidade: uma base só")
    name: str | None = Field(default=None, max_length=120, description="nome do resultado (sem o prefixo BASE_RESULTADO_MATCH_CONTEXTUAL_)")
    case_name: str | None = Field(default=None, max_length=120, description="nome do case (projeto/obra) exibido no título do relatório")
    sheet: str | None = None
    model: str | None = Field(default=None, description='"provedor:modelo"; vazio = o do settings.toml (ou a IARA, se houver as chaves)')
    effort: str | None = None
    max_parallel: int | None = Field(default=None, ge=1, le=32)
    split_above: int | None = Field(default=None, ge=1)
    max_records_per_call: int | None = Field(default=None, ge=1, description="registros por chamada (reusar uma execução usa o valor dela)")
    redo: bool = False
    # checkpoints: "any_model" reaproveita o que já foi rodado com qualquer modelo (o modelo escolhido só faz o que falta);
    # "same_model" só os do modelo escolhido; "none" começa do zero (igual a redo)
    reuse: Literal["any_model", "same_model", "none"] = "same_model"
    simulated: str | None = None


class CaseRequest(BaseModel):
    case_name: str = Field(default="", max_length=120)


class UploadRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    content_base64: str = Field(max_length=60_000_000)


def _rel(p: Path) -> str:
    """Caminho relativo ao projeto (ou absoluto, se a pasta estiver fora dele)."""
    p = p.resolve()
    return p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else p.as_posix()


def _inside(rel: str, *folders: Path) -> Path:
    """Resolve um caminho relativo garantindo que fica dentro das pastas permitidas."""
    p = (ROOT / rel).resolve()
    if not any(p.is_relative_to(d.resolve()) for d in folders) or not p.is_file():
        raise HTTPException(404, f"arquivo não encontrado: {rel}")
    return p


def _result(id_: str) -> dict[str, Path]:
    """Arquivos (json, excel, html) do resultado `id_` (nome da pasta em output/)."""
    if not re.fullmatch(r"[\w.\- ]+", id_):
        raise HTTPException(400, "id de resultado inválido")
    folder = (OUTPUT_DIR / id_).resolve()
    files = find_result(folder) if folder.is_relative_to(OUTPUT_DIR.resolve()) and folder.is_dir() else None
    if not files:
        raise HTTPException(404, f"resultado não encontrado: {id_}")
    return files


def _read_json(file: Path) -> dict[str, Any]:
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _warm_up_provider() -> None:
    """Importa o SDK e cria o cliente do provedor padrão em segundo plano: a 1ª execução não espera por isso (~15 s no OneDrive)."""
    try:
        from .. import providers

        cfg = load_config()
        prov, _ = providers.split_model(cfg.model)
        providers.get(prov, timeout_s=cfg.timeout_s, max_retries=cfg.max_retries, **cfg.provider_options.get(prov, {}))
    except Exception:  # noqa: BLE001 — sem credencial/SDK: o erro aparece (com explicação) só ao executar
        pass


def create_app(web_dist: Path | None = WEB_DIST, warm_up: bool = True) -> FastAPI:
    load_secrets()
    if warm_up:
        threading.Thread(target=_warm_up_provider, name="aquecer-provedor", daemon=True).start()
    runs = RunRegistry()
    app = FastAPI(title="Comparador Inteligente de Orçamentos · Match Contextual — painel", version=__version__)
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(ValueError)
    async def _value(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config")
    def config() -> dict[str, Any]:
        cfg = load_config()
        llm = read_settings().get("llm", {})
        iara_catalog = cfg.provider_options.get("iara", {}).get("models", {})
        provider_list = []
        for name in ("iara", "anthropic", "openai", "google"):
            groups = _model_groups(name, iara_catalog)
            provider_list.append({"name": name, "label": PROVIDER_LABELS[name], "has_credential": has_credential(name),
                                  "env_vars": list(CREDENTIALS[name]), "groups": groups,
                                  "models": list(dict.fromkeys(m for g in groups for m in g["models"]))})
        return {
            "version": __version__, "model": cfg.model, "default_model": llm.get("model", ""), "iara_model": llm.get("iara_model", ""),
            "iara_active": cfg.model.startswith("iara:"), "effort": cfg.effort, "max_parallel": cfg.max_parallel,
            "split_above": cfg.split_above, "max_records_per_call": cfg.max_records_per_call,
            "min_score_without_review": cfg.min_score_without_review, "iara_environment": cfg.provider_options.get("iara", {}).get("environment"),
            "provider_list": provider_list,
        }

    @app.get("/api/bases")
    def bases() -> dict[str, Any]:
        def list_files(folder: Path, exts: set[str]) -> list[dict[str, Any]]:
            if not folder.exists():
                return []
            # a pasta e um nível de subpastas (ex.: data/obra_x/ com uma base por fornecedor)
            folders = [folder] + sorted(d for d in folder.iterdir() if d.is_dir() and not d.name.startswith((".", "_")))
            return [{"name": p.name, "path": _rel(p), "folder": _rel(d) if d.is_relative_to(ROOT) else d.name, "size": p.stat().st_size,
                     "modified": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")}
                    for d in folders for p in sorted(d.iterdir(), key=lambda x: -x.stat().st_mtime)
                    if p.is_file() and p.suffix.lower() in exts and not p.name.startswith("~$")]
        return {"bases": list_files(DATA_DIR, INPUT_EXTENSIONS), "simulated": list_files(DATA_DIR, {".json"})}

    @app.get("/api/bases/sheets")
    def sheets(path: str) -> list[str]:
        p = _inside(path, DATA_DIR)
        if p.suffix.lower() not in (".xlsx", ".xlsm"):
            return []
        from openpyxl import load_workbook

        wb = load_workbook(p, read_only=True)
        try:
            return list(wb.sheetnames)
        finally:
            wb.close()

    @app.get("/api/bases/info")
    def input_info(path: str, sheet: str | None = None) -> dict[str, Any]:
        """Colunas reconhecidas, fornecedores, fases e se a base tem preços (aviso antes de executar)."""
        from ..loader import inspect_input

        p = _inside(path, DATA_DIR)
        try:
            return inspect_input(p, sheet if sheet and p.suffix.lower() != ".csv" else None)
        except ValueError as e:
            return {"error": str(e)}

    @app.get("/api/result-name")
    def result_name_route(bases: list[str] = Query(default=[]), name: str | None = None) -> dict[str, str]:
        """Nome que o resultado terá (BASE_RESULTADO_MATCH_CONTEXTUAL_<...>) para as bases escolhidas."""
        return {"name": result_name_for([Path(b) for b in bases] or [Path("BASE")], name or None)}

    @app.post("/api/bases/upload")
    def upload(body: UploadRequest) -> dict[str, Any]:
        name = Path(body.name).name
        if Path(name).suffix.lower() not in INPUT_EXTENSIONS:
            raise HTTPException(400, "envie uma planilha .xlsx, .xlsm ou .csv")
        name = re.sub(r"[^\w.\- ]+", "_", name)
        try:
            data = base64.b64decode(body.content_base64, validate=True)
        except binascii.Error as e:
            raise HTTPException(400, "conteúdo do arquivo inválido (base64)") from e
        DATA_DIR.mkdir(exist_ok=True)
        dest = DATA_DIR / name
        dest.write_bytes(data)
        return {"name": dest.name, "path": _rel(dest), "folder": "data", "size": len(data),
                "modified": datetime.now().isoformat(timespec="seconds")}

    @app.post("/api/runs")
    def start(body: RunRequest) -> dict[str, Any]:
        paths = list(dict.fromkeys(body.bases or ([body.base] if body.base else [])))
        if not paths:
            raise HTTPException(422, "escolha ao menos uma base")
        bases = [_inside(c, DATA_DIR) for c in paths]
        simulated = _inside(body.simulated, DATA_DIR) if body.simulated else None
        cfg = load_config(body.model or None)
        overrides = {k: v for k, v in {"effort": body.effort, "max_parallel": body.max_parallel, "split_above": body.split_above,
                                       "max_records_per_call": body.max_records_per_call}.items() if v is not None}
        redo = body.redo or body.reuse == "none"
        cfg = replace(cfg, **overrides)
        name = (body.name or "").strip() or None
        output = OUTPUT_DIR / result_name_for(bases, name)
        params = {"model": f"simulado ({simulated.name})" if simulated else cfg.model, "effort": cfg.effort, "max_parallel": cfg.max_parallel,
                      "split_above": cfg.split_above, "max_records_per_call": cfg.max_records_per_call, "redo": redo,
                      "reuse": "none" if redo else body.reuse, "sheet": body.sheet or None,
                      "case_name": (body.case_name or "").strip(), "base": " + ".join(_rel(b) for b in bases), "bases": [_rel(b) for b in bases], "name": output.name}
        ex = Run(bases=bases, output=output, params=params)

        def work(e: Run) -> None:
            analyze(bases, output, cfg, body.sheet or None, simulated, redo=redo, progress=e.progress, name=name,
                    reuse_other_models=body.reuse == "any_model", case_name=(body.case_name or "").strip() or None)

        try:
            return runs.start(ex, work).snapshot()
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/api/checkpoints")
    def checkpoints(bases: list[str] = Query(default=[]), name: str | None = None) -> dict[str, Any]:
        """O que já foi rodado para o resultado destas bases: chamadas salvas por modelo e histórico de execuções."""
        folder = OUTPUT_DIR / result_name_for([Path(b) for b in bases] or [Path("BASE")], name or None)
        per_model: dict[str, dict[str, Any]] = {}
        obsolete = 0  # checkpoints de versões antigas do código (outro formato/nomes): não são reaproveitáveis
        cache = folder / "cache_llm"
        for f in cache.glob("*.json") if cache.exists() else []:
            data = _read_json(f)
            if not data or not data.get("model") or "response" not in data:
                obsolete += 1
                continue
            m = per_model.setdefault(data.get("model") or "?", {"model": data.get("model") or "?", "calls": 0, "last_saved": ""})
            m["calls"] += 1
            m["last_saved"] = max(m["last_saved"], data.get("saved_at") or "")
        history = run_history(folder)
        prog = _read_json(folder / PROGRESS_FILE)
        if prog.get("start") and prog.get("model") and not any(r.get("started_at") == prog["start"] for r in history):
            history.append({"started_at": prog["start"], **{k: prog.get(k) for k in ("model", "status", "api_calls", "cache_calls", "duration_s")}})
        return {"result_id": folder.name, "exists": folder.exists(), "calls": sum(m["calls"] for m in per_model.values()),
                "models": sorted(per_model.values(), key=lambda m: -m["calls"]), "obsolete": obsolete,
                "runs": sorted(history, key=lambda r: r.get("started_at") or "", reverse=True)}

    @app.get("/api/runs/current")
    def current() -> dict[str, Any]:
        ex = runs.latest()
        return ex.snapshot() if ex else {"status": "none"}

    @app.get("/api/runs/{id_}")
    def run(id_: str) -> dict[str, Any]:
        ex = runs.get(id_)
        if ex is None:
            raise HTTPException(404, f"execução {id_} não encontrada")
        return ex.snapshot()

    @app.post("/api/runs/{id_}/stop")
    def stop(id_: str) -> dict[str, Any]:
        ex = runs.get(id_)
        if ex is None:
            raise HTTPException(404, f"execução {id_} não encontrada")
        ex.stop()
        return ex.snapshot()

    @app.get("/api/results")
    def results() -> list[dict[str, Any]]:
        out = []
        if not OUTPUT_DIR.exists():
            return out
        for folder in (d for d in OUTPUT_DIR.iterdir() if d.is_dir()):
            files = find_result(folder)
            data = _read_json(files["json"]) if files else {}
            if not data:
                continue
            prog = _read_json(folder / PROGRESS_FILE)
            groups = data.get("groups", [])
            out.append({
                "has_prices": data.get("has_prices", True), "source_files": data.get("source_files") or [data.get("source_input")],
                "id": folder.name, "name": data.get("result_name") or result_name(data.get("source_input") or folder.name), "base": data.get("source_input"), "generated_at": data.get("generated_at"), "model": data.get("model"),
                "suppliers": data.get("suppliers", []), "phases": data.get("phases", []), "groups": len(groups),
                "human_review": sum(1 for g in groups if g.get("needs_human_review")),
                "duration_s": prog.get("duration_s"), "api_calls": prog.get("api_calls"), "cache_calls": prog.get("cache_calls"),
                "input_tokens": prog.get("input_tokens"), "output_tokens": prog.get("output_tokens"),
            })
        return sorted(out, key=lambda r: r.get("generated_at") or "", reverse=True)

    @app.get("/api/results/{id_}")
    def result(id_: str) -> dict[str, Any]:
        files = _result(id_)
        analysis = load_analysis(files["json"])
        prog = _read_json(files["json"].parent / PROGRESS_FILE)
        run = {k: prog.get(k) for k in ("duration_s", "api_calls", "cache_calls", "input_tokens", "output_tokens", "calls", "phase_list")}
        return {"id": id_, "name": analysis_name(analysis), "summary": summary(analysis),
                "groups": [g.model_dump() for g in analysis.groups], "run": run}

    @app.put("/api/results/{id_}/case")
    def rename_case(id_: str, body: CaseRequest) -> dict[str, Any]:
        """Define (ou troca) o nome do case de um resultado já gerado; o relatório HTML é regerado com o novo título."""
        files = _result(id_)
        analysis = load_analysis(files["json"])
        analysis.case_name = body.case_name.strip()
        files["json"].write_text(analysis.model_dump_json(indent=2), encoding="utf-8")
        save_html(analysis, files["html"])
        return {"id": id_, "case_name": analysis.case_name}

    @app.get("/api/results/{id_}/file/{kind}")
    def file_name(id_: str, kind: Literal["excel", "html", "json"], as_download: bool = True) -> FileResponse:
        files = _result(id_)
        target = files[kind]
        if kind == "html" and files["json"].exists():  # sempre regera: o relatório acompanha o layout atual, inclusive em resultados antigos
            save_html(load_analysis(files["json"]), target)
        if not target.exists():
            raise HTTPException(404, f"{target.name} não encontrado; regenere com python main.py --excel {_rel(files['json'])}")
        # o arquivo baixado sempre se chama BASE_RESULTADO_MATCH_CONTEXTUAL_<base>.<ext>, mesmo em resultados antigos
        download = result_files(analysis_name(load_analysis(files["json"])), target.parent)[kind].name
        return FileResponse(target, media_type=MIME[kind], filename=download, content_disposition_type="attachment" if as_download else "inline")

    @app.get("/guide", include_in_schema=False)
    def guide() -> FileResponse:
        if not GUIDE.exists():
            raise HTTPException(404, "guia não encontrado em docs/index.html")
        return FileResponse(GUIDE)

    if web_dist is not None and (web_dist / "index.html").exists():
        _mount_frontend(app, web_dist)
    return app


def _mount_frontend(app: FastAPI, web_dist: Path) -> None:
    """Serve o build do React na raiz, com fallback para o index.html (SPA)."""
    app.mount("/assets", StaticFiles(directory=web_dist / "assets"), name="assets")
    index = web_dist / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404, "rota da API inexistente")
        candidate = (web_dist / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(web_dist.resolve()):
            return FileResponse(candidate)
        return FileResponse(index)
