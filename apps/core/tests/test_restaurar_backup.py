"""Comando restaurar_backup: volta banco e arquivos, guardando antes o estado atual."""

import io
import sqlite3
import zipfile

import pytest
from django.core.management import CommandError, call_command


def criar_banco(caminho, total):
    conexao = sqlite3.connect(caminho)
    for tabela in ("django_migrations", "core_configuracao"):
        conexao.execute(f"create table {tabela} (id integer primary key)")
    conexao.execute("create table vendas_venda (id integer primary key, total text)")
    conexao.execute("insert into vendas_venda (total) values (?)", (total,))
    conexao.commit()
    conexao.close()


def total_no_banco(caminho):
    conexao = sqlite3.connect(caminho)
    try:
        return conexao.execute("select total from vendas_venda").fetchone()[0]
    finally:
        conexao.close()


@pytest.fixture
def ambiente(tmp_path, settings, monkeypatch):
    """Banco "atual" (R$ 99,00), pasta de fotos e um backup antigo (R$ 12,50)."""
    atual = tmp_path / "db.sqlite3"
    criar_banco(atual, "99.00")
    monkeypatch.setitem(settings.DATABASES["default"], "NAME", atual)
    settings.MEDIA_ROOT = tmp_path / "media"
    (tmp_path / "media" / "produtos").mkdir(parents=True)
    (tmp_path / "media" / "produtos" / "agua.jpg").write_bytes(b"foto nova")
    settings.STAHL_PASTA_BACKUP = str(tmp_path / "backups")

    antigo = tmp_path / "antigo.sqlite3"
    criar_banco(antigo, "12.50")
    arquivo = tmp_path / "stahl-backup-antigo.zip"
    with zipfile.ZipFile(arquivo, "w") as arquivo_zip:
        arquivo_zip.write(antigo, "db.sqlite3")
        arquivo_zip.writestr("media/produtos/agua.jpg", b"foto antiga")
        arquivo_zip.writestr("media/despesas/2026/12/boleto.pdf", b"pdf")
    return {"atual": atual, "zip": arquivo, "tmp": tmp_path}


def test_restaura_banco_e_arquivos_e_guarda_o_atual(ambiente):
    call_command("restaurar_backup", str(ambiente["zip"]), confirmar=True, stdout=io.StringIO())

    assert total_no_banco(ambiente["atual"]) == "12.50"
    midia = ambiente["tmp"] / "media"
    assert (midia / "produtos" / "agua.jpg").read_bytes() == b"foto antiga"
    assert (midia / "despesas" / "2026" / "12" / "boleto.pdf").exists()
    (copia,) = (ambiente["tmp"] / "backups").glob("stahl-backup-*.zip")  # estado de antes
    with zipfile.ZipFile(copia) as arquivo_zip:
        assert "db.sqlite3" in arquivo_zip.namelist()


def test_sem_confirmar_nao_mexe(ambiente, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "nao")
    with pytest.raises(CommandError, match="cancelada"):
        call_command("restaurar_backup", str(ambiente["zip"]), stdout=io.StringIO())
    assert total_no_banco(ambiente["atual"]) == "99.00"


def test_recusa_zip_que_escreve_fora_da_pasta(ambiente):
    malicioso = ambiente["tmp"] / "malicioso.zip"
    with zipfile.ZipFile(ambiente["zip"]) as original, zipfile.ZipFile(malicioso, "w") as novo:
        novo.writestr("db.sqlite3", original.read("db.sqlite3"))
        novo.writestr("media/../../fora.txt", b"x")
    with pytest.raises(CommandError, match="caminho inválido"):
        call_command("restaurar_backup", str(malicioso), confirmar=True, stdout=io.StringIO())
    assert total_no_banco(ambiente["atual"]) == "99.00"
    assert not (ambiente["tmp"].parent / "fora.txt").exists()


def test_recusa_arquivo_que_nao_e_backup(ambiente):
    outro = ambiente["tmp"] / "outro.zip"
    with zipfile.ZipFile(outro, "w") as arquivo_zip:
        arquivo_zip.writestr("planilha.csv", "a;b")
    with pytest.raises(CommandError, match=r"não tem o db\.sqlite3"):
        call_command("restaurar_backup", str(outro), confirmar=True)

    banco_estranho = ambiente["tmp"] / "estranho.sqlite3"
    sqlite3.connect(banco_estranho).execute("create table x (id int)").connection.close()
    estranho = ambiente["tmp"] / "estranho.zip"
    with zipfile.ZipFile(estranho, "w") as arquivo_zip:
        arquivo_zip.write(banco_estranho, "db.sqlite3")
    with pytest.raises(CommandError, match="não parece ser um backup"):
        call_command("restaurar_backup", str(estranho), confirmar=True)
    assert total_no_banco(ambiente["atual"]) == "99.00"
