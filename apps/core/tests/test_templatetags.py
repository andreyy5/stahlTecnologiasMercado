from decimal import Decimal

import pytest
from django.template import TemplateSyntaxError, engines

from apps.core.templatetags.ui import (
    iniciais,
    moeda,
    numero,
    percentual,
    quantidade,
    sparkline,
)

NBSP = "\N{NO-BREAK SPACE}"


def renderizar(fonte, **contexto):
    return engines["django"].from_string(fonte).render(contexto)


class TestMoeda:
    @pytest.mark.parametrize(
        ("valor", "esperado"),
        [
            (Decimal("1234.56"), f"R${NBSP}1.234,56"),
            (Decimal("0"), f"R${NBSP}0,00"),
            (0, f"R${NBSP}0,00"),
            (Decimal("2.5"), f"R${NBSP}2,50"),
            (Decimal("1234567.891"), f"R${NBSP}1.234.567,89"),
            (Decimal("-10.5"), f"-R${NBSP}10,50"),
            (Decimal("0.005"), f"R${NBSP}0,01"),  # arredonda meio para cima
            (Decimal("-0.001"), f"R${NBSP}0,00"),  # sem "-R$ 0,00"
            ("19.90", f"R${NBSP}19,90"),
            (None, "—"),
            ("", "—"),
            ("abc", "—"),
        ],
    )
    def test_formatacao(self, valor, esperado):
        assert moeda(valor) == esperado


def test_numero():
    assert numero(1234) == "1.234"
    assert numero(Decimal("1234.5"), 2) == "1.234,50"
    assert numero(Decimal("-1234.5"), 1) == "-1.234,5"
    assert numero(None) == "—"


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (Decimal("12.000"), "12"),
        (Decimal("1.500"), "1,5"),
        (Decimal("0.125"), "0,125"),
        (Decimal("1234"), "1.234"),
        (Decimal("1200"), "1.200"),
        (None, "—"),
    ],
)
def test_quantidade(valor, esperado):
    assert quantidade(valor) == esperado


def test_percentual():
    assert percentual(Decimal("12.345")) == "12,3%"
    assert percentual(-3, 0) == "-3%"
    assert percentual(None) == "—"


def test_iniciais():
    assert iniciais("Andrey Stahl") == "AS"
    assert iniciais("Maria da Silva") == "MS"
    assert iniciais("caixa") == "CA"
    assert iniciais("") == "?"


class TestIcone:
    def test_svg_inline_decorativo(self):
        html = renderizar('{% icon "check" classe="size-4" %}')
        assert html.startswith("<svg")
        assert 'class="size-4"' in html
        assert 'aria-hidden="true"' in html
        assert 'width="24"' not in html.split(">")[0]

    def test_com_rotulo_vira_imagem_acessivel(self):
        html = renderizar('{% icon "trash-2" rotulo="Remover" %}')
        assert 'role="img"' in html
        assert 'aria-label="Remover"' in html
        assert "aria-hidden" not in html

    def test_mantem_atributos_dos_elementos_internos(self):
        # credit-card tem <rect width=... height=...>, que não pode perder as medidas
        html = renderizar('{% icon "credit-card" %}')
        assert "<rect" in html
        assert 'width="20"' in html

    def test_icone_inexistente_some_em_producao(self, settings):
        settings.DEBUG = False
        assert renderizar('{% icon "nao-existe-xyz" %}') == ""

    def test_icone_inexistente_quebra_em_dev(self, settings):
        settings.DEBUG = True
        with pytest.raises(TemplateSyntaxError):
            renderizar('{% icon "nao-existe-xyz" %}')

    def test_nome_com_caminho_e_recusado(self, settings):
        settings.DEBUG = False
        assert renderizar('{% icon "../../settings" %}') == ""


def test_sparkline():
    svg = sparkline([1, 5, 3, 8])
    assert "<polyline" in svg
    assert sparkline([5]) == ""
    assert sparkline(None) == ""
    # série constante não divide por zero
    assert "<polyline" in sparkline([2, 2, 2])


class TestComponente:
    def test_card_com_slots(self):
        html = renderizar(
            '{% componente "card" titulo="Vendas" %}'
            '{% slot "acoes" %}<b id="acao">Novo</b>{% endslot %}'
            "<p>corpo</p>"
            '{% slot "rodape" %}<i>fim</i>{% endslot %}'
            "{% endcomponente %}"
        )
        assert "Vendas" in html
        assert html.count('id="acao"') == 1  # o slot não vaza para o conteúdo
        assert "<p>corpo</p>" in html
        assert "<footer" in html and "<i>fim</i>" in html

    def test_variaveis_do_contexto_funcionam_no_conteudo(self):
        html = renderizar(
            '{% componente "card" titulo=t %}{{ x }}{% endcomponente %}', t="T", x="X1"
        )
        assert "X1" in html and ">T<" in html

    def test_parametro_invalido(self):
        with pytest.raises(TemplateSyntaxError):
            renderizar('{% componente "card" titulo %}{% endcomponente %}')


class TestQuery:
    def test_url_com_params(self, rf):
        request = rf.get("/?q=agua&page=2")
        html = renderizar("{% url_com_params page=3 %}", request=request)
        assert html == "?q=agua&amp;page=3"
        assert renderizar("{% url_com_params page='' %}", request=request) == "?q=agua"

    def test_campos_ocultos_query(self, rf):
        request = rf.get("/?q=agua&periodo=7d&cat=1&cat=2")
        html = renderizar('{% campos_ocultos_query excluir="periodo" %}', request=request)
        assert 'name="q" value="agua"' in html
        assert html.count('name="cat"') == 2
        assert "periodo" not in html
