import json
from decimal import Decimal as D

import pytest
from django.urls import reverse

from apps.catalogo.tests.factories import ProdutoFactory, ean13
from apps.core.tests.factories import SENHA_PADRAO, AdminFactory, OperadorFactory
from apps.financeiro.models import FormaPagamento
from apps.financeiro.services import abrir_caixa
from apps.vendas.models import Venda
from apps.vendas.services import ItemPedido, PagamentoPedido, finalizar_venda

pytestmark = pytest.mark.django_db


def forma(tipo):
    return FormaPagamento.objects.get(tipo=tipo)


@pytest.fixture
def sessao(operador):
    return abrir_caixa(operador, valor_abertura=D("50"))


@pytest.fixture
def produto():
    return ProdutoFactory(nome="Biscoito Recheado", preco_venda=D("3.00"), codigo_barras=ean13(41))


def postar(cliente, corpo):
    return cliente.post(
        reverse("vendas:pdv_finalizar"), json.dumps(corpo), content_type="application/json"
    )


def corpo_venda(produto, **extra):
    return {
        "chave": "k1",
        "itens": [{"produto_id": produto.pk, "quantidade": "2.000", "desconto": "0.00"}],
        "pagamentos": [{"forma_id": forma("dinheiro").pk, "valor": "10.00"}],
        **extra,
    }


class TestPdv:
    def test_sem_caixa_vai_abrir(self, cliente_operador):
        resposta = cliente_operador.get(reverse("vendas:pdv"))
        assert resposta.status_code == 302
        assert resposta["Location"] == reverse("financeiro:caixa")

    def test_com_caixa_abre(self, cliente_operador, sessao, produto):
        produto.favorito_pdv = True
        produto.save()
        resposta = cliente_operador.get(reverse("vendas:pdv"))
        assert resposta.status_code == 200
        dados = resposta.context["dados_pdv"]
        assert [f["nome"] for f in dados["formas"]] == ["Dinheiro", "Pix", "Débito", "Crédito"]
        assert dados["favoritos"][0]["nome"] == "Biscoito Recheado"
        assert "custo" not in json.dumps(dados)

    def test_buscar_por_codigo_com_multiplicador(self, cliente_operador, produto):
        resposta = cliente_operador.get(
            reverse("vendas:pdv_buscar"), {"q": f"3*{produto.codigo_barras}"}
        )
        dados = resposta.json()
        assert dados["produto"]["id"] == produto.pk and dados["quantidade"] == "3"

    def test_buscar_lista_por_nome(self, cliente_operador, produto):
        resposta = cliente_operador.get(
            reverse("vendas:pdv_buscar"), {"q": "2*biscoito", "modo": "lista"}
        )
        assert [p["id"] for p in resposta.json()["opcoes"]] == [produto.pk]

    def test_lista_enquanto_digita_o_codigo(self, cliente_operador, produto):
        """4+ dígitos já mostram o produto (com foto e categoria) antes do código completo."""
        inicio = produto.codigo_barras[:6]
        resposta = cliente_operador.get(
            reverse("vendas:pdv_buscar"), {"q": inicio, "modo": "lista"}
        )
        opcao = resposta.json()["opcoes"][0]
        assert opcao["id"] == produto.pk
        assert "imagem" in opcao and "categoriaNome" in opcao
        curto = cliente_operador.get(
            reverse("vendas:pdv_buscar"), {"q": "999", "modo": "lista"}
        ).json()
        assert curto["opcoes"] == []

    def test_codigo_desconhecido(self, cliente_operador):
        dados = cliente_operador.get(reverse("vendas:pdv_buscar"), {"q": ean13(99)}).json()
        assert dados["produto"] is None and dados["codigoNovo"] == ean13(99)

    def test_finalizar(self, cliente_operador, sessao, produto):
        resposta = postar(cliente_operador, corpo_venda(produto))
        dados = resposta.json()
        assert resposta.status_code == 200 and dados["ok"]
        assert dados["venda"]["total"] == "6.00" and dados["venda"]["troco"] == "4.00"
        assert Venda.objects.get().caixa_sessao == sessao

    def test_finalizar_erro_volta_mensagem(self, cliente_operador, sessao, produto):
        corpo = corpo_venda(produto, pagamentos=[{"forma_id": forma("pix").pk, "valor": "1.00"}])
        resposta = postar(cliente_operador, corpo)
        assert resposta.status_code == 422 and "Faltam" in resposta.json()["erro"]

    def test_finalizar_sem_caixa(self, cliente_operador, produto):
        resposta = postar(cliente_operador, corpo_venda(produto))
        assert resposta.status_code == 422 and "caixa" in resposta.json()["erro"]

    def test_finalizar_dados_quebrados(self, cliente_operador, sessao):
        resposta = postar(cliente_operador, {"itens": [{"quantidade": "x"}], "pagamentos": []})
        assert resposta.status_code == 422

    def test_finalizar_pede_pin(self, cliente_operador, sessao, produto):
        resposta = postar(cliente_operador, corpo_venda(produto, desconto="3.00"))
        assert resposta.status_code == 422 and resposta.json()["precisaPin"]


