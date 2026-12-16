"""Servidor da loja: backup, arquivos servidos pelo Django e settings `loja`."""

import importlib
import os
import sqlite3
import time
import zipfile
from pathlib import Path

import pytest
from django.core.exceptions import PermissionDenied
from django.core.management import CommandError, call_command
from django.test import RequestFactory

from apps.core.arquivos import ArquivoEstaticoView, ArquivoMidiaView
from apps.core.management.commands import backup
from apps.core.tests.factories import AdminFactory, OperadorFactory


@pytest.fixture
def banco_sqlite(tmp_path):
    caminho = tmp_path / "loja.sqlite3"
    conexao = sqlite3.connect(caminho)
    conexao.execute("create table venda (id integer primary key, total text)")
    conexao.execute("insert into venda (total) values ('12.50')")
    conexao.commit()
    conexao.close()
    return caminho


class TestBackup:
    def test_copia_o_banco_e_os_arquivos(self, banco_sqlite, tmp_path, settings, monkeypatch):
        midia = tmp_path / "media"
        (midia / "produtos").mkdir(parents=True)
        (midia / "produtos" / "agua.jpg").write_bytes(b"foto")
        settings.MEDIA_ROOT = midia
        pasta = tmp_path / "backups"

        backup.copiar_sqlite(banco_sqlite, tmp_path / "copia.sqlite3")
        assert sqlite3.connect(tmp_path / "copia.sqlite3").execute(
            "select total from venda"
        ).fetchone() == ("12.50",)

        # O comando de verdade usa o banco do Django (o de teste é em memória): troca a origem.
        monkeypatch.setitem(settings.DATABASES["default"], "NAME", banco_sqlite)
        call_command("backup", pasta=str(pasta), stdout=open(os.devnull, "w"))  # noqa: SIM115
        (arquivo,) = pasta.glob("stahl-backup-*.zip")
        with zipfile.ZipFile(arquivo) as arquivo_zip:
            assert set(arquivo_zip.namelist()) == {"db.sqlite3", "media/produtos/agua.jpg"}
        assert not list(pasta.glob("*.parcial"))

    def test_apaga_so_os_antigos_e_guarda_os_mais_novos(self, tmp_path):
        antigo = time.time() - 40 * 86400
        for i in range(10):
            arquivo = tmp_path / f"stahl-backup-{i:02d}.zip"
            arquivo.write_bytes(b"x")
            os.utime(arquivo, (antigo + i, antigo + i))
        recente = tmp_path / "stahl-backup-novo.zip"
        recente.write_bytes(b"x")
        outro = tmp_path / "planilha.xlsx"  # arquivos que não são backup ficam
        outro.write_bytes(b"x")

        apagados = backup.Command.limpar(tmp_path, manter_dias=30)

        # 11 cópias: as 7 mais novas ficam (mesmo as antigas); as outras 4 têm mais de 30 dias.
        assert apagados == 4
        assert recente.exists() and outro.exists()
        assert len(list(tmp_path.glob("stahl-backup-*.zip"))) == 7

    def test_copia_com_defeito_nao_e_salva(self, tmp_path):
        estragado = tmp_path / "estragado.sqlite3"
        estragado.write_bytes(b"isto nao e um banco")
        with pytest.raises(sqlite3.DatabaseError):
            backup.copiar_sqlite(estragado, tmp_path / "copia.sqlite3")

    def test_banco_inexistente(self, tmp_path, settings, monkeypatch):
        monkeypatch.setitem(settings.DATABASES["default"], "NAME", tmp_path / "nao-existe.sqlite3")
        with pytest.raises(CommandError, match="Banco não encontrado"):
            call_command("backup", pasta=str(tmp_path))


@pytest.mark.django_db
class TestArquivos:
    @pytest.fixture(autouse=True)
    def pastas(self, tmp_path, settings):
        settings.MEDIA_ROOT = tmp_path / "media"
        settings.STATIC_ROOT = tmp_path / "static"
        for caminho in ("media/produtos/agua.jpg", "media/despesas/2026/12/boleto.pdf"):
            (tmp_path / caminho).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / caminho).write_bytes(b"conteudo")
        (tmp_path / "static" / "css").mkdir(parents=True)
        (tmp_path / "static" / "css" / "output.css").write_text("body{}")

    def pedir(self, view, caminho, usuario=None):
        from django.contrib.auth.models import AnonymousUser

        request = RequestFactory().get(f"/x/{caminho}")
        request.user = usuario or AnonymousUser()
        return view.as_view()(request, caminho=caminho)

    def test_estatico_e_publico(self):
        resposta = self.pedir(ArquivoEstaticoView, "css/output.css")
        assert resposta.status_code == 200
        assert resposta["Cache-Control"] == "no-cache"

    def test_midia_exige_login(self):
        assert self.pedir(ArquivoMidiaView, "produtos/agua.jpg").status_code == 302

    def test_foto_de_produto_para_o_operador(self):
        resposta = self.pedir(ArquivoMidiaView, "produtos/agua.jpg", OperadorFactory())
        assert resposta.status_code == 200

    def test_anexo_de_despesa_so_para_o_admin(self):
        caminho = "despesas/2026/12/boleto.pdf"
        with pytest.raises(PermissionDenied):
            self.pedir(ArquivoMidiaView, caminho, OperadorFactory())
        assert self.pedir(ArquivoMidiaView, caminho, AdminFactory()).status_code == 200

    def test_nao_sai_da_pasta(self):
        from django.core.exceptions import SuspiciousFileOperation

        with pytest.raises(SuspiciousFileOperation):  # o Django responde 400
            self.pedir(ArquivoMidiaView, "../../segredo.txt", AdminFactory())


class TestSettingsLoja:
    def test_hosts_e_origem_do_tailscale(self, monkeypatch):
        monkeypatch.setenv("DJANGO_SECRET_KEY", "chave-de-teste-" + "x" * 40)
        monkeypatch.setenv("STAHL_TAILSCALE_HOST", "Mercado.tail1234.ts.net")
        for modulo in ("base", "prod", "loja"):
            loja = importlib.reload(importlib.import_module(f"config.settings.{modulo}"))

        assert loja.DEBUG is False
        assert loja.STAHL_SERVIR_ARQUIVOS is True
        assert loja.SESSION_COOKIE_SECURE is False  # o Wi-Fi da loja é http
        assert {"mercado.tail1234.ts.net", "localhost", "127.0.0.1"} <= set(loja.ALLOWED_HOSTS)
        assert "https://mercado.tail1234.ts.net" in loja.CSRF_TRUSTED_ORIGINS
        assert Path(loja.PASTA_LOGS).name == "logs"

    def test_recusa_chave_de_desenvolvimento(self, monkeypatch):
        from django.core.exceptions import ImproperlyConfigured

        monkeypatch.setenv("DJANGO_SECRET_KEY", "dev-inseguro")
        importlib.reload(importlib.import_module("config.settings.base"))
        with pytest.raises(ImproperlyConfigured):
            importlib.reload(importlib.import_module("config.settings.prod"))
