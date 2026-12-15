from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.catalogo.models import Produto
from apps.catalogo.tests.factories import ProdutoFactory
from apps.clientes.tests.factories import ClienteFactory
from apps.core.models import Configuracao
from apps.core.periodo import Periodo
from apps.estoque.models import Entrada, MovimentoEstoque
from apps.estoque.services import registrar_movimento
from apps.financeiro.models import CategoriaDespesa, Despesa, FormaPagamento, TaxaCartao
from apps.financeiro.services import abrir_caixa, fluxo_de_caixa, resumo_caixa
from apps.relatorios.exportar import celula
from apps.relatorios.services import (
    dre,
    relatorio_clientes,
    relatorio_estoque,
    relatorio_financeiro,
    relatorio_produtos,
    relatorio_vendas,
)
from apps.relatorios.services.clientes import segmentar
from apps.relatorios.services.comum import percentual, variacao
from apps.relatorios.services.estoque import cobertura
from apps.relatorios.services.financeiro import evolucao_mensal, periodo_do_mes
from apps.relatorios.services.produtos import produtos_parados
from apps.relatorios.services.projecoes import (
    ponto_de_equilibrio,
    previsao_do_mes,
    sugestao_de_compra,
    texto_whatsapp,
)
from apps.vendas.models import Venda
from apps.vendas.services import ItemPedido, PagamentoPedido, cancelar_venda, finalizar_venda

pytestmark = pytest.mark.django_db
Tipo = MovimentoEstoque.Tipo


def hoje():
    return timezone.localdate()


def forma(tipo):
    return FormaPagamento.objects.get(tipo=tipo)


def produto_com_estoque(admin, preco="10.00", custo="6", qtd="100", **extra):
    produto = ProdutoFactory(preco_venda=D(preco), **extra)
    registrar_movimento(
        produto, Tipo.ENTRADA_COMPRA, D(qtd), usuario=admin, custo_unitario=D(custo)
    )
    produto.refresh_from_db()
    return produto


def vender(sessao, itens, pagamentos, *, desconto="0", cliente=None, dias_atras=0):
    venda = finalizar_venda(
        sessao=sessao,
        usuario=sessao.operador,
        itens=[ItemPedido(produto.pk, D(str(qtd))) for produto, qtd in itens],
        pagamentos=[PagamentoPedido(f.pk, D(valor)) for f, valor in pagamentos],
        desconto=D(desconto),
        cliente_id=cliente.pk if cliente else None,
    ).venda
    if dias_atras:
        quando = venda.finalizada_em - timedelta(days=dias_atras)
        Venda.objects.filter(pk=venda.pk).update(finalizada_em=quando)
        venda.refresh_from_db()
    return venda


@pytest.fixture
def sessao(operador):
    return abrir_caixa(operador, valor_abertura=D("50"))


# ------------------------------------------------------------------- consistência


