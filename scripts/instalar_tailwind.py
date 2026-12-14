"""Baixa o binário standalone do Tailwind CSS (sem Node) para bin/.

Uso: python scripts/instalar_tailwind.py   (ou: just tailwind-install)
"""

import platform
import stat
import sys
import urllib.request
from pathlib import Path

VERSAO = "v4.3.5"
RAIZ = Path(__file__).resolve().parent.parent
DESTINO = RAIZ / "bin"


def nome_do_binario() -> str:
    sistema = platform.system().lower()
    maquina = platform.machine().lower()
    arquitetura = "arm64" if maquina in {"arm64", "aarch64"} else "x64"
    if sistema == "windows":
        return "tailwindcss-windows-x64.exe"
    if sistema == "darwin":
        return f"tailwindcss-macos-{arquitetura}"
    if sistema == "linux":
        return f"tailwindcss-linux-{arquitetura}"
    sys.exit(f"Sistema não suportado: {sistema}/{maquina}")


def main() -> None:
    origem = nome_do_binario()
    alvo = DESTINO / ("tailwindcss.exe" if origem.endswith(".exe") else "tailwindcss")
    url = f"https://github.com/tailwindlabs/tailwindcss/releases/download/{VERSAO}/{origem}"
    DESTINO.mkdir(exist_ok=True)
    print(f"Baixando Tailwind {VERSAO} ({origem})...")
    with urllib.request.urlopen(url, timeout=120) as resposta:
        alvo.write_bytes(resposta.read())
    alvo.chmod(alvo.stat().st_mode | stat.S_IEXEC)
    print(f"Pronto: {alvo.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
