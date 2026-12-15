import random
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models import Sum
from django.utils import timezone

from apps.catalogo.models import Produto, ProdutoEmbalagem
from apps.catalogo.tests.factories import CategoriaFactory, ProdutoFactory, ean13
from apps.core.models import Configuracao
from apps.estoque.models import Entrada, Inventario, LoteValidade, MovimentoEstoque
from apps.estoque.services import (
    ErroEstoque,
    adicionar_item,
    alertas,
    atualizar_item,
    cancelar_entrada,
    cancelar_inventario,
    confirmar_entrada,
    confirmar_inventario,
    contar,
    registrar_ajuste,
    registrar_movimento,
    remover_item,
    revisar_inventario,
    total_alertas,
    verificar_estoque,
)

pytestmark = pytest.mark.django_db
Tipo = MovimentoEstoque.Tipo
D = Decimal


def _recarregar(produto) -> Produto:
    produto.refresh_from_db()
    return produto


def _comprar(produto, quantidade, custo, usuario, **extra):
    return registrar_movimento(
        produto, Tipo.ENTRADA_COMPRA, quantidade, usuario=usuario, custo_unitario=custo, **extra
    )


def _soma_movimentos(produto) -> Decimal:
    return produto.movimentos.aggregate(s=Sum("quantidade"))["s"] or D("0")


class TestCustoMedio:
    def test_primeira_compra_define_o_custo(self, admin):
        p = ProdutoFactory()
        _comprar(p, 10, D("2.00"), admin)
        p = _recarregar(p)
        assert p.estoque_atual == 10
        assert p.custo_medio == D("2.0000")

    def test_media_ponderada(self, admin):
        p = ProdutoFactory()
        _comprar(p, 10, D("2.00"), admin)
        _comprar(p, 30, D("3.00"), admin)
        assert _recarregar(p).custo_medio == D("2.7500")  # (20 + 90) / 40

    def test_saldo_negativo_usa_o_custo_da_entrada(self, admin):
        p = ProdutoFactory()
        registrar_ajuste(p, Tipo.AJUSTE_NEGATIVO, 5, usuario=admin, motivo="teste")
        _comprar(p, 10, D("4.00"), admin)
        p = _recarregar(p)
        assert p.estoque_atual == 5
        assert p.custo_medio == D("4.0000")

    def test_fardo_guarda_quatro_casas(self, admin):
        p = ProdutoFactory()
        _comprar(p, 12, D("10.00") / 12, admin)
        assert _recarregar(p).custo_medio == D("0.8333")

    def test_saida_nao_muda_a_media_e_usa_o_custo_medio(self, admin):
        p = ProdutoFactory()
        _comprar(p, 10, D("2.50"), admin)
        mov = registrar_ajuste(p, Tipo.PERDA_AVARIA, 2, usuario=admin, motivo="caiu")
        assert mov.custo_unitario == D("2.5000")
        assert mov.quantidade == -2 and mov.saldo_apos == 8
        assert _recarregar(p).custo_medio == D("2.5000")


class TestRegistrarMovimento:
    def test_quantidade_zero(self, admin):
        with pytest.raises(ErroEstoque, match="zero"):
            registrar_movimento(ProdutoFactory(), Tipo.AJUSTE_POSITIVO, 0, usuario=admin)

    def test_sinal_precisa_combinar_com_o_tipo(self, admin):
        p = ProdutoFactory()
        with pytest.raises(ErroEstoque, match="não combina"):
            registrar_movimento(p, Tipo.PERDA_AVARIA, 3, usuario=admin)
        with pytest.raises(ErroEstoque, match="não combina"):
            registrar_movimento(p, Tipo.ENTRADA_COMPRA, -3, usuario=admin)

    def test_negativo_permitido_pela_configuracao(self, admin):
        p = ProdutoFactory()
        registrar_ajuste(p, Tipo.CONSUMO_INTERNO, 1, usuario=admin, motivo="café")
        assert _recarregar(p).estoque_atual == -1

    def test_negativo_bloqueado_pela_configuracao(self, admin):
        config = Configuracao.carregar()
        config.permitir_estoque_negativo = False
        config.save()
        p = ProdutoFactory()
        with pytest.raises(ErroEstoque, match="Estoque insuficiente"):
            registrar_ajuste(p, Tipo.CONSUMO_INTERNO, 1, usuario=admin, motivo="café")
        assert _recarregar(p).estoque_atual == 0
        assert not p.movimentos.exists()

    def test_atualiza_a_instancia_de_quem_chamou(self, admin):
        p = ProdutoFactory()
        _comprar(p, 3, 1, admin)
        assert p.estoque_atual == 3


