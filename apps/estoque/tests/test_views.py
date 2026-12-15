import json
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.catalogo.models import Produto, ProdutoEmbalagem
from apps.catalogo.tests.factories import ProdutoFactory, ean13
from apps.estoque.models import Entrada, Fornecedor, Inventario, MovimentoEstoque
from apps.estoque.services import adicionar_item, contar, registrar_ajuste

pytestmark = pytest.mark.django_db
HTMX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def entrada(admin):
    return Entrada.objects.create(criado_por=admin)


@pytest.fixture
def inventario(admin):
    return Inventario.objects.create(criado_por=admin)


PAGINAS = [
    "estoque:inicio",
    "estoque:entrada_lista",
    "estoque:entrada_nova",
    "estoque:ajuste_novo",
    "estoque:movimento_lista",
    "estoque:inventario_lista",
    "estoque:inventario_novo",
    "estoque:fornecedor_lista",
    "estoque:fornecedor_novo",
]


@pytest.mark.parametrize("nome_url", PAGINAS)
def test_paginas_so_para_admin(cliente_operador, nome_url):
    assert cliente_operador.get(reverse(nome_url)).status_code == 403


@pytest.mark.parametrize("nome_url", PAGINAS)
def test_paginas_abrem(cliente_admin, nome_url):
    assert cliente_admin.get(reverse(nome_url)).status_code == 200


def test_paginas_com_dados_abrem(cliente_admin, admin, entrada, inventario):
    p = ProdutoFactory(controla_validade=True)
    adicionar_item(entrada, p, 2)
    contar(inventario, p, 1)
    registrar_ajuste(p, MovimentoEstoque.Tipo.AJUSTE_NEGATIVO, 5, usuario=admin, motivo="teste")
    urls = [
        reverse("estoque:entrada_detalhe", args=[entrada.pk]),
        reverse("estoque:entrada_editar", args=[entrada.pk]),
        reverse("estoque:kardex", args=[p.pk]),
        reverse("estoque:inventario_detalhe", args=[inventario.pk]),
        reverse("estoque:inventario_revisar", args=[inventario.pk]),
        reverse("estoque:inicio"),
        reverse("catalogo:produto_detalhe", args=[p.pk]),
    ]
    for url in urls:
        resposta = cliente_admin.get(url)
        assert resposta.status_code == 200, url
    assert "Estoque negativo" in cliente_admin.get(reverse("estoque:inicio")).content.decode()


def test_badge_de_alertas_no_menu(cliente_admin, admin):
    registrar_ajuste(
        ProdutoFactory(), MovimentoEstoque.Tipo.AJUSTE_NEGATIVO, 1, usuario=admin, motivo="x"
    )
    html = cliente_admin.get(reverse("catalogo:produto_lista")).content.decode()
    assert 'tabular">1</span>' in html


