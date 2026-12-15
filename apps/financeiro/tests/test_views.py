from decimal import Decimal as D

import pytest
from django.urls import reverse

from apps.core.tests.factories import OperadorFactory
from apps.financeiro.models import CaixaSessao, FormaPagamento, MovimentoCaixa, TaxaCartao
from apps.financeiro.services import abrir_caixa, fechar_caixa

pytestmark = pytest.mark.django_db
HTMX = {"HTTP_HX_REQUEST": "true"}


def forma(tipo):
    return FormaPagamento.objects.get(tipo=tipo)


@pytest.fixture
def sessao(operador):
    return abrir_caixa(operador, valor_abertura=D("100"))


def campos_fechar(dinheiro="100.00", **extra):
    dados = {f"forma_{f.pk}": "0" for f in FormaPagamento.objects.filter(ativa=True)}
    dados[f"forma_{forma('dinheiro').pk}"] = dinheiro
    return {**dados, **extra}


ADMIN = [
    "financeiro:inicio",
    "financeiro:forma_lista",
    "financeiro:forma_nova",
    "financeiro:taxa_lista",
    "financeiro:taxa_nova",
]


@pytest.mark.parametrize("nome_url", ADMIN)
def test_cadastros_so_para_admin(cliente_operador, nome_url):
    assert cliente_operador.get(reverse(nome_url)).status_code == 403


@pytest.mark.parametrize("nome_url", ADMIN)
def test_cadastros_abrem_para_admin(cliente_admin, nome_url):
    assert cliente_admin.get(reverse(nome_url)).status_code == 200


def test_anonimo_vai_para_login(client):
    resposta = client.get(reverse("financeiro:caixa"))
    assert resposta.status_code == 302 and "/entrar/" in resposta["Location"]


class TestMeuCaixa:
    def test_sem_caixa_mostra_abrir(self, cliente_operador):
        resposta = cliente_operador.get(reverse("financeiro:caixa"))
        assert resposta.status_code == 200
        assert "Abrir caixa" in resposta.text
        assert "Caixa fechado" in resposta.text  # status no topo

    def test_abrir(self, cliente_operador, operador):
        resposta = cliente_operador.post(
            reverse("financeiro:caixa_abrir"), {"valor_abertura": "150.00"}
        )
        assert resposta.status_code == 302
        sessao = CaixaSessao.objects.get(operador=operador)
        assert sessao.valor_abertura == D("150")
        pagina = cliente_operador.get(reverse("financeiro:caixa")).text
        assert f"Caixa nº {sessao.pk} aberto" in pagina
        assert "Caixa aberto" in pagina  # status no topo

    def test_operador_nao_ve_o_esperado(self, cliente_operador, sessao):
        pagina = cliente_operador.get(reverse("financeiro:caixa")).text
        assert "Esperado agora" not in pagina
        pagina = cliente_operador.get(reverse("financeiro:caixa_fechar", args=[sessao.pk])).text
        assert "Esperado agora" not in pagina

    def test_admin_ve_o_esperado(self, cliente_admin, admin):
        abrir_caixa(admin, valor_abertura=D("80"))
        pagina = cliente_admin.get(reverse("financeiro:caixa")).text
        assert "Esperado agora" in pagina and "R$\xa080,00" in pagina


class TestMovimento:
    def url(self, sessao):
        return reverse("financeiro:caixa_movimento", args=[sessao.pk])

    def test_sangria(self, cliente_operador, sessao):
        cliente_operador.post(self.url(sessao), {"tipo": "sangria", "valor": "40.00"})
        mov = MovimentoCaixa.objects.get()
        assert (mov.tipo, mov.valor) == ("sangria", D("40"))

    def test_erro_vira_mensagem(self, cliente_operador, sessao):
        resposta = cliente_operador.post(
            self.url(sessao), {"tipo": "despesa", "valor": "5.00"}, follow=True
        )
        assert "Diga com o que foi a despesa" in resposta.text
        assert not MovimentoCaixa.objects.exists()

    def test_outro_operador_nao_mexe(self, client, sessao):
        client.force_login(OperadorFactory())
        resposta = client.post(self.url(sessao), {"tipo": "suprimento", "valor": "5.00"})
        assert resposta.status_code == 403


class TestFechar:
    def url(self, sessao):
        return reverse("financeiro:caixa_fechar", args=[sessao.pk])

    def test_fecha_e_vai_para_o_relatorio(self, cliente_operador, sessao):
        resposta = cliente_operador.post(self.url(sessao), campos_fechar())
        assert resposta["Location"] == reverse("financeiro:caixa_detalhe", args=[sessao.pk])
        sessao.refresh_from_db()
        assert not sessao.aberto and sessao.diferenca == D("0")

    def test_diferenca_grande_sem_observacao_volta_com_erro(self, cliente_operador, sessao):
        resposta = cliente_operador.post(self.url(sessao), campos_fechar("50.00"))
        assert resposta.status_code == 200
        assert "A contagem não bateu" in resposta.text
        sessao.refresh_from_db()
        assert sessao.aberto

    def test_com_observacao_fecha(self, cliente_operador, sessao):
        cliente_operador.post(
            self.url(sessao), campos_fechar("50.00", observacao="Pago fornecedor")
        )
        sessao.refresh_from_db()
        assert not sessao.aberto and sessao.diferenca == D("-50")

    def test_outro_operador_nao_fecha(self, client, sessao):
        client.force_login(OperadorFactory())
        assert client.get(self.url(sessao)).status_code == 403

    def test_admin_fecha_de_outro(self, cliente_admin, sessao, admin):
        cliente_admin.post(self.url(sessao), campos_fechar())
        sessao.refresh_from_db()
        assert sessao.fechado_por == admin

    def test_fechado_redireciona_para_relatorio(self, cliente_operador, sessao, operador):
        fechar_caixa(sessao, usuario=operador, informados={forma("dinheiro").pk: D("100")})
        resposta = cliente_operador.get(self.url(sessao))
        assert resposta["Location"] == reverse("financeiro:caixa_detalhe", args=[sessao.pk])


