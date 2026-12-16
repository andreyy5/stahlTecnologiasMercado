from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib.auth.forms import AuthenticationForm, BaseUserCreationForm
from django.forms.renderers import TemplatesSetting
from django.urls import reverse_lazy

from .models import Configuracao, Usuario
from .services import ErroUsuario, validar_mudanca_de_usuario


class StahlFormRenderer(TemplatesSetting):
    """Renderiza todo formulário com os componentes do projeto.

    {{ form }} e {{ form.campo.as_field_group }} usam templates/components/form/.
    """

    form_template_name = "components/form/form.html"
    field_template_name = "components/form/campo.html"


# ---------------------------------------------------------------- widgets


class InputMoeda(forms.TextInput):
    """Campo de dinheiro com máscara R$ (digitação da direita para a esquerda).

    O valor exibido é "1.234,56"; o enviado ao servidor (input oculto) é "1234.56".
    """

    template_name = "components/form/widgets/moeda.html"

    def format_value(self, value):
        if value in (None, ""):
            return ""
        try:
            return f"{Decimal(str(value)):.2f}"
        except (InvalidOperation, ValueError):
            return str(value)


class InputImagem(forms.ClearableFileInput):
    """Upload de imagem com prévia da atual e opção de remover."""

    template_name = "components/form/widgets/imagem.html"

    def __init__(self, attrs=None):
        super().__init__({"accept": "image/*", **(attrs or {})})


class InputArquivo(forms.ClearableFileInput):
    """Anexo (PDF ou foto): área de toque/arrastar com o nome do arquivo escolhido."""

    template_name = "components/form/widgets/arquivo.html"


class InputQuantidade(forms.TextInput):
    """Quantidade com vírgula: mostra "12" ou "1,5" (sem zeros sobrando).

    Use com o campo localizado (Meta.localized_fields), que aceita "1,5" e "1.5".
    """

    def __init__(self, attrs=None):
        super().__init__({"inputmode": "decimal", "autocomplete": "off", **(attrs or {})})

    def format_value(self, value):
        if value in (None, ""):
            return ""
        try:
            numero = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return str(value)  # o que a pessoa digitou, de volta com o erro
        return format(numero.normalize(), "f").replace(".", ",")


