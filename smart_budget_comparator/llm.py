"""Etapa do modelo: por fase, envia os registros candidatos e recebe os grupos de comparação (só ids).

Velocidade
- Fases são analisadas em paralelo (pipeline) e, dentro de cada fase grande, as chamadas por disciplina também.
- Um semáforo global limita as chamadas simultâneas ao provedor (llm.max_parallel).
- Fases com mais de `llm.split_above` registros são divididas: (1) o modelo classifica a disciplina de cada
  registro (lotes em paralelo, saída curta); (2) uma chamada de equivalência por disciplina, todas em paralelo.
  A latência passa a ser a da maior disciplina, não a da fase inteira.
- Se uma chamada única for cortada no limite de tokens, a fase é refeita automaticamente em duas etapas.

Checkpoints (pasta de saída)
- cache_llm/<tarefa>_<hash>.json: cada chamada concluída, gravada na hora (escrita atômica). A chave inclui modelo,
  prompt e conteúdo, então mudar qualquer um deles invalida só o que mudou.
- checkpoints/<fase>_<hash>.json: resultado completo da fase; uma nova execução pula a fase inteira.
- progress.json: andamento (chamadas concluídas por fase, tokens, falhas), atualizado durante a execução.
Uma falha em uma chamada não interrompe as outras; ao rodar de novo, só o que faltou é refeito.

Contingência (chamada de equivalência que falhou depois das tentativas do provedor)
1. o bloco é dividido em duas metades, tentadas de novo (recursivamente, até MIN_SPLIT registros);
2. se ainda falhar: agrupamento sem LLM por embeddings (fallback.py, ex.: bge-m3), sempre com conferência humana;
3. se os embeddings não estiverem disponíveis: o bloco segue vazio e seus registros viram "não classificado".
A fase termina mesmo assim. Nada que veio da contingência vai para o cache: rodar de novo tenta a IA só nesses blocos.

Checkpoints de outro modelo (`reuse_other_models=True`, escolha do painel ou --reuse-any-model)
A chave de cada chamada inclui provedor, modelo e esforço: trocar de modelo, por padrão, refaz tudo. Com a opção ligada,
uma chamada sem checkpoint do modelo atual reaproveita o de qualquer modelo que tenha recebido exatamente o mesmo
conteúdo (prompt + registros + schema). Assim, dá para terminar com outro modelo só as chamadas que faltaram.
Checkpoints novos guardam a `content_key`; nos antigos, a correspondência é provada recalculando a chave com os modelos
e esforços já usados nesta pasta (runs.json / cache_llm).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from . import fallback, providers
from .config import Config
from .loader import Record
from .providers import ProviderError, Request, TextPart
from .providers.base import signature_parts
from .schemas import DisciplinePartitionLLM, PhaseResultLLM

log = logging.getLogger(__name__)

PARTITION_PROMPT = """Você é engenheiro orçamentista. Classifique cada registro de proposta de obra abaixo em UMA disciplina de
engenharia, usando nomes padronizados e consistentes entre fornecedores (o mesmo serviço deve receber a mesma disciplina,
qualquer que seja o fornecedor ou a hierarquia). Use poucas disciplinas amplas (no máximo 15), por exemplo: Serviços
preliminares e canteiro; Administração local e custos indiretos; Demolições e retiradas; Infraestrutura e fundações;
Estrutura; Alvenaria e vedações; Revestimentos, pisos e forros; Pintura; Esquadrias e vidros; Cobertura e
impermeabilização; Instalações elétricas e telecom; Instalações hidrossanitárias; Climatização e exaustão;
Prevenção e combate a incêndio; Acabamentos, mobiliário e comunicação visual; Limpeza e desmobilização; Outros.
Itens que não são serviço (totais, subtotais, observações, instruções) vão em "Outros".
Responda com todos os ids recebidos, sem omitir nenhum."""

DEFAULT_DISCIPLINES = (
    "Serviços preliminares e canteiro; Administração local e custos indiretos; Demolições e retiradas; Infraestrutura e "
    "fundações; Estrutura; Alvenaria e vedações; Revestimentos, pisos e forros; Pintura; Esquadrias e vidros; Cobertura e "
    "impermeabilização; Instalações elétricas e telecom; Instalações hidrossanitárias; Climatização e exaustão; Prevenção e "
    "combate a incêndio; Acabamentos, mobiliário e comunicação visual; Limpeza e desmobilização; Outros"
)
PARTITION_BATCH = 300
# abaixo disso, um bloco que falhou não é mais dividido: vai para a contingência sem LLM
MIN_SPLIT = 20
# Suba ao mudar como os resultados das chamadas são combinados numa fase: invalida só os checkpoints de fase
# (as chamadas individuais em cache_llm/ continuam valendo, então refazer a fase não chama a API).
PHASE_CHECKPOINT_VERSION = 2


def _slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_") or hashlib.md5(s.encode()).hexdigest()[:6]


def _write_atomic(file: Path, content: str) -> None:
    """Grava em arquivo temporário e renomeia: um checkpoint nunca fica pela metade, mesmo se o processo cair."""
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(file.suffix + f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(content, encoding="utf-8")
    # No Windows (sobretudo em pastas do OneDrive/antivírus), o destino pode estar bloqueado por um instante.
    for attempt in range(8):
        try:
            os.replace(tmp, file)
            return
        except PermissionError:
            if attempt == 7:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05 * 2**attempt)


class Simulated:
    """Respostas lidas de um JSON {fase: PhaseResultLLM} — para testes e reprocessamento sem custo."""

    def __init__(self, file_name: str | Path):
        self.data = json.loads(Path(file_name).read_text(encoding="utf-8"))

    def result(self, phase: str) -> PhaseResultLLM:
        if phase not in self.data:
            raise KeyError(f"respostas simuladas sem a fase '{phase}'")
        return PhaseResultLLM.model_validate(self.data[phase])


class Progress:
    """progress.json: andamento da execução, regravado (atomicamente) a cada evento."""

    def __init__(self, file: Path | None):
        self.file = file
        self.lock = threading.Lock()
        self.start = time.perf_counter()
        self.cancelled = threading.Event()  # o painel pede a interrupção: chamadas novas não começam; as em andamento terminam
        self.data: dict[str, Any] = {"run_id": uuid.uuid4().hex[:12], "start": datetime.now().isoformat(timespec="seconds"), "status": "running", "stage": "iniciando",
                                      "phases": {}, "input_tokens": 0, "output_tokens": 0, "api_calls": 0, "cache_calls": 0,
                                      "failures": [], "calls": []}

    def _phase(self, phase: str) -> dict[str, Any]:
        return self.data["phases"].setdefault(phase, {"status": "pending", "expected_calls": 0, "done_calls": 0})

    def event(self, phase: str | None = None, **kw: Any) -> None:
        with self.lock:
            target = self._phase(phase) if phase else self.data
            for k, v in kw.items():
                if k.startswith("plus_"):
                    target[k[5:]] = target.get(k[5:], 0) + v
                elif k == "failure":
                    self.data["failures"].append(v)
                else:
                    target[k] = v
            self._write()

    def call(self, phase: str, task: str, **kw: Any) -> dict[str, Any]:
        """Cria ou atualiza o registro de uma chamada ao modelo (linha do tempo do painel)."""
        with self.lock:
            reg = next((c for c in self.data["calls"] if c["task"] == task and c["phase"] == phase), None)
            if reg is None:
                reg = {"phase": phase, "task": task, "status": "queued", "queued_s": self.now()}
                self.data["calls"].append(reg)
            reg.update(kw)
            self._write()
            return reg

    def now(self) -> float:
        return round(time.perf_counter() - self.start, 2)

    def snapshot(self) -> dict[str, Any]:
        """Cópia independente do estado (para o painel ler enquanto as threads escrevem)."""
        with self.lock:
            return json.loads(json.dumps({**self.data, "elapsed_s": self.now()}, ensure_ascii=False, default=str))

    def _write(self) -> None:
        self.data["elapsed_s"] = round(time.perf_counter() - self.start, 1)
        if self.file:
            try:  # o progresso é informativo: nunca derruba uma chamada que deu certo
                _write_atomic(self.file, json.dumps(self.data, ensure_ascii=False, indent=1))
            except OSError as e:
                log.debug("progress.json não atualizado: %s", e)

    def summary(self, phase: str) -> str:
        f = self._phase(phase)
        return f"{f['done_calls']}/{f['expected_calls']}"


EFFORTS = ("", "low", "medium", "high", "xhigh", "max")
RUNS_FILE = "runs.json"


def run_history(work_dir: Path) -> list[dict[str, Any]]:
    """Execuções já feitas nesta pasta de resultado (runs.json), da mais antiga para a mais nova."""
    try:
        data = json.loads((work_dir / RUNS_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


class LLMAnalyzer:
    def __init__(self, cfg: Config, work_dir: Path | None, redo: bool = False, progress: Progress | None = None,
                 reuse_other_models: bool = False):
        self.cfg = cfg
        self.reuse = cfg.cache and not redo
        self.reuse_other_models = self.reuse and reuse_other_models
        self.work_dir = work_dir
        self._index: dict[str, Path] | None = None  # content_key → checkpoint (de qualquer modelo)
        self._legacy: dict[str, list[Path]] | None = None  # tarefa → checkpoints antigos (sem content_key)
        self.dir_cache = work_dir / "cache_llm" if work_dir else None
        self.dir_ckpt = work_dir / "checkpoints" if work_dir else None
        self.progress = progress or Progress(work_dir / "progress.json" if work_dir else None)
        prov, self.model_id = providers.split_model(cfg.model)
        self.provider_name = prov
        # opções de [llm.provider_options.<provedor>] (ex.: IARA: ambiente, backend, catálogo de modelos)
        self.provider = providers.get(prov, timeout_s=cfg.timeout_s, max_retries=cfg.max_retries, **cfg.provider_options.get(prov, {}))
        self.semaphore = threading.BoundedSemaphore(max(1, cfg.max_parallel))
        self.lock = threading.Lock()
        self.models_used: set[str] = set()
        # blocos resolvidos pela contingência: (fase, rótulo, registros, "embeddings" | "não classificado" | "hierarquia", erro)
        self.fallbacks: list[tuple[str, str, int, str, str]] = []

    # ------------------------------------------------------------------ chamada com checkpoint
    def _call(self, phase: str, task: str, system: str, content: str, output: type[BaseModel], max_tokens: int,
                label: str = "", records: int = 0) -> BaseModel:
        req = Request(task=task, system=system, parts=[TextPart(content)], model=self.model_id, max_tokens=max_tokens,
                      effort=self.cfg.effort, timeout_s=self.cfg.timeout_s)
        key = req.key(output, self.provider_name)
        content_key = req.content_key(output)
        file = self.dir_cache / f"{task}_{key[:16]}.json" if self.dir_cache else None
        stage = "partition" if output is DisciplinePartitionLLM else "equivalence"
        self.progress.call(phase, task, label=label or task, stage=stage, records=records)
        found = file if file and self.reuse and file.exists() else None
        other = False
        if found is None and file and self.reuse_other_models:
            found = self._other_model_checkpoint(task, req, output, content_key)
            other = found is not None
        if found is not None:
            data = json.loads(found.read_text(encoding="utf-8"))
            with self.lock:
                self.models_used.add(data.get("model", self.cfg.model))
            now = self.progress.now()
            self.progress.call(phase, task, status="checkpoint", start_s=now, end_s=now, model=data.get("model"),
                               **({"other_model": True} if other else {}))
            self.progress.event(phase, plus_done_calls=1)
            self.progress.event(plus_cache_calls=1, **({"plus_other_model_calls": 1} if other else {}))
            if other:
                log.info("[%s] %s: checkpoint de outro modelo reutilizado (%s) (%s)", phase, task, data.get("model"), self.progress.summary(phase))
            else:
                log.info("[%s] %s: checkpoint reutilizado (%s)", phase, task, self.progress.summary(phase))
            return output.model_validate(data["response"])
        t0 = time.perf_counter()
        try:
            with self.semaphore:  # limite global de chamadas simultâneas ao provedor
                if self.progress.cancelled.is_set():
                    raise ProviderError(f"[{task}] execução interrompida antes desta chamada", transient=True)
                self.progress.call(phase, task, status="running", start_s=self.progress.now())
                log.info("[%s] %s: chamando %s (%d caracteres)...", phase, task, self.cfg.model, len(content))
                resp = self.provider.generate(req, output)
        except Exception as e:
            interrupted = self.progress.cancelled.is_set() and "interrompida" in str(e)
            self.progress.call(phase, task, status="interrupted" if interrupted else "failed", end_s=self.progress.now(),
                                   error=str(e)[:500])
            raise
        self.progress.call(phase, task, status="done", end_s=self.progress.now(), input_tokens=resp.usage.input,
                               output_tokens=resp.usage.output, model=resp.resolved_model)
        with self.lock:
            self.models_used.add(resp.resolved_model)
        if file:
            _write_atomic(file, json.dumps({"model": resp.resolved_model, "task": task, "saved_at": datetime.now().isoformat(timespec="seconds"),
                                             "content_key": content_key, "config_model": self.cfg.model, "effort": self.cfg.effort,
                                             "tokens": [resp.usage.input, resp.usage.output], "response": resp.obj.model_dump()},
                                            ensure_ascii=False, indent=1))
        self.progress.event(phase, plus_done_calls=1)
        self.progress.event(plus_api_calls=1, plus_input_tokens=resp.usage.input, plus_output_tokens=resp.usage.output)
        log.info("[%s] %s: ok em %.0f s — tokens %d/%d (%s)", phase, task, time.perf_counter() - t0, resp.usage.input,
                 resp.usage.output, self.progress.summary(phase))
        return resp.obj

    # ------------------------------------------------------------------ checkpoints de outro modelo
    def _load_index(self) -> None:
        index: dict[str, Path] = {}
        legacy: dict[str, list[Path]] = {}
        for f in sorted(self.dir_cache.glob("*.json")) if self.dir_cache and self.dir_cache.exists() else []:
            m = re.fullmatch(r"(.+)_([0-9a-f]{16})\.json", f.name)
            if not m:
                continue
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if data.get("content_key"):
                index.setdefault(data["content_key"], f)
            else:
                legacy.setdefault(m.group(1), []).append(f)
        self._index, self._legacy = index, legacy

    def _candidates(self) -> list[tuple[str, str]]:
        """(provedor, id do modelo) já usados nesta pasta: histórico de execuções e modelos gravados nos checkpoints."""
        models: list[str] = [r.get("model", "") for r in run_history(self.work_dir)] if self.work_dir else []
        resolved = set()
        for files in (self._legacy or {}).values():
            for f in files:
                try:
                    resolved.add(json.loads(f.read_text(encoding="utf-8")).get("model", ""))
                except (OSError, ValueError):
                    pass
        out: list[tuple[str, str]] = []
        for m in models:
            if m and not m.startswith("simulado"):
                out.append(providers.split_model(m))
        for m in resolved:
            for prov in dict.fromkeys((self.provider_name, "iara", "anthropic", "openai", "google")):
                out.append((prov, m))
        return list(dict.fromkeys(out))

    def _other_model_checkpoint(self, task: str, req: Request, output: type[BaseModel], content_key: str) -> Path | None:
        """Checkpoint de qualquer modelo com o mesmo conteúdo da requisição (ou None)."""
        with self.lock:
            if self._index is None:
                self._load_index()
            assert self._index is not None and self._legacy is not None
            if content_key in self._index:
                return self._index[content_key]
            legacy = {f.name[len(task) + 1 : -5]: f for f in self._legacy.get(task, [])}
            if not legacy:
                return None
            candidates = self._candidates()
        # checkpoints antigos: recalcula a chave exata com cada modelo/esforço/limite já usado (prova que o conteúdo é igual)
        schema = output.model_json_schema()
        sig = signature_parts(req.parts)
        limits = dict.fromkeys((req.max_tokens, self.cfg.max_tokens, 64000, 32000, 16000))
        for prov, mid in candidates:
            for effort in EFFORTS:
                for max_tokens in limits:
                    base = json.dumps([prov, mid, req.system, max_tokens, effort, schema], sort_keys=True, ensure_ascii=False)
                    short = hashlib.sha256((base + sig).encode()).hexdigest()[:16]
                    if short in legacy:
                        return legacy[short]
        return None

    # ------------------------------------------------------------------ fase (com checkpoint)
    def _phase_key(self, phase: str, candidates: list[Record]) -> str:
        base = json.dumps([PHASE_CHECKPOINT_VERSION, self.cfg.model, self.cfg.effort, self.cfg.system_prompt, PARTITION_PROMPT, self.cfg.max_records_per_call,
                           self.cfg.split_above, [r.to_model_dict() for r in candidates]], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(base.encode()).hexdigest()[:16]

    def analyze_phase(self, phase: str, candidates: list[Record], suppliers: list[str]) -> PhaseResultLLM:
        file = self.dir_ckpt / f"{_slug(phase)}_{self._phase_key(phase, candidates)}.json" if self.dir_ckpt else None
        if file and self.reuse and file.exists():
            self.progress.event(phase, status="done (checkpoint)")
            log.info("[%s] checkpoint da fase reutilizado: %s", phase, file.name)
            return PhaseResultLLM.model_validate_json(file.read_text(encoding="utf-8"))
        t0 = time.perf_counter()
        self.progress.event(phase, status="running", records=len(candidates))
        n_fallbacks = self._fallback_count(phase)
        if len(candidates) <= self.cfg.split_above:
            self.progress.event(phase, expected_calls=1, mode="chamada única", stage="equivalência")
            try:
                res = self._equivalence(phase, candidates, suppliers, "")
            except ProviderError as e:
                if self.progress.cancelled.is_set():
                    raise
                if not (e.truncated or e.transient) or len(candidates) <= 1:
                    res = self._contingency(phase, candidates, suppliers, "", e)
                else:
                    why = "cortada no limite de tokens" if e.truncated else "falhou"
                    log.warning("[%s] chamada única %s (%s); refazendo em duas etapas (por disciplina)", phase, why, e)
                    self.progress.event(phase, note=f"chamada única {why}: refeita por disciplina")
                    res = self._two_stage(phase, candidates, suppliers)
        else:
            res = self._two_stage(phase, candidates, suppliers)
        if file and self._fallback_count(phase) == n_fallbacks:  # com contingência, a fase não vira checkpoint
            _write_atomic(file, res.model_dump_json(indent=1))
        self.progress.event(phase, status="done", duration_s=round(time.perf_counter() - t0, 1))
        log.info("[%s] fase concluída em %.0f s — %d grupos", phase, time.perf_counter() - t0, len(res.groups))
        return res

    @staticmethod
    def _task(phase: str, subset: str) -> str:
        return "equivalence_" + _slug(phase) + (("_" + _slug(subset)[:40]) if subset else "")

    def _fallback_count(self, phase: str) -> int:
        with self.lock:
            return sum(1 for f in self.fallbacks if f[0] == phase)

    def _equivalence_resilient(self, phase: str, regs: list[Record], suppliers: list[str], subset: str) -> PhaseResultLLM:
        """Equivalência que não derruba a fase: tenta, divide o bloco ao meio se falhar e, no fim, usa a contingência."""
        try:
            return self._equivalence(phase, regs, suppliers, subset)
        except ProviderError as e:
            if self.progress.cancelled.is_set():
                raise
            if not (e.transient or e.truncated) or len(regs) <= MIN_SPLIT:
                return self._contingency(phase, regs, suppliers, subset, e)
            name = subset or phase
            half = len(regs) // 2
            log.warning("[%s] '%s' falhou com %d registros (%s); dividindo em duas partes de %d e %d", phase, name, len(regs), e,
                        half, len(regs) - half)
            self.progress.event(phase, plus_expected_calls=2, note=f"'{name}' falhou e foi dividido em duas partes")
            merged = PhaseResultLLM(groups=[], excluded_records=[], main_scope_divergences=[])
            for tag, part in (("a", regs[:half]), ("b", regs[half:])):
                res = self._equivalence_resilient(phase, part, suppliers, f"{name} ({tag})")
                for g in res.groups:
                    g.group_id = f"{tag}{g.group_id}"
                merged.groups += res.groups
                merged.excluded_records += res.excluded_records
                merged.main_scope_divergences += res.main_scope_divergences
            return merged

    def _contingency(self, phase: str, regs: list[Record], suppliers: list[str], subset: str, error: Exception) -> PhaseResultLLM:
        """Sem LLM: embeddings (se disponíveis e habilitados) ou bloco vazio (os registros viram "não classificado")."""
        name, task = subset or "fase inteira", self._task(phase, subset)
        embedder = fallback.get_embedder(self.cfg.fallback_model) if self.cfg.fallback_enabled else None
        res, mode = PhaseResultLLM(groups=[], excluded_records=[], main_scope_divergences=[]), "não classificado"
        if embedder is not None:
            try:
                res = fallback.group_by_similarity(regs, suppliers, embedder, self.cfg.fallback_threshold, discipline=subset)
                mode = "embeddings"
            except Exception as e:  # noqa: BLE001 — segue em frente sem os embeddings
                log.warning("[%s] contingência por embeddings falhou em '%s' (%s); registros seguem como não classificados", phase, name, e)
        with self.lock:
            self.fallbacks.append((phase, name, len(regs), mode, str(error)[:300]))
        self.progress.call(phase, task, status="fallback" if mode == "embeddings" else "skipped", end_s=self.progress.now(),
                           error=str(error)[:500], fallback=mode)
        self.progress.event(failure=f"{phase} / {name}: {error} → contingência: {mode}")
        if mode == "embeddings":
            log.warning("[%s] '%s' (%d registros): IA falhou (%s); agrupado sem LLM por embeddings: %d grupos para conferência",
                        phase, name, len(regs), error, len(res.groups))
        else:
            log.warning("[%s] '%s' (%d registros): IA falhou (%s) e não há contingência por embeddings; registros seguem como "
                        "não classificados. Rode de novo para tentar a IA só neste bloco.", phase, name, len(regs), error)
        return res

    def _equivalence(self, phase: str, regs: list[Record], suppliers: list[str], subset: str) -> PhaseResultLLM:
        header = (
            f"FASE: {phase}\nFORNECEDORES: {', '.join(suppliers)}\n"
            + (f"RECORTE: somente registros da disciplina '{subset}' (os demais registros da fase são analisados em outra chamada; "
               "não conclua que um serviço está ausente do fornecedor só porque não aparece neste recorte — use cobertura_indeterminada).\n" if subset else "")
            + f"TOTAL DE REGISTROS: {len(regs)}\n\nREGISTROS (um JSON por linha):\n"
        )
        body_text = "\n".join(json.dumps(r.to_model_dict(), ensure_ascii=False) for r in regs)
        task = self._task(phase, subset)
        return self._call(phase, task, self.cfg.system_prompt, header + body_text, PhaseResultLLM, self.cfg.max_tokens,  # type: ignore[return-value]
                            label=subset or "fase inteira", records=len(regs))

    def _partition(self, phase: str, regs: list[Record]) -> dict[str, str]:
        """Etapa 1: disciplina de cada registro, em lotes paralelos (com a mesma lista de disciplinas, para os lotes concordarem)."""
        batches = [regs[i : i + PARTITION_BATCH] for i in range(0, len(regs), PARTITION_BATCH)]

        def one_batch(i: int, part: list[Record]) -> list:
            content = f"Use preferencialmente estas disciplinas (mesmos nomes): {DEFAULT_DISCIPLINES}\n\n" + "\n".join(
                json.dumps({"id": r.id, "supplier": r.supplier, "hierarchy": " > ".join(r.context), "description": r.description[:300], "unit": r.unit},
                           ensure_ascii=False) for r in part)
            resp = self._call(phase, f"partition_{_slug(phase)}_{i}", PARTITION_PROMPT, content, DisciplinePartitionLLM, 16000,
                                label=f"classificação por disciplina · lote {i + 1}", records=len(part))
            return resp.records  # type: ignore[attr-defined]

        discipline: dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=len(batches)) as ex:
            futs = {ex.submit(one_batch, i, p): (i, p) for i, p in enumerate(batches)}
            for fut in as_completed(futs):
                try:
                    for c in fut.result():
                        discipline[c.record_id] = c.discipline.strip()
                except Exception as e:  # noqa: BLE001
                    if self.progress.cancelled.is_set():
                        raise
                    # contingência: disciplina = primeiro nível da hierarquia da proposta (ou "Não classificado")
                    i, part = futs[fut]
                    log.warning("[%s] classificação por disciplina (lote %d) falhou (%s); usando o primeiro nível da hierarquia", phase, i + 1, e)
                    self.progress.call(phase, f"partition_{_slug(phase)}_{i}", status="fallback", fallback="hierarquia", end_s=self.progress.now())
                    self.progress.event(failure=f"{phase} / classificação lote {i + 1}: {e} → contingência: hierarquia")
                    with self.lock:
                        self.fallbacks.append((phase, f"classificação por disciplina · lote {i + 1}", len(part), "hierarquia", str(e)[:300]))
                    for r in part:
                        discipline[r.id] = r.context[0].strip() if r.context else "Não classificado"
        return discipline

    def _two_stage(self, phase: str, regs: list[Record], suppliers: list[str]) -> PhaseResultLLM:
        n_batches = -(-len(regs) // PARTITION_BATCH)
        self.progress.event(phase, plus_expected_calls=n_batches, mode="por disciplina", stage="classificando disciplinas")
        discipline = self._partition(phase, regs)
        blocks: dict[str, list[Record]] = {}
        for r in regs:
            blocks.setdefault(discipline.get(r.id, "Não classificado"), []).append(r)

        limit = self.cfg.max_records_per_call
        tasks: list[tuple[str, list[Record]]] = []
        # ordem do orçamento (primeira linha de cada disciplina na base), para a numeração dos grupos seguir a obra
        for name, block in sorted(blocks.items(), key=lambda kv: min(r.source_row for r in kv[1])):
            if len(block) <= limit:
                tasks.append((name, block))
                continue
            # disciplina grande demais: divide pela hierarquia (item_id), mantendo itens dos vários fornecedores juntos
            log.warning("[%s] disciplina '%s' com %d registros (> %d): dividida em partes; equivalências entre partes podem não ser detectadas",
                        phase, name, len(block), limit)
            block = sorted(block, key=lambda r: (" > ".join(r.context[-1:]), r.description))
            for j in range(0, len(block), limit):
                tasks.append((f"{name} (parte {j // limit + 1})", block[j : j + limit]))
        self.progress.event(phase, plus_expected_calls=len(tasks), disciplines=len(tasks), stage="equivalência por disciplina")
        log.info("[%s] %d registros divididos em %d chamadas paralelas por disciplina", phase, len(regs), len(tasks))

        results: dict[int, PhaseResultLLM] = {}
        errors: list[str] = []
        with ThreadPoolExecutor(max_workers=max(1, len(tasks))) as ex:
            futs = {ex.submit(self._equivalence_resilient, phase, block, suppliers, name): (i, name) for i, (name, block) in enumerate(tasks)}
            for fut in as_completed(futs):
                i, name = futs[fut]
                try:
                    results[i] = fut.result()
                except Exception as e:  # noqa: BLE001 — só interrupção ou erro inesperado chegam aqui (falhas do provedor viram contingência)
                    errors.append(f"{name}: {e}")
                    self.progress.event(failure=f"{phase} / {name}: {e}")
                    log.error("[%s] falha na disciplina '%s': %s", phase, name, e)
        if errors:
            raise ProviderError(f"[{phase}] {len(errors)} de {len(tasks)} chamadas falharam (as concluídas foram salvas; rode de novo para retomar): "
                                + " | ".join(errors), transient=True)

        merged = PhaseResultLLM(groups=[], excluded_records=[], main_scope_divergences=[])
        for i, (name, _) in enumerate(tasks):  # ordem estável, independente de qual terminou primeiro
            res = results[i]
            prefix = f"D{i + 1:02d}-"
            for g in res.groups:
                g.group_id = prefix + g.group_id
            merged.groups += res.groups
            merged.excluded_records += res.excluded_records
            merged.main_scope_divergences += res.main_scope_divergences
        return merged


def test_connection(cfg: Config) -> str:
    """Uma chamada mínima com saída estruturada (mesmo caminho da análise) para validar credenciais e modelo.

    Returns:
        Resumo legível (provedor, modelo, tempo, tokens). Erros do provedor sobem como ProviderError.
    """
    prov, model_id = providers.split_model(cfg.model)
    provider = providers.get(prov, timeout_s=cfg.timeout_s, max_retries=cfg.max_retries, **cfg.provider_options.get(prov, {}))
    content = "\n".join(json.dumps(r, ensure_ascii=False) for r in (
        {"id": "T1", "description": "Ponto de tomada 2P+T 10A, incluindo eletroduto e fiação"},
        {"id": "T2", "description": "Demolição de alvenaria de tijolo cerâmico, inclusive retirada de entulho"},
    ))
    req = Request(task="test_connection", system=PARTITION_PROMPT, parts=[TextPart(content)], model=model_id, max_tokens=2000,
                  effort=cfg.effort, timeout_s=cfg.timeout_s)
    start = time.perf_counter()
    resp = provider.generate(req, DisciplinePartitionLLM)
    disciplines = ", ".join(f"{r.record_id}→{r.discipline}" for r in resp.obj.records)
    u = resp.usage
    return (f"provedor: {prov} · modelo: {resp.resolved_model or model_id} · {time.perf_counter() - start:.1f} s · "
            f"tokens {u.input} entrada / {u.output} saída\nresposta: {disciplines}")
