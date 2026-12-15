"""Financeiro: formas de pagamento, taxas de cartão, sessões de caixa e despesas.

Nada se apaga: taxa sai de uso encerrando a vigência; forma de pagamento é desativada;
sessão de caixa é fechada (com a conferência guardada); despesa é cancelada (com estorno
se o dinheiro saiu da gaveta).
"""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.catalogo.models import Categoria
from apps.core.models import ModeloBase
from apps.core.texto import limpar_espacos

ZERO = Decimal("0")
DINHEIRO_MIN = [MinValueValidator(Decimal("0.01"))]


class FormaPagamento(ModeloBase):
    class Tipo(models.TextChoices):
        DINHEIRO = "dinheiro", "Dinheiro"
        PIX = "pix", "Pix"
        DEBITO = "debito", "Cartão de débito"
        CREDITO = "credito", "Cartão de crédito"
        OUTRO = "outro", "Outro"

    nome = models.CharField("nome", max_length=40)
    tipo = models.CharField("tipo", max_length=10, choices=Tipo)
    ativa = models.BooleanField("ativa", default=True)
    ordem = models.PositiveSmallIntegerField("ordem", default=0)
    gera_troco = models.BooleanField(
        "dá troco", default=False, help_text="Só dinheiro: o cliente pode pagar a mais."
    )
    entra_no_caixa_fisico = models.BooleanField(
        "entra na gaveta", default=False, help_text="Só dinheiro: conta no valor da gaveta."
    )
    parcelas_max = models.PositiveSmallIntegerField(
        "parcelas (máximo)",
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(24)],
        help_text="Crédito parcelado. Para as outras formas, deixe 1.",
    )
    atalho = models.CharField(
        "tecla de atalho no PDV", max_length=3, blank=True, help_text="Ex.: 1, 2, F5."
    )

    class Meta:
        verbose_name = "forma de pagamento"
        verbose_name_plural = "formas de pagamento"
        ordering = ["ordem", "nome"]

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        self.nome = limpar_espacos(self.nome)
        if self.tipo != self.Tipo.DINHEIRO:
            self.gera_troco = False
            self.entra_no_caixa_fisico = False
        if self.tipo != self.Tipo.CREDITO:
            self.parcelas_max = 1
        super().save(*args, **kwargs)

    @property
    def e_cartao(self) -> bool:
        return self.tipo in (self.Tipo.DEBITO, self.Tipo.CREDITO)


class TaxaCartao(ModeloBase):
    """Taxa da maquininha. A mais específica (bandeira/maquininha) e mais recente vence."""

    class Bandeira(models.TextChoices):
        TODAS = "", "Todas"
        VISA = "visa", "Visa"
        MASTER = "master", "Mastercard"
        ELO = "elo", "Elo"
        HIPER = "hiper", "Hipercard"
        AMEX = "amex", "American Express"
        OUTRA = "outra", "Outra"

    forma = models.ForeignKey(
        FormaPagamento,
        verbose_name="forma de pagamento",
        on_delete=models.PROTECT,
        related_name="taxas",
        limit_choices_to={"tipo__in": ["debito", "credito"]},
    )
    bandeira = models.CharField("bandeira", max_length=10, choices=Bandeira, blank=True)
    maquininha = models.CharField(
        "maquininha", max_length=40, blank=True, help_text="Deixe em branco se só há uma."
    )
    parcelas_de = models.PositiveSmallIntegerField(
        "parcelas de", default=1, validators=[MinValueValidator(1)]
    )
    parcelas_ate = models.PositiveSmallIntegerField(
        "até", default=1, validators=[MinValueValidator(1)]
    )
    percentual = models.DecimalField(
        "taxa (%)",
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(ZERO), MaxValueValidator(Decimal("100"))],
    )
    tarifa_fixa = models.DecimalField(
        "tarifa fixa por venda",
        max_digits=12,
        decimal_places=2,
        default=ZERO,
        validators=[MinValueValidator(ZERO)],
    )
    prazo_recebimento_dias = models.PositiveSmallIntegerField(
        "dias para o dinheiro cair", default=0, help_text="0 = cai na hora."
    )
    vigencia_inicio = models.DateField("vale a partir de", default=timezone.localdate)
    vigencia_fim = models.DateField(
        "vale até", null=True, blank=True, help_text="Em branco: sem data para acabar."
    )

    class Meta:
        verbose_name = "taxa de cartão"
        verbose_name_plural = "taxas de cartão"
        ordering = ["forma__ordem", "bandeira", "parcelas_de", "-vigencia_inicio"]

    def __str__(self):
        return f"{self.forma} {self.descricao_parcelas}: {self.percentual}%"

    @property
    def descricao_parcelas(self) -> str:
        if self.parcelas_de == self.parcelas_ate:
            return "à vista" if self.parcelas_de == 1 else f"{self.parcelas_de}x"
        return f"{self.parcelas_de}x a {self.parcelas_ate}x"

    @property
    def vigente(self) -> bool:
        hoje = timezone.localdate()
        return self.vigencia_inicio <= hoje and (
            self.vigencia_fim is None or self.vigencia_fim >= hoje
        )


