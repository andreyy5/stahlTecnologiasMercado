"""Settings usados pelo pytest."""

from .base import *  # noqa: F403

DEBUG = False
SECRET_KEY = "chave-somente-para-testes"
ALLOWED_HOSTS = ["*"]

# Hash rápido: os testes criam muitos usuários.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