class TestAjuste:
    def test_exige_motivo(self, admin):
        with pytest.raises(ErroEstoque, match="motivo"):
            registrar_ajuste(ProdutoFactory(), Tipo.PERDA_AVARIA, 1, usuario=admin, motivo=" ")

    def test_tipo_invalido(self, admin):
        with pytest.raises(ErroEstoque):
            registrar_ajuste(ProdutoFactory(), Tipo.ENTRADA_COMPRA, 1, usuario=admin, motivo="x")

    @pytest.mark.parametrize(
        ("tipo", "esperado"),
        [
            (Tipo.AJUSTE_POSITIVO, 12),
            (Tipo.AJUSTE_NEGATIVO, 8),
            (Tipo.PERDA_VENCIMENTO, 8),
            (Tipo.DEVOLUCAO_FORNECEDOR, 8),
        ],
    )
    def test_sinal_por_tipo(self, admin, tipo, esperado):
        p = ProdutoFactory()
        _comprar(p, 10, 1, admin)
        registrar_ajuste(p, tipo, 2, usuario=admin, motivo="teste")
        assert _recarregar(p).estoque_atual == esperado


class TestLotes:
    def _produto(self):
        return ProdutoFactory(controla_validade=True)

    def test_saida_baixa_primeiro_o_que_vence_antes(self, admin):
        p = self._produto()
        hoje = timezone.localdate()
        _comprar(p, 5, 1, admin, validade=hoje + timedelta(days=30))
        _comprar(p, 5, 1, admin, validade=hoje + timedelta(days=3))
        registrar_ajuste(p, Tipo.PERDA_VENCIMENTO, 7, usuario=admin, motivo="venceu")
        lotes = {lote.validade: lote.quantidade_restante for lote in p.lotes.all()}
        assert lotes[hoje + timedelta(days=3)] == 0
        assert lotes[hoje + timedelta(days=30)] == 3

    def test_produto_sem_controle_nao_cria_lote(self, admin):
        p = ProdutoFactory()
        _comprar(p, 5, 1, admin, validade=timezone.localdate())
        assert not LoteValidade.objects.exists()


