import json
from decimal import Decimal as D

import pytest
from django.urls import reverse

from apps.catalogo.tests.factories import ProdutoFactory
from apps.clientes.models import Cliente
from apps.financeiro.models import FormaPagamento
from apps.financeiro.services import abrir_caixa
from apps.vendas.models import Venda

from .factories import ClienteFactory

pytestmark = pytest.mark.django_db


class TestCadastro:
    def test_lista_com_busca_e_ordem(self, cliente_operador):
        ClienteFactory(nome="Maria")
        ClienteFactory(nome="João")
        resposta = cliente_operador.get(reverse("clientes:cliente_lista"), {"q": "mar"})
        assert [c.nome for c in resposta.context["clientes"]] == ["Maria"]
        resposta = cliente_operador.get(reverse("clientes:cliente_lista"), {"ordem": "valor"})
        assert resposta.status_code == 200

    def test_lista_parcial_htmx(self, cliente_operador):
        resposta = cliente_operador.get(reverse("clientes:cliente_lista"), HTTP_HX_REQUEST="true")
        assert resposta.status_code == 200
        assert b'id="resultados"' in resposta.content and b"<html" not in resposta.content

    def test_operador_cadastra_e_edita(self, cliente_operador, operador):
        resposta = cliente_operador.post(
            reverse("clientes:cliente_novo"), {"nome": "Ana Lima", "telefone": "99981112233"}
        )
        cliente = Cliente.objects.get()
        assert resposta["Location"] == reverse("clientes:cliente_detalhe", args=[cliente.pk])
        assert cliente.criado_por == operador and cliente.telefone == "(99) 98111-2233"
        cliente_operador.post(
            reverse("clientes:cliente_editar", args=[cliente.pk]),
            {"nome": "Ana Lima Souza", "telefone": "", "ativo": ""},
        )
        cliente.refresh_from_db()
        assert cliente.nome == "Ana Lima Souza" and cliente.ativo  # operador não inativa

    def test_operador_nao_inativa(self, cliente_operador):
        url = reverse("clientes:cliente_ativo", args=[ClienteFactory().pk])
        assert cliente_operador.post(url, {"ativo": "0"}).status_code == 403

    def test_admin_inativa(self, cliente_admin):
        cliente = ClienteFactory()
        cliente_admin.post(reverse("clientes:cliente_ativo", args=[cliente.pk]), {"ativo": "0"})
        cliente.refresh_from_db()
        assert not cliente.ativo

    def test_anonimo_vai_para_o_login(self, client):
        resposta = client.get(reverse("clientes:cliente_lista"))
        assert resposta.status_code == 302 and "/entrar/" in resposta["Location"]


class TestFicha:
    def test_detalhe_com_compras(self, cliente_operador, operador):
        cliente = ClienteFactory(nome="Maria", telefone="(99) 98111-2233")
        sessao = abrir_caixa(operador, valor_abertura=D("0"))
        produto = ProdutoFactory(nome="Pão", preco_venda=D("1.00"))
        from apps.vendas.services import ItemPedido, PagamentoPedido, finalizar_venda

        dinheiro = FormaPagamento.objects.get(tipo="dinheiro")
        finalizar_venda(
            sessao=sessao,
            usuario=operador,
            itens=[ItemPedido(produto.pk, D("3"))],
            pagamentos=[PagamentoPedido(dinheiro.pk, D("3"))],
            cliente_id=cliente.pk,
        )
        resposta = cliente_operador.get(reverse("clientes:cliente_detalhe", args=[cliente.pk]))
        assert resposta.status_code == 200
        assert resposta.context["estatisticas"].total_gasto == D("3.00")
        assert b"wa.me/5599981112233" in resposta.content
        assert len(resposta.context["vendas"]) == 1


class TestPdv:
    def test_busca_json(self, cliente_operador):
        maria = ClienteFactory(nome="Maria", telefone="(99) 98111-2233")
        dados = cliente_operador.get(
            reverse("clientes:cliente_buscar"), {"q": "mar", "formato": "json"}
        ).json()
        assert dados["clientes"] == [
            {"id": maria.pk, "nome": "Maria", "apelido": "", "telefone": "(99) 98111-2233"}
        ]

    def test_cadastro_rapido(self, cliente_operador, operador):
        resposta = cliente_operador.post(
            reverse("clientes:cliente_rapido"), {"nome": " Ana  ", "telefone": "99981112233"}
        )
        dados = resposta.json()
        assert dados["ok"] and dados["cliente"]["nome"] == "Ana"
        assert Cliente.objects.get().criado_por == operador

    def test_cadastro_rapido_telefone_repetido(self, cliente_operador):
        maria = ClienteFactory(nome="Maria", telefone="(99) 98111-2233")
        resposta = cliente_operador.post(
            reverse("clientes:cliente_rapido"), {"nome": "Outra", "telefone": "99981112233"}
        )
        dados = resposta.json()
        assert resposta.status_code == 422 and dados["existente"]["id"] == maria.pk

    def test_finalizar_com_cliente(self, cliente_operador, operador):
        abrir_caixa(operador, valor_abertura=D("0"))
        cliente = ClienteFactory()
        produto = ProdutoFactory(preco_venda=D("2.00"))
        corpo = {
            "chave": "k1",
            "cliente_id": cliente.pk,
            "itens": [{"produto_id": produto.pk, "quantidade": "1.000", "desconto": "0.00"}],
            "pagamentos": [
                {"forma_id": FormaPagamento.objects.get(tipo="dinheiro").pk, "valor": "2.00"}
            ],
        }
        resposta = cliente_operador.post(
            reverse("vendas:pdv_finalizar"), json.dumps(corpo), content_type="application/json"
        )
        assert resposta.json()["ok"]
        assert Venda.objects.get().cliente == cliente

    def test_busca_global_mostra_clientes(self, cliente_operador):
        ClienteFactory(nome="Maria Conceição")
        resposta = cliente_operador.get(reverse("catalogo:produto_buscar"), {"q": "conceicao"})
        assert "Maria Conceição" in resposta.content.decode()
