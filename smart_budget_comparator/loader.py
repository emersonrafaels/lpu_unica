"""Leitura das bases de propostas (.xlsx, .xlsm ou .csv) e montagem da hierarquia por item_id.

Formatos aceitos (separador ; , tab ou |, ou planilha Excel):
- com preços:  id;fornecedor;fase;item_id;descricao;tender_specs;unit;qtd;unit_price;total_price
- sem preços:  id;fornecedor;fase;item_id;descricao;tender_specs;unit;qtd
  (a análise fica só técnica: equivalência, cobertura e escopo; nenhum preço é suposto)
- uma base com tudo ou várias bases separadas (ex.: uma por fornecedor ou por fase): `load_inputs` junta os arquivos.
  Sem a coluna fornecedor, o nome do arquivo vira o fornecedor; sem a coluna fase, tudo fica em "Fase única".

Regras: célula vazia vira None (nunca zero); números aceitam "1.234,56", "R$ 1.234,56" e "1234.56"; colunas desconhecidas
são preservadas em `extras` e enviadas ao modelo como contexto.
"""

from __future__ import annotations

import csv
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# campo interno → nomes de coluna aceitos (normalizados: minúsculas, sem acento, "_" no lugar de espaços e símbolos).
# Os apelidos em português são dados da base do usuário e ficam como estão; os equivalentes em inglês também são aceitos.
FIELDS = {
    "id": ["id", "id_registro", "codigo_registro", "record_id"],
    "supplier": ["fornecedor", "empresa", "proponente", "licitante", "razao_social", "supplier", "vendor", "bidder"],
    "phase": ["fase", "etapa", "phase", "stage"],
    "item_id": ["id_item", "item", "codigo_item", "numero_item", "n_item", "cod_item", "codigo", "item_id", "item_code"],
    "description": ["descricao", "descricao_item", "servico", "descricao_do_servico", "discriminacao", "description", "service"],
    "tender_specs": ["especificacoes_do_edital", "especificacoes", "especificacao", "especificacao_edital", "tender_specs", "specifications"],
    "unit": ["unidade_medida", "unidade", "un", "und", "unid", "unidade_de_medida", "unit", "unit_of_measure", "uom"],
    "qty": ["qtd", "quantidade", "qtde", "quant", "qty", "quantity"],
    "unit_price": ["valor_unitario", "preco_unitario", "vl_unitario", "unitario", "valor_unit", "unit_price", "unit_value"],
    "total_price": ["valor_total", "preco_total", "vl_total", "total", "valor", "total_price", "total_value"],
}
REQUIRED_FIELDS = ("description",)
# além da descrição, o cabeçalho precisa ter ao menos 2 destes (evita confundir uma linha de título com o cabeçalho)
RECOGNITION_FIELDS = ("id", "supplier", "phase", "item_id", "tender_specs", "unit", "qty", "unit_price", "total_price")
SINGLE_PHASE = "Fase única"
log = logging.getLogger(__name__)


def normalize_header(name: Any) -> str:
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower().strip()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s


def _clean(v: Any) -> str:
    return str(v).strip().replace("R$", "").replace(" ", "").replace(" ", "")


def detect_decimal_comma(values_list: list[Any]) -> bool:
    """Padrão decimal do arquivo: True = vírgula decimal (1.234,56). Decide pelo conjunto, não célula a célula,
    porque "1.250" é ambíguo (mil duzentos e cinquenta no padrão brasileiro). Sem evidência, assume o padrão brasileiro."""
    commas = dots = 0
    for v in values_list:
        if not isinstance(v, str):
            continue
        s = _clean(v).strip("()-")
        if re.fullmatch(r"\d{1,3}(\.\d{3})*,\d+|\d+,\d+", s):
            commas += 1
        elif re.fullmatch(r"\d{1,3}(,\d{3})*\.\d+|\d+\.\d{1,2}|\d+\.\d{4,}", s):
            dots += 1
    return not (dots > commas)


