from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import IntegrityError, models, transaction
from django.db.models import F, Max, Q
from django.db.models.functions import Lower

from apps.core.models import ModeloBase
from apps.core.texto import limpar_espacos, normalizar_busca

from .codigos import normalizar_codigo, validar_codigo_barras


class Categoria(ModeloBase):
    class Cor(models.TextChoices):
        # Cada cor é um token (--cat-<cor>) com versão clara e escura em static/css/input.css.
        # Sem vermelho de propósito: no tema escuro o vermelho é o destaque e o sinal de erro.
        CINZA = "cinza", "Cinza"
        GRAFITE = "grafite", "Grafite"
        AZUL = "azul", "Azul"
        INDIGO = "indigo", "Índigo"
        CIANO = "ciano", "Ciano"
        VERDE = "verde", "Verde"
        LIMA = "lima", "Lima"
        AMBAR = "ambar", "Âmbar"
        LARANJA = "laranja", "Laranja"
        MARROM = "marrom", "Marrom"
        ROSA = "rosa", "Rosa"
        FUCSIA = "fucsia", "Fúcsia"
        ROXO = "roxo", "Roxo"

    nome = models.CharField("nome", max_length=60)
    cor = models.CharField("cor", max_length=10, choices=Cor, default=Cor.CINZA)
    ordem = models.PositiveSmallIntegerField("ordem", default=0)
    ativa = models.BooleanField(
        "ativo", default=True, help_text="Grupos inativos somem dos filtros e do PDV."
    )

    class Meta:
        verbose_name = "grupo"
        verbose_name_plural = "grupos"
        ordering = ["ordem", "nome"]
        constraints = [
            models.UniqueConstraint(
                Lower("nome"),
                name="catalogo_categoria_nome_unico",
                violation_error_message="Já existe um grupo com esse nome.",
            )
        ]

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        self.nome = limpar_espacos(self.nome)
        if self._state.adding and not self.ordem:
            self.ordem = (Categoria.objects.aggregate(m=Max("ordem"))["m"] or 0) + 1
        super().save(*args, **kwargs)


class ProdutoQuerySet(models.QuerySet):
    def ativos(self):
        return self.filter(ativo=True)

    def abaixo_do_minimo(self):
        """Estoque no mínimo ou abaixo dele (só para quem tem mínimo definido), ou negativo."""
        return self.filter(
            Q(estoque_minimo__gt=0, estoque_atual__lte=F("estoque_minimo")) | Q(estoque_atual__lt=0)
        )

    def sem_codigo(self):
        return self.filter(codigo_barras__isnull=True)

    def favoritos(self):
        return self.filter(favorito_pdv=True)


