import pytest

from apps.catalogo.models import Categoria, Produto
from apps.catalogo.services import (
    buscar_produtos,
    definir_ativo,
    definir_favorito,
    filtro_por_termo,
    mover_categoria,
    produto_por_codigo,
)

from .factories import CategoriaFactory, ProdutoFactory, ean13

pytestmark = pytest.mark.django_db


class TestProdutoPorCodigo:
    def test_por_codigo_de_barras(self):
        produto = ProdutoFactory(codigo_barras=ean13(10))
        assert produto_por_codigo(ean13(10)) == produto

    def test_upca_acha_o_ean13_gravado(self):
        produto = ProdutoFactory(codigo_barras="036000291452")
        assert produto_por_codigo("036000291452") == produto
        assert produto_por_codigo("0036000291452") == produto

    def test_por_codigo_interno(self):
        produto = ProdutoFactory(codigo_barras=None)
        assert produto_por_codigo(str(produto.codigo_interno)) == produto

    def test_inativo_so_quando_pedido(self):
        produto = ProdutoFactory(ativo=False)
        assert produto_por_codigo(produto.codigo_barras) is None
        assert produto_por_codigo(produto.codigo_barras, incluir_inativos=True) == produto

    def test_inexistente(self):
        assert produto_por_codigo(ean13(999)) is None
        assert produto_por_codigo("") is None
        assert produto_por_codigo("abc") is None


class TestBuscarProdutos:
    def test_ignora_acento_e_maiusculas(self):
        agua = ProdutoFactory(nome="Água Mineral 500 ml")
        assert buscar_produtos("AGUA") == [agua]

    def test_todas_as_palavras_em_qualquer_ordem(self):
        agua = ProdutoFactory(nome="Água Mineral 500 ml")
        ProdutoFactory(nome="Água com gás 1,5 L")
        assert buscar_produtos("500 agua") == [agua]

    def test_codigo_exato_vem_primeiro(self):
        alvo = ProdutoFactory(nome="Zebra")
        ProdutoFactory(nome=f"Pacote {alvo.codigo_interno}")
        resultado = buscar_produtos(str(alvo.codigo_interno))
        assert resultado[0] == alvo
        assert len(resultado) == 2

    def test_comeca_com_a_palavra_vem_antes(self):
        meio = ProdutoFactory(nome="Biscoito de chocolate")
        inicio = ProdutoFactory(nome="Chocolate ao leite")
        assert buscar_produtos("chocolate") == [inicio, meio]

    def test_favorito_desempata(self):
        comum = ProdutoFactory(nome="Bombom A")
        favorito = ProdutoFactory(nome="Bombom B", favorito_pdv=True)
        assert buscar_produtos("bombom") == [favorito, comum]

    def test_nao_traz_inativos(self):
        ProdutoFactory(nome="Velho", ativo=False)
        assert buscar_produtos("velho") == []

    def test_limite(self):
        ProdutoFactory.create_batch(5, nome="Pirulito")
        assert len(buscar_produtos("pirulito", limite=3)) == 3

    def test_termo_vazio(self):
        ProdutoFactory()
        assert buscar_produtos("   ") == []


class TestFiltroPorTermo:
    def test_pedaco_do_codigo_de_barras(self):
        produto = ProdutoFactory(codigo_barras=ean13(4321))
        assert list(Produto.objects.filter(filtro_por_termo("4321"))) == [produto]

    def test_vazio_nao_filtra(self):
        ProdutoFactory.create_batch(2)
        assert Produto.objects.filter(filtro_por_termo("")).count() == 2


class TestAcoes:
    def test_definir_ativo(self):
        produto = ProdutoFactory()
        definir_ativo(produto, False)
        produto.refresh_from_db()
        assert produto.ativo is False

    def test_definir_favorito(self):
        produto = ProdutoFactory()
        definir_favorito(produto, True)
        produto.refresh_from_db()
        assert produto.favorito_pdv is True


class TestMoverCategoria:
    def test_sobe_e_desce(self):
        a, b, c = CategoriaFactory(nome="A"), CategoriaFactory(nome="B"), CategoriaFactory(nome="C")
        mover_categoria(c, "cima")
        assert list(Categoria.objects.values_list("nome", flat=True)) == ["A", "C", "B"]
        mover_categoria(a, "baixo")
        assert list(Categoria.objects.values_list("nome", flat=True)) == ["C", "A", "B"]
        assert list(Categoria.objects.values_list("ordem", flat=True)) == [1, 2, 3]
        assert b.pk  # continua existindo

    def test_na_ponta_nao_muda(self):
        a, b = CategoriaFactory(nome="A"), CategoriaFactory(nome="B")
        mover_categoria(a, "cima")
        mover_categoria(b, "baixo")
        assert list(Categoria.objects.values_list("nome", flat=True)) == ["A", "B"]