class CaixaSessao(ModeloBase):
    """Turno de caixa de um operador: abertura, movimentos e fechamento com conferência."""

    class Status(models.TextChoices):
        ABERTO = "aberto", "Aberto"
        FECHADO = "fechado", "Fechado"

    operador = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="operador",
        on_delete=models.PROTECT,
        related_name="caixas",
    )
    status = models.CharField("situação", max_length=10, choices=Status, default=Status.ABERTO)
    aberto_em = models.DateTimeField("aberto em", default=timezone.now)
    valor_abertura = models.DecimalField(
        "fundo de troco",
        max_digits=12,
        decimal_places=2,
        default=ZERO,
        validators=[MinValueValidator(ZERO)],
    )
    fechado_em = models.DateTimeField("fechado em", null=True, blank=True)
    fechado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    total_esperado = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    total_informado = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    diferenca = models.DecimalField(
        "diferença", max_digits=12, decimal_places=2, null=True, blank=True
    )
    observacao = models.TextField("observação", blank=True)

    class Meta:
        verbose_name = "sessão de caixa"
        verbose_name_plural = "sessões de caixa"
        ordering = ["-aberto_em"]
        constraints = [
            models.UniqueConstraint(
                fields=["operador"],
                condition=Q(status="aberto"),
                name="um_caixa_aberto_por_operador",
                violation_error_message="Este operador já tem um caixa aberto.",
            )
        ]

    def __str__(self):
        return f"Caixa nº {self.pk} ({self.operador})"

    @property
    def aberto(self) -> bool:
        return self.status == self.Status.ABERTO


class MovimentoCaixa(ModeloBase):
    """Dinheiro que entra ou sai da sessão sem ser venda. Valor sempre positivo."""

    class Tipo(models.TextChoices):
        SUPRIMENTO = "suprimento", "Suprimento"
        SANGRIA = "sangria", "Sangria"
        DESPESA = "despesa", "Despesa paga pela gaveta"
        DEVOLUCAO = "devolucao", "Devolução de venda cancelada"
        ESTORNO_DESPESA = "estorno_despesa", "Estorno de despesa cancelada"

    sessao = models.ForeignKey(CaixaSessao, on_delete=models.PROTECT, related_name="movimentos")
    tipo = models.CharField("tipo", max_length=20, choices=Tipo)
    forma = models.ForeignKey(
        FormaPagamento,
        verbose_name="forma",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="Suprimento, sangria e despesa são sempre em dinheiro.",
    )
    valor = models.DecimalField("valor", max_digits=12, decimal_places=2, validators=DINHEIRO_MIN)
    descricao = models.CharField("descrição", max_length=200, blank=True)

    class Meta:
        verbose_name = "movimento de caixa"
        verbose_name_plural = "movimentos de caixa"
        ordering = ["-criado_em", "-pk"]

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.valor}"

    @property
    def sinal(self) -> int:
        return -1 if self.tipo in SAIDAS_CAIXA else 1


# ESTORNO_DESPESA é entrada: o dinheiro da despesa cancelada volta para a gaveta.
SAIDAS_CAIXA = (
    MovimentoCaixa.Tipo.SANGRIA,
    MovimentoCaixa.Tipo.DESPESA,
    MovimentoCaixa.Tipo.DEVOLUCAO,
)


class ConferenciaForma(models.Model):
    """Linha da conferência do fechamento: esperado x informado, por forma de pagamento."""

    sessao = models.ForeignKey(CaixaSessao, on_delete=models.PROTECT, related_name="conferencias")
    forma = models.ForeignKey(FormaPagamento, on_delete=models.PROTECT, related_name="+")
    esperado = models.DecimalField(max_digits=12, decimal_places=2)
    informado = models.DecimalField(max_digits=12, decimal_places=2)
    diferenca = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        verbose_name = "conferência por forma"
        verbose_name_plural = "conferências por forma"
        ordering = ["forma__ordem"]
        constraints = [
            models.UniqueConstraint(fields=["sessao", "forma"], name="conferencia_forma_unica")
        ]

    def __str__(self):
        return f"{self.forma}: {self.informado} (esperado {self.esperado})"


# --------------------------------------------------------------------------------------
# Despesas (contas a pagar)
# --------------------------------------------------------------------------------------

ANEXO_EXTENSOES = ["pdf", "jpg", "jpeg", "png", "webp"]
ANEXO_TAMANHO_MAX = 5 * 1024 * 1024


def validar_tamanho_anexo(arquivo):
    if arquivo and arquivo.size > ANEXO_TAMANHO_MAX:
        raise ValidationError("O arquivo passa de 5 MB. Tire uma foto menor ou use o PDF.")


