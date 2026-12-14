from decimal import Decimal

import pytest
from django.db.models import ProtectedError

from apps.core.models import Configuracao, Usuario

from .factories import AdminFactory, OperadorFactory

pytestmark = pytest.mark.django_db


class TestUsuario:
    def test_papel_padrao_e_operador(self):
        usuario = Usuario.objects.create_user("novo", password="x")
        assert usuario.papel == Usuario.Papel.OPERADOR
        assert not usuario.is_admin

    def test_superusuario_criado_como_admin(self):
        usuario = Usuario.objects.create_superuser("dono", password="x")
        assert usuario.papel == Usuario.Papel.ADMIN
        assert usuario.is_admin

    def test_superusuario_com_papel_operador_ainda_e_admin(self):
        usuario = OperadorFactory(is_superuser=True)
        assert usuario.is_admin

    def test_admin_inativo_nao_e_admin(self):
        assert not AdminFactory(is_active=False).is_admin

    def test_pin_e_guardado_com_hash_e_verificado(self):
        usuario = AdminFactory()
        usuario.definir_pin("4321")
        usuario.save()
        usuario.refresh_from_db()
        assert usuario.pin_autorizacao != "4321"
        assert usuario.tem_pin
        assert usuario.verificar_pin("4321")
        assert not usuario.verificar_pin("1234")

    def test_sem_pin_nunca_autoriza(self):
        usuario = AdminFactory()
        assert not usuario.tem_pin
        assert not usuario.verificar_pin("")
        assert not usuario.verificar_pin("0000")

    @pytest.mark.parametrize("pin", ["123", "123456789", "12a4", "", None])
    def test_pin_invalido_e_recusado(self, pin):
        with pytest.raises(ValueError):
            AdminFactory().definir_pin(pin)

    def test_nome_exibicao(self):
        assert OperadorFactory(first_name="Maria", last_name="Silva").nome_exibicao == "Maria Silva"
        assert OperadorFactory(username="caixa1", first_name="").nome_exibicao == "caixa1"


class TestConfiguracao:
    def test_carregar_cria_uma_unica_linha(self):
        primeira = Configuracao.carregar()
        segunda = Configuracao.carregar()
        assert primeira.pk == segunda.pk == 1
        assert Configuracao.objects.count() == 1

    def test_valores_padrao(self):
        config = Configuracao.carregar()
        assert config.permitir_estoque_negativo is True
        assert config.desconto_max_operador_pct == Decimal("5.00")
        assert config.tolerancia_diferenca_caixa == Decimal("5.00")
        assert config.dias_alerta_validade == 15
        assert config.dias_produto_parado == 60

    def test_nova_instancia_sobrescreve_a_existente(self):
        Configuracao.carregar()
        Configuracao(nome_fantasia="Outro nome").save()
        assert Configuracao.objects.count() == 1
        assert Configuracao.carregar().nome_fantasia == "Outro nome"

    def test_nao_pode_ser_apagada(self):
        config = Configuracao.carregar()
        with pytest.raises(ProtectedError):
            config.delete()
        assert Configuracao.objects.exists()
