"""QR Code do Pix: BR Code, chave, configuração e tela do PDV."""

from decimal import Decimal

import pytest
from django.conf import settings
from django.urls import reverse

from apps.core.forms import ConfiguracaoForm
from apps.core.models import Configuracao
from apps.financeiro.models import FormaPagamento
from apps.financeiro.pix import (
    ChavePixInvalida,
    cpf_valido,
    crc16,
    normalizar_chave,
    payload_pix,
    qr_svg,
)

# Exemplo do Manual de Padrões para Iniciação do Pix (Banco Central).
EXEMPLO_BCB = (
    "00020126580014br.gov.bcb.pix0136123e4567-e12b-12d1-a456-4266554400005204000053039865802BR"
    "5913Fulano de Tal6008BRASILIA62070503***63041D3D"
)


class TestBrCode:
    def test_crc_padrao(self):
        assert crc16("123456789") == "29B1"  # valor de verificação do CRC-16/CCITT-FALSE

    def test_exemplo_do_banco_central(self):
        chave = "123e4567-e12b-12d1-a456-426655440000"
        assert payload_pix(chave, "Fulano de Tal", "BRASILIA") == EXEMPLO_BCB

    def test_valor_nome_e_cidade(self):
        payload = payload_pix(
            "+5599988887777", "Mercadinho São José da Família", "São Luís", Decimal("12.5")
        )
        assert "540512.50" in payload
        assert "5925Mercadinho Sao Jose da F" in payload  # sem acento e cortado em 25
        assert "6008Sao Luis" in payload
        assert payload[-4:] == crc16(payload[:-4])

    def test_valor_zero_nao_gera(self):
        with pytest.raises(ValueError):
            payload_pix("+5599988887777", "Loja", "Balsas", Decimal("0"))

    def test_svg(self):
        svg = qr_svg(EXEMPLO_BCB)
        assert svg.startswith("<svg") and "#000" in svg


class TestChave:
    @pytest.mark.parametrize(
        ("digitado", "esperado"),
        [
            ("(99) 98888-7777", "+5599988887777"),
            ("+55 99 98888-7777", "+5599988887777"),
            ("99988887777", "+5599988887777"),
            ("529.982.247-25", "52998224725"),
            ("52998224725", "52998224725"),  # CPF válido com 9 na 3a posição não vira celular
            ("11.222.333/0001-81", "11222333000181"),
            ("Loja@Exemplo.com", "loja@exemplo.com"),
            ("123E4567-E12B-12D1-A456-426655440000", "123e4567-e12b-12d1-a456-426655440000"),
        ],
    )
    def test_normaliza(self, digitado, esperado):
        assert normalizar_chave(digitado) == esperado

    @pytest.mark.parametrize("digitado", ["", "123", "loja@", "(99) 3333-4444", "abc"])
    def test_invalida(self, digitado):
        with pytest.raises(ChavePixInvalida):
            normalizar_chave(digitado)

    def test_cpf(self):
        assert cpf_valido("52998224725")
        assert not cpf_valido("52998224724")
        assert not cpf_valido("11111111111")


@pytest.mark.django_db
class TestConfiguracao:
    def dados(self, **extra):
        base = {
            "nome_fantasia": "Mercado",
            "largura_cupom_mm": 80,
            "desconto_max_operador_pct": "5.00",
            "meta_diaria_vendas": "0.00",
            "dias_alerta_validade": 15,
            "dias_produto_parado": 60,
            "tolerancia_diferenca_caixa": "5.00",
            "pix_cidade": "Balsas",
        }
        return {**base, **extra}

    def test_desligado_nao_exige_nada(self):
        form = ConfiguracaoForm(data=self.dados(), instance=Configuracao.carregar())
        assert form.is_valid(), form.errors

    def test_ligado_exige_chave_e_nome(self):
        form = ConfiguracaoForm(
            data=self.dados(pix_qr_ativo="on", pix_cidade=""), instance=Configuracao.carregar()
        )
        assert not form.is_valid()
        assert {"pix_chave", "pix_nome_recebedor", "pix_cidade"} <= set(form.errors)

    def test_chave_e_normalizada_e_validada(self):
        form = ConfiguracaoForm(
            data=self.dados(
                pix_qr_ativo="on", pix_chave="(99) 98888-7777", pix_nome_recebedor="Mercado"
            ),
            instance=Configuracao.carregar(),
        )
        assert form.is_valid(), form.errors
        assert form.save().pix_chave == "+5599988887777"

        ruim = ConfiguracaoForm(data=self.dados(pix_chave="123"), instance=Configuracao.carregar())
        assert "pix_chave" in ruim.errors

    def test_pix_pronto(self):
        config = Configuracao.carregar()
        assert not config.pix_pronto
        config.pix_qr_ativo, config.pix_chave = True, "+5599988887777"
        assert not config.pix_pronto  # falta o nome
        config.pix_nome_recebedor = "Mercado"
        assert config.pix_pronto


@pytest.mark.django_db
class TestQrNoPdv:
    @pytest.fixture
    def pix_ligado(self):
        config = Configuracao.carregar()
        config.pix_qr_ativo = True
        config.pix_chave = "+5599988887777"
        config.pix_nome_recebedor = "Mercado Familia"
        config.pix_cidade = "Balsas"
        config.save()
        return config

    def test_desligado_da_404(self, cliente_operador):
        resposta = cliente_operador.get(reverse("vendas:pdv_pix"), {"centavos": 1250})
        assert resposta.status_code == 404

    def test_qr_com_o_valor(self, cliente_operador, pix_ligado):
        resposta = cliente_operador.get(reverse("vendas:pdv_pix"), {"centavos": 1250})
        assert resposta.status_code == 200
        html = resposta.content.decode()
        assert "<svg" in html and "540512.50" in html and "Mercado Familia" in html

    @pytest.mark.parametrize("centavos", ["", "abc", "0", "-5", "100000001"])
    def test_valor_invalido(self, cliente_operador, pix_ligado, centavos):
        resposta = cliente_operador.get(reverse("vendas:pdv_pix"), {"centavos": centavos})
        assert resposta.status_code == 400

    def test_exige_login(self, client, pix_ligado):
        assert client.get(reverse("vendas:pdv_pix"), {"centavos": 100}).status_code == 302

    def test_tela_e_js_usam_o_tipo_gravado(self):
        # O botão do QR compara o tipo da forma no navegador: tem de ser o valor do banco ("pix").
        tipo = FormaPagamento.Tipo.PIX.value
        html = (settings.BASE_DIR / "templates/vendas/pdv.html").read_text(encoding="utf-8")
        js = (settings.BASE_DIR / "static/js/pdv.js").read_text(encoding="utf-8")
        assert f"p.tipo === '{tipo}' && cfg.pix" in html
        assert f'pagamento.tipo === "{tipo}" && this.cfg.pix' in js