class TestHistorico:
    @pytest.fixture
    def venda(self, sessao, operador, produto):
        return finalizar_venda(
            sessao=sessao,
            usuario=operador,
            itens=[ItemPedido(produto.pk, D("1"))],
            pagamentos=[PagamentoPedido(forma("pix").pk, D("3"))],
        ).venda

    def test_operador_ve_so_as_proprias(self, client, venda):
        client.force_login(OperadorFactory())
        assert client.get(reverse("vendas:venda_detalhe", args=[venda.pk])).status_code == 404
        assert venda.pk not in [
            v.pk for v in client.get(reverse("vendas:venda_lista")).context["vendas"]
        ]

    def test_lista_e_resumo(self, cliente_operador, venda):
        resposta = cliente_operador.get(reverse("vendas:venda_lista"))
        assert resposta.context["resumo"]["total"] == D("3.00")
        assert f"Venda nº {venda.pk}" in resposta.text

    def test_operador_nao_ve_custo(self, cliente_operador, client, venda):
        assert (
            "Lucro bruto"
            not in cliente_operador.get(reverse("vendas:venda_detalhe", args=[venda.pk])).text
        )
        client.force_login(AdminFactory())
        assert "Lucro bruto" in client.get(reverse("vendas:venda_detalhe", args=[venda.pk])).text

    def test_cupom(self, cliente_operador, venda):
        pagina = cliente_operador.get(reverse("vendas:venda_cupom", args=[venda.pk])).text
        assert "NÃO É DOCUMENTO FISCAL" in pagina and "Biscoito Recheado" in pagina

    def test_cancelar_com_pin(self, cliente_operador, venda):
        admin = AdminFactory()
        admin.definir_pin("2468")
        admin.save()
        url = reverse("vendas:venda_cancelar", args=[venda.pk])
        cliente_operador.post(url, {"motivo": "Errei", "pin": "1111"})
        venda.refresh_from_db()
        assert not venda.cancelada
        cliente_operador.post(url, {"motivo": "Errei", "pin": "2468"})
        venda.refresh_from_db()
        assert venda.cancelada


class TestMeuPin:
    def test_define_pin(self, cliente_admin, admin):
        url = reverse("core:meu_pin")
        dados = {"senha": "errada", "pin": "1234", "confirmacao": "1234"}
        assert cliente_admin.post(url, dados).status_code == 200
        dados["senha"] = SENHA_PADRAO
        cliente_admin.post(url, dados)
        admin.refresh_from_db()
        assert admin.verificar_pin("1234")

    def test_so_admin(self, cliente_operador):
        assert cliente_operador.get(reverse("core:meu_pin")).status_code == 403
