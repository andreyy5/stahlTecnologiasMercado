"""Regras do catálogo: busca rápida e procura por código.

A importação por CSV fica em importacao.py; o tratamento de imagem, em imagens.py.
"""

from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When

from apps.core.texto import normalizar_busca

from .codigos import normalizar_codigo, parece_codigo_de_barras
from .models import Categoria, Produto, ProdutoEmbalagem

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


@dataclass(frozen=True)
class CodigoLido:
    """Resultado de um código bipado: o produto e quantas unidades ele vale."""

    produto: Produto
    quantidade: Decimal = Decimal("1")
    embalagem: ProdutoEmbalagem | None = None


def resolver_codigo(codigo, *, incluir_inativos: bool = False) -> CodigoLido | None:
    """Como produto_por_codigo, mas também reconhece o código de um fardo/caixa."""
    produto = produto_por_codigo(codigo, incluir_inativos=incluir_inativos)
    if produto is not None:
        return CodigoLido(produto)
    normalizado = normalizar_codigo(codigo)
    if not normalizado:
        return None
    embalagens = ProdutoEmbalagem.objects.select_related("produto__categoria").filter(
        codigo_barras=normalizado, ativa=True
    )
    if not incluir_inativos:
        embalagens = embalagens.filter(produto__ativo=True)
    embalagem = embalagens.first()
    if embalagem is None:
        return None
    return CodigoLido(embalagem.produto, embalagem.quantidade, embalagem)


def separar_multiplicador(texto) -> tuple[Decimal, str]:
    """ "3*7891234567895" → (3, "7891234567895"). Sem "*", a quantidade é 1."""
    texto = str(texto or "").strip()
    if "*" in texto:
        antes, _, depois = texto.partition("*")
        try:
            quantidade = Decimal(antes.strip().replace(",", "."))
        except ArithmeticError:
            return Decimal("1"), texto
        if quantidade > 0 and quantidade.is_finite():
            return quantidade, depois.strip()
    return Decimal("1"), texto


@dataclass
class Leitura:
    """O que o campo de leitura recebeu: um produto certo, opções pelo nome ou um código novo."""

    termo: str
    produto: Produto | None = None
    quantidade: Decimal = Decimal("1")
    embalagem: ProdutoEmbalagem | None = None
    opcoes: list[Produto] | None = None
    codigo_novo: str | None = None


def interpretar_leitura(texto, *, produto_pk=None, limite_opcoes: int = 8) -> Leitura:
    """Bipou ou digitou: aceita "3*código", código de fardo e busca por nome.

    Um único resultado pelo nome já vale como escolhido; vários viram opções.
    """
    multiplicador, termo = separar_multiplicador(texto)
    if produto_pk:
        produto = Produto.objects.ativos().filter(pk=produto_pk).first()
        return Leitura(termo, produto, multiplicador)
    lido = resolver_codigo(termo)
    if lido is not None:
        return Leitura(termo, lido.produto, multiplicador * lido.quantidade, lido.embalagem)
    opcoes = buscar_produtos(termo, limite=limite_opcoes) if termo else []
    if len(opcoes) == 1:
        return Leitura(termo, opcoes[0], multiplicador)
    codigo = normalizar_codigo(termo)
    novo = codigo if not opcoes and parece_codigo_de_barras(codigo) else None
    return Leitura(termo, quantidade=multiplicador, opcoes=opcoes, codigo_novo=novo)


def codigo_em_uso(codigo, *, produto=None, embalagem=None) -> str | None:
    """Diz quem já usa o código (produto ou embalagem), ignorando o próprio registro."""
    normalizado = normalizar_codigo(codigo)
    if not normalizado:
        return None
    produtos = Produto.objects.filter(codigo_barras=normalizado)
    if produto is not None and produto.pk:
        produtos = produtos.exclude(pk=produto.pk)
    if (outro := produtos.first()) is not None:
        return f"o produto “{outro.nome}”"
    embalagens = ProdutoEmbalagem.objects.select_related("produto").filter(
        codigo_barras=normalizado
    )
    if embalagem is not None and embalagem.pk:
        embalagens = embalagens.exclude(pk=embalagem.pk)
    if (outra := embalagens.first()) is not None:
        return f"a embalagem “{outra.rotulo}” de {outra.produto.nome}"
    return None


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
    filtro = Q()
    for palavra in palavras:
        filtro &= Q(nome_busca__contains=palavra)
    # Digitando o código (4+ dígitos): pedaços do código de barras também aparecem, para o
    # produto surgir na lista antes de o código estar completo.
    codigo = normalizar_codigo(texto)
    parte_do_codigo = codigo.isdigit() and len(codigo) >= 4
    if parte_do_codigo:
        filtro |= Q(codigo_barras__contains=codigo)
    produtos = produtos.filter(filtro)
    if exato is not None:
        produtos = produtos.exclude(pk=exato.pk)
    primeiro = [When(nome_busca__startswith=palavras[0], then=Value(0))]
    if parte_do_codigo:
        primeiro.insert(0, When(codigo_barras__startswith=codigo, then=Value(0)))
    produtos = produtos.annotate(
        prioridade=Case(*primeiro, default=Value(1), output_field=IntegerField())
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