def to_number(v: Any, decimal_comma: bool = True) -> float | None:
    """Converte célula em número; vazio/traço/texto não numérico → None (nunca 0)."""
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, int | float):
        return float(v)
    s = _clean(v)
    if s in ("", "-", "—", "–", "n/a", "N/A", "NA"):
        return None
    neg = s.startswith("(") and s.endswith(")") or s.startswith("-")
    s = s.strip("()").lstrip("-")
    s = s.replace(".", "").replace(",", ".") if decimal_comma else s.replace(",", "")
    try:
        n = float(s)
    except ValueError:
        return None
    return -n if neg else n


def text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def normalize_phase(v: Any) -> str:
    s = text(v)
    m = re.fullmatch(r"(?i)(fase|etapa)?\s*[-_ ]?\s*(\d+)", s)
    return f"Fase {int(m.group(2))}" if m else s


@dataclass
class Record:
    id: str
    supplier: str
    phase: str
    item_id: str
    description: str
    specifications: str | None
    unit: str | None
    qty: float | None
    unit_price: float | None
    total_price: float | None
    source_row: int
    extras: dict[str, str] = field(default_factory=dict)
    file_name: str = ""  # arquivo de origem (bases separadas)
    context: list[str] = field(default_factory=list)  # descrições dos níveis superiores (mesmo fornecedor e fase)
    parent: str | None = None
    children: list[str] = field(default_factory=list)

    @property
    def aggregator(self) -> bool:
        """Possui filhos com valor: o valor dele é a soma/agrupamento dos filhos e não é comparado (evita dupla contagem)."""
        return bool(self.children)

    def to_model_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "supplier": self.supplier,
            "item_id": self.item_id,
            "hierarchy": " > ".join(self.context) if self.context else "",
            "description": self.description,
        }
        if self.specifications:
            d["tender_specs"] = self.specifications
        for k, v in (("unit", self.unit), ("qty", self.qty), ("unit_price", self.unit_price), ("total_price", self.total_price)):
            if v is not None:
                d[k] = v
        if self.extras:
            d["others"] = self.extras
        return d


def _read_rows(path: Path, sheet: str | None) -> list[list[Any]]:
    suf = path.suffix.lower()
    if suf == ".csv":
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                content = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        dialect = csv.Sniffer().sniff(content[:5000], delimiters=";,\t|")
        return [list(r) for r in csv.reader(content.splitlines(), dialect)]
    if suf in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        if sheet and sheet not in wb.sheetnames:
            wb.close()
            raise ValueError(f"{path.name}: aba '{sheet}' não encontrada (abas: {', '.join(wb.sheetnames)})")
        ws = wb[sheet] if sheet else wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
        return rows
    raise ValueError(f"formato não suportado: {path.suffix} (use .xlsx, .xlsm ou .csv)")


def _find_header(rows: list[list[Any]]) -> tuple[int, dict[str, int], dict[str, int]]:
    """Encontra a linha de cabeçalho (primeiras 30 linhas) e mapeia campo → coluna."""
    for i, row in enumerate(rows[:30]):
        normal = [normalize_header(c) for c in row]
        mapping: dict[str, int] = {}
        for field_name, aliases in FIELDS.items():
            for alias in aliases:
                if alias in normal and normal.index(alias) not in mapping.values():
                    mapping[field_name] = normal.index(alias)
                    break
        if all(c in mapping for c in REQUIRED_FIELDS) and sum(c in mapping for c in RECOGNITION_FIELDS) >= 2:
            extras = {normal[j] or f"coluna_{j + 1}": j for j in range(len(normal)) if j not in mapping.values() and normal[j]}
            return i, mapping, extras
    raise ValueError(
        "cabeçalho não encontrado nas 30 primeiras linhas: a base precisa da coluna descricao e de pelo menos duas destas: "
        "id, fornecedor, fase, id_item, especificacoes_do_edital, unidade_medida, qtd, valor_unitario, valor_total"
    )


