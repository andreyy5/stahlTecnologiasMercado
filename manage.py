#!/usr/bin/env python
"""Utilitário de linha de comando do Django."""

import os
import sys
from pathlib import Path


def _settings_do_env() -> str | None:
    """DJANGO_SETTINGS_MODULE do .env (no computador da loja: config.settings.loja)."""
    arquivo = Path(__file__).resolve().parent / ".env"
    if not arquivo.exists():
        return None
    for linha in arquivo.read_text(encoding="utf-8").splitlines():
        chave, _, valor = linha.strip().partition("=")
        if chave.strip() == "DJANGO_SETTINGS_MODULE" and valor.strip():
            return valor.strip().strip("'\"")
    return None


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", _settings_do_env() or "config.settings.dev")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
