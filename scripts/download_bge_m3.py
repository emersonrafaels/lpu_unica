"""Baixa o modelo de embeddings BAAI/bge-m3 para models/bge-m3/ (fora do git), usado na contingência sem LLM.

Uso (na raiz do projeto, com o .venv ativo):
    python scripts/download_bge_m3.py              # baixa (ou completa um download interrompido)
    python scripts/download_bge_m3.py --check      # baixa e testa carregando com sentence-transformers
    python scripts/download_bge_m3.py --force      # baixa tudo de novo

Depois disso, a contingência ([fallback] no config/settings.toml) encontra a pasta sozinha: com model = "BAAI/bge-m3",
se models/bge-m3/ existir, ela é usada sem acessar a internet. Para rodar o modelo é preciso também:
    pip install sentence-transformers

Rede corporativa: se o huggingface.co estiver bloqueado, aponte para um espelho (ex.: Artifactory) com a variável
HF_ENDPOINT (ex.: set HF_ENDPOINT=https://artifactory.exemplo/api/huggingfaceml/huggingface) ou baixe a pasta em outra
máquina e copie para models/bge-m3/. Proxy: HTTPS_PROXY / HTTP_PROXY são respeitados.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "BAAI/bge-m3"
DEST = ROOT / "models" / "bge-m3"
# só o necessário para o sentence-transformers (pula a versão ONNX e as imagens do repositório, ~2,3 GB a menos)
IGNORE = ["onnx/*", "*.onnx", "*.onnx_data", "imgs/*", "*.png", "*.jpg"]
REQUIRED = ["config.json", "modules.json", "tokenizer.json"]


def _size(folder: Path) -> str:
    total = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file() and ".cache" not in f.parts)
    return f"{total / 1024**3:.2f} GB"


def download(repo: str, dest: Path, revision: str | None, force: bool) -> None:
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        sys.exit("falta o pacote huggingface_hub: pip install huggingface_hub")
    dest.mkdir(parents=True, exist_ok=True)
    print(f"baixando {repo} para {dest} (cerca de 2,3 GB; downloads interrompidos são retomados)...")
    t0 = time.perf_counter()
    snapshot_download(repo_id=repo, revision=revision, local_dir=dest, ignore_patterns=IGNORE, force_download=force)
    missing = [f for f in REQUIRED if not (dest / f).exists()]
    if missing:
        sys.exit(f"download incompleto: faltam {', '.join(missing)} em {dest}")
    print(f"ok: {_size(dest)} em {time.perf_counter() - t0:.0f} s")


def check(dest: Path) -> None:
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        print("teste pulado: instale sentence-transformers para usar o modelo (pip install sentence-transformers)")
        return
    print("testando o modelo...")
    model = SentenceTransformer(str(dest))
    a, b, c = model.encode(["Pintura acrílica em paredes internas, duas demãos", "Pintura látex PVA em parede interna, 2 demãos",
                            "Forro de gesso acartonado"], normalize_embeddings=True)
    print(f"similaridade pintura × pintura = {float(a @ b):.2f}; pintura × forro = {float(a @ c):.2f}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--repo", default=REPO, help=f"repositório no Hugging Face (padrão: {REPO})")
    p.add_argument("--dest", type=Path, default=DEST, help=f"pasta de destino (padrão: {DEST.relative_to(ROOT)})")
    p.add_argument("--revision", help="commit ou tag do repositório (padrão: o mais recente)")
    p.add_argument("--force", action="store_true", help="baixa tudo de novo, mesmo o que já está na pasta")
    p.add_argument("--check", action="store_true", help="depois de baixar, carrega o modelo e calcula uma similaridade de teste")
    args = p.parse_args()
    download(args.repo, args.dest.resolve(), args.revision, args.force)
    if args.check:
        check(args.dest.resolve())
    print('pronto: com [fallback] model = "BAAI/bge-m3" no config/settings.toml, a contingência usa esta pasta.')


if __name__ == "__main__":
    main()