class Produto(ModeloBase):
    class Unidade(models.TextChoices):
        UN = "UN", "Unidade"
        CX = "CX", "Caixa"
        PCT = "PCT", "Pacote"
        FD = "FD", "Fardo"

    class Situacao(models.TextChoices):
        NORMAL = "normal", "Em estoque"
        ABAIXO = "abaixo", "Abaixo do mínimo"
        ZERADO = "zerado", "Sem estoque"
        NEGATIVO = "negativo", "Negativo"

    nome = models.CharField("nome", max_length=120)
    # Nome minúsculo e sem acento: a busca compara com ele (igual em SQLite e Postgres).
    nome_busca = models.CharField(max_length=120, editable=False, db_index=True)
    codigo_barras = models.CharField(
        "código de barras",
        max_length=14,
        unique=True,
        null=True,
        blank=True,
        validators=[validar_codigo_barras],
        error_messages={"unique": "Já existe um produto com esse código de barras."},
    )
    # Número curto para produtos sem código de barras (digitado no caixa). Gerado no save().
    codigo_interno = models.PositiveIntegerField("código interno", unique=True, editable=False)
    categoria = models.ForeignKey(
        Categoria,
        verbose_name="grupo",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="produtos",
    )
    unidade = models.CharField("unidade", max_length=3, choices=Unidade, default=Unidade.UN)
    preco_venda = models.DecimalField(
        "preço de venda",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
    )
    # Custo unitário com 4 casas (ver "Decisões tomadas" no CLAUDE.md). Calculado pelas
    # entradas de estoque; nunca editado à mão.
    custo_medio = models.DecimalField(
        "custo médio", max_digits=12, decimal_places=4, default=Decimal("0"), editable=False
    )
    # Cache do saldo: só muda via estoque/services.py::registrar_movimento() (Fase 2).
    estoque_atual = models.DecimalField(
        "estoque atual", max_digits=12, decimal_places=3, default=Decimal("0"), editable=False
    )
    estoque_minimo = models.DecimalField(
        "estoque mínimo",
        max_digits=12,
        decimal_places=3,
        default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Abaixo disso, o produto entra nos alertas. Deixe 0 para não avisar.",
    )
    controla_validade = models.BooleanField(
        "controlar validade",
        default=False,
        help_text="Pede a validade na entrada e avisa quando estiver perto de vencer.",
    )
    favorito_pdv = models.BooleanField(
        "favorito no PDV",
        default=False,
        help_text="Aparece como botão rápido no caixa (bom para itens sem código).",
    )
    imagem = models.ImageField("imagem", upload_to="produtos/", blank=True)
    ativo = models.BooleanField(
        "ativo", default=True, help_text="Produtos inativos não aparecem no PDV nem na busca."
    )

    objects = ProdutoQuerySet.as_manager()

    class Meta:
        verbose_name = "produto"
        verbose_name_plural = "produtos"
        ordering = ["nome"]

    def __str__(self):
        return self.nome

    # ------------------------------------------------------------ apresentação

    @property
    def codigo_exibicao(self) -> str:
        return self.codigo_barras or f"#{self.codigo_interno}"

    @property
    def situacao_estoque(self) -> str:
        if self.estoque_atual < 0:
            return self.Situacao.NEGATIVO
        if self.estoque_atual == 0:
            return self.Situacao.ZERADO
        if self.estoque_minimo > 0 and self.estoque_atual <= self.estoque_minimo:
            return self.Situacao.ABAIXO
        return self.Situacao.NORMAL

    @property
    def situacao_estoque_rotulo(self) -> str:
        return self.Situacao(self.situacao_estoque).label

    @property
    def margem_percentual(self) -> Decimal | None:
        """Margem sobre o preço de venda. None enquanto não houver custo."""
        if not self.custo_medio or not self.preco_venda:
            return None
        return (self.preco_venda - self.custo_medio) / self.preco_venda * 100

    # ------------------------------------------------------------ gravação

    def save(self, *args, **kwargs):
        self.nome = limpar_espacos(self.nome)
        self.nome_busca = normalizar_busca(self.nome)[:120]
        self.codigo_barras = normalizar_codigo(self.codigo_barras) or None
        if self.codigo_interno is None:
            self._salvar_gerando_codigo_interno(*args, **kwargs)
        else:
            super().save(*args, **kwargs)

    def _salvar_gerando_codigo_interno(self, *args, **kwargs):
        """Próximo número livre. Se outro cadastro pegar o mesmo número ao mesmo tempo,
        o banco recusa (único) e tenta de novo."""
        for _tentativa in range(5):
            ultimo = Produto.objects.aggregate(m=Max("codigo_interno"))["m"] or 0
            self.codigo_interno = ultimo + 1
            try:
                with transaction.atomic():
                    super().save(*args, **kwargs)
                return
            except IntegrityError:
                if not Produto.objects.filter(codigo_interno=self.codigo_interno).exists():
                    self.codigo_interno = None
                    raise
        self.codigo_interno = None
        raise IntegrityError("Não foi possível gerar o código interno do produto.")


class ProdutoEmbalagem(ModeloBase):
    """Código de barras de fardo/caixa que equivale a N unidades do produto.

    Bipar o fardo de 12 na entrada (ou no inventário) lança 12 unidades.
    """

    produto = models.ForeignKey(
        Produto, verbose_name="produto", on_delete=models.PROTECT, related_name="embalagens"
    )
    descricao = models.CharField("descrição", max_length=40, blank=True)
    codigo_barras = models.CharField(
        "código de barras",
        max_length=14,
        unique=True,
        validators=[validar_codigo_barras],
        error_messages={"unique": "Já existe uma embalagem com esse código de barras."},
    )
    quantidade = models.DecimalField(
        "unidades por embalagem",
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("1.001"))],
    )
    ativa = models.BooleanField("ativa", default=True)

    class Meta:
        verbose_name = "embalagem"
        verbose_name_plural = "embalagens"
        ordering = ["quantidade"]

    def __str__(self):
        return f"{self.rotulo} ({self.produto})"

    @property
    def rotulo(self) -> str:
        qtd = format(self.quantidade.normalize(), "f").replace(".", ",")
        return f"{self.descricao or 'Embalagem'} com {qtd}"

    def save(self, *args, **kwargs):
        self.descricao = limpar_espacos(self.descricao)
        self.codigo_barras = normalizar_codigo(self.codigo_barras)
        super().save(*args, **kwargs)
