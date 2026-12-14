"""Sobe o Tailwind em modo watch e o runserver juntos. Ctrl+C encerra os dois.

Uso: python scripts/dev.py   (ou: just dev)
"""

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TAILWIND = RAIZ / "bin" / ("tailwindcss.exe" if sys.platform == "win32" else "tailwindcss")


def main() -> None:
    if not TAILWIND.exists():
        sys.exit("Tailwind não encontrado. Rode antes: just tailwind-install")
    css = subprocess.Popen(
        [str(TAILWIND), "-i", "static/css/input.css", "-o", "static/css/output.css", "--watch"],
        cwd=RAIZ,
    )
    try:
        subprocess.run([sys.executable, "manage.py", "runserver"], cwd=RAIZ, check=False)
    except KeyboardInterrupt:
        pass
    finally:
        css.terminate()


if __name__ == "__main__":
    main()
