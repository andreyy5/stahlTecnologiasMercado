from decimal import Decimal as D

import pytest
from django.utils import timezone

from apps.catalogo.models import Produto
from apps.catalogo.tests.factories import ProdutoFactory
from apps.core.models import Configuracao
from apps.core.tests.factories import AdminFactory, OperadorFactory
from apps.estoque.models import MovimentoEstoque
from apps.estoque.services import registrar_movimento, verificar_estoque
from apps.financeiro.models import FormaPagamento, MovimentoCaixa, TaxaCartao
from apps.financeiro.services import abrir_caixa, fechar_caixa, resumo_caixa
from apps.vendas.models import Venda
from apps.vendas.services import (
    ErroVenda,
    ItemPedido,
    PagamentoPedido,
    cancelar_venda,
    finalizar_venda,
)

pytestmark = pytest.mark.django_db
Tipo = MovimentoEstoque.Tipo


def forma(tipo):
    return FormaPagamento.objects.get(tipo=tipo)


def pag(tipo, valor, **extra):
    return PagamentoPedido(forma(tipo).pk, D(valor), **extra)


@pytest.fixture
def sessao(operador):
    return abrir_caixa(operador, valor_abertura=D("50"))


@pytest.fixture
def agua(admin):
    produto = ProdutoFactory(nome="Água 500 ml", preco_venda=D("2.50"))
    registrar_movimento(
        produto, Tipo.ENTRADA_COMPRA, D("10"), usuario=admin, custo_unitario=D("1.20")
    )
    return produto


@pytest.fixture
def bala(admin):
    produto = ProdutoFactory(nome="Bala", preco_venda=D("0.25"))
    registrar_movimento(
        produto, Tipo.ENTRADA_COMPRA, D("100"), usuario=admin, custo_unitario=D("0.10")
    )
    return produto


def vender(sessao, operador, itens, pagamentos, **extra):
    return finalizar_venda(
        sessao=sessao, usuario=operador, itens=itens, pagamentos=pagamentos, **extra
    )