class TestRelatorio:
    @pytest.fixture
    def fechada(self, sessao, operador):
        return fechar_caixa(
            sessao,
            usuario=operador,
            informados={forma("dinheiro").pk: D("97")},
        )

    def test_operador_ve_so_o_contado(self, cliente_operador, fechada):
        pagina = cliente_operador.get(reverse("financeiro:caixa_detalhe", args=[fechada.pk])).text
        assert "R$\xa097,00" in pagina
        assert "Esperado" not in pagina and "Falta" not in pagina

    def test_admin_ve_a_diferenca(self, cliente_admin, fechada):
        pagina = cliente_admin.get(reverse("financeiro:caixa_detalhe", args=[fechada.pk])).text
        assert "Esperado" in pagina and "Falta R$\xa03,00" in pagina

    @pytest.mark.parametrize("formato", ["cupom", "a4"])
    def test_impressao(self, cliente_admin, fechada, formato):
        url = reverse("financeiro:caixa_imprimir", args=[fechada.pk])
        pagina = cliente_admin.get(url, {"formato": formato}).text
        assert f"FECHAMENTO DE CAIXA Nº {fechada.pk}" in pagina
        if formato == "cupom":
            assert "size: 80mm auto" in pagina and "NÃO É DOCUMENTO FISCAL" in pagina
        else:
            assert "size: A4" in pagina

    def test_outro_operador_nao_ve(self, client, fechada):
        client.force_login(OperadorFactory())
        url = reverse("financeiro:caixa_detalhe", args=[fechada.pk])
        assert client.get(url).status_code == 403

    def test_historico_lista_as_sessoes(self, cliente_admin, fechada):
        pagina = cliente_admin.get(reverse("financeiro:inicio")).text
        assert f"Caixa nº {fechada.pk}" in pagina and "Falta" in pagina


class TestCadastros:
    def test_nova_forma(self, cliente_admin, admin):
        cliente_admin.post(
            reverse("financeiro:forma_nova"),
            {"nome": "Vale-refeição", "tipo": "outro", "ordem": 6, "parcelas_max": 1},
        )
        nova = FormaPagamento.objects.get(nome="Vale-refeição")
        assert nova.criado_por == admin and nova.ativa

    def test_nova_taxa_valida_parcelas(self, cliente_admin):
        credito = forma("credito")
        dados = {
            "forma": credito.pk,
            "bandeira": "",
            "parcelas_de": 6,
            "parcelas_ate": 2,
            "percentual": "4.5",
            "tarifa_fixa": "0",
            "prazo_recebimento_dias": 30,
            "vigencia_inicio": "2026-01-01",
        }
        resposta = cliente_admin.post(reverse("financeiro:taxa_nova"), dados)
        assert resposta.status_code == 200 and not TaxaCartao.objects.exists()
        dados["parcelas_ate"] = 13
        cliente_admin.post(reverse("financeiro:taxa_nova"), dados)
        assert not TaxaCartao.objects.exists()  # crédito vai até 12x
        dados["parcelas_ate"] = 12
        cliente_admin.post(reverse("financeiro:taxa_nova"), dados)
        assert TaxaCartao.objects.get().descricao_parcelas == "6x a 12x"

    def test_taxa_so_aceita_cartao(self, cliente_admin):
        resposta = cliente_admin.post(
            reverse("financeiro:taxa_nova"),
            {"forma": forma("pix").pk, "percentual": "1", "parcelas_de": 1, "parcelas_ate": 1},
        )
        assert "forma" in resposta.context["form"].errors

    def test_simulador(self, cliente_admin):
        credito = forma("credito")
        TaxaCartao.objects.create(forma=credito, percentual=D("5"), parcelas_de=1, parcelas_ate=12)
        resposta = cliente_admin.get(
            reverse("financeiro:taxa_simular"),
            {"valor": "100.00", "forma": credito.pk, "parcelas": 3},
            **HTMX,
        )
        assert "Você recebe R$\xa095,00" in resposta.text
        assert "<html" not in resposta.text

    def test_encerrar_taxa(self, cliente_admin):
        taxa = TaxaCartao.objects.create(forma=forma("debito"), percentual=D("1.5"))
        cliente_admin.post(reverse("financeiro:taxa_encerrar", args=[taxa.pk]))
        taxa.refresh_from_db()
        assert not taxa.vigente
