from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.utils import timezone

from apps.core.models import Configuracao
from apps.core.tests.factories import OperadorFactory
from apps.financeiro.models import CaixaSessao, FormaPagamento, MovimentoCaixa, TaxaCartao
from apps.financeiro.services import (
    ErroCaixa,
    abrir_caixa,
    caixa_aberto_de,
    encerrar_taxa,
    fechar_caixa,
    registrar_movimento_caixa,
    resumo_caixa,
    simular,
    taxa_vigente,
)

pytestmark = pytest.mark.django_db
Tipo = MovimentoCaixa.Tipo
HOJE = timezone.localdate


def forma(tipo):
    return FormaPagamento.objects.get(tipo=tipo)


@pytest.fixture
def credito():
    return forma("credito")


@pytest.fixture
def debito():
    return forma("debito")


def taxa(forma_, pct, **extra):
    return TaxaCartao.objects.create(forma=forma_, percentual=D(pct), **extra)


# ---------------------------------------------------------------- seeds


def test_formas_iniciais():
    nomes = list(FormaPagamento.objects.values_list("nome", "ativa"))
    assert nomes == [
        ("Dinheiro", True),
        ("Pix", True),
        ("Débito", True),
        ("Crédito", True),
        ("Fiado", False),
    ]
    dinheiro = forma("dinheiro")
    assert dinheiro.gera_troco and dinheiro.entra_no_caixa_fisico
    assert forma("credito").parcelas_max == 12
    assert not TaxaCartao.objects.exists()


def test_save_limpa_flags_que_nao_sao_de_dinheiro():
    pix = FormaPagamento.objects.create(
        nome="Pix 2", tipo="pix", gera_troco=True, entra_no_caixa_fisico=True, parcelas_max=5
    )
    assert (pix.gera_troco, pix.entra_no_caixa_fisico, pix.parcelas_max) == (False, False, 1)


# ---------------------------------------------------------------- taxas


class TestTaxaVigente:
    def test_sem_taxa(self, credito):
        assert taxa_vigente(credito) is None

    def test_por_faixa_de_parcelas(self, credito):
        a_vista = taxa(credito, "3.00")
        parcelado = taxa(credito, "5.00", parcelas_de=2, parcelas_ate=6)
        assert taxa_vigente(credito) == a_vista
        assert taxa_vigente(credito, parcelas=4) == parcelado
        assert taxa_vigente(credito, parcelas=7) is None

    def test_bandeira_especifica_ganha_de_todas(self, credito):
        todas = taxa(credito, "3.00")
        visa = taxa(credito, "2.50", bandeira="visa")
        assert taxa_vigente(credito, bandeira="visa") == visa
        assert taxa_vigente(credito, bandeira="elo") == todas
        assert taxa_vigente(credito) == todas

    def test_maquininha(self, debito):
        geral = taxa(debito, "1.50")
        stone = taxa(debito, "1.10", maquininha="Stone")
        assert taxa_vigente(debito, maquininha="Stone") == stone
        assert taxa_vigente(debito, maquininha="Outra") == geral

    def test_vigencia(self, debito):
        antiga = taxa(debito, "2.00", vigencia_inicio=HOJE() - timedelta(days=60))
        nova = taxa(debito, "1.80", vigencia_inicio=HOJE() - timedelta(days=5))
        taxa(debito, "1.00", vigencia_inicio=HOJE() + timedelta(days=5))
        assert taxa_vigente(debito) == nova
        assert taxa_vigente(debito, data=HOJE() - timedelta(days=10)) == antiga
        encerrar_taxa(nova)
        assert taxa_vigente(debito) == antiga

    def test_forma_errada_nao_mistura(self, credito, debito):
        taxa(credito, "3.00")
        assert taxa_vigente(debito) is None