class TestFinalizar:
    def test_venda_simples_em_dinheiro_com_troco(self, sessao, operador, agua):
        resultado = vender(sessao, operador, [ItemPedido(agua.pk, D("2"))], [pag("dinheiro", "10")])
        venda = resultado.venda
        assert (venda.subtotal, venda.total, venda.troco) == (D("5.00"), D("5.00"), D("5.00"))
        item = venda.itens.get()
        assert (item.descricao, item.preco_unitario, item.custo_unitario) == (
            "Água 500 ml",
            D("2.50"),
            D("1.2000"),
        )
        agua.refresh_from_db()
        assert agua.estoque_atual == D("8")
        mov = agua.movimentos.get(tipo=Tipo.SAIDA_VENDA)
        assert mov.venda == venda and mov.quantidade == D("-2")
        pagamento = venda.pagamentos.get()
        assert (pagamento.valor, pagamento.troco, pagamento.valor_liquido) == (
            D("10"),
            D("5"),
            D("5"),
        )
        assert verificar_estoque() == []

    def test_preco_vem_do_cadastro(self, sessao, operador, agua):
        pedido = ItemPedido(agua.pk, D("1"), preco=D("0.01"))  # navegador não manda no preço
        venda = vender(sessao, operador, [pedido], [pag("pix", "2.50")]).venda
        assert venda.total == D("2.50")

    def test_pagamento_dividido(self, sessao, operador, agua, bala):
        itens = [ItemPedido(agua.pk, D("3")), ItemPedido(bala.pk, D("4"))]  # 7,50 + 1,00
        venda = vender(sessao, operador, itens, [pag("pix", "5"), pag("dinheiro", "5")]).venda
        assert venda.total == D("8.50") and venda.troco == D("1.50")
        assert venda.pagamentos.get(forma__tipo="pix").troco == 0
        assert venda.pagamentos.get(forma__tipo="dinheiro").troco == D("1.50")

    def test_cartao_com_taxa(self, sessao, operador, agua):
        credito = forma("credito")
        TaxaCartao.objects.create(
            forma=credito, percentual=D("4.00"), parcelas_de=2, parcelas_ate=6
        )
        itens = [ItemPedido(agua.pk, D("10"))]  # 25,00
        venda = vender(sessao, operador, itens, [pag("credito", "25", parcelas=3)]).venda
        pagamento = venda.pagamentos.get()
        assert (pagamento.parcelas, pagamento.taxa_percentual, pagamento.taxa_valor) == (
            3,
            D("4.00"),
            D("1.00"),
        )
        assert pagamento.valor_liquido == D("24.00")
        assert pagamento.previsao_recebimento == timezone.localdate()  # cai na hora

    def test_falta_pagamento(self, sessao, operador, agua):
        with pytest.raises(ErroVenda, match="Faltam"):
            vender(sessao, operador, [ItemPedido(agua.pk, D("2"))], [pag("dinheiro", "4.99")])
        assert not Venda.objects.exists()
        agua.refresh_from_db()
        assert agua.estoque_atual == D("10")

    def test_troco_so_no_dinheiro(self, sessao, operador, agua):
        with pytest.raises(ErroVenda, match="Troco só sai do dinheiro"):
            vender(sessao, operador, [ItemPedido(agua.pk, D("1"))], [pag("pix", "5")])

    def test_parcelas_acima_do_maximo(self, sessao, operador, agua):
        with pytest.raises(ErroVenda, match="parcelas"):
            vender(
                sessao,
                operador,
                [ItemPedido(agua.pk, D("1"))],
                [pag("credito", "2.5", parcelas=13)],
            )

    def test_fiado_ainda_nao(self, sessao, operador, agua):
        fiado = forma("fiado")
        fiado.ativa = True
        fiado.save()
        with pytest.raises(ErroVenda, match="Fiado"):
            vender(sessao, operador, [ItemPedido(agua.pk, D("1"))], [pag("fiado", "2.5")])

    def test_estoque_negativo_permitido_avisa(self, sessao, operador, agua):
        resultado = vender(sessao, operador, [ItemPedido(agua.pk, D("12"))], [pag("pix", "30")])
        assert "ficou negativo" in resultado.avisos[0]
        agua.refresh_from_db()
        assert agua.estoque_atual == D("-2")

    def test_estoque_negativo_bloqueado(self, sessao, operador, agua, bala):
        config = Configuracao.carregar()
        config.permitir_estoque_negativo = False
        config.save()
        itens = [ItemPedido(bala.pk, D("1")), ItemPedido(agua.pk, D("12"))]
        with pytest.raises(ErroVenda, match="Estoque insuficiente"):
            vender(sessao, operador, itens, [pag("pix", "30.25")])
        bala.refresh_from_db()
        assert bala.estoque_atual == D("100")  # tudo ou nada
        assert not Venda.objects.exists()

    def test_item_avulso_nao_mexe_no_estoque(self, sessao, operador):
        item = ItemPedido(None, D("2"), descricao="  Pão   de queijo ", preco=D("1.50"))
        venda = vender(sessao, operador, [item], [pag("dinheiro", "3")]).venda
        avulso = venda.itens.get()
        assert avulso.avulso and avulso.descricao == "Pão de queijo" and avulso.total == D("3")
        assert not MovimentoEstoque.objects.filter(venda=venda).exists()

    def test_avulso_sem_preco(self, sessao, operador):
        with pytest.raises(ErroVenda, match="avulso"):
            vender(sessao, operador, [ItemPedido(None, D("1"), descricao="X")], [pag("pix", "1")])

    def test_produto_inativo(self, sessao, operador, agua):
        Produto.objects.filter(pk=agua.pk).update(ativo=False)
        with pytest.raises(ErroVenda, match="desativado"):
            vender(sessao, operador, [ItemPedido(agua.pk, D("1"))], [pag("pix", "2.5")])

    def test_carrinho_vazio_e_quantidade_zero(self, sessao, operador, agua):
        with pytest.raises(ErroVenda, match="vazio"):
            vender(sessao, operador, [], [pag("pix", "1")])
        with pytest.raises(ErroVenda, match="maior que zero"):
            vender(sessao, operador, [ItemPedido(agua.pk, D("0"))], [pag("pix", "1")])

    def test_mesma_chave_nao_duplica(self, sessao, operador, agua):
        args = ([ItemPedido(agua.pk, D("1"))], [pag("pix", "2.5")])
        primeira = vender(sessao, operador, *args, chave="abc-123")
        segunda = vender(sessao, operador, *args, chave="abc-123")
        assert segunda.repetida and segunda.venda == primeira.venda
        assert Venda.objects.count() == 1

    def test_caixa_de_outro_operador(self, sessao, agua):
        with pytest.raises(ErroVenda, match="caixa"):
            vender(sessao, OperadorFactory(), [ItemPedido(agua.pk, D("1"))], [pag("pix", "2.5")])

    def test_caixa_fechado(self, sessao, operador, agua):
        fechar_caixa(sessao, usuario=operador, informados={forma("dinheiro").pk: D("50")})
        sessao.refresh_from_db()
        with pytest.raises(ErroVenda, match="caixa"):
            vender(sessao, operador, [ItemPedido(agua.pk, D("1"))], [pag("pix", "2.5")])