def test_vendas_caixa_dre_e_fluxo_batem(admin, sessao):
    """O critério de pronto da Fase 7: os totais batem entre si num mesmo período."""
    debito = forma("debito")
    TaxaCartao.objects.create(forma=debito, percentual=D("2"), criado_por=admin)
    produto = produto_com_estoque(admin)
    vender(sessao, [(produto, 3)], [(forma("dinheiro"), "50")])  # troco 20
    vender(sessao, [(produto, 2)], [(debito, "20")])  # taxa 0,40
    cancelada = vender(sessao, [(produto, 1)], [(forma("dinheiro"), "10")])
    cancelar_venda(cancelada, usuario=admin, motivo="teste")
    vender(sessao, [(produto, 2)], [(forma("pix"), "19.50")], desconto="0.50")
    registrar_movimento(produto, Tipo.PERDA_AVARIA, D("-1"), usuario=admin, motivo="caiu")

    energia = CategoriaDespesa.objects.get(nome="Energia")
    fornecedores = CategoriaDespesa.objects.get(nome="Fornecedores")
    Despesa.objects.create(descricao="Luz", categoria=energia, valor=D("30"), criado_por=admin)
    Despesa.objects.create(
        descricao="Cancelada",
        categoria=energia,
        valor=D("99"),
        cancelada_em=timezone.now(),
        criado_por=admin,
    )
    Despesa.objects.create(
        descricao="Compra de mercadoria",
        categoria=fornecedores,
        valor=D("600"),
        entrada=Entrada.objects.create(criado_por=admin),
        criado_por=admin,
    )

    periodo = Periodo(hoje(), hoje())
    vendas = relatorio_vendas(periodo)
    resultado = dre(periodo)
    caixa = resumo_caixa(sessao)
    vendido_no_caixa = sum((linha.vendas - linha.troco for linha in caixa.linhas), D("0"))

    assert vendas.resumo.bruto == resultado.receita_bruta == vendido_no_caixa == D("69.50")
    assert vendas.resumo.taxas == resultado.taxas == D("0.40")
    assert resultado.receita_liquida == fluxo_de_caixa(hoje(), hoje()).entradas == D("69.10")
    assert (vendas.resumo.n_vendas, vendas.resumo.n_canceladas) == (3, 1)
    assert resultado.cmv == D("42.00")  # 7 unidades vendidas a R$ 6,00
    assert resultado.perdas == D("6.00")
    assert resultado.total_despesas == D("30.00")  # sem a cancelada e sem a mercadoria
    assert resultado.resultado == D("-8.90")
    assert sum((f.valor for f in vendas.formas), D("0")) == D("69.50")
    assert relatorio_produtos(periodo).faturamento == D("70.00")  # desconto no total fica fora
    assert relatorio_estoque(periodo).perdas == D("6.00")


def test_relatorios_vazios_nao_quebram(db):
    periodo = Periodo(hoje(), hoje())
    assert relatorio_vendas(periodo).resumo.ticket_medio == 0
    assert relatorio_produtos(periodo).margem is None
    assert relatorio_financeiro(periodo).dre.resultado == 0
    assert relatorio_estoque(periodo).giro is None
    assert relatorio_clientes(periodo).pct_identificadas is None
    assert not previsao_do_mes().disponivel


# ------------------------------------------------------------------------ vendas


def test_mapa_de_calor_e_variacao(admin, sessao):
    produto = produto_com_estoque(admin)
    vender(sessao, [(produto, 1)], [(forma("dinheiro"), "10")])
    vender(sessao, [(produto, 2)], [(forma("dinheiro"), "20")], dias_atras=1)
    r = relatorio_vendas(Periodo(hoje(), hoje()))
    agora = timezone.localtime()
    dia = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"][agora.weekday()]
    assert r.calor.pico == (dia, agora.hour) and r.calor.maximo == 1
    assert r.variacoes["bruto"] == D("-50.0")  # 10 hoje x 20 ontem


def test_helpers():
    assert percentual(1, 3) == D("33.3") and percentual(1, 0) is None
    assert variacao(150, 100) == D("50.0") and variacao(5, 0) is None


# ---------------------------------------------------------------------- produtos


def test_curva_abc(admin, sessao):
    produtos = [produto_com_estoque(admin, preco="1.00", custo="0.5", qtd="1000") for _ in range(4)]
    dinheiro = forma("dinheiro")
    for produto, qtd in zip(produtos, (70, 15, 10, 5), strict=True):
        vender(sessao, [(produto, qtd)], [(dinheiro, str(qtd))])
    linhas = relatorio_produtos(Periodo(hoje(), hoje())).linhas
    # Quem cruza os 80% ainda é A (o 2º: 70% antes dele).
    assert [linha.classe for linha in linhas] == ["A", "A", "B", "C"]
    assert linhas[0].acumulado == D("70.0") and linhas[0].margem == D("50.0")


