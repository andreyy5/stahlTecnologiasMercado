"""Volta um backup (.zip do comando `backup`): banco + fotos e anexos.

Uso: python manage.py restaurar_backup C:\\caminho\\stahl-backup-2026-12-16_093000.zip
Antes de trocar, guarda uma cópia do estado atual na pasta de backups. Pare o servidor da
loja antes (Agendador de Tarefas > "Stahl - servidor da loja" > Finalizar); ao ligar de novo,
ele aplica as migrações se o backup for de uma versão mais antiga do sistema.
"""

import sqlite3
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, connections

TABELAS_DO_STAHL = {"django_migrations", "core_configuracao", "vendas_venda"}


def conferir_banco(caminho: Path) -> None:
    try:
        conexao = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
        try:
            integridade = conexao.execute("PRAGMA integrity_check").fetchone()[0]
            tabelas = {
                linha[0]
                for linha in conexao.execute("select name from sqlite_master where type='table'")
            }
        finally:
            conexao.close()
    except sqlite3.DatabaseError as erro:
        raise CommandError(f"O banco do backup não abre: {erro}") from erro
    if integridade != "ok":
        raise CommandError(f"O banco do backup está com defeito ({integridade}).")
    if not tabelas >= TABELAS_DO_STAHL:
        raise CommandError("Esse arquivo não parece ser um backup do sistema Stahl.")


def gravar_banco(origem: Path, destino: Path) -> None:
    """Grava por cima do banco atual com a API de backup do SQLite (sem arquivo pela metade)."""
    fonte = sqlite3.connect(f"file:{origem}?mode=ro", uri=True)
    alvo = sqlite3.connect(destino)
    try:
        fonte.backup(alvo)
    finally:
        alvo.close()
        fonte.close()


class Command(BaseCommand):
    help = "Restaura um backup do sistema (banco + fotos e anexos)."

    def add_arguments(self, parser):
        parser.add_argument("arquivo", help="o .zip gerado pelo comando backup")
        parser.add_argument(
            "--confirmar", action="store_true", help="não pergunta antes de trocar os dados"
        )

    def handle(self, *args, arquivo, confirmar, **opcoes):
        if connection.vendor != "sqlite":
            raise CommandError("A restauração é para o SQLite. No Postgres, use o pg_restore.")
        arquivo = Path(arquivo)
        if not arquivo.is_file():
            raise CommandError(f"Arquivo não encontrado: {arquivo}")
        banco = Path(settings.DATABASES["default"]["NAME"])
        midia = Path(settings.MEDIA_ROOT).resolve()

        with tempfile.TemporaryDirectory() as temporaria:
            pasta = Path(temporaria)
            try:
                with zipfile.ZipFile(arquivo) as arquivo_zip:
                    nomes = arquivo_zip.namelist()
                    if "db.sqlite3" not in nomes:
                        raise CommandError("O .zip não tem o db.sqlite3: não é um backup do Stahl.")
                    arquivo_zip.extract("db.sqlite3", pasta)
                    arquivos_midia = [n for n in nomes if n.startswith("media/") and n[-1] != "/"]
                    for nome in arquivos_midia:
                        self.caminho_seguro(midia, nome)  # recusa antes de mexer em qualquer coisa
                    conferir_banco(pasta / "db.sqlite3")

                    if not confirmar and not self.confirmado(arquivo):
                        raise CommandError("Restauração cancelada. Nada foi alterado.")

                    connections.close_all()
                    if banco.exists():
                        self.stdout.write("Guardando uma cópia do estado atual antes de trocar...")
                        call_command("backup", stdout=self.stdout)
                    gravar_banco(pasta / "db.sqlite3", banco)
                    for nome in arquivos_midia:
                        destino = self.caminho_seguro(midia, nome)
                        destino.parent.mkdir(parents=True, exist_ok=True)
                        destino.write_bytes(arquivo_zip.read(nome))
            except zipfile.BadZipFile as erro:
                raise CommandError("O arquivo não é um .zip válido.") from erro

        self.stdout.write(
            self.style.SUCCESS(
                f"Backup restaurado: banco e {len(arquivos_midia)} arquivo(s) de fotos/anexos. "
                "Ligue o servidor de novo."
            )
        )

    @staticmethod
    def caminho_seguro(midia: Path, nome: str) -> Path:
        relativo = PurePosixPath(nome).relative_to("media")
        destino = (midia / Path(*relativo.parts)).resolve()
        if not destino.is_relative_to(midia):
            raise CommandError(f"O backup tem um caminho inválido: {nome}")
        return destino

    def confirmado(self, arquivo: Path) -> bool:
        self.stdout.write(
            self.style.WARNING(
                f"Isto troca TODOS os dados atuais pelos do backup {arquivo.name}.\n"
                "Uma cópia do estado atual é guardada antes."
            )
        )
        try:
            return input('Digite "restaurar" para continuar: ').strip().lower() == "restaurar"
        except EOFError:
            return False
