"""Regras do catálogo: busca rápida e procura por código.

A importação por CSV fica em importacao.py; o tratamento de imagem, em imagens.py.
"""

from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When

from apps.core.texto import normalizar_busca

from .codigos import normalizar_codigo
from .models import Categoria, Produto

LIMITE_BUSCA = 20
# Códigos internos são curtos; acima disso o número só pode ser código de barras.
DIGITOS_MAX_CODIGO_INTERNO = 7


def produto_por_codigo(codigo, *, incluir_inativos: bool = False) -> Produto | None:
    """Produto pelo código de barras ou, se não houver, pelo código interno."""
    normalizado = normalizar_codigo(codigo)
    if not normalizado:
        return None
    produtos = Produto.objects.select_related("categoria")
    if not incluir_inativos:
        produtos = produtos.ativos()
    encontrado = produtos.filter(codigo_barras=normalizado).first()
    if encontrado is None and _pode_ser_codigo_interno(normalizado):
        encontrado = produtos.filter(codigo_interno=int(normalizado)).first()
    return encontrado


def buscar_produtos(
    termo, *, limite: int = LIMITE_BUSCA, incluir_inativos: bool = False
) -> list[Produto]:
    """Busca para o caixa, a busca global e os cadastros.

    1. Código exato (barras ou interno) vem primeiro.
    2. Depois, produtos cujo nome contém todas as palavras digitadas, sem ligar para
       acento ou maiúsculas ("agua 500" acha "Água Mineral 500 ml"). Nomes que começam
       com a primeira palavra e favoritos do PDV sobem na lista.
    """
    texto = str(termo or "").strip()
    palavras = normalizar_busca(texto).split()
    if not palavras:
        return []

    resultado: list[Produto] = []
    exato = produto_por_codigo(texto, incluir_inativos=incluir_inativos)
    if exato is not None:
        resultado.append(exato)

    produtos = Produto.objects.select_related("categoria")
    if not incluir_inativos:
        produtos = produtos.ativos()
    for palavra in palavras:
        produtos = produtos.filter(nome_busca__contains=palavra)
    if exato is not None:
        produtos = produtos.exclude(pk=exato.pk)
    produtos = produtos.annotate(
        prioridade=Case(
            When(nome_busca__startswith=palavras[0], then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        )
    ).order_by("prioridade", "-favorito_pdv", "nome")

    resultado.extend(produtos[: max(limite - len(resultado), 0)])
    return resultado


def filtro_por_termo(termo) -> Q:
    """Filtro da lista de produtos: todas as palavras no nome, ou o código.

    Números a partir de 4 dígitos também acham pedaços do código de barras.
    """
    texto = str(termo or "").strip()
    palavras = normalizar_busca(texto).split()
    if not palavras:
        return Q()
    filtro = Q()
    for palavra in palavras:
        filtro &= Q(nome_busca__contains=palavra)
    codigo = normalizar_codigo(texto)
    if codigo.isdigit():
        filtro |= Q(codigo_barras=codigo)
        if len(codigo) >= 4:
            filtro |= Q(codigo_barras__contains=codigo)
        if _pode_ser_codigo_interno(codigo):
            filtro |= Q(codigo_interno=int(codigo))
    return filtro


def definir_ativo(produto: Produto, ativo: bool) -> None:
    """Inativa ou reativa. Produto nunca é apagado: inativo sai do PDV e da busca."""
    produto.ativo = ativo
    produto.save(update_fields=["ativo", "atualizado_em"])


def definir_favorito(produto: Produto, favorito: bool) -> None:
    produto.favorito_pdv = favorito
    produto.save(update_fields=["favorito_pdv", "atualizado_em"])


@transaction.atomic
def mover_categoria(categoria: Categoria, direcao: str) -> None:
    """Sobe ou desce a categoria uma posição (ordem dos chips no PDV e dos filtros)."""
    categorias = list(Categoria.objects.select_for_update().order_by("ordem", "nome"))
    posicao = next(i for i, c in enumerate(categorias) if c.pk == categoria.pk)
    vizinha = posicao - 1 if direcao == "cima" else posicao + 1
    if 0 <= vizinha < len(categorias):
        categorias[posicao], categorias[vizinha] = categorias[vizinha], categorias[posicao]
    for ordem, item in enumerate(categorias, start=1):
        item.ordem = ordem
    Categoria.objects.bulk_update(categorias, ["ordem"])


def _pode_ser_codigo_interno(codigo: str) -> bool:
    return codigo.isdigit() and len(codigo) <= DIGITOS_MAX_CODIGO_INTERNO and int(codigo) > 0
