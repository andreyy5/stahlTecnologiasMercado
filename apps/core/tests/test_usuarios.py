"""Tela de usuários (Configurações > Usuários) e troca da própria senha."""

import pytest
from django.urls import reverse

from apps.core.models import Usuario
from apps.core.services import ErroUsuario, validar_mudanca_de_usuario

from .factories import AdminFactory, OperadorFactory

SENHA = "Caixa-2026-forte"


@pytest.mark.django_db
class TestRegras:
    def test_admin_nao_se_desativa(self, admin):
        with pytest.raises(ErroUsuario, match="próprio usuário"):
            validar_mudanca_de_usuario(admin, papel="admin", ativo=False, feita_por=admin)

    def test_admin_nao_tira_o_proprio_papel(self, admin):
        AdminFactory()  # mesmo havendo outro admin
        with pytest.raises(ErroUsuario, match="próprio papel"):
            validar_mudanca_de_usuario(admin, papel="operador", ativo=True, feita_por=admin)

    def test_ultimo_admin_nao_sai(self, admin):
        outro = AdminFactory()
        validar_mudanca_de_usuario(outro, papel="operador", ativo=True, feita_por=admin)  # ok
        outro.is_active = False
        outro.save()
        Usuario.objects.filter(pk=admin.pk).update(is_active=False)  # caso extremo
        alvo = AdminFactory()
        with pytest.raises(ErroUsuario, match="pelo menos um administrador"):
            validar_mudanca_de_usuario(alvo, papel="operador", ativo=True, feita_por=outro)

    def test_operador_pode_ser_desativado(self, admin):
        operador = OperadorFactory()
        validar_mudanca_de_usuario(operador, papel="operador", ativo=False, feita_por=admin)


@pytest.mark.django_db
class TestTelas:
    def test_so_admin(self, cliente_operador):
        for nome in ("core:usuario_lista", "core:usuario_novo"):
            assert cliente_operador.get(reverse(nome)).status_code == 403

    def test_lista(self, cliente_admin, admin):
        operador = OperadorFactory(first_name="Maria")
        resposta = cliente_admin.get(reverse("core:usuario_lista"))
        assert resposta.status_code == 200
        assert "Maria" in resposta.text and "(você)" in resposta.text
        assert reverse("core:usuario_senha", args=[operador.pk]) in resposta.text

    def test_cadastrar_operador(self, cliente_admin, client):
        resposta = cliente_admin.post(
            reverse("core:usuario_novo"),
            {
                "first_name": "Maria",
                "username": "maria",
                "papel": "operador",
                "password1": SENHA,
                "password2": SENHA,
            },
        )
        assert resposta.status_code == 302
        maria = Usuario.objects.get(username="maria")
        assert maria.papel == "operador" and maria.is_active and not maria.is_staff
        assert client.login(username="maria", password=SENHA)

    def test_senha_fraca_ou_diferente(self, cliente_admin):
        dados = {"first_name": "Jo", "username": "jo", "papel": "operador"}
        fraca = cliente_admin.post(
            reverse("core:usuario_novo"), {**dados, "password1": "123", "password2": "123"}
        )
        diferente = cliente_admin.post(
            reverse("core:usuario_novo"), {**dados, "password1": SENHA, "password2": SENHA + "x"}
        )
        assert fraca.status_code == diferente.status_code == 200
        assert not Usuario.objects.filter(username="jo").exists()

    def test_desativar_operador(self, cliente_admin):
        operador = OperadorFactory()
        resposta = cliente_admin.post(
            reverse("core:usuario_editar", args=[operador.pk]),
            {"first_name": "Zé", "username": operador.username, "papel": "operador"},
        )
        assert resposta.status_code == 302
        operador.refresh_from_db()
        assert not operador.is_active and operador.first_name == "Zé"

    def test_admin_nao_se_desativa_pela_tela(self, cliente_admin, admin):
        resposta = cliente_admin.post(
            reverse("core:usuario_editar", args=[admin.pk]),
            {"first_name": "Dono", "username": admin.username, "papel": "admin"},
        )
        assert resposta.status_code == 200
        assert "próprio usuário" in resposta.text
        admin.refresh_from_db()
        assert admin.is_active

    def test_admin_define_senha(self, cliente_admin, client):
        operador = OperadorFactory()
        resposta = cliente_admin.post(
            reverse("core:usuario_senha", args=[operador.pk]),
            {"new_password1": SENHA, "new_password2": SENHA},
        )
        assert resposta.status_code == 302
        assert client.login(username=operador.username, password=SENHA)

    def test_admin_define_a_propria_senha_e_continua_logado(self, cliente_admin, admin):
        cliente_admin.post(
            reverse("core:usuario_senha", args=[admin.pk]),
            {"new_password1": SENHA, "new_password2": SENHA},
        )
        assert cliente_admin.get(reverse("core:usuario_lista")).status_code == 200


@pytest.mark.django_db
class TestMinhaSenha:
    def test_operador_troca_a_propria(self, client):
        operador = OperadorFactory()
        operador.set_password("antiga-senha-123")
        operador.save()
        client.force_login(operador)
        resposta = client.post(
            reverse("core:minha_senha"),
            {"old_password": "antiga-senha-123", "new_password1": SENHA, "new_password2": SENHA},
        )
        assert resposta.status_code == 302
        operador.refresh_from_db()
        assert operador.check_password(SENHA)
        assert client.get(reverse("painel:inicio")).status_code == 200  # continua logado

    def test_senha_atual_errada(self, client):
        operador = OperadorFactory()
        client.force_login(operador)
        resposta = client.post(
            reverse("core:minha_senha"),
            {"old_password": "errada", "new_password1": SENHA, "new_password2": SENHA},
        )
        assert resposta.status_code == 200

    def test_menu_tem_o_link(self, cliente_operador):
        assert reverse("core:minha_senha") in cliente_operador.get(reverse("painel:inicio")).text