class CategoriaDespesa(ModeloBase):
    class Tipo(models.TextChoices):
        FIXA = "fixa", "Fixa"
        VARIAVEL = "variavel", "Variável"

    nome = models.CharField("nome", max_length=60, unique=True)
    tipo = models.CharField(
        "tipo",
        max_length=10,
        choices=Tipo,
        default=Tipo.VARIAVEL,
        help_text="Fixa: o valor quase não muda de um mês para o outro (aluguel, internet).",
    )
    cor = models.CharField("cor", max_length=10, choices=Categoria.Cor, default=Categoria.Cor.CINZA)
    ordem = models.PositiveSmallIntegerField("ordem", default=0)
    ativa = models.BooleanField("ativa", default=True)

    class Meta:
        verbose_name = "categoria de despesa"
        verbose_name_plural = "categorias de despesa"
        ordering = ["ordem", "nome"]

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        self.nome = limpar_espacos(self.nome)
        super().save(*args, **kwargs)


class Despesa(ModeloBase):
    """Conta a pagar. Paga pela gaveta (gera MovimentoCaixa) ou por fora (conta, Pix...).

    Recorrente: a despesa "modelo" tem recorrencia=MENSAL e gera uma cópia por mês
    (services.gerar_recorrentes), ligadas a ela por recorrencia_origem.
    """

    class Origem(models.TextChoices):
        CAIXA = "caixa", "Gaveta do caixa"
        CONTA = "conta", "Por fora do caixa"

    class Recorrencia(models.TextChoices):
        NENHUMA = "", "Não se repete"
        MENSAL = "mensal", "Todo mês"

    class Situacao(models.TextChoices):
        A_VENCER = "a_vencer", "A vencer"
        VENCIDA = "vencida", "Vencida"
        PAGA = "paga", "Paga"
        CANCELADA = "cancelada", "Cancelada"

    descricao = models.CharField("descrição", max_length=120)
    categoria = models.ForeignKey(
        CategoriaDespesa,
        verbose_name="categoria",
        on_delete=models.PROTECT,
        related_name="despesas",
    )
    valor = models.DecimalField("valor", max_digits=12, decimal_places=2, validators=DINHEIRO_MIN)
    vencimento = models.DateField("vencimento", default=timezone.localdate, db_index=True)
    fornecedor = models.ForeignKey(
        "estoque.Fornecedor",
        verbose_name="fornecedor",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="despesas",
    )
    entrada = models.ForeignKey(
        "estoque.Entrada",
        verbose_name="entrada de mercadoria",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="despesas",
    )
    observacao = models.TextField("observação", blank=True)
    anexo = models.FileField(
        "anexo (boleto, nota, recibo)",
        upload_to="despesas/%Y/%m/",
        blank=True,
        validators=[
            FileExtensionValidator(ANEXO_EXTENSOES),
            validar_tamanho_anexo,
        ],
        help_text="PDF ou foto, até 5 MB.",
    )
    recorrencia = models.CharField(
        "repetir", max_length=10, choices=Recorrencia, default=Recorrencia.NENHUMA, blank=True
    )
    recorrencia_origem = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="repeticoes"
    )
    # Pagamento
    pago_em = models.DateField("pago em", null=True, blank=True, db_index=True)
    pago_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    origem = models.CharField("pago com", max_length=10, choices=Origem, blank=True)
    forma = models.ForeignKey(
        FormaPagamento,
        verbose_name="forma de pagamento",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    movimento_caixa = models.OneToOneField(
        MovimentoCaixa, on_delete=models.PROTECT, null=True, blank=True, related_name="despesa"
    )
    # Cancelamento
    cancelada_em = models.DateTimeField("cancelada em", null=True, blank=True)
    cancelada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    motivo_cancelamento = models.CharField("motivo do cancelamento", max_length=200, blank=True)
    estorno_caixa = models.OneToOneField(
        MovimentoCaixa,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="despesa_estornada",
    )

    class Meta:
        verbose_name = "despesa"
        verbose_name_plural = "despesas"
        ordering = ["vencimento", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["recorrencia_origem", "vencimento"],
                name="uma_repeticao_por_vencimento",
            )
        ]

    def __str__(self):
        return self.descricao

    def save(self, *args, **kwargs):
        self.descricao = limpar_espacos(self.descricao)
        super().save(*args, **kwargs)

    @property
    def paga(self) -> bool:
        return self.pago_em is not None

    @property
    def cancelada(self) -> bool:
        return self.cancelada_em is not None

    @property
    def situacao(self) -> str:
        if self.cancelada:
            return self.Situacao.CANCELADA
        if self.paga:
            return self.Situacao.PAGA
        if self.vencimento < timezone.localdate():
            return self.Situacao.VENCIDA
        return self.Situacao.A_VENCER

    def get_situacao_display(self) -> str:
        return self.Situacao(self.situacao).label

    @property
    def recorrente(self) -> bool:
        return self.recorrencia == self.Recorrencia.MENSAL
