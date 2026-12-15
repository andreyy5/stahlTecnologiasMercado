import pytest
from django.core.exceptions import ValidationError

from apps.catalogo.codigos import (
    digito_verificador,
    gtin_valido,
    normalizar_codigo,
    parece_codigo_de_barras,
    validar_codigo_barras,
)

# Códigos reais com dígito verificador conhecido.
EAN13 = "7894900011517"  # refrigerante (EAN-13)
EAN8 = "96385074"
UPCA = "036000291452"
GTIN14 = "17894900011514"


@pytest.mark.parametrize("codigo", [EAN13, EAN8, UPCA, GTIN14])
def test_codigos_validos(codigo):
    assert gtin_valido(codigo)
    validar_codigo_barras(codigo)


def test_digito_verificador():
    assert digito_verificador(EAN13[:-1]) == int(EAN13[-1])
    assert digito_verificador(UPCA[:-1]) == int(UPCA[-1])


def test_digito_errado_e_recusado():
    errado = EAN13[:-1] + str((int(EAN13[-1]) + 1) % 10)
    with pytest.raises(ValidationError) as erro:
        validar_codigo_barras(errado)
    assert erro.value.code == "codigo_digito"


@pytest.mark.parametrize(
    ("valor", "codigo_erro"),
    [("ABC12345", "codigo_nao_numerico"), ("1234567", "codigo_tamanho"),
     ("123456789012345", "codigo_tamanho")],
)  # fmt: skip
def test_formatos_invalidos(valor, codigo_erro):
    with pytest.raises(ValidationError) as erro:
        validar_codigo_barras(valor)
    assert erro.value.code == codigo_erro


def test_tamanhos_fora_do_gtin_nao_conferem_digito():
    # 9 a 11 dígitos não são GTIN: aceitos sem conferir o último número.
    validar_codigo_barras("123456789")


def test_vazio_passa():
    validar_codigo_barras("")
    validar_codigo_barras(None)


def test_normaliza_espacos_e_hifens():
    assert normalizar_codigo(" 789-490 0011517 ") == EAN13


def test_upca_vira_ean13():
    assert normalizar_codigo(UPCA) == "0" + UPCA


def test_gtin14_com_zero_vira_ean13():
    assert normalizar_codigo("0" + EAN13) == EAN13


def test_gtin14_com_indicador_fica_igual():
    assert normalizar_codigo(GTIN14) == GTIN14


def test_parece_codigo_de_barras():
    assert parece_codigo_de_barras(EAN13)
    assert not parece_codigo_de_barras("123")
    assert not parece_codigo_de_barras("agua 500")
