"""Servidor da loja: waitress (Wi-Fi da loja e Tailscale) + backup automático.

Uso: python scripts/servidor.py   (ou: just servidor). Ctrl+C encerra.
Ao ligar: gera o CSS, aplica as migrações, junta os estáticos e faz um backup se o último
tiver mais de 6 horas. Enquanto roda, repete o backup a cada 6 horas.
"""

import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.chdir(RAIZ)

from manage import _settings_do_env  # noqa: E402

os.environ.setdefault("DJANGO_SETTINGS_MODULE", _settings_do_env() or "config.settings.loja")

PORTA = int(os.environ.get("STAHL_PORTA", "8000"))
THREADS = int(os.environ.get("STAHL_THREADS", "8"))
INTERVALO_BACKUP = 6 * 60 * 60
TAILWIND = RAIZ / "bin" / ("tailwindcss.exe" if sys.platform == "win32" else "tailwindcss")
CSS = RAIZ / "static" / "css" / "output.css"

log = logging.getLogger("stahl.servidor")


def gerar_css() -> None:
    if TAILWIND.exists():
        entrada = ["-i", "static/css/input.css", "-o", "static/css/output.css", "--minify"]
        subprocess.run([str(TAILWIND), *entrada], cwd=RAIZ, check=True, capture_output=True)
    elif not CSS.exists():
        sys.exit("Sem o CSS: rode antes `python scripts/instalar_tailwind.py`.")


def backup_se_preciso() -> None:
    from django.conf import settings
    from django.core.management import call_command

    from apps.core.management.commands.backup import backups_existentes

    pasta = Path(settings.STAHL_PASTA_BACKUP)
    existentes = backups_existentes(pasta) if pasta.exists() else []
    if existentes and time.time() - existentes[0].stat().st_mtime < INTERVALO_BACKUP:
        return
    try:
        call_command("backup")
    except Exception:
        log.exception("O backup automático falhou.")


def rotina_de_backup() -> None:
    while True:
        backup_se_preciso()
        time.sleep(30 * 60)


def enderecos() -> list[str]:
    try:
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        ips = []
    return [f"http://{ip}:{PORTA}" for ip in ips if not ip.startswith("127.")]


def main() -> None:
    if sys.stdout is None:  # pythonw (sem janela): a saída dos comandos vai para um arquivo
        (RAIZ / "logs").mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(RAIZ / "logs" / "console.log", "a", encoding="utf-8")  # noqa: SIM115
    import django

    django.setup()
    from django.conf import settings
    from django.core.management import call_command
    from django.core.wsgi import get_wsgi_application
    from waitress import serve

    gerar_css()
    call_command("migrate", interactive=False, verbosity=0)
    call_command("collectstatic", interactive=False, verbosity=0)
    threading.Thread(target=rotina_de_backup, name="backup", daemon=True).start()

    log.info("Servidor da loja na porta %s.", PORTA)
    for endereco in [f"http://localhost:{PORTA}", *enderecos()]:
        log.info("  %s", endereco)
    if tailscale := getattr(settings, "TAILSCALE_HOST", ""):
        log.info("  https://%s (Tailscale)", tailscale)
    serve(get_wsgi_application(), host="0.0.0.0", port=PORTA, threads=THREADS)


if __name__ == "__main__":
    main()
