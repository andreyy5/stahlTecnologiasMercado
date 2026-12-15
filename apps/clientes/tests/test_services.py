from decimal import Decimal as D

import pytest

from apps.catalogo.tests.factories import ProdutoFactory
from apps.clientes.forms import ClienteForm, ClienteRapidoForm, cpf_valido
from apps.clientes.services import buscar_clientes, estatisticas_cliente, telefone_em_uso
from apps.financeiro.models import FormaPagamento
from apps.financeiro.services import abrir_caixa
from apps.vendas.services import ErroVenda, ItemPedido, PagamentoPedido, finalizar_venda

from .factories import ClienteFactory

pytestmark = pytest.mark.django_db


def dinheiro(valor):
    return PagamentoPedido(FormaPagamento.objects.get(tipo="dinheiro").pk, D(valor))


class TestModelo:
    def test_normaliza_busca_telefone_e_cpf(self):
        cliente = ClienteFactory(
            nome="  José   Antônio ", apelido="Zé", telefone="(99) 98888-7777", cpf="529.982.247-25"
        )
        assert cliente.nome == "José Antônio"
        assert cliente.nome_busca == "jose antonio ze"
        assert cliente.telefone_busca == "99988887777"
        assert cliente.cpf == "52998224725" and cliente.cpf_formatado == "529.982.247-25"
        assert str(cliente) == "José Antônio (Zé)"

    @pytest.mark.parametrize(
        ("telefone", "link"),
        [
            ("(99) 98888-7777", "https://wa.me/5599988887777"),
            ("+55 99 3541-1234", "https://wa.me/559935411234"),
            ("98888-7777", ""),
            ("", ""),
        ],
    )
    def test_link_whatsapp(self, telefone, link):
        assert ClienteFactory(telefone=telefone).link_whatsapp == link


class TestBusca:
    def test_por_nome_sem_acento_apelido_e_telefone(self):
        maria = ClienteFactory(nome="Maria Conceição", telefone="(99) 98111-2233")
        ze = ClienteFactory(nome="José Silva", apelido="Zé da Água")
        ClienteFactory(nome="Inativa Maria", ativo=False)
        assert buscar_clientes("conceicao") == [maria]
        assert buscar_clientes("ze agua") == [ze]
        assert buscar_clientes("2233") == [maria]
        assert buscar_clientes("maria") == [maria]  # inativo fica de fora
        assert buscar_clientes("") == []

    def test_quem_comeca_com_o_termo_vem_antes(self):
        ana_paula = ClienteFactory(nome="Paula Ana")
        ana = ClienteFactory(nome="Ana Souza")
        assert buscar_clientes("ana") == [ana, ana_paula]

    def test_telefone_em_uso(self):
        maria = ClienteFactory(telefone="(99) 98111-2233")
        assert telefone_em_uso("99981112233") == maria
        assert telefone_em_uso("99981112233", cliente=maria) is None
        assert telefone_em_uso("123") is None


class TestFormularios:
    @pytest.mark.parametrize(
        ("cpf", "valido"),
        [("52998224725", True), ("52998224724", False), ("11111111111", False), ("123", False)],
    )
    def test_cpf(self, cpf, valido):
        assert cpf_valido(cpf) is valido

    def test_formata_telefone_e_recusa_sem_ddd(self):
        form = ClienteForm({"nome": "Ana", "telefone": "99 981112233"})
        assert form.is_valid() and form.cleaned_data["telefone"] == "(99) 98111-2233"
        assert not ClienteForm({"nome": "Ana", "telefone": "8111-2233"}).is_valid()

    def test_cpf_e_telefone_repetidos(self):
        ClienteFactory(cpf="52998224725", telefone="(99) 98111-2233")
        form = ClienteForm({"nome": "Ana", "cpf": "529.982.247-25", "telefone": "99981112233"})
        assert not form.is_valid()
        assert set(form.errors) == {"cpf", "telefone"}

    def test_ativo_so_para_admin_na_edicao(self, admin, operador):
        cliente = ClienteFactory()
        assert "ativo" not in ClienteForm(usuario=admin).fields
        assert "ativo" not in ClienteForm(instance=cliente, usuario=operador).fields
        assert "ativo" in ClienteForm(instance=cliente, usuario=admin).fields

    def test_rapido_aponta_o_existente(self):
        maria = ClienteFactory(nome="Maria", telefone="(99) 98111-2233")
        form = ClienteRapidoForm({"nome": "Maria C", "telefone": "99981112233"})
        assert not form.is_valid() and form.existente == maria


class TestVendaComCliente:
    @pytest.fixture
    def sessao(self, operador):
        return abrir_caixa(operador, valor_abertura=D("0"))

    def test_finaliza_com_cliente_e_estatisticas(self, sessao, operador, admin):
        cliente = ClienteFactory()
        agua = ProdutoFactory(nome="Água", preco_venda=D("2.50"))
        bala = ProdutoFactory(nome="Bala", preco_venda=D("0.50"))
        kw = {"sessao": sessao, "usuario": operador, "cliente_id": cliente.pk}
        finalizar_venda(itens=[ItemPedido(agua.pk, D("2"))], pagamentos=[dinheiro("5")], **kw)
        finalizar_venda(
            itens=[ItemPedido(agua.pk, D("1")), ItemPedido(bala.pk, D("10"))],
            pagamentos=[dinheiro("10")],
            **kw,
        )
        cancelada = finalizar_venda(
            itens=[ItemPedido(agua.pk, D("4"))], pagamentos=[dinheiro("10")], **kw
        ).venda
        from apps.vendas.services import cancelar_venda

        cancelar_venda(cancelada, usuario=admin, motivo="teste")
        # Venda sem cliente não entra.
        finalizar_venda(
            sessao=sessao,
            usuario=operador,
            itens=[ItemPedido(agua.pk, D("9"))],
            pagamentos=[dinheiro("30")],
        )

        est = estatisticas_cliente(cliente)
        assert est.compras == 2
        assert est.total_gasto == D("12.50")
        assert est.ticket_medio == D("6.25")
        assert est.ultima_compra is not None
        assert [(p.descricao, p.quantidade) for p in est.preferidos] == [
            ("Bala", D("10")),
            ("Água", D("3")),
        ]

    def test_sem_compras(self):
        est = estatisticas_cliente(ClienteFactory())
        assert (est.compras, est.total_gasto, est.ticket_medio, est.preferidos) == (
            0,
            D("0"),
            D("0"),
            [],
        )

    @pytest.mark.parametrize("cliente_id", ["999", "abc"])
    def test_cliente_invalido(self, sessao, operador, cliente_id):
        agua = ProdutoFactory(preco_venda=D("2.50"))
        with pytest.raises(ErroVenda, match="Cliente não encontrado"):
            finalizar_venda(
                sessao=sessao,
                usuario=operador,
                itens=[ItemPedido(agua.pk, D("1"))],
                pagamentos=[dinheiro("5")],
                cliente_id=cliente_id,
            )

    def test_cliente_inativo_nao_entra(self, sessao, operador):
        cliente = ClienteFactory(ativo=False)
        agua = ProdutoFactory(preco_venda=D("2.50"))
        with pytest.raises(ErroVenda):
            finalizar_venda(
                sessao=sessao,
                usuario=operador,
                itens=[ItemPedido(agua.pk, D("1"))],
                pagamentos=[dinheiro("5")],
                cliente_id=cliente.pk,
            )
