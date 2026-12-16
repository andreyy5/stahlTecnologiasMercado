"""Servidor no computador da loja: waitress, acesso pelo Wi-Fi (http) e pelo Tailscale (https).

Sem domínio nem VPS. Passo a passo em docs/servidor_loja.md.
"""

import socket

from .base import BASE_DIR, env, env_bool
from .prod import *  # noqa: F403
from .prod import ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS

# Pelo Wi-Fi o acesso é http: cookies "secure" fariam o login falhar ali.
SESSION_COOKIE_SECURE = env_bool("DJANGO_COOKIES_SEGUROS", False)
CSRF_COOKIE_SECURE = env_bool("DJANGO_COOKIES_SEGUROS", False)
# Em http o navegador ignora esse cabeçalho e reclama no console; o sistema não abre pop-ups.
SECURE_CROSS_ORIGIN_OPENER_POLICY = None


def _enderecos_da_maquina() -> set[str]:
    """Nome e IPs deste computador, para os celulares entrarem por http://192.168.x.x:8000."""
    enderecos = {"localhost", "127.0.0.1"}
    try:
        nome = socket.gethostname()
        enderecos |= {nome, nome.lower(), *socket.gethostbyname_ex(nome)[2]}
    except OSError:
        pass
    return enderecos


# Endereço do Tailscale, ex.: mercado.tail1234.ts.net (o `tailscale serve` entrega por https).
TAILSCALE_HOST = env("STAHL_TAILSCALE_HOST").strip().lower()

ALLOWED_HOSTS = sorted(
    {*ALLOWED_HOSTS, *_enderecos_da_maquina(), *([TAILSCALE_HOST] if TAILSCALE_HOST else [])}
)
if TAILSCALE_HOST:
    CSRF_TRUSTED_ORIGINS = [*CSRF_TRUSTED_ORIGINS, f"https://{TAILSCALE_HOST}"]

STAHL_SERVIR_ARQUIVOS = True

# O servidor roda escondido (Agendador de Tarefas): os erros vão para logs/servidor.log.
PASTA_LOGS = BASE_DIR / "logs"
PASTA_LOGS.mkdir(exist_ok=True)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simples": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}},
    "handlers": {
        "arquivo": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": PASTA_LOGS / "servidor.log",
            "maxBytes": 2 * 1024 * 1024,
            "backupCount": 5,
            "encoding": "utf-8",
            "formatter": "simples",
        },
        "console": {"class": "logging.StreamHandler", "formatter": "simples"},
    },
    "root": {"handlers": ["arquivo", "console"], "level": "INFO"},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}
