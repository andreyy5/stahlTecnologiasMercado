from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.forms.renderers import TemplatesSetting
from django.urls import reverse_lazy

from .models import Configuracao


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
        ]
        widgets = {
            "logo": InputImagem(),
            "rodape_cupom": forms.Textarea(attrs={"rows": 3}),
            "desconto_max_operador_pct": InputPercentual(),
            "meta_diaria_vendas": InputMoeda(),
            "tolerancia_diferenca_caixa": InputMoeda(),
            "permitir_estoque_negativo": forms.CheckboxInput(attrs={"role": "switch"}),
        }