class TestEntradaFluxo:
    def test_criar_abre_a_tela_de_bipar(self, cliente_admin):
        fornecedor = Fornecedor.objects.create(nome="Distribuidora Sol")
        resposta = cliente_admin.post(
            reverse("estoque:entrada_nova"),
            {"fornecedor": fornecedor.pk, "numero_nota": "123", "data": "2026-12-15"},
        )
        entrada = Entrada.objects.get()
        assert resposta.url == reverse("estoque:entrada_detalhe", args=[entrada.pk])
        assert entrada.criado_por is not None

    def test_bipar_adiciona_e_foca_a_quantidade(self, cliente_admin, entrada):
        p = ProdutoFactory()
        url = reverse("estoque:entrada_bipar", args=[entrada.pk])
        cliente_admin.post(url, {"codigo": p.codigo_barras}, **HTMX)
        resposta = cliente_admin.post(url, {"codigo": f"3*{p.codigo_barras}"}, **HTMX)
        item = entrada.itens.get()
        assert item.quantidade == 4
        assert json.loads(resposta["HX-Trigger-After-Settle"]) == {"focar": f"q-{item.pk}"}
        assert 'id="painel-entrada"' in resposta.content.decode()

    def test_bipar_fardo(self, cliente_admin, entrada):
        p = ProdutoFactory()
        ProdutoEmbalagem.objects.create(produto=p, codigo_barras=ean13(777), quantidade=12)
        cliente_admin.post(
            reverse("estoque:entrada_bipar", args=[entrada.pk]), {"codigo": ean13(777)}, **HTMX
        )
        assert entrada.itens.get().quantidade == 12

    def test_codigo_novo_abre_o_cadastro_rapido(self, cliente_admin, entrada):
        resposta = cliente_admin.post(
            reverse("estoque:entrada_bipar", args=[entrada.pk]), {"codigo": ean13(4242)}, **HTMX
        )
        assert resposta["HX-Retarget"] == "#modal-produto-corpo"
        assert json.loads(resposta["HX-Trigger"]) == {"abrir-dialogo": "modal-produto"}
        assert ean13(4242) in resposta.content.decode()

    def test_nome_com_varios_resultados_oferece_opcoes(self, cliente_admin, entrada):
        ProdutoFactory(nome="Água mineral 500 ml")
        ProdutoFactory(nome="Água mineral 1,5 L")
        resposta = cliente_admin.post(
            reverse("estoque:entrada_bipar", args=[entrada.pk]), {"codigo": "agua"}, **HTMX
        )
        assert "Qual destes?" in resposta.content.decode()
        assert not entrada.itens.exists()

    def test_cadastro_rapido_cria_e_poe_na_nota(self, cliente_admin, entrada):
        resposta = cliente_admin.post(
            reverse("estoque:entrada_produto_rapido", args=[entrada.pk]),
            {
                "codigo_barras": ean13(5151),
                "nome": "Picolé de uva",
                "unidade": "UN",
                "preco_venda": "3.50",
                "quantidade": "2",
            },
            **HTMX,
        )
        produto = Produto.objects.get(codigo_barras=ean13(5151))
        assert produto.criado_por is not None
        assert entrada.itens.get().produto == produto
        assert resposta["HX-Retarget"] == "#painel-entrada"
        assert json.loads(resposta["HX-Trigger"])["fechar-dialogo"] == "modal-produto"

    def test_editar_linha_pelo_total_calcula_o_custo(self, cliente_admin, entrada):
        item = adicionar_item(entrada, ProdutoFactory(), 12)
        resposta = cliente_admin.post(
            reverse("estoque:entrada_item", args=[entrada.pk, item.pk]),
            {"quantidade": "12", "custo_unitario": "0", "total": "10,00", "campo": "total"},
            **HTMX,
        )
        item.refresh_from_db()
        assert item.custo_unitario == Decimal("0.8333")
        html = resposta.content.decode()
        assert f'id="c-{item.pk}"' in html and 'hx-swap-oob="true"' in html
        entrada.refresh_from_db()
        assert entrada.valor_total == Decimal("10.00")

    def test_editar_linha_com_quantidade_zero_mostra_erro(self, cliente_admin, entrada):
        item = adicionar_item(entrada, ProdutoFactory(), 2)
        resposta = cliente_admin.post(
            reverse("estoque:entrada_item", args=[entrada.pk, item.pk]),
            {"quantidade": "0", "custo_unitario": "1", "campo": "quantidade"},
            **HTMX,
        )
        assert "maior que zero" in resposta.content.decode()
        item.refresh_from_db()
        assert item.quantidade == 2

    def test_remover_linha(self, cliente_admin, entrada):
        item = adicionar_item(entrada, ProdutoFactory(), 2)
        cliente_admin.post(
            reverse("estoque:entrada_item_remover", args=[entrada.pk, item.pk]), **HTMX
        )
        assert not entrada.itens.exists()

    def test_confirmar_e_cancelar(self, cliente_admin, entrada):
        p = ProdutoFactory()
        adicionar_item(entrada, p, 5)
        cliente_admin.post(reverse("estoque:entrada_confirmar", args=[entrada.pk]))
        p.refresh_from_db()
        assert p.estoque_atual == 5
        # Confirmada: não aceita mais bipagem.
        resposta = cliente_admin.post(
            reverse("estoque:entrada_bipar", args=[entrada.pk]), {"codigo": "x"}
        )
        assert resposta.status_code == 404

        cliente_admin.post(reverse("estoque:entrada_cancelar", args=[entrada.pk]), {"motivo": ""})
        entrada.refresh_from_db()
        assert entrada.status == Entrada.Status.CONFIRMADA
        cliente_admin.post(
            reverse("estoque:entrada_cancelar", args=[entrada.pk]), {"motivo": "dobrada"}
        )
        entrada.refresh_from_db()
        p.refresh_from_db()
        assert entrada.status == Entrada.Status.CANCELADA and p.estoque_atual == 0

    def test_confirmar_com_erro_volta_com_mensagem(self, cliente_admin, entrada):
        resposta = cliente_admin.post(
            reverse("estoque:entrada_confirmar", args=[entrada.pk]), follow=True
        )
        assert "vazia" in resposta.content.decode()


