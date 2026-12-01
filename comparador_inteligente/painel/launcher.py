"""Sobe o painel: garante o build do frontend (web/dist), escolhe uma porta livre e abre o navegador quando estiver pronto."""

from __future__ import annotations

import logging
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import webbrowser

from ..config import ROOT

log = logging.getLogger("comparador_inteligente.painel")
WEB = ROOT / "web"


def garantir_frontend() -> bool:
    """Faz o build do React se web/dist ainda não existir (precisa do Node/npm só na primeira vez)."""
    if (WEB / "dist" / "index.html").exists():
        return True
    npm = shutil.which("npm")
    if npm is None:
        return False
    log.info("primeira execução do painel: gerando o build do frontend (npm)...")
    try:
        if not (WEB / "node_modules").exists():
            subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=WEB, check=True)
        subprocess.run([npm, "run", "build"], cwd=WEB, check=True)
    except (subprocess.CalledProcessError, OSError) as e:
        log.error("falha no build do frontend: %s", e)
        return False
    return (WEB / "dist" / "index.html").exists()


def _porta_livre(host: str, preferida: int) -> int:
    for porta in range(preferida, preferida + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((host, porta)) != 0:
                if porta != preferida:
                    log.warning("porta %d ocupada; usando %d", preferida, porta)
                return porta
    return preferida


def _abrir_quando_pronto(url: str, caminho: str = "") -> None:
    limite = time.monotonic() + 30
    while time.monotonic() < limite:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1) as r:
                if r.status == 200:
                    webbrowser.open(f"{url}/{caminho}")
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.3)
    log.warning("o painel não respondeu em 30 s; abra %s manualmente", url)


def subir(host: str = "127.0.0.1", porta: int = 8000, abrir: bool = True, caminho: str = "") -> int:
    """Bloqueia até Ctrl+C. `caminho`: rota aberta no navegador (ex.: "#/resultado?id=<pasta>")."""
    import uvicorn

    from .app import create_app

    if not garantir_frontend():
        log.warning("frontend sem build: rode `cd web && npm install && npm run build`. A API sobe mesmo assim (documentação em /docs).")
    porta = _porta_livre(host, porta)
    url = f"http://{host}:{porta}"
    if abrir:
        threading.Thread(target=_abrir_quando_pronto, args=(url, caminho), daemon=True).start()
    print(f"Painel do Comparador Inteligente de Orçamentos em {url}  (Ctrl+C para encerrar)", flush=True)
    uvicorn.run(create_app(), host=host, port=porta, log_level="warning")
    return 0