class TestDesconto:
    def test_dentro_do_limite(self, sessao, operador, agua):  # limite padrão: 5%
        itens = [ItemPedido(agua.pk, D("4"), desconto=D("0.25"))]  # 10,00 - 0,25
        venda = vender(sessao, operador, itens, [pag("pix", "9.5")], desconto=D("0.25")).venda
        assert (venda.subtotal, venda.desconto, venda.total) == (D("10"), D("0.5"), D("9.5"))
        assert venda.desconto_autorizado_por is None
        assert venda.itens.get().total == D("9.75")

    def test_acima_do_limite_pede_pin(self, sessao, operador, agua):
        itens = [ItemPedido(agua.pk, D("4"))]
        with pytest.raises(ErroVenda, match="PIN") as erro:
            vender(sessao, operador, itens, [pag("pix", "8")], desconto=D("2"))
        assert erro.value.precisa_pin

    def test_pin_errado_e_certo(self, sessao, operador, agua):
        admin = AdminFactory()
        admin.definir_pin("4321")
        admin.save()
        itens = [ItemPedido(agua.pk, D("4"))]
        with pytest.raises(ErroVenda, match="PIN incorreto"):
            vender(sessao, operador, itens, [pag("pix", "8")], desconto=D("2"), pin="1111")
        venda = vender(
            sessao, operador, itens, [pag("pix", "8")], desconto=D("2"), pin="4321"
        ).venda
        assert venda.desconto_autorizado_por == admin

    def test_muitas_tentativas_bloqueiam(self, sessao, operador, agua):
        admin = AdminFactory()
        admin.definir_pin("4321")
        admin.save()
        itens = [ItemPedido(agua.pk, D("4"))]
        for _ in range(5):
            with pytest.raises(ErroVenda):
                vender(sessao, operador, itens, [pag("pix", "8")], desconto=D("2"), pin="0000")
        with pytest.raises(ErroVenda, match="Muitas tentativas"):
            vender(sessao, operador, itens, [pag("pix", "8")], desconto=D("2"), pin="4321")

    def test_admin_nao_precisa_de_pin(self, admin, agua):
        sessao = abrir_caixa(admin, valor_abertura=0)
        itens = [ItemPedido(agua.pk, D("4"))]
        venda = vender(sessao, admin, itens, [pag("pix", "5")], desconto=D("5")).venda
        assert venda.desconto_autorizado_por == admin

    def test_desconto_maior_que_item(self, sessao, operador, agua):
        with pytest.raises(ErroVenda, match="maior que o valor"):
            vender(
                sessao, operador, [ItemPedido(agua.pk, D("1"), desconto=D("3"))], [pag("pix", "1")]
            )


