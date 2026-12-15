from decimal import Decimal

import factory

from apps.catalogo.codigos import digito_verificador
from apps.catalogo.models import Categoria, Produto


def ean13(numero: int, prefixo: str = "789") -> str:
    """EAN-13 válido (com dígito verificador) a partir de um número: ean13(1) -> '789000000001?'."""
    corpo = f"{prefixo}{numero:0{12 - len(prefixo)}d}"
    return corpo + str(digito_verificador(corpo))


class CategoriaFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Categoria

    nome = factory.Sequence(lambda n: f"Categoria {n}")
    cor = Categoria.Cor.AZUL


class ProdutoFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Produto

    nome = factory.Sequence(lambda n: f"Produto {n}")
    codigo_barras = factory.Sequence(lambda n: ean13(n + 1))
    preco_venda = Decimal("5.00")
    categoria = factory.SubFactory(CategoriaFactory)