class TestEntrada:
    def _entrada(self, admin):
        return Entrada.objects.create(criado_por=admin)

    def test_rascunho_nao_mexe_no_estoque(self, admin):
        p = ProdutoFactory()
        entrada = self._entrada(admin)
        adicionar_item(entrada, p, 5)
        assert _recarregar(p).estoque_atual == 0
        assert not MovimentoEstoque.objects.exists()

    def test_bipar_de_novo_soma_na_mesma_linha(self, admin):
        p = ProdutoFactory()
        entrada = self._entrada(admin)
        adicionar_item(entrada, p, 1)
        item = adicionar_item(entrada, p, 12)
        assert entrada.itens.count() == 1
        assert item.quantidade == 13

    def test_sugere_o_custo_da_ultima_compra(self, admin):
        p = ProdutoFactory()
        primeira = self._entrada(admin)
        item = adicionar_item(primeira, p, 2)
        atualizar_item(item, quantidade=D("2"), custo_unitario=D("3.10"))
        confirmar_entrada(primeira, usuario=admin)
        nova = adicionar_item(self._entrada(admin), p, 1)
        assert nova.custo_unitario == D("3.1000")

    def test_total_ao_vivo(self, admin):
        entrada = self._entrada(admin)
        item = adicionar_item(entrada, ProdutoFactory(), 3)
        atualizar_item(item, quantidade=D("3"), custo_unitario=D("2.50"))
        entrada.refresh_from_db()
        assert entrada.valor_total == D("7.50")
        remover_item(item)
        entrada.refresh_from_db()
        assert entrada.valor_total == 0

    def test_confirmar(self, admin):
        p1, p2 = ProdutoFactory(), ProdutoFactory()
        entrada = self._entrada(admin)
        atualizar_item(adicionar_item(entrada, p1, 1), quantidade=D("10"), custo_unitario=D("2"))
        atualizar_item(adicionar_item(entrada, p2, 1), quantidade=D("4"), custo_unitario=D("5"))
        confirmar_entrada(entrada, usuario=admin)
        entrada.refresh_from_db()
        assert entrada.status == Entrada.Status.CONFIRMADA
        assert entrada.confirmada_por == admin
        assert entrada.valor_total == D("40.00")
        assert _recarregar(p1).estoque_atual == 10 and _recarregar(p2).estoque_atual == 4
        assert entrada.movimentos.filter(tipo=Tipo.ENTRADA_COMPRA).count() == 2

    def test_confirmada_nao_muda_mais(self, admin):
        entrada = self._entrada(admin)
        item = adicionar_item(entrada, ProdutoFactory(), 1)
        confirmar_entrada(entrada, usuario=admin)
        entrada.refresh_from_db()
        with pytest.raises(ErroEstoque):
            confirmar_entrada(entrada, usuario=admin)
        with pytest.raises(ErroEstoque):
            adicionar_item(entrada, ProdutoFactory(), 1)
        item.refresh_from_db()
        with pytest.raises(ErroEstoque):
            atualizar_item(item, quantidade=D("2"), custo_unitario=D("1"))

    def test_vazia_nao_confirma(self, admin):
        with pytest.raises(ErroEstoque, match="vazia"):
            confirmar_entrada(self._entrada(admin), usuario=admin)

    def test_validade_obrigatoria_e_gera_lote(self, admin):
        p = ProdutoFactory(controla_validade=True)
        entrada = self._entrada(admin)
        item = adicionar_item(entrada, p, 6)
        with pytest.raises(ErroEstoque, match="validade"):
            confirmar_entrada(entrada, usuario=admin)
        validade = timezone.localdate() + timedelta(days=90)
        atualizar_item(item, quantidade=D("6"), custo_unitario=D("1"), validade=validade)
        confirmar_entrada(entrada, usuario=admin)
        lote = p.lotes.get()
        assert lote.validade == validade and lote.quantidade_restante == 6

    def test_cancelar_rascunho_nao_gera_movimento(self, admin):
        entrada = self._entrada(admin)
        adicionar_item(entrada, ProdutoFactory(), 3)
        cancelar_entrada(entrada, usuario=admin, motivo="desisti")
        entrada.refresh_from_db()
        assert entrada.status == Entrada.Status.CANCELADA
        assert not MovimentoEstoque.objects.exists()

    def test_cancelar_confirmada_estorna_e_desfaz_a_media(self, admin):
        p = ProdutoFactory()
        _comprar(p, 10, D("2.00"), admin)
        entrada = self._entrada(admin)
        atualizar_item(adicionar_item(entrada, p, 1), quantidade=D("10"), custo_unitario=D("4"))
        confirmar_entrada(entrada, usuario=admin)
        assert _recarregar(p).custo_medio == D("3.0000")
        cancelar_entrada(entrada, usuario=admin, motivo="nota em dobro")
        p = _recarregar(p)
        assert p.estoque_atual == 10
        assert p.custo_medio == D("2.0000")
        estorno = entrada.movimentos.get(tipo=Tipo.ESTORNO_ENTRADA)
        assert estorno.quantidade == -10 and estorno.motivo == "nota em dobro"

    def test_cancelar_exige_motivo_e_so_uma_vez(self, admin):
        entrada = self._entrada(admin)
        with pytest.raises(ErroEstoque, match="motivo"):
            cancelar_entrada(entrada, usuario=admin, motivo="")
        cancelar_entrada(entrada, usuario=admin, motivo="x")
        with pytest.raises(ErroEstoque, match="já está cancelada"):
            cancelar_entrada(entrada, usuario=admin, motivo="x")

    def test_cancelar_baixa_o_lote_da_propria_entrada(self, admin):
        p = ProdutoFactory(controla_validade=True)
        hoje = timezone.localdate()
        _comprar(p, 5, 1, admin, validade=hoje + timedelta(days=5))
        entrada = self._entrada(admin)
        item = adicionar_item(entrada, p, 1)
        atualizar_item(
            item, quantidade=D("4"), custo_unitario=D("1"), validade=hoje + timedelta(days=60)
        )
        confirmar_entrada(entrada, usuario=admin)
        cancelar_entrada(entrada, usuario=admin, motivo="erro")
        restantes = {lote.validade: lote.quantidade_restante for lote in p.lotes.all()}
        assert restantes == {hoje + timedelta(days=5): 5, hoje + timedelta(days=60): 0}


