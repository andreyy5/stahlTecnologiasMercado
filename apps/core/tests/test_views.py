from decimal import Decimal

import pytest
from django.urls import reverse

from apps.core.models import Configuracao, Usuario

from .factories import SENHA_PADRAO

pytestmark = pytest.mark.django_db


class TestLogin:
    def test_pagina_de_login(self, client):
        resposta = client.get(reverse("core:login"))
        assert resposta.status_code == 200
        assert "Entrar" in resposta.text

    def test_login_valido_vai_para_o_painel(self, client, operador):
        resposta = client.post(
            reverse("core:login"), {"username": operador.username, "password": SENHA_PADRAO}
        )
        assert resposta.status_code == 302
        assert resposta["Location"] == reverse("painel:inicio")

    def test_login_invalido_mostra_erro(self, client, operador):
        resposta = client.post(
            reverse("core:login"), {"username": operador.username, "password": "errada"}
        )
        assert resposta.status_code == 200
        assert "Não foi possível entrar" in resposta.text

    def test_logado_nao_ve_o_login_de_novo(self, cliente_operador):
        assert cliente_operador.get(reverse("core:login")).status_code == 302

    def test_sair(self, cliente_operador):
        resposta = cliente_operador.post(reverse("core:logout"))
        assert resposta["Location"] == reverse("core:login")
        assert cliente_operador.get(reverse("painel:inicio")).status_code == 302


class TestPainel:
    def test_exige_login(self, client):
        resposta = client.get(reverse("painel:inicio"))
        assert resposta["Location"].startswith(reverse("core:login"))

    def test_operador_ve_o_painel(self, cliente_operador, operador):
        resposta = cliente_operador.get(reverse("painel:inicio"))
        assert resposta.status_code == 200
        assert operador.first_name in resposta.text

    def test_menu_do_operador_nao_tem_configuracoes(self, cliente_operador):
        texto = cliente_operador.get(reverse("painel:inicio")).text
        assert 'href="/configuracoes/"' not in texto

    def test_menu_do_admin(self, cliente_admin):
        texto = cliente_admin.get(reverse("painel:inicio")).text
        assert 'href="/configuracoes/"' in texto
        assert "Em breve" in texto  # módulos das próximas fases

    def test_tema_do_usuario_vai_no_html(self, client, operador):
        operador.tema_preferido = Usuario.Tema.ESCURO
        operador.save()
        client.force_login(operador)
        assert 'data-tema-servidor="escuro"' in client.get(reverse("painel:inicio")).text


class TestTema:
    def test_salva_o_tema(self, cliente_operador, operador):
        resposta = cliente_operador.post(reverse("core:tema"), {"tema": "escuro"})
        assert resposta.status_code == 204
        operador.refresh_from_db()
        assert operador.tema_preferido == Usuario.Tema.ESCURO

    def test_tema_invalido(self, cliente_operador):
        assert cliente_operador.post(reverse("core:tema"), {"tema": "roxo"}).status_code == 400

    def test_so_aceita_post(self, cliente_operador):
        assert cliente_operador.get(reverse("core:tema")).status_code == 405

    def test_exige_login(self, client):
        assert client.post(reverse("core:tema"), {"tema": "claro"}).status_code == 302


class TestConfiguracoes:
    url = "/configuracoes/"

    def dados(self, **extra):
        return {
            "nome_fantasia": "Mercadinho do Bairro",
            "documento": "",
            "telefone": "(99) 99999-0000",
            "endereco": "Rua A, 10",
            "rodape_cupom": "Volte sempre!",
            "largura_cupom_mm": "58",
            "permitir_estoque_negativo": "on",
            "desconto_max_operador_pct": "10",
            "meta_diaria_vendas": "1500.00",
            "dias_alerta_validade": "10",
            "dias_produto_parado": "45",
            "tolerancia_diferenca_caixa": "2.50",
            **extra,
        }

    def test_operador_nao_acessa(self, cliente_operador):
        assert cliente_operador.get(self.url).status_code == 403

    def test_admin_ve_o_formulario(self, cliente_admin):
        resposta = cliente_admin.get(self.url)
        assert resposta.status_code == 200
        assert 'name="meta_diaria_vendas"' in resposta.text

    def test_admin_salva(self, cliente_admin):
        resposta = cliente_admin.post(self.url, self.dados(), follow=True)
        assert resposta.redirect_chain[-1][0] == self.url
        # A mensagem vai para o toast como JSON (json_script escapa os acentos).
        assert 'id="mensagens-iniciais"' in resposta.text
        assert "Configura\\u00e7\\u00f5es salvas." in resposta.text
        config = Configuracao.carregar()
        assert config.nome_fantasia == "Mercadinho do Bairro"
        assert config.meta_diaria_vendas == Decimal("1500.00")
        assert config.tolerancia_diferenca_caixa == Decimal("2.50")
        assert config.desconto_max_operador_pct == Decimal("10")
        assert Configuracao.objects.count() == 1

    def test_valida_percentual(self, cliente_admin):
        resposta = cliente_admin.post(self.url, self.dados(desconto_max_operador_pct="150"))
        assert resposta.status_code == 200
        assert "Revise os campos destacados" in resposta.text


class TestStyleguide:
    def test_nao_existe_sem_debug(self, cliente_admin, settings):
        settings.DEBUG = False
        assert cliente_admin.get(reverse("core:styleguide")).status_code == 404

    def test_admin_ve_em_dev(self, cliente_admin, settings):
        settings.DEBUG = True
        resposta = cliente_admin.get(reverse("core:styleguide"))
        assert resposta.status_code == 200
        assert "Componentes" in resposta.text

    def test_operador_nao_ve(self, cliente_operador, settings):
        settings.DEBUG = True
        assert cliente_operador.get(reverse("core:styleguide")).status_code == 403
