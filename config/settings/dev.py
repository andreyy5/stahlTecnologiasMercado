"""Settings de desenvolvimento."""

from .base import *  # noqa: F403
from .base import INSTALLED_APPS, MIDDLEWARE, env_bool

DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    *INSTALLED_APPS,
    "django_browser_reload",
    "debug_toolbar",
]

MIDDLEWARE = [
    "debug_toolbar.middleware.DebugToolbarMiddleware",
    *MIDDLEWARE,
    "django_browser_reload.middleware.BrowserReloadMiddleware",
]

INTERNAL_IPS = ["127.0.0.1"]

# A barra começa recolhida (só a alça "DJDT" na lateral) para não cobrir as telas.
DEBUG_TOOLBAR_CONFIG = {"SHOW_COLLAPSED": True}