def load_input(path: str | Path, sheet: str | None = None, hierarchy: bool = True) -> list[Record]:
    """Lê uma base. Sem coluna fornecedor, usa o nome do arquivo; sem coluna fase, "Fase única"."""
    path = Path(path)
    rows = _read_rows(path, sheet)
    header_idx, mapping, extras_cols = _find_header(rows)
    if "supplier" not in mapping:
        log.warning("%s: sem coluna fornecedor; todos os registros ficam com o fornecedor '%s' (nome do arquivo)", path.name, path.stem)
    if "phase" not in mapping:
        log.warning("%s: sem coluna fase; todos os registros ficam em '%s'", path.name, SINGLE_PHASE)
    if "unit_price" not in mapping and "total_price" not in mapping:
        log.info("%s: base sem colunas de preço; a análise fica só técnica (equivalência, cobertura e escopo)", path.name)

    def cell_ref(row: list[Any], field_name: str) -> Any:
        j = mapping.get(field_name)
        return row[j] if j is not None and j < len(row) else None

    data = rows[header_idx + 1 :]
    dv = detect_decimal_comma([cell_ref(lin, c) for lin in data for c in ("qty", "unit_price", "total_price")])
    num = lambda x: to_number(x, dv)  # noqa: E731
    records: list[Record] = []
    seen: set[str] = set()
    for n, row in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
        if not any(text(c) for c in row):
            continue
        supplier = text(cell_ref(row, "supplier")) if "supplier" in mapping else path.stem
        phase = normalize_phase(cell_ref(row, "phase")) if "phase" in mapping else SINGLE_PHASE
        description = text(cell_ref(row, "description"))
        if not description and not ("supplier" in mapping and supplier):
            continue
        rid = text(cell_ref(row, "id")) or f"L{n}"
        if rid in seen:
            rid = f"{rid}#L{n}"
        seen.add(rid)
        extras = {k: text(row[j]) for k, j in extras_cols.items() if j < len(row) and text(row[j])}
        records.append(
            Record(
                id=rid,
                supplier=supplier,
                phase=phase,
                item_id=text(cell_ref(row, "item_id")),
                description=description,
                specifications=text(cell_ref(row, "tender_specs")) or None,
                unit=text(cell_ref(row, "unit")) or None,
                qty=num(cell_ref(row, "qty")),
                unit_price=num(cell_ref(row, "unit_price")),
                total_price=num(cell_ref(row, "total_price")),
                source_row=n,
                extras=extras,
                file_name=path.name,
            )
        )
    if hierarchy:
        build_hierarchy(records)
    return records


def load_inputs(paths: list[str | Path] | str | Path, sheet: str | None = None) -> list[Record]:
    """Junta uma ou várias bases (ex.: uma por fornecedor) numa só lista de registros.

    - ids repetidos entre arquivos ganham o prefixo do arquivo (B1-, B2-...), para que cada registro seja único;
    - a ordem de origem segue a ordem dos arquivos (a numeração dos grupos acompanha a base);
    - `aba`: aplicada às planilhas que a tiverem; nas demais, vale a primeira aba;
    - o mesmo fornecedor e fase em mais de um arquivo gera aviso (possível base duplicada).
    """
    path_list = [Path(c) for c in (paths if isinstance(paths, list | tuple) else [paths])]
    if len(path_list) == 1:
        return load_input(path_list[0], sheet)
    per_file: list[list[Record]] = []
    for file in path_list:
        file_sheet = sheet
        if sheet and file.suffix.lower() in (".xlsx", ".xlsm"):
            import openpyxl

            wb = openpyxl.load_workbook(file, read_only=True)
            if sheet not in wb.sheetnames:
                log.warning("%s: aba '%s' não existe; usando a primeira aba", file.name, sheet)
                file_sheet = None
            wb.close()
        elif file.suffix.lower() == ".csv":
            file_sheet = None
        per_file.append(load_input(file, file_sheet, hierarchy=False))

    counts: dict[str, int] = {}
    for regs in per_file:
        for rid in {r.id for r in regs}:
            counts[rid] = counts.get(rid, 0) + 1
    collide = any(n > 1 for n in counts.values())
    blocks: dict[tuple[str, str], list[str]] = {}
    all_records: list[Record] = []
    for k, (file, regs) in enumerate(zip(path_list, per_file, strict=True), start=1):
        for r in regs:
            if collide:
                r.id = f"B{k}-{r.id}"
            r.source_row += k * 1_000_000  # ordem dos arquivos, depois a linha
            blocks.setdefault((r.supplier, r.phase), [])
            if file.name not in blocks[(r.supplier, r.phase)]:
                blocks[(r.supplier, r.phase)].append(file.name)
        all_records += regs
    if collide:
        log.info("ids repetidos entre as bases: os registros receberam o prefixo do arquivo (B1-, B2-...)")
    for (supplier, phase), files in blocks.items():
        if len(files) > 1:
            log.warning("%s / %s aparece em mais de um arquivo (%s): confira se não é a mesma proposta duplicada", supplier, phase, ", ".join(files))
    build_hierarchy(all_records)
    log.info("%d bases juntadas: %d registros", len(path_list), len(all_records))
    return all_records