class TestSimular:
    def test_credito_parcelado(self, credito):
        taxa(credito, "4.99", parcelas_de=2, parcelas_ate=12, prazo_recebimento_dias=30)
        sim = simular(D("100"), credito, parcelas=3)
        assert (sim.taxa_valor, sim.liquido) == (D("4.99"), D("95.01"))
        assert sim.recebimento == HOJE() + timedelta(days=30)
        assert sim.taxa_percentual_efetiva == D("4.99")

    def test_tarifa_fixa_e_arredondamento(self, debito):
        taxa(debito, "1.99", tarifa_fixa=D("0.10"))
        sim = simular(D("33.33"), debito)
        assert sim.taxa_valor == D("0.76")  # 0.663 + 0.10 = 0.763
        assert sim.liquido == D("32.57")

    def test_taxa_nunca_passa_do_valor(self, debito):
        taxa(debito, "0", tarifa_fixa=D("5.00"))
        sim = simular(D("2.00"), debito)
        assert (sim.taxa_valor, sim.liquido) == (D("2.00"), D("0.00"))

    def test_sem_taxa_entra_cheio_hoje(self, credito):
        sim = simular(D("50"), credito)
        assert (sim.taxa, sim.liquido, sim.recebimento) == (None, D("50.00"), HOJE())


# ---------------------------------------------------------------- caixa


@pytest.fixture
def sessao(operador):
    return abrir_caixa(operador, valor_abertura=D("100"))


class TestAbrir:
    def test_abre(self, operador):
        sessao = abrir_caixa(operador, valor_abertura=D("50"))
        assert sessao.aberto and sessao.valor_abertura == D("50.00")
        assert caixa_aberto_de(operador) == sessao

    def test_um_por_operador(self, sessao, operador):
        with pytest.raises(ErroCaixa, match="já tem um caixa"):
            abrir_caixa(operador, valor_abertura=0)
        assert abrir_caixa(OperadorFactory(), valor_abertura=0).aberto

    def test_valor_negativo(self, operador):
        with pytest.raises(ErroCaixa, match="negativo"):
            abrir_caixa(operador, valor_abertura=D("-1"))


class TestMovimentos:
    def test_esperado_em_dinheiro(self, sessao, operador):
        registrar_movimento_caixa(sessao, Tipo.SUPRIMENTO, D("50"), usuario=operador)
        registrar_movimento_caixa(sessao, Tipo.SANGRIA, D("80"), usuario=operador)
        registrar_movimento_caixa(
            sessao, Tipo.DESPESA, D("12.50"), usuario=operador, descricao="Gás"
        )
        resumo = resumo_caixa(sessao)
        assert resumo.dinheiro_esperado == D("57.50")  # 100 + 50 - 80 - 12,50
        assert resumo.total_esperado == D("57.50")
        assert [linha.forma.nome for linha in resumo.linhas] == [
            "Dinheiro",
            "Pix",
            "Débito",
            "Crédito",
        ]

    def test_recebimento_de_fiado_no_pix_nao_vai_para_gaveta(self, sessao, operador):
        pix = forma("pix")
        registrar_movimento_caixa(
            sessao, Tipo.RECEBIMENTO_FIADO, D("30"), usuario=operador, forma=pix
        )
        resumo = resumo_caixa(sessao)
        assert resumo.dinheiro_esperado == D("100")
        assert next(li for li in resumo.linhas if li.forma == pix).esperado == D("30")

    def test_suprimento_sempre_em_dinheiro(self, sessao, operador):
        mov = registrar_movimento_caixa(
            sessao, Tipo.SUPRIMENTO, D("10"), usuario=operador, forma=forma("pix")
        )
        assert mov.forma.tipo == "dinheiro"

    def test_despesa_exige_descricao(self, sessao, operador):
        with pytest.raises(ErroCaixa, match="despesa"):
            registrar_movimento_caixa(sessao, Tipo.DESPESA, D("5"), usuario=operador)

    def test_sangria_maior_que_a_gaveta(self, sessao, operador):
        with pytest.raises(ErroCaixa, match="gaveta"):
            registrar_movimento_caixa(sessao, Tipo.SANGRIA, D("100.01"), usuario=operador)
        assert registrar_movimento_caixa(sessao, Tipo.SANGRIA, D("100"), usuario=operador)

    @pytest.mark.parametrize("valor", [D("0"), D("-5"), None])
    def test_valor_invalido(self, sessao, operador, valor):
        with pytest.raises(ErroCaixa, match="maior que zero"):
            registrar_movimento_caixa(sessao, Tipo.SUPRIMENTO, valor, usuario=operador)

    def test_caixa_fechado_nao_movimenta(self, sessao, operador):
        fechar_caixa(sessao, usuario=operador, informados={forma("dinheiro").pk: D("100")})
        with pytest.raises(ErroCaixa, match="fechado"):
            registrar_movimento_caixa(sessao, Tipo.SUPRIMENTO, D("1"), usuario=operador)


