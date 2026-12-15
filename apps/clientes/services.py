"""Regras de clientes: busca, cadastro rápido do PDV e números da ficha do cliente."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from django.db.models import Count, Max, Q, Sum

from apps.core.texto import normalizar_busca

from .models import Cliente, so_digitos

ZERO = Decimal("0")
LIMITE_BUSCA = 12
# A partir de 4 dígitos, o termo também procura no telefone.
DIGITOS_MIN_TELEFONE = 4


def filtro_por_termo(termo) -> Q:
    """Todas as palavras no nome/apelido (sem acento), ou um pedaço do telefone."""
    texto = str(termo or "").strip()
    palavras = normalizar_busca(texto).split()
    if not palavras:
        return Q()
    filtro = Q()
    for palavra in palavras:
        filtro &= Q(nome_busca__contains=palavra)
    digitos = so_digitos(texto)
    if len(digitos) >= DIGITOS_MIN_TELEFONE and not any(c.isalpha() for c in texto):
        filtro |= Q(telefone_busca__contains=digitos)
    return filtro


def buscar_clientes(termo, *, limite: int = LIMITE_BUSCA) -> list[Cliente]:
    """Clientes ativos para o PDV e a busca global. Nome que começa com o termo vem antes."""
    filtro = filtro_por_termo(termo)
    if not filtro:
        return []
    clientes = Cliente.objects.filter(ativo=True).filter(filtro)
    primeira = normalizar_busca(termo).split()[0]
    inicio = list(clientes.filter(nome_busca__startswith=primeira)[:limite])
    resto = clientes.exclude(pk__in=[c.pk for c in inicio])[: max(limite - len(inicio), 0)]
    return inicio + list(resto)


def telefone_em_uso(telefone, *, cliente=None) -> Cliente | None:
    """Outro cliente ativo com o mesmo telefone (evita cadastro duplicado no PDV)."""
    digitos = so_digitos(telefone)
    if len(digitos) < 8:
        return None
    outros = Cliente.objects.filter(telefone_busca=digitos, ativo=True)
    if cliente is not None and cliente.pk:
        outros = outros.exclude(pk=cliente.pk)
    return outros.first()


def definir_ativo(cliente: Cliente, ativo: bool) -> None:
    """Cliente nunca é apagado: inativo some da busca do PDV, mas o histórico fica."""
    cliente.ativo = ativo
    cliente.save(update_fields=["ativo", "atualizado_em"])


@dataclass
class ProdutoPreferido:
    descricao: str
    produto_id: int | None
    quantidade: Decimal
    total: Decimal


@dataclass
class Estatisticas:
    compras: int = 0
    total_gasto: Decimal = ZERO
    ultima_compra: datetime | None = None
    primeira_compra: datetime | None = None
    preferidos: list[ProdutoPreferido] = field(default_factory=list)

    @property
    def ticket_medio(self) -> Decimal:
        if not self.compras:
            return ZERO
        return (self.total_gasto / self.compras).quantize(Decimal("0.01"))


def estatisticas_cliente(cliente: Cliente, *, limite_preferidos: int = 5) -> Estatisticas:
    """Números da ficha do cliente. Só vendas finalizadas contam (canceladas ficam de fora)."""
    from apps.vendas.models import ItemVenda, Venda

    vendas = Venda.objects.filter(cliente=cliente, status=Venda.Status.FINALIZADA)
    resumo = vendas.aggregate(
        compras=Count("pk"),
        total=Sum("total"),
        ultima=Max("finalizada_em"),
    )
    primeira = vendas.order_by("finalizada_em").values_list("finalizada_em", flat=True).first()
    itens = (
        ItemVenda.objects.filter(venda__in=vendas)
        .values("produto_id", "descricao")
        .annotate(qtd=Sum("quantidade"), valor=Sum("total"))
        .order_by("-qtd", "-valor", "descricao")[:limite_preferidos]
    )
    return Estatisticas(
        compras=resumo["compras"] or 0,
        total_gasto=resumo["total"] or ZERO,
        ultima_compra=resumo["ultima"],
        primeira_compra=primeira,
        preferidos=[
            ProdutoPreferido(i["descricao"], i["produto_id"], i["qtd"], i["valor"]) for i in itens
        ],
    )
