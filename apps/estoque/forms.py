from django import forms

from apps.catalogo.models import Categoria
from apps.core.forms import InputProduto, InputQuantidade

from .models import Entrada, Fornecedor, Inventario, MovimentoEstoque
from .services import TIPOS_MANUAIS

INTERRUPTOR = {"role": "switch"}
DATA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class FornecedorForm(forms.ModelForm):
    class Meta:
        model = Fornecedor
        fields = ["nome", "telefone", "documento", "observacoes", "ativo"]
        widgets = {
            "nome": forms.TextInput(
                attrs={"autofocus": True, "placeholder": "Ex.: Distribuidora Boa Vista"}
            ),
            "observacoes": forms.Textarea(
                attrs={"rows": 3, "placeholder": "Ex.: entrega às terças; pedido mínimo R$ 300"}
            ),
            "ativo": forms.CheckboxInput(attrs=INTERRUPTOR),
            "telefone": forms.TextInput(
                attrs={
                    "inputmode": "tel",
                    "placeholder": "(99) 98888-7777",
                    "x-mascara": "telefone",
                    "class": "tabular",
                }
            ),
            "documento": forms.TextInput(
                attrs={
                    "inputmode": "numeric",
                    "placeholder": "CNPJ ou CPF, só os números",
                    "x-mascara": "documento",
                    "class": "tabular",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields.pop("ativo")


class EntradaForm(forms.ModelForm):
    class Meta:
        model = Entrada
        fields = ["fornecedor", "numero_nota", "data", "observacao"]
        widgets = {"data": DATA, "observacao": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        fornecedores = Fornecedor.objects.filter(ativo=True)
        if self.instance.fornecedor_id:
            fornecedores |= Fornecedor.objects.filter(pk=self.instance.fornecedor_id)
        self.fields["fornecedor"].queryset = fornecedores.order_by("nome")
        self.fields["fornecedor"].empty_label = "Sem fornecedor"


class BiparForm(forms.Form):
    """Campo de leitura da entrada e do inventário. Aceita "3*código" (multiplicador)."""

    codigo = forms.CharField(
        label="Código ou nome",
        max_length=60,
        widget=InputProduto(attrs={"autofocus": True}),
    )


class ItemEntradaForm(forms.Form):
    quantidade = forms.DecimalField(max_digits=12, decimal_places=3, min_value=0, localize=True)
    custo_unitario = forms.DecimalField(
        max_digits=12, decimal_places=4, min_value=0, localize=True, required=False
    )
    total = forms.DecimalField(
        max_digits=12, decimal_places=2, min_value=0, localize=True, required=False
    )
    validade = forms.DateField(required=False)
    lote = forms.CharField(max_length=30, required=False)


class CancelarForm(forms.Form):
    motivo = forms.CharField(
        label="Motivo",
        max_length=200,
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Ex.: nota lançada em dobro"}),
    )


class AjusteForm(forms.Form):
    tipo = forms.ChoiceField(
        label="O que aconteceu",
        choices=[(t.value, t.label) for t in TIPOS_MANUAIS],
        widget=forms.RadioSelect(attrs={"class": "sr-only"}),
        initial=MovimentoEstoque.Tipo.PERDA_AVARIA,
    )
    codigo = forms.CharField(
        label="Produto",
        max_length=60,
        widget=InputProduto(),
    )
    quantidade = forms.DecimalField(
        label="Quantidade",
        max_digits=12,
        decimal_places=3,
        min_value=0,
        localize=True,
        widget=InputQuantidade(),
    )
    validade = forms.DateField(
        label="Validade",
        required=False,
        widget=DATA,
        help_text="Só para entrada de produto que controla validade.",
    )
    motivo = forms.CharField(
        label="Motivo",
        max_length=200,
        widget=forms.TextInput(attrs={"placeholder": "Ex.: embalagem furada"}),
    )


class InventarioForm(forms.ModelForm):
    class Meta:
        model = Inventario
        fields = ["descricao", "categoria"]
        labels = {"descricao": "Nome da contagem"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["categoria"].queryset = Categoria.objects.filter(ativa=True)
        self.fields["categoria"].empty_label = "Loja toda"
        self.fields["descricao"].widget.attrs["placeholder"] = "Ex.: Bebidas, fim do mês"


class ConfirmarInventarioForm(forms.Form):
    zerar_nao_contados = forms.BooleanField(
        label="Zerar os produtos que não foram contados",
        required=False,
        widget=forms.CheckboxInput(attrs=INTERRUPTOR),
        help_text="Use quando a contagem foi completa: o que não apareceu não existe mais.",
    )
