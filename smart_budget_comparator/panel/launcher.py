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

log = logging.getLogger("smart_budget_comparator.panel")
WEB = ROOT / "web"


def ensure_frontend() -> bool:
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


def _free_port(host: str, preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((host, port)) != 0:
                if port != preferred:
                    log.warning("porta %d ocupada; usando %d", preferred, port)
                return port
    return preferred


def _open_when_ready(url: str, path: str = "") -> None:
    limit = time.monotonic() + 30
    while time.monotonic() < limit:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1) as r:
                if r.status == 200:
                    webbrowser.open(f"{url}/{path}")
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.3)
    log.warning("o painel não respondeu em 30 s; abra %s manualmente", url)


def serve(host: str = "127.0.0.1", port: int = 8000, open_after: bool = True, path: str = "") -> int:
    """Bloqueia até Ctrl+C. `caminho`: rota aberta no navegador (ex.: "#/resultado?id=<pasta>")."""
    import uvicorn

    from .app import create_app

    if not ensure_frontend():
        log.warning("frontend sem build: rode `cd web && npm install && npm run build`. A API sobe mesmo assim (documentação em /docs).")
    port = _free_port(host, port)
    url = f"http://{host}:{port}"
    if open_after:
        threading.Thread(target=_open_when_ready, args=(url, path), daemon=True).start()
    print(f"Painel do Comparador Inteligente de Orçamentos em {url}  (Ctrl+C para encerrar)", flush=True)
    uvicorn.run(create_app(), host=host, port=port, log_level="warning")
    return 0
