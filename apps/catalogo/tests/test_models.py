from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError

from apps.catalogo.models import Categoria, Produto

from .factories import CategoriaFactory, ProdutoFactory, ean13

pytestmark = pytest.mark.django_db


class TestCodigoInterno:
    def test_sequencial_a_partir_de_1(self):
        primeiro = ProdutoFactory()
        segundo = ProdutoFactory(codigo_barras=None)
        assert (primeiro.codigo_interno, segundo.codigo_interno) == (1, 2)

    def test_continua_do_maior_existente(self):
        ProdutoFactory()
        Produto.objects.update(codigo_interno=40)
        assert ProdutoFactory().codigo_interno == 41

    def test_nao_muda_ao_editar(self):
        produto = ProdutoFactory()
        produto.nome = "Outro nome"
        produto.save()
        produto.refresh_from_db()
        assert produto.codigo_interno == 1

    def test_codigo_de_barras_duplicado_nao_queima_numero(self):
        existente = ProdutoFactory()
        with pytest.raises(IntegrityError):
            Produto(nome="Cópia", preco_venda=1, codigo_barras=existente.codigo_barras).save()


class TestNormalizacao:
    def test_nome_busca_sem_acento_e_minusculo(self):
        produto = ProdutoFactory(nome="  Água   Mineral  500ml ")
        assert produto.nome == "Água Mineral 500ml"
        assert produto.nome_busca == "agua mineral 500ml"

    def test_codigo_vazio_vira_nulo(self):
        ProdutoFactory(codigo_barras="")
        ProdutoFactory(codigo_barras="")  # vários produtos sem código convivem
        assert Produto.objects.sem_codigo().count() == 2

    def test_upca_gravado_como_ean13(self):
        produto = ProdutoFactory(codigo_barras="036000291452")
        assert produto.codigo_barras == "0036000291452"


class TestSituacaoEstoque:
    @pytest.mark.parametrize(
        ("atual", "minimo", "esperado"),
        [
            ("-1", "0", Produto.Situacao.NEGATIVO),
            ("0", "0", Produto.Situacao.ZERADO),
            ("0", "5", Produto.Situacao.ZERADO),
            ("5", "5", Produto.Situacao.ABAIXO),
            ("6", "5", Produto.Situacao.NORMAL),
            ("3", "0", Produto.Situacao.NORMAL),
        ],
    )
    def test_situacao(self, atual, minimo, esperado):
        produto = Produto(estoque_atual=Decimal(atual), estoque_minimo=Decimal(minimo))
        assert produto.situacao_estoque == esperado

    def test_filtro_abaixo_do_minimo(self):
        abaixo = ProdutoFactory(estoque_minimo=Decimal("10"))
        negativo = ProdutoFactory()
        ok = ProdutoFactory(estoque_minimo=Decimal("2"))
        # estoque_atual só muda pelos services de estoque; aqui o teste ajusta direto no banco.
        Produto.objects.filter(pk=abaixo.pk).update(estoque_atual=Decimal("3"))
        Produto.objects.filter(pk=negativo.pk).update(estoque_atual=Decimal("-2"))
        Produto.objects.filter(pk=ok.pk).update(estoque_atual=Decimal("9"))
        assert set(Produto.objects.abaixo_do_minimo()) == {abaixo, negativo}


class TestMargem:
    def test_sem_custo_nao_tem_margem(self):
        produto = Produto(preco_venda=Decimal("10"), custo_medio=Decimal("0"))
        assert produto.margem_percentual is None

    def test_margem_sobre_o_preco(self):
        produto = Produto(preco_venda=Decimal("10.00"), custo_medio=Decimal("7.5000"))
        assert produto.margem_percentual == Decimal("25")


class TestCategoria:
    def test_ordem_automatica(self):
        assert [CategoriaFactory().ordem, CategoriaFactory().ordem] == [1, 2]

    def test_nome_unico_sem_diferenciar_maiusculas(self):
        CategoriaFactory(nome="Bebidas")
        duplicada = Categoria(nome="BEBIDAS")
        with pytest.raises(ValidationError):
            duplicada.full_clean()

    def test_codigo_exibicao(self):
        com = ProdutoFactory(codigo_barras=ean13(5))
        sem = ProdutoFactory(codigo_barras=None)
        assert com.codigo_exibicao == ean13(5)
        assert sem.codigo_exibicao == f"#{sem.codigo_interno}"