def test_produtos_parados(admin, sessao):
    parado = produto_com_estoque(admin)
    vendido = produto_com_estoque(admin)
    Produto.objects.update(criado_em=timezone.now() - timedelta(days=90))
    vender(sessao, [(vendido, 1)], [(forma("dinheiro"), "10")])
    parados = produtos_parados(60)
    assert [item.produto for item in parados] == [parado]
    assert parados[0].valor_parado == D("600.00") and parados[0].ultima_venda is None


# ------------------------------------------------------------------------ estoque


def test_cobertura_e_sugestao_de_compra(admin, sessao):
    produto = produto_com_estoque(admin, qtd="35", estoque_minimo=D("20"))
    vender(sessao, [(produto, 30)], [(forma("dinheiro"), "300")])
    linha = cobertura()[0]
    assert (linha.media_diaria, linha.dias, linha.curta) == (D("1.00"), D("5.0"), True)
    sugestao = sugestao_de_compra([linha], dias_alvo=7)[0]
    assert sugestao.quantidade == D("15")  # mínimo 20 - estoque 5
    assert sugestao_de_compra([linha], dias_alvo=30)[0].quantidade == D("25")
    assert f"{produto.nome}: 25 UN" in texto_whatsapp(sugestao_de_compra([linha], dias_alvo=30))


# ---------------------------------------------------------------------- projeções


def test_previsao_do_mes(admin, sessao):
    produto = produto_com_estoque(admin, qtd="1000")
    for dias in range(1, 15):
        vender(sessao, [(produto, 1)], [(forma("dinheiro"), "10")], dias_atras=dias)
    previsao = previsao_do_mes()
    restantes = (previsao.mes.fim - hoje()).days
    assert previsao.disponivel and previsao.semanas_base == 2
    assert previsao.realizado == sum(
        (dia.realizado for dia in previsao.dias if dia.realizado), D("0")
    )
    assert previsao.esperado == previsao.realizado + 10 * restantes
    assert previsao.pessimista == previsao.otimista == previsao.esperado


def test_ponto_de_equilibrio(admin, sessao):
    produto = produto_com_estoque(admin)
    vender(sessao, [(produto, 10)], [(forma("dinheiro"), "100")])  # margem 40%
    Despesa.objects.create(
        descricao="Aluguel",
        categoria=CategoriaDespesa.objects.get(nome="Aluguel"),
        valor=D("1000"),
        vencimento=hoje(),
        criado_por=admin,
    )
    ponto = ponto_de_equilibrio()
    assert ponto.valor == D("2500.00") and ponto.falta == D("2400.00")


# ----------------------------------------------------------------------- clientes


def test_segmentos(admin, sessao):
    produto = produto_com_estoque(admin, qtd="1000")
    dinheiro = [(forma("dinheiro"), "10")]
    novo, fiel, sumido, ocasional = ClienteFactory.create_batch(4)
    vender(sessao, [(produto, 1)], dinheiro, cliente=novo)
    for dias in (2, 10, 40, 60, 90):
        vender(sessao, [(produto, 1)], dinheiro, cliente=fiel, dias_atras=dias)
    for dias in (35, 50, 70, 100):
        vender(sessao, [(produto, 1)], dinheiro, cliente=sumido, dias_atras=dias)
    for dias in (50, 80):
        vender(sessao, [(produto, 1)], dinheiro, cliente=ocasional, dias_atras=dias)
    segmentos, sumidos = segmentar()
    contagem = {seg.chave: seg.n_clientes for seg in segmentos}
    assert contagem == {"fieis": 1, "em_risco": 1, "novos": 1, "ocasionais": 1}
    assert [s.cliente_id for s in sumidos] == [sumido.pk] and sumidos[0].dias_sem_comprar == 35

    r = relatorio_clientes(Periodo(hoje() - timedelta(days=29), hoje()))
    assert r.por_frequencia[0].cliente_id == fiel.pk  # 2 compras nos últimos 30 dias
    assert r.n_identificadas == 3 and r.pct_identificadas == D("100.0")


