from django import forms

from .models import Cliente, so_digitos
from .services import telefone_em_uso

INTERRUPTOR = {"role": "switch"}


def cpf_valido(cpf: str) -> bool:
    """Confere os dois dígitos verificadores do CPF (11 dígitos, sem repetir um só número)."""
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(cpf[i]) * (tamanho + 1 - i) for i in range(tamanho))
        digito = (soma * 10) % 11 % 10
        if digito != int(cpf[tamanho]):
            return False
    return True


def limpar_telefone(valor: str) -> str:
    digitos = so_digitos(valor)
    if digitos.startswith("55") and len(digitos) in (12, 13):
        digitos = digitos[2:]
    if digitos and len(digitos) not in (10, 11):
        raise forms.ValidationError("Informe o telefone com DDD. Ex.: (99) 98888-7777.")
    return formatar_telefone(digitos)


def formatar_telefone(digitos: str) -> str:
    if len(digitos) == 11:
        return f"({digitos[:2]}) {digitos[2:7]}-{digitos[7:]}"
    if len(digitos) == 10:
        return f"({digitos[:2]}) {digitos[2:6]}-{digitos[6:]}"
    return digitos


class ClienteForm(forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ["nome", "apelido", "telefone", "cpf", "endereco", "observacoes", "ativo"]
        widgets = {
            "nome": forms.TextInput(
                attrs={
                    "autofocus": True,
                    "autocomplete": "off",
                    "placeholder": "Ex.: Maria José da Silva",
                }
            ),
            "apelido": forms.TextInput(
                attrs={"autocomplete": "off", "placeholder": "Ex.: Dona Maria"}
            ),
            "telefone": forms.TextInput(
                attrs={
                    "inputmode": "tel",
                    "autocomplete": "off",
                    "placeholder": "(99) 98888-7777",
                    "x-mascara": "telefone",
                    "class": "tabular",
                }
            ),
            "cpf": forms.TextInput(
                attrs={
                    "inputmode": "numeric",
                    "autocomplete": "off",
                    "placeholder": "000.000.000-00",
                    "x-mascara": "cpf",
                    "class": "tabular",
                }
            ),
            "endereco": forms.TextInput(attrs={"placeholder": "Rua, número e bairro"}),
            "observacoes": forms.Textarea(
                attrs={"rows": 3, "placeholder": "Ex.: prefere pagar no Pix; entrega às sextas"}
            ),
            "ativo": forms.CheckboxInput(attrs=INTERRUPTOR),
        }
        help_texts = {
            "apelido": "Como a família chama o cliente. Também serve na busca.",
            "telefone": "Com DDD. Abre a conversa no WhatsApp pela ficha do cliente.",
        }

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Inativar é decisão do admin; o operador só cadastra e corrige dados.
        if not self.instance.pk or not (usuario and usuario.is_admin):
            self.fields.pop("ativo")

    def clean_telefone(self):
        return limpar_telefone(self.cleaned_data["telefone"])

    def clean_cpf(self):
        cpf = so_digitos(self.cleaned_data["cpf"])
        if cpf and not cpf_valido(cpf):
            raise forms.ValidationError("CPF inválido. Confira os números.")
        if cpf and Cliente.objects.filter(cpf=cpf).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Já existe um cliente com esse CPF.")
        return cpf

    def clean(self):
        dados = super().clean()
        if (telefone := dados.get("telefone")) and (
            outro := telefone_em_uso(telefone, cliente=self.instance)
        ):
            self.add_error("telefone", f"Esse telefone já é de “{outro}”.")
        return dados


class ClienteRapidoForm(forms.Form):
    """Cadastro rápido do PDV: nome e telefone bastam."""

    nome = forms.CharField(max_length=120)
    telefone = forms.CharField(max_length=20, required=False)

    def clean_nome(self):
        nome = " ".join(self.cleaned_data["nome"].split())
        if len(nome) < 2:
            raise forms.ValidationError("Informe o nome do cliente.")
        return nome

    def clean_telefone(self):
        return limpar_telefone(self.cleaned_data["telefone"])

    def clean(self):
        dados = super().clean()
        if (telefone := dados.get("telefone")) and (outro := telefone_em_uso(telefone)):
            self.add_error("telefone", f"Esse telefone já é de “{outro}”.")
            self.existente = outro
        return dados
