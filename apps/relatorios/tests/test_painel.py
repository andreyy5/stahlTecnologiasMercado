from datetime import datetime, time, timedelta
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.clientes.tests.factories import ClienteFactory
from apps.core.models import Configuracao
from apps.core.periodo import Periodo
from apps.financeiro.models import CategoriaDespesa, Despesa
from apps.relatorios.services import dre, resumo_vendas
from apps.relatorios.services.painel import (
    alertas_acionaveis,
    caixas_abertos,
    contas_proximos_dias,
    dica_do_dia,
    hoje_vs_media,
    lucro_do_mes,
    mais_vendidos,
    painel,
    top_clientes,
)
from apps.vendas.models import Venda

from .test_relatorios import forma, hoje, produto_com_estoque, sessao, vender  # noqa: F401

pytestmark = pytest.mark.django_db


def mover_venda(venda, quando):
    Venda.objects.filter(pk=venda.pk).update(finalizada_em=quando)


def as_(data, hora, minuto=0):
    return timezone.make_aware(datetime.combine(data, time(hora, minuto)))


# ---------------------------------------------------------------------------- hoje


def test_hoje_compara_ate_a_mesma_hora(admin, sessao):  # noqa: F811
    produto = produto_com_estoque(admin)
    dinheiro = forma("dinheiro")
    agora = as_(hoje(), 12)
    mover_venda(vender(sessao, [(produto, 2)], [(dinheiro, "20")]), as_(hoje(), 9))
    semana_passada = hoje() - timedelta(weeks=1)
    mover_venda(vender(sessao, [(produto, 1)], [(dinheiro, "10")]), as_(semana_passada, 10))
    mover_venda(vender(sessao, [(produto, 3)], [(dinheiro, "30")]), as_(semana_passada, 15))

    resultado = hoje_vs_media(agora=agora)

    assert resultado.faturamento == D("20.00")
    assert resultado.n_vendas == 1
    assert resultado.semanas_base == 1
    assert resultado.media_ate_agora == D("10.00")  # só a venda das 10h conta
    assert resultado.media_dia_inteiro == D("40.00")
    assert resultado.variacao == D("100.0")


def test_hoje_bate_com_o_relatorio_de_vendas(admin, sessao):  # noqa: F811
    produto = produto_com_estoque(admin)
    vender(sessao, [(produto, 2)], [(forma("dinheiro"), "20")])
    vender(sessao, [(produto, 1)], [(forma("pix"), "10")])
    resumo = resumo_vendas(Periodo(hoje(), hoje()))
    resultado = hoje_vs_media()
    assert (resultado.faturamento, resultado.n_vendas) == (resumo.bruto, resumo.n_vendas)
    assert resultado.ticket_medio == resumo.ticket_medio
    assert resultado.media_ate_agora is None  # sem semana anterior


def test_meta_do_dia(admin, sessao):  # noqa: F811
    config = Configuracao.carregar()
    config.meta_diaria_vendas = D("40")
    config.save()
    produto = produto_com_estoque(admin)
    vender(sessao, [(produto, 1)], [(forma("dinheiro"), "10")])
    resultado = hoje_vs_media()
    assert resultado.meta_pct == D("25.0")
    assert resultado.falta_meta == D("30.00")
    vender(sessao, [(produto, 5)], [(forma("dinheiro"), "50")])
    resultado = hoje_vs_media()
    assert resultado.meta_barra == 100
    assert resultado.falta_meta == 0


# --------------------------------------------------------------------------- caixa


def test_caixa_admin_ve_esperado_operador_nao(admin, operador, sessao):  # noqa: F811
    produto = produto_com_estoque(admin)
    vender(sessao, [(produto, 1)], [(forma("dinheiro"), "10")])
    do_admin = caixas_abertos(admin)
    assert len(do_admin) == 1
    assert do_admin[0].dinheiro_esperado == D("60.00")  # 50 de abertura + 10
    assert do_admin[0].n_vendas == 1
    do_operador = caixas_abertos(operador)
    assert do_operador[0].dinheiro_esperado is None


# --------------------------------------------------------------------- mais vendido


def test_mais_vendidos(admin, sessao):  # noqa: F811
    agua = produto_com_estoque(admin, nome="Água 500 ml", preco="2.00")
    bala = produto_com_estoque(admin, nome="Bala", preco="0.50")
    vender(sessao, [(agua, 3)], [(forma("dinheiro"), "6")])
    vender(sessao, [(bala, 10)], [(forma("dinheiro"), "5")])
    vender(sessao, [(bala, 2)], [(forma("dinheiro"), "1")], dias_atras=31)  # fora da janela

    resultado = mais_vendidos(hoje=hoje(), admin=True)
    assert [item.nome for item in resultado.itens] == ["Bala", "Água 500 ml"]
    assert resultado.destaque.quantidade == D("10")
    assert resultado.destaque.faturamento == D("5.00")
    assert len(resultado.serie) == 30 and resultado.serie[-1] == D("10")
    assert resultado.variacao == D("400.0")  # 10 x 2 nos 30 dias anteriores
    assert mais_vendidos(hoje=hoje(), admin=False).destaque.faturamento is None


# ------------------------------------------------------------------------- clientes


def test_top_clientes(admin, sessao):  # noqa: F811
    produto = produto_com_estoque(admin)
    ana, bia = ClienteFactory(nome="Ana"), ClienteFactory(nome="Bia")
    for _ in range(3):
        vender(sessao, [(produto, 1)], [(forma("dinheiro"), "10")], cliente=ana)
    vender(sessao, [(produto, 5)], [(forma("dinheiro"), "50")], cliente=bia)
    assert [c.nome for c in top_clientes(hoje=hoje(), por="frequencia")] == ["Ana", "Bia"]
    assert [c.nome for c in top_clientes(hoje=hoje(), por="valor")] == ["Bia", "Ana"]


