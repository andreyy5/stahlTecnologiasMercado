"""Estoque: o livro de movimentos é a fonte da verdade.

`Produto.estoque_atual` é só um cache e muda apenas por `services.registrar_movimento()`.
Nada aqui é apagado: entradas e inventários são cancelados, movimentos são estornados.
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from apps.catalogo.models import Categoria, Produto
from apps.core.models import ModeloBase
from apps.core.texto import limpar_espacos

ZERO = Decimal("0")


class Fornecedor(ModeloBase):
    nome = models.CharField("nome", max_length=120)
    telefone = models.CharField("telefone / WhatsApp", max_length=20, blank=True)
    documento = models.CharField("CNPJ ou CPF", max_length=18, blank=True)
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField("ativo", default=True)

    class Meta:
        verbose_name = "fornecedor"
        verbose_name_plural = "fornecedores"
        ordering = ["nome"]

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        self.nome = limpar_espacos(self.nome)
        super().save(*args, **kwargs)


class Entrada(ModeloBase):
    """Documento de compra. Rascunho não mexe no estoque; só a confirmação gera movimentos."""

    class Status(models.TextChoices):
        RASCUNHO = "rascunho", "Rascunho"
        CONFIRMADA = "confirmada", "Confirmada"
        CANCELADA = "cancelada", "Cancelada"

    fornecedor = models.ForeignKey(
        Fornecedor,
        verbose_name="fornecedor",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="entradas",
    )
    numero_nota = models.CharField("número da nota", max_length=30, blank=True)
    data = models.DateField("data da compra", default=timezone.localdate)
    status = models.CharField("situação", max_length=10, choices=Status, default=Status.RASCUNHO)
    valor_total = models.DecimalField("valor total", max_digits=12, decimal_places=2, default=ZERO)
    observacao = models.TextField("observação", blank=True)
    confirmada_em = models.DateTimeField("confirmada em", null=True, blank=True)
    confirmada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cancelada_em = models.DateTimeField("cancelada em", null=True, blank=True)
    cancelada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    motivo_cancelamento = models.TextField("motivo do cancelamento", blank=True)

    class Meta:
        verbose_name = "entrada de mercadorias"
        verbose_name_plural = "entradas de mercadorias"
        ordering = ["-data", "-pk"]

    def __str__(self):
        return f"Entrada nº {self.pk}"

    @property
    def editavel(self) -> bool:
        return self.status == self.Status.RASCUNHO


class ItemEntrada(models.Model):
    """Linha da entrada. Quantidade em unidades do produto (o fardo já vem multiplicado)."""

    entrada = models.ForeignKey(Entrada, on_delete=models.CASCADE, related_name="itens")
    produto = models.ForeignKey(Produto, verbose_name="produto", on_delete=models.PROTECT)
    quantidade = models.DecimalField(
        "quantidade", max_digits=12, decimal_places=3, validators=[MinValueValidator(ZERO)]
    )
    custo_unitario = models.DecimalField(
        "custo unitário", max_digits=12, decimal_places=4, default=ZERO
    )
    validade = models.DateField("validade", null=True, blank=True)
    lote = models.CharField("lote", max_length=30, blank=True)
    ordem = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "item da entrada"
        verbose_name_plural = "itens da entrada"
        ordering = ["-ordem", "-pk"]

    def __str__(self):
        return f"{self.produto} x {self.quantidade}"

    @property
    def total(self) -> Decimal:
        return (self.quantidade * self.custo_unitario).quantize(Decimal("0.01"))


class Inventario(ModeloBase):
    """Contagem física. Ao confirmar, cada diferença vira um movimento INVENTARIO."""

    class Status(models.TextChoices):
        ABERTO = "aberto", "Em contagem"
        CONFIRMADO = "confirmado", "Confirmado"
        CANCELADO = "cancelado", "Cancelado"

    descricao = models.CharField("descrição", max_length=80, blank=True)
    categoria = models.ForeignKey(
        Categoria,
        verbose_name="categoria",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="Deixe em branco para contar a loja toda.",
    )
    status = models.CharField("situação", max_length=10, choices=Status, default=Status.ABERTO)
    zerar_nao_contados = models.BooleanField("zerar os não contados", default=False)
    confirmado_em = models.DateTimeField("confirmado em", null=True, blank=True)
    confirmado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "inventário"
        verbose_name_plural = "inventários"
        ordering = ["-criado_em"]

    def __str__(self):
        return self.descricao or f"Inventário nº {self.pk}"

    @property
    def aberto(self) -> bool:
        return self.status == self.Status.ABERTO

    @property
    def escopo(self) -> str:
        return self.categoria.nome if self.categoria_id else "Loja toda"

    def produtos_do_escopo(self):
        produtos = Produto.objects.ativos()
        if self.categoria_id:
            produtos = produtos.filter(categoria_id=self.categoria_id)
        return produtos


class ItemInventario(models.Model):
    inventario = models.ForeignKey(Inventario, on_delete=models.CASCADE, related_name="itens")
    produto = models.ForeignKey(Produto, verbose_name="produto", on_delete=models.PROTECT)
    quantidade_contada = models.DecimalField(
        "quantidade contada", max_digits=12, decimal_places=3, validators=[MinValueValidator(ZERO)]
    )
    # Preenchidos na confirmação: o que o sistema tinha e a diferença lançada.
    quantidade_sistema = models.DecimalField(max_digits=12, decimal_places=3, null=True)
    diferenca = models.DecimalField(max_digits=12, decimal_places=3, null=True)
    contado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "item do inventário"
        verbose_name_plural = "itens do inventário"
        ordering = ["-contado_em"]
        constraints = [
            models.UniqueConstraint(
                fields=["inventario", "produto"], name="inventario_produto_unico"
            )
        ]

    def __str__(self):
        return f"{self.produto}: {self.quantidade_contada}"


class MovimentoEstoque(ModeloBase):
    """Uma linha do livro de estoque (kardex). Nunca é alterada nem apagada."""

    class Tipo(models.TextChoices):
        ENTRADA_COMPRA = "entrada_compra", "Entrada (compra)"
        ESTORNO_ENTRADA = "estorno_entrada", "Estorno de entrada"
        SAIDA_VENDA = "saida_venda", "Venda"
        ESTORNO_VENDA = "estorno_venda", "Estorno de venda"
        AJUSTE_POSITIVO = "ajuste_positivo", "Ajuste (+)"
        AJUSTE_NEGATIVO = "ajuste_negativo", "Ajuste (\N{MINUS SIGN})"
        PERDA_AVARIA = "perda_avaria", "Perda por avaria"
        PERDA_VENCIMENTO = "perda_vencimento", "Perda por vencimento"
        CONSUMO_INTERNO = "consumo_interno", "Consumo interno"
        DEVOLUCAO_FORNECEDOR = "devolucao_fornecedor", "Devolução ao fornecedor"
        INVENTARIO = "inventario", "Inventário"

    produto = models.ForeignKey(
        Produto, verbose_name="produto", on_delete=models.PROTECT, related_name="movimentos"
    )
    tipo = models.CharField("tipo", max_length=24, choices=Tipo)
    quantidade = models.DecimalField(
        "quantidade", max_digits=12, decimal_places=3, help_text="+ entra, - sai"
    )
    custo_unitario = models.DecimalField(
        "custo unitário", max_digits=12, decimal_places=4, default=ZERO
    )
    saldo_apos = models.DecimalField("saldo após", max_digits=12, decimal_places=3)
    custo_medio_apos = models.DecimalField(
        "custo médio após", max_digits=12, decimal_places=4, default=ZERO
    )
    motivo = models.CharField("motivo", max_length=200, blank=True)
    entrada = models.ForeignKey(
        Entrada, on_delete=models.PROTECT, null=True, blank=True, related_name="movimentos"
    )
    item_entrada = models.ForeignKey(
        ItemEntrada, on_delete=models.PROTECT, null=True, blank=True, related_name="movimentos"
    )
    inventario = models.ForeignKey(
        Inventario, on_delete=models.PROTECT, null=True, blank=True, related_name="movimentos"
    )
    venda = models.ForeignKey(
        "vendas.Venda",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="movimentos_estoque",
    )

    class Meta:
        verbose_name = "movimento de estoque"
        verbose_name_plural = "movimentos de estoque"
        ordering = ["-criado_em", "-pk"]
        indexes = [models.Index(fields=["produto", "-criado_em"], name="mov_produto_data")]

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.produto} {self.quantidade:+}"

    @property
    def valor(self) -> Decimal:
        return (abs(self.quantidade) * self.custo_unitario).quantize(Decimal("0.01"))


class LoteValidade(models.Model):
    """Saldo por validade de produtos com `controla_validade`. Sai primeiro o que vence antes."""

    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name="lotes")
    validade = models.DateField("validade")
    lote = models.CharField("lote", max_length=30, blank=True)
    quantidade_inicial = models.DecimalField(max_digits=12, decimal_places=3)
    quantidade_restante = models.DecimalField(max_digits=12, decimal_places=3)
    item_entrada = models.ForeignKey(
        ItemEntrada, on_delete=models.PROTECT, null=True, blank=True, related_name="lotes"
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "lote com validade"
        verbose_name_plural = "lotes com validade"
        ordering = ["validade", "pk"]
        indexes = [models.Index(fields=["produto", "validade"], name="lote_produto_validade")]

    def __str__(self):
        return f"{self.produto} vence {self.validade:%d/%m/%Y} ({self.quantidade_restante})"

    @property
    def dias_para_vencer(self) -> int:
        return (self.validade - timezone.localdate()).days

    @property
    def situacao(self) -> tuple[str, str, str]:
        """(tipo do badge, ícone, texto) para a tela."""
        dias = self.dias_para_vencer
        if dias < 0:
            return "perigo", "circle-alert", "Vencido"
        if dias == 0:
            return "perigo", "circle-alert", "Vence hoje"
        texto = "Vence amanhã" if dias == 1 else f"Vence em {dias} dias"
        return ("aviso" if dias <= 15 else "neutro"), "clock", texto
