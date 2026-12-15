from decimal import Decimal

import pytest
from django import forms

from apps.core.forms import InputCodigoBarras, InputQuantidade
from apps.core.texto import limpar_espacos, normalizar_busca


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Água  Mineral", "agua mineral"),
        ("  PÃO   francês ", "pao frances"),
        ("Açúcar", "acucar"),
        (None, ""),
        (123, "123"),
    ],
)
def test_normalizar_busca(texto, esperado):
    assert normalizar_busca(texto) == esperado


def test_limpar_espacos():
    assert limpar_espacos("  a   b ") == "a b"


class TestInputQuantidade:
    @pytest.mark.parametrize(
        ("valor", "exibido"),
        [(Decimal("12.000"), "12"), (Decimal("1.500"), "1,5"), (Decimal("10"), "10"),
         (None, ""), ("2,5x", "2,5x")],
    )  # fmt: skip
    def test_exibicao(self, valor, exibido):
        assert InputQuantidade().format_value(valor) == exibido

    def test_campo_localizado_aceita_virgula(self):
        class Form(forms.Form):
            quantidade = forms.DecimalField(
                decimal_places=3, localize=True, widget=InputQuantidade()
            )

        form = Form(data={"quantidade": "2,5"})
        assert form.is_valid()
        assert form.cleaned_data["quantidade"] == Decimal("2.5")


def test_input_codigo_de_barras_renderiza_camera():
    html = InputCodigoBarras(attrs={"class": "extra", "id": "id_codigo"}).render("codigo", "789")
    assert 'x-data="campoCodigo"' in html
    assert 'aria-label="Ler código com a câmera"' in html
    assert 'class="campo pl-9 pr-11 extra"' in html
    assert 'class="extra"' not in html  # a classe extra não vira um segundo atributo class
    assert html.count('id="id_codigo"') == 1
    assert 'value="789"' in html
