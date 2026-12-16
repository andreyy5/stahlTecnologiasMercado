from decimal import Decimal

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractUser, UserManager
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class ModeloBase(models.Model):
    """Base de todo model de negócio: quando e por quem o registro foi criado."""

    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="criado por",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        editable=False,
        related_name="+",
    )

    class Meta:
        abstract = True


class UsuarioManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("papel", Usuario.Papel.ADMIN)
        return super().create_superuser(username, email, password, **extra_fields)


class Usuario(AbstractUser):
    class Papel(models.TextChoices):
        ADMIN = "admin", "Dono/Admin"
        OPERADOR = "operador", "Operador de caixa"

    class Tema(models.TextChoices):
        CLARO = "claro", "Claro"
        ESCURO = "escuro", "Escuro"
        SISTEMA = "sistema", "Seguir o sistema"

    papel = models.CharField("papel", max_length=10, choices=Papel, default=Papel.OPERADOR)
    # Guardado com hash, como a senha. Use definir_pin() / verificar_pin().
    pin_autorizacao = models.CharField(
        "PIN de autorização", max_length=128, blank=True, editable=False
    )
    tema_preferido = models.CharField("tema", max_length=10, choices=Tema, default=Tema.SISTEMA)

    objects = UsuarioManager()

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"

    def __str__(self):
        return self.nome_exibicao

    @property
    def is_admin(self) -> bool:
        return self.is_active and (self.papel == self.Papel.ADMIN or self.is_superuser)

    @property
    def nome_exibicao(self) -> str:
        return self.get_full_name() or self.username

    @property
    def tem_pin(self) -> bool:
        return bool(self.pin_autorizacao)

    def definir_pin(self, pin: str) -> None:
        """Define o PIN (4 a 8 dígitos). Não salva: chame save() depois."""
        if not (isinstance(pin, str) and pin.isdigit() and 4 <= len(pin) <= 8):
            raise ValueError("O PIN deve ter de 4 a 8 dígitos.")
        self.pin_autorizacao = make_password(pin)

    def verificar_pin(self, pin: str) -> bool:
        if not self.pin_autorizacao or not pin:
            return False
        return check_password(pin, self.pin_autorizacao)


class Configuracao(models.Model):
    """Configurações da loja. Existe uma única linha (pk=1): use Configuracao.carregar()."""

    # Loja
    nome_fantasia = models.CharField("nome da loja", max_length=120, default="Meu Mercado")
    documento = models.CharField("CNPJ ou CPF", max_length=18, blank=True)
    endereco = models.CharField("endereço", max_length=200, blank=True)
    telefone = models.CharField("telefone / WhatsApp", max_length=20, blank=True)
    logo = models.ImageField(
        "logo da loja",
        upload_to="configuracao/",
        blank=True,
        help_text="Aparece no cupom impresso. PNG ou JPG, de preferência em preto e branco.",
    )
    rodape_cupom = models.TextField(
        "texto do rodapé do cupom", blank=True, default="Obrigado pela preferência!"
    )
    largura_cupom_mm = models.PositiveSmallIntegerField(
        "largura do papel do cupom",
        choices=[(80, "80 mm"), (58, "58 mm")],
        default=80,
        help_text="Largura da bobina da impressora térmica.",
    )

    # Vendas e estoque
    permitir_estoque_negativo = models.BooleanField(
        "permitir vender sem estoque",
        default=True,
        help_text="Se marcado, o caixa vende mesmo com estoque zerado e registra um alerta.",
    )
    desconto_max_operador_pct = models.DecimalField(
        "desconto máximo do operador (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("5.00"),
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Acima disso, o PDV pede o PIN de um administrador.",
    )
    meta_diaria_vendas = models.DecimalField(
        "meta diária de vendas",
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Usada no painel inicial. Deixe 0 para não exibir.",
    )

    # Alertas e limites
    dias_alerta_validade = models.PositiveSmallIntegerField(
        "avisar validade com antecedência de (dias)", default=15
    )
    dias_produto_parado = models.PositiveSmallIntegerField(
        "considerar produto parado após (dias sem venda)", default=60
    )
    tolerancia_diferenca_caixa = models.DecimalField(
        "tolerância de diferença no fechamento do caixa",
        max_digits=12,
        decimal_places=2,
        default=Decimal("5.00"),
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Diferenças acima desse valor exigem uma observação ao fechar o caixa.",
    )

    # Pix (QR Code com o valor da venda no PDV; sem integração com banco)
    pix_qr_ativo = models.BooleanField(
        "mostrar QR Code do Pix no caixa",
        default=False,
        help_text="Ao cobrar no Pix, o PDV mostra um QR com o valor da venda para o cliente pagar.",
    )
    pix_chave = models.CharField(
        "chave Pix",
        max_length=77,
        blank=True,
        help_text="CPF, CNPJ, celular, e-mail ou chave aleatória da conta que recebe.",
    )
    pix_nome_recebedor = models.CharField(
        "nome de quem recebe",
        max_length=25,
        blank=True,
        help_text="Como aparece no app do banco do cliente (até 25 letras, sem acento).",
    )
    pix_cidade = models.CharField("cidade", max_length=15, blank=True, default="Balsas")

    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        verbose_name = "configuração"
        verbose_name_plural = "configuração"

    def __str__(self):
        return "Configurações da loja"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise models.ProtectedError("As configurações da loja não podem ser apagadas.", {self})

    @classmethod
    def carregar(cls) -> "Configuracao":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def pix_pronto(self) -> bool:
        """Ligado e com os dados preenchidos: o PDV pode mostrar o QR."""
        return bool(self.pix_qr_ativo and self.pix_chave and self.pix_nome_recebedor)
