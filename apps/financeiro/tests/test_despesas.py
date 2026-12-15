from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.catalogo.tests.factories import ProdutoFactory
from apps.estoque.models import Entrada, Fornecedor
from apps.estoque.services import adicionar_item, atualizar_item
from apps.financeiro.models import CategoriaDespesa, Despesa, FormaPagamento, MovimentoCaixa
from apps.financeiro.services import (
    ErroCaixa,
    abrir_caixa,
    cancelar_despesa,
    contas_para_hoje,
    despesa_pela_gaveta,
    fluxo_de_caixa,
    gerar_recorrentes,
    lancar_conta_da_entrada,
    pagar_despesa,
    parar_recorrencia,
    registrar_movimento_caixa,
    resumo_caixa,
)
from apps.vendas.services import ItemPedido, PagamentoPedido, cancelar_venda, finalizar_venda

pytestmark = pytest.mark.django_db
HOJE = timezone.localdate
Tipo = MovimentoCaixa.Tipo
Origem = Despesa.Origem


def categoria(nome="Energia"):
    return CategoriaDespesa.objects.get(nome=nome)


def despesa(admin, valor="100", vencimento=None, **extra):
    return Despesa.objects.create(
        descricao=extra.pop("descricao", "Conta de energia"),
        categoria=extra.pop("categoria", categoria()),
        valor=D(valor),
        vencimento=vencimento or HOJE(),
        criado_por=admin,
        **extra,
    )


def test_categorias_iniciais():
    nomes = set(CategoriaDespesa.objects.values_list("nome", flat=True))
    assert {"Aluguel", "Energia", "Fornecedores", "Outros"} <= nomes and len(nomes) == 10


class TestSituacao:
    def test_situacoes(self, admin):
        assert despesa(admin, vencimento=HOJE()).situacao == "a_vencer"
        assert despesa(admin, vencimento=HOJE() - timedelta(days=1)).situacao == "vencida"
        paga = despesa(admin, pago_em=HOJE())
        assert paga.situacao == "paga"

    def test_badge_conta_vencidas_e_de_hoje(self, admin):
        despesa(admin, vencimento=HOJE())
        despesa(admin, vencimento=HOJE() - timedelta(days=3))
        despesa(admin, vencimento=HOJE() + timedelta(days=1))
        despesa(admin, vencimento=HOJE(), pago_em=HOJE())
        assert contas_para_hoje() == 2


class TestPagar:
    def test_por_fora(self, admin):
        conta = despesa(admin)
        pix = FormaPagamento.objects.get(tipo="pix")
        pagar_despesa(conta, usuario=admin, origem=Origem.CONTA, forma=pix)
        conta.refresh_from_db()
        assert conta.paga and conta.origem == "conta" and conta.forma == pix
        assert conta.movimento_caixa is None

    def test_pela_gaveta_sai_do_caixa(self, admin):
        sessao = abrir_caixa(admin, valor_abertura=D("150"))
        conta = despesa(admin, valor="40")
        pagar_despesa(conta, usuario=admin, origem=Origem.CAIXA)
        conta.refresh_from_db()
        assert conta.movimento_caixa.tipo == Tipo.DESPESA
        assert resumo_caixa(sessao).dinheiro_esperado == D("110")

    def test_pela_gaveta_sem_caixa_aberto(self, admin):
        with pytest.raises(ErroCaixa, match="abra o seu caixa"):
            pagar_despesa(despesa(admin), usuario=admin, origem=Origem.CAIXA)

    def test_pela_gaveta_sem_dinheiro_suficiente(self, admin):
        abrir_caixa(admin, valor_abertura=D("10"))
        conta = despesa(admin, valor="40")
        with pytest.raises(ErroCaixa, match="Não há tanto dinheiro"):
            pagar_despesa(conta, usuario=admin, origem=Origem.CAIXA)
        conta.refresh_from_db()
        assert not conta.paga

    def test_nao_paga_duas_vezes_nem_no_futuro(self, admin):
        conta = despesa(admin)
        with pytest.raises(ErroCaixa, match="futuro"):
            pagar_despesa(
                conta, usuario=admin, origem=Origem.CONTA, pago_em=HOJE() + timedelta(days=1)
            )
        pagar_despesa(conta, usuario=admin, origem=Origem.CONTA)
        with pytest.raises(ErroCaixa, match="já está paga"):
            pagar_despesa(conta, usuario=admin, origem=Origem.CONTA)

    def test_despesa_da_gaveta_nasce_paga(self, operador):
        sessao = abrir_caixa(operador, valor_abertura=D("50"))
        conta = despesa_pela_gaveta(sessao, D("12.50"), usuario=operador, descricao="Gás")
        assert conta.paga and conta.categoria.nome == "Outros"
        assert conta.movimento_caixa.sessao == sessao
        assert resumo_caixa(sessao).dinheiro_esperado == D("37.50")


