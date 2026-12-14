"""Settings de produção. O deploy (Docker, estáticos, backups) é fechado na Fase 9."""

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import SECRET_KEY, env_bool

DEBUG = False

if SECRET_KEY.startswith("dev-"):
    raise ImproperlyConfigured("Defina DJANGO_SECRET_KEY no ambiente de produção.")

SESSION_COOKIE_SECURE = env_bool("DJANGO_COOKIES_SEGUROS", True)
CSRF_COOKIE_SECURE = env_bool("DJANGO_COOKIES_SEGUROS", True)
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