class TestFechar:
    def informados(self, dinheiro, pix=D("0")):
        return {forma("dinheiro").pk: dinheiro, forma("pix").pk: pix}

    def test_bateu(self, sessao, operador):
        fechado = fechar_caixa(sessao, usuario=operador, informados=self.informados(D("100")))
        assert fechado.status == CaixaSessao.Status.FECHADO
        assert (fechado.total_esperado, fechado.total_informado, fechado.diferenca) == (
            D("100"),
            D("100"),
            D("0"),
        )
        assert fechado.fechado_por == operador and fechado.fechado_em
        assert fechado.conferencias.count() == 4  # fiado (inativo) fica de fora
        assert caixa_aberto_de(operador) is None

    def test_diferenca_dentro_da_tolerancia(self, sessao, operador):
        fechado = fechar_caixa(sessao, usuario=operador, informados=self.informados(D("95")))
        assert fechado.diferenca == D("-5")

    def test_diferenca_acima_exige_observacao(self, sessao, operador):
        with pytest.raises(ErroCaixa, match=r"R\$ 5,00"):
            fechar_caixa(sessao, usuario=operador, informados=self.informados(D("94.99")))
        sessao.refresh_from_db()
        assert sessao.aberto and not sessao.conferencias.exists()
        fechado = fechar_caixa(
            sessao,
            usuario=operador,
            informados=self.informados(D("94.99")),
            observacao="Troco errado",
        )
        assert fechado.diferenca == D("-5.01")
        assert fechado.observacao == "Troco errado"

    def test_tolerancia_configuravel(self, sessao, operador):
        config = Configuracao.carregar()
        config.tolerancia_diferenca_caixa = D("0")
        config.save()
        with pytest.raises(ErroCaixa):
            fechar_caixa(sessao, usuario=operador, informados=self.informados(D("100.01")))

    def test_sobra_em_uma_forma_e_falta_em_outra_somam(self, sessao, operador):
        fechado = fechar_caixa(
            sessao, usuario=operador, informados=self.informados(D("90"), pix=D("10"))
        )
        assert fechado.diferenca == D("0")
        difs = dict(fechado.conferencias.values_list("forma__tipo", "diferenca"))
        assert difs["dinheiro"] == D("-10") and difs["pix"] == D("10")

    def test_admin_fecha_caixa_de_outro(self, sessao, admin):
        fechado = fechar_caixa(sessao, usuario=admin, informados=self.informados(D("100")))
        assert fechado.fechado_por == admin

    def test_outro_operador_nao_fecha(self, sessao):
        with pytest.raises(ErroCaixa, match="Só quem abriu"):
            fechar_caixa(sessao, usuario=OperadorFactory(), informados={})

    def test_nao_fecha_duas_vezes(self, sessao, operador):
        fechar_caixa(sessao, usuario=operador, informados=self.informados(D("100")))
        with pytest.raises(ErroCaixa, match="já foi fechado"):
            fechar_caixa(sessao, usuario=operador, informados=self.informados(D("100")))

    def test_valor_negativo(self, sessao, operador):
        with pytest.raises(ErroCaixa, match="negativo"):
            fechar_caixa(sessao, usuario=operador, informados=self.informados(D("-1")))