class TestCancelar:
    def test_exige_motivo(self, admin):
        with pytest.raises(ErroCaixa, match="motivo"):
            cancelar_despesa(despesa(admin), usuario=admin, motivo=" ")

    def test_aberta_so_cancela(self, admin):
        conta = cancelar_despesa(despesa(admin), usuario=admin, motivo="em dobro")
        assert conta.situacao == "cancelada" and conta.estorno_caixa is None

    def test_paga_pela_gaveta_volta_para_o_mesmo_caixa(self, admin):
        sessao = abrir_caixa(admin, valor_abertura=D("100"))
        conta = despesa(admin, valor="30")
        pagar_despesa(conta, usuario=admin, origem=Origem.CAIXA)
        cancelar_despesa(conta, usuario=admin, motivo="errado")
        conta.refresh_from_db()
        assert conta.estorno_caixa.sessao == sessao
        assert resumo_caixa(sessao).dinheiro_esperado == D("100")

    def test_caixa_fechado_volta_para_o_caixa_de_quem_cancela(self, admin, operador):
        sessao = abrir_caixa(operador, valor_abertura=D("100"))
        conta = despesa_pela_gaveta(sessao, D("20"), usuario=operador, descricao="Frete")
        from apps.financeiro.services import fechar_caixa

        fechar_caixa(sessao, usuario=operador, informados={}, observacao="teste")
        with pytest.raises(ErroCaixa, match="Abra o seu caixa"):
            cancelar_despesa(conta, usuario=admin, motivo="não era da loja")
        do_admin = abrir_caixa(admin, valor_abertura=D("0"))
        cancelar_despesa(conta, usuario=admin, motivo="não era da loja")
        assert resumo_caixa(do_admin).dinheiro_esperado == D("20")
        with pytest.raises(ErroCaixa, match="cancelada"):
            pagar_despesa(conta, usuario=admin, origem=Origem.CONTA)

    def test_estorno_nao_conta_como_saida(self, admin):
        sessao = abrir_caixa(admin, valor_abertura=D("0"))
        mov = registrar_movimento_caixa(sessao, Tipo.ESTORNO_DESPESA, D("5"), usuario=admin)
        assert mov.sinal == 1


class TestRecorrencia:
    def test_gera_um_por_mes_sem_duplicar(self, admin):
        modelo = despesa(admin, vencimento=date(2026, 10, 31), recorrencia="mensal")
        assert gerar_recorrentes(ate=date(2027, 1, 15)) == 3
        assert gerar_recorrentes(ate=date(2027, 1, 15)) == 0
        datas = list(modelo.repeticoes.order_by("vencimento").values_list("vencimento", flat=True))
        assert datas == [date(2026, 11, 30), date(2026, 12, 31), date(2027, 1, 31)]

    def test_mes_cancelado_ou_mudado_nao_volta(self, admin):
        modelo = despesa(admin, vencimento=date(2026, 11, 10), recorrencia="mensal")
        gerar_recorrentes(ate=date(2026, 12, 1))
        copia = modelo.repeticoes.get()
        copia.vencimento = date(2026, 12, 20)
        copia.save()
        cancelar_despesa(copia, usuario=admin, motivo="não veio")
        assert gerar_recorrentes(ate=date(2026, 12, 31)) == 0

    def test_parar(self, admin):
        modelo = despesa(admin, vencimento=date(2026, 11, 10), recorrencia="mensal")
        gerar_recorrentes(ate=date(2026, 12, 1))
        parar_recorrencia(modelo.repeticoes.get())
        assert gerar_recorrentes(ate=date(2027, 6, 1)) == 0


