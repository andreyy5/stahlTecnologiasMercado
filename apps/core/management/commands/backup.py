"""Cópia de segurança: banco (SQLite) + fotos e anexos num .zip, e limpeza dos antigos.

Uso: python manage.py backup [--pasta X] [--manter-dias 30] [--sem-arquivos]
O servidor da loja (scripts/servidor.py) roda isto sozinho. A pasta pode ser uma pasta
sincronizada do Google Drive ou do OneDrive: assim a cópia também vai para a nuvem.
"""

import sqlite3
import tempfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

PREFIXO = "stahl-backup-"
MINIMO_GUARDADO = 7  # nunca apaga as 7 cópias mais novas, mesmo que sejam antigas


def copiar_sqlite(origem: Path, destino: Path) -> None:
    """Cópia consistente mesmo com o sistema em uso (API de backup do SQLite)."""
    fonte = sqlite3.connect(f"file:{origem}?mode=ro", uri=True)
    alvo = sqlite3.connect(destino)
    try:
        fonte.backup(alvo)
        resultado = alvo.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        alvo.close()
        fonte.close()
    if resultado != "ok":
        raise CommandError(f"A cópia do banco saiu com defeito ({resultado}). Nada foi salvo.")


def backups_existentes(pasta: Path) -> list[Path]:
    """Do mais novo para o mais antigo."""
    return sorted(pasta.glob(f"{PREFIXO}*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)


class Command(BaseCommand):
    help = "Gera uma cópia de segurança do banco e das fotos/anexos e apaga as antigas."

    def add_arguments(self, parser):
        parser.add_argument("--pasta", default=settings.STAHL_PASTA_BACKUP)
        parser.add_argument("--manter-dias", type=int, default=settings.STAHL_BACKUP_MANTER_DIAS)
        parser.add_argument(
            "--sem-arquivos", action="store_true", help="Só o banco, sem fotos e anexos."
        )

    def handle(self, *args, pasta, manter_dias, sem_arquivos, **opcoes):
        if connection.vendor != "sqlite":
            raise CommandError("Este backup é para o SQLite. No Postgres, use o pg_dump.")
        banco = Path(settings.DATABASES["default"]["NAME"])
        if not banco.exists():
            raise CommandError(f"Banco não encontrado: {banco}")

        pasta = Path(pasta)
        pasta.mkdir(parents=True, exist_ok=True)
        nome = f"{PREFIXO}{datetime.now():%Y-%m-%d_%H%M%S}.zip"
        destino = pasta / nome
        parcial = pasta / (nome + ".parcial")  # o Drive/OneDrive não sobe arquivo pela metade

        with tempfile.TemporaryDirectory() as temporaria:
            copia = Path(temporaria) / "db.sqlite3"
            copiar_sqlite(banco, copia)
            with zipfile.ZipFile(parcial, "w", zipfile.ZIP_DEFLATED) as arquivo_zip:
                arquivo_zip.write(copia, "db.sqlite3")
                midia = Path(settings.MEDIA_ROOT)
                if not sem_arquivos and midia.exists():
                    for arquivo in sorted(midia.rglob("*")):
                        if arquivo.is_file():
                            arquivo_zip.write(arquivo, Path("media") / arquivo.relative_to(midia))
        parcial.replace(destino)

        apagados = self.limpar(pasta, manter_dias)
        tamanho = destino.stat().st_size / (1024 * 1024)
        self.stdout.write(self.style.SUCCESS(f"Backup salvo: {destino} ({tamanho:.1f} MB)."))
        if apagados:
            self.stdout.write(f"{apagados} cópia(s) com mais de {manter_dias} dias apagada(s).")

    @staticmethod
    def limpar(pasta: Path, manter_dias: int) -> int:
        limite = (datetime.now() - timedelta(days=manter_dias)).timestamp()
        apagados = 0
        for antigo in backups_existentes(pasta)[MINIMO_GUARDADO:]:
            if antigo.stat().st_mtime < limite:
                antigo.unlink()
                apagados += 1
        return apagados
