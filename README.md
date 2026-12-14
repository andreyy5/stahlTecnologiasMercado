# stahlTecnologiasMercado

Sistema de gestão da **Stahl Tecnologias** para um pequeno mercado de família: PDV, estoque, financeiro, clientes e relatórios.

Django 6.1 + Tailwind CSS v4, com HTMX e Alpine.js. A especificação completa, as fases e as decisões estão em [CLAUDE.md](CLAUDE.md).

## Como rodar (Windows/PowerShell)

```powershell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
just setup            # baixa o Tailwind, cria o .env, migra e gera o CSS
python manage.py createsuperuser
just dev              # runserver + Tailwind em watch
```

Antes de cada commit: `just check` (ruff, pytest, checagens do Django e migrações).