class TestContaDaEntrada:
    @pytest.fixture
    def entrada(self, admin):
        fornecedor = Fornecedor.objects.create(nome="Distribuidora Sol")
        entrada = Entrada.objects.create(
            fornecedor=fornecedor, numero_nota="123", data=HOJE() - timedelta(days=2)
        )
        item = adicionar_item(entrada, ProdutoFactory(), 10)
        atualizar_item(item, quantidade=D("10"), custo_unitario=D("2.5"))
        entrada.refresh_from_db()
        return entrada

    def test_ja_paga_no_dia_da_compra(self, admin, entrada):
        conta = lancar_conta_da_entrada(entrada, usuario=admin, modo="paga")
        assert conta.valor == D("25.00") and conta.pago_em == entrada.data
        assert conta.categoria.nome == "Fornecedores" and conta.origem == "conta"
        assert "Distribuidora Sol" in conta.descricao and "nota 123" in conta.descricao

    def test_a_pagar_exige_vencimento(self, admin, entrada):
        with pytest.raises(ErroCaixa):
            lancar_conta_da_entrada(entrada, usuario=admin, modo="a_pagar")
        venc = HOJE() + timedelta(days=15)
        conta = lancar_conta_da_entrada(entrada, usuario=admin, modo="a_pagar", vencimento=venc)
        assert not conta.paga and conta.vencimento == venc

    def test_nao_lancar(self, admin, entrada):
        assert lancar_conta_da_entrada(entrada, usuario=admin, modo="nao") is None

    def test_tela_confirma_ja_paga_por_padrao_e_cancela_a_pagar(self, cliente_admin, entrada):
        cliente_admin.post(reverse("estoque:entrada_confirmar", args=[entrada.pk]))
        conta = Despesa.objects.get(entrada=entrada)
        assert conta.paga

    def test_tela_a_pagar_e_cancelar_entrada(self, cliente_admin, entrada):
        venc = HOJE() + timedelta(days=10)
        cliente_admin.post(
            reverse("estoque:entrada_confirmar", args=[entrada.pk]),
            {"conta": "a_pagar", "vencimento": venc.isoformat()},
        )
        conta = Despesa.objects.get(entrada=entrada)
        assert not conta.paga and conta.vencimento == venc
        cliente_admin.post(reverse("estoque:entrada_cancelar", args=[entrada.pk]), {"motivo": "x"})
        conta.refresh_from_db()
        assert conta.cancelada

    def test_tela_a_pagar_sem_vencimento_nao_confirma(self, cliente_admin, entrada):
        cliente_admin.post(
            reverse("estoque:entrada_confirmar", args=[entrada.pk]), {"conta": "a_pagar"}
        )
        entrada.refresh_from_db()
        assert entrada.status == Entrada.Status.RASCUNHO


class TestFluxo:
    def test_entradas_saidas_e_previsto(self, admin, operador):
        hoje = HOJE()
        sessao = abrir_caixa(operador, valor_abertura=D("0"))
        produto = ProdutoFactory(preco_venda=D("10.00"))
        dinheiro = FormaPagamento.objects.get(tipo="dinheiro")
        venda = finalizar_venda(
            sessao=sessao,
            usuario=operador,
            itens=[ItemPedido(produto.pk, D("3"))],
            pagamentos=[PagamentoPedido(dinheiro.pk, D("50"))],  # troco 20
        ).venda
        cancelada = finalizar_venda(
            sessao=sessao,
            usuario=operador,
            itens=[ItemPedido(produto.pk, D("1"))],
            pagamentos=[PagamentoPedido(dinheiro.pk, D("10"))],
        ).venda
        cancelar_venda(cancelada, usuario=admin, motivo="teste")
        despesa(admin, valor="8", pago_em=hoje)
        despesa(admin, valor="5", pago_em=hoje, cancelada_em=timezone.now())
        despesa(admin, valor="40", vencimento=hoje + timedelta(days=2))
        despesa(admin, valor="7", vencimento=hoje - timedelta(days=1))  # vencida
        registrar_movimento_caixa(sessao, Tipo.SUPRIMENTO, D("100"), usuario=operador)

        fluxo = fluxo_de_caixa(hoje - timedelta(days=1), hoje + timedelta(days=5), hoje=hoje)
        assert venda.total == D("30.00")
        assert fluxo.entradas == D("30.00")  # sem troco, sem cancelada, sem suprimento
        assert fluxo.saidas == D("8")
        assert fluxo.saidas_previstas == D("40")
        assert fluxo.saldo_previsto == D("-18.00")
        assert (fluxo.vencidas_em_aberto, fluxo.n_vencidas) == (D("7"), 1)
        linha_hoje = next(linha for linha in fluxo.linhas if linha.inicio == hoje)
        assert linha_hoje.acumulado == D("22.00")

    def test_taxa_do_cartao_sai_da_entrada(self, admin, operador):
        from apps.financeiro.models import TaxaCartao

        debito = FormaPagamento.objects.get(tipo="debito")
        TaxaCartao.objects.create(forma=debito, percentual=D("2"), criado_por=admin)
        sessao = abrir_caixa(operador, valor_abertura=D("0"))
        produto = ProdutoFactory(preco_venda=D("100.00"))
        finalizar_venda(
            sessao=sessao,
            usuario=operador,
            itens=[ItemPedido(produto.pk, D("1"))],
            pagamentos=[PagamentoPedido(debito.pk, D("100"))],
        )
        fluxo = fluxo_de_caixa(HOJE(), HOJE())
        assert (fluxo.entradas, fluxo.taxas, fluxo.bruto) == (D("98.00"), D("2.00"), D("100.00"))

    @pytest.mark.parametrize(("agrupamento", "n"), [("dia", 31), ("semana", 5), ("mes", 1)])
    def test_faixas(self, agrupamento, n):
        fluxo = fluxo_de_caixa(date(2026, 12, 1), date(2026, 12, 31), agrupamento=agrupamento)
        assert len(fluxo.linhas) == n
        assert fluxo.linhas[0].inicio == date(2026, 12, 1)
        assert fluxo.linhas[-1].fim == date(2026, 12, 31)