class TestAjusteView:
    def test_registra_e_volta_para_o_formulario(self, cliente_admin):
        p = ProdutoFactory()
        resposta = cliente_admin.post(
            reverse("estoque:ajuste_novo"),
            {
                "tipo": "ajuste_positivo",
                "codigo": p.codigo_barras,
                "quantidade": "4",
                "motivo": "achei",
            },
        )
        assert resposta.url == reverse("estoque:ajuste_novo")
        p.refresh_from_db()
        assert p.estoque_atual == 4

    def test_produto_nao_encontrado(self, cliente_admin):
        resposta = cliente_admin.post(
            reverse("estoque:ajuste_novo"),
            {"tipo": "perda_avaria", "codigo": ean13(31337), "quantidade": "1", "motivo": "x"},
        )
        assert "Produto não encontrado" in resposta.content.decode()

    def test_pre_seleciona_o_produto(self, cliente_admin):
        p = ProdutoFactory(nome="Sabão em barra")
        resposta = cliente_admin.get(reverse("estoque:ajuste_novo") + f"?produto={p.pk}")
        assert "Sabão em barra" in resposta.content.decode()


class TestInventarioFluxo:
    def test_contar_corrigir_e_confirmar(self, cliente_admin, admin, inventario):
        p = ProdutoFactory()
        registrar_ajuste(p, MovimentoEstoque.Tipo.AJUSTE_POSITIVO, 10, usuario=admin, motivo="x")
        url = reverse("estoque:inventario_contar", args=[inventario.pk])
        cliente_admin.post(url, {"codigo": p.codigo_barras}, **HTMX)
        cliente_admin.post(url, {"codigo": p.codigo_barras}, **HTMX)
        item = inventario.itens.get()
        assert item.quantidade_contada == 2
        cliente_admin.post(
            reverse("estoque:inventario_item", args=[inventario.pk, item.pk]),
            {"quantidade": "8,5"},
            **HTMX,
        )
        item.refresh_from_db()
        assert item.quantidade_contada == Decimal("8.5")
        resposta = cliente_admin.post(
            reverse("estoque:inventario_revisar", args=[inventario.pk]), {}
        )
        assert resposta.url == reverse("estoque:inventario_detalhe", args=[inventario.pk])
        p.refresh_from_db()
        assert p.estoque_atual == Decimal("8.5")

    def test_cancelar(self, cliente_admin, inventario):
        resposta = cliente_admin.post(
            reverse("estoque:inventario_cancelar", args=[inventario.pk]), **HTMX
        )
        assert resposta["HX-Redirect"] == reverse("estoque:inventario_lista")
        inventario.refresh_from_db()
        assert inventario.status == Inventario.Status.CANCELADO


class TestFornecedor:
    def test_cadastrar_e_editar(self, cliente_admin):
        cliente_admin.post(reverse("estoque:fornecedor_novo"), {"nome": "  Atacadão  Norte "})
        fornecedor = Fornecedor.objects.get()
        assert fornecedor.nome == "Atacadão Norte"
        cliente_admin.post(
            reverse("estoque:fornecedor_editar", args=[fornecedor.pk]),
            {"nome": "Atacadão", "ativo": ""},
        )
        fornecedor.refresh_from_db()
        assert not fornecedor.ativo


class TestEmbalagemView:
    def test_cadastrar_e_remover(self, cliente_admin):
        p = ProdutoFactory()
        url = reverse("catalogo:embalagem_nova", args=[p.pk])
        resposta = cliente_admin.post(
            url, {"codigo_barras": ean13(888), "descricao": "Fardo", "quantidade": "12"}, **HTMX
        )
        assert "Fardo com 12" in resposta.content.decode()
        embalagem = p.embalagens.get()
        cliente_admin.post(reverse("catalogo:embalagem_remover", args=[p.pk, embalagem.pk]), **HTMX)
        embalagem.refresh_from_db()
        assert not embalagem.ativa

    def test_codigo_de_produto_nao_vale_para_embalagem(self, cliente_admin):
        p, outro = ProdutoFactory(), ProdutoFactory()
        resposta = cliente_admin.post(
            reverse("catalogo:embalagem_nova", args=[p.pk]),
            {"codigo_barras": outro.codigo_barras, "quantidade": "6"},
            **HTMX,
        )
        assert "já é usado por" in resposta.content.decode()
        assert not ProdutoEmbalagem.objects.exists()

    def test_codigo_de_embalagem_nao_vale_para_produto(self, cliente_admin):
        p = ProdutoFactory()
        ProdutoEmbalagem.objects.create(produto=p, codigo_barras=ean13(555), quantidade=6)
        resposta = cliente_admin.post(
            reverse("catalogo:produto_novo"),
            {
                "codigo_barras": ean13(555),
                "nome": "X",
                "unidade": "UN",
                "preco_venda": "1.00",
                "estoque_minimo": "0",
            },
        )
        assert "já é usado por" in resposta.content.decode()