class TestInventario:
    def test_contar_soma_e_substitui(self, admin):
        inv = Inventario.objects.create(criado_por=admin)
        p = ProdutoFactory()
        contar(inv, p, 1)
        contar(inv, p, 12)
        assert inv.itens.get().quantidade_contada == 13
        contar(inv, p, 7, somar=False)
        assert inv.itens.get().quantidade_contada == 7

    def test_produto_de_outra_categoria(self, admin):
        inv = Inventario.objects.create(categoria=CategoriaFactory(), criado_por=admin)
        with pytest.raises(ErroEstoque, match="não é da categoria"):
            contar(inv, ProdutoFactory(), 1)

    def test_confirmar_gera_as_diferencas(self, admin):
        sobra, falta, igual = ProdutoFactory(), ProdutoFactory(), ProdutoFactory()
        for p in (sobra, falta, igual):
            _comprar(p, 10, D("2"), admin)
        inv = Inventario.objects.create(criado_por=admin)
        contar(inv, sobra, 12)
        contar(inv, falta, 7)
        contar(inv, igual, 10)
        revisao = revisar_inventario(inv)
        assert len(revisao.com_diferenca) == 2
        assert revisao.impacto_contados == D("-2.00")  # +2x2 - 3x2
        confirmar_inventario(inv, usuario=admin)
        assert _recarregar(sobra).estoque_atual == 12
        assert _recarregar(falta).estoque_atual == 7
        assert not igual.movimentos.filter(tipo=Tipo.INVENTARIO).exists()
        item = inv.itens.get(produto=falta)
        assert item.quantidade_sistema == 10 and item.diferenca == -3
        inv.refresh_from_db()
        assert inv.status == Inventario.Status.CONFIRMADO
        with pytest.raises(ErroEstoque):
            contar(inv, sobra, 1)

    def test_zerar_nao_contados(self, admin):
        categoria = CategoriaFactory()
        contado = ProdutoFactory(categoria=categoria)
        esquecido = ProdutoFactory(categoria=categoria)
        de_fora = ProdutoFactory()
        for p in (contado, esquecido, de_fora):
            _comprar(p, 5, 1, admin)
        inv = Inventario.objects.create(categoria=categoria, criado_por=admin)
        contar(inv, contado, 5)
        confirmar_inventario(inv, usuario=admin, zerar_nao_contados=True)
        assert _recarregar(esquecido).estoque_atual == 0
        assert _recarregar(de_fora).estoque_atual == 5

    def test_sem_contagem_nao_confirma(self, admin):
        inv = Inventario.objects.create(criado_por=admin)
        with pytest.raises(ErroEstoque, match="Nenhum produto"):
            confirmar_inventario(inv, usuario=admin)

    def test_cancelar(self, admin):
        inv = Inventario.objects.create(criado_por=admin)
        cancelar_inventario(inv)
        assert inv.status == Inventario.Status.CANCELADO
        with pytest.raises(ErroEstoque):
            cancelar_inventario(inv)