class TestCaixaComVendas:
    def test_esperado_inclui_vendas_e_troco(self, sessao, operador, agua):
        vender(sessao, operador, [ItemPedido(agua.pk, D("2"))], [pag("dinheiro", "10")])
        vender(sessao, operador, [ItemPedido(agua.pk, D("4"))], [pag("pix", "10")])
        resumo = resumo_caixa(sessao)
        linhas = {linha.forma.tipo: linha for linha in resumo.linhas}
        assert resumo.dinheiro_esperado == D("55")  # 50 + 10 - 5 de troco
        assert linhas["pix"].esperado == D("10")


class TestCancelar:
    @pytest.fixture
    def venda(self, sessao, operador, agua):
        return vender(sessao, operador, [ItemPedido(agua.pk, D("2"))], [pag("dinheiro", "5")]).venda

    def test_admin_cancela_com_estorno(self, venda, admin, agua, sessao):
        cancelar_venda(venda, usuario=admin, motivo="Cliente desistiu")
        venda.refresh_from_db()
        assert venda.cancelada and venda.cancelada_por == admin
        agua.refresh_from_db()
        assert agua.estoque_atual == D("10")
        estorno = agua.movimentos.get(tipo=Tipo.ESTORNO_VENDA)
        assert estorno.venda == venda and estorno.custo_unitario == D("1.2000")
        assert resumo_caixa(sessao).dinheiro_esperado == D("50")  # caixa aberto: só diminui
        assert verificar_estoque() == []

    def test_operador_precisa_de_pin(self, venda, operador):
        with pytest.raises(ErroVenda, match="PIN"):
            cancelar_venda(venda, usuario=operador, motivo="Erro")
        admin = AdminFactory(first_name="Dona", last_name="Neide")
        admin.definir_pin("9876")
        admin.save()
        cancelar_venda(venda, usuario=operador, motivo="Erro", pin="9876")
        venda.refresh_from_db()
        assert "autorizado por Dona Neide" in venda.motivo_cancelamento

    def test_exige_motivo_e_nao_cancela_duas_vezes(self, venda, admin):
        with pytest.raises(ErroVenda, match="motivo"):
            cancelar_venda(venda, usuario=admin, motivo="  ")
        cancelar_venda(venda, usuario=admin, motivo="Erro")
        with pytest.raises(ErroVenda, match="já foi cancelada"):
            cancelar_venda(venda, usuario=admin, motivo="Erro")

    def test_caixa_fechado_devolve_pela_gaveta_de_quem_cancela(
        self, venda, operador, sessao, admin
    ):
        fechar_caixa(sessao, usuario=operador, informados={forma("dinheiro").pk: D("55")})
        with pytest.raises(ErroVenda, match="abra o seu caixa"):
            cancelar_venda(venda, usuario=admin, motivo="Troca")
        caixa_admin = abrir_caixa(admin, valor_abertura=D("20"))
        cancelar_venda(venda, usuario=admin, motivo="Troca")
        devolucao = MovimentoCaixa.objects.get(tipo=MovimentoCaixa.Tipo.DEVOLUCAO)
        assert devolucao.sessao == caixa_admin and devolucao.valor == D("5")
        assert resumo_caixa(caixa_admin).dinheiro_esperado == D("15")

    def test_caixa_fechado_sem_dinheiro_na_gaveta(self, venda, operador, sessao, admin, agua):
        fechar_caixa(sessao, usuario=operador, informados={forma("dinheiro").pk: D("55")})
        abrir_caixa(admin, valor_abertura=D("1"))
        with pytest.raises(ErroVenda, match="gaveta"):
            cancelar_venda(venda, usuario=admin, motivo="Troca")
        venda.refresh_from_db()
        agua.refresh_from_db()
        assert not venda.cancelada and agua.estoque_atual == D("8")  # tudo ou nada