# ---------------------------------------------------------------------------- lucro


def test_lucro_do_mes_bate_com_a_dre(admin, sessao):  # noqa: F811
    produto = produto_com_estoque(admin, preco="10.00", custo="6")
    vender(sessao, [(produto, 3)], [(forma("dinheiro"), "30")])
    lucro = lucro_do_mes(hoje=hoje())
    mes = dre(Periodo(hoje().replace(day=1), hoje()))
    assert lucro.lucro_bruto == mes.lucro_bruto == D("12.00")
    assert lucro.margem == mes.margem_bruta == D("40.0")


# --------------------------------------------------------------- alertas e contas


def test_alertas_levam_a_tela_certa(admin):
    produto_com_estoque(admin, qtd="2", estoque_minimo=D("5"))
    negativo = produto_com_estoque(admin, qtd="1")
    negativo.estoque_atual = D("-1")
    negativo.save(update_fields=["estoque_atual"])
    categoria = CategoriaDespesa.objects.get(nome="Energia")
    Despesa.objects.create(
        descricao="Luz",
        categoria=categoria,
        valor=D("30"),
        vencimento=hoje() - timedelta(days=2),
        criado_por=admin,
    )

    do_admin = {a.chave: a for a in alertas_acionaveis(hoje=hoje(), admin=True)}
    assert set(do_admin) == {"negativos", "abaixo", "contas_vencidas"}
    assert do_admin["abaixo"].url.startswith(reverse("estoque:inicio"))
    assert "situacao=vencida" in do_admin["contas_vencidas"].url

    do_operador = {a.chave: a for a in alertas_acionaveis(hoje=hoje(), admin=False)}
    assert set(do_operador) == {"negativos", "abaixo"}
    assert do_operador["abaixo"].url.startswith(reverse("catalogo:produto_lista"))


def test_contas_proximos_dias(admin):
    categoria = CategoriaDespesa.objects.get(nome="Energia")

    def conta(dias, **extra):
        return Despesa.objects.create(
            descricao=f"Conta {dias}",
            categoria=categoria,
            valor=D("10"),
            vencimento=hoje() + timedelta(days=dias),
            criado_por=admin,
            **extra,
        )

    conta(-3)
    conta(0)
    conta(7)
    conta(8)  # fora
    conta(1, pago_em=hoje())  # paga
    conta(2, cancelada_em=timezone.now())  # cancelada
    resultado = contas_proximos_dias(hoje=hoje())
    assert [c.descricao for c in resultado.contas] == ["Conta -3", "Conta 0", "Conta 7"]
    assert (resultado.n, resultado.total, resultado.vencidas) == (3, D("30.00"), 1)


# --------------------------------------------------------------------------- dica


def test_dica_do_dia_forte(admin, sessao):  # noqa: F811
    produto = produto_com_estoque(admin, nome="Água", qtd="1000", preco="2.00")
    outro = produto_com_estoque(admin, nome="Pão", qtd="1000", preco="1.00")
    base = hoje() - timedelta(days=1)
    for dias in range(21):
        data = base - timedelta(days=dias)
        qtd = 10 if data.weekday() == 5 else 2
        mover_venda(
            vender(sessao, [(produto, qtd), (outro, 1)], [(forma("pix"), str(qtd * 2 + 1))]),
            as_(data, 10),
        )

    dica = dica_do_dia(hoje=hoje(), admin=True)
    assert dica is not None
    textos = set()
    for desvio in range(10):  # a dica gira com a data; a do dia forte está entre elas
        if d := dica_do_dia(hoje=hoje() + timedelta(days=desvio), admin=False):
            textos.add(d.texto)
    assert any("Água vende" in t and "aos sábados" in t and "na sexta" in t for t in textos)


def test_sem_historico_nao_tem_dica(db):
    assert dica_do_dia(hoje=hoje(), admin=True) is None


# ---------------------------------------------------------------------- painel/tela


def test_painel_do_operador_nao_leva_custo(admin, operador, sessao):  # noqa: F811
    produto = produto_com_estoque(admin)
    vender(sessao, [(produto, 1)], [(forma("dinheiro"), "10")])
    p = painel(operador)
    assert p.tem_vendas and not p.admin
    assert p.lucro is None and p.previsao is None and p.contas is None
    assert p.formas == [] and p.top_valor == []
    assert p.mais_vendidos.destaque.faturamento is None


def test_painel_vazio(admin):
    p = painel(admin)
    assert not p.tem_vendas
    assert p.dia.faturamento == 0


@pytest.mark.parametrize("papel", ["admin", "operador"])
def test_tela_do_painel(client, admin, operador, sessao, papel):  # noqa: F811
    produto = produto_com_estoque(admin)
    vender(sessao, [(produto, 2)], [(forma("dinheiro"), "20")])
    client.force_login(admin if papel == "admin" else operador)
    resposta = client.get(reverse("painel:inicio"))
    assert resposta.status_code == 200
    html = resposta.content.decode()
    assert "Mais vendido" in html and "Horários de pico" in html
    if papel == "admin":
        assert "Lucro bruto do mês" in html and "Contas a pagar" in html
        assert "Na gaveta" in html
    else:
        assert "Lucro bruto" not in html and "Contas a pagar" not in html
        assert "Na gaveta" not in html and "Margem" not in html


def test_tela_do_painel_sem_vendas(cliente_admin):
    resposta = cliente_admin.get(reverse("painel:inicio"))
    assert resposta.status_code == 200
    assert "O painel ganha vida com as vendas" in resposta.content.decode()
