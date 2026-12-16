# Comandos do projeto Stahl. Liste com: just
# O `just` vem com as dependências de dev (pip install -e ".[dev]").

set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

python := if os_family() == "windows" { ".venv/Scripts/python.exe" } else { ".venv/bin/python" }
tailwind := if os_family() == "windows" { "bin/tailwindcss.exe" } else { "bin/tailwindcss" }

# Lista os comandos
default:
    @just --list --unsorted

# Primeira instalação: dependências, Tailwind, .env, banco e CSS
setup:
    {{ python }} -m pip install -e ".[dev]"
    {{ python }} scripts/instalar_tailwind.py
    {{ python }} -c "import pathlib, shutil; pathlib.Path('.env').exists() or shutil.copy('.env.example', '.env')"
    {{ python }} manage.py migrate
    {{ tailwind }} -i static/css/input.css -o static/css/output.css

# Baixa o binário standalone do Tailwind para bin/
tailwind-install:
    {{ python }} scripts/instalar_tailwind.py

# Recompila o CSS a cada alteração (deixe rodando em outro terminal)
css-watch:
    {{ tailwind }} -i static/css/input.css -o static/css/output.css --watch

# CSS minificado (produção)
css-build:
    {{ tailwind }} -i static/css/input.css -o static/css/output.css --minify

# Servidor de desenvolvimento
run:
    {{ python }} manage.py runserver

# Servidor + Tailwind em modo watch, num terminal só (Ctrl+C encerra os dois)
dev:
    {{ python }} scripts/dev.py

# Servidor da loja (waitress, settings loja). Instalar no computador da loja: scripts/instalar_loja.py
servidor:
    {{ python }} scripts/servidor.py

# Cópia de segurança agora (banco + fotos/anexos)
backup:
    {{ python }} manage.py backup

# Aplica as migrações
migrate:
    {{ python }} manage.py migrate

# Cria as migrações dos apps alterados
migrations:
    {{ python }} manage.py makemigrations

# Testes (aceita argumentos do pytest: just test -k caixa)
test *args:
    {{ python }} -m pytest {{ args }}

# Lint e checagem de formatação
lint:
    {{ python }} -m ruff check .
    {{ python }} -m ruff format --check .

# Corrige o que der e formata
format:
    {{ python }} -m ruff check --fix .
    {{ python }} -m ruff format .

# Tudo que precisa passar antes de dizer que está pronto
check: lint test
    {{ python }} manage.py check
    {{ python }} manage.py makemigrations --check --dry-run
