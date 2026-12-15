"""Campos de entrada revistos: produto com sugestões, anexo e máscaras."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from apps.catalogo.tests.factories import ProdutoFactory
from apps.clientes.forms import ClienteForm
from apps.clientes.models import Cliente
from apps.core.forms import InputArquivo, InputProduto
from apps.estoque.models import MovimentoEstoque
from apps.estoque.services import registrar_movimento

pytestmark = pytest.mark.django_db


def test_input_produto_e_um_combobox():
    html = InputProduto(attrs={"id": "id_codigo"}).render("codigo", "")
    assert 'role="combobox"' in html
    assert "campoProduto('/produtos/buscar/')" in html
    assert 'id="id_codigo-sugestoes"' in html
    assert 'placeholder="Bipe o código ou digite o nome"' in html


def test_input_arquivo_esconde_o_campo_nativo():
    html = InputArquivo(attrs={"id": "id_anexo"}).render("anexo", None)
    assert 'type="file"' in html and "sr-only" in html
    assert "Escolher arquivo" in html


def test_busca_devolve_o_codigo_que_o_campo_usa(cliente_admin):
    com_barras = ProdutoFactory(nome="Água mineral 500 ml", codigo_barras="7891234567895")
    sem_barras = ProdutoFactory(nome="Água de coco", codigo_barras=None)
    resposta = cliente_admin.get(
        reverse("catalogo:produto_buscar"), {"q": "agua", "formato": "json"}
    )
    por_id = {p["id"]: p for p in resposta.json()["produtos"]}
    assert por_id[com_barras.pk]["codigo"] == "7891234567895"
    assert por_id[sem_barras.pk]["codigo"] == str(sem_barras.codigo_interno)
    assert por_id[sem_barras.pk]["codigo_exibicao"] == f"#{sem_barras.codigo_interno}"


def test_ajuste_com_codigo_escolhido_na_lista(cliente_admin, admin):
    """Dois produtos com o mesmo nome: escolher na lista manda o código interno, sem erro."""
    ProdutoFactory(nome="Geladinho", codigo_barras=None)
    escolhido = ProdutoFactory(nome="Geladinho", codigo_barras=None)
    registrar_movimento(
        escolhido,
        MovimentoEstoque.Tipo.ENTRADA_COMPRA,
        D("10"),
        usuario=admin,
        custo_unitario=D("1"),
    )
    resposta = cliente_admin.post(
        reverse("estoque:ajuste_novo"),
        {
            "tipo": MovimentoEstoque.Tipo.PERDA_AVARIA,
            "codigo": f"2*{escolhido.codigo_interno}",
            "quantidade": "1",
            "motivo": "derreteu",
        },
    )
    assert resposta.status_code == 302
    escolhido.refresh_from_db()
    assert escolhido.estoque_atual == D("8")


def test_cliente_aceita_telefone_e_cpf_com_mascara():
    form = ClienteForm(
        data={"nome": "Maria", "telefone": "(99) 98888-7777", "cpf": "123.456.789-09"}
    )
    assert form.is_valid(), form.errors
    cliente = form.save()
    assert Cliente.objects.get(pk=cliente.pk).cpf == "12345678909"
    assert cliente.telefone == "(99) 98888-7777"