def test_evolucao_mensal_bate_com_a_dre(admin, sessao):
    produto = produto_com_estoque(admin)
    vender(sessao, [(produto, 4)], [(forma("dinheiro"), "40")])
    registrar_movimento(produto, Tipo.PERDA_VENCIMENTO, D("-2"), usuario=admin, motivo="x")
    Despesa.objects.create(
        descricao="Luz",
        categoria=CategoriaDespesa.objects.get(nome="Energia"),
        valor=D("55"),
        criado_por=admin,
    )
    meses = evolucao_mensal(hoje())
    assert len(meses) == 12 and meses[-1].dre.periodo.inicio == hoje().replace(day=1)
    do_mes = dre(periodo_do_mes(hoje()))
    for campo in ("receita_bruta", "taxas", "cmv", "perdas", "total_despesas", "resultado"):
        assert getattr(meses[-1].dre, campo) == getattr(do_mes, campo), campo
    assert do_mes.resultado == D("40.00") - D("24.00") - D("12.00") - D("55.00")
    assert meses[-2].dre.receita_bruta == 0


# ------------------------------------------------------------------------- export


@pytest.mark.parametrize(
    ("valor", "texto"),
    [
        (D("1234.50"), "1234,50"),
        (3, "3"),
        (None, ""),
        (True, "Sim"),
        ("=HYPERLINK()", "'=HYPERLINK()"),
        ("-5", "'-5"),
        ("Arroz", "Arroz"),
    ],
)
def test_celula_csv(valor, texto):
    assert celula(valor) == texto


# -------------------------------------------------------------------------- telas

TELAS = ["inicio", "vendas", "produtos", "financeiro", "estoque", "clientes", "projecoes"]


@pytest.mark.parametrize("nome", TELAS)
def test_so_admin(cliente_operador, nome):
    assert cliente_operador.get(reverse(f"relatorios:{nome}")).status_code == 403


@pytest.mark.parametrize("nome", TELAS)
def test_telas_abrem(cliente_admin, admin, nome):
    operador_sessao = abrir_caixa(admin, valor_abertura=D("0"))
    produto = produto_com_estoque(admin)
    vender(operador_sessao, [(produto, 2)], [(forma("dinheiro"), "20")], cliente=ClienteFactory())
    resposta = cliente_admin.get(reverse(f"relatorios:{nome}"))
    assert resposta.status_code == 200


@pytest.mark.parametrize("nome", TELAS[1:])
def test_exportar_csv(cliente_admin, admin, nome):
    sessao = abrir_caixa(admin, valor_abertura=D("0"))
    vender(sessao, [(produto_com_estoque(admin), 1)], [(forma("dinheiro"), "10")])
    resposta = cliente_admin.get(reverse(f"relatorios:{nome}"), {"exportar": "csv"})
    conteudo = resposta.content.decode("utf-8")
    assert resposta["Content-Type"].startswith("text/csv")
    assert "attachment" in resposta["Content-Disposition"]
    assert conteudo.startswith("\N{ZERO WIDTH NO-BREAK SPACE}") and ";" in conteudo


def test_filtros_das_telas(cliente_admin):
    assert (
        cliente_admin.get(reverse("relatorios:produtos"), {"dias": "30", "todos": "1"}).status_code
        == 200
    )
    assert cliente_admin.get(reverse("relatorios:projecoes"), {"alvo": "x"}).status_code == 200
    resposta = cliente_admin.get(reverse("relatorios:vendas"), {"periodo": "7d"})
    assert resposta.context["periodo"].dias == 7


def test_meta_aparece_na_previsao(cliente_admin):
    config = Configuracao.carregar()
    config.meta_diaria_vendas = D("500")
    config.save()
    assert cliente_admin.get(reverse("relatorios:projecoes")).status_code == 200
