"""Leitura da base consolidada de propostas (.xlsx, .xlsm ou .csv) e montagem da hierarquia por id_item.

Regras: célula vazia vira None (nunca zero); números aceitam "1.234,56", "R$ 1.234,56" e "1234.56"; colunas desconhecidas
são preservadas em `extras` e enviadas ao modelo como contexto.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CAMPOS = {
    "id": ["id", "id_registro", "codigo_registro"],
    "fornecedor": ["fornecedor", "empresa", "proponente", "licitante", "razao_social"],
    "fase": ["fase", "etapa"],
    "id_item": ["id_item", "item", "codigo_item", "numero_item", "n_item", "cod_item", "codigo"],
    "descricao": ["descricao", "descricao_item", "servico", "descricao_do_servico", "discriminacao"],
    "especificacoes_do_edital": ["especificacoes_do_edital", "especificacoes", "especificacao", "especificacao_edital"],
    "unidade_medida": ["unidade_medida", "unidade", "un", "und", "unid", "unidade_de_medida"],
    "qtd": ["qtd", "quantidade", "qtde", "quant"],
    "valor_unitario": ["valor_unitario", "preco_unitario", "vl_unitario", "unitario", "valor_unit"],
    "valor_total": ["valor_total", "preco_total", "vl_total", "total", "valor"],
}
OBRIGATORIOS = ("fornecedor", "fase", "descricao")


def normalizar_cabecalho(nome: Any) -> str:
    s = unicodedata.normalize("NFKD", str(nome or "")).encode("ascii", "ignore").decode().lower().strip()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s


def _limpar(v: Any) -> str:
    return str(v).strip().replace("R$", "").replace(" ", "").replace(" ", "")


def detectar_decimal_virgula(valores: list[Any]) -> bool:
    """Padrão decimal do arquivo: True = vírgula decimal (1.234,56). Decide pelo conjunto, não célula a célula,
    porque "1.250" é ambíguo (mil duzentos e cinquenta no padrão brasileiro). Sem evidência, assume o padrão brasileiro."""
    virgula = ponto = 0
    for v in valores:
        if not isinstance(v, str):
            continue
        s = _limpar(v).strip("()-")
        if re.fullmatch(r"\d{1,3}(\.\d{3})*,\d+|\d+,\d+", s):
            virgula += 1
        elif re.fullmatch(r"\d{1,3}(,\d{3})*\.\d+|\d+\.\d{1,2}|\d+\.\d{4,}", s):
            ponto += 1
    return not (ponto > virgula)


def para_numero(v: Any, decimal_virgula: bool = True) -> float | None:
    """Converte célula em número; vazio/traço/texto não numérico → None (nunca 0)."""
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, int | float):
        return float(v)
    s = _limpar(v)
    if s in ("", "-", "—", "–", "n/a", "N/A", "NA"):
        return None
    neg = s.startswith("(") and s.endswith(")") or s.startswith("-")
    s = s.strip("()").lstrip("-")
    s = s.replace(".", "").replace(",", ".") if decimal_virgula else s.replace(",", "")
    try:
        n = float(s)
    except ValueError:
        return None
    return -n if neg else n


def texto(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def normalizar_fase(v: Any) -> str:
    s = texto(v)
    m = re.fullmatch(r"(?i)(fase|etapa)?\s*[-_ ]?\s*(\d+)", s)
    return f"Fase {int(m.group(2))}" if m else s


@dataclass
class Registro:
    id: str
    fornecedor: str
    fase: str
    id_item: str
    descricao: str
    especificacoes: str | None
    unidade: str | None
    qtd: float | None
    valor_unitario: float | None
    valor_total: float | None
    linha_origem: int
    extras: dict[str, str] = field(default_factory=dict)
    contexto: list[str] = field(default_factory=list)  # descrições dos níveis superiores (mesmo fornecedor e fase)
    pai: str | None = None
    filhos: list[str] = field(default_factory=list)

    @property
    def agregador(self) -> bool:
        """Possui filhos com valor: o valor dele é a soma/agrupamento dos filhos e não é comparado (evita dupla contagem)."""
        return bool(self.filhos)

    def para_modelo(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "fornecedor": self.fornecedor,
            "id_item": self.id_item,
            "hierarquia": " > ".join(self.contexto) if self.contexto else "",
            "descricao": self.descricao,
        }
        if self.especificacoes:
            d["especificacoes_do_edital"] = self.especificacoes
        for k, v in (("un", self.unidade), ("qtd", self.qtd), ("valor_unitario", self.valor_unitario), ("valor_total", self.valor_total)):
            if v is not None:
                d[k] = v
        if self.extras:
            d["outros"] = self.extras
        return d


def _ler_linhas(caminho: Path, aba: str | None) -> list[list[Any]]:
    suf = caminho.suffix.lower()
    if suf == ".csv":
        bruto = caminho.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                conteudo = bruto.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        dialeto = csv.Sniffer().sniff(conteudo[:5000], delimiters=";,\t|")
        return [list(r) for r in csv.reader(conteudo.splitlines(), dialeto)]
    if suf in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(caminho, data_only=True, read_only=True)
        ws = wb[aba] if aba else wb.worksheets[0]
        linhas = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
        return linhas
    raise ValueError(f"formato não suportado: {caminho.suffix} (use .xlsx, .xlsm ou .csv)")


def _localizar_cabecalho(linhas: list[list[Any]]) -> tuple[int, dict[str, int], dict[str, int]]:
    """Encontra a linha de cabeçalho (primeiras 30 linhas) e mapeia campo → coluna."""
    for i, linha in enumerate(linhas[:30]):
        normal = [normalizar_cabecalho(c) for c in linha]
        mapa: dict[str, int] = {}
        for campo, aliases in CAMPOS.items():
            for alias in aliases:
                if alias in normal and normal.index(alias) not in mapa.values():
                    mapa[campo] = normal.index(alias)
                    break
        if all(c in mapa for c in OBRIGATORIOS):
            extras = {normal[j] or f"coluna_{j + 1}": j for j in range(len(normal)) if j not in mapa.values() and normal[j]}
            return i, mapa, extras
    raise ValueError(
        "cabeçalho não encontrado: a base precisa ter ao menos as colunas fornecedor, fase e descricao "
        f"(aceitos também: {', '.join(a for c in OBRIGATORIOS for a in CAMPOS[c])})"
    )


def carregar_base(caminho: str | Path, aba: str | None = None) -> list[Registro]:
    caminho = Path(caminho)
    linhas = _ler_linhas(caminho, aba)
    i_cab, mapa, extras_cols = _localizar_cabecalho(linhas)

    def cel(linha: list[Any], campo: str) -> Any:
        j = mapa.get(campo)
        return linha[j] if j is not None and j < len(linha) else None

    dados = linhas[i_cab + 1 :]
    dv = detectar_decimal_virgula([cel(lin, c) for lin in dados for c in ("qtd", "valor_unitario", "valor_total")])
    num = lambda x: para_numero(x, dv)  # noqa: E731
    registros: list[Registro] = []
    vistos: set[str] = set()
    for n, linha in enumerate(linhas[i_cab + 1 :], start=i_cab + 2):
        if not any(texto(c) for c in linha):
            continue
        fornecedor, fase, descricao = texto(cel(linha, "fornecedor")), normalizar_fase(cel(linha, "fase")), texto(cel(linha, "descricao"))
        if not fornecedor and not descricao:
            continue
        rid = texto(cel(linha, "id")) or f"L{n}"
        if rid in vistos:
            rid = f"{rid}#L{n}"
        vistos.add(rid)
        extras = {k: texto(linha[j]) for k, j in extras_cols.items() if j < len(linha) and texto(linha[j])}
        registros.append(
            Registro(
                id=rid,
                fornecedor=fornecedor,
                fase=fase,
                id_item=texto(cel(linha, "id_item")),
                descricao=descricao,
                especificacoes=texto(cel(linha, "especificacoes_do_edital")) or None,
                unidade=texto(cel(linha, "unidade_medida")) or None,
                qtd=num(cel(linha, "qtd")),
                valor_unitario=num(cel(linha, "valor_unitario")),
                valor_total=num(cel(linha, "valor_total")),
                linha_origem=n,
                extras=extras,
            )
        )
    montar_hierarquia(registros)
    return registros


def _chave_item(id_item: str) -> tuple[str, ...]:
    partes = [p for p in re.split(r"[.\-/ ]+", id_item.strip()) if p]
    return tuple(p.lstrip("0") or "0" for p in partes)


def montar_hierarquia(registros: list[Registro]) -> None:
    """Liga cada registro ao ancestral mais próximo (mesmo fornecedor e fase) pelo prefixo do id_item.

    Um registro só vira AGREGADOR quando algum descendente tem valor_total; se os filhos não têm valor, o próprio
    registro continua sendo o item precificado.
    """
    por_bloco: dict[tuple[str, str], dict[tuple[str, ...], Registro]] = {}
    for r in registros:
        if r.id_item:
            por_bloco.setdefault((r.fornecedor, r.fase), {}).setdefault(_chave_item(r.id_item), r)
    for r in registros:
        if not r.id_item:
            continue
        indice = por_bloco[(r.fornecedor, r.fase)]
        chave = _chave_item(r.id_item)
        cadeia = []
        for k in range(len(chave) - 1, 0, -1):
            anc = indice.get(chave[:k])
            if anc is not None and anc is not r:
                cadeia.append(anc)
        if cadeia:
            r.pai = cadeia[0].id
        r.contexto = [f"{a.id_item} {a.descricao}" for a in reversed(cadeia)]
    ids = {r.id: r for r in registros}
    for r in registros:
        if r.valor_total is None:
            continue
        p = r.pai
        while p:
            anc = ids[p]
            if r.id not in anc.filhos:
                anc.filhos.append(r.id)
            p = anc.pai


def fases(registros: list[Registro]) -> list[str]:
    def chave(f: str) -> tuple[int, str]:
        m = re.search(r"\d+", f)
        return (int(m.group()) if m else 10**6, f)

    return sorted({r.fase for r in registros}, key=chave)


def fornecedores(registros: list[Registro]) -> list[str]:
    ordem: list[str] = []
    for r in registros:
        if r.fornecedor not in ordem:
            ordem.append(r.fornecedor)
    return ordem
