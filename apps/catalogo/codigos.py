"""Códigos de barras (GTIN): normalização e validação do dígito verificador.

Formatos aceitos: só dígitos, de 8 a 14. Nos formatos GTIN (EAN-8, UPC-A, EAN-13 e
GTIN-14) o último dígito é conferido, o que barra leitura errada da câmera ou digitação.

Normalização: o mesmo produto pode chegar com tamanhos diferentes conforme o leitor.
  - UPC-A (12 dígitos) vira EAN-13 com um 0 na frente;
  - GTIN-14 que começa com 0 vira o EAN-13 correspondente.
O dígito verificador não muda nesses casos (o zero à esquerda tem peso nulo).
"""

from django.core.exceptions import ValidationError

TAMANHOS_GTIN = (8, 12, 13, 14)
TAMANHO_MINIMO = 8
TAMANHO_MAXIMO = 14


def normalizar_codigo(texto) -> str:
    """Tira espaços, hífens e pontos; ajusta UPC-A e GTIN-14 para EAN-13."""
    codigo = "".join(str(texto or "").split()).replace("-", "").replace(".", "")
    if not codigo.isdigit():
        return codigo
    if len(codigo) == 12:
        return "0" + codigo
    if len(codigo) == 14 and codigo.startswith("0"):
        return codigo[1:]
    return codigo


def digito_verificador(corpo: str) -> int:
    """Dígito verificador GTIN de `corpo` (o código sem o último dígito)."""
    soma = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(corpo)))
    return (10 - soma % 10) % 10


def gtin_valido(codigo: str) -> bool:
    return (
        codigo.isdigit()
        and len(codigo) in TAMANHOS_GTIN
        and digito_verificador(codigo[:-1]) == int(codigo[-1])
    )


def parece_codigo_de_barras(texto) -> bool:
    """True se o texto tem cara de código bipado (só dígitos, de 8 a 14)."""
    codigo = normalizar_codigo(texto)
    return codigo.isdigit() and TAMANHO_MINIMO <= len(codigo) <= TAMANHO_MAXIMO


def validar_codigo_barras(valor) -> None:
    codigo = normalizar_codigo(valor)
    if not codigo:
        return
    if not codigo.isdigit():
        raise ValidationError("O código de barras deve ter só números.", code="codigo_nao_numerico")
    if not TAMANHO_MINIMO <= len(codigo) <= TAMANHO_MAXIMO:
        raise ValidationError(
            "O código de barras deve ter de 8 a 14 números.", code="codigo_tamanho"
        )
    if len(codigo) in TAMANHOS_GTIN and not gtin_valido(codigo):
        raise ValidationError(
            "Código inválido: o último dígito não confere. Bipe de novo ou confira os números.",
            code="codigo_digito",
        )
