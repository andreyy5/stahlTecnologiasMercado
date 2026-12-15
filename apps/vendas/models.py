"""Vendas do PDV. Nada se apaga: venda errada é cancelada (com estorno), nunca excluída.

Os itens e pagamentos guardam uma cópia (snapshot) de preço, custo e taxa do momento da
venda: mudar o cadastro depois não altera o passado.
"""

from decimal import Decimal

from django.conf import settings
from django.db import models

from apps.catalogo.models import Produto
from apps.clientes.models import Cliente
from apps.core.models import ModeloBase
from apps.financeiro.models import CaixaSessao, FormaPagamento

ZERO = Decimal("0")


def _dinheiro(nome, **extra):
    return models.DecimalField(nome, max_digits=12, decimal_places=2, default=ZERO, **extra)


class Venda(ModeloBase):
    class Status(models.TextChoices):
        FINALIZADA = "finalizada", "Finalizada"
        CANCELADA = "cancelada", "Cancelada"

    # O PDV gera uma chave por venda: se a mesma venda chegar duas vezes (rede instável,
    # clique duplo), a segunda devolve a primeira em vez de duplicar.
    chave = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    caixa_sessao = models.ForeignKey(
        CaixaSessao, verbose_name="caixa", on_delete=models.PROTECT, related_name="vendas"
    )
    operador = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="operador",
        on_delete=models.PROTECT,
        related_name="vendas",
    )
    cliente = models.ForeignKey(
        Cliente,
        verbose_name="cliente",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="vendas",
    )
    status = models.CharField("situação", max_length=12, choices=Status, default=Status.FINALIZADA)
    subtotal = _dinheiro("subtotal")
    desconto = _dinheiro("desconto")
    total = _dinheiro("total")
    troco = _dinheiro("troco")
    desconto_autorizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    finalizada_em = models.DateTimeField("finalizada em", db_index=True)
    cancelada_em = models.DateTimeField("cancelada em", null=True, blank=True)
    cancelada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    motivo_cancelamento = models.CharField("motivo do cancelamento", max_length=200, blank=True)

    class Meta:
        verbose_name = "venda"
        verbose_name_plural = "vendas"
        ordering = ["-finalizada_em", "-pk"]

    def __str__(self):
        return f"Venda nº {self.numero}"

    @property
    def numero(self) -> int:
        return self.pk

    @property
    def cancelada(self) -> bool:
        return self.status == self.Status.CANCELADA


class ItemVenda(models.Model):
    venda = models.ForeignKey(Venda, on_delete=models.PROTECT, related_name="itens")
    produto = models.ForeignKey(
        Produto,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="itens_venda",
        help_text="Vazio no item avulso (não mexe no estoque).",
    )
    descricao = models.CharField("descrição", max_length=120)
    unidade = models.CharField("unidade", max_length=3, default="UN")
    quantidade = models.DecimalField("quantidade", max_digits=12, decimal_places=3)
    preco_unitario = models.DecimalField("preço unitário", max_digits=12, decimal_places=2)
    custo_unitario = models.DecimalField(
        "custo unitário", max_digits=12, decimal_places=4, default=ZERO
    )
    desconto = _dinheiro("desconto")
    total = _dinheiro("total")

    class Meta:
        verbose_name = "item da venda"
        verbose_name_plural = "itens da venda"
        ordering = ["pk"]

    def __str__(self):
        return f"{self.quantidade} x {self.descricao}"

    @property
    def avulso(self) -> bool:
        return self.produto_id is None

    @property
    def custo_total(self) -> Decimal:
        return (self.custo_unitario * self.quantidade).quantize(Decimal("0.01"))


class Pagamento(models.Model):
    venda = models.ForeignKey(Venda, on_delete=models.PROTECT, related_name="pagamentos")
    forma = models.ForeignKey(FormaPagamento, on_delete=models.PROTECT, related_name="+")
    valor = _dinheiro("valor", help_text="O que o cliente entregou nesta forma.")
    troco = _dinheiro("troco")
    parcelas = models.PositiveSmallIntegerField("parcelas", default=1)
    bandeira = models.CharField("bandeira", max_length=10, blank=True)
    taxa_percentual = models.DecimalField("taxa (%)", max_digits=5, decimal_places=2, default=ZERO)
    taxa_valor = _dinheiro("taxa")
    valor_liquido = _dinheiro("valor líquido")
    previsao_recebimento = models.DateField("previsão de recebimento")

    class Meta:
        verbose_name = "pagamento"
        verbose_name_plural = "pagamentos"
        ordering = ["pk"]

    def __str__(self):
        return f"{self.forma}: {self.valor}"

    @property
    def valor_aplicado(self) -> Decimal:
        """O que ficou na venda (o entregue menos o troco)."""
        return self.valor - self.troco
