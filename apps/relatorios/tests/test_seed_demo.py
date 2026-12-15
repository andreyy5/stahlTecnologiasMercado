from datetime import timedelta
from decimal import Decimal as D
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.urls import reverse
from django.utils import timezone

from apps.core.periodo import Periodo
from apps.estoque.services import verificar_estoque
from apps.financeiro.models import CaixaSessao
from apps.financeiro.services import fluxo_de_caixa, resumo_caixa
from apps.relatorios.services import dre, relatorio_vendas
from apps.vendas.models import Venda

pytestmark = pytest.mark.django_db


@pytest.fixture
def demo(db):
    saida = StringIO()
    call_command(
        "seed_demo", "--meses=1", "--vendas-por-dia=6", "--produtos=40", "--forcar", stdout=saida
    )
    return saida.getvalue()


def test_gera_dados_que_batem(demo, admin):
    assert "Pronto:" in demo and Venda.objects.count() > 100
    assert verificar_estoque() == []
    assert CaixaSessao.objects.filter(status=CaixaSessao.Status.ABERTO).count() == 1

    hoje = timezone.localdate()
    periodo = Periodo(hoje - timedelta(days=20), hoje - timedelta(days=1))
    vendas = relatorio_vendas(periodo)
    resultado = dre(periodo)
    assert vendas.resumo.bruto == resultado.receita_bruta > 0
    assert resultado.receita_liquida == fluxo_de_caixa(periodo.inicio, periodo.fim).entradas
    assert resultado.cmv > 0 and resultado.total_despesas > 0

    # Caixa: a conferência gravada bate com o esperado calculado pelo serviço.
    sessao = CaixaSessao.objects.filter(status=CaixaSessao.Status.FECHADO).first()
    esperado = {li.forma.pk: li.esperado for li in resumo_caixa(sessao).linhas}
    for conferencia in sessao.conferencias.all():
        assert conferencia.esperado == esperado.get(conferencia.forma_id, D("0"))


def test_nao_roda_em_banco_com_vendas(demo):
    with pytest.raises(CommandError, match="já tem vendas"):
        call_command("seed_demo", "--forcar", stdout=StringIO())


def test_telas_com_dados_demo(demo, cliente_admin):
    for nome in ("vendas", "produtos", "financeiro", "estoque", "clientes", "projecoes"):
        assert cliente_admin.get(reverse(f"relatorios:{nome}")).status_code == 200


def test_exige_debug_ou_forcar(db):
    with pytest.raises(CommandError, match="DEBUG"):
        call_command("seed_demo", stdout=StringIO())