class PinForm(forms.Form):
    """Define o PIN de autorização do admin (pede a senha para confirmar que é ele)."""

    senha = forms.CharField(
        label="Sua senha",
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    pin = forms.CharField(
        label="Novo PIN",
        min_length=4,
        max_length=8,
        help_text="De 4 a 8 números. Use no PDV para liberar desconto e cancelamento.",
        widget=forms.PasswordInput(attrs={"inputmode": "numeric", "autocomplete": "off"}),
    )
    confirmacao = forms.CharField(
        label="Repita o PIN",
        max_length=8,
        widget=forms.PasswordInput(attrs={"inputmode": "numeric", "autocomplete": "off"}),
    )

    def __init__(self, *args, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario = usuario

    def clean_senha(self):
        senha = self.cleaned_data["senha"]
        if not self.usuario.check_password(senha):
            raise forms.ValidationError("Senha incorreta.")
        return senha

    def clean_pin(self):
        pin = self.cleaned_data["pin"]
        if not pin.isdigit():
            raise forms.ValidationError("O PIN só pode ter números.")
        return pin

    def clean(self):
        dados = super().clean()
        if dados.get("pin") and dados.get("pin") != dados.get("confirmacao"):
            self.add_error("confirmacao", "Os dois PINs não são iguais.")
        return dados


class InputCodigoBarras(forms.TextInput):
    """Campo de leitura de código: leitor USB (digita e manda Enter) e câmera do celular.

    Enter ou leitura pela câmera disparam o evento `codigo-lido` no próprio campo (use
    hx-trigger="codigo-lido" para reagir no servidor). Ver static/js/scanner.js.
    """

    template_name = "components/form/widgets/codigo_barras.html"

    def __init__(self, attrs=None):
        padrao = {
            "inputmode": "numeric",
            "autocomplete": "off",
            "autocapitalize": "none",
            "spellcheck": "false",
            "enterkeyhint": "search",
        }
        super().__init__({**padrao, **(attrs or {})})


class InputProduto(InputCodigoBarras):
    """Campo de produto: o mesmo leitor (USB, câmera, "3*código") com sugestões enquanto
    se digita. Escolher uma sugestão põe o código do produto no campo e dispara
    `codigo-lido`, então o servidor recebe sempre um código exato (sem ambiguidade de nome).
    """

    template_name = "components/form/widgets/produto.html"

    def __init__(self, attrs=None):
        padrao = {"inputmode": "search", "placeholder": "Bipe o código ou digite o nome"}
        super().__init__({**padrao, **(attrs or {})})

    def get_context(self, name, value, attrs):
        contexto = super().get_context(name, value, attrs)
        contexto["url_busca"] = reverse_lazy("catalogo:produto_buscar")
        return contexto


class InputPercentual(forms.NumberInput):
    """Número com o sufixo "%" ao lado."""

    template_name = "components/form/widgets/percentual.html"

    def __init__(self, attrs=None):
        super().__init__({"step": "0.01", "min": "0", "max": "100", **(attrs or {})})


# ---------------------------------------------------------------- formulários


class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Usuário"
        self.fields["username"].widget.attrs.update(
            {"autocomplete": "username", "autocapitalize": "none", "placeholder": "seu.usuario"}
        )
        self.fields["password"].label = "Senha"
        self.fields["password"].widget.attrs.update(
            {
                "autocomplete": "current-password",
                "class": "pr-11",
                ":type": "verSenha ? 'text' : 'password'",
            }
        )


class ConfiguracaoForm(forms.ModelForm):
    class Meta:
        model = Configuracao
        fields = [
            "nome_fantasia",
            "documento",
            "telefone",
            "endereco",
            "logo",
            "rodape_cupom",
            "largura_cupom_mm",
            "permitir_estoque_negativo",
            "desconto_max_operador_pct",
            "meta_diaria_vendas",
            "dias_alerta_validade",
            "dias_produto_parado",
            "tolerancia_diferenca_caixa",
            "pix_qr_ativo",
            "pix_chave",
            "pix_nome_recebedor",
            "pix_cidade",
        ]
        widgets = {
            "pix_qr_ativo": forms.CheckboxInput(attrs={"role": "switch", "x-model": "pixAtivo"}),
            "pix_chave": forms.TextInput(
                attrs={"placeholder": "Ex.: (99) 98888-7777", "autocomplete": "off"}
            ),
            "pix_nome_recebedor": forms.TextInput(attrs={"placeholder": "Ex.: Mercado da Familia"}),
            "logo": InputImagem(),
            "rodape_cupom": forms.Textarea(attrs={"rows": 3}),
            "desconto_max_operador_pct": InputPercentual(),
            "meta_diaria_vendas": InputMoeda(),
            "tolerancia_diferenca_caixa": InputMoeda(),
            "permitir_estoque_negativo": forms.CheckboxInput(attrs={"role": "switch"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Só aparecem com o Pix ligado, e aí são obrigatórios (ver clean): sem "(opcional)".
        for nome in ("pix_chave", "pix_nome_recebedor", "pix_cidade"):
            self.fields[nome].sem_opcional = True

    def clean_pix_chave(self):
        # Importado aqui: o core não depende do financeiro no carregamento dos apps.
        from apps.financeiro.pix import ChavePixInvalida, normalizar_chave

        chave = self.cleaned_data.get("pix_chave", "").strip()
        if not chave:
            return ""
        try:
            return normalizar_chave(chave)
        except ChavePixInvalida as erro:
            raise forms.ValidationError(str(erro)) from erro

    def clean(self):
        dados = super().clean()
        if dados.get("pix_qr_ativo"):
            for campo in ("pix_chave", "pix_nome_recebedor", "pix_cidade"):
                if not dados.get(campo) and campo not in self.errors:
                    self.add_error(campo, "Preencha para mostrar o QR do Pix no caixa.")
        return dados


# ---------------------------------------------------------------- usuários
ROTULOS_USUARIO = {
    "first_name": "Nome",
    "username": "Usuário (para entrar no sistema)",
    "papel": "Papel",
    "is_active": "Ativo",
}
AJUDAS_USUARIO = {
    "username": "Sem espaços. Ex.: maria ou joao.caixa",
    "papel": (
        "Operador: PDV, caixa, produtos e clientes. "
        "Dono/Admin: tudo, inclusive custos e relatórios."
    ),
    "is_active": "Desativado não entra mais no sistema. O histórico de vendas continua.",
}


def _rotular(form):
    for nome, campo in form.fields.items():
        if nome in ROTULOS_USUARIO:
            campo.label = ROTULOS_USUARIO[nome]
        if nome in AJUDAS_USUARIO:
            campo.help_text = AJUDAS_USUARIO[nome]
    form.fields["first_name"].required = True
    form.fields["first_name"].widget.attrs.update(
        {"autocomplete": "off", "placeholder": "Ex.: Maria"}
    )
    form.fields["username"].widget.attrs.update(
        {"autocomplete": "off", "autocapitalize": "none", "spellcheck": "false"}
    )


class UsuarioCriarForm(BaseUserCreationForm):
    class Meta:
        model = Usuario
        fields = ["first_name", "username", "papel"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _rotular(self)
        self.fields["password1"].label = "Senha"
        self.fields["password2"].label = "Repita a senha"
        self.fields["password1"].help_text = "Pelo menos 8 caracteres, sem ser só números."


class UsuarioEditarForm(forms.ModelForm):
    class Meta:
        model = Usuario
        fields = ["first_name", "username", "papel", "is_active"]
        widgets = {"is_active": forms.CheckboxInput(attrs={"role": "switch"})}

    def __init__(self, *args, feita_por, **kwargs):
        super().__init__(*args, **kwargs)
        self.feita_por = feita_por
        _rotular(self)

    def clean(self):
        dados = super().clean()
        if "papel" in dados and "is_active" in dados:
            atual = Usuario.objects.get(pk=self.instance.pk)  # valores de antes do formulário
            try:
                validar_mudanca_de_usuario(
                    atual, papel=dados["papel"], ativo=dados["is_active"], feita_por=self.feita_por
                )
            except ErroUsuario as erro:
                raise forms.ValidationError(str(erro)) from erro
        return dados
