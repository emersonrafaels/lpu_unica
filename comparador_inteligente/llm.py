"""Etapa do modelo: por fase, envia os registros candidatos e recebe os grupos de comparação (só ids).

Velocidade
- Fases são analisadas em paralelo (pipeline) e, dentro de cada fase grande, as chamadas por disciplina também.
- Um semáforo global limita as chamadas simultâneas ao provedor (llm.max_paralelo).
- Fases com mais de `llm.paralelizar_acima` registros são divididas: (1) o modelo classifica a disciplina de cada
  registro (lotes em paralelo, saída curta); (2) uma chamada de equivalência por disciplina, todas em paralelo.
  A latência passa a ser a da maior disciplina, não a da fase inteira.
- Se uma chamada única for cortada no limite de tokens, a fase é refeita automaticamente em duas etapas.

Checkpoints (pasta de saída)
- cache_llm/<tarefa>_<hash>.json: cada chamada concluída, gravada na hora (escrita atômica). A chave inclui modelo,
  prompt e conteúdo, então mudar qualquer um deles invalida só o que mudou.
- checkpoints/<fase>_<hash>.json: resultado completo da fase; uma nova execução pula a fase inteira.
- progresso.json: andamento (chamadas concluídas por fase, tokens, falhas), atualizado durante a execução.
Uma falha em uma chamada não interrompe as outras; ao rodar de novo, só o que faltou é refeito.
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
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from . import providers
from .config import Config
from .loader import Registro
from .providers import ProviderError, Request, TextPart
from .schemas import ParticaoDisciplinasLLM, ResultadoFaseLLM

log = logging.getLogger(__name__)

PROMPT_PARTICAO = """Você é engenheiro orçamentista. Classifique cada registro de proposta de obra abaixo em UMA disciplina de
engenharia, usando nomes padronizados e consistentes entre fornecedores (o mesmo serviço deve receber a mesma disciplina,
qualquer que seja o fornecedor ou a hierarquia). Use poucas disciplinas amplas (no máximo 15), por exemplo: Serviços
preliminares e canteiro; Administração local e custos indiretos; Demolições e retiradas; Infraestrutura e fundações;
Estrutura; Alvenaria e vedações; Revestimentos, pisos e forros; Pintura; Esquadrias e vidros; Cobertura e
impermeabilização; Instalações elétricas e telecom; Instalações hidrossanitárias; Climatização e exaustão;
Prevenção e combate a incêndio; Acabamentos, mobiliário e comunicação visual; Limpeza e desmobilização; Outros.
Itens que não são serviço (totais, subtotais, observações, instruções) vão em "Outros".
Responda com todos os ids recebidos, sem omitir nenhum."""

DISCIPLINAS_PADRAO = (
    "Serviços preliminares e canteiro; Administração local e custos indiretos; Demolições e retiradas; Infraestrutura e "
    "fundações; Estrutura; Alvenaria e vedações; Revestimentos, pisos e forros; Pintura; Esquadrias e vidros; Cobertura e "
    "impermeabilização; Instalações elétricas e telecom; Instalações hidrossanitárias; Climatização e exaustão; Prevenção e "
    "combate a incêndio; Acabamentos, mobiliário e comunicação visual; Limpeza e desmobilização; Outros"
)
LOTE_PARTICAO = 300
# Suba ao mudar como os resultados das chamadas são combinados numa fase: invalida só os checkpoints de fase
# (as chamadas individuais em cache_llm/ continuam valendo, então refazer a fase não chama a API).
VERSAO_CHECKPOINT_FASE = 2


def _slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_") or hashlib.md5(s.encode()).hexdigest()[:6]


def _gravar_atomico(arq: Path, conteudo: str) -> None:
    """Grava em arquivo temporário e renomeia: um checkpoint nunca fica pela metade, mesmo se o processo cair."""
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_suffix(arq.suffix + f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(conteudo, encoding="utf-8")
    # No Windows (sobretudo em pastas do OneDrive/antivírus), o destino pode estar bloqueado por um instante.
    for tentativa in range(8):
        try:
            os.replace(tmp, arq)
            return
        except PermissionError:
            if tentativa == 7:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05 * 2**tentativa)


class Simulado:
    """Respostas lidas de um JSON {fase: ResultadoFaseLLM} — para testes e reprocessamento sem custo."""

    def __init__(self, arquivo: str | Path):
        self.dados = json.loads(Path(arquivo).read_text(encoding="utf-8"))

    def resultado(self, fase: str) -> ResultadoFaseLLM:
        if fase not in self.dados:
            raise KeyError(f"respostas simuladas sem a fase '{fase}'")
        return ResultadoFaseLLM.model_validate(self.dados[fase])


class Progresso:
    """progresso.json: andamento da execução, regravado (atomicamente) a cada evento."""

    def __init__(self, arq: Path | None):
        self.arq = arq
        self.lock = threading.Lock()
        self.inicio = time.perf_counter()
        self.cancelado = threading.Event()  # o painel pede a interrupção: chamadas novas não começam; as em andamento terminam
        self.dados: dict[str, Any] = {"inicio": datetime.now().isoformat(timespec="seconds"), "status": "executando", "etapa": "iniciando",
                                      "fases": {}, "tokens_entrada": 0, "tokens_saida": 0, "chamadas_api": 0, "chamadas_cache": 0,
                                      "falhas": [], "chamadas": []}

    def _fase(self, fase: str) -> dict[str, Any]:
        return self.dados["fases"].setdefault(fase, {"status": "pendente", "chamadas_previstas": 0, "chamadas_concluidas": 0})

    def evento(self, fase: str | None = None, **kw: Any) -> None:
        with self.lock:
            alvo = self._fase(fase) if fase else self.dados
            for k, v in kw.items():
                if k.startswith("mais_"):
                    alvo[k[5:]] = alvo.get(k[5:], 0) + v
                elif k == "falha":
                    self.dados["falhas"].append(v)
                else:
                    alvo[k] = v
            self._gravar()

    def chamada(self, fase: str, tarefa: str, **kw: Any) -> dict[str, Any]:
        """Cria ou atualiza o registro de uma chamada ao modelo (linha do tempo do painel)."""
        with self.lock:
            reg = next((c for c in self.dados["chamadas"] if c["tarefa"] == tarefa and c["fase"] == fase), None)
            if reg is None:
                reg = {"fase": fase, "tarefa": tarefa, "status": "na_fila", "na_fila_s": self.agora()}
                self.dados["chamadas"].append(reg)
            reg.update(kw)
            self._gravar()
            return reg

    def agora(self) -> float:
        return round(time.perf_counter() - self.inicio, 2)

    def snapshot(self) -> dict[str, Any]:
        """Cópia independente do estado (para o painel ler enquanto as threads escrevem)."""
        with self.lock:
            return json.loads(json.dumps({**self.dados, "decorrido_s": self.agora()}, ensure_ascii=False, default=str))

    def _gravar(self) -> None:
        self.dados["decorrido_s"] = round(time.perf_counter() - self.inicio, 1)
        if self.arq:
            try:  # o progresso é informativo: nunca derruba uma chamada que deu certo
                _gravar_atomico(self.arq, json.dumps(self.dados, ensure_ascii=False, indent=1))
            except OSError as e:
                log.debug("progresso.json não atualizado: %s", e)

    def resumo(self, fase: str) -> str:
        f = self._fase(fase)
        return f"{f['chamadas_concluidas']}/{f['chamadas_previstas']}"


class AnalisadorLLM:
    def __init__(self, cfg: Config, dir_trabalho: Path | None, refazer: bool = False, progresso: Progresso | None = None):
        self.cfg = cfg
        self.reutilizar = cfg.cache and not refazer
        self.dir_cache = dir_trabalho / "cache_llm" if dir_trabalho else None
        self.dir_ckpt = dir_trabalho / "checkpoints" if dir_trabalho else None
        self.progresso = progresso or Progresso(dir_trabalho / "progresso.json" if dir_trabalho else None)
        prov, self.modelo_id = providers.split_model(cfg.modelo)
        self.nome_provedor = prov
        # opções de [llm.provider_options.<provedor>] (ex.: IARA: ambiente, backend, catálogo de modelos)
        self.provedor = providers.get(prov, timeout_s=cfg.timeout_s, max_retries=cfg.max_retries, **cfg.provider_options.get(prov, {}))
        self.semaforo = threading.BoundedSemaphore(max(1, cfg.max_paralelo))
        self.lock = threading.Lock()
        self.modelos_usados: set[str] = set()

    # ------------------------------------------------------------------ chamada com checkpoint
    def _chamar(self, fase: str, tarefa: str, sistema: str, conteudo: str, saida: type[BaseModel], max_tokens: int,
                rotulo: str = "", registros: int = 0) -> BaseModel:
        req = Request(task=tarefa, system=sistema, parts=[TextPart(conteudo)], model=self.modelo_id, max_tokens=max_tokens,
                      effort=self.cfg.effort, timeout_s=self.cfg.timeout_s)
        chave = req.key(saida, self.nome_provedor)
        arq = self.dir_cache / f"{tarefa}_{chave[:16]}.json" if self.dir_cache else None
        etapa = "particao" if saida is ParticaoDisciplinasLLM else "equivalencia"
        self.progresso.chamada(fase, tarefa, rotulo=rotulo or tarefa, etapa=etapa, registros=registros)
        if arq and self.reutilizar and arq.exists():
            dados = json.loads(arq.read_text(encoding="utf-8"))
            with self.lock:
                self.modelos_usados.add(dados.get("modelo", self.cfg.modelo))
            agora = self.progresso.agora()
            self.progresso.chamada(fase, tarefa, status="checkpoint", inicio_s=agora, fim_s=agora)
            self.progresso.evento(fase, mais_chamadas_concluidas=1)
            self.progresso.evento(mais_chamadas_cache=1)
            log.info("[%s] %s: checkpoint reutilizado (%s)", fase, tarefa, self.progresso.resumo(fase))
            return saida.model_validate(dados["resposta"])
        t0 = time.perf_counter()
        try:
            with self.semaforo:  # limite global de chamadas simultâneas ao provedor
                if self.progresso.cancelado.is_set():
                    raise ProviderError(f"[{tarefa}] execução interrompida antes desta chamada", transient=True)
                self.progresso.chamada(fase, tarefa, status="executando", inicio_s=self.progresso.agora())
                log.info("[%s] %s: chamando %s (%d caracteres)...", fase, tarefa, self.cfg.modelo, len(conteudo))
                resp = self.provedor.generate(req, saida)
        except Exception as e:
            interrompida = self.progresso.cancelado.is_set() and "interrompida" in str(e)
            self.progresso.chamada(fase, tarefa, status="interrompida" if interrompida else "falhou", fim_s=self.progresso.agora(),
                                   erro=str(e)[:500])
            raise
        self.progresso.chamada(fase, tarefa, status="concluida", fim_s=self.progresso.agora(), tokens_entrada=resp.usage.input,
                               tokens_saida=resp.usage.output, modelo=resp.resolved_model)
        with self.lock:
            self.modelos_usados.add(resp.resolved_model)
        if arq:
            _gravar_atomico(arq, json.dumps({"modelo": resp.resolved_model, "tarefa": tarefa, "gravado_em": datetime.now().isoformat(timespec="seconds"),
                                             "tokens": [resp.usage.input, resp.usage.output], "resposta": resp.obj.model_dump()},
                                            ensure_ascii=False, indent=1))
        self.progresso.evento(fase, mais_chamadas_concluidas=1)
        self.progresso.evento(mais_chamadas_api=1, mais_tokens_entrada=resp.usage.input, mais_tokens_saida=resp.usage.output)
        log.info("[%s] %s: ok em %.0f s — tokens %d/%d (%s)", fase, tarefa, time.perf_counter() - t0, resp.usage.input,
                 resp.usage.output, self.progresso.resumo(fase))
        return resp.obj

    # ------------------------------------------------------------------ fase (com checkpoint)
    def _chave_fase(self, fase: str, candidatos: list[Registro]) -> str:
        base = json.dumps([VERSAO_CHECKPOINT_FASE, self.cfg.modelo, self.cfg.effort, self.cfg.prompt_sistema, PROMPT_PARTICAO, self.cfg.max_registros_por_chamada,
                           self.cfg.paralelizar_acima, [r.para_modelo() for r in candidatos]], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(base.encode()).hexdigest()[:16]

    def analisar_fase(self, fase: str, candidatos: list[Registro], fornecedores: list[str]) -> ResultadoFaseLLM:
        arq = self.dir_ckpt / f"{_slug(fase)}_{self._chave_fase(fase, candidatos)}.json" if self.dir_ckpt else None
        if arq and self.reutilizar and arq.exists():
            self.progresso.evento(fase, status="concluida (checkpoint)")
            log.info("[%s] checkpoint da fase reutilizado: %s", fase, arq.name)
            return ResultadoFaseLLM.model_validate_json(arq.read_text(encoding="utf-8"))
        t0 = time.perf_counter()
        self.progresso.evento(fase, status="executando", registros=len(candidatos))
        if len(candidatos) <= self.cfg.paralelizar_acima:
            self.progresso.evento(fase, chamadas_previstas=1, modo="chamada única", etapa="equivalência")
            try:
                res = self._equivalencia(fase, candidatos, fornecedores, "")
            except ProviderError as e:
                if not e.truncated:
                    raise
                log.warning("[%s] resposta cortada no limite de tokens; refazendo em duas etapas (por disciplina)", fase)
                self.progresso.evento(fase, observacao="resposta única cortada no limite de tokens: refeita por disciplina")
                res = self._em_duas_etapas(fase, candidatos, fornecedores)
        else:
            res = self._em_duas_etapas(fase, candidatos, fornecedores)
        if arq:
            _gravar_atomico(arq, res.model_dump_json(indent=1))
        self.progresso.evento(fase, status="concluida", duracao_s=round(time.perf_counter() - t0, 1))
        log.info("[%s] fase concluída em %.0f s — %d grupos", fase, time.perf_counter() - t0, len(res.grupos))
        return res

    def _equivalencia(self, fase: str, regs: list[Registro], fornecedores: list[str], recorte: str) -> ResultadoFaseLLM:
        cab = (
            f"FASE: {fase}\nFORNECEDORES: {', '.join(fornecedores)}\n"
            + (f"RECORTE: somente registros da disciplina '{recorte}' (os demais registros da fase são analisados em outra chamada; "
               "não conclua que um serviço está ausente do fornecedor só porque não aparece neste recorte — use cobertura_indeterminada).\n" if recorte else "")
            + f"TOTAL DE REGISTROS: {len(regs)}\n\nREGISTROS (um JSON por linha):\n"
        )
        corpo = "\n".join(json.dumps(r.para_modelo(), ensure_ascii=False) for r in regs)
        tarefa = "equivalencia_" + _slug(fase) + (("_" + _slug(recorte)[:40]) if recorte else "")
        return self._chamar(fase, tarefa, self.cfg.prompt_sistema, cab + corpo, ResultadoFaseLLM, self.cfg.max_tokens,  # type: ignore[return-value]
                            rotulo=recorte or "fase inteira", registros=len(regs))

    def _particao(self, fase: str, regs: list[Registro]) -> dict[str, str]:
        """Etapa 1: disciplina de cada registro, em lotes paralelos (com a mesma lista de disciplinas, para os lotes concordarem)."""
        lotes = [regs[i : i + LOTE_PARTICAO] for i in range(0, len(regs), LOTE_PARTICAO)]

        def um_lote(i: int, parte: list[Registro]) -> list:
            conteudo = f"Use preferencialmente estas disciplinas (mesmos nomes): {DISCIPLINAS_PADRAO}\n\n" + "\n".join(
                json.dumps({"id": r.id, "fornecedor": r.fornecedor, "hierarquia": " > ".join(r.contexto), "descricao": r.descricao[:300], "un": r.unidade},
                           ensure_ascii=False) for r in parte)
            resp = self._chamar(fase, f"particao_{_slug(fase)}_{i}", PROMPT_PARTICAO, conteudo, ParticaoDisciplinasLLM, 16000,
                                rotulo=f"classificação por disciplina · lote {i + 1}", registros=len(parte))
            return resp.registros  # type: ignore[attr-defined]

        disciplina: dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=len(lotes)) as ex:
            for fut in as_completed([ex.submit(um_lote, i, p) for i, p in enumerate(lotes)]):
                for c in fut.result():
                    disciplina[c.id_registro] = c.disciplina.strip()
        return disciplina

    def _em_duas_etapas(self, fase: str, regs: list[Registro], fornecedores: list[str]) -> ResultadoFaseLLM:
        n_lotes = -(-len(regs) // LOTE_PARTICAO)
        self.progresso.evento(fase, mais_chamadas_previstas=n_lotes, modo="por disciplina", etapa="classificando disciplinas")
        disciplina = self._particao(fase, regs)
        blocos: dict[str, list[Registro]] = {}
        for r in regs:
            blocos.setdefault(disciplina.get(r.id, "Não classificado"), []).append(r)

        limite = self.cfg.max_registros_por_chamada
        tarefas: list[tuple[str, list[Registro]]] = []
        # ordem do orçamento (primeira linha de cada disciplina na base), para a numeração dos grupos seguir a obra
        for nome, bloco in sorted(blocos.items(), key=lambda kv: min(r.linha_origem for r in kv[1])):
            if len(bloco) <= limite:
                tarefas.append((nome, bloco))
                continue
            # disciplina grande demais: divide pela hierarquia (id_item), mantendo itens dos vários fornecedores juntos
            log.warning("[%s] disciplina '%s' com %d registros (> %d): dividida em partes; equivalências entre partes podem não ser detectadas",
                        fase, nome, len(bloco), limite)
            bloco = sorted(bloco, key=lambda r: (" > ".join(r.contexto[-1:]), r.descricao))
            for j in range(0, len(bloco), limite):
                tarefas.append((f"{nome} (parte {j // limite + 1})", bloco[j : j + limite]))
        self.progresso.evento(fase, mais_chamadas_previstas=len(tarefas), disciplinas=len(tarefas), etapa="equivalência por disciplina")
        log.info("[%s] %d registros divididos em %d chamadas paralelas por disciplina", fase, len(regs), len(tarefas))

        resultados: dict[int, ResultadoFaseLLM] = {}
        erros: list[str] = []
        with ThreadPoolExecutor(max_workers=max(1, len(tarefas))) as ex:
            futs = {ex.submit(self._equivalencia, fase, bloco, fornecedores, nome): (i, nome) for i, (nome, bloco) in enumerate(tarefas)}
            for fut in as_completed(futs):
                i, nome = futs[fut]
                try:
                    resultados[i] = fut.result()
                except Exception as e:  # noqa: BLE001 — as demais disciplinas continuam e ficam salvas
                    erros.append(f"{nome}: {e}")
                    self.progresso.evento(falha=f"{fase} / {nome}: {e}")
                    log.error("[%s] falha na disciplina '%s': %s", fase, nome, e)
        if erros:
            raise ProviderError(f"[{fase}] {len(erros)} de {len(tarefas)} chamadas falharam (as concluídas foram salvas; rode de novo para retomar): "
                                + " | ".join(erros), transient=True)

        juntos = ResultadoFaseLLM(grupos=[], registros_excluidos=[], principais_divergencias_escopo=[])
        for i, (nome, _) in enumerate(tarefas):  # ordem estável, independente de qual terminou primeiro
            res = resultados[i]
            prefixo = f"D{i + 1:02d}-"
            for g in res.grupos:
                g.id_grupo = prefixo + g.id_grupo
            juntos.grupos += res.grupos
            juntos.registros_excluidos += res.registros_excluidos
            juntos.principais_divergencias_escopo += res.principais_divergencias_escopo
        return juntos


def testar_conexao(cfg: Config) -> str:
    """Uma chamada mínima com saída estruturada (mesmo caminho da análise) para validar credenciais e modelo.

    Returns:
        Resumo legível (provedor, modelo, tempo, tokens). Erros do provedor sobem como ProviderError.
    """
    prov, modelo_id = providers.split_model(cfg.modelo)
    provedor = providers.get(prov, timeout_s=cfg.timeout_s, max_retries=cfg.max_retries, **cfg.provider_options.get(prov, {}))
    conteudo = "\n".join(json.dumps(r, ensure_ascii=False) for r in (
        {"id": "T1", "descricao": "Ponto de tomada 2P+T 10A, incluindo eletroduto e fiação"},
        {"id": "T2", "descricao": "Demolição de alvenaria de tijolo cerâmico, inclusive retirada de entulho"},
    ))
    req = Request(task="teste_conexao", system=PROMPT_PARTICAO, parts=[TextPart(conteudo)], model=modelo_id, max_tokens=2000,
                  effort=cfg.effort, timeout_s=cfg.timeout_s)
    inicio = time.perf_counter()
    resp = provedor.generate(req, ParticaoDisciplinasLLM)
    disciplinas = ", ".join(f"{r.id_registro}→{r.disciplina}" for r in resp.obj.registros)
    u = resp.usage
    return (f"provedor: {prov} · modelo: {resp.resolved_model or modelo_id} · {time.perf_counter() - inicio:.1f} s · "
            f"tokens {u.input} entrada / {u.output} saída\nresposta: {disciplinas}")
