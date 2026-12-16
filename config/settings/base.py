"""Settings comuns a todos os ambientes (dev, test, prod)."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent


# ---------------------------------------------------------------- .env
def _carregar_env(caminho: Path) -> None:
    """Lê um arquivo .env simples (CHAVE=valor) sem sobrescrever o ambiente real."""
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip("'\""))


_carregar_env(BASE_DIR / ".env")


def env(nome: str, padrao: str = "") -> str:
    return os.environ.get(nome, padrao)


def env_bool(nome: str, padrao: bool = False) -> bool:
    valor = os.environ.get(nome)
    if valor is None:
        return padrao
    return valor.strip().lower() in {"1", "true", "sim", "yes", "on"}


def env_lista(nome: str, padrao: str = "") -> list[str]:
    return [item.strip() for item in env(nome, padrao).split(",") if item.strip()]


# ---------------------------------------------------------------- núcleo
SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-inseguro-troque-no-env")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_lista("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_lista("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django.forms",  # templates de widget para o FORM_RENDERER do projeto
    # terceiros
    "django_htmx",
    # projeto
    "apps.core",
    "apps.catalogo",
    "apps.estoque",
    "apps.financeiro",
    "apps.clientes",
    "apps.vendas",
    "apps.relatorios",
    "apps.painel",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    # Depois do MessageMiddleware: entrega as mensagens como toast em respostas HTMX.
    "apps.core.middleware.HtmxMensagensMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.stahl",
            ],
            # Tags e filtros do projeto disponíveis em todo template, sem {% load %}.
            "builtins": ["django.templatetags.static", "apps.core.templatetags.ui"],
        },
    },
]

FORM_RENDERER = "apps.core.forms.StahlFormRenderer"

# ---------------------------------------------------------------- banco
if env("DB_ENGINE", "sqlite") == "postgres":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("DB_NAME", "stahl"),
            "USER": env("DB_USER", "stahl"),
            "PASSWORD": env("DB_PASSWORD", ""),
            "HOST": env("DB_HOST", "localhost"),
            "PORT": env("DB_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------- autenticação
AUTH_USER_MODEL = "core.Usuario"
LOGIN_URL = "core:login"
LOGIN_REDIRECT_URL = "painel:inicio"
LOGOUT_REDIRECT_URL = "core:login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------- localização
LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Fortaleza"
USE_I18N = True
USE_TZ = True
# Separador de milhar fica desligado de propósito: números em atributos/URLs não podem
# ganhar ".". Valores para exibição usam os filtros do projeto (moeda, numero, quantidade).
USE_THOUSAND_SEPARATOR = False

# ---------------------------------------------------------------- arquivos
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# ---------------------------------------------------------------- mensagens
from django.contrib.messages import constants as mensagens  # noqa: E402

MESSAGE_TAGS = {
    mensagens.DEBUG: "info",
    mensagens.INFO: "info",
    mensagens.SUCCESS: "sucesso",
    mensagens.WARNING: "aviso",
    mensagens.ERROR: "erro",
}

# ---------------------------------------------------------------- projeto
# Caminho da função que devolve a sessão de caixa aberta do usuário (ou None).
# Ver apps/core/mixins.py::CaixaAbertoRequiredMixin e o status do caixa no topo.
STAHL_CAIXA_ABERTO = "apps.financeiro.services.caixa_aberto_de"
# URL (nome) para onde o CaixaAbertoRequiredMixin manda quem não tem caixa aberto.
STAHL_URL_ABRIR_CAIXA = "financeiro:caixa"
# Servidor da loja (sem nginx): o próprio Django entrega /static/ e /media/ (ver config/urls.py).
STAHL_SERVIR_ARQUIVOS = False
# Pasta das cópias de segurança (comando `backup`). Pode ser uma pasta do Google Drive/OneDrive.
STAHL_PASTA_BACKUP = env("STAHL_PASTA_BACKUP") or str(BASE_DIR / "backups")
STAHL_BACKUP_MANTER_DIAS = int(env("STAHL_BACKUP_MANTER_DIAS", "30"))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}