def has_prices(records: list[Record]) -> bool:
    return any(r.unit_price is not None or r.total_price is not None for r in records)


def inspect_input(path: str | Path, sheet: str | None = None) -> dict[str, Any]:
    """Resumo de uma base para o painel: colunas reconhecidas, fornecedores, fases e se tem preços."""
    path = Path(path)
    rows = _read_rows(path, sheet)
    _, mapping, extras = _find_header(rows)
    regs = load_input(path, sheet, hierarchy=False)
    return {
        "columns": [c for c in FIELDS if c in mapping], "extras": list(extras), "records": len(regs),
        "suppliers": suppliers(regs), "phases": phases(regs), "has_prices": has_prices(regs),
        "supplier_from_file": "supplier" not in mapping, "single_phase": "phase" not in mapping,
    }


def _item_key(item_id: str) -> tuple[str, ...]:
    parts = [p for p in re.split(r"[.\-/ ]+", item_id.strip()) if p]
    return tuple(p.lstrip("0") or "0" for p in parts)


def build_hierarchy(records: list[Record]) -> None:
    """Liga cada registro ao ancestral mais próximo (mesmo fornecedor e fase) pelo prefixo do item_id.

    Um registro só vira AGREGADOR quando algum descendente tem total_price; se os filhos não têm valor, o próprio
    registro continua sendo o item precificado. Em blocos (fornecedor + fase) sem nenhum preço, o sinal é a quantidade:
    vira agregador quem tem descendente com qtd (categorias e títulos normalmente não têm quantidade).
    """
    has_price = {(r.supplier, r.phase) for r in records if r.total_price is not None}

    def measured(r: Record) -> bool:
        return r.total_price is not None if (r.supplier, r.phase) in has_price else r.qty is not None

    per_block: dict[tuple[str, str], dict[tuple[str, ...], Record]] = {}
    for r in records:
        if r.item_id:
            per_block.setdefault((r.supplier, r.phase), {}).setdefault(_item_key(r.item_id), r)
    for r in records:
        if not r.item_id:
            continue
        lookup = per_block[(r.supplier, r.phase)]
        key = _item_key(r.item_id)
        chain = []
        for k in range(len(key) - 1, 0, -1):
            anc = lookup.get(key[:k])
            if anc is not None and anc is not r:
                chain.append(anc)
        if chain:
            r.parent = chain[0].id
        r.context = [f"{a.item_id} {a.description}" for a in reversed(chain)]
    ids = {r.id: r for r in records}
    for r in records:
        if not measured(r):
            continue
        p = r.parent
        while p:
            anc = ids[p]
            if r.id not in anc.children:
                anc.children.append(r.id)
            p = anc.parent


def phases(records: list[Record]) -> list[str]:
    def key(f: str) -> tuple[int, str]:
        m = re.search(r"\d+", f)
        return (int(m.group()) if m else 10**6, f)

    return sorted({r.phase for r in records}, key=key)


def suppliers(records: list[Record]) -> list[str]:
    order: list[str] = []
    for r in records:
        if r.supplier not in order:
            order.append(r.supplier)
    return order