class TestAlertas:
    def test_classifica(self, admin):
        hoje = timezone.localdate()
        abaixo = ProdutoFactory(estoque_minimo=5)
        _comprar(abaixo, 3, 1, admin)
        negativo = ProdutoFactory()
        registrar_ajuste(negativo, Tipo.AJUSTE_NEGATIVO, 1, usuario=admin, motivo="x")
        vencendo = ProdutoFactory(controla_validade=True)
        _comprar(vencendo, 2, 1, admin, validade=hoje + timedelta(days=10))
        _comprar(vencendo, 2, 1, admin, validade=hoje + timedelta(days=200))
        ok = ProdutoFactory(estoque_minimo=1)
        _comprar(ok, 9, 1, admin)

        a = alertas()
        assert a.abaixo_minimo == [abaixo]
        assert a.negativos == [negativo]
        assert [lote.produto for lote in a.vencendo] == [vencendo]
        assert a.total == 3

    def test_parados(self, admin):
        parado = ProdutoFactory()
        _comprar(parado, 3, 1, admin)
        MovimentoEstoque.objects.filter(produto=parado).update(
            criado_em=timezone.now() - timedelta(days=90)
        )
        Produto.objects.filter(pk=parado.pk).update(criado_em=timezone.now() - timedelta(days=90))
        recente = ProdutoFactory()
        _comprar(recente, 3, 1, admin)
        assert alertas().parados == [parado]

    def test_badge_em_cache_e_invalidado_pelo_movimento(self, admin):
        p = ProdutoFactory()
        assert total_alertas() == 0
        registrar_ajuste(p, Tipo.AJUSTE_NEGATIVO, 1, usuario=admin, motivo="x")
        assert total_alertas() == 1


class TestConferencia:
    def test_estoque_sempre_bate_com_os_movimentos(self, admin):
        """Sequência aleatória de operações: estoque_atual = soma dos movimentos, sempre."""
        rng = random.Random(42)
        produtos = [ProdutoFactory(controla_validade=i % 2 == 0) for i in range(4)]
        for _ in range(60):
            p = rng.choice(produtos)
            acao = rng.random()
            if acao < 0.4:
                validade = timezone.localdate() + timedelta(days=rng.randint(1, 60))
                _comprar(
                    p, rng.randint(1, 20), D(rng.randint(50, 900)) / 100, admin, validade=validade
                )
            elif acao < 0.8:
                tipo = rng.choice([Tipo.PERDA_AVARIA, Tipo.CONSUMO_INTERNO, Tipo.AJUSTE_NEGATIVO])
                registrar_ajuste(p, tipo, rng.randint(1, 8), usuario=admin, motivo="aleatório")
            else:
                inv = Inventario.objects.create(criado_por=admin)
                contar(inv, p, rng.randint(0, 15))
                confirmar_inventario(inv, usuario=admin)
        for p in produtos:
            assert _recarregar(p).estoque_atual == _soma_movimentos(p)
        assert verificar_estoque() == []

    def test_detecta_divergencia(self, admin):
        p = ProdutoFactory()
        _comprar(p, 5, 1, admin)
        Produto.objects.filter(pk=p.pk).update(estoque_atual=7)
        divergencias = verificar_estoque()
        assert [(d.produto, d.estoque_atual, d.soma_movimentos) for d in divergencias] == [
            (p, 7, 5)
        ]

    def test_comando(self, admin, capsys):
        p = ProdutoFactory()
        _comprar(p, 5, 1, admin)
        call_command("verificar_estoque")
        assert "confere" in capsys.readouterr().out
        Produto.objects.filter(pk=p.pk).update(estoque_atual=1)
        with pytest.raises(CommandError):
            call_command("verificar_estoque")


class TestEmbalagemNaEntrada:
    def test_fardo_lanca_as_unidades(self, admin):
        from apps.catalogo.services import interpretar_leitura

        p = ProdutoFactory()
        ProdutoEmbalagem.objects.create(produto=p, codigo_barras=ean13(999), quantidade=12)
        leitura = interpretar_leitura(f"2*{ean13(999)}")
        assert leitura.produto == p and leitura.quantidade == 24
        item = adicionar_item(Entrada.objects.create(), p, leitura.quantidade)
        assert item.quantidade == 24