class TestTelas:
    URLS = [
        "financeiro:despesa_lista",
        "financeiro:despesa_nova",
        "financeiro:categoria_despesa_lista",
        "financeiro:categoria_despesa_nova",
        "financeiro:fluxo",
    ]

    @pytest.mark.parametrize("nome", URLS)
    def test_so_admin(self, cliente_operador, nome):
        assert cliente_operador.get(reverse(nome)).status_code == 403

    @pytest.mark.parametrize("nome", URLS)
    def test_abrem(self, cliente_admin, nome):
        assert cliente_admin.get(reverse(nome)).status_code == 200

    def test_fluxo_variacoes(self, cliente_admin):
        url = reverse("financeiro:fluxo")
        for params in ({"agrupar": "semana"}, {"visao": "ano", "ano": "2026"}, {"mes": "x"}):
            assert cliente_admin.get(url, params).status_code == 200

    def test_criar_ja_paga_e_listar(self, cliente_admin):
        resposta = cliente_admin.post(
            reverse("financeiro:despesa_nova"),
            {
                "descricao": "Internet",
                "categoria": categoria("Internet").pk,
                "valor": "99.90",
                "vencimento": HOJE().isoformat(),
                "recorrencia": "mensal",
                "ja_paga": "on",
            },
        )
        conta = Despesa.objects.get()
        assert resposta.status_code == 302 and conta.paga and conta.recorrente
        lista = cliente_admin.get(reverse("financeiro:despesa_lista"))
        assert lista.context["resumo"]["pago"] == D("99.90")

    def test_pagar_e_cancelar_pela_tela(self, cliente_admin, admin):
        conta = despesa(admin)
        lista = reverse("financeiro:despesa_lista") + "?situacao=a_vencer"
        resposta = cliente_admin.post(
            reverse("financeiro:despesa_pagar", args=[conta.pk]),
            {"origem": "conta", "pago_em": HOJE().isoformat(), "proxima": lista},
        )
        assert resposta["Location"] == lista
        conta.refresh_from_db()
        assert conta.paga
        cliente_admin.post(
            reverse("financeiro:despesa_cancelar", args=[conta.pk]), {"motivo": "errada"}
        )
        conta.refresh_from_db()
        assert conta.cancelada
        detalhe = cliente_admin.get(reverse("financeiro:despesa_detalhe", args=[conta.pk]))
        assert detalhe.status_code == 200

    def test_proxima_externa_e_ignorada(self, cliente_admin, admin):
        conta = despesa(admin)
        resposta = cliente_admin.post(
            reverse("financeiro:despesa_pagar", args=[conta.pk]),
            {"origem": "conta", "proxima": "https://exemplo.com/"},
        )
        assert resposta["Location"] == reverse("financeiro:despesa_detalhe", args=[conta.pk])

    def test_despesa_do_caixa_vai_para_as_despesas(self, cliente_operador, operador):
        sessao = abrir_caixa(operador, valor_abertura=D("50"))
        cliente_operador.post(
            reverse("financeiro:caixa_movimento", args=[sessao.pk]),
            {
                "tipo": "despesa",
                "valor": "15.00",
                "descricao": "Gás",
                "categoria": categoria("Manutenção").pk,
            },
        )
        conta = Despesa.objects.get()
        assert conta.categoria.nome == "Manutenção" and conta.paga
        assert conta.movimento_caixa.sessao == sessao

    def test_badge_no_menu(self, cliente_admin, admin):
        despesa(admin, vencimento=HOJE() - timedelta(days=1))
        html = cliente_admin.get(reverse("financeiro:despesa_lista")).content.decode()
        assert "1 conta vencida" in html


def test_comando_gerar_recorrentes(admin):
    from io import StringIO

    from django.core.management import call_command

    despesa(admin, vencimento=HOJE() - timedelta(days=40), recorrencia="mensal")
    saida = StringIO()
    call_command("gerar_recorrentes", stdout=saida)
    assert "gerada" in saida.getvalue() and Despesa.objects.count() > 1
